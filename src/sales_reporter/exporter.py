"""CSV and optional Excel export utilities for sales reports."""

from __future__ import annotations

import csv
import logging
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from .models import PipelineResult

LOGGER = logging.getLogger(__name__)

SUMMARY_COLUMNS = (
    "total_orders",
    "revenue_orders",
    "cancelled_orders",
    "returned_orders",
    "pending_orders",
    "units_sold",
    "gross_sales",
    "discounts",
    "net_sales",
    "returned_net_sales",
)


def _fmt(value: object) -> str:
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return str(value)


def _write_csv(path: Path, fieldnames: Sequence[str], rows: Sequence[dict[str, object]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _fmt(row.get(k, "")) for k in fieldnames})
    return str(path)


def _export_excel(output_dir: Path, result: PipelineResult) -> str | None:
    """Export a multi-sheet Excel management report when openpyxl is installed."""
    try:
        import openpyxl
        from openpyxl.styles import Font
    except ImportError:
        LOGGER.info("openpyxl not installed; skipping Excel (.xlsx) export (CSV management_report.csv created).")
        return None

    wb = openpyxl.Workbook()

    def populate_sheet(ws, title: str, headers: Sequence[str], rows: Sequence[dict[str, object]]) -> None:
        ws.title = title[:31]
        ws.append(list(headers))
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append([
                float(row[h]) if isinstance(row.get(h), Decimal) else row.get(h, "")
                for h in headers
            ])

    # Executive Summary
    overall_rows = [{"metric": k, "value": v} for k, v in result.overall.items()]
    populate_sheet(wb.active, "Executive Summary", ("metric", "value"), overall_rows)

    # Summary sheets
    populate_sheet(
        wb.create_sheet(),
        "Top 5 Products",
        ("product",) + SUMMARY_COLUMNS,
        result.top_5_products,
    )
    populate_sheet(
        wb.create_sheet(),
        "By Month",
        ("order_month",) + SUMMARY_COLUMNS,
        result.by_month,
    )
    populate_sheet(
        wb.create_sheet(),
        "By Category",
        ("category",) + SUMMARY_COLUMNS,
        result.by_category,
    )
    populate_sheet(
        wb.create_sheet(),
        "By Product",
        ("product",) + SUMMARY_COLUMNS,
        result.by_product,
    )
    populate_sheet(
        wb.create_sheet(),
        "By Day",
        ("order_date",) + SUMMARY_COLUMNS,
        result.by_day,
    )
    populate_sheet(
        wb.create_sheet(),
        "Cleaned Orders",
        (
            "order_id",
            "order_date",
            "order_month",
            "product",
            "category",
            "quantity",
            "unit_price",
            "discount",
            "gross_sales",
            "net_sales",
            "order_status",
            "revenue_included",
            "source_file",
            "source_row",
        ),
        [o.to_csv_dict() for o in result.cleaned_orders],
    )
    populate_sheet(
        wb.create_sheet(),
        "Errors",
        ("source_file", "row_number", "reason", "raw_row"),
        [e.to_csv_dict() for e in result.errors],
    )
    populate_sheet(
        wb.create_sheet(),
        "Duplicates",
        ("order_id", "source_file", "row_number", "kept_source_file", "kept_row_number", "raw_row"),
        [d.to_csv_dict() for d in result.duplicates],
    )

    xlsx_path = output_dir / "management_report.xlsx"
    wb.save(xlsx_path)
    LOGGER.info("Wrote Excel management report: %s", xlsx_path)
    return str(xlsx_path)


def _write_consolidated_management_csv(path: Path, result: PipelineResult) -> str:
    """Write a single human-readable consolidated CSV management report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)

        writer.writerow(["SECTION", "EXECUTIVE SUMMARY"])
        writer.writerow(["metric", "value"])
        for k, v in result.overall.items():
            writer.writerow([k, _fmt(v)])
        writer.writerow([])

        sections: list[tuple[str, str, Sequence[dict[str, object]]]] = [
            ("TOP 5 PRODUCTS BY NET SALES", "product", result.top_5_products),
            ("SUMMARY BY MONTH", "order_month", result.by_month),
            ("SUMMARY BY CATEGORY", "category", result.by_category),
            ("SUMMARY BY PRODUCT", "product", result.by_product),
            ("SUMMARY BY DAY", "order_date", result.by_day),
        ]
        for title, key_col, rows in sections:
            writer.writerow(["SECTION", title])
            headers = (key_col,) + SUMMARY_COLUMNS
            writer.writerow(headers)
            for row in rows:
                writer.writerow([_fmt(row.get(h, "")) for h in headers])
            writer.writerow([])

        writer.writerow(["SECTION", "DATA QUALITY SUMMARY"])
        writer.writerow(["files_discovered", result.files_discovered])
        writer.writerow(["files_processed", result.files_processed])
        writer.writerow(["files_skipped", result.files_skipped])
        writer.writerow(["invalid_rows_reported", len(result.errors)])
        writer.writerow(["duplicate_orders_skipped", len(result.duplicates)])
    return str(path)


def export_all_reports(
    output_dir: Path,
    result: PipelineResult,
    export_excel: bool = True,
) -> list[str]:
    """Write all cleaned, error, duplicate, and summary reports deterministically.

    Every file is overwritten (never appended) so repeated runs stay idempotent.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    # 1. Cleaned orders CSV (deterministic sort order)
    cleaned_fields = (
        "order_id",
        "order_date",
        "order_month",
        "product",
        "category",
        "quantity",
        "unit_price",
        "discount",
        "gross_sales",
        "net_sales",
        "order_status",
        "revenue_included",
        "source_file",
        "source_row",
    )
    cleaned_rows = [o.to_csv_dict() for o in result.cleaned_orders]
    written.append(_write_csv(output_dir / "cleaned_orders.csv", cleaned_fields, cleaned_rows))

    # 2. Error report CSV
    written.append(
        _write_csv(
            output_dir / "error_report.csv",
            ("source_file", "row_number", "reason", "raw_row"),
            [e.to_csv_dict() for e in result.errors],
        )
    )

    # 3. Duplicate report CSV
    written.append(
        _write_csv(
            output_dir / "duplicate_report.csv",
            (
                "order_id",
                "source_file",
                "row_number",
                "kept_source_file",
                "kept_row_number",
                "raw_row",
            ),
            [d.to_csv_dict() for d in result.duplicates],
        )
    )

    # 4. Overall KPI summary CSV
    written.append(
        _write_csv(
            output_dir / "summary_overall.csv",
            ("metric", "value"),
            [{"metric": k, "value": v} for k, v in result.overall.items()],
        )
    )

    # 5. Dimension summaries
    written.append(
        _write_csv(
            output_dir / "summary_by_day.csv",
            ("order_date",) + SUMMARY_COLUMNS,
            result.by_day,
        )
    )
    written.append(
        _write_csv(
            output_dir / "summary_by_month.csv",
            ("order_month",) + SUMMARY_COLUMNS,
            result.by_month,
        )
    )
    written.append(
        _write_csv(
            output_dir / "summary_by_product.csv",
            ("product",) + SUMMARY_COLUMNS,
            result.by_product,
        )
    )
    written.append(
        _write_csv(
            output_dir / "summary_by_category.csv",
            ("category",) + SUMMARY_COLUMNS,
            result.by_category,
        )
    )
    written.append(
        _write_csv(
            output_dir / "top_5_products.csv",
            ("product",) + SUMMARY_COLUMNS,
            result.top_5_products,
        )
    )

    # 6. Consolidated management report CSV
    written.append(_write_consolidated_management_csv(output_dir / "management_report.csv", result))

    # 7. Optional Excel report
    if export_excel:
        xlsx = _export_excel(output_dir, result)
        if xlsx:
            written.append(xlsx)

    # 8. Optional pandas comparison CSV
    if result.pandas_comparison:
        written.append(
            _write_csv(
                output_dir / "pandas_comparison.csv",
                ("metric", "pure_python_decimal", "pandas_value", "difference", "matches"),
                result.pandas_comparison,
            )
        )

    return written

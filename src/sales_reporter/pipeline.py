"""Main orchestration pipeline for importing, validating, aggregating, and exporting sales data."""

from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Iterable

from .aggregator import compute_summaries
from .charts import generate_charts
from .exporter import export_all_reports
from .models import DuplicateRecord, ErrorRecord, OrderRecord, PipelineResult
from .normalizer import map_headers
from .pandas_compare import compare_with_pandas
from .validator import validate_and_build_order

LOGGER = logging.getLogger(__name__)


def _discover_csv_files(input_path: Path) -> list[Path]:
    """Return a sorted list of CSV files from a directory or single file path."""
    if not input_path.exists():
        LOGGER.error("Input path does not exist: %s", input_path)
        return []
    if input_path.is_file():
        return [input_path] if input_path.suffix.lower() == ".csv" else []
    return sorted(p for p in input_path.glob("*.csv") if p.is_file())


def run_pipeline(
    input_path: str | Path,
    output_dir: str | Path,
    *,
    date_order: str = "dmy",
    returned_policy: str = "exclude",
    with_charts: bool = True,
    with_pandas_compare: bool = True,
    export_excel: bool = True,
) -> PipelineResult:
    """Run the full repeatable sales data cleaning and reporting pipeline.

    Raw input files are opened read-only and never modified. Outputs are written
    deterministically to `output_dir`, replacing prior report files so repeated
    runs never create duplicate records.
    """
    in_path = Path(input_path)
    out_dir = Path(output_dir)

    result = PipelineResult(returned_policy=returned_policy)
    csv_files = _discover_csv_files(in_path)
    result.files_discovered = len(csv_files)

    if not in_path.exists():
        result.errors.append(
            ErrorRecord(
                source_file=str(in_path),
                row_number="FILE",
                reason="Input path does not exist",
                raw_row="",
            )
        )
    elif not csv_files:
        result.errors.append(
            ErrorRecord(
                source_file=str(in_path),
                row_number="FILE",
                reason="No CSV files found in input path",
                raw_row="",
            )
        )

    cleaned_orders: list[OrderRecord] = []
    seen_orders: dict[str, tuple[str, int]] = {}

    for csv_file in csv_files:
        LOGGER.info("Processing file: %s", csv_file.name)
        try:
            content = csv_file.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            LOGGER.error("Failed to read %s: %s", csv_file.name, exc)
            result.files_skipped += 1
            result.errors.append(
                ErrorRecord(
                    source_file=csv_file.name,
                    row_number="FILE",
                    reason=f"Could not read file: {exc}",
                    raw_row="",
                )
            )
            continue

        if not content.strip():
            LOGGER.warning("Skipping empty file: %s", csv_file.name)
            result.files_skipped += 1
            result.errors.append(
                ErrorRecord(
                    source_file=csv_file.name,
                    row_number="FILE",
                    reason="Empty file (no headers or data rows)",
                    raw_row="",
                )
            )
            continue

        reader = csv.DictReader(content.splitlines())
        raw_headers = list(reader.fieldnames or [])
        header_map, missing = map_headers(raw_headers)

        if missing:
            reason = f"Missing required columns: {', '.join(missing)}"
            LOGGER.warning("Skipping %s - %s", csv_file.name, reason)
            result.files_skipped += 1
            result.errors.append(
                ErrorRecord(
                    source_file=csv_file.name,
                    row_number="HEADER",
                    reason=reason,
                    raw_row=", ".join(raw_headers),
                )
            )
            continue

        result.files_processed += 1
        for row_number, raw_row in enumerate(reader, start=2):
            # Skip completely blank lines gracefully
            if not any((v or "").strip() for v in raw_row.values() if isinstance(v, str)):
                continue

            order, error, duplicate = validate_and_build_order(
                raw_row=raw_row,
                header_map=header_map,
                source_file=csv_file.name,
                row_number=row_number,
                seen_orders=seen_orders,
                date_order=date_order,
                returned_policy=returned_policy,
            )
            if order is not None:
                cleaned_orders.append(order)
            elif error is not None:
                result.errors.append(error)
            elif duplicate is not None:
                result.duplicates.append(duplicate)

    # Deterministic ordering across runs
    cleaned_orders.sort(key=lambda o: (o.order_date, o.order_id))
    result.cleaned_orders = cleaned_orders

    summaries = compute_summaries(
        orders=result.cleaned_orders,
        error_count=len(result.errors),
        duplicate_count=len(result.duplicates),
        returned_policy=returned_policy,
    )
    result.overall = summaries["overall"]  # type: ignore[assignment]
    result.by_day = summaries["by_day"]  # type: ignore[assignment]
    result.by_month = summaries["by_month"]  # type: ignore[assignment]
    result.by_product = summaries["by_product"]  # type: ignore[assignment]
    result.by_category = summaries["by_category"]  # type: ignore[assignment]
    result.top_5_products = summaries["top_5_products"]  # type: ignore[assignment]
    result.reconciled = bool(summaries["reconciled"])

    if with_pandas_compare:
        result.pandas_comparison = compare_with_pandas(result.cleaned_orders, result.overall)

    written_files = export_all_reports(out_dir, result, export_excel=export_excel)
    if with_charts:
        written_files.extend(generate_charts(out_dir, result))
    result.written_files = written_files

    LOGGER.info(
        "Pipeline complete: files=%d processed/%d skipped, valid=%d, duplicates=%d, errors=%d, net_sales=%s, reconciled=%s",
        result.files_processed,
        result.files_skipped,
        len(result.cleaned_orders),
        len(result.duplicates),
        len(result.errors),
        result.overall.get("net_sales"),
        result.overall.get("reconciled"),
    )
    return result

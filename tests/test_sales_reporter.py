"""Automated tests for Sales Data Analysis & Reporting Tool."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from sales_reporter.models import round_money
from sales_reporter.normalizer import (
    map_headers,
    normalize_category,
    normalize_status,
    parse_date,
    parse_money,
    parse_quantity,
)
from sales_reporter.pipeline import run_pipeline


class TestNormalizer(unittest.TestCase):
    def test_round_money_half_up(self) -> None:
        self.assertEqual(round_money(Decimal("10.005")), Decimal("10.01"))
        self.assertEqual(round_money(Decimal("10.004")), Decimal("10.00"))
        self.assertEqual(round_money(Decimal("2.345")), Decimal("2.35"))

    def test_map_headers_aliases(self) -> None:
        raw = ["OrderNo", "TxnDate", "Item", "Dept", "Qty", "Price", "Disc", "State"]
        mapping, missing = map_headers(raw)
        self.assertEqual(missing, [])
        self.assertEqual(mapping["order_id"], "OrderNo")
        self.assertEqual(mapping["order_status"], "State")

    def test_map_headers_missing(self) -> None:
        raw = ["order_id", "order_date", "product"]
        _, missing = map_headers(raw)
        self.assertIn("unit_price", missing)
        self.assertIn("order_status", missing)

    def test_parse_dates_multiple_formats(self) -> None:
        self.assertEqual(parse_date("2026-10-02"), date(2026, 10, 2))
        self.assertEqual(parse_date("15/10/2026", date_order="dmy"), date(2026, 10, 15))
        self.assertEqual(parse_date("10/15/2026", date_order="mdy"), date(2026, 10, 15))
        self.assertEqual(parse_date("11-Nov-2026"), date(2026, 11, 11))
        self.assertEqual(parse_date("Nov 03 2026"), date(2026, 11, 3))
        with self.assertRaises(ValueError):
            parse_date("2026-13-45")

    def test_parse_money_and_quantity(self) -> None:
        self.assertEqual(parse_money("$1,234.50", "unit_price"), Decimal("1234.50"))
        self.assertEqual(parse_money("", "discount", default_zero=True), Decimal("0.00"))
        with self.assertRaises(ValueError):
            parse_money("abc", "unit_price")
        self.assertEqual(parse_quantity("3"), 3)
        with self.assertRaises(ValueError):
            parse_quantity("0")
        with self.assertRaises(ValueError):
            parse_quantity("1.5")

    def test_normalize_status_and_category(self) -> None:
        self.assertEqual(normalize_status("SHIPPED"), "completed")
        self.assertEqual(normalize_status("canceled"), "cancelled")
        self.assertEqual(normalize_status("Refunded"), "returned")
        self.assertEqual(normalize_status("Processing"), "pending")
        self.assertEqual(normalize_category("  home  &  kitchen "), "Home & Kitchen")
        with self.assertRaises(ValueError):
            normalize_status("unknown_state")


class TestPipeline(unittest.TestCase):
    def _write_csv(self, path: Path, content: str) -> None:
        path.write_text(content.strip() + "\n", encoding="utf-8")

    def test_calculations_duplicates_cancelled_returned_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_dir = tmp_path / "raw"
            out_dir = tmp_path / "out"
            raw_dir.mkdir()

            self._write_csv(
                raw_dir / "orders.csv",
                """
                order_id,order_date,product,category,quantity,unit_price,discount,order_status
                A1,2026-10-01,Widget,Gadgets,2,10.00,2.00,Completed
                A2,2026-10-01,Widget,Gadgets,1,20.00,0.00,Cancelled
                A3,2026-10-02,Gadget,Gadgets,1,30.00,5.00,Returned
                A4,2026-11-01,Sprocket,Tools,3,15.50,1.50,paid
                A1,2026-10-01,Widget,Gadgets,2,10.00,2.00,Completed
                BAD,2026-13-01,Broken,Tools,1,10.00,0.00,Completed
                """,
            )

            result = run_pipeline(
                raw_dir,
                out_dir,
                with_charts=False,
                with_pandas_compare=False,
                export_excel=False,
            )

            # A1: gross 20.00, disc 2.00, net 18.00 (included)
            # A2: cancelled (excluded)
            # A3: returned (excluded by default)
            # A4: gross 46.50, disc 1.50, net 45.00 (included)
            self.assertEqual(result.overall["total_valid_orders"], 4)
            self.assertEqual(result.overall["revenue_orders"], 2)
            self.assertEqual(result.overall["cancelled_orders"], 1)
            self.assertEqual(result.overall["returned_orders"], 1)
            self.assertEqual(result.overall["gross_sales"], Decimal("66.50"))
            self.assertEqual(result.overall["discounts"], Decimal("3.50"))
            self.assertEqual(result.overall["net_sales"], Decimal("63.00"))
            self.assertEqual(result.overall["returned_net_sales_reference"], Decimal("25.00"))
            self.assertTrue(result.reconciled)

            # Duplicate and error reporting
            self.assertEqual(len(result.duplicates), 1)
            self.assertEqual(result.duplicates[0].order_id, "A1")
            self.assertEqual(len(result.errors), 1)
            self.assertEqual(result.errors[0].row_number, 7)
            self.assertIn("Invalid order_date", result.errors[0].reason)

            # Re-run with returned_policy='include'
            result_inc = run_pipeline(
                raw_dir,
                out_dir,
                returned_policy="include",
                with_charts=False,
                with_pandas_compare=False,
                export_excel=False,
            )
            self.assertEqual(result_inc.overall["net_sales"], Decimal("88.00"))
            self.assertEqual(result_inc.overall["revenue_orders"], 3)
            self.assertTrue(result_inc.reconciled)

    def test_idempotency_running_twice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_dir = tmp_path / "raw"
            out_dir = tmp_path / "out"
            raw_dir.mkdir()

            self._write_csv(
                raw_dir / "orders.csv",
                """
                order_id,order_date,product,category,quantity,unit_price,discount,order_status
                O1,2026-10-01,Mouse,Electronics,2,25.00,5.00,Completed
                O2,2026-10-02,Keyboard,Electronics,1,75.00,0.00,Shipped
                """,
            )

            run_pipeline(raw_dir, out_dir, with_charts=False, export_excel=False)
            first_cleaned = (out_dir / "cleaned_orders.csv").read_text(encoding="utf-8")
            first_overall = (out_dir / "summary_overall.csv").read_text(encoding="utf-8")

            run_pipeline(raw_dir, out_dir, with_charts=False, export_excel=False)
            second_cleaned = (out_dir / "cleaned_orders.csv").read_text(encoding="utf-8")
            second_overall = (out_dir / "summary_overall.csv").read_text(encoding="utf-8")

            self.assertEqual(first_cleaned, second_cleaned)
            self.assertEqual(first_overall, second_overall)

            with (out_dir / "cleaned_orders.csv").open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 2)

    def test_missing_directory_and_bad_headers_and_empty_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            missing_dir = tmp_path / "does_not_exist"
            out_dir = tmp_path / "out"

            res_missing = run_pipeline(
                missing_dir, out_dir, with_charts=False, with_pandas_compare=False, export_excel=False
            )
            self.assertEqual(len(res_missing.errors), 1)
            self.assertEqual(res_missing.errors[0].row_number, "FILE")

            raw_dir = tmp_path / "raw"
            raw_dir.mkdir()
            (raw_dir / "empty.csv").write_text("", encoding="utf-8")
            self._write_csv(raw_dir / "bad.csv", "a,b,c\n1,2,3")

            res_bad = run_pipeline(
                raw_dir, out_dir, with_charts=False, with_pandas_compare=False, export_excel=False
            )
            self.assertEqual(res_bad.files_processed, 0)
            self.assertEqual(res_bad.files_skipped, 2)
            self.assertEqual(len(res_bad.errors), 2)

    def test_extra_columns_and_bad_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_dir = tmp_path / "raw"
            out_dir = tmp_path / "out"
            raw_dir.mkdir()

            self._write_csv(
                raw_dir / "extra.csv",
                """
                order_id,order_date,product,category,quantity,unit_price,discount,order_status
                E1,2026-10-01,Widget, Pro,Gadgets,1,10.00,0.00,Completed
                """,
            )
            (raw_dir / "binary.csv").write_bytes(b"\xff\xfe\x00\x01")

            res = run_pipeline(
                raw_dir, out_dir, with_charts=False, with_pandas_compare=False, export_excel=False
            )
            self.assertEqual(res.files_skipped, 1)
            self.assertEqual(len(res.cleaned_orders), 0)
            reasons = " | ".join(e.reason for e in res.errors)
            self.assertIn("Unexpected extra column values", reasons)
            self.assertIn("Could not read file", reasons)

    def test_top_5_products_and_cli_execution(self) -> None:
        from sales_reporter.cli import main as cli_main

        project_root = Path(__file__).resolve().parent.parent
        raw_dir = project_root / "data" / "raw"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            log_file = out_dir / "test_pipeline.log"
            exit_code = cli_main(
                [
                    "--input",
                    str(raw_dir),
                    "--output",
                    str(out_dir),
                    "--log-file",
                    str(log_file),
                    "--no-charts",
                    "--no-excel",
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertTrue(log_file.exists())
            with (out_dir / "top_5_products.csv").open(encoding="utf-8") as fh:
                top_rows = list(csv.DictReader(fh))
            self.assertEqual(len(top_rows), 5)
            nets = [Decimal(r["net_sales"]) for r in top_rows]
            self.assertEqual(nets, sorted(nets, reverse=True))

    def test_pandas_comparison_matches_decimal(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        raw_dir = project_root / "data" / "raw"
        with tempfile.TemporaryDirectory() as tmp:
            result = run_pipeline(
                raw_dir,
                Path(tmp),
                with_charts=False,
                with_pandas_compare=True,
                export_excel=False,
            )
            self.assertTrue(result.reconciled)
            for row in result.pandas_comparison:
                self.assertEqual(row["matches"], "yes", f"Mismatch in {row}")


if __name__ == "__main__":
    unittest.main()

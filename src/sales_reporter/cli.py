"""Command-line interface for the Sales Data Analysis & Reporting Tool."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .pipeline import run_pipeline


def _configure_logging(log_file: Path | None, verbose: bool) -> logging.FileHandler | None:
    file_handler: logging.FileHandler | None = None
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
        handlers.append(file_handler)

    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        handlers=handlers,
        force=True,
    )
    return file_handler


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sales-report",
        description="Clean, validate, aggregate, and report daily marketplace sales CSV files.",
    )
    parser.add_argument(
        "--input",
        "-i",
        default="data/raw",
        help="Input directory containing raw CSV files, or a single CSV file (default: data/raw).",
    )
    parser.add_argument(
        "--output",
        "-o",
        default="output",
        help="Output directory for cleaned CSV, error/duplicate reports, summaries, and charts (default: output).",
    )
    parser.add_argument(
        "--log-file",
        default="output/pipeline.log",
        help="Path to write the pipeline log file (default: output/pipeline.log).",
    )
    parser.add_argument(
        "--date-order",
        choices=("dmy", "mdy"),
        default="dmy",
        help="Preferred order for ambiguous numeric dates like 05/06/2026 (default: dmy).",
    )
    parser.add_argument(
        "--returned-policy",
        choices=("exclude", "include"),
        default="exclude",
        help="Whether to exclude (default) or include returned orders in revenue totals.",
    )
    parser.add_argument(
        "--no-charts",
        action="store_true",
        help="Skip generating matplotlib PNG charts.",
    )
    parser.add_argument(
        "--no-pandas",
        action="store_true",
        help="Skip optional pandas reconciliation comparison.",
    )
    parser.add_argument(
        "--no-excel",
        action="store_true",
        help="Skip optional Excel (.xlsx) workbook export.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    log_path = Path(args.log_file) if args.log_file else None
    file_handler = _configure_logging(log_path, args.verbose)

    try:
        result = run_pipeline(
            input_path=args.input,
            output_dir=args.output,
            date_order=args.date_order,
            returned_policy=args.returned_policy,
            with_charts=not args.no_charts,
            with_pandas_compare=not args.no_pandas,
            export_excel=not args.no_excel,
        )
    finally:
        if file_handler is not None:
            logging.getLogger().removeHandler(file_handler)
            file_handler.close()

    print("\n=== Sales Reporting Summary ===")
    print(f"Files processed : {result.files_processed} (skipped: {result.files_skipped})")
    print(f"Valid orders    : {result.overall['total_valid_orders']}")
    print(f"Revenue orders  : {result.overall['revenue_orders']}")
    print(f"Cancelled       : {result.overall['cancelled_orders']} (excluded from revenue)")
    print(
        f"Returned        : {result.overall['returned_orders']} "
        f"(policy: {result.returned_policy}, ref value: ${result.overall['returned_net_sales_reference']:.2f})"
    )
    print(f"Duplicates      : {len(result.duplicates)}")
    print(f"Invalid rows    : {len(result.errors)}")
    print(f"Gross sales     : ${result.overall['gross_sales']:.2f}")
    print(f"Discounts       : ${result.overall['discounts']:.2f}")
    print(f"Net sales       : ${result.overall['net_sales']:.2f}")
    print(f"Reconciled      : {result.overall['reconciled']}")
    print(f"Outputs written : {len(result.written_files)} files -> {Path(args.output).resolve()}")
    return 0 if result.reconciled else 1


if __name__ == "__main__":
    raise SystemExit(main())

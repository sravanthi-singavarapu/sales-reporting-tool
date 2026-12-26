# Sales Data Analysis & Reporting Tool

A repeatable Python data-processing pipeline that imports daily marketplace order CSV files with inconsistent column names and date formats, validates every row, deduplicates order IDs, computes exact `Decimal` sales totals, and exports trustworthy management reports.

## Features

- **Flexible CSV ingestion**: Imports one or more CSV files and maps common marketplace header aliases (e.g., `OrderNo`, `TxnDate`, `Item`, `Dept`, `Qty`, `Price`, `Disc`, `State`) to canonical columns.
- **Data cleaning & normalization**:
  - Parses multiple date formats (`YYYY-MM-DD`, `YYYY/MM/DD`, `DD/MM/YYYY`, `DD-MM-YYYY`, `11-Nov-2026`, `Nov 03 2026`, ISO timestamps).
  - Trims and collapses extra whitespace in text fields; normalizes category casing.
  - Strips currency symbols (`$`, `€`, `£`, `₹`) and thousands commas; parses whole-number quantities and exact `Decimal` amounts.
  - Standardizes order statuses (`paid`, `shipped`, `fulfilled`, `delivered`, `complete` → `completed`; `canceled`, `void` → `cancelled`; `refund`, `refunded`, `return` → `returned`; `processing`, `open`, `on hold` → `pending`).
- **Validation & error reporting**: Missing files, empty files, missing required columns, invalid dates, non-numeric values, non-positive quantities, negative prices/discounts, excessive discounts (`discount > gross_sales`), and unknown statuses are captured in `error_report.csv` with source file, row number, reason, and raw row JSON.
- **Duplicate protection**: Duplicate `order_id` values across or within files are never counted twice. The first valid record is kept; subsequent duplicates are logged to `duplicate_report.csv`.
- **Reconciled aggregations**: Generates daily, monthly, product, category, overall KPI, and top 5 products summaries using exact `Decimal` arithmetic.
- **Repeatable & safe**: Raw input files are never modified. All output files are overwritten deterministically on each run so running the tool twice never creates duplicate records.
- **Optional stretch goals**:
  - `pandas` cross-check (`pandas_comparison.csv`) verifying parity with the pure-Python `Decimal` engine.
  - `matplotlib` charts (`chart_monthly_sales.png`, `chart_category_contribution.png`).
  - Optional Excel workbook export (`management_report.xlsx`) when `openpyxl` is installed.
  - Full CLI with `--input`, `--output`, `--log-file`, `--date-order`, and `--returned-policy`.

## Business Rules & Accounting Policies

### Rounding Rule
All monetary calculations use Python's `decimal.Decimal` with `ROUND_HALF_UP` quantized to 2 decimal places (`0.01`):
- `gross_sales = round_money(quantity * unit_price)`
- `discount = round_money(discount)`
- `net_sales = round_money(gross_sales - discount)`

### Cancelled Orders
- **Always excluded** from gross sales, discounts, net sales, units sold, and `revenue_orders`.
- Retained in `cleaned_orders.csv` with `revenue_included = no` and counted in `cancelled_orders` for auditability.

### Returned Orders
- **Excluded from revenue by default** (`--returned-policy exclude`), consistent with conservative small-business sales reporting.
- Their net sales value is still tracked separately as `returned_net_sales_reference` in `summary_overall.csv` and `returned_net_sales` in every breakdown table so the owner can see the exact return impact.
- Pass `--returned-policy include` if you want to include returned orders in revenue totals.

### Pending Orders
- Valid `pending` orders (e.g., `processing`, `open`, `on hold`) are **included** in revenue totals and counted separately in `pending_orders` across all summaries for visibility.

### Pure-Python `Decimal` vs `pandas`
- All authoritative totals use exact `Decimal` arithmetic (`ROUND_HALF_UP`).
- `pandas_comparison.csv` cross-checks the same cleaned orders using `pandas` (`float64` internally) and confirms parity (`difference = 0.00`).

## Project Structure

```text
sales-reporting-tool/
├── data/raw/                   # Sample raw marketplace CSVs (never modified)
│   ├── marketplace_a_orders.csv
│   ├── marketplace_b_orders.csv
│   ├── empty_file.csv
│   └── bad_headers.csv
├── output/                     # Generated reports, charts, and pipeline.log
├── src/sales_reporter/
│   ├── models.py               # Dataclasses & Decimal round_money helper
│   ├── normalizer.py           # Header aliases, date/money/status parsers
│   ├── validator.py            # Row validation & duplicate detection
│   ├── aggregator.py           # Pure-Python Decimal aggregations & reconciliation
│   ├── pandas_compare.py       # Optional pandas comparison
│   ├── charts.py               # Optional matplotlib charts
│   ├── exporter.py             # CSV & optional Excel exporter
│   ├── pipeline.py             # Main orchestration pipeline
│   └── cli.py                  # argparse CLI & logging
├── tests/
│   └── test_sales_reporter.py  # Automated unit & integration tests
├── run_pipeline.py             # Zero-install entry point
├── pyproject.toml
└── requirements.txt
```

## Quick Start

### Run the pipeline on sample data
```powershell
python run_pipeline.py --input data/raw --output output --log-file output/pipeline.log
```

### Common CLI options
```powershell
# Use month/day/year preference for ambiguous dates like 05/06/2026
python run_pipeline.py --input data/raw --output output --date-order mdy

# Include returned orders in revenue totals
python run_pipeline.py --input data/raw --output output --returned-policy include

# Disable optional charts or pandas check
python run_pipeline.py --input data/raw --output output --no-charts --no-pandas
```

### Run automated tests
```powershell
python -m unittest discover -s tests -v
```

### Launch the secure local web dashboard
```powershell
python run_web.py
```
Then open **http://127.0.0.1:8000** in your browser and sign in with `admin` and the auto-generated session password printed in the terminal (or set `SALES_WEB_USER` / `SALES_WEB_PASSWORD` first).

Built-in web security features:
- `scrypt` password hashing (never stores plaintext passwords)
- `HttpOnly` + `SameSite=Strict` CSPRNG session cookies
- Per-session CSRF token validation (`X-CSRF-Token`, constant-time comparison)
- Login rate limiting (lockout after 5 failed attempts)
- Strict HTTP security headers (`Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`)
- Safe DOM rendering (zero `innerHTML` with untrusted CSV values)
- Strict `.csv` upload allowlist, 5 MB/file cap, isolated temp workspaces, and allowlisted report downloads

### Optional dependencies
Core processing requires only Python's standard library. For stretch features:
```powershell
pip install -r requirements.txt
```

## Output Files

| File | Description |
| --- | --- |
| `cleaned_orders.csv` | All valid, normalized, deduplicated orders with `revenue_included` flag |
| `error_report.csv` | Invalid rows, empty files, and bad-header files with row number & reason |
| `duplicate_report.csv` | Skipped duplicate `order_id` records with reference to the kept row |
| `summary_overall.csv` | Executive KPIs, reconciliation check, and returned-order reference total |
| `summary_by_day.csv` | Daily orders, units, gross, discounts, and net sales |
| `summary_by_month.csv` | Monthly orders, units, gross, discounts, and net sales |
| `summary_by_product.csv` | Product performance sorted by net sales descending |
| `summary_by_category.csv` | Category performance sorted by net sales descending |
| `top_5_products.csv` | Top 5 products by net sales |
| `management_report.csv` | Consolidated single-file report containing all summary sections |
| `management_report.xlsx` | Multi-sheet Excel workbook (created automatically if `openpyxl` is installed) |
| `pandas_comparison.csv` | Parity check comparing pure-Python `Decimal` totals vs `pandas` |
| `chart_monthly_sales.png` | Monthly Gross vs Net Sales bar chart |
| `chart_category_contribution.png` | Category share pie chart & net sales bar chart |
| `pipeline.log` | Timestamped execution log |

## How to Open This Project in Your Workspace

1. In Antigravity / VS Code, go to **File → Open Folder...** (or click the Workspace selector).
2. Select:
   ```text
   C:\Users\cheta\.gemini\antigravity\scratch\sales-reporting-tool
   ```
3. Once open, open the integrated terminal and run `python run_pipeline.py` or `python -m unittest discover -s tests -v`.

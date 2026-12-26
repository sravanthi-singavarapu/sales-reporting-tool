"""Optional pandas comparison against the pure-Python Decimal aggregation."""

from __future__ import annotations

import logging
from decimal import Decimal

from .models import OrderRecord, round_money

LOGGER = logging.getLogger(__name__)


def compare_with_pandas(
    orders: list[OrderRecord],
    overall_decimal: dict[str, object],
) -> list[dict[str, object]]:
    """Recompute key metrics with pandas and compare against pure-Python Decimal totals."""
    try:
        import pandas as pd
    except ImportError:
        LOGGER.info("pandas not installed; skipping pandas comparison.")
        return []

    if not orders:
        return []

    df = pd.DataFrame(
        [
            {
                "order_id": o.order_id,
                "order_month": o.order_date.strftime("%Y-%m"),
                "category": o.category,
                "product": o.product,
                "quantity": o.quantity,
                "gross_sales": float(o.gross_sales),
                "discount": float(o.discount),
                "net_sales": float(o.net_sales),
                "revenue_included": o.revenue_included,
            }
            for o in orders
        ]
    )

    rev_df = df[df["revenue_included"]]
    comparisons: list[tuple[str, Decimal, Decimal]] = [
        (
            "gross_sales",
            overall_decimal["gross_sales"],  # type: ignore[arg-type]
            round_money(Decimal(str(rev_df["gross_sales"].sum()))),
        ),
        (
            "discounts",
            overall_decimal["discounts"],  # type: ignore[arg-type]
            round_money(Decimal(str(rev_df["discount"].sum()))),
        ),
        (
            "net_sales",
            overall_decimal["net_sales"],  # type: ignore[arg-type]
            round_money(Decimal(str(rev_df["net_sales"].sum()))),
        ),
    ]

    rows: list[dict[str, object]] = []
    for metric, dec_val, pd_val in comparisons:
        diff = round_money(dec_val - pd_val)
        rows.append(
            {
                "metric": metric,
                "pure_python_decimal": dec_val,
                "pandas_value": pd_val,
                "difference": diff,
                "matches": "yes" if diff == Decimal("0.00") else "no",
            }
        )

    rows.append(
        {
            "metric": "revenue_orders",
            "pure_python_decimal": int(overall_decimal["revenue_orders"]),  # type: ignore[arg-type]
            "pandas_value": int(len(rev_df)),
            "difference": int(overall_decimal["revenue_orders"]) - int(len(rev_df)),  # type: ignore[arg-type]
            "matches": "yes" if int(overall_decimal["revenue_orders"]) == int(len(rev_df)) else "no",  # type: ignore[arg-type]
        }
    )
    rows.append(
        {
            "metric": "total_units_sold",
            "pure_python_decimal": int(overall_decimal["total_units_sold"]),  # type: ignore[arg-type]
            "pandas_value": int(rev_df["quantity"].sum()),
            "difference": int(overall_decimal["total_units_sold"]) - int(rev_df["quantity"].sum()),  # type: ignore[arg-type]
            "matches": "yes"
            if int(overall_decimal["total_units_sold"]) == int(rev_df["quantity"].sum())  # type: ignore[arg-type]
            else "no",
        }
    )
    return rows

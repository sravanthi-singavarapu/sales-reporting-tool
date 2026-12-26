"""Pure-Python Decimal aggregation and reconciliation engine."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Callable

from .models import ZERO, OrderRecord, round_money


def _aggregate_group(
    orders: list[OrderRecord],
    key_name: str,
    key_fn: Callable[[OrderRecord], str],
    sort_by_net_desc: bool = False,
) -> list[dict[str, object]]:
    """Aggregate orders by a grouping key using exact Decimal arithmetic."""
    buckets: dict[str, dict[str, object]] = defaultdict(
        lambda: {
            "total_orders": 0,
            "revenue_orders": 0,
            "cancelled_orders": 0,
            "returned_orders": 0,
            "pending_orders": 0,
            "units_sold": 0,
            "gross_sales": ZERO,
            "discounts": ZERO,
            "net_sales": ZERO,
            "returned_net_sales": ZERO,
        }
    )

    for order in orders:
        key = key_fn(order)
        b = buckets[key]
        b["total_orders"] = int(b["total_orders"]) + 1  # type: ignore[arg-type]

        if order.order_status == "cancelled":
            b["cancelled_orders"] = int(b["cancelled_orders"]) + 1  # type: ignore[arg-type]
        elif order.order_status == "returned":
            b["returned_orders"] = int(b["returned_orders"]) + 1  # type: ignore[arg-type]
            b["returned_net_sales"] = round_money(
                b["returned_net_sales"] + order.net_sales  # type: ignore[operator]
            )
        elif order.order_status == "pending":
            b["pending_orders"] = int(b["pending_orders"]) + 1  # type: ignore[arg-type]

        if order.revenue_included:
            b["revenue_orders"] = int(b["revenue_orders"]) + 1  # type: ignore[arg-type]
            b["units_sold"] = int(b["units_sold"]) + order.quantity  # type: ignore[arg-type]
            b["gross_sales"] = round_money(b["gross_sales"] + order.gross_sales)  # type: ignore[operator]
            b["discounts"] = round_money(b["discounts"] + order.discount)  # type: ignore[operator]
            b["net_sales"] = round_money(b["net_sales"] + order.net_sales)  # type: ignore[operator]

    rows: list[dict[str, object]] = []
    for key, b in buckets.items():
        rows.append(
            {
                key_name: key,
                "total_orders": b["total_orders"],
                "revenue_orders": b["revenue_orders"],
                "cancelled_orders": b["cancelled_orders"],
                "returned_orders": b["returned_orders"],
                "pending_orders": b["pending_orders"],
                "units_sold": b["units_sold"],
                "gross_sales": b["gross_sales"],
                "discounts": b["discounts"],
                "net_sales": b["net_sales"],
                "returned_net_sales": b["returned_net_sales"],
            }
        )

    if sort_by_net_desc:
        rows.sort(key=lambda r: (-r["net_sales"], str(r[key_name])))  # type: ignore[operator]
    else:
        rows.sort(key=lambda r: str(r[key_name]))
    return rows


def compute_summaries(
    orders: list[OrderRecord],
    error_count: int,
    duplicate_count: int,
    returned_policy: str = "exclude",
) -> dict[str, object]:
    """Compute overall KPIs, day/month/product/category summaries, and top 5 products."""
    by_day = _aggregate_group(orders, "order_date", lambda o: o.order_date.isoformat())
    by_month = _aggregate_group(orders, "order_month", lambda o: o.order_date.strftime("%Y-%m"))
    by_product = _aggregate_group(orders, "product", lambda o: o.product, sort_by_net_desc=True)
    by_category = _aggregate_group(orders, "category", lambda o: o.category, sort_by_net_desc=True)
    top_5_products = by_product[:5]

    total_gross = ZERO
    total_discounts = ZERO
    total_net = ZERO
    returned_net_value = ZERO
    revenue_orders = 0
    cancelled_orders = 0
    returned_orders = 0
    pending_orders = 0
    completed_orders = 0
    total_units_sold = 0

    for order in orders:
        if order.order_status == "cancelled":
            cancelled_orders += 1
        elif order.order_status == "returned":
            returned_orders += 1
            returned_net_value = round_money(returned_net_value + order.net_sales)
        elif order.order_status == "pending":
            pending_orders += 1
        elif order.order_status == "completed":
            completed_orders += 1

        if order.revenue_included:
            revenue_orders += 1
            total_units_sold += order.quantity
            total_gross = round_money(total_gross + order.gross_sales)
            total_discounts = round_money(total_discounts + order.discount)
            total_net = round_money(total_net + order.net_sales)

    # Reconciliation checks: daily, monthly, product, and category sums must match overall totals
    day_gross_sum = sum((r["gross_sales"] for r in by_day), ZERO)  # type: ignore[arg-type]
    day_disc_sum = sum((r["discounts"] for r in by_day), ZERO)  # type: ignore[arg-type]
    day_net_sum = sum((r["net_sales"] for r in by_day), ZERO)  # type: ignore[arg-type]
    month_gross_sum = sum((r["gross_sales"] for r in by_month), ZERO)  # type: ignore[arg-type]
    month_disc_sum = sum((r["discounts"] for r in by_month), ZERO)  # type: ignore[arg-type]
    month_net_sum = sum((r["net_sales"] for r in by_month), ZERO)  # type: ignore[arg-type]
    product_net_sum = sum((r["net_sales"] for r in by_product), ZERO)  # type: ignore[arg-type]
    category_net_sum = sum((r["net_sales"] for r in by_category), ZERO)  # type: ignore[arg-type]
    reconciled = (
        round_money(day_gross_sum) == total_gross
        and round_money(day_disc_sum) == total_discounts
        and round_money(day_net_sum) == total_net
        and round_money(month_gross_sum) == total_gross
        and round_money(month_disc_sum) == total_discounts
        and round_money(month_net_sum) == total_net
        and round_money(product_net_sum) == total_net
        and round_money(category_net_sum) == total_net
        and round_money(total_gross - total_discounts) == total_net
    )

    avg_order_value = (
        round_money(total_net / Decimal(revenue_orders)) if revenue_orders > 0 else ZERO
    )

    overall: dict[str, object] = {
        "total_valid_orders": len(orders),
        "revenue_orders": revenue_orders,
        "completed_orders": completed_orders,
        "pending_orders": pending_orders,
        "cancelled_orders": cancelled_orders,
        "returned_orders": returned_orders,
        "returned_policy": returned_policy,
        "duplicate_orders_skipped": duplicate_count,
        "invalid_rows_reported": error_count,
        "total_units_sold": total_units_sold,
        "gross_sales": total_gross,
        "discounts": total_discounts,
        "net_sales": total_net,
        "returned_net_sales_reference": returned_net_value,
        "average_order_value": avg_order_value,
        "reconciled": "yes" if reconciled else "no",
    }

    return {
        "overall": overall,
        "by_day": by_day,
        "by_month": by_month,
        "by_product": by_product,
        "by_category": by_category,
        "top_5_products": top_5_products,
        "reconciled": reconciled,
    }

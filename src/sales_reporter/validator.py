"""Row-level validation and duplicate order ID tracking."""

from __future__ import annotations

import json
from typing import Any

from .models import (
    REVENUE_STATUSES_ALWAYS_EXCLUDED,
    RETURNED_STATUS,
    DuplicateRecord,
    ErrorRecord,
    OrderRecord,
    round_money,
)
from .normalizer import (
    clean_text,
    normalize_category,
    normalize_product,
    normalize_status,
    parse_date,
    parse_money,
    parse_quantity,
)


def is_revenue_included(order_status: str, returned_policy: str) -> bool:
    """Determine whether an order's revenue should be counted in sales totals.

    Business rules:
    - Cancelled orders are ALWAYS excluded from revenue.
    - Returned orders are excluded by default (`returned_policy == "exclude"`),
      and can optionally be included (`returned_policy == "include"`) for gross
      analysis while still being tracked separately in summaries.
    """
    if order_status in REVENUE_STATUSES_ALWAYS_EXCLUDED:
        return False
    if order_status == RETURNED_STATUS and returned_policy == "exclude":
        return False
    return True


def serialize_raw_row(raw_row: dict[Any, Any]) -> str:
    """Serialize a CSV row dict safely for error and duplicate reports."""
    safe = {str(k): ("" if v is None else str(v)) for k, v in raw_row.items() if k is not None}
    return json.dumps(safe, ensure_ascii=False)


def validate_and_build_order(
    raw_row: dict[str, str],
    header_map: dict[str, str],
    source_file: str,
    row_number: int,
    seen_orders: dict[str, tuple[str, int]],
    date_order: str = "dmy",
    returned_policy: str = "exclude",
) -> tuple[OrderRecord | None, ErrorRecord | None, DuplicateRecord | None]:
    """Validate and normalize a single CSV row.

    Returns a 3-tuple of (order, error, duplicate) where exactly one is non-None.
    """
    raw_json = serialize_raw_row(raw_row)
    reasons: list[str] = []

    def get(canonical_col: str) -> str:
        return raw_row.get(header_map[canonical_col], "")

    # 0. Check for unexpected extra columns (e.g., unescaped commas)
    extra_cols = raw_row.get(None)  # type: ignore[arg-type]
    if extra_cols:
        reasons.append(f"Unexpected extra column values: {extra_cols}")

    # 1. Required text fields
    order_id = clean_text(get("order_id"))
    if not order_id:
        reasons.append("Missing order_id")

    product = normalize_product(get("product"))
    if not product:
        reasons.append("Missing product")

    category = normalize_category(get("category"))
    if not category:
        reasons.append("Missing category")

    # 2. Order date
    order_date = None
    try:
        order_date = parse_date(get("order_date"), date_order=date_order)
    except ValueError as exc:
        reasons.append(str(exc))

    # 3. Quantity, unit_price, discount
    quantity = None
    try:
        quantity = parse_quantity(get("quantity"))
    except ValueError as exc:
        reasons.append(str(exc))

    unit_price = None
    try:
        unit_price = parse_money(get("unit_price"), "unit_price")
        if unit_price < 0:
            reasons.append(f"unit_price cannot be negative: {unit_price:.2f}")
    except ValueError as exc:
        reasons.append(str(exc))

    discount = None
    try:
        discount = parse_money(get("discount"), "discount", default_zero=True)
        if discount < 0:
            reasons.append(f"discount cannot be negative: {discount:.2f}")
    except ValueError as exc:
        reasons.append(str(exc))

    # 4. Order status
    order_status = None
    try:
        order_status = normalize_status(get("order_status"))
    except ValueError as exc:
        reasons.append(str(exc))

    # 5. Cross-field business check: discount <= gross_sales
    gross_sales = None
    net_sales = None
    if quantity is not None and unit_price is not None and unit_price >= 0 and discount is not None and discount >= 0:
        gross_sales = round_money(unit_price * quantity)
        if discount > gross_sales:
            reasons.append(
                f"discount ({discount:.2f}) exceeds gross_sales ({gross_sales:.2f})"
            )
        else:
            net_sales = round_money(gross_sales - discount)

    if reasons:
        return None, ErrorRecord(
            source_file=source_file,
            row_number=row_number,
            reason="; ".join(reasons),
            raw_row=raw_json,
        ), None

    # 6. Duplicate order_id detection (only after row is valid so a malformed duplicate
    #    doesn't shadow a valid record)
    if order_id in seen_orders:
        kept_file, kept_row = seen_orders[order_id]
        return None, None, DuplicateRecord(
            order_id=order_id,
            source_file=source_file,
            row_number=row_number,
            kept_source_file=kept_file,
            kept_row_number=kept_row,
            raw_row=raw_json,
        )

    assert order_date is not None
    assert quantity is not None
    assert unit_price is not None
    assert discount is not None
    assert order_status is not None
    assert gross_sales is not None
    assert net_sales is not None

    seen_orders[order_id] = (source_file, row_number)
    included = is_revenue_included(order_status, returned_policy)

    return OrderRecord(
        order_id=order_id,
        order_date=order_date,
        product=product,
        category=category,
        quantity=quantity,
        unit_price=unit_price,
        discount=discount,
        order_status=order_status,
        gross_sales=gross_sales,
        net_sales=net_sales,
        revenue_included=included,
        source_file=source_file,
        source_row=row_number,
    ), None, None

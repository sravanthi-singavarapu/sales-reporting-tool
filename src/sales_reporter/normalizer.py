"""Normalization utilities for headers, dates, text, numerics, and statuses."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .models import round_money

# Canonical header -> recognized aliases (all lowercased, stripped, normalized)
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "order_id": (
        "order_id",
        "orderid",
        "order_no",
        "order_number",
        "orderno",
        "order",
        "txn_id",
        "transaction_id",
    ),
    "order_date": (
        "order_date",
        "orderdate",
        "date",
        "txn_date",
        "txndate",
        "transaction_date",
        "sale_date",
        "purchase_date",
    ),
    "product": (
        "product",
        "product_name",
        "productname",
        "item",
        "item_name",
        "itemname",
        "sku_name",
        "title",
    ),
    "category": (
        "category",
        "cat",
        "dept",
        "department",
        "product_category",
        "item_category",
        "group",
    ),
    "quantity": (
        "quantity",
        "qty",
        "units",
        "count",
        "num_items",
        "item_qty",
    ),
    "unit_price": (
        "unit_price",
        "unitprice",
        "price",
        "item_price",
        "rate",
        "unit_cost",
    ),
    "discount": (
        "discount",
        "disc",
        "discount_amount",
        "promo_discount",
        "rebate",
        "markdown",
    ),
    "order_status": (
        "order_status",
        "orderstatus",
        "status",
        "state",
        "fulfillment_status",
    ),
}

_ALIAS_TO_CANONICAL: dict[str, str] = {}
for canonical, aliases in COLUMN_ALIASES.items():
    for alias in aliases:
        _ALIAS_TO_CANONICAL[alias] = canonical

STATUS_ALIASES: dict[str, str] = {
    "completed": "completed",
    "complete": "completed",
    "paid": "completed",
    "fulfilled": "completed",
    "delivered": "completed",
    "shipped": "completed",
    "closed": "completed",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "cancel": "cancelled",
    "void": "cancelled",
    "voided": "cancelled",
    "returned": "returned",
    "return": "returned",
    "refunded": "returned",
    "refund": "returned",
    "pending": "pending",
    "processing": "pending",
    "open": "pending",
    "awaiting": "pending",
    "on hold": "pending",
}

CURRENCY_CLEAN_RE = re.compile(r"[^\d.\-+()]")
HEADER_NORM_RE = re.compile(r"[^a-z0-9]+")
WHITESPACE_RE = re.compile(r"\s+")

_DMY_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%B %d, %Y",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%d %H:%M:%S",
)

_MDY_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%B %d, %Y",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%d %H:%M:%S",
)


def normalize_header_key(raw_header: str) -> str:
    """Normalize a raw CSV header name for alias lookup."""
    cleaned = raw_header.lstrip("\ufeff").strip().lower()
    cleaned = HEADER_NORM_RE.sub("_", cleaned).strip("_")
    return cleaned


def map_headers(raw_headers: list[str]) -> tuple[dict[str, str], list[str]]:
    """Map raw CSV headers to canonical column names.

    Returns (canonical_to_raw_mapping, missing_canonical_columns).
    """
    canonical_to_raw: dict[str, str] = {}
    for raw in raw_headers:
        if raw is None:
            continue
        key = normalize_header_key(raw)
        # Try exact underscore form and collapsed form
        canonical = _ALIAS_TO_CANONICAL.get(key) or _ALIAS_TO_CANONICAL.get(
            key.replace("_", "")
        )
        if canonical and canonical not in canonical_to_raw:
            canonical_to_raw[canonical] = raw

    missing = [col for col in COLUMN_ALIASES if col not in canonical_to_raw]
    return canonical_to_raw, missing


def clean_text(value: str | None) -> str:
    """Trim leading/trailing whitespace and collapse internal whitespace."""
    if value is None:
        return ""
    return WHITESPACE_RE.sub(" ", value.strip())


def normalize_category(value: str | None) -> str:
    """Normalize category casing consistently while preserving ampersands."""
    text = clean_text(value)
    if not text:
        return ""
    # Title-case each word while leaving "&" intact
    return " ".join(part if part == "&" else part.capitalize() for part in text.split(" "))


def normalize_product(value: str | None) -> str:
    """Trim and collapse whitespace in product names without mangling acronyms (e.g. USB-C)."""
    return clean_text(value)


def normalize_status(value: str | None) -> str:
    """Standardize order status strings; raises ValueError if unrecognized."""
    text = clean_text(value).lower()
    if not text:
        raise ValueError("Missing order_status")
    canonical = STATUS_ALIASES.get(text)
    if canonical is None:
        raise ValueError(f"Unrecognized order_status: '{clean_text(value)}'")
    return canonical


def parse_date(value: str | None, date_order: str = "dmy") -> date:
    """Parse common marketplace date strings into a datetime.date object."""
    text = clean_text(value)
    if not text:
        raise ValueError("Missing order_date")

    formats = _DMY_DATE_FORMATS if date_order.lower() == "dmy" else _MDY_DATE_FORMATS
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Invalid order_date format: '{text}'")


def parse_money(value: str | None, field_name: str, default_zero: bool = False) -> Decimal:
    """Parse a currency/numeric string into a quantized Decimal.

    Handles currency symbols ($, €, £, ₹), thousands commas, and parentheses negatives.
    """
    text = clean_text(value)
    if not text:
        if default_zero:
            return Decimal("0.00")
        raise ValueError(f"Missing {field_name}")

    is_negative_paren = text.startswith("(") and text.endswith(")")
    cleaned = CURRENCY_CLEAN_RE.sub("", text)
    if is_negative_paren:
        cleaned = "-" + cleaned.strip("()")

    try:
        dec = Decimal(cleaned)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Non-numeric {field_name}: '{text}'") from exc

    if not dec.is_finite():
        raise ValueError(f"Non-finite {field_name}: '{text}'")

    return round_money(dec)


def parse_quantity(value: str | None) -> int:
    """Parse a strictly positive integer quantity."""
    text = clean_text(value)
    if not text:
        raise ValueError("Missing quantity")

    cleaned = text.replace(",", "")
    try:
        dec = Decimal(cleaned)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Non-numeric quantity: '{text}'") from exc

    if not dec.is_finite() or dec != dec.to_integral_value():
        raise ValueError(f"Quantity must be a whole integer: '{text}'")

    qty = int(dec)
    if qty <= 0:
        raise ValueError(f"Quantity must be greater than zero: {qty}")
    return qty

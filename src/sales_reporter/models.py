"""Data models and Decimal money helpers for the sales reporting tool."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

CURRENCY_QUANT = Decimal("0.01")
ZERO = Decimal("0.00")

CANONICAL_COLUMNS: tuple[str, ...] = (
    "order_id",
    "order_date",
    "product",
    "category",
    "quantity",
    "unit_price",
    "discount",
    "order_status",
)

REVENUE_STATUSES_ALWAYS_EXCLUDED = frozenset({"cancelled"})
RETURNED_STATUS = "returned"


def round_money(value: Decimal) -> Decimal:
    """Round a Decimal monetary value to 2 decimal places using ROUND_HALF_UP.

    ROUND_HALF_UP matches standard retail/accounting rounding (e.g., 10.005 -> 10.01).
    """
    return value.quantize(CURRENCY_QUANT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class OrderRecord:
    """Validated, normalized sales order record."""

    order_id: str
    order_date: date
    product: str
    category: str
    quantity: int
    unit_price: Decimal
    discount: Decimal
    order_status: str
    gross_sales: Decimal
    net_sales: Decimal
    revenue_included: bool
    source_file: str
    source_row: int

    def to_csv_dict(self) -> dict[str, str]:
        return {
            "order_id": self.order_id,
            "order_date": self.order_date.isoformat(),
            "order_month": self.order_date.strftime("%Y-%m"),
            "product": self.product,
            "category": self.category,
            "quantity": str(self.quantity),
            "unit_price": f"{self.unit_price:.2f}",
            "discount": f"{self.discount:.2f}",
            "gross_sales": f"{self.gross_sales:.2f}",
            "net_sales": f"{self.net_sales:.2f}",
            "order_status": self.order_status,
            "revenue_included": "yes" if self.revenue_included else "no",
            "source_file": self.source_file,
            "source_row": str(self.source_row),
        }


@dataclass(frozen=True)
class ErrorRecord:
    """Invalid row or file-level validation error captured during ingestion."""

    source_file: str
    row_number: int | str
    reason: str
    raw_row: str

    def to_csv_dict(self) -> dict[str, str]:
        return {
            "source_file": self.source_file,
            "row_number": str(self.row_number),
            "reason": self.reason,
            "raw_row": self.raw_row,
        }


@dataclass(frozen=True)
class DuplicateRecord:
    """Duplicate order ID encountered after an earlier valid record."""

    order_id: str
    source_file: str
    row_number: int
    kept_source_file: str
    kept_row_number: int
    raw_row: str

    def to_csv_dict(self) -> dict[str, str]:
        return {
            "order_id": self.order_id,
            "source_file": self.source_file,
            "row_number": str(self.row_number),
            "kept_source_file": self.kept_source_file,
            "kept_row_number": str(self.kept_row_number),
            "raw_row": self.raw_row,
        }


@dataclass
class PipelineResult:
    """Structured outcome of a full pipeline execution."""

    cleaned_orders: list[OrderRecord] = field(default_factory=list)
    errors: list[ErrorRecord] = field(default_factory=list)
    duplicates: list[DuplicateRecord] = field(default_factory=list)
    files_discovered: int = 0
    files_processed: int = 0
    files_skipped: int = 0
    returned_policy: str = "exclude"
    overall: dict[str, object] = field(default_factory=dict)
    by_day: list[dict[str, object]] = field(default_factory=list)
    by_month: list[dict[str, object]] = field(default_factory=list)
    by_product: list[dict[str, object]] = field(default_factory=list)
    by_category: list[dict[str, object]] = field(default_factory=list)
    top_5_products: list[dict[str, object]] = field(default_factory=list)
    written_files: list[str] = field(default_factory=list)
    pandas_comparison: list[dict[str, object]] = field(default_factory=list)
    reconciled: bool = True

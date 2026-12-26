"""Optional matplotlib chart generation for monthly sales and category contribution."""

from __future__ import annotations

import logging
from pathlib import Path

from .models import PipelineResult

LOGGER = logging.getLogger(__name__)


def generate_charts(output_dir: Path, result: PipelineResult) -> list[str]:
    """Generate PNG charts for monthly net sales and category contribution."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        LOGGER.info("matplotlib not installed; skipping chart generation.")
        return []

    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    # 1. Monthly sales chart (gross vs net)
    if result.by_month:
        months = [str(r["order_month"]) for r in result.by_month]
        gross = [float(r["gross_sales"]) for r in result.by_month]  # type: ignore[arg-type]
        net = [float(r["net_sales"]) for r in result.by_month]  # type: ignore[arg-type]

        x = range(len(months))
        width = 0.36
        fig, ax = plt.subplots(figsize=(9, 5))
        bars_gross = ax.bar([i - width / 2 for i in x], gross, width, label="Gross Sales", color="#64748b")
        bars_net = ax.bar([i + width / 2 for i in x], net, width, label="Net Sales", color="#2563eb")

        ax.set_title("Monthly Sales Summary (Gross vs Net)")
        ax.set_xlabel("Month")
        ax.set_ylabel("Amount ($)")
        ax.set_xticks(list(x))
        ax.set_xticklabels(months)
        ax.legend()
        ax.grid(axis="y", linestyle="--", alpha=0.4)

        for bars in (bars_gross, bars_net):
            for bar in bars:
                h = bar.get_height()
                ax.annotate(
                    f"${h:,.2f}",
                    xy=(bar.get_x() + bar.get_width() / 2, h),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=8,
                )

        fig.tight_layout()
        month_path = output_dir / "chart_monthly_sales.png"
        fig.savefig(month_path, dpi=150)
        plt.close(fig)
        written.append(str(month_path))

    # 2. Category contribution chart
    cat_rows = [r for r in result.by_category if float(r["net_sales"]) > 0]  # type: ignore[arg-type]
    if cat_rows:
        categories = [str(r["category"]) for r in cat_rows]
        net_vals = [float(r["net_sales"]) for r in cat_rows]  # type: ignore[arg-type]

        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.8))
        colors = ["#2563eb", "#0ea5e9", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899"]

        ax1.pie(
            net_vals,
            labels=categories,
            autopct="%1.1f%%",
            startangle=140,
            colors=colors[: len(categories)],
        )
        ax1.set_title("Net Sales Share by Category")

        ax2.barh(categories[::-1], net_vals[::-1], color=colors[: len(categories)][::-1])
        ax2.set_title("Net Sales by Category ($)")
        ax2.set_xlabel("Net Sales ($)")
        ax2.set_xlim(0, max(net_vals) * 1.2)
        ax2.grid(axis="x", linestyle="--", alpha=0.4)
        for idx, val in enumerate(net_vals[::-1]):
            ax2.text(val, idx, f"  ${val:,.2f}", va="center", fontsize=8)

        fig.suptitle("Category Contribution Overview", fontsize=13, fontweight="bold")
        fig.tight_layout()
        cat_path = output_dir / "chart_category_contribution.png"
        fig.savefig(cat_path, dpi=150)
        plt.close(fig)
        written.append(str(cat_path))

    return written

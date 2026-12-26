"""Convenience launcher for the secure localhost web dashboard."""

from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from sales_reporter.web import main

if __name__ == "__main__":
    raise SystemExit(main())

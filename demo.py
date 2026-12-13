"""Deterministic StockGuard demo.

Runs offline on a fixed snapshot and prints the proposal report quoted in
the README. Paper mode only: no keys, no signing, no network, no orders.

Usage:
    python3 demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from stockguard import Position, evaluate, format_report  # noqa: E402


def demo_portfolio() -> tuple:
    """Return the fixed snapshot used by the README and the tests."""
    positions = [
        Position("AAPLx", shares=40, price_usd=232.10, cost_basis_usd=210.00),
        Position("MSFTx", shares=12, price_usd=428.00, cost_basis_usd=415.00),
        Position("NVDAx", shares=55, price_usd=141.80, cost_basis_usd=168.00),
        Position("TSLAx", shares=18, price_usd=342.50, cost_basis_usd=228.00),
    ]
    return positions, 1850.0


def main() -> int:
    positions, cash_usd = demo_portfolio()
    print(format_report(evaluate(positions, cash_usd)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

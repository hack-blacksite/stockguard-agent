"""StockGuard risk rules for tokenized-stock portfolios.

This module is deliberately small, deterministic and offline. It evaluates a
portfolio snapshot and returns human-readable proposals; it never talks to a
network, holds keys, signs transactions or places orders. The autonomous
paper-mode loop in ``agent.py`` consumes the same proposals and simulates
trades locally.

Portfolio JSON format (see ``portfolio.example.json``)::

    {
      "cash_usd": 1850.0,
      "positions": [
        {
          "symbol": "AAPLx",
          "shares": 40,
          "price_usd": 232.10,
          "cost_basis_usd": 210.00
        }
      ]
    }
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Optional, Union

__all__ = [
    "Position",
    "Proposal",
    "Report",
    "Rules",
    "evaluate",
    "format_report",
    "load_portfolio",
]

__version__ = "0.1.0"

_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}
_ACTIONS = {"HOLD", "RAISE_CASH", "REVIEW_EXIT", "TAKE_PROFIT", "TRIM"}


def _number(value: object, name: str) -> float:
    """Return ``value`` as a finite float, rejecting bools and strings."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


@dataclass
class Position:
    """One tokenized-stock position in a portfolio snapshot."""

    symbol: str
    shares: float
    price_usd: float
    cost_basis_usd: float

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise ValueError("symbol must be a non-empty string")
        self.symbol = self.symbol.strip()
        self.shares = _number(self.shares, "shares")
        self.price_usd = _number(self.price_usd, "price_usd")
        self.cost_basis_usd = _number(self.cost_basis_usd, "cost_basis_usd")
        if self.shares < 0:
            raise ValueError("shares must be >= 0")
        if self.price_usd <= 0:
            raise ValueError("price_usd must be > 0")
        if self.cost_basis_usd <= 0:
            raise ValueError("cost_basis_usd must be > 0")

    @property
    def value_usd(self) -> float:
        return self.shares * self.price_usd

    @property
    def pnl_pct(self) -> float:
        """Unrealized profit/loss versus cost basis, in percent."""
        return (self.price_usd / self.cost_basis_usd - 1.0) * 100.0


@dataclass(frozen=True)
class Rules:
    """Risk thresholds, all expressed in percent.

    Defaults: no position above 35% of the portfolio, review an exit at
    -12% from cost basis, review taking profit at +40%, and keep at least
    10% in cash/stablecoins.
    """

    max_position_pct: float = 35.0
    stop_loss_pct: float = 12.0
    take_profit_pct: float = 40.0
    min_cash_pct: float = 10.0

    def __post_init__(self) -> None:
        for name in (
            "max_position_pct",
            "stop_loss_pct",
            "take_profit_pct",
            "min_cash_pct",
        ):
            object.__setattr__(self, name, _number(getattr(self, name), name))
        if not 0 < self.max_position_pct <= 100:
            raise ValueError("max_position_pct must be in (0, 100]")
        if not 0 < self.stop_loss_pct < 100:
            raise ValueError("stop_loss_pct must be in (0, 100)")
        if self.take_profit_pct <= 0:
            raise ValueError("take_profit_pct must be > 0")
        if not 0 <= self.min_cash_pct < 100:
            raise ValueError("min_cash_pct must be in [0, 100)")


@dataclass(frozen=True)
class Proposal:
    """A single proposed action. Proposals never execute by themselves."""

    action: str
    symbol: Optional[str]
    severity: str
    reason: str

    def __post_init__(self) -> None:
        if self.action not in _ACTIONS:
            raise ValueError(f"unknown action: {self.action!r}")
        if self.severity not in _SEVERITY_RANK:
            raise ValueError(f"unknown severity: {self.severity!r}")
        if self.symbol is not None:
            if not isinstance(self.symbol, str) or not self.symbol.strip():
                raise ValueError("symbol must be a non-empty string or None")
            object.__setattr__(self, "symbol", self.symbol.strip())
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("reason must be a non-empty string")


@dataclass(frozen=True)
class Report:
    """Result of evaluating one portfolio snapshot."""

    positions_value_usd: float
    cash_usd: float
    total_value_usd: float
    cash_pct: float
    weights: Mapping[str, float] = field(default_factory=dict)
    proposals: tuple = ()

    def to_text(self) -> str:
        return format_report(self)


def evaluate(
    positions: Iterable[Position],
    cash_usd: float,
    rules: Optional[Rules] = None,
) -> Report:
    """Evaluate ``positions`` plus ``cash_usd`` against ``rules``.

    Returns a severity-ranked report (critical, then warning, then info).
    A healthy portfolio yields a single ``HOLD`` proposal. This function is
    pure: it mutates nothing and performs no I/O.
    """
    rules = rules if rules is not None else Rules()
    if not isinstance(rules, Rules):
        raise ValueError("rules must be a Rules instance")
    cash = _number(cash_usd, "cash_usd")
    if cash < 0:
        raise ValueError("cash_usd must be >= 0")

    snapshot = list(positions)
    seen = set()
    for position in snapshot:
        if not isinstance(position, Position):
            raise ValueError("positions must contain Position instances")
        if position.symbol in seen:
            raise ValueError(f"duplicate symbol: {position.symbol}")
        seen.add(position.symbol)

    positions_value = sum(p.value_usd for p in snapshot)
    total = positions_value + cash
    cash_pct = (cash / total * 100.0) if total > 0 else 0.0
    weights = {
        p.symbol: (p.value_usd / total * 100.0 if total > 0 else 0.0)
        for p in snapshot
    }

    proposals = []
    for position in snapshot:
        weight = weights[position.symbol]
        if weight > rules.max_position_pct:
            severity = (
                "critical" if weight >= rules.max_position_pct * 1.5 else "warning"
            )
            proposals.append(
                Proposal(
                    action="TRIM",
                    symbol=position.symbol,
                    severity=severity,
                    reason=(
                        f"{position.symbol} is {weight:.1f}% of the portfolio "
                        f"(limit {rules.max_position_pct:g}%). "
                        "Consider trimming to the limit."
                    ),
                )
            )
        if position.pnl_pct <= -rules.stop_loss_pct:
            proposals.append(
                Proposal(
                    action="REVIEW_EXIT",
                    symbol=position.symbol,
                    severity="critical",
                    reason=(
                        f"{position.symbol} is down {position.pnl_pct:.1f}% from "
                        f"cost basis (stop-loss review at "
                        f"-{rules.stop_loss_pct:g}%)."
                    ),
                )
            )
        elif position.pnl_pct >= rules.take_profit_pct:
            proposals.append(
                Proposal(
                    action="TAKE_PROFIT",
                    symbol=position.symbol,
                    severity="info",
                    reason=(
                        f"{position.symbol} is up {position.pnl_pct:.1f}% from "
                        f"cost basis (take-profit review at "
                        f"+{rules.take_profit_pct:g}%)."
                    ),
                )
            )

    if total > 0 and cash_pct < rules.min_cash_pct:
        severity = "critical" if cash_pct < rules.min_cash_pct / 2 else "warning"
        proposals.append(
            Proposal(
                action="RAISE_CASH",
                symbol=None,
                severity=severity,
                reason=(
                    f"Cash/stable buffer is {cash_pct:.1f}% "
                    f"(minimum {rules.min_cash_pct:g}%). "
                    "Consider raising cash before adding new positions."
                ),
            )
        )

    if not proposals:
        reason = (
            "Portfolio is empty. No action proposed."
            if total == 0
            else "No risk rule triggered. Keep monitoring; no action proposed."
        )
        proposals.append(
            Proposal(action="HOLD", symbol=None, severity="info", reason=reason)
        )

    proposals.sort(key=lambda p: (_SEVERITY_RANK[p.severity], p.symbol or "", p.action))
    return Report(
        positions_value_usd=positions_value,
        cash_usd=cash,
        total_value_usd=total,
        cash_pct=cash_pct,
        weights=weights,
        proposals=tuple(proposals),
    )


def format_report(report: Report) -> str:
    """Render ``report`` as the stable text shown by ``demo.py``."""
    lines = [
        "StockGuard Agent \u2014 portfolio risk report (paper mode)",
        (
            f"Positions value: ${report.positions_value_usd:,.2f}  "
            f"Cash/stable: ${report.cash_usd:,.2f} ({report.cash_pct:.1f}%)"
        ),
    ]
    if report.weights:
        weights = ", ".join(
            f"{symbol} {report.weights[symbol]:.2f}%"
            for symbol in sorted(report.weights)
        )
        lines.append(f"Weights: {weights}")
    else:
        lines.append("Weights: (no positions)")
    lines.append(
        "Proposals (human review required, nothing executes automatically):"
    )
    for proposal in report.proposals:
        lines.append(
            f"  [{proposal.severity.upper()}] {proposal.action} "
            f"{proposal.symbol or '-'}: {proposal.reason}"
        )
    return "\n".join(lines)


def load_portfolio(path: Union[str, Path]) -> tuple:
    """Load ``(positions, cash_usd)`` from a portfolio JSON file.

    Raises ``ValueError`` with a precise message for malformed content;
    ``OSError`` (for example a missing file) propagates unchanged.
    """
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid portfolio JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError("portfolio JSON must be an object")

    if "cash_usd" in data:
        cash = _number(data["cash_usd"], "cash_usd")
    elif "cash" in data:
        cash = _number(data["cash"], "cash")
    else:
        raise ValueError("portfolio JSON must contain 'cash_usd'")
    if cash < 0:
        raise ValueError("cash_usd must be >= 0")

    raw_positions = data.get("positions")
    if not isinstance(raw_positions, list):
        raise ValueError("portfolio JSON must contain a 'positions' list")

    positions = []
    seen = set()
    required = ("symbol", "shares", "price_usd", "cost_basis_usd")
    for index, raw in enumerate(raw_positions):
        if not isinstance(raw, dict):
            raise ValueError(f"positions[{index}] must be an object")
        missing = [key for key in required if key not in raw]
        if missing:
            raise ValueError(
                f"positions[{index}] is missing: {', '.join(missing)}"
            )
        try:
            position = Position(
                symbol=raw["symbol"],
                shares=raw["shares"],
                price_usd=raw["price_usd"],
                cost_basis_usd=raw["cost_basis_usd"],
            )
        except ValueError as exc:
            raise ValueError(f"positions[{index}]: {exc}") from exc
        if position.symbol in seen:
            raise ValueError(f"duplicate symbol: {position.symbol}")
        seen.add(position.symbol)
        positions.append(position)
    return positions, cash

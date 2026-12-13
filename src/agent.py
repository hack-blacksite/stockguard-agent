"""StockGuard autonomous paper agent.

Real agent loop: perceive prices -> evaluate risk -> decide -> execute
paper trades by itself -> audit -> persist -> repeat.

Paper only by construction: no keys, no signing, no network trading,
no real funds. It refuses any mode other than "paper".
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
from stockguard import Position, Rules, evaluate, load_portfolio  # noqa: E402


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AgentConfig:
    mode: str = "paper"
    fee_pct: float = 0.10
    slippage_pct: float = 0.05
    take_profit_sell_fraction: float = 0.25
    max_trades_per_tick: int = 5
    max_trade_pct_of_portfolio: float = 50.0
    max_daily_loss_pct: float = 15.0
    stale_price_seconds: float = 3600.0
    min_trade_usd: float = 25.0
    kill_switch_file: str | None = None

    def validate(self):
        if self.mode != "paper":
            raise ValueError("StockGuard agent is paper-only; live mode refused")
        for name in ("fee_pct", "slippage_pct", "max_trade_pct_of_portfolio",
                     "max_daily_loss_pct"):
            v = getattr(self, name)
            if not math.isfinite(v) or not 0 <= v <= 100: 
                raise ValueError(f"invalid {name}")
        if not 0 < self.take_profit_sell_fraction <= 1:
            raise ValueError("take_profit_sell_fraction must be in (0,1]")
        if self.max_trades_per_tick < 1 or self.min_trade_usd < 0 or self.stale_price_seconds <= 0:
            raise ValueError("invalid trade limits or stale_price_seconds")


@dataclass
class Trade:
    idempotency_key: str
    tick: int
    timestamp: str
    action: str
    symbol: str
    side: str
    shares: float
    price_usd: float
    gross_usd: float
    fee_usd: float
    cash_after_usd: float
    reason: str
    mode: str = "paper"
    signed: bool = False


@dataclass
class PaperBroker:
    cash_usd: float
    positions: dict = field(default_factory=dict)  # symbol -> Position
    ledger: list = field(default_factory=list)
    executed_keys: set = field(default_factory=set)

    @classmethod
    def from_portfolio(cls, positions, cash_usd):
        return cls(cash_usd=float(cash_usd),
                   positions={p.symbol: Position(p.symbol, p.shares,
                                                 p.price_usd, p.cost_basis_usd)
                              for p in positions})

    @property
    def total_value_usd(self):
        return self.cash_usd + sum(p.value_usd for p in self.positions.values())

    def sell(self, *, tick, action, symbol, shares, reason, config):
        """Execute a paper sell. Returns Trade or None (idempotent/no-op)."""
        pos = self.positions.get(symbol)
        if pos is None or pos.shares <= 0 or shares <= 0 or pos.price_usd <= 0:
            return None
        shares = min(float(shares), pos.shares)
        if action != "STOP_LOSS_EXIT" and shares * pos.price_usd < config.min_trade_usd:
            return None  # avoid dust trades from fees/price drift
        key = f"{tick}:{action}:{symbol}:{shares:.8f}"
        if key in self.executed_keys:
            return None
        exec_price = pos.price_usd * (1 - config.slippage_pct / 100.0)
        gross = shares * exec_price
        fee = gross * config.fee_pct / 100.0
        pos.shares = round(pos.shares - shares, 10)
        if pos.shares <= 1e-10:
            del self.positions[symbol]
        self.cash_usd += gross - fee
        trade = Trade(key, tick, _now(), action, symbol, "SELL",
                      round(shares, 8), round(exec_price, 6), round(gross, 2),
                      round(fee, 4), round(self.cash_usd, 2), reason)
        self.ledger.append(trade)
        self.executed_keys.add(key)
        return trade

    def to_dict(self):
        return {
            "mode": "paper", "signed": False,
            "cash_usd": round(self.cash_usd, 2),
            "total_value_usd": round(self.total_value_usd, 2),
            "positions": [asdict(p) for p in
                          sorted(self.positions.values(), key=lambda x: x.symbol)],
            "ledger": [asdict(t) for t in self.ledger],
        }

    @classmethod
    def from_dict(cls, data):
        if data.get("mode") != "paper":
            raise ValueError("refusing non-paper state")
        broker = cls(cash_usd=float(data["cash_usd"]))
        for row in data.get("positions", []):
            p = Position(str(row["symbol"]), float(row["shares"]),
                         float(row["price_usd"]), float(row["cost_basis_usd"]))
            broker.positions[p.symbol] = p
        for row in data.get("ledger", []):
            t = Trade(**row)
            broker.ledger.append(t)
            broker.executed_keys.add(t.idempotency_key)
        return broker


class StockGuardAgent:
    """Autonomous agent: acts alone inside paper guardrails."""

    PRIORITY = {"REVIEW_EXIT": 0, "TRIM": 1, "RAISE_CASH": 2,
                "TAKE_PROFIT": 3, "HOLD": 9}

    def __init__(self, broker, rules=None, config=None, audit_path=None):
        self.broker = broker
        self.rules = rules or Rules()
        self.config = config or AgentConfig()
        self.config.validate()
        self.audit_path = audit_path
        self.tick = 0
        self.halted = False
        self.halt_reason = None
        self.start_value = broker.total_value_usd
        self.last_prices_at = None

    # -- perception -----------------------------------------------------
    def perceive(self, prices: dict, timestamp=None):
        ts = timestamp or time.time()
        for symbol, price in prices.items():
            if not math.isfinite(price) or price <= 0:
                raise ValueError(f"invalid price for {symbol}: {price!r}")
            if symbol in self.broker.positions:
                self.broker.positions[symbol].price_usd = float(price)
        self.last_prices_at = ts

    # -- decision + autonomous execution --------------------------------
    def step(self, prices=None, timestamp=None):
        self.tick += 1
        if prices:
            self.perceive(prices, timestamp)
        event = {"tick": self.tick, "timestamp": _now(), "mode": "paper",
                 "trades": [], "halted": False}

        if self.config.kill_switch_file and os.path.exists(self.config.kill_switch_file):
            self.halted, self.halt_reason = True, "kill switch file present"
        if self.start_value > 0:
            loss_pct = (self.broker.total_value_usd - self.start_value) \
                / self.start_value * 100.0
            if loss_pct <= -self.config.max_daily_loss_pct:
                self.halted = True
                self.halt_reason = f"max loss guard: {loss_pct:.2f}%"
        if self.halted:
            event.update(halted=True, halt_reason=self.halt_reason)
            self._audit(event)
            return event

        report = evaluate(list(self.broker.positions.values()),
                          self.broker.cash_usd, self.rules)
        event["proposals"] = [asdict(p) for p in report.proposals]
        total = self.broker.total_value_usd
        acted = set()

        for proposal in sorted(report.proposals,
                               key=lambda p: self.PRIORITY.get(p.action, 5)):
            if len(event["trades"]) >= self.config.max_trades_per_tick:
                break
            trade = self._act(proposal, total, acted)
            if trade:
                event["trades"].append(asdict(trade))
                acted.add(trade.symbol)

        event["state"] = self.broker.to_dict()
        self._audit(event)
        return event

    def _act(self, proposal, total, acted):
        b, r, c = self.broker, self.rules, self.config
        if proposal.action == "HOLD" or total <= 0:
            return None

        if proposal.action == "REVIEW_EXIT":
            pos = b.positions.get(proposal.symbol)
            if not pos:
                return None
            return b.sell(tick=self.tick, action="STOP_LOSS_EXIT",
                          symbol=pos.symbol, shares=pos.shares,
                          reason=proposal.reason, config=c)

        if proposal.action == "TRIM" and proposal.symbol not in acted:
            pos = b.positions.get(proposal.symbol)
            if not pos or pos.price_usd <= 0:
                return None
            excess_usd = pos.value_usd - total * r.max_position_pct / 100.0
            shares = min(excess_usd / pos.price_usd,
                         total * c.max_trade_pct_of_portfolio / 100.0 / pos.price_usd)
            return b.sell(tick=self.tick, action="TRIM_TO_LIMIT",
                          symbol=pos.symbol, shares=shares,
                          reason=proposal.reason, config=c)

        if proposal.action == "TAKE_PROFIT" and proposal.symbol not in acted:
            pos = b.positions.get(proposal.symbol)
            if not pos:
                return None
            return b.sell(tick=self.tick, action="TAKE_PROFIT_PARTIAL",
                          symbol=pos.symbol,
                          shares=pos.shares * c.take_profit_sell_fraction,
                          reason=proposal.reason, config=c)

        if proposal.action == "RAISE_CASH" and b.positions:
            # Gross up for slippage+fees so one trade reaches the buffer.
            needed = (total * r.min_cash_pct / 100.0 - b.cash_usd) / max(
                0.5, 1 - (c.slippage_pct + c.fee_pct) / 100.0)
            if needed <= 0:
                return None
            # Sell from the largest position not already acted on this tick.
            candidates = [p for p in b.positions.values()
                          if p.symbol not in acted and p.price_usd > 0]
            if not candidates:
                return None
            pos = max(candidates, key=lambda p: p.value_usd)
            shares = min(needed / pos.price_usd, pos.shares,
                         total * c.max_trade_pct_of_portfolio / 100.0 / pos.price_usd)
            return b.sell(tick=self.tick, action="RAISE_CASH",
                          symbol=pos.symbol, shares=shares,
                          reason=proposal.reason, config=c)
        return None

    # -- loops ------------------------------------------------------------
    def run_ticks(self, price_series):
        """Run autonomously over an iterable of price dicts. Returns events."""
        return [self.step(prices=p) for p in price_series]

    def run_watch(self, input_path, interval=5.0, max_ticks=None,
                  state_path=None):
        """Poll a portfolio/price JSON file and act on every tick alone."""
        events, last_mtime = [], None
        while max_ticks is None or len(events) < max_ticks:
            try:
                mtime = os.path.getmtime(input_path)
            except OSError:
                mtime = None
            if mtime != last_mtime:
                last_mtime = mtime
                positions, _cash = load_portfolio(input_path)
                prices = {p.symbol: p.price_usd for p in positions}
                events.append(self.step(prices=prices))
                if state_path:
                    self.save_state(state_path)
                if self.halted:
                    break
            if max_ticks is not None and len(events) >= max_ticks:
                break
            time.sleep(max(0.25, interval))
        return events

    # -- persistence / audit ---------------------------------------------
    def save_state(self, path):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.broker.to_dict(), f, indent=2)
        os.replace(tmp, path)  # atomic

    def _audit(self, event):
        if not self.audit_path:
            return
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")


def demo_series():
    """Deterministic paper market: NVDAx falls, TSLAx rises, then stabilizes."""
    base = {"AAPLx": 232.10, "NVDAx": 168.00, "TSLAx": 228.00, "MSFTx": 428.00}
    series = []
    for i in range(6):
        series.append({
            "AAPLx": base["AAPLx"] * (1 + 0.001 * i),
            "NVDAx": base["NVDAx"] * (0.97 ** i),   # slides through stop-loss
            "TSLAx": base["TSLAx"] * (1.09 ** i),   # runs into take-profit
            "MSFTx": base["MSFTx"] * (1 + 0.002 * i),
        })
    return series


def main(argv=None):
    ap = argparse.ArgumentParser(description="StockGuard autonomous paper agent")
    ap.add_argument("--input", help="portfolio JSON (default: demo portfolio)")
    ap.add_argument("--state", default="stockguard-state.json")
    ap.add_argument("--audit", default="stockguard-audit.jsonl")
    ap.add_argument("--watch", action="store_true",
                    help="keep polling --input and acting alone")
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--max-ticks", type=int, default=None)
    ap.add_argument("--kill-switch", default=None)
    a = ap.parse_args(argv)

    if a.input:
        positions, cash = load_portfolio(a.input)
    else:
        positions = [Position("AAPLx", 40, 232.10, 210.0),
                     Position("NVDAx", 55, 168.00, 168.0),
                     Position("TSLAx", 18, 228.00, 228.0),
                     Position("MSFTx", 12, 428.00, 415.0)]
        cash = 1850.0

    agent = StockGuardAgent(
        PaperBroker.from_portfolio(positions, cash),
        config=AgentConfig(kill_switch_file=a.kill_switch),
        audit_path=a.audit)

    if a.watch:
        if not a.input:
            print("error: --watch needs --input", file=sys.stderr)
            return 2
        events = agent.run_watch(a.input, interval=a.interval,
                                 max_ticks=a.max_ticks, state_path=a.state)
    else:
        events = agent.run_ticks(demo_series())
        agent.save_state(a.state)

    for e in events:
        for t in e["trades"]:
            print(f"tick {e['tick']} EXECUTED {t['action']} SELL "
                  f"{t['shares']:.6g} {t['symbol']} @ ${t['price_usd']:.2f} "
                  f"(paper, fee ${t['fee_usd']:.2f}) cash=${t['cash_after_usd']:.2f}")
        if e.get("halted"):
            print(f"tick {e['tick']} HALTED: {e.get('halt_reason')}")
    s = agent.broker.to_dict()
    print(f"FINAL paper cash=${s['cash_usd']} total=${s['total_value_usd']} "
          f"positions={[p['symbol'] for p in s['positions']]} "
          f"trades={len(s['ledger'])} signed=False")
    print(f"state={a.state} audit={a.audit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

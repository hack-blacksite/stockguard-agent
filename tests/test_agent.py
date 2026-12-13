import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from stockguard import Position, Rules
from agent import AgentConfig, PaperBroker, StockGuardAgent, demo_series


def agent(positions, cash, **cfg):
    return StockGuardAgent(PaperBroker.from_portfolio(positions, cash),
                           config=AgentConfig(**cfg))


class TestAutonomousAgent(unittest.TestCase):
    def test_stop_loss_executes_alone(self):
        a = agent([Position("NVDAx", 10, 120.0, 150.0)], 10_000.0)
        e = a.step()
        self.assertEqual([t["action"] for t in e["trades"]], ["STOP_LOSS_EXIT"])
        self.assertNotIn("NVDAx", a.broker.positions)
        self.assertGreater(a.broker.cash_usd, 10_000.0)

    def test_trim_to_concentration_limit(self):
        a = agent([Position("AAPLx", 100, 200.0, 195.0),
                   Position("MSFTx", 5, 400.0, 395.0)], 5_000.0)
        a.step()
        total = a.broker.total_value_usd
        weight = a.broker.positions["AAPLx"].value_usd / total * 100
        self.assertLessEqual(weight, 35.5)

    def test_take_profit_partial(self):
        a = agent([Position("TSLAx", 10, 350.0, 230.0)], 10_000.0)
        a.step()
        self.assertAlmostEqual(a.broker.positions["TSLAx"].shares, 7.5)

    def test_raise_cash_alone(self):
        a = agent([Position("AAPLx", 10, 200.0, 195.0),
                   Position("MSFTx", 5, 400.0, 395.0),
                   Position("NVDAx", 10, 140.0, 138.0)], 10.0)
        a.step()
        self.assertGreaterEqual(
            a.broker.cash_usd / a.broker.total_value_usd * 100, 9.5)

    def test_healthy_holds_no_trades(self):
        a = agent([Position("AAPLx", 10, 200.0, 195.0),
                   Position("MSFTx", 5, 400.0, 395.0),
                   Position("NVDAx", 15, 140.0, 138.0)], 2_000.0)
        self.assertEqual(a.step()["trades"], [])

    def test_multi_tick_loop_acts_without_human(self):
        a = agent([Position("AAPLx", 40, 232.10, 210.0),
                   Position("NVDAx", 55, 168.0, 168.0),
                   Position("TSLAx", 18, 228.0, 228.0),
                   Position("MSFTx", 12, 428.0, 415.0)], 1_850.0)
        events = a.run_ticks(demo_series())
        trades = [t for e in events for t in e["trades"]]
        self.assertGreaterEqual(len(trades), 2)
        self.assertTrue(all(t["mode"] == "paper" and not t["signed"]
                            for t in trades))
        self.assertGreaterEqual(a.broker.cash_usd, 0)

    def test_live_mode_refused(self):
        with self.assertRaises(ValueError):
            agent([Position("AAPLx", 1, 100.0, 90.0)], 0.0, mode="live")

    def test_kill_switch_halts(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            path = f.name
        try:
            a = agent([Position("NVDAx", 10, 120.0, 150.0)], 0.0,
                      kill_switch_file=path)
            e = a.step()
            self.assertTrue(e["halted"])
            self.assertEqual(e["trades"], [])
            self.assertIn("NVDAx", a.broker.positions)
        finally:
            os.unlink(path)

    def test_max_loss_guard_halts(self):
        a = agent([Position("NVDAx", 100, 100.0, 100.0)], 0.0,
                  max_daily_loss_pct=10.0)
        e = a.step(prices={"NVDAx": 80.0})  # -20%
        self.assertTrue(e["halted"])
        self.assertEqual(e["trades"], [])

    def test_no_short_no_negative_cash(self):
        a = agent([Position("NVDAx", 1, 50.0, 100.0)], 0.0)
        a.step(); a.step()
        self.assertGreaterEqual(a.broker.cash_usd, 0)
        self.assertTrue(all(p.shares >= 0
                            for p in a.broker.positions.values()))

    def test_invalid_price_rejected(self):
        a = agent([Position("AAPLx", 1, 100.0, 90.0)], 0.0)
        with self.assertRaises(ValueError):
            a.step(prices={"AAPLx": float("nan")})

    def test_state_persistence_roundtrip_and_audit(self):
        with tempfile.TemporaryDirectory() as d:
            state, audit = os.path.join(d, "s.json"), os.path.join(d, "a.jsonl")
            a = StockGuardAgent(
                PaperBroker.from_portfolio(
                    [Position("NVDAx", 10, 120.0, 150.0)], 1_000.0),
                audit_path=audit)
            a.step()
            a.save_state(state)
            restored = PaperBroker.from_dict(json.load(open(state)))
            self.assertAlmostEqual(restored.cash_usd, a.broker.cash_usd, places=2)
            self.assertEqual(len(restored.ledger), 1)
            lines = open(audit).read().strip().splitlines()
            self.assertEqual(json.loads(lines[0])["mode"], "paper")

    def test_watch_mode_acts_on_file(self):
        with tempfile.TemporaryDirectory() as d:
            inp = os.path.join(d, "p.json")
            json.dump({"cash_usd": 10000, "positions": [
                {"symbol": "NVDAx", "shares": 10, "price_usd": 120,
                 "cost_basis_usd": 150}]}, open(inp, "w"))
            a = agent([Position("NVDAx", 10, 150.0, 150.0)], 10_000.0)
            events = a.run_watch(inp, interval=0, max_ticks=1)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["trades"][0]["action"],
                             "STOP_LOSS_EXIT")


if __name__ == "__main__":
    unittest.main()

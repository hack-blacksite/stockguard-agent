"""Tests for the StockGuard risk-rules engine (src/stockguard.py)."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stockguard import (  # noqa: E402
    Position,
    Rules,
    evaluate,
    format_report,
    load_portfolio,
)


def demo_positions():
    return [
        Position("AAPLx", 40, 232.10, 210.00),
        Position("MSFTx", 12, 428.00, 415.00),
        Position("NVDAx", 55, 141.80, 168.00),
        Position("TSLAx", 18, 342.50, 228.00),
    ]


class StockGuardRulesTests(unittest.TestCase):
    def actions(self, report):
        return [proposal.action for proposal in report.proposals]

    def test_concentration_flags_trim(self):
        positions = [
            Position("AAPLx", 20, 200.00, 195.00),  # 40% of $10,000
            Position("MSFTx", 10, 300.00, 295.00),
            Position("NVDAx", 10, 200.00, 195.00),
        ]
        report = evaluate(positions, cash_usd=1000.00)
        self.assertEqual(self.actions(report), ["TRIM"])
        self.assertEqual(report.proposals[0].symbol, "AAPLx")
        self.assertEqual(report.proposals[0].severity, "warning")

    def test_stop_loss_flags_review_exit_critical(self):
        positions = [Position("NVDAx", 10, 120.00, 150.00)]  # -20%
        report = evaluate(positions, cash_usd=10000.00)
        self.assertEqual(self.actions(report), ["REVIEW_EXIT"])
        self.assertEqual(report.proposals[0].severity, "critical")

    def test_take_profit_flags_info(self):
        positions = [Position("TSLAx", 10, 350.00, 230.00)]  # +52.2%
        report = evaluate(positions, cash_usd=10000.00)
        self.assertEqual(self.actions(report), ["TAKE_PROFIT"])
        self.assertEqual(report.proposals[0].severity, "info")

    def test_low_cash_flags_raise_cash(self):
        positions = [
            Position("AAPLx", 10, 200.00, 195.00),
            Position("MSFTx", 5, 400.00, 395.00),
            Position("NVDAx", 10, 200.00, 195.00),
            Position("TSLAx", 10, 200.00, 195.00),
        ]
        report = evaluate(positions, cash_usd=100.00)  # 1.2% cash
        self.assertEqual(self.actions(report), ["RAISE_CASH"])
        self.assertIsNone(report.proposals[0].symbol)

    def test_healthy_portfolio_holds(self):
        positions = [
            Position("AAPLx", 10, 200.00, 195.00),
            Position("MSFTx", 5, 400.00, 395.00),
            Position("NVDAx", 15, 140.00, 138.00),
        ]
        report = evaluate(positions, cash_usd=2000.00)
        self.assertEqual(self.actions(report), ["HOLD"])
        empty = evaluate([], cash_usd=0.00)
        self.assertEqual(self.actions(empty), ["HOLD"])
        self.assertEqual(empty.total_value_usd, 0.00)

    def test_proposals_are_severity_ranked(self):
        report = evaluate(demo_positions(), cash_usd=1850.00)
        self.assertEqual(
            self.actions(report),
            ["REVIEW_EXIT", "RAISE_CASH", "TAKE_PROFIT"],
        )
        self.assertEqual(
            [proposal.severity for proposal in report.proposals],
            ["critical", "warning", "info"],
        )

    def test_report_totals_weights_and_text(self):
        report = evaluate(demo_positions(), cash_usd=1850.00)
        self.assertAlmostEqual(report.positions_value_usd, 28384.00, places=2)
        self.assertAlmostEqual(report.total_value_usd, 30234.00, places=2)
        self.assertAlmostEqual(report.cash_pct, 6.12, places=2)
        self.assertAlmostEqual(report.weights["AAPLx"], 30.71, places=2)
        self.assertAlmostEqual(report.weights["MSFTx"], 16.99, places=2)
        self.assertAlmostEqual(report.weights["NVDAx"], 25.80, places=2)
        self.assertAlmostEqual(report.weights["TSLAx"], 20.39, places=2)
        text = format_report(report)
        self.assertIn("Positions value: $28,384.00", text)
        self.assertIn("Cash/stable: $1,850.00 (6.1%)", text)
        self.assertIn("[CRITICAL] REVIEW_EXIT NVDAx", text)

    def test_custom_rules_are_respected(self):
        relaxed = Rules(
            max_position_pct=50.0,
            stop_loss_pct=25.0,
            take_profit_pct=60.0,
            min_cash_pct=5.0,
        )
        report = evaluate(demo_positions(), cash_usd=1850.00, rules=relaxed)
        self.assertEqual(self.actions(report), ["HOLD"])

    def test_duplicate_symbols_rejected(self):
        positions = [
            Position("AAPLx", 1, 200.00, 195.00),
            Position("AAPLx", 2, 200.00, 195.00),
        ]
        with self.assertRaises(ValueError):
            evaluate(positions, cash_usd=1000.00)

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            Position("", 1, 200.00, 195.00)
        with self.assertRaises(ValueError):
            Position("AAPLx", -1, 200.00, 195.00)
        with self.assertRaises(ValueError):
            Position("AAPLx", 1, 0.00, 195.00)
        with self.assertRaises(ValueError):
            Position("AAPLx", 1, 200.00, 0.00)
        with self.assertRaises(ValueError):
            Position("AAPLx", math.nan, 200.00, 195.00)
        with self.assertRaises(ValueError):
            Position("AAPLx", True, 200.00, 195.00)
        with self.assertRaises(ValueError):
            evaluate([], cash_usd=-1.00)
        with self.assertRaises(ValueError):
            evaluate([], cash_usd=math.inf)
        with self.assertRaises(ValueError):
            Rules(max_position_pct=0.0)
        with self.assertRaises(ValueError):
            Rules(min_cash_pct=100.0)

    def test_load_portfolio_reads_documented_format(self):
        payload = {
            "cash_usd": 1850.00,
            "positions": [
                {
                    "symbol": "AAPLx",
                    "shares": 40,
                    "price_usd": 232.10,
                    "cost_basis_usd": 210.00,
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portfolio.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            positions, cash = load_portfolio(path)
        self.assertEqual(cash, 1850.00)
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0].symbol, "AAPLx")
        self.assertAlmostEqual(positions[0].value_usd, 9284.00, places=2)

    def test_load_portfolio_rejects_malformed_data(self):
        bad_payloads = [
            {"positions": []},  # missing cash_usd
            {"cash_usd": 100.00, "positions": {}},  # positions not a list
            {
                "cash_usd": 100.00,
                "positions": [{"symbol": "AAPLx", "shares": 1}],
            },  # missing price/cost basis
            {
                "cash_usd": -5.00,
                "positions": [],
            },  # negative cash
            {
                "cash_usd": 100.00,
                "positions": [
                    {
                        "symbol": "AAPLx",
                        "shares": True,
                        "price_usd": 200.00,
                        "cost_basis_usd": 195.00,
                    }
                ],
            },  # boolean shares
            {
                "cash_usd": 100.00,
                "positions": [
                    {
                        "symbol": "AAPLx",
                        "shares": 1,
                        "price_usd": 200.00,
                        "cost_basis_usd": 195.00,
                    },
                    {
                        "symbol": "AAPLx",
                        "shares": 2,
                        "price_usd": 200.00,
                        "cost_basis_usd": 195.00,
                    },
                ],
            },  # duplicate symbol
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portfolio.json"
            for payload in bad_payloads:
                with self.subTest(payload=payload):
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        load_portfolio(path)
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_portfolio(path)


if __name__ == "__main__":
    unittest.main()

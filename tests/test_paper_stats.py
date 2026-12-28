import tempfile
import unittest
from pathlib import Path

from paper_trader import PaperTrader


class PaperStatsTests(unittest.TestCase):
    def test_reserved_margin_is_not_a_realized_loss(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = str(Path(directory) / "ledger.json")
            trader = PaperTrader(initial_balance=1000, log_file=ledger)
            trade = {
                "trade": True, "coin": "TEST", "side": "buy", "price": 10,
                "size": 5, "leverage": 1, "margin_required": 50,
                "stop_loss": 9, "take_profit": 11, "notional": 50,
            }
            self.assertTrue(trader.open_position(trade)["ok"])
            stats = trader.get_stats()
            self.assertEqual(stats["balance"], 950)
            self.assertEqual(stats["margin_in_use"], 50)
            self.assertEqual(stats["equity_excluding_unrealized_pnl"], 1000)
            self.assertEqual(stats["total_return_pct"], 0)
            # Reopening the ledger must preserve the distinction.
            restored = PaperTrader(initial_balance=1000, log_file=ledger)
            self.assertEqual(restored.get_stats(), stats)

    def test_closed_paper_profit_and_loss_are_reflected(self):
        for price, expected in ((11, .5), (9, -.5)):
            with self.subTest(price=price), tempfile.TemporaryDirectory() as directory:
                trader = PaperTrader(initial_balance=1000,
                                     log_file=str(Path(directory) / "ledger.json"))
                trader.open_position({
                    "trade": True, "coin": "TEST", "side": "buy", "price": 10,
                    "size": 5, "leverage": 1, "margin_required": 50,
                    "stop_loss": 9, "take_profit": 11, "notional": 50,
                })
                trader.close_position("TEST", price)
                stats = trader.get_stats()
                self.assertEqual(stats["margin_in_use"], 0)
                self.assertEqual(stats["equity_excluding_unrealized_pnl"], stats["balance"])
                self.assertAlmostEqual(stats["total_return_pct"], expected)


if __name__ == "__main__":
    unittest.main()

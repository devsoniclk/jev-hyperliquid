import unittest
from unittest.mock import patch

from paper_trader import PaperTrader


class PaperPriceTests(unittest.TestCase):
    def test_invalid_exit_prices_do_not_mutate_paper_ledger(self):
        with patch.object(PaperTrader, "_load"), patch.object(PaperTrader, "_save"):
            trader = PaperTrader(initial_balance=1000)
            self.assertTrue(trader.open_position({
                "trade": True, "coin": "TEST", "side": "buy", "price": 10,
                "size": 5, "leverage": 1, "margin_required": 50,
                "stop_loss": 9, "take_profit": 11, "notional": 50,
            })["ok"])
            before = trader.get_stats()
            for value in (None, 0, -1, float("nan"), float("inf"), float("-inf"), True, "11"):
                with self.subTest(value=value):
                    self.assertEqual(trader.check_stops({"TEST": value}), [])
                    self.assertFalse(trader.close_position("TEST", value)["ok"])
                    self.assertEqual(trader.get_stats(), before)
            closed = trader.check_stops({"TEST": 11})
            self.assertEqual(len(closed), 1)
            self.assertEqual(closed[0]["pnl"], 5)
            self.assertEqual(trader.get_stats()["balance"], 1005)


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import patch

from paper_trader import PaperTrader


class PaperSizeTests(unittest.TestCase):
    def test_invalid_size_does_not_change_paper_ledger(self):
        trade = {
            "trade": True, "coin": "TEST", "side": "buy", "price": 10,
            "leverage": 1, "margin_required": 50, "stop_loss": 9,
            "take_profit": 11, "notional": 50,
        }
        with patch.object(PaperTrader, "_load"), patch.object(PaperTrader, "_save") as save:
            trader = PaperTrader(initial_balance=1000)
            before = trader.get_stats()
            for size in (None, 0, -1, float("nan"), float("inf"), True, "5", 10**1000):
                with self.subTest(size=size):
                    self.assertFalse(trader.open_position({**trade, "size": size})["ok"])
                    self.assertEqual(trader.get_stats(), before)
            self.assertFalse(trader.open_position(trade)["ok"])
            self.assertEqual(trader.positions, [])
            self.assertEqual(trader.trades, [])
            save.assert_not_called()
            self.assertTrue(trader.open_position({**trade, "size": 5})["ok"])
            self.assertEqual(trader.close_position("TEST", 11)["pnl"], 5)
            self.assertEqual(trader.balance, 1005)


if __name__ == "__main__":
    unittest.main()

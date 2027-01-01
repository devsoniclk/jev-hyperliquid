import unittest
from unittest.mock import patch

from paper_trader import PaperTrader


class PaperEntryPriceTests(unittest.TestCase):
    def test_invalid_entry_prices_do_not_change_paper_ledger(self):
        trade = {
            "trade": True, "coin": "TEST", "side": "buy",
            "size": 5, "leverage": 1, "margin_required": 50,
            "stop_loss": 9, "take_profit": 11, "notional": 50,
        }
        with patch.object(PaperTrader, "_load"), patch.object(PaperTrader, "_save") as save:
            trader = PaperTrader(initial_balance=1000)
            before = trader.get_stats()
            for price in (None, 0, -1, float("nan"), float("inf"), float("-inf"), True, "10", 10**1000):
                with self.subTest(price=price):
                    self.assertFalse(trader.open_position({**trade, "price": price})["ok"])
                    self.assertEqual(trader.get_stats(), before)
            self.assertFalse(trader.open_position(trade)["ok"])
            self.assertEqual(trader.positions, [])
            self.assertEqual(trader.trades, [])
            save.assert_not_called()
            self.assertTrue(trader.open_position({**trade, "price": 10})["ok"])
            self.assertEqual(trader.positions[0]["entry_price"], 10)
            self.assertEqual(trader.balance, 950)
            save.assert_called_once()


    def test_oversized_integers_do_not_change_margin_or_exit_state(self):
        trade = {
            "trade": True, "coin": "TEST", "side": "buy", "price": 10,
            "size": 5, "leverage": 1, "margin_required": 50,
            "stop_loss": 9, "take_profit": 11, "notional": 50,
        }
        with patch.object(PaperTrader, "_load"), patch.object(PaperTrader, "_save") as save:
            trader = PaperTrader(initial_balance=1000)
            before = trader.get_stats()
            self.assertFalse(trader.open_position({**trade, "margin_required": 10**1000})["ok"])
            self.assertEqual(trader.get_stats(), before)
            save.assert_not_called()
            self.assertTrue(trader.open_position(trade)["ok"])
            before = trader.get_stats()
            self.assertFalse(trader.close_position("TEST", 10**1000)["ok"])
            self.assertEqual(trader.check_stops({"TEST": 10**1000}), [])
            self.assertEqual(trader.get_stats(), before)
            self.assertEqual(len(trader.trades), 1)
            self.assertTrue(trader.close_position("TEST", 10)["ok"])


if __name__ == "__main__":
    unittest.main()

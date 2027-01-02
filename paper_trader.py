"""Paper trading engine for Hyperliquid strategies."""

import json
import math
import os
import time
from typing import Any, Dict, List


def _valid_price(price: Any) -> bool:
    if not isinstance(price, (int, float)) or isinstance(price, bool):
        return False
    try:
        return math.isfinite(price) and price > 0
    except OverflowError:
        # An arbitrary-size integer may not fit in a float.
        return False


class PaperTrader:
    """Simulates trades without real execution."""

    def __init__(self, initial_balance: float = 10000.0, log_file: str = "paper_trades.json"):
        self.initial_balance = initial_balance
        self.balance = initial_balance
        self.log_file = log_file
        self.positions: List[Dict] = []
        self.trades: List[Dict] = []
        self._load()

    def _load(self):
        """Load state from log file."""
        if os.path.exists(self.log_file):
            with open(self.log_file, "r") as f:
                data = json.load(f)
            self.balance = data.get("balance", self.initial_balance)
            self.positions = data.get("positions", [])
            self.trades = data.get("trades", [])

    def _save(self):
        """Persist state."""
        with open(self.log_file, "w") as f:
            json.dump({
                "balance": self.balance,
                "positions": self.positions,
                "trades": self.trades,
            }, f, indent=2)

    def open_position(self, trade: Dict[str, Any]) -> Dict[str, Any]:
        """Open a paper position."""
        if not trade.get("trade"):
            return {"ok": False, "reason": trade.get("reason", "no trade")}

        entry_price = trade.get("price")
        if not _valid_price(entry_price):
            return {"ok": False, "reason": "Invalid paper entry price"}

        size = trade.get("size")
        if not _valid_price(size):
            return {"ok": False, "reason": "Invalid paper position size"}

        margin = trade.get("margin_required")
        if not _valid_price(margin):
            return {"ok": False, "reason": "Invalid paper margin"}
        if margin > self.balance:
            return {"ok": False, "reason": f"Insufficient balance: need ${margin:.2f}, have ${self.balance:.2f}"}

        pos = {
            "coin": trade["coin"],
            "side": trade["side"],
            "entry_price": entry_price,
            "size": size,
            "leverage": trade["leverage"],
            "margin": margin,
            "stop_loss": trade["stop_loss"],
            "take_profit": trade["take_profit"],
            "entry_time": time.time(),
            "notional": trade["notional"],
        }

        self.balance -= margin
        self.positions.append(pos)
        self.trades.append({"action": "open", "time": time.time(), **pos})
        self._save()

        return {"ok": True, "position": pos, "remaining_balance": self.balance}

    def check_stops(self, current_prices: Dict[str, float]) -> List[Dict]:
        """Check all positions against SL/TP and close if hit."""
        closed = []
        remaining = []

        for pos in self.positions:
            coin = pos["coin"]
            price = current_prices.get(coin)
            if not _valid_price(price):
                remaining.append(pos)
                continue

            hit_sl = False
            hit_tp = False

            if pos["side"] == "buy":
                if price <= pos["stop_loss"]:
                    hit_sl = True
                if price >= pos["take_profit"]:
                    hit_tp = True
            else:
                if price >= pos["stop_loss"]:
                    hit_sl = True
                if price <= pos["take_profit"]:
                    hit_tp = True

            if hit_sl or hit_tp:
                pnl = self._calc_pnl(pos, price)
                self.balance += pos["margin"] + pnl
                result = {
                    "coin": coin,
                    "side": pos["side"],
                    "entry": pos["entry_price"],
                    "exit": price,
                    "pnl": pnl,
                    "reason": "stop_loss" if hit_sl else "take_profit",
                    "size": pos["size"],
                }
                closed.append(result)
                self.trades.append({"action": "close", "time": time.time(), **result})
            else:
                remaining.append(pos)

        self.positions = remaining
        self._save()
        return closed

    def _calc_pnl(self, pos: Dict, exit_price: float) -> float:
        """Calculate PnL for a position."""
        if pos["side"] == "buy":
            return (exit_price - pos["entry_price"]) * pos["size"]
        return (pos["entry_price"] - exit_price) * pos["size"]

    def close_position(self, coin: str, current_price: float, reason: str = "manual") -> Dict:
        """Manually close a position."""
        pos = None
        for p in self.positions:
            if p["coin"] == coin:
                pos = p
                break
        if not pos:
            return {"ok": False, "reason": f"No position for {coin}"}

        if not _valid_price(current_price):
            return {"ok": False, "reason": "Invalid paper exit price"}

        pnl = self._calc_pnl(pos, current_price)
        self.balance += pos["margin"] + pnl
        self.positions.remove(pos)
        result = {
            "coin": coin,
            "side": pos["side"],
            "entry": pos["entry_price"],
            "exit": current_price,
            "pnl": pnl,
            "reason": reason,
        }
        self.trades.append({"action": "close", "time": time.time(), **result})
        self._save()
        return {"ok": True, **result}

    def get_stats(self) -> Dict[str, Any]:
        """Get paper trading statistics."""
        closed = [t for t in self.trades if t.get("action") == "close"]
        wins = [t for t in closed if t.get("pnl", 0) > 0]
        losses = [t for t in closed if t.get("pnl", 0) <= 0]
        total_pnl = sum(t.get("pnl", 0) for t in closed)

        total_margin = sum(p["margin"] for p in self.positions)
        # Reserved margin remains part of paper equity; unrealized PnL is unknown.
        equity_excluding_unrealized = self.balance + total_margin

        return {
            "balance": self.balance,
            "initial_balance": self.initial_balance,
            "total_return_pct": ((equity_excluding_unrealized - self.initial_balance) / self.initial_balance) * 100,
            "equity_excluding_unrealized_pnl": equity_excluding_unrealized,
            "total_trades": len(closed),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": len(wins) / len(closed) * 100 if closed else 0,
            "total_pnl": total_pnl,
            "avg_pnl": total_pnl / len(closed) if closed else 0,
            "open_positions": len(self.positions),
            "margin_in_use": total_margin,
        }

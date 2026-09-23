"""Risk management for Hyperliquid perps trading."""

from typing import Any, Dict, Optional
import time


class RiskManager:
    """Position sizing, SL/TP, leverage limits, trailing stops."""

    def __init__(
        self,
        max_leverage: int = 10,
        max_position_pct: float = 0.05,
        default_leverage: int = 3,
        trailing_stop_pct: float = 0.02,
        stop_loss_pct: float = 0.03,
        take_profit_pct: float = 0.06,
        max_positions: int = 5,
    ):
        self.max_leverage = max_leverage
        self.max_position_pct = max_position_pct
        self.default_leverage = default_leverage
        self.trailing_stop_pct = trailing_stop_pct
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.max_positions = max_positions

    def calculate_position_size(
        self,
        balance: float,
        price: float,
        leverage: int = None,
        risk_pct: float = None,
    ) -> Dict[str, float]:
        """Calculate position size in base asset units."""
        lev = min(leverage or self.default_leverage, self.max_leverage)
        pct = risk_pct or self.max_position_pct

        notional = balance * pct * lev
        size = notional / price if price > 0 else 0

        return {
            "notional": notional,
            "size": size,
            "leverage": lev,
            "margin_required": notional / lev,
        }

    def calculate_stop_loss(self, entry_price: float, side: str) -> float:
        """Calculate stop-loss price."""
        if side == "buy":
            return entry_price * (1 - self.stop_loss_pct)
        return entry_price * (1 + self.stop_loss_pct)

    def calculate_take_profit(self, entry_price: float, side: str) -> float:
        """Calculate take-profit price."""
        if side == "buy":
            return entry_price * (1 + self.take_profit_pct)
        return entry_price * (1 - self.take_profit_pct)

    def calculate_trailing_stop(self, entry_price: float, side: str, current_price: float) -> float:
        """Calculate trailing stop price based on current price."""
        if side == "buy":
            # Trail below current high
            if current_price > entry_price:
                return current_price * (1 - self.trailing_stop_pct)
            return entry_price * (1 - self.stop_loss_pct)
        else:
            if current_price < entry_price:
                return current_price * (1 + self.trailing_stop_pct)
            return entry_price * (1 + self.stop_loss_pct)

    def check_can_open(self, open_positions: int, balance: float) -> Dict[str, Any]:
        """Check if we can open a new position."""
        if open_positions >= self.max_positions:
            return {"allowed": False, "reason": f"Max positions ({self.max_positions}) reached"}
        if balance < 10:
            return {"allowed": False, "reason": "Balance too low (< $10)"}
        return {"allowed": True}

    def size_for_trade(
        self,
        decision: Dict[str, Any],
        balance: float,
        market: Dict[str, Any],
        open_positions: int = 0,
    ) -> Dict[str, Any]:
        """Full sizing pipeline: risk check, position calc, SL/TP."""
        check = self.check_can_open(open_positions, balance)
        if not check["allowed"]:
            return {"trade": False, "reason": check["reason"]}

        confidence = decision.get("confidence", 0.5)
        edge = decision.get("edge", 0.5)

        # Scale risk by confidence and edge
        adj_risk_pct = self.max_position_pct * min(confidence, 1.0) * min(edge + 0.3, 1.0)
        adj_leverage = max(1, int(self.default_leverage * min(confidence + 0.2, 1.0)))

        price = market.get("mid_price", 0)
        if price <= 0:
            return {"trade": False, "reason": "Invalid price"}

        side = decision.get("side", "buy")
        sizing = self.calculate_position_size(balance, price, adj_leverage, adj_risk_pct)
        sl = self.calculate_stop_loss(price, side)
        tp = self.calculate_take_profit(price, side)

        return {
            "trade": True,
            "coin": market.get("coin"),
            "side": side,
            "price": price,
            "size": sizing["size"],
            "notional": sizing["notional"],
            "leverage": sizing["leverage"],
            "margin_required": sizing["margin_required"],
            "stop_loss": sl,
            "take_profit": tp,
            "risk_pct": adj_risk_pct,
            "reason": decision.get("reason", ""),
        }

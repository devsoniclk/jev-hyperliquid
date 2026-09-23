"""Hyperliquid REST API client.

No API key needed for read-only market data.
Info API: POST https://api.hyperliquid.xyz/info
Exchange API: POST https://api.hyperliquid.xyz/exchange
"""

import requests
import time
from typing import Any, Dict, List, Optional


class HyperliquidClient:
    """Client for Hyperliquid Info and Exchange APIs."""

    def __init__(self, base_url: str = "https://api.hyperliquid.xyz"):
        self.base_url = base_url
        self.info_url = f"{base_url}/info"
        self.exchange_url = f"{base_url}/exchange"
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})

    def _info_post(self, payload: Dict[str, Any]) -> Any:
        """POST to the Info API."""
        resp = self.session.post(self.info_url, json=payload, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def get_meta(self) -> Dict[str, Any]:
        """Get universe metadata (available perp pairs)."""
        return self._info_post({"type": "meta"})

    def get_all_mids(self) -> Dict[str, str]:
        """Get mid prices for all assets. Returns {asset: mid_price_str}."""
        return self._info_post({"type": "allMids"})

    def get_clearinghouse_state(self, address: str) -> Dict[str, Any]:
        """Get account state: positions, margin, equity."""
        return self._info_post({"type": "clearinghouseState", "user": address})

    def get_user_fills(self, address: str) -> List[Dict]:
        """Get recent fills for an address."""
        return self._info_post({"type": "userFills", "user": address})

    def get_l2_snapshot(self, coin: str) -> Any:
        """Get L2 orderbook snapshot for a coin."""
        return self._info_post({"type": "l2Book", "coin": coin})

    def get_all_funding_rates(self) -> Any:
        """Get current funding rates for all markets."""
        return self._info_post({"type": "metaAndAssetCtxs"})

    def get_recent_trades(self, coin: str) -> Any:
        """Get recent trades for a coin."""
        return self._info_post({"type": "recentTrades", "coin": coin})

    def build_market_state(self, coin: str) -> Dict[str, Any]:
        """Build a complete market state dict for a single asset."""
        state = {"coin": coin}

        try:
            mids = self.get_all_mids()
            if coin in mids:
                state["mid_price"] = float(mids[coin])
        except Exception as e:
            state["mid_price"] = None
            state["mid_price_error"] = str(e)

        try:
            meta_ctx = self.get_all_funding_rates()
            if isinstance(meta_ctx, list) and len(meta_ctx) >= 2:
                meta = meta_ctx[0]
                ctxs = meta_ctx[1]
                for i, asset in enumerate(meta.get("universe", [])):
                    if asset["name"] == coin:
                        state["max_leverage"] = asset.get("maxLeverage", 50)
                        state["sz_decimals"] = asset.get("szDecimals", 2)
                        if i < len(ctxs):
                            ctx = ctxs[i]
                            state["funding_rate"] = float(ctx.get("funding", "0"))
                            state["open_interest"] = float(ctx.get("openInterest", "0"))
                            state["prev_day_price"] = float(ctx.get("prevDayPx", "0"))
                            state["day_ntl_vlm"] = float(ctx.get("dayNtlVlm", "0"))
                            state["premium"] = float(ctx.get("premium", "0"))
                            state["impact_pxs"] = ctx.get("impactPxs", [])
                        break
        except Exception as e:
            state["funding_error"] = str(e)

        try:
            ob = self.get_l2_snapshot(coin)
            if isinstance(ob, dict) and "levels" in ob:
                levels = ob["levels"]
                if len(levels) >= 2:
                    bids = levels[0][:5]
                    asks = levels[1][:5]
                    state["best_bid"] = float(bids[0]["px"]) if bids else None
                    state["best_ask"] = float(asks[0]["px"]) if asks else None
                    state["bid_depth"] = sum(float(l["sz"]) for l in bids)
                    state["ask_depth"] = sum(float(l["sz"]) for l in asks)
        except Exception as e:
            state["orderbook_error"] = str(e)

        try:
            trades = self.get_recent_trades(coin)
            if isinstance(trades, list) and trades:
                state["recent_trade_count"] = len(trades)
                state["last_trade_price"] = float(trades[0].get("px", "0"))
                state["last_trade_side"] = trades[0].get("side", "unknown")
        except Exception as e:
            state["trades_error"] = str(e)

        if state.get("mid_price") and state.get("prev_day_price"):
            state["price_change_pct"] = (
                (state["mid_price"] - state["prev_day_price"])
                / state["prev_day_price"] * 100
            )

        return state

    def build_all_markets_state(self, filter_min_volume: float = 0) -> List[Dict[str, Any]]:
        """Build state for all available perp markets."""
        meta_ctx = self.get_all_funding_rates()
        mids = self.get_all_mids()

        if not isinstance(meta_ctx, list) or len(meta_ctx) < 2:
            return []

        meta = meta_ctx[0]
        ctxs = meta_ctx[1]
        markets = []

        for i, asset in enumerate(meta.get("universe", [])):
            coin = asset["name"]
            ctx = ctxs[i] if i < len(ctxs) else {}

            day_volume = float(ctx.get("dayNtlVlm", "0"))
            if filter_min_volume > 0 and day_volume < filter_min_volume:
                continue

            mid = float(mids.get(coin, "0"))
            prev = float(ctx.get("prevDayPx", "0"))
            change_pct = ((mid - prev) / prev * 100) if prev > 0 else 0

            market = {
                "coin": coin,
                "mid_price": mid,
                "max_leverage": asset.get("maxLeverage", 50),
                "sz_decimals": asset.get("szDecimals", 2),
                "funding_rate": float(ctx.get("funding", "0")),
                "open_interest": float(ctx.get("openInterest", "0")),
                "day_volume": day_volume,
                "prev_day_price": prev,
                "price_change_pct": change_pct,
                "premium": float(ctx.get("premium", "0")),
            }
            markets.append(market)

        return markets

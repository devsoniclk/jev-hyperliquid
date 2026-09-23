"""Hyperliquid REST API client.

No API key needed for read-only market data.
Info API: POST https://api.hyperliquid.xyz/info
Exchange API: POST https://api.hyperliquid.xyz/exchange
"""

import requests
import time
from typing import Any, Dict, List, Optional


# Default leverage distribution for estimating liquidation zones.
# Maps leverage -> fraction of OI at that leverage level.
# Based on typical perp trader behavior.
LEVERAGE_DISTRIBUTION = {
    2: 0.20,
    3: 0.25,
    5: 0.25,
    10: 0.15,
    20: 0.10,
    50: 0.05,
}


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

    def get_recent_liquidations(self, coin: str = None) -> List[Dict]:
        """Fetch recent liquidation events from Hyperliquid (dudgsc method).

        Tries to fetch from the Xoomar liquidation API first, falls back
        to estimation from OI data.
        """
        # Try Xoomar API first
        try:
            resp = requests.get(
                "https://xoomar.com/api/markets/liquidations/recent",
                params={"symbol": coin} if coin else {},
                timeout=3,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and data:
                    return data
                if isinstance(data, dict) and data.get("data"):
                    return data["data"]
        except Exception:
            pass

        return []

    def estimate_liquidation_zones(
        self,
        coin: str,
        mid_price: float,
        open_interest: float,
        max_leverage: int,
        direction_bias: str = "long",
    ) -> Dict[str, Any]:
        """Estimate liquidation price zones from OI and leverage distribution.

        For longs: liq_price = entry_price * (1 - maintenance_margin / leverage)
        For shorts: liq_price = entry_price * (1 + maintenance_margin / leverage)
        Hyperliquid uses ~1% maintenance margin at max leverage.

        Returns zones with price levels and notional OI at each zone.
        """
        if not mid_price or not open_interest or open_interest <= 0:
            return {"long_liquidations": [], "short_liquidations": [], "summary": {}}

        # Maintenance margin ~1% (Hyperliquid tiered, but 1% is reasonable avg)
        maintenance_margin = 0.01

        long_zones = []
        short_zones = []
        total_long_oi = 0
        total_short_oi = 0

        # Estimate OI split (typically ~55/45 long/short in trending markets)
        long_oi_frac = 0.55 if direction_bias == "long" else 0.45
        short_oi_frac = 1.0 - long_oi_frac

        long_oi = open_interest * long_oi_frac
        short_oi = open_interest * short_oi_frac

        for lev, frac in LEVERAGE_DISTRIBUTION.items():
            if lev > max_leverage:
                continue

            # Long liquidation level
            long_liq_price = mid_price * (1 - maintenance_margin * lev)
            long_oi_at_lev = long_oi * frac
            total_long_oi += long_oi_at_lev

            long_zones.append({
                "leverage": lev,
                "liquidation_price": round(long_liq_price, 4),
                "distance_pct": round(-maintenance_margin * lev * 100, 2),
                "notional_oi_est": round(long_oi_at_lev, 2),
                "side": "long",
            })

            # Short liquidation level
            short_liq_price = mid_price * (1 + maintenance_margin * lev)
            short_oi_at_lev = short_oi * frac
            total_short_oi += short_oi_at_lev

            short_zones.append({
                "leverage": lev,
                "liquidation_price": round(short_liq_price, 4),
                "distance_pct": round(maintenance_margin * lev * 100, 2),
                "notional_oi_est": round(short_oi_at_lev, 2),
                "side": "short",
            })

        # Sort by distance from current price
        long_zones.sort(key=lambda z: z["distance_pct"], reverse=True)
        short_zones.sort(key=lambda z: z["distance_pct"])

        # Identify major clusters (>15% of OI)
        long_cluster = [z for z in long_zones if z["notional_oi_est"] > long_oi * 0.15]
        short_cluster = [z for z in short_zones if z["notional_oi_est"] > short_oi * 0.15]

        # Cascade risk: if a cluster is within 2% of current price
        cascade_long_risk = any(
            abs(z["distance_pct"]) < 2.0 for z in long_cluster
        )
        cascade_short_risk = any(
            abs(z["distance_pct"]) < 2.0 for z in short_cluster
        )

        summary = {
            "total_long_oi_est": round(total_long_oi, 2),
            "total_short_oi_est": round(total_short_oi, 2),
            "long_short_ratio": round(long_oi / short_oi, 2) if short_oi > 0 else 999,
            "nearest_long_liq": long_zones[0] if long_zones else None,
            "nearest_short_liq": short_zones[0] if short_zones else None,
            "major_long_clusters": len(long_cluster),
            "major_short_clusters": len(short_cluster),
            "cascade_long_risk": cascade_long_risk,
            "cascade_short_risk": cascade_short_risk,
        }

        return {
            "long_liquidations": long_zones,
            "short_liquidations": short_zones,
            "summary": summary,
        }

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

        # Liquidation zones — estimate from OI + leverage distribution
        try:
            liq = self.estimate_liquidation_zones(
                coin=coin,
                mid_price=state.get("mid_price", 0),
                open_interest=state.get("open_interest", 0),
                max_leverage=state.get("max_leverage", 50),
            )
            state["liquidation_zones"] = liq
        except Exception as e:
            state["liquidation_zones"] = {"error": str(e)}

        # Recent liquidation events (Xoomar API, best-effort)
        try:
            recent_liqs = self.get_recent_liquidations(coin)
            state["recent_liquidations"] = recent_liqs
            state["recent_liquidation_count"] = len(recent_liqs)
        except Exception:
            state["recent_liquidations"] = []
            state["recent_liquidation_count"] = 0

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

"""Jev-based trading strategy for Hyperliquid perps."""

from typing import Any, Dict, Optional
from jev_client import JevClient

# Stop-loss percentages: tight=1%, medium=2%, wide=4%
SL_PCTS = {"tight": 0.01, "medium": 0.02, "wide": 0.04}
DEFAULT_SL_PCT = 0.02

# Leverage tiers based on leverage_safe probability
LEV_TIERS = {0.6: 5, 0.4: 3}  # prob >= key → leverage value; else 1
MAX_LEVERAGE_CAP = 10
DEFAULT_CAPITAL = 10000.0
MAX_POSITION_PCT = 0.05


def compute_trade_levels(
    mid_price: float,
    direction: str,
    stop_level: str,
    leverage_safe_prob: float,
    max_leverage: int,
    size_fraction: float = 0.5,
    capital: float = DEFAULT_CAPITAL,
) -> Dict[str, Any]:
    """Compute concrete entry/SL/TP prices from Jev decisions.

    Same logic as Binance bot. Returns None-like dict if direction is flat.
    """
    if direction == "flat" or mid_price <= 0:
        return None

    # Stop loss & take profit
    sl_pct = SL_PCTS.get(stop_level, DEFAULT_SL_PCT)
    tp_pct = sl_pct * 2  # 2:1 R:R

    if direction == "long":
        sl_price = mid_price * (1 - sl_pct)
        tp_price = mid_price * (1 + tp_pct)
    else:  # short
        sl_price = mid_price * (1 + sl_pct)
        tp_price = mid_price * (1 - tp_pct)

    # Leverage: tiered by leverage_safe probability, capped
    leverage = 1
    for threshold, lev in sorted(LEV_TIERS.items(), reverse=True):
        if leverage_safe_prob >= threshold:
            leverage = lev
            break
    # Cap at max_leverage from exchange but never above MAX_LEVERAGE_CAP
    leverage = min(leverage, max_leverage, MAX_LEVERAGE_CAP)

    # Position size
    position_size_usd = capital * MAX_POSITION_PCT * leverage * size_fraction

    return {
        "entry_price": round(mid_price, 4),
        "stop_loss_price": round(sl_price, 4),
        "take_profit_price": round(tp_price, 4),
        "leverage": leverage,
        "leverage_safe_score": round(leverage_safe_prob, 3),
        "risk_reward_ratio": "2:1",
        "position_size_usd": round(position_size_usd, 2),
        "sl_pct": sl_pct,
        "tp_pct": tp_pct,
        "stop_level": stop_level,
    }


class HyperliquidStrategy:
    """Ask Jev the same questions as the Binance bot, adapted for perps."""

    def __init__(self, client: JevClient):
        self.client = client

    def _build_state_string(self, market: Dict[str, Any]) -> str:
        """Format market data as a state string for Jev."""
        lines = [
            f"Exchange: Hyperliquid (decentralized perpetuals)",
            f"Asset: {market.get('coin', 'UNKNOWN')}",
            f"Mid Price: ${market.get('mid_price', 'N/A')}",
            f"24h Change: {market.get('price_change_pct', 0):.2f}%",
            f"24h Volume: ${market.get('day_volume', 0):,.0f}",
            f"Open Interest: ${market.get('open_interest', 0):,.0f}",
            f"Funding Rate: {market.get('funding_rate', 0)*100:.4f}%",
            f"Premium: {market.get('premium', 0):.4f}",
            f"Max Leverage: {market.get('max_leverage', 'N/A')}x",
        ]
        if market.get("best_bid"):
            lines.append(f"Best Bid: ${market['best_bid']}")
        if market.get("best_ask"):
            lines.append(f"Best Ask: ${market['best_ask']}")
        if market.get("bid_depth"):
            lines.append(f"Bid Depth (top 5): {market['bid_depth']:.2f}")
        if market.get("ask_depth"):
            lines.append(f"Ask Depth (top 5): {market['ask_depth']:.2f}")
        if market.get("last_trade_price"):
            lines.append(f"Last Trade: ${market['last_trade_price']} ({market.get('last_trade_side', '?')})")

        # Liquidation zone data
        liq = market.get("liquidation_zones", {})
        if isinstance(liq, dict) and liq.get("summary"):
            s = liq["summary"]
            lines.append(f"\n--- Estimated Liquidation Zones ---")
            lines.append(f"Long/Short OI Ratio: {s.get('long_short_ratio', 'N/A')}")
            if s.get("nearest_long_liq"):
                nl = s["nearest_long_liq"]
                lines.append(f"Nearest Long Liquidation: ${nl['liquidation_price']} ({nl['distance_pct']}% below, {nl['leverage']}x lev)")
            if s.get("nearest_short_liq"):
                ns = s["nearest_short_liq"]
                lines.append(f"Nearest Short Liquidation: ${ns['liquidation_price']} ({ns['distance_pct']}% above, {ns['leverage']}x lev)")
            lines.append(f"Major Long Clusters: {s.get('major_long_clusters', 0)} zones with >15% of long OI")
            lines.append(f"Major Short Clusters: {s.get('major_short_clusters', 0)} zones with >15% of short OI")
            lines.append(f"Cascade Risk (longs): {'YES - near current price' if s.get('cascade_long_risk') else 'Low'}")
            lines.append(f"Cascade Risk (shorts): {'YES - near current price' if s.get('cascade_short_risk') else 'Low'}")

            # Show top 3 long liquidation zones by OI concentration
            long_liqs = liq.get("long_liquidations", [])
            if long_liqs:
                top_long = sorted(long_liqs, key=lambda z: z["notional_oi_est"], reverse=True)[:3]
                lines.append(f"Top Long Liq Zones: " + ", ".join(
                    f"${z['liquidation_price']} ({z['notional_oi_est']:.0f} OI @ {z['leverage']}x)" for z in top_long
                ))
            short_liqs = liq.get("short_liquidations", [])
            if short_liqs:
                top_short = sorted(short_liqs, key=lambda z: z["notional_oi_est"], reverse=True)[:3]
                lines.append(f"Top Short Liq Zones: " + ", ".join(
                    f"${z['liquidation_price']} ({z['notional_oi_est']:.0f} OI @ {z['leverage']}x)" for z in top_short
                ))

        # Recent liquidation events
        recent_count = market.get("recent_liquidation_count", 0)
        if recent_count > 0:
            lines.append(f"Recent Liquidation Events: {recent_count}")

        return "\n".join(lines)

    def evaluate(self, market: Dict[str, Any]) -> Dict[str, Any]:
        """Run all Jev questions on a market. Returns a decision dict with trade levels."""
        state = self._build_state_string(market)
        coin = market.get("coin", "UNKNOWN")
        mid_price = market.get("mid_price")
        max_leverage = market.get("max_leverage", 50)
        result = {"coin": coin, "mid_price": mid_price}

        questions = {
            "direction": {
                "type": "choice",
                "instructions": f"What is the most likely 1h-4h price direction for {coin} perpetual on Hyperliquid?",
                "criteria": {
                    "long": "Price likely to rise 1-4% in next 1-4 hours",
                    "short": "Price likely to fall 1-4% in next 1-4 hours",
                    "flat": "No clear directional edge, likely range-bound",
                },
            },
            "confidence": {
                "type": "score",
                "instructions": f"How confident are you in this directional call for {coin}?",
                "criteria": ["very low confidence", "low", "moderate", "high", "very high conviction"],
            },
            "edge": {
                "type": "score",
                "instructions": f"What is the risk/reward edge for a leveraged trade on {coin} right now?",
                "criteria": ["terrible R:R", "poor", "neutral", "favorable", "excellent R:R"],
            },
            "leverage_safe": {
                "type": "noul",
                "instructions": (
                    f"Is it safe to use leverage on {coin} perpetual right now? Consider volatility, "
                    "liquidation pressure, funding rate risk, and sudden move probability. "
                    "Yes = leverage is acceptable, No = avoid leverage."
                ),
            },
            "stop_loss": {
                "type": "choice",
                "instructions": f"What stop loss distance is appropriate for {coin}? Consider current volatility and price action.",
                "criteria": {
                    "tight": "1% stop. Low volatility, clear support/resistance levels.",
                    "medium": "2% stop. Normal volatility, some uncertainty.",
                    "wide": "4% stop. High volatility, choppy price action, need room to breathe.",
                },
            },
            "funding_bias": {
                "type": "choice",
                "instructions": f"Given the funding rate and OI, is there a funding squeeze or carry trade opportunity for {coin}?",
                "criteria": {
                    "long_squeeze": "Shorts are overcrowded, funding favors longs - squeeze up likely",
                    "short_squeeze": "Longs are overcrowded, funding favors shorts - squeeze down likely",
                    "neutral": "No significant funding bias",
                },
            },
            "volatility_regime": {
                "type": "choice",
                "instructions": f"What is the current volatility regime for {coin}?",
                "criteria": {
                    "low_vol": "Compressed, likely to stay range-bound or break out soon",
                    "normal_vol": "Typical volatility for this asset",
                    "high_vol": "Elevated volatility, wider stops needed",
                    "extreme_vol": "Extreme moves, very risky to trade",
                },
            },
            "liquidity_score": {
                "type": "score",
                "instructions": f"Is the orderbook depth and volume sufficient for a clean leveraged entry on {coin}?",
                "criteria": ["extremely thin", "thin", "adequate", "deep", "very deep liquidity"],
            },
            "liquidation_cluster": {
                "type": "choice",
                "instructions": f"Based on the estimated liquidation zones for {coin}, where are the largest liquidation clusters relative to the current price?",
                "criteria": {
                    "above_price": "Majority of liquidation clusters are above current price (short liquidations dominate — bullish magnet)",
                    "below_price": "Majority of liquidation clusters are below current price (long liquidations dominate — bearish magnet)",
                    "balanced": "Liquidation clusters are roughly balanced above and below",
                    "no_cluster": "No significant liquidation clusters identified",
                },
            },
            "cascade_risk": {
                "type": "score",
                "instructions": f"What is the liquidation cascade risk for {coin}? Consider proximity of large liquidation zones to current price and potential for forced selling/buying cascades.",
                "criteria": ["no cascade risk", "low risk", "moderate risk", "high cascade risk", "extreme — chain reaction likely"],
            },
        }

        try:
            response = self.client.decide(state, questions)
            # API returns "answers" (or "decisions" for backward compat)
            raw = response.get("answers") or response.get("decisions") or {}

            # Helper to extract value from typed response objects
            def _val(key, default=None):
                v = raw.get(key)
                if isinstance(v, dict):
                    # choice -> choice field; score -> score/probability; noul -> noul
                    return v.get("choice") or v.get("score") or v.get("probability") or v.get("noul") or default
                return v if v is not None else default

            def _prob(key, default=0.0):
                """Extract probability/confidence from a typed response."""
                v = raw.get(key)
                if isinstance(v, dict):
                    p = v.get("probability") or v.get("confidence") or v.get("noul") or v.get("score")
                    try:
                        return float(p)
                    except (TypeError, ValueError):
                        return default
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return default

            direction = str(_val("direction", "flat"))
            confidence = _prob("confidence")
            edge = _prob("edge")
            funding = str(_val("funding_bias", "neutral"))
            vol = str(_val("volatility_regime", "normal_vol"))
            liquidity = _prob("liquidity_score")
            liq_cluster = str(_val("liquidation_cluster", "no_cluster"))
            cascade = _prob("cascade_risk")

            # Parse leverage_safe (noul question) — probability from noul field
            lev_raw = raw.get("leverage_safe", {})
            if isinstance(lev_raw, dict):
                # noul is 0-1; higher = more likely "Yes" (safe)
                leverage_safe_prob = float(lev_raw.get("noul", 0))
            else:
                leverage_safe_prob = 0.0

            # Parse stop_loss choice
            stop_level = str(_val("stop_loss", "medium"))

            result.update({
                "direction": direction,
                "confidence": confidence,
                "edge": edge,
                "leverage_safe": leverage_safe_prob,
                "stop_loss_level": stop_level,
                "funding_bias": funding,
                "volatility_regime": vol,
                "liquidity_score": liquidity,
                "liquidation_cluster": liq_cluster,
                "cascade_risk_score": cascade,
                "raw_decisions": raw,
            })

            if direction == "flat":
                result["action"] = "hold"
                result["reason"] = "No directional edge"
            elif confidence < 0.5:
                result["action"] = "hold"
                result["reason"] = f"Confidence too low ({confidence:.2f})"
            elif edge < 0.3:
                result["action"] = "hold"
                result["reason"] = f"Edge too thin ({edge:.2f})"
            elif liquidity < 0.3:
                result["action"] = "hold"
                result["reason"] = f"Liquidity insufficient ({liquidity:.2f})"
            elif vol == "extreme_vol":
                result["action"] = "hold"
                result["reason"] = "Extreme volatility regime"
            elif cascade > 0.8:
                result["action"] = "hold"
                result["reason"] = f"High cascade risk ({cascade:.2f}) — avoid leveraged entry"
            else:
                result["action"] = "trade"
                result["side"] = "buy" if direction == "long" else "sell"
                result["reason"] = (
                    f"{direction.upper()} | conf={confidence:.2f} edge={edge:.2f} "
                    f"funding={funding} vol={vol} liq={liquidity:.2f} "
                    f"liq_cluster={liq_cluster} cascade={cascade:.2f}"
                )

                # Compute concrete trade levels
                # Size fraction from confidence + edge (0.25 to 1.0)
                size_fraction = max(0.25, min(1.0, confidence * edge + 0.2))
                levels = compute_trade_levels(
                    mid_price=mid_price,
                    direction=direction,
                    stop_level=stop_level,
                    leverage_safe_prob=leverage_safe_prob,
                    max_leverage=max_leverage,
                    size_fraction=size_fraction,
                )
                if levels:
                    result.update(levels)

        except Exception as e:
            result["action"] = "hold"
            result["reason"] = f"Jev error: {e}"
            result["error"] = str(e)

        return result

    def scan_markets(self, markets: list, min_confidence: float = 0.55, min_edge: float = 0.1) -> list:
        """Evaluate all markets and filter for actionable ones."""
        results = []
        for m in markets:
            eval_result = self.evaluate(m)
            results.append(eval_result)
        actionable = [
            r for r in results
            if r.get("action") == "trade"
            and r.get("confidence", 0) >= min_confidence
            and r.get("edge", 0) >= min_edge
        ]
        actionable.sort(key=lambda x: x.get("edge", 0) * x.get("confidence", 0), reverse=True)
        return actionable, results

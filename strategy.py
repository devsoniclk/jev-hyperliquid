"""Jev-based trading strategy for Hyperliquid perps."""

from typing import Any, Dict, Optional
from jev_client import JevClient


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
        return "\n".join(lines)

    def evaluate(self, market: Dict[str, Any]) -> Dict[str, Any]:
        """Run all Jev questions on a market. Returns a decision dict."""
        state = self._build_state_string(market)
        coin = market.get("coin", "UNKNOWN")
        result = {"coin": coin, "mid_price": market.get("mid_price")}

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
        }

        try:
            decisions = self.client.decide(state, questions)
            raw = decisions.get("decisions", {})

            direction = raw.get("direction", "flat")
            confidence = float(raw.get("confidence", 0))
            edge = float(raw.get("edge", 0))
            funding = raw.get("funding_bias", "neutral")
            vol = raw.get("volatility_regime", "normal_vol")
            liquidity = float(raw.get("liquidity_score", 0))

            result.update({
                "direction": direction,
                "confidence": confidence,
                "edge": edge,
                "funding_bias": funding,
                "volatility_regime": vol,
                "liquidity_score": liquidity,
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
            else:
                result["action"] = "trade"
                result["side"] = "buy" if direction == "long" else "sell"
                result["reason"] = (
                    f"{direction.upper()} | conf={confidence:.2f} edge={edge:.2f} "
                    f"funding={funding} vol={vol} liq={liquidity:.2f}"
                )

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

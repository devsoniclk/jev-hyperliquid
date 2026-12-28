"""CLI entry point for Jev Hyperliquid trading bot."""

import argparse
import json
import os
import sys
import time
import yaml

from hyperliquid_client import HyperliquidClient
from jev_client import JevClient
from strategy import HyperliquidStrategy
from risk_manager import RiskManager
from paper_trader import PaperTrader


def load_config():
    config_path = os.path.join(os.path.dirname(__file__), "config.yaml")
    if os.path.exists(config_path):
        with open(config_path) as f:
            return yaml.safe_load(f)
    return {}


def cmd_scan(args, config):
    """Scan Hyperliquid markets and get Jev decisions."""
    hl = HyperliquidClient(config.get("base_url", "https://api.hyperliquid.xyz"))
    strategy_cfg = config.get("strategy", {})

    min_vol = strategy_cfg.get("universe_filter", {}).get("min_volume_24h", 1000000)

    print("Fetching Hyperliquid market data...")
    markets = hl.build_all_markets_state(filter_min_volume=min_vol)
    print(f"Found {len(markets)} markets with 24h volume > ${min_vol:,.0f}")
    print()

    if args.json:
        print(json.dumps(markets, indent=2))
        return markets

    # Display top markets
    print(f"{'Coin':<10} {'Price':>12} {'24h Chg':>8} {'Volume':>14} {'OI':>14} {'Fund':>8}")
    print("-" * 70)
    for m in sorted(markets, key=lambda x: x.get("day_volume", 0), reverse=True)[:30]:
        coin = m.get("coin", "?")
        price = m.get("mid_price", 0)
        chg = m.get("price_change_pct", 0)
        vol = m.get("day_volume", 0)
        oi = m.get("open_interest", 0)
        fund = m.get("funding_rate", 0) * 100
        print(f"{coin:<10} ${price:>10,.4f} {chg:>+7.2f}% ${vol:>12,.0f} ${oi:>12,.0f} {fund:>+7.4f}%")

    if not args.markets_only:
        print()
        if not os.getenv("OPENROUTER_API_KEY"):
            print("Set OPENROUTER_API_KEY to run Jev analysis.")
            return markets

        jev = JevClient()
        strategy = HyperliquidStrategy(jev)

        top = markets[:args.top]
        print(f"Running Jev analysis on top {len(top)} markets...")
        actionable, all_results = strategy.scan_markets(
            top,
            min_confidence=strategy_cfg.get("min_confidence", 0.55),
            min_edge=strategy_cfg.get("min_edge", 0.1),
        )

        print(f"\n--- Jev Results ({len(all_results)} analyzed) ---")
        for r in all_results:
            icon = "🟢" if r.get("action") == "trade" else "⚪"
            print(f"{icon} {r.get('coin', '?'):>8}: {r.get('action', 'hold'):>5} | "
                  f"conf={r.get('confidence', 0):.2f} edge={r.get('edge', 0):.2f} | "
                  f"{r.get('reason', '')}")

        if actionable:
            print(f"\n--- Top Signals ({len(actionable)} actionable) ---")
            for r in actionable:
                print(f"  {r.get('side', '?').upper():>5} {r['coin']} @ ${r.get('mid_price', 0):,.4f}")
                print(f"        {r.get('reason', '')}")
        else:
            print("\nNo actionable signals found.")

    return markets


def cmd_decide(args, config):
    """Get Jev decision for a specific coin."""
    if not os.getenv("OPENROUTER_API_KEY"):
        print("ERROR: Set OPENROUTER_API_KEY in .env")
        sys.exit(1)

    hl = HyperliquidClient(config.get("base_url", "https://api.hyperliquid.xyz"))
    jev = JevClient()
    strategy = HyperliquidStrategy(jev)

    print(f"Fetching market data for {args.coin}...")
    state = hl.build_market_state(args.coin)

    # Show market state without full liquidation zone detail (shown in decision)
    state_display = {k: v for k, v in state.items() if k not in ("liquidation_zones",)}
    print(json.dumps(state_display, indent=2))

    # Show liquidation zones summary
    liq = state.get("liquidation_zones", {})
    if isinstance(liq, dict) and liq.get("summary"):
        s = liq["summary"]
        print(f"\n{'='*60}")
        print(f"  LIQUIDATION ZONES — {args.coin}")
        print(f"{'='*60}")
        print(f"  Long/Short OI Ratio: {s.get('long_short_ratio', 'N/A')}")
        if s.get("nearest_long_liq"):
            nl = s["nearest_long_liq"]
            print(f"  Nearest Long Liq:  ${nl['liquidation_price']:>12,.4f}  ({nl['distance_pct']:>+.2f}%)  {nl['leverage']}x")
        if s.get("nearest_short_liq"):
            ns = s["nearest_short_liq"]
            print(f"  Nearest Short Liq: ${ns['liquidation_price']:>12,.4f}  ({ns['distance_pct']:>+.2f}%)  {ns['leverage']}x")
        print(f"  Major Long Clusters:  {s.get('major_long_clusters', 0)}")
        print(f"  Major Short Clusters: {s.get('major_short_clusters', 0)}")
        cascade_l = "⚠️  YES" if s.get("cascade_long_risk") else "✅ Low"
        cascade_s = "⚠️  YES" if s.get("cascade_short_risk") else "✅ Low"
        print(f"  Cascade Risk Longs:   {cascade_l}")
        print(f"  Cascade Risk Shorts:  {cascade_s}")

        # Detailed zones table
        long_liqs = liq.get("long_liquidations", [])
        short_liqs = liq.get("short_liquidations", [])
        if long_liqs or short_liqs:
            print(f"\n  {'Side':<6} {'Lev':>4} {'Liq Price':>14} {'Distance':>10} {'Est OI':>14}")
            print(f"  {'-'*52}")
            for z in sorted(long_liqs, key=lambda x: x["liquidation_price"], reverse=True):
                print(f"  {'LONG':<6} {z['leverage']:>3}x ${z['liquidation_price']:>12,.4f} {z['distance_pct']:>+8.2f}% ${z['notional_oi_est']:>12,.0f}")
            for z in sorted(short_liqs, key=lambda x: x["liquidation_price"]):
                print(f"  {'SHORT':<6} {z['leverage']:>3}x ${z['liquidation_price']:>12,.4f} {z['distance_pct']:>+8.2f}% ${z['notional_oi_est']:>12,.0f}")
        print(f"{'='*60}")

    print()

    print("Asking Jev...")
    decision = strategy.evaluate(state)

    # Show formatted decision with trade levels
    coin = decision.get("coin", args.coin)
    action = decision.get("action", "hold")
    direction = decision.get("direction", "flat")
    mid_price = decision.get("mid_price", 0)

    if action == "trade" and "entry_price" in decision:
        entry = decision["entry_price"]
        sl = decision["stop_loss_price"]
        tp = decision["take_profit_price"]
        lev = decision["leverage"]
        rr = decision.get("risk_reward_ratio", "2:1")
        size = decision["position_size_usd"]
        sl_lvl = decision.get("stop_loss_level", "?")
        lev_score = decision.get("leverage_safe_score", 0)

        print()
        print(f"{'COIN':<8} | {'DIR':<6} | {'ENTRY':>12} | {'SL':>12} | {'TP':>12} | {'LEV':>4} | {'R:R':>4} | {'SIZE':>10}")
        print("-" * 80)
        print(f"{coin:<8} | {direction.upper():<6} | ${entry:>10,.4f} | ${sl:>10,.4f} | ${tp:>10,.4f} | {lev:>3}x | {rr:>4} | ${size:>8,.2f}")
        print()
        print(f"  SL Level: {sl_lvl} ({decision.get('sl_pct', 0)*100:.1f}%) | "
              f"Leverage Safe Score: {lev_score:.3f} | "
              f"Confidence: {decision.get('confidence', 0):.2f} | Edge: {decision.get('edge', 0):.2f}")
        print(f"  Funding: {decision.get('funding_bias', '?')} | "
              f"Volatility: {decision.get('volatility_regime', '?')} | "
              f"Liquidity: {decision.get('liquidity_score', 0):.2f}")
        print(f"  Liq Cluster: {decision.get('liquidation_cluster', '?')} | "
              f"Cascade Risk: {decision.get('cascade_risk_score', 0):.2f}")
    else:
        print(f"\n  {coin}: HOLD — {decision.get('reason', 'no trade signal')}")

    print()
    print("Full decision JSON:")
    print(json.dumps(decision, indent=2))
    return decision


def cmd_trade(args, config):
    """Execute paper trades based on Jev signals."""
    if not os.getenv("OPENROUTER_API_KEY"):
        print("ERROR: Set OPENROUTER_API_KEY in .env")
        sys.exit(1)

    hl = HyperliquidClient(config.get("base_url", "https://api.hyperliquid.xyz"))
    jev = JevClient()
    strategy = HyperliquidStrategy(jev)
    risk = RiskManager(**config.get("risk", {}))
    paper_cfg = config.get("paper_trading", {})
    trader = PaperTrader(
        initial_balance=paper_cfg.get("initial_balance", 10000.0),
        log_file=paper_cfg.get("log_file", "paper_trades.json"),
    )

    # Check stops on open positions
    print("Checking open positions...")
    mids = hl.get_all_mids()
    closed = trader.check_stops({k: float(v) for k, v in mids.items()})
    for c in closed:
        print(f"  CLOSED {c['coin']}: PnL ${c['pnl']:+.2f} ({c['reason']})")

    # Scan for new trades
    strategy_cfg = config.get("strategy", {})
    min_vol = strategy_cfg.get("universe_filter", {}).get("min_volume_24h", 1000000)
    markets = hl.build_all_markets_state(filter_min_volume=min_vol)
    top = markets[:args.top]

    print(f"\nScanning {len(top)} markets...")
    actionable, _ = strategy.scan_markets(
        top,
        min_confidence=strategy_cfg.get("min_confidence", 0.55),
        min_edge=strategy_cfg.get("min_edge", 0.1),
    )

    print(f"Found {len(actionable)} actionable signals")

    for decision in actionable:
        coin = decision["coin"]
        # Check if already holding
        already = any(p["coin"] == coin for p in trader.positions)
        if already:
            print(f"  SKIP {coin}: already in position")
            continue

        market = next((m for m in markets if m["coin"] == coin), decision)
        sized = risk.size_for_trade(
            decision, trader.balance, market, len(trader.positions)
        )

        if not sized.get("trade"):
            print(f"  SKIP {coin}: {sized.get('reason', 'risk block')}")
            continue

        result = trader.open_position(sized)
        if result["ok"]:
            pos = result["position"]
            print(f"  OPENED {pos['side'].upper()} {coin} @ ${pos['entry_price']:,.4f}")
            print(f"    Size: {pos['size']:.4f} | Lev: {pos['leverage']}x | Margin: ${pos['margin']:.2f}")
            print(f"    SL: ${pos['stop_loss']:,.4f} | TP: ${pos['take_profit']:,.4f}")
        else:
            print(f"  FAIL {coin}: {result['reason']}")

    # Show stats
    stats = trader.get_stats()
    print(f"\n--- Paper Trading Stats ---")
    print(f"Available balance: ${stats['balance']:,.2f}")
    print(f"Paper equity excluding unrealized PnL: ${stats['equity_excluding_unrealized_pnl']:,.2f} ({stats['total_return_pct']:+.2f}%)")
    print(f"Trades: {stats['total_trades']} | Win: {stats['wins']} | Loss: {stats['losses']} | WR: {stats['win_rate']:.1f}%")
    print(f"Open: {stats['open_positions']} | Margin: ${stats['margin_in_use']:,.2f}")


def cmd_stats(args, config):
    """Show paper trading stats."""
    paper_cfg = config.get("paper_trading", {})
    trader = PaperTrader(
        initial_balance=paper_cfg.get("initial_balance", 10000.0),
        log_file=paper_cfg.get("log_file", "paper_trades.json"),
    )
    stats = trader.get_stats()

    print("=== Paper Trading Stats ===")
    for k, v in stats.items():
        if isinstance(v, float):
            print(f"  {k}: {v:,.2f}")
        else:
            print(f"  {k}: {v}")

    if trader.positions:
        print(f"\n=== Open Positions ({len(trader.positions)}) ===")
        for p in trader.positions:
            print(f"  {p['side'].upper()} {p['coin']} @ ${p['entry_price']:,.4f}")
            print(f"    Size: {p['size']:.4f} | Lev: {p['leverage']}x | Margin: ${p['margin']:.2f}")
            print(f"    SL: ${p['stop_loss']:,.4f} | TP: ${p['take_profit']:,.4f}")


def main():
    parser = argparse.ArgumentParser(description="Jev Hyperliquid Trading Bot")
    sub = parser.add_subparsers(dest="command")

    p_scan = sub.add_parser("scan", help="Scan Hyperliquid markets")
    p_scan.add_argument("--json", action="store_true", help="Output raw JSON")
    p_scan.add_argument("--markets-only", action="store_true", help="Skip Jev analysis")
    p_scan.add_argument("--top", type=int, default=10, help="Top N markets to analyze")

    p_decide = sub.add_parser("decide", help="Get Jev decision for a coin")
    p_decide.add_argument("coin", help="Coin symbol (e.g. BTC, ETH)")

    p_trade = sub.add_parser("trade", help="Run paper trading cycle")
    p_trade.add_argument("--top", type=int, default=10, help="Top N markets to scan")

    p_stats = sub.add_parser("stats", help="Show paper trading stats")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    config = load_config()

    {"scan": cmd_scan, "decide": cmd_decide, "trade": cmd_trade, "stats": cmd_stats}[args.command](args, config)


if __name__ == "__main__":
    main()

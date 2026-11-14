# Jev Hyperliquid Trading Bot

A Jev-powered trading bot for [Hyperliquid](https://hyperliquid.xyz) perpetual futures exchange.


## ⚡ Hyperliquid L1 Architecture

```mermaid
sequenceDiagram
    autonumber
    participant HL_L1 as Hyperliquid L1 WebSocket Feed
    participant Bot as Jev Hyperliquid Bot
    participant Risk as Margin & Liquidation Guard
    participant OrderRouter as L1 Order Router (SDK / EIP-712 Signing)

    HL_L1->>Bot: Stream Orderbook & User State
    Bot->>Bot: Evaluate Strategy Signals & Funding Rates
    Bot->>Risk: Check Margin Ratio & Liquidation Distance
    alt Risk Approved
        Risk->>OrderRouter: Generate Signed L1 Action
        OrderRouter->>HL_L1: Submit EIP-712 Order (Sub-Second)
        HL_L1-->>OrderRouter: Match / Fill Confirmation
    else Rejected
        Risk-->>Bot: Abort (Margin Below Threshold)
    end
```

---

## What is this?

- **Hyperliquid**: Decentralized perpetual futures exchange on its own L1. Supports 50x+ leverage on crypto perps.
- **Jev**: TypeSafe AI's System One model — typed decisions at 28ms/$0.00003 per query via OpenRouter.

## Architecture

| File | Purpose |
|------|---------|
| `hyperliquid_client.py` | REST client for Hyperliquid Info API (market data, orderbook, OI, funding) |
| `jev_client.py` | OpenRouter client for Jev typed decisions |
| `strategy.py` | Asks Jev 6 questions per market (direction, confidence, edge, funding, vol, liquidity) |
| `risk_manager.py` | Position sizing, SL/TP, leverage limits, trailing stops |
| `paper_trader.py` | Paper trading engine with persistent state |
| `run.py` | CLI entry point |
| `config.yaml` | Configuration |

## Setup

```bash
cd ~/Projects/jev-hyperliquid
cp .env.example .env
# Edit .env and add your OPENROUTER_API_KEY
pip install requests pyyaml
```

## Usage

### Scan markets (no API key needed)
```bash
python run.py scan --markets-only      # Just show market data
python run.py scan                      # Full scan with Jev analysis
python run.py scan --top 20 --json     # Top 20 markets as JSON
```

### Get Jev decision for a single coin
```bash
python run.py decide BTC
python run.py decide ETH
```

### Run paper trading cycle
```bash
python run.py trade                     # Check stops, scan, open new trades
python run.py trade --top 15            # Scan top 15 by volume
```

### View stats
```bash
python run.py stats
```

## Risk Management

- Max leverage: 10x (configurable)
- Max position: 5% of balance
- Stop loss: 3% from entry
- Take profit: 6% from entry
- Trailing stop: 2%
- Max concurrent positions: 5
- Position sizing scales down with lower confidence/edge scores

## Jev Questions

For each market, Jev is asked:

1. **Direction**: long/short/flat (1-4h horizon)
2. **Confidence**: 0-1 score
3. **Edge**: 0-1 risk/reward score
4. **Funding bias**: long squeeze / short squeeze / neutral
5. **Volatility regime**: low / normal / high / extreme
6. **Liquidity score**: 0-1 orderbook quality

A trade fires only if: direction != flat AND confidence >= 0.55 AND edge >= 0.1 AND liquidity >= 0.3 AND vol != extreme.

## Hyperliquid API

- **Info API**: `POST https://api.hyperliquid.xyz/info` — read-only, no auth needed
- **Exchange API**: `POST https://api.hyperliquid.xyz/exchange` — requires wallet signing
- Actions: `meta`, `allMids`, `clearinghouseState`, `l2Book`, `recentTrades`, `metaAndAssetCtxs`

## Notes

- Paper trading only. Live trading requires Hyperliquid wallet integration.
- No API key needed for market data scanning.
- Python 3.9+ compatible.
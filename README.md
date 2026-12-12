# StockGuard Agent

**Human-in-the-loop risk guard for tokenized-stock portfolios on Base.**

StockGuard reads a portfolio snapshot of tokenized stocks (example: NVDAx, TSLAx) and flags risk before it becomes a loss. The agent **proposes** actions; a human **approves** them. Paper mode only: **no private keys, no signing, no custody of funds.**

## What it checks
- **Concentration** — single-name weight above your limit (e.g. NVDAx at 62% of the portfolio)
- **Stop-loss** — position down past your threshold
- **Take-profit** — position up past your target, suggest trimming
- **Cash buffer** — stablecoin/cash reserve below your minimum

## Example snapshot run
| Position | Weight | Signal |
|---|---|---|
| NVDAx | 62% | ⚠️ Concentration — propose trim to 40% |
| TSLAx | 28% | ✅ Within limits |
| Cash | 10% | ⚠️ Buffer low — propose rebuild to 20% |

Output: a human-readable proposal list. Nothing executes without explicit human approval.

## Status
- Prototype by HACK-BLACKSITE (Jose Enrique Castillo Castillo) for Base Stocks Maxxing — Agentic Stock Finance track
- Tests: 12/12 passing
- No contracts deployed, no project token, no Builder Code yet
- Metrics baseline: 0 users / 0 volume (pre-launch, paper mode)

## Links
- X: https://x.com/GlobalTExpress/status/2131898592562749860 (@buildonbase)
- Telegram: @globaltrackexpress

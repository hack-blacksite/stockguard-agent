# StockGuard Agent

**A risk-guard agent for tokenized-stock portfolios on Base.**
Built by HACK-BLACKSITE for Base Stocks Maxxing Season (Agentic track).

Tokenized stocks make equity exposure programmable — but portfolios still
need guardrails. StockGuard Agent watches a tokenized-stock portfolio
snapshot and flags the risks humans miss: single-name concentration,
stop-loss breaches, take-profit zones, and thin cash buffers. Every output
is a **proposal for human review**. The agent holds no keys, signs nothing,
and moves no funds.

## What it does

- Concentration check: flags any symbol above a configurable weight limit.
- Stop-loss review: flags positions down beyond a configured threshold.
- Take-profit review: flags positions up beyond a configured threshold.
- Cash-buffer check: flags portfolios with too little cash/stable reserve.
- Severity-ranked, plain-language proposals (info / warning / critical).

## Run the demo

```bash
python3 demo.py
```

Sample output (demo data, paper mode):

```
StockGuard Agent — portfolio risk report (paper mode)
Positions value: $28,384.00  Cash/stable: $1,850.00 (6.1%)
Weights: AAPLx 30.71%, MSFTx 16.99%, NVDAx 25.8%, TSLAx 20.39%
Proposals (human review required, nothing executes automatically):
  [CRITICAL] REVIEW_EXIT NVDAx: NVDAx is down -15.6% from cost basis (stop-loss review at -12%).
  [INFO] TAKE_PROFIT TSLAx: TSLAx is up 50.2% from cost basis (take-profit review at +40%).
  [WARNING] RAISE_CASH -: Cash/stable buffer is 6.1% (minimum 10%). Consider raising cash before adding new positions.
```

## Autonomous paper agent (acts alone)

StockGuard is a real agent loop, not only proposals:
**perceive prices → evaluate risk → decide → execute paper trades by
itself → audit → persist → repeat.** It sells on stop-loss, trims
concentration to the limit, takes partial profit, and raises the cash
buffer — with fees, slippage, idempotency keys, a ledger, atomic state,
an append-only audit log, a kill-switch file, and a max-loss halt.
Paper only by construction: live mode is refused, no keys, no signing,
no real funds.

```bash
# 6-tick autonomous demo market (executes paper trades alone)
python3 src/agent.py

# Watch a portfolio/price JSON and act on every change alone
python3 src/agent.py --input portfolio.example.json --watch --interval 5

# Emergency stop: create the kill-switch file
python3 src/agent.py --input portfolio.example.json --watch --kill-switch STOP
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

25 tests: the original 12 risk-rule tests plus 13 autonomous-agent tests
(stop-loss/trim/take-profit/cash execution, multi-tick loop, live-mode
refusal, kill switch, max-loss halt, no-short/no-negative-cash, invalid
prices, state+audit persistence, watch mode).

## Design choices

- **Paper-mode by design.** No keys, no signing, no real funds, no trading.
  Proposals only; a human decides.
- **Zero dependencies.** Python 3 standard library only.
- **Configurable rules.** Every threshold is a parameter, not a constant.

## Roadmap

- Read-only Base RPC balance snapshots for tokenized-stock contracts.
- Price-feed adapters with staleness checks.
- Alert delivery (Telegram/WhatsApp) for critical proposals.
- Shareable strategy profiles with creator attribution.

## Disclaimer

Informational tool only. Not financial, investment, legal, or tax advice.
Nothing here is an offer or solicitation to buy or sell any security,
including tokenized stocks. Builders and users are responsible for their
own legal and regulatory compliance where they operate.

## License

MIT — see [LICENSE](LICENSE).

---

# StockGuard Agent (español)

Agente guardián de riesgo para carteras de acciones tokenizadas en Base,
construido por HACK-BLACKSITE para Base Stocks Maxxing Season (track
Agentic). Revisa concentración por símbolo, stop-loss, take-profit y
colchón de efectivo, y entrega propuestas con severidad para revisión
humana. Modo papel por diseño: sin claves, sin firmar, sin mover fondos.
Demo: `python3 demo.py`. Pruebas: `python3 -m unittest discover -s tests -v`
(12/12). Licencia MIT.

<p align="center">
  <img src="1000238219_5_v87i.jpg" alt="HACK-BLACKSITE" width="140">
</p>

# StockGuard Agent

**A human-in-the-loop risk guard for tokenized-stock portfolios, with an autonomous paper-trading loop.**  

 

Built by HACK-BLACKSITE for Base Stocks Maxxing Season (Agentic track).

Tokenized stocks make equity exposure programmable, but portfolios still need
guardrails. StockGuard evaluates a portfolio snapshot and flags single-name
concentration, stop-loss breaches, take-profit zones and thin cash buffers.
In proposal mode every output is for human review. In autonomous mode the
agent acts on its own, but only inside a local paper broker.

> **Paper mode only.** StockGuard holds no keys, signs nothing, has no
> custody and moves no funds. It refuses any mode other than `paper`.
> The current release works offline from a JSON snapshot; it does not yet
> read balances or prices from Base.

## Quick start

Requirements: Python 3.10 or newer. There are no third-party dependencies.

```bash
git clone https://github.com/hack-blacksite/stockguard-agent.git
cd stockguard-agent
python3 demo.py
```

Exact demo output:

```text
StockGuard Agent — portfolio risk report (paper mode)
Positions value: $28,384.00  Cash/stable: $1,850.00 (6.1%)
Weights: AAPLx 30.71%, MSFTx 16.99%, NVDAx 25.80%, TSLAx 20.39%
Proposals (human review required, nothing executes automatically):
  [CRITICAL] REVIEW_EXIT NVDAx: NVDAx is down -15.6% from cost basis (stop-loss review at -12%).
  [WARNING] RAISE_CASH -: Cash/stable buffer is 6.1% (minimum 10%). Consider raising cash before adding new positions.
  [INFO] TAKE_PROFIT TSLAx: TSLAx is up 50.2% from cost basis (take-profit review at +40%).
```

Proposals are severity-ranked: critical first, then warning, then info.

## Autonomous paper agent

The agent loop is **perceive prices → evaluate risk → decide → execute
paper trades → audit → persist → repeat**. It sells on stop-loss, trims
concentrated positions back to the limit, sells 25% of a position in the
take-profit zone, and raises cash from the largest position that has not
already traded in the same tick.

```bash
python3 src/agent.py
```

This runs a deterministic six-tick paper market (NVDAx falls through the
stop-loss, TSLAx runs into take-profit) and prints:

```text
tick 1 EXECUTED RAISE_CASH SELL 4.79565 AAPLx @ $231.98 (paper, fee $1.11) cash=$2961.40
tick 3 EXECUTED RAISE_CASH SELL 0.16542 NVDAx @ $157.99 (paper, fee $0.03) cash=$2987.51
tick 5 EXECUTED RAISE_CASH SELL 0.189854 AAPLx @ $232.91 (paper, fee $0.04) cash=$3031.68
tick 5 EXECUTED TAKE_PROFIT_PARTIAL SELL 4.5 TSLAx @ $321.68 (paper, fee $1.45) cash=$4477.80
tick 6 EXECUTED STOP_LOSS_EXIT SELL 54.8346 NVDAx @ $144.20 (paper, fee $7.91) cash=$12376.77
tick 6 EXECUTED TAKE_PROFIT_PARTIAL SELL 3.375 TSLAx @ $350.63 (paper, fee $1.18) cash=$13558.97
FINAL paper cash=$13558.97 total=$30465.74 positions=['AAPLx', 'MSFTx', 'TSLAx'] trades=6 signed=False
state=stockguard-state.json audit=stockguard-audit.jsonl
```

State is saved atomically to `stockguard-state.json`; every tick is appended
to `stockguard-audit.jsonl`. Both files are local runtime artifacts and are
git-ignored.

### Watch a portfolio file

```bash
python3 src/agent.py --input portfolio.example.json --watch --max-ticks 1
```

Exact output for the example portfolio:

```text
tick 1 EXECUTED STOP_LOSS_EXIT SELL 55 NVDAx @ $141.73 (paper, fee $7.80) cash=$9637.31
tick 1 EXECUTED TAKE_PROFIT_PARTIAL SELL 4.5 TSLAx @ $342.33 (paper, fee $1.54) cash=$11176.24
FINAL paper cash=$11176.24 total=$30219.99 positions=['AAPLx', 'MSFTx', 'TSLAx'] trades=2 signed=False
state=stockguard-state.json audit=stockguard-audit.jsonl
```

Drop `--max-ticks 1` to keep polling the file (default interval: 5 seconds;
change it with `--interval`). The agent acts when the file changes. Use
`--kill-switch STOP` to halt the agent on the next tick when a file named
`STOP` exists, and `--state` / `--audit` to choose output paths. Run
`python3 src/agent.py --help` for all options.

## Portfolio format

`portfolio.example.json` is the same snapshot used by the demo:

```json
{
  "cash_usd": 1850.0,
  "positions": [
    {"symbol": "AAPLx", "shares": 40, "price_usd": 232.1, "cost_basis_usd": 210.0},
    {"symbol": "MSFTx", "shares": 12, "price_usd": 428.0, "cost_basis_usd": 415.0},
    {"symbol": "NVDAx", "shares": 55, "price_usd": 141.8, "cost_basis_usd": 168.0},
    {"symbol": "TSLAx", "shares": 18, "price_usd": 342.5, "cost_basis_usd": 228.0}
  ]
}
```

Input is validated before use: symbols must be unique and non-empty, shares
must be finite and non-negative, prices and cost basis must be positive, and
cash must be finite and non-negative. Malformed files raise a `ValueError`
that names the offending field.

## Default rules

| Rule | Default | Proposal |
| --- | ---: | --- |
| Maximum single-position weight | 35% | `TRIM` |
| Stop-loss review from cost basis | -12% | `REVIEW_EXIT` (critical) |
| Take-profit review from cost basis | +40% | `TAKE_PROFIT` (info) |
| Minimum cash/stable buffer | 10% | `RAISE_CASH` |
| No rule triggered | — | `HOLD` |

Thresholds are configurable through `Rules(...)` in `src/stockguard.py`.
A trim becomes critical at 1.5× the weight limit; a cash warning becomes
critical below half the minimum buffer.

## Paper-broker guardrails

- Paper only by construction: any mode other than `paper` is refused.
- At most 5 trades per tick and 50% of portfolio value per trade.
- Session loss guard: the agent halts after a 15% loss from its start value.
- Simulated fees (0.10%) and slippage (0.05%) on every paper sell.
- Dust protection: non-exit trades below $25 are skipped.
- Idempotency keys prevent the same tick/action/symbol trade twice.
- Atomic state saves and an append-only JSONL audit log.
- Optional kill-switch file, checked before acting on each tick.

## Repository layout

```text
stockguard-agent/
├── demo.py                    # deterministic proposal-report demo
├── portfolio.example.json     # example snapshot (same data as the demo)
├── src/
│   ├── stockguard.py          # validated risk-rules engine (pure, offline)
│   └── agent.py               # autonomous paper agent + CLI
├── tests/
│   ├── test_stockguard.py     # 12 rules-engine tests
│   └── test_agent.py          # 13 autonomous-agent tests
├── 1000238219_5_v87i.jpg
├── LICENSE                    # MIT
└── README.md
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The suite contains 25 tests (12 for the rules engine, 13 for the autonomous
agent) and finishes with:

```text
Ran 25 tests in 0.023s

OK
```

(Runtime varies by machine.) Coverage includes concentration, stop-loss,
take-profit, cash-buffer and healthy portfolios; severity ranking; exact
demo totals and weights; custom rules; duplicate/invalid input rejection;
portfolio loading; autonomous stop-loss, trim, take-profit and raise-cash
execution; kill switch; loss guard; idempotency; state persistence; watch
mode; and refusal of live mode.

## Design choices

- **Proposals first.** The rules engine is a pure function: same snapshot in,
  same severity-ranked report out. Nothing executes from `demo.py`.
- **Autonomy with a paper broker.** The agent decides and acts alone, but
  every fill is simulated locally with fees and slippage.
- **Zero dependencies.** Python standard library only, so the demo, agent
  and tests run anywhere Python 3.10+ runs.
- **Honest scope.** This release does not read Base, fetch prices or connect
  to a wallet. Symbols such as `AAPLx` represent tokenized-stock exposure in
  a snapshot supplied by the user.

## Roadmap

- Read-only Base balance and price adapters (still no signing by default).
- Alert delivery for critical proposals.
- Historical backtesting over recorded snapshots.

## Resumen en español

StockGuard Agent es un guardián de riesgo para carteras de acciones
tokenizadas. La demo (`python3 demo.py`) genera propuestas ordenadas por
severidad para revisión humana. El agente autónomo (`python3 src/agent.py`)
percibe precios, evalúa reglas y ejecuta operaciones **solo en modo paper**:
sin llaves, sin firmas, sin custodia y sin mover fondos. Incluye 25 pruebas:
`python3 -m unittest discover -s tests -v`.

## Disclaimer

StockGuard is an educational risk-monitoring tool, not financial advice.
Paper results do not predict real-market outcomes. Review every proposal
before acting with real assets.

## License

[MIT](LICENSE) © 2026 HACK-BLACKSITE

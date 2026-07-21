# Quant Trading

> **Status — V2.1 research + local control plane:** deterministic research plans, verified local data
> artifacts, Strategy V2.1 monthly diversified-risk freeze, explicit risk approvals, atomic
> **dry-run intents only**, and a loopback dashboard with Codex/agent activity logs. Packaged
> application code cannot submit Alpaca paper or real orders.

The original prototype mixed time-leaking research, live factor fetches, direct broker HTTP execution,
and a scheduler. V1.2 keeps those paths disabled and replaces the V1.1 draft's optional safety helpers
with an end-to-end evidence model:

```text
verified data artifact
    -> immutable ResearchPlan
    -> PortfolioSnapshot + rounded ProposedTrades
    -> immutable ApprovalRecord
    -> atomic DryRunBundle
```

## Implemented safety properties

- **Content-addressed data:** catalog manifests record and verify both canonical logical-bar SHA-256
  and exact Parquet-byte SHA-256 on every load.
- **Explicit frozen universe:** expected symbols come from the manifest or CLI, never from whichever
  rows happen to exist on the latest session.
- **Time-consistent replay:** backtests require a complete contiguous XNYS schedule and use the
  calendar-provided D-open timestamp with information visible through actual D-1.
- **Execution evidence separation:** a research plan is not an execution approval. An
  `ApprovalRecord` separately binds the plan, portfolio snapshot, risk policy, proposed-trade digest,
  turnover, and decision events.
- **Rounded-intent turnover:** turnover is gross traded notional divided by account equity, calculated
  from whole-share proposed trades across `current ∪ target`.
- **Explicit bootstrap:** the normal turnover cap is 20%; an all-cash initial deployment requires
  `--bootstrap` and has a separate 60% cap.
- **Defense-in-depth adapter:** the dry-run adapter reconstructs trades and the risk decision before
  generating intents.
- **Atomic SQLite V2 ledger:** plans, snapshots, approvals, events, bundle, and intents commit in one
  `BEGIN IMMEDIATE` transaction with foreign keys enabled on every connection.
- **No reachable submission path:** an AST quality gate rejects trading-client imports, broker-order
  endpoints, HTTP POST order paths, and submit/cancel/replace calls in production Python sources.

## Deliberately disabled or deferred

| Capability | V1.2 state | Reason |
|---|---|---|
| `python main.py` | Disabled | Legacy backtest used invalid timing and factor inputs. |
| `python live_trader.py` / `python daemon.py` | Disabled | Legacy paths reached direct broker execution. |
| `broker.AlpacaExecutionAgent.execute_weights` | Disabled | No order submission is permitted. |
| Paper or real order submission | Deferred | Requires a separate reconciliation/order-state review. |
| HMM, fundamentals, NLP, options, pairs, LLM decisions | Frozen | No verified point-in-time replay path. |
| Scheduler, cloud/VPS, paid data | Deferred | Reliability must precede automation and spend. |

## Install

Python **3.12** and the committed lockfile are required.
`requirements.txt` is intentionally a non-installable compatibility marker; do not use it as a dependency source.

```bash
python -m pip install uv==0.11.28
uv sync --extra legacy --extra dev --frozen --no-editable
```

Run the complete local quality gate:

```bash
uv lock --check
.venv/bin/ruff check .
.venv/bin/mypy src
.venv/bin/pytest tests/ -v --cov=src/quant_trading --cov-report=term-missing --cov-fail-under=90
.venv/bin/python scripts/check_no_order_submission.py
.venv/bin/pip-audit
.venv/bin/python -m build --wheel
smoke_dir="$(mktemp -d)"
uv venv --python 3.12 "$smoke_dir/venv"
uv pip install --python "$smoke_dir/venv/bin/python" dist/*.whl
(cd "$smoke_dir" && "$smoke_dir/venv/bin/quant" --help)
docker build -t quant-trading:safety-core .
docker run --rm quant-trading:safety-core quant --help
```

## Backtest

Daily bars require:

```text
session,symbol,open,close,volume,available_at
```

The expected universe is mandatory. Every observed session must contain exactly that universe, and
the date range must be a complete XNYS session sequence.

```bash
.venv/bin/quant backtest \
  --bars examples/synthetic_daily_bars.csv \
  --symbols AAPL MSFT NVDA GOOGL AMZN META TSLA \
  --strategy equal-weight

.venv/bin/quant backtest \
  --bars examples/synthetic_daily_bars.csv \
  --symbols AAPL MSFT NVDA GOOGL AMZN META TSLA \
  --strategy momentum
```

The synthetic fixture validates clocks, costs, and failure behavior. It is not evidence of alpha.


## Local V2.1 web control plane

The dashboard is a GitHub Primer-inspired React app served by FastAPI on loopback only. It shows:

- Strategy V2.1 path metrics, promotion gates, uncertainty intervals, and sleeve attribution;
- evidence ledger counts/run attempts (read-only);
- verified catalog versions and frozen universe;
- research artifact hashes and strategy docs;
- **Codex/agent session logs** for the LLM-driven research loop.

Build frontend assets (Node 20+ / pnpm 11):

```bash
cd frontend
pnpm install
pnpm test
pnpm build
cd ..
```

Run the control plane:

```bash
.venv/bin/quant web --port 8000
```

Open `http://127.0.0.1:8000`. Remote exposure through the VPS tunnel is out of scope.

Record agent activity from CLI:

```bash
.venv/bin/quant agent-log open --title "Codex V2.1 investigation" --source codex
.venv/bin/quant agent-log append --session-id <id> --event-type command --summary "Replayed research package" --artifact data/strategy-v2-research-v2-1.json
.venv/bin/quant agent-log show --session-id <id>
.venv/bin/quant agent-log close --session-id <id>
```

Design notes live in `docs/WEB_CONTROL_PLANE_V2_1_PLAN.md`.

### Strategy V2.1 research replay

`diversified-risk-v2.1` is the pruned research-only default: monthly rebalancing, inverse-volatility
sleeve sizing, and a lagged SPY risk scale on the frozen 25-symbol registry. Binary trend gating remains
rejected and is not part of the candidate. The weekly V2.0 path is retained only as a cadence
sensitivity sibling. Native VIX, futures, cash bonds, and options are not treated as stock-bar
equivalents.

Run it only from the verified frozen catalog:

```bash
QUANT_DB_PATH=data/ledger-v2-strategy-v2.sqlite3 \
  PYTHONPATH=src .venv/bin/python -m quant_trading.cli backtest-v2 \
  --dataset alpaca_daily_iex_all_eod \
  --data-version alpaca-iex-v2-25-2022-01-03-to-2026-07-20
```

Use a dedicated ledger path because a stale schema is rejected rather than migrated implicitly.
V2.0 historical evidence remains in `docs/STRATEGY_V2_0_*`. The V2.1 freeze, results, and forward-shadow
protocol are in `docs/STRATEGY_V2_1_PLAN.md`, `docs/STRATEGY_V2_1_RESULTS.md`, and
`docs/STRATEGY_V2_1_FORWARD_SHADOW_PROTOCOL.md`. Historical readiness authorizes only forward shadow
comparison; the strategy is unavailable to `plan` and `dry-run` and cannot submit orders.

## Ingest read-only Alpaca bars

The adapter imports only `alpaca.data`, requires explicit credentials, requests adjusted daily IEX
bars, and records the request/feed/adjustment/availability policy. Alpaca IEX coverage is suitable for
testing but is not full-market coverage.

```bash
export ALPACA_API_KEY="..."
export ALPACA_API_SECRET="..."
.venv/bin/quant ingest \
  --symbols AAPL MSFT NVDA GOOGL AMZN META TSLA \
  --start 2025-01-01 \
  --end 2026-01-01 \
  --data-version alpaca-iex-all-2026-01-01
```

## Create a research plan

`quant plan` verifies the catalog artifact and records a content-addressed `ResearchPlan` plus a
target snapshot for every expected symbol. It does not create intents.

```bash
.venv/bin/quant plan \
  --dataset alpaca_daily_iex_all_eod \
  --data-version alpaca-iex-all-2026-01-01 \
  --market-date 2026-01-02 \
  --strategy momentum
```

## Create a dry-run bundle

V1.2 removes the old `--prices` / `--account-equity` interface. Supply one explicit portfolio
snapshot JSON that binds account identity, capture time, equity, current quantities, and reference
prices. Every target symbol must appear, including zero-quantity positions.

```json
{
  "captured_at": "2026-01-12T14:30:00Z",
  "source": "fixture",
  "account_id": "paper-fixture",
  "currency": "USD",
  "account_equity": "100000",
  "positions": [
    {"symbol": "AAPL", "quantity": "0", "reference_price": "87.35"},
    {"symbol": "MSFT", "quantity": "0", "reference_price": "101.70"}
  ]
}
```

Run the committed seven-symbol bootstrap fixture:

```bash
.venv/bin/quant dry-run \
  --bars examples/synthetic_daily_bars.csv \
  --market-date 2026-01-12 \
  --symbols AAPL MSFT NVDA GOOGL AMZN META TSLA \
  --portfolio-snapshot examples/synthetic_portfolio_snapshot.json \
  --strategy equal-weight \
  --bootstrap

.venv/bin/quant ledger
```

Without `--bootstrap`, the same all-cash deployment is blocked by the normal 20% turnover limit and
persists no intents.

## Data and identity limitations

- V1.2 uses a **frozen static ticker universe**. It does not claim survivorship-free membership,
  bitemporal security identity, corporate-action mastery, or delisting coverage.
- The content digest proves the loaded artifact matches its manifest; it does not make a vendor's
  historical data economically complete.
- Plan and approval IDs are V2 identities and intentionally differ from V1.1.
- Catalog manifests and SQLite schema V1 are not silently upgraded. Re-ingest catalogs and use the
  default `data/ledger-v2.sqlite3`, or provide a new `QUANT_DB_PATH`.

## Repository layout

```text
src/quant_trading/
  config.py              # dry-run-only risk policy
  data/                  # point-in-time validation and verified catalog
  research/              # contiguous XNYS D-1 -> D-open backtest
  strategy/              # equal-weight and momentum shadow targets
  risk/                  # static and rounded-turnover controls
  execution/alpaca.py    # proposed trades and dry-run intents only
  domain.py              # immutable plan/approval/bundle evidence models
  ledger.py              # SQLite V2 atomic evidence ledger
  cli.py                 # backtest / ingest / plan / dry-run / ledger

scripts/check_no_order_submission.py
scripts/generate_backtest_evidence.py
docs/SAFETY_CORE_V1_2_PLAN.md
docs/RESEARCH_BASIS_V1_2.md
docs/BACKTEST_EVIDENCE_V1_2.md
docs/API_REQUIREMENTS_AND_BUDGET.md
```

## Next gated stage

The next stage is paper-account **read-only** snapshot/reconciliation replay. Paper submission,
scheduling, paid data, cloud deployment, or real capital remain separate review gates.

## License

MIT. See [`LICENSE`](LICENSE).

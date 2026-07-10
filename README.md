# Quant Trading

> **Status — V1.1 safety migration:** this repository currently supports deterministic research, time-consistent daily backtests, immutable plans, and **dry-run order intents only**. It cannot submit Alpaca paper or real orders.

The prior prototype mixed a custom backtest, direct HTTP broker execution, live-factor fetches, and a scheduled daemon. A review found forward-looking backtest inputs, non-equivalent live/backtest paths, and dangerous sizing fallbacks. Those entry points are now deliberately disabled while the safe core is built.

## What works now

- **Paper-only configuration guard:** live mode and order submission are rejected during settings validation.
- **Time-consistent daily backtest:** a signal generated with data through `D-1` is simulated at `D`'s opening price; future data causes an error instead of being silently filtered or backfilled.
- **Validated local data catalog:** daily bars can be stored as immutable Parquet plus a manifest with a deterministic checksum.
- **SQLite audit ledger:** plans, risk events, deterministic order intents, and one-run-per-session leases are durable and idempotent.
- **Risk gate:** data completeness, long-only, per-name, gross-exposure, and turnover constraints block unsafe plans.
- **Dry-run Alpaca adapter:** creates deterministic `client_order_id` values but raises if any caller asks it to submit an order.
- **Tested baseline research:** equal-weight benchmark and momentum shadow signal.

## What is intentionally disabled or frozen

| Item | State | Reason |
|---|---|---|
| `python main.py` | Disabled | Legacy backtest had time leakage. |
| `python live_trader.py` / `python daemon.py` | Disabled | Legacy paths could reach direct broker execution. |
| `broker.AlpacaExecutionAgent.execute_weights` | Disabled | V1.1 cannot submit orders. |
| HMM/GMM macro regime | Research-only | Must be rebuilt as a walk-forward experiment. |
| Fundamentals via `yfinance.info` | Frozen | Not point-in-time reproducible. |
| Earnings transcript NLP, options skew, pairs, RSM, Kelly, Markowitz | Frozen | Not backed by a verified data/validation path. |
| LLM trading decisions | Not implemented | An LLM never has broker or order authority. |

## Quick start

The project uses Python **3.12** and a committed `uv.lock` file.

```bash
python -m pip install uv
uv sync --extra legacy --extra dev --frozen --no-editable
```

Run all quality gates:

```bash
.venv/bin/ruff check .
.venv/bin/mypy src
.venv/bin/pytest tests/ -v --cov=src/quant_trading --cov-report=term-missing
.venv/bin/python -m build --wheel
```

### Backtest a local daily-bar CSV

The CSV must include these columns:

```text
session,symbol,open,close,volume,available_at
```

`available_at` must be timezone-aware and no later than the decision time; data that arrives after the decision is rejected.

```bash
.venv/bin/quant backtest --bars path/to/bars.csv --strategy equal-weight
.venv/bin/quant backtest --bars path/to/bars.csv --strategy momentum
```

### Ingest read-only historical bars from Alpaca

`ingest` uses `ALPACA_API_KEY` and `ALPACA_API_SECRET` only for historical market-data reads. It uses the documented IEX feed and adjusted daily bars, writes an immutable Parquet catalog, and imports no trading client.

```bash
export ALPACA_API_KEY="..."
export ALPACA_API_SECRET="..."
.venv/bin/quant ingest \
  --symbols AAPL MSFT NVDA GOOGL AMZN META TSLA \
  --start 2025-01-01 \
  --end 2026-01-01 \
  --data-version alpaca-iex-all-2026-01-01
```

### Create an immutable plan from a versioned catalog

After `ingest` has written a catalog version, create a plan without producing any order intent:

```bash
.venv/bin/quant plan \
  --dataset alpaca_daily_iex_all_eod \
  --data-version alpaca-iex-all-2026-01-01 \
  --market-date 2026-01-02 \
  --strategy momentum
```

### Generate a dry-run plan

This records a plan and order intents in a local SQLite ledger. It never calls a broker submission endpoint.

```bash
.venv/bin/quant dry-run \
  --bars path/to/bars.csv \
  --market-date 2026-01-06 \
  --symbols AAPL MSFT NVDA GOOGL AMZN META TSLA \
  --prices 210 450 180 200 230 730 440 \
  --account-equity 100000

.venv/bin/quant ledger
```

## V1.1 safety invariants

1. `environment` can only be `paper`.
2. `dry_run` must be `true`.
3. `order_submission_enabled` must be `false`.
4. No account/price/position fallback can create an order.
5. A data row whose `available_at` is after `decision_ts` raises `FutureDataError`.
6. Plans and dry-run intents are deterministic from data version, strategy version, date, and configuration.
7. A duplicate job lease or conflicting plan for the same strategy/session is rejected.

## Repository layout

```text
src/quant_trading/
  config.py              # paper-only, dry-run-only validated settings
  data/                  # time validation and immutable Parquet catalog
  research/              # D-1-close -> D-open daily backtest
  strategy/              # equal weight and momentum shadow signals
  risk/                  # fail-closed plan validation
  ledger.py              # transactional SQLite audit ledger
  execution/alpaca.py    # dry-run intents; submission always raises
  cli.py                 # quant backtest / dry-run / ledger

docs/TECHNICAL_DECISION_V1_1.md
                           # reviewed, approved implementation scope
```

## Next gated stage

The next work item is to use the read-only historical-data reader to build versioned replay datasets and prove plan/reconciliation behavior against paper-account snapshots. Actual paper order submission, scheduling, paid data, cloud/VPS, or real capital require separate review and are not part of V1.1.

## License

MIT. See [`LICENSE`](LICENSE).

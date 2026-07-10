# Quant Trading

A systematic multi-factor equity trading system for the US large-cap universe (Magnificent 7 by default). It combines **momentum**, **fundamental value**, **earnings-call NLP (NFLO)**, and **options skew** into blended target weights, overlays **HMM/GMM macro regime detection** in the backtester, and can execute market orders via **Alpaca paper trading**.

> **Status:** Research / paper-trading prototype. Live path and backtest path are not fully aligned (see [Known Limitations](#known-limitations--code-review-notes)). Not financial advice; do not run with real capital without hardening.

---

## Pipeline Overview

```
┌──────────────────┐   ┌──────────────────┐   ┌──────────────────┐   ┌─────────────────┐
│  Data Fetch      │──▶│  Alpha Blend     │──▶│  Risk Overlay    │──▶│  Execute / BT   │
│  yfinance / AV   │   │  Value · Mom ·   │   │  HMM regime (BT) │   │  Alpaca paper   │
│  FMP transcript  │   │  NFLO · Opt skew │   │  Circuit breaker │   │  Custom engine  │
│  Alpaca prices   │   │  z-score blend   │   │  Trailing stop   │   │  cost model     │
└──────────────────┘   └──────────────────┘   └──────────────────┘   └─────────────────┘
```

| Path | Entry point | What it actually does today |
|------|-------------|-----------------------------|
| **Backtest** | `python main.py` | Momentum-heavy blend (value/NFLO/options mocked to `0.0`) + HMM Risk-On/Off overlay + transaction-cost engine → Sharpe / Sortino / Calmar / Max DD / vol |
| **Live (once)** | `python live_trader.py` | Concurrent fetch of real factors → blend weights → SPY circuit breaker → trailing stop → Alpaca rebalance |
| **Daemon** | `python daemon.py` | Runs one live cycle immediately, then APScheduler cron at `09:30 US/Eastern` |

---

## Project Structure

```
├── daemon.py                      # Production scheduler (APScheduler + SIGTERM/SIGINT)
├── live_trader.py                 # Live cycle: fetch → compute → execute
├── main.py                        # Backtest entry with metrics report
│
├── agents/
│   ├── macro_risk_manager.py      # 2-state GaussianHMM (hmmlearn) or GMM fallback
│   ├── portfolio_manager.py       # Markowitz max-Sharpe, Kelly sizing, trailing stops
│   └── sentiment_analyst.py       # Residual Sentiment Momentum (RSM) — not wired yet
│
├── backtester/
│   ├── engine.py                  # Daily rebalance engine + cost model + 7 metrics
│   └── circuit_breaker.py         # Halt when return ≤ CIRCUIT_BREAKER_THRESHOLD
│
├── broker/
│   └── alpaca.py                  # Paper API: prices, positions, market orders, TTL cache
│
├── config/
│   ├── settings.py                # Universe, costs, weights, risk, schedule constants
│   └── logging_config.py          # Root logger setup
│
├── data_pipeline/
│   └── sec_transcript_fetcher.py  # FMP earnings transcript client
│
├── factors/
│   ├── fundamentals.py            # Value = earnings yield + ROE + FCF yield
│   ├── earnings_nlp.py            # NFLO keyword score on forward-looking sentences
│   ├── options_skew.py            # Continuous put/call volume penalty
│   └── pairs_trading.py           # Cointegration z-score (numba optional) — not wired yet
│
├── strategy/
│   └── value_strategy.py          # Multi-factor z-score blender → long-only weights
│
├── utils/
│   ├── state_manager.py           # Atomic JSON state (trailing-stop HWM)
│   └── rationale_generator.py     # Template trade rationale strings
│
├── tests/                         # 45 unit tests (pytest, mocked HTTP)
├── Dockerfile                     # Python 3.10-slim, non-root user
├── docker-compose.yml             # Memory/CPU limits, log rotation, ./data volume
├── requirements.txt
└── pyproject.toml                 # pytest / mypy / ruff
```

---

## Setup

### Prerequisites

- Python **3.10+**
- [Alpaca](https://alpaca.markets/) API keys (paper trading endpoint is hard-coded)
- Optional: [Alpha Vantage](https://www.alphavantage.co/), [FMP](https://financialmodelingprep.com/) for fundamentals/transcripts

### Install

```bash
git clone https://github.com/mg1arreli-web/quant-trading.git
cd quant-trading

python -m venv venv
source venv/bin/activate        # Linux / macOS
# venv\Scripts\activate         # Windows

pip install -r requirements.txt
```

Optional extras (not pinned; code degrades gracefully if missing):

- `hmmlearn` — preferred HMM backend (else sklearn `GaussianMixture`)
- `numba` — JIT for pairs-trading helpers

### Configure

Create `.env` in the project root:

```env
ALPACA_API_KEY=your_key
ALPACA_API_SECRET=your_secret

# Optional data providers
ALPHAVANTAGE_API_KEY=your_key
FMP_API_KEY=your_key

# Optional Discord webhook (live_trader DiscordNotifier currently constructs with no URL;
# pass webhook_url in code or extend settings if you want push alerts)
```

---

## Usage

### Backtest

```bash
python main.py
```

Default window: Mag-7, `2020-01-01` → `2020-12-31` (see `config/settings.py`).

Sample log shape:

```
  Total Return:          ...
  Annual Return:         ...
  Sharpe Ratio:          ...
  Sortino Ratio:         ...
  Calmar Ratio:          ...
  Max Drawdown:          ...
  Annual Volatility:     ...
```

| Parameter | Default | Description |
|-----------|---------|-------------|
| `SYMBOLS` | Mag-7 | Trading universe |
| `BACKTEST_START` / `BACKTEST_END` | 2020 calendar year | Historical window |
| `SLIPPAGE_BPS` | `5` | Per-trade slippage (bps) |
| `COMMISSION_PER_SHARE` | `0.005` | Commission per share |
| `COMMISSION_MINIMUM` | `1.0` | Floor commission per trade |
| `RISK_FREE_RATE` | `0.045` | Annualized rf for Sharpe/Sortino |
| `VALUE_WEIGHT` / `MOMENTUM_WEIGHT` / `NFLO_WEIGHT` | `0.4` / `0.3` / `0.3` | Alpha blend |
| `MOMENTUM_WINDOW` | `20` | Days for momentum mean return |
| `CIRCUIT_BREAKER_THRESHOLD` | `-0.07` | Live SPY day-return halt |
| `TRAILING_STOP_LOSS_PCT` | `0.10` | 10% off high-water mark |
| `KELLY_FRACTION_CAP` | `1.0` | Cap on Kelly (implemented, not applied live) |
| `SCHEDULE_TIME` | `09:30` | Daemon cron (ET) |

### Live trading (paper)

```bash
# Single cycle
python live_trader.py

# Scheduled daemon (runs immediately, then daily at 09:30 ET)
python daemon.py
```

Live cycle steps:

1. Concurrent fetch (prices, value, NFLO, options penalty) via thread pool
2. SPY circuit-breaker check (`yfinance` daily return)
3. Blended target weights + trailing-stop zeros
4. Rebalance via Alpaca market orders (share qty = floor of target value / price)

### Docker

```bash
docker compose up --build -d
```

Runs `daemon.py` as non-root, mounts `./data` for state, JSON log rotation, 2G / 2 CPU limits.

---

## Testing & CI

```bash
pytest tests/ -v
pytest tests/ --cov=. --cov-report=term-missing
ruff check .
mypy agents/ broker/ backtester/ strategy/ factors/ utils/ --ignore-missing-imports
```

CI (`.github/workflows/python-app.yml`): **ruff → pytest+coverage → docker build** on push/PR to `main`.

Test coverage focuses on pure logic (metrics, Kelly, blender, state, circuit breaker) and **mocked** Alpaca HTTP — not end-to-end market data or order fills.

---

## Architecture Notes (as implemented)

### Alpha blending (`strategy/value_strategy.py`)

1. Momentum = mean of last `MOMENTUM_WINDOW` daily returns  
2. Value / NFLO from factor modules (live) or zeros (current backtest)  
3. Cross-sectional z-score each factor  
4. Linear blend + continuous options penalty  
5. Negative alphas clipped to 0 (long-only)  
6. If all non-positive → **50% equal-weight** (partial cash) instead of full force-invest  

### Macro regime (`agents/macro_risk_manager.py`)

- Features: daily VIX & TNX returns, hard-coded history `2010-01-01` … `2022-12-31`
- Backend: `hmmlearn.GaussianHMM` if importable, else sklearn GMM
- Risk-Off = state with higher mean VIX return  
- **Backtest only:** zeros all equity weights on Risk-Off days  
- **Live path does not call the regime model** (rationale string hard-codes a bullish label)

### Transaction costs (`backtester/engine.py`)

- Daily target-weight rebalance with directional slippage  
  - buys @ `price × (1 + bps/10000)`  
  - sells @ `price × (1 − bps/10000)`  
- Per-share commission with minimum floor  
- Metrics: total return, annualized return, Sharpe (vs rf), Sortino, Calmar, max drawdown, annual vol  

### Execution (`broker/alpaca.py`)

- Base URL fixed to `https://paper-api.alpaca.markets`  
- Tenacity retries on price / account / positions  
- In-memory TTL cache (`CACHE_TTL`, default 5s) for account value & positions  
- Orders above `TWAP_THRESHOLD` call `execute_twap` (currently **sleep/log only**), then still submit a **single full-size market order**  

---

## Known Limitations & Code Review Notes

Full static review of the current tree (≈2.4k LOC Python). Highest-impact items first.

### Critical / correctness

| Issue | Where | Impact |
|-------|--------|--------|
| **Live ≠ backtest** | `main.py` vs `live_trader.py` | Backtest mocks value/NFLO/options to 0 (momentum + HMM only). Live uses real factors but **no HMM, no Kelly scaling**. Performance claims from `main.py` do not validate the live path. |
| **HMM look-ahead in backtest** | `MacroRegimeSwitch.fit` | Model is fit on **full 2010–2022** including the 2020 test window, then used to zero Risk-Off days → optimistic regime labels. |
| **TWAP does not slice real orders** | `broker/alpaca.py` | `execute_twap` only logs/sleeps; full qty is still posted as one market order. |
| **Silent wrong sizing** | `get_current_price` / `get_account_value` | Failures fall back to **price 100** and **equity 100_000**, which can still generate orders. |
| **Paper endpoint only** | `AlpacaExecutionAgent` | No live/paper toggle; easy to assume live when keys are production. |

### Risk management gaps

| Issue | Where | Impact |
|-------|--------|--------|
| Circuit breaker is **daily SPY close-to-close**, not true intraday flash-crash | `live_trader.py` | README-style “flash crash” protection is weaker than described. |
| Trailing stop HWM updated for **all priced symbols**, never cleared after trigger | `PortfolioManager` | Stops can fire on names not held; state only stores HWMs. |
| Kelly & Markowitz implemented but **not used** in live/backtest pipelines | `portfolio_manager.py` | Dead production path relative to entry points. |
| Unused settings: `VIX_CRISIS_THRESHOLD`, `CRISIS_COOLDOWN_DAYS`, `PC_RATIO_THRESHOLD` | `settings.py` / factors | Config surface overstates wired controls. |

### Factor / data quality

| Issue | Where | Impact |
|-------|--------|--------|
| “LLM-driven” branding is **misleading** | README / project description | NFLO is **keyword counting** on transcripts; no LLM call. RSM expects an `llm_sentiment` column that nothing produces. |
| NFLO default year **2024** | `get_earnings_nlp_score` | Stale transcripts as calendar moves on. |
| Alpha Vantage `outputsize=compact` | `engine._preload_data` | ~100 bars only → year-long backtests almost always fall back to yfinance. |
| Pairs trading & RSM **not integrated** | `factors/pairs_trading.py`, `agents/sentiment_analyst.py` | Module dead weight until wired into blender. |
| Options penalty ignores `PC_RATIO_THRESHOLD` | `options_skew.py` | Threshold config unused (hard-coded pivot at 1.0). |

### Ops / engineering

| Issue | Where | Impact |
|-------|--------|--------|
| Docker `HEALTHCHECK` always succeeds | `Dockerfile` | Does not detect hung daemon or API auth failure. |
| Discord notifier never receives a webhook | `live_trader.py` | Alerts are log-only unless you construct `DiscordNotifier(url)`. |
| State save overwrites whole JSON with HWM only | `PortfolioManager.update_trailing_stop_loss` | Other future state keys would be wiped. |
| Share qty uses `int(...)` | `execute_weights` | No fractional shares; small accounts under-allocate. |
| Failed orders still appended to returned list | `execute_weights` | Callers may over-count “executed” orders. |
| No `LICENSE` file | repo root | README claims MIT; SPDX file missing. |
| `hmmlearn` / `numba` not in `requirements.txt` | deps | Intentional soft deps; document when installing for production fidelity. |

### What is solid

- Clear module boundaries and centralized `config/settings.py`
- Atomic state writes in `StateManager`
- Backtester cost model and multi-metric report are coherent and unit-tested
- Live factor fetch is concurrent with bounded thread pool and per-task retries
- Graceful daemon shutdown hooks for SIGINT/SIGTERM
- CI lint + tests + docker build
- 45 focused unit tests with HTTP mocks

### Suggested priority roadmap

1. **Unify live and backtest alpha paths** (same factors, same regime, same sizing).  
2. **Fix regime walk-forward** (fit only on data ≤ t; refresh VIX/TNX live).  
3. **Make TWAP real or remove it**; refuse to trade on fallback price/equity.  
4. Wire or delete RSM / pairs / Markowitz / Kelly so the tree matches runtime.  
5. Add paper/live endpoint switch, real health checks, and a LICENSE file.  

---

## Security

- Never commit `.env` or API secrets (`.gitignore` already excludes `.env`).  
- Keys in CI are dummy env vars for tests only.  
- Prefer Alpaca **paper** until sizing fallbacks and TWAP behavior are fixed.  

---

## License

Intended as MIT (see repository claim). A formal `LICENSE` file is not yet present in the tree — add one before redistribution.

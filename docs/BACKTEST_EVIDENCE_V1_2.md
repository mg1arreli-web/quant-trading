# V1.2 Backtest and Replay Evidence

**Run date:** 2026-07-10
**Package:** `quant-trading==0.3.0`
**Purpose:** engineering validation only; no alpha or investment-performance claim.

## Configuration

- initial capital: `$100,000`;
- target maximum gross exposure: `60%`; post-trade gross exposure is reported separately after costs;
- maximum single-name weight: `20%`;
- slippage: `5 bps` per trade;
- commission: `$0.005/share`, `$1` minimum;
- execution clock: calendar-provided XNYS open;
- signal information: visible through the actual previous XNYS session;
- turnover metric: sum of absolute open-price trade notional divided by pre-trade portfolio value.

## Deterministic synthetic replay

Regenerate this section with:

```bash
.venv/bin/python scripts/generate_backtest_evidence.py \
  --bars examples/synthetic_daily_bars.csv \
  --symbols AAPL AMZN GOOGL META MSFT NVDA TSLA
```

- repository HEAD: `d45b11c6af0914e671f4281831806732d6f668d0` (the working tree is identified by the input hashes below);
- fixture: `synthetic_daily_bars.csv`;
- CSV byte SHA-256: `4f104699888341ccc4bb1693ba57c947e50c580408e1a60c2087e67ea32c9e66`;
- canonical logical-bar SHA-256: `a11511f617cb896d93c3048a823f04865151d8262cbf32d40e4fd1525b822a6d`;
- lockfile SHA-256: `96bbb1b1af6a264696859330dc68541840e2e476469a6f2731131aa52dbb1882`;
- report-generator SHA-256: `0ddd8882d8142259be8826f032aa865af6252b9e96effb86b4119959f474b398`;
- settings fingerprint: `93b3718227002a6b87d3b48523dc6a4dcbb0475fac4500f93a924e16318b213c`;
- execution clock: calendar-provided XNYS open; signal data visible through actual D-1.

The fixture is complete over 27 execution sessions after removing the invalid Christmas Day and New
Year's Day rows discovered by the XNYS continuity gate.

| Strategy | Execution sessions | Final value | Total return | Max drawdown | Gross turnover | Costs |
|---|---:|---:|---:|---:|---:|---:|
| Equal weight | 27 | $99,248.11 | -0.7519% | -0.8962% | 0.6365x | $220.82 |
| Momentum shadow | 27 | $100,793.18 | 0.7932% | -0.0299% | 0.5565x | $54.84 |

The synthetic dataset exists to exercise timing, completeness, costs, and warm-up behavior. Its
returns are deliberately not economically meaningful.

## Free historical-data smoke test

Source: Yahoo Finance through `yfinance==1.5.1`, `auto_adjust=True`
Requested static universe: `AAPL MSFT NVDA GOOGL AMZN META TSLA`
Coverage: 2023-01-03 through 2026-01-09, 758 complete sessions, 5,306 rows

- canonical logical-data SHA-256:
  `d7cc6cc3b4eb3dfef94c9d240bb539c8c74474f354db5ddf4e2515958c24ec1f`
- generated CSV SHA-256:
  `c5c795d2a70e27c77f4d5324306777ea715400a9ffc93d4cd452fa1cd65ddfac`

| Strategy | Execution sessions | Final value | Total return | Max drawdown | Gross turnover | Costs |
|---|---:|---:|---:|---:|---:|---:|
| Equal weight | 757 | $240,796.15 | 140.7962% | -18.1661% | 6.3937x | $5,845.27 |
| Momentum shadow | 757 | $160,051.49 | 60.0515% | -17.3525% | 84.4809x | $9,269.79 |

## Interpretation limits

This smoke test is intentionally **not** a reproducible merge gate because the source payload is not
committed and Yahoo may revise history. It proves that the V1.2 calendar/data/strategy/cost pipeline
can process a multi-year real-market-shaped dataset.

It does not prove strategy quality because:

- the universe is a current, frozen mega-cap ticker set and therefore has severe survivorship and
  selection bias;
- Yahoo adjusted history is not a bitemporal point-in-time database;
- corporate-action, delisting, listing, and universe-membership vintages are not modeled;
- the backtester currently supports a simplified daily fractional-share research model, not broker
  fills, auction mechanics, liquidity, taxes, borrowing, or reconciliation;
- parameter and universe choices were not defined in a preregistered research protocol.

The high momentum turnover and costs are an engineering signal: any future strategy work should add
explicit rebalance cadence, no-trade bands, and out-of-sample protocol before interpreting returns.

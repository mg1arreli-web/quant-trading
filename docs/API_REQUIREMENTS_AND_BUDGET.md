# API Requirements and Budget

**Assessment date:** 2026-07-11
**Scope:** V1.2 is a dry-run-only research and evidence system. This document does not authorize
broker order submission or any paid purchase.

## Validation Snapshot

| Surface | Current result | Meaning |
|---|---|---|
| Alpaca historical market data | Host reachable; unauthenticated daily-bars request returned HTTP `401` | Network endpoint is reachable. No current process credentials are configured, so an authenticated ingest was not run. |
| Alpaca V1.2 adapter | `5` focused adapter tests passed | IEX/ALL policy, request construction, response validation, provenance, and missing-symbol failures are covered without a live key. |
| Yahoo Finance via `yfinance` | Read-only `AAPL` 5-day smoke returned `5` rows | The optional research-only downloader works today; it has no SLA and is not a V1.2 merge gate. |
| Alpha Vantage | Not live-tested | No key is configured; its caller is archived legacy code, not the packaged V1.2 path. |
| Financial Modeling Prep (FMP) | Not live-tested | No key is configured; transcript fetching is archived legacy code, not the packaged V1.2 path. |
| Broker order API | Intentionally unavailable | Packaged code contains no trading client or order endpoint; the safety scanner remains a required CI gate. |

Credentials are intentionally not logged or stored in this repository. The current environment has no
Alpaca, Alpha Vantage, or FMP key configured.

## API Requirements

| Priority | API / capability | V1.2 status | Required contract before use |
|---|---|---|---|
| P0 | Local CSV, Parquet catalog, XNYS calendar | Active | Complete frozen universe, `available_at`, canonical-content hash, payload hash, provenance hash, and deterministic replay. No external API is required. |
| P1 | Alpaca historical US-stock daily bars | Next read-only integration | Read-only credentials, IEX feed, `ALL` adjustment, static symbols, explicit start/end, complete cross-section, versioned catalog artifact, and a one-run ingestion smoke. The code rejects other feed/adjustment policies. |
| P2 | Yahoo Finance through `yfinance` | Optional research smoke only | Use only for exploratory data shaped like the real market. Do not use for production, merge gates, point-in-time claims, or evidence of alpha. Persist an immutable copy before any repeatable study. |
| Deferred | Alpha Vantage daily data | Archived legacy path | Reintroduce only through a new V1.2 catalog adapter with rate-limit handling, raw payload retention, point-in-time policy, and tests. |
| Deferred | FMP earnings transcripts / fundamentals | Archived legacy path | Require a licensed point-in-time archive, security identifier mapping, availability timestamp, raw-payload retention, and independent anti-leakage review. |
| Prohibited | Alpaca paper/live order submission | Not a V1.2 requirement | Requires a separate reconciliation, order-state, kill-switch, and paper-read-only review stage before any implementation discussion. |

## Budget

These are planning ranges, not vendor quotes or purchase authorization. Confirm the provider's current
terms immediately before subscribing.

| Stage | Monthly incremental budget | Recommendation |
|---|---:|---|
| Current V1.2 fixtures, catalog, and deterministic backtests | **$0** | Continue now. Use local storage and the existing compute host. |
| Read-only Alpaca IEX ingestion pilot | **$0 expected** | Start with the provider's available paper/basic market-data access. If account terms require payment, stop and request approval before enabling it. |
| Exploratory Yahoo research smoke | **$0** | Keep non-production and non-gating; do not buy a service merely to replace this smoke test. |
| Licensed daily/fundamental research after a written data protocol | **$50–$150** | Alpha Vantage publicly lists $49.99/month for delayed US data and $99.99/month for real-time US data at the observed pricing page; select one vendor, not several. |
| Real-time paper execution research after reconciliation design | **$100–$250** | Reserve for one real-time market-data plan plus small backup/storage allowance. This stage is explicitly deferred. |
| Cloud/VPS, paid NLP, options, or multiple data vendors | **$0 now** | No requirement exists in V1.2; each needs a separate architecture, cost, and approval decision. |

The current recommended budget is therefore **$0/month**. The first reasonable approval threshold is a
single-vendor **$50–$100/month** research-data trial only after the read-only Alpaca pilot, catalog
integrity checks, and research protocol are complete.

## Controlled Next Validation

When a read-only Alpaca market-data key is available, run one small ingestion with two symbols and a
closed historical range. Accept it only if the catalog records the expected universe, source request,
feed/adjustment, `available_at`, payload hash, canonical hash, and provenance. The command must not
create an order, paper or otherwise.

## Sources

- [Alpaca market data](https://alpaca.markets/data) and [pricing](https://alpaca.markets/pricing)
- [Alpha Vantage premium plans](https://www.alphavantage.co/premium/)
- [V1.2 safety boundary](SAFETY_CORE_V1_2_PLAN.md)
- [Backtest evidence and limitations](BACKTEST_EVIDENCE_V1_2.md)

# Quant Trading V1.2 Safety-Core Iteration Plan

**Date:** 2026-07-10
**Input baseline:** `codex/safety-core-v1@d45b11c`
**Stage boundary:** research, planning, and dry-run intents only; no paper or real order submission.

## 1. Decision

Keep the V1.1 architecture direction, but do not treat its safety claims as complete until the
invariants below are enforced end to end. V1.2 is a correctness and evidence iteration, not a
strategy-expansion iteration.

## 2. Non-negotiable invariants

1. **Content-addressed data:** every plan references verified logical-content, persisted-payload,
   and provenance digests, not only a caller-provided version label.
2. **Explicit universe:** the expected universe comes from a manifest or explicit request and never from the rows that happened to arrive on the latest session.
3. **Actual prior session:** a D-open plan requires the complete previous XNYS session; backtests reject missing exchange sessions.
4. **No executable approval without a portfolio snapshot:** approved dry-run plans bind equity, prices, quantities, and capture time.
5. **Mandatory turnover:** approved plans always carry measured turnover. Initial deployment requires an explicit, separately capped bootstrap policy.
6. **Non-bypassable execution boundary:** the dry-run adapter revalidates settings, plan approval, snapshot identity, and risk limits.
7. **Atomic audit evidence:** plan, risk events, signal snapshots, and all intents persist in one SQLite transaction with foreign keys enabled on every connection.
8. **Deterministic replay:** identical verified data, universe, strategy version, risk policy, and portfolio snapshot produce identical plans and intent IDs.
9. **No reachable application submission path:** packaged production code may read historical market
   data but cannot construct a trading client or call an order endpoint. Installed third-party SDK
   contents are not described as absent capability.

## 3. Domain changes

### Catalog manifest

Add and validate:

- manifest schema version;
- relative artifact path fixed to `bars.parquet`;
- canonical logical-content SHA-256 and exact Parquet-byte SHA-256;
- row count, first/last session, and expected symbols;
- request dataset and data-version identity;
- source request, feed/adjustment, retrieval time, exchange calendar, and availability policy.

Use a versioned canonicalization algorithm and a frozen static ticker-universe policy for V1.2.
Publish a version directory atomically. On every read, derive the artifact path from the requested
catalog location, validate bars, recompute the canonical digest, and compare all manifest fields.

### Portfolio snapshot

Add an immutable `PortfolioSnapshot` containing sorted immutable position entries:

- capture timestamp and source;
- account identity and USD currency;
- account equity;
- current quantities;
- reference prices for all current and target symbols;
- deterministic snapshot ID.

Missing, stale, non-finite, leveraged, or internally inconsistent inputs fail closed. Proposed trades
use the union of targets and every current position, so an off-target holding is represented as an
explicit liquidation rather than ignored. One-way turnover is the sum of absolute, integer-rounded
trade notional divided by account equity; risk approval therefore matches the actual dry-run intents,
not idealized target-weight deltas.

### Research plan, approval, and dry-run bundle

Represent target allocations as sorted immutable entries rather than mutable dictionaries. A
`ResearchPlan` is the immutable strategy/data artifact. Bind its ID to:

- strategy ID and version;
- market date and decision clock;
- dataset version and verified content digest;
- expected universe;
- settings/risk-policy fingerprint;
- exact normalized targets and cash allocation.

Do not encode research/execution type and pass/block outcome in one status field. Add an immutable
`ApprovalRecord` that references a parent research-plan ID and portfolio-snapshot ID and contains the
policy version, settings fingerprint, rounded proposed-trade digest, measured turnover, result, and
events. The adapter must rebuild the proposed trades and match this approval before producing intents.

Persist a `DryRunBundle` containing the research plan, snapshot identity, approval, signal snapshots,
and final intents. Failures that happen before a research plan can be constructed are errors/run
attempts, not synthetic "blocked plans."

### Order intent

Persist enough sizing provenance to reconstruct the intent: snapshot ID, target weight, reference
price, previous quantity, side, and quantity. Client order IDs are deterministic by approval and
symbol; the approval commits to the complete proposed-trade digest.

## 4. Service and CLI flow

### `quant plan`

1. Read and verify the catalog artifact.
2. Load expected symbols from the manifest.
3. Require a complete actual D-1 cross-section.
4. Compute targets using only visible data.
5. Persist the research plan plus signal snapshots by immutable ID.

### `quant dry-run`

1. Read local bars and derive their canonical digest.
2. Require an explicit portfolio-snapshot JSON file.
3. Require `--bootstrap` for an all-cash initial deployment.
4. Build rounded proposed trades across `current ∪ target`, then create an allowed or blocked approval record.
5. Revalidate at the adapter boundary.
6. Atomically persist the plan, approval, events, snapshots, and intents as one dry-run bundle.

### `quant backtest`

1. Validate the input against a fixed expected universe.
2. Generate the expected XNYS session range and obtain execution timestamps from calendar-provided UTC opens.
3. Reject missing exchange sessions or incomplete cross-sections.
4. Compute signals through actual D-1 and simulate fills at D open with explicit costs.

## 5. SQLite contract

- Enable `foreign_keys`, `busy_timeout`, and WAL behavior on each connection where applicable.
- Check the schema version explicitly and use a side-by-side V2 ledger path instead of silently
  interpreting existing V1 files.
- Use one transaction for a dry-run evidence bundle.
- Keep deterministic uniqueness constraints around immutable IDs and reject conflicting replay payloads.
- Do not use permanent run leases for synchronous CLI commands; use short `BEGIN IMMEDIATE`
  transactions plus immutable idempotency keys.

SQLite behavior follows the official foreign-key and transaction contracts:

- <https://www.sqlite.org/foreignkeys.html>
- <https://www.sqlite.org/lang_transaction.html>

## 6. Quality and adversarial evidence

Add regression tests proving that:

- a 60% initial deployment cannot pass a 20% daily-turnover limit without explicit bootstrap;
- bootstrap cannot exceed its separate cap;
- a modified Parquet file is rejected under an existing data version;
- a missing latest-session symbol blocks planning rather than shrinking the universe;
- a forged or mismatched approval record is rejected by the adapter;
- a backtest with a missing XNYS session fails;
- orphan intents violate neither the API nor the database because foreign keys are active;
- a multi-symbol intent conflict rolls back the whole evidence bundle;
- plan and intent identities change when data or portfolio-snapshot identity changes;
- current positions outside the target set create explicit liquidation turnover and intents;
- production-source scans reject trading clients and broker submission calls.

Retain and expand:

- Ruff;
- strict mypy;
- pytest with at least 90% safety-core coverage;
- wheel build and fresh-wheel CLI smoke;
- `pip-audit`;
- Docker safety smoke;
- GitHub Actions verification on the pushed branch and PR.

## 7. Backtest evidence

Run two classes of replay:

1. deterministic synthetic fixtures for exact clock, cost, and failure assertions;
2. a free historical-data research smoke test, with a pinned digest/report and explicit survivorship
   and point-in-time limitations; it is supplementary evidence, not a reproducible merge gate.

Report final value, total return, maximum drawdown, turnover/cost totals, and the number of execution
sessions. Do not present the smoke test as alpha evidence.

## 8. Deferred

- paper or real order submission;
- broker reconciliation and order-state machines;
- schedulers and unattended execution;
- paid data, cloud, or VPS deployment;
- new alpha factors, ML training, parameter optimization, or framework migration;
- performance or profitability claims.

## 9. Merge gate

V1.2 is complete only when all adversarial regressions, local quality gates, wheel/container smoke,
dependency audit, replay/backtest evidence, independent code review, and remote GitHub Actions pass.
The PR remains draft and the repository remains dry-run-only.

The package version advances to `0.3.0`. V1 catalog manifests, V1 plan/client IDs, the old
`--prices`/`--account-equity` CLI, and schema-V1 ledgers are intentionally rejected rather than
silently reinterpreted.

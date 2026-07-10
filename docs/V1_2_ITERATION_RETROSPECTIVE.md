# V1.2 Iteration Retrospective

**Run date:** 2026-07-10
**Baseline:** `codex/safety-core-v1@d45b11c`
**Scope:** safety-core correctness and evidence; no paper or real order submission.

## Outcome

The branch remains a dry-run-only research system. The iteration closes the review findings that
could forge evidence, bypass bootstrap policy, silently change data identity, or make CI pass while
the locked/build/runtime surface drifted. It does not claim strategy profitability or readiness for
broker execution.

| Phase | Evidence | Result |
|---|---|---|
| Investigate | PR #1, dirty V1.2 working tree, workflow, package and test baseline | Identified 3,000+ lines of uncommitted V1.2 changes on top of `d45b11c`. |
| Research | [`RESEARCH_BASIS_V1_2.md`](RESEARCH_BASIS_V1_2.md) | Converted backtest-overfitting, reproducibility, SQLite, SLSA, and SSDF findings into explicit gates. |
| Design | [`SAFETY_CORE_V1_2_PLAN.md`](SAFETY_CORE_V1_2_PLAN.md) | Retained the no-submission boundary and content-addressed evidence model. |
| Design/code review | Three independent review lenses | Found identity, intent, bootstrap, data, scanner, lock, CI, and replay-evidence gaps. |
| Implement | V1.2 source and regression suite | Added fail-closed fixes at the data, approval, ledger, adapter, CI, and backtest boundaries. |
| Validate | 164 tests, coverage 90.04%, lint, strict types, audit, wheel smoke | Passed locally and in PR Actions run `29121748661`, including Docker. |
| Backtest | [`BACKTEST_EVIDENCE_V1_2.md`](BACKTEST_EVIDENCE_V1_2.md) and its generator | Deterministic seven-symbol synthetic replay reproduced with explicit hashes and limitations. |
| Retrospect | Global `agent-driven-project-loop` skill | Retained mechanical checks and an optional pre-push template; did not install a repository hook automatically. |

## Findings Closed

- Revalidated plan, approval, bundle, and client-order identities from canonical semantic payloads;
  ledger writes now rebuild the approval and intended intents through the dry-run adapter.
- Required `--bootstrap` for every nonzero all-cash initial deployment, including allocations below the
  ordinary daily-turnover cap.
- Required explicit catalog universes, complete momentum windows, and a portfolio entry for every
  expected symbol; a momentum warm-up now fails rather than becoming a liquidation plan.
- Bound plans and factor snapshots to bytes parsed from the supplied CSV/Parquet payload, its canonical
  bar content, and its provenance payload; catalog reads parse the same verified Parquet bytes they hash.
- Made the SQLite V2 table definitions and composite lineage constraints part of the verification
  contract; a constraint-free database labelled V2 is rejected.
- Extended the AST submission guard to executable scripts, aliases, dynamic attributes/imports, session
  POSTs, and position-closing methods; kept harmless read-only HTTP paths allowed.
- Reconciled `uv.lock`, pinned `uv`, `setuptools`, GitHub Actions revisions, Python patch release, and
  the safety-container image digest; CI now checks the lock before frozen install and runs on this branch.
- Added a deterministic backtest-report generator and corrected the simulator to report realized
  post-cost gross exposure separately from requested target exposure.

## Retained Automation

- **CI gate:** `uv lock --check`, static submission scan, dependency audit, full coverage threshold,
  wheel smoke, and Docker smoke.
- **Evidence generator:** `scripts/generate_backtest_evidence.py` records fixture, logical data,
  lockfile, generator, and settings hashes with replay metrics.
- **Reusable skill:** `/Users/glarre/.codex/skills/agent-driven-project-loop` provides the standard
  investigate → research → design → review → implement → review → validate/replay → retrospective loop,
  plus a command-safe evidence ledger.
- **Optional hook:** the skill provides a short pre-push template for fast local lock/scan/test checks;
  it is deliberately not installed because hooks are project-policy changes.

## Deferred Risks and Next Gate

- Provenance hashes prove the metadata supplied to V1.2; they do not authenticate a vendor or convert
  static ticker history into point-in-time, survivorship-free data.
- A static scanner is a regression guard, not a proof against a malicious interpreter, dependency, or
  intentionally obfuscated source change.
- Docker is unavailable on this workstation; GitHub Actions run `29121748661` passed the authoritative
  remote container build and no-daemon smoke. Future changes still require that gate.
- The next gated stage is paper-account **read-only** snapshot and reconciliation replay. Broker order
  submission, schedulers, cloud/VPS, paid data, and real capital remain out of scope.

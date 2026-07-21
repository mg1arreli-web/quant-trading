# Web Control Plane V2.1 Plan

**Date:** 2026-07-21  
**Branch:** `codex/v2.1-control-plane`  
**Scope:** local loopback dashboard for Strategy V2.1 evidence plus Codex/agent activity logs.

## Decision

Ship a FastAPI + React control plane oriented around the V2.1 research freeze. The UI follows GitHub
Primer visual language (neutral surfaces, accent blue, dense tables, monospace digests) without a
full Primer React runtime dependency. Server state uses TanStack Query. Agent/Codex activity is stored
in a separate append-only SQLite database.

## Why logs

This repository is LLM-driven. Codex is the primary operator surface, so the control plane must show:

1. what research artifact is frozen;
2. what gates passed/failed;
3. what the agent/CLI did during investigation;
4. which files/hashes were produced.

## Surfaces

| Page | Source |
|---|---|
| Overview | settings + V2.1 summary + ledger counts + recent agent sessions |
| Strategy V2.1 | `data/strategy-v2-research-v2-1.json` |
| Evidence | read-only V2 ledger payloads |
| Catalog | manifest inventory under `data/` |
| Agent Logs | `data/agent-control.sqlite3` + `.agent-loop/*.json` summaries |
| Artifacts | research JSON + strategy docs |
| Safety | paper/dry-run invariants |

## Invariants

1. No broker submission imports or endpoints.
2. Evidence ledger is read-only; missing/stale ledgers fail closed or report `missing`.
3. Control plane binds to loopback clients only.
4. Agent event details reject secret-like keys (`api_key`, `token`, ...).
5. Mutations require JSON and same-origin/dev-origin checks.

## Non-goals

- remote multi-user auth/TLS;
- restoring the full V1.3 encrypted vendor credential manager in this slice;
- paper plan/dry-run authorization for V2.1.

## Merge gates

1. web API + agent log unit tests;
2. frontend unit tests and production build into `src/quant_trading/web/static`;
3. existing V1 suite remains green with coverage threshold;
4. ruff/mypy/submission guard;
5. README and this plan updated.

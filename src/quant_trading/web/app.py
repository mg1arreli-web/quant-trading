"""Loopback-only FastAPI control plane for V2.1 evidence and agent logs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from ..config import Settings
from ..strategy.v2 import DiversifiedRiskSpec
from .agent_log import AgentLogStore
from .evidence import (
    DEFAULT_V21_ARTIFACT,
    DEFAULT_V31_ARTIFACT,
    EvidenceReader,
    EvidenceStateError,
    list_research_artifacts,
    list_strategy_docs,
    load_strategy_v21_artifact,
    load_strategy_v31_artifact,
    summarize_agent_loop,
)
from .models import AgentEventCreate, AgentSessionClose, AgentSessionCreate, HealthResponse
from .trading import TradingSummaryError, TradingSummaryService

MUTATION_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
DEV_ORIGINS = {"http://127.0.0.1:5173", "http://localhost:5173"}
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _is_loopback_client(host: str) -> bool:
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


def _settings(request: Request) -> Settings:
    settings = request.app.state.settings
    assert isinstance(settings, Settings)
    return settings


def _evidence(request: Request) -> EvidenceReader:
    evidence = request.app.state.evidence
    assert isinstance(evidence, EvidenceReader)
    return evidence


def _agent_logs(request: Request) -> AgentLogStore:
    store = request.app.state.agent_logs
    assert isinstance(store, AgentLogStore)
    return store


def create_app(
    settings: Settings | None = None,
    *,
    agent_log_path: Path | None = None,
    research_artifact: Path | None = None,
    strategy_v3_artifact: Path | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Quant Trading Research Control Plane",
        version="0.4.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    resolved = settings or Settings.from_env()
    app.state.settings = resolved
    app.state.evidence = EvidenceReader(resolved)
    app.state.agent_logs = AgentLogStore(
        agent_log_path or resolved.data_path / "agent-control.sqlite3"
    )
    app.state.research_artifact = research_artifact or DEFAULT_V21_ARTIFACT
    app.state.strategy_v3_artifact = strategy_v3_artifact or DEFAULT_V31_ARTIFACT
    app.state.trading = TradingSummaryService(
        resolved,
        research_artifact=app.state.research_artifact,
    )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": error.errors()})

    @app.exception_handler(EvidenceStateError)
    async def evidence_exception_handler(_: Request, error: EvidenceStateError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(error)})

    @app.middleware("http")
    async def local_security_boundary(request: Request, call_next: Any) -> Response:
        client_host = request.client.host if request.client is not None else ""
        if not _is_loopback_client(client_host):
            return JSONResponse(status_code=403, content={"detail": "The control plane is loopback-only."})
        if request.method in MUTATION_METHODS and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            same_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if origin is not None and origin not in DEV_ORIGINS and origin != same_origin:
                return JSONResponse(status_code=403, content={"detail": "Mutation origin is not allowed."})
            if request.method in {"POST", "PUT", "PATCH"}:
                content_type = request.headers.get("content-type", "").split(";", maxsplit=1)[0].strip()
                if content_type != "application/json":
                    return JSONResponse(status_code=415, content={"detail": "Mutations require JSON."})
        response: Response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cache-Control"] = (
            "no-store" if request.url.path.startswith("/api/") else "no-cache"
        )
        return response

    api = APIRouter(prefix="/api")

    @api.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        spec = DiversifiedRiskSpec()
        return HealthResponse(
            status="ok",
            strategy_id=spec.strategy_id,
            dry_run=resolved.dry_run,
            order_submission_enabled=resolved.order_submission_enabled,
            environment=resolved.environment,
            detail="Local research control plane. Broker submission remains disabled.",
        )

    @api.get("/overview")
    def overview(request: Request) -> dict[str, object]:
        settings = _settings(request)
        evidence = _evidence(request).overview()
        try:
            strategy = load_strategy_v21_artifact(request.app.state.research_artifact)
            strategy_state = "ready"
            strategy_error = None
        except FileNotFoundError as error:
            strategy = None
            strategy_state = "missing"
            strategy_error = str(error)
        try:
            strategy_v3 = load_strategy_v31_artifact(request.app.state.strategy_v3_artifact)
            strategy_v3_state = "ready"
            strategy_v3_error = None
        except FileNotFoundError as error:
            strategy_v3 = None
            strategy_v3_state = "missing"
            strategy_v3_error = str(error)
        except EvidenceStateError as error:
            strategy_v3 = None
            strategy_v3_state = "invalid"
            strategy_v3_error = str(error)
        agent_sessions = _agent_logs(request).list_sessions(limit=8)
        return {
            "settings": {
                "environment": settings.environment,
                "dry_run": settings.dry_run,
                "order_submission_enabled": settings.order_submission_enabled,
                "risk_policy_version": settings.risk_policy_version,
                "db_path": str(settings.db_path),
                "data_path": str(settings.data_path),
                "max_gross_exposure": str(settings.max_gross_exposure),
                "max_single_name_weight": str(settings.max_single_name_weight),
                "max_daily_turnover": str(settings.max_daily_turnover),
                "settings_fingerprint": settings.fingerprint(),
            },
            "strategy_state": strategy_state,
            "strategy_error": strategy_error,
            "strategy_summary": None
            if strategy is None
            else {
                "strategy_id": strategy["strategy_id"],
                "rebalance_cadence": strategy["rebalance_cadence"],
                "artifact_sha256": strategy["artifact_sha256"],
                "promotion_assessment": strategy["promotion_assessment"],
                "candidate_three_year": strategy["candidate_three_year"],
                "spec": strategy["spec"],
            },
            "strategy_v3_state": strategy_v3_state,
            "strategy_v3_error": strategy_v3_error,
            "strategy_v3_summary": None
            if strategy_v3 is None
            else {
                "strategy_id": strategy_v3["strategy_id"],
                "research_status": strategy_v3["research_status"],
                "artifact_sha256": strategy_v3["artifact_sha256"],
                "candidate": next(
                    metric for metric in strategy_v3["metrics"] if metric["role"] == "candidate"
                ),
                "selection": strategy_v3["selection"],
                "update_readiness": strategy_v3["update_readiness"],
                "synthetic_put": strategy_v3["synthetic_put"],
            },
            "evidence": evidence,
            "recent_agent_sessions": agent_sessions,
            "research_artifacts": list_research_artifacts(settings.data_path),
            "strategy_docs": list_strategy_docs(Path("docs")),
        }

    @api.get("/safety")
    def safety(request: Request) -> dict[str, object]:
        settings = _settings(request)
        return {
            "environment": settings.environment,
            "dry_run": settings.dry_run,
            "order_submission_enabled": settings.order_submission_enabled,
            "risk_policy_version": settings.risk_policy_version,
            "limits": {
                "max_gross_exposure": str(settings.max_gross_exposure),
                "max_single_name_weight": str(settings.max_single_name_weight),
                "max_daily_turnover": str(settings.max_daily_turnover),
                "max_bootstrap_turnover": str(settings.max_bootstrap_turnover),
                "slippage_bps": str(settings.slippage_bps),
                "commission_per_share": str(settings.commission_per_share),
                "commission_minimum": str(settings.commission_minimum),
            },
            "invariants": [
                "Paper environment only",
                "Dry-run only; no broker order submission",
                "V2.1 strategy is research replay only",
                "Control plane is loopback-only",
                "Agent logs refuse secret-like detail keys",
            ],
            "settings_fingerprint": settings.fingerprint(),
        }

    @api.get("/strategy/v2_1")
    def strategy_v21(request: Request) -> dict[str, object]:
        try:
            return load_strategy_v21_artifact(request.app.state.research_artifact)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @api.get("/strategy/v3_1")
    def strategy_v31(request: Request) -> dict[str, object]:
        try:
            return load_strategy_v31_artifact(request.app.state.strategy_v3_artifact)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except EvidenceStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @api.get("/strategy/v2_1/paths/{path_name}")
    def strategy_path(path_name: str, request: Request) -> dict[str, object]:
        try:
            payload = load_strategy_v21_artifact(request.app.state.research_artifact)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        strategies = payload["strategies"]
        if path_name not in strategies:
            raise HTTPException(status_code=404, detail=f"Unknown strategy path: {path_name}")
        return {
            "name": path_name,
            "path": strategies[path_name],
            "artifact_sha256": payload["artifact_sha256"],
        }

    @api.get("/evidence/overview")
    def evidence_overview(request: Request) -> dict[str, object]:
        return _evidence(request).overview()

    @api.get("/evidence/{table}")
    def evidence_table(
        table: str,
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, object]:
        try:
            rows = _evidence(request).list_payloads(table, limit=limit)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return {"table": table, "count": len(rows), "rows": rows}

    @api.get("/catalog")
    def catalog(request: Request) -> dict[str, object]:
        return _evidence(request).catalog()

    @api.get("/artifacts")
    def artifacts(request: Request) -> dict[str, object]:
        settings = _settings(request)
        return {
            "research_artifacts": list_research_artifacts(settings.data_path),
            "strategy_docs": list_strategy_docs(Path("docs")),
            "agent_loop_evidence": summarize_agent_loop(Path(".agent-loop")),
        }

    @api.get("/agent/sessions")
    def agent_sessions(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, object]:
        sessions = _agent_logs(request).list_sessions(limit=limit)
        return {"count": len(sessions), "sessions": sessions}

    @api.put("/agent/sessions")
    def create_agent_session(body: AgentSessionCreate, request: Request) -> dict[str, object]:
        return _agent_logs(request).create_session(
            title=body.title,
            source=body.source,
            metadata=body.metadata,
        )

    @api.get("/agent/sessions/{session_id}")
    def get_agent_session(session_id: str, request: Request) -> dict[str, object]:
        session = _agent_logs(request).get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Agent session not found")
        events = _agent_logs(request).list_events(session_id, limit=200)
        return {"session": session, "events": events}

    @api.put("/agent/sessions/{session_id}/events")
    def append_agent_event(
        session_id: str,
        body: AgentEventCreate,
        request: Request,
    ) -> dict[str, object]:
        try:
            return _agent_logs(request).append_event(
                session_id,
                role=body.role,
                event_type=body.event_type,
                summary=body.summary,
                detail=body.detail,
                artifact_paths=body.artifact_paths,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail="Agent session not found") from error
        except RuntimeError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @api.put("/agent/sessions/{session_id}/close")
    def close_agent_session(
        session_id: str,
        body: AgentSessionClose,
        request: Request,
    ) -> dict[str, object]:
        try:
            return _agent_logs(request).close_session(session_id, status=body.status)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="Agent session not found") from error

    @api.get("/agent/loop-evidence")
    def agent_loop_evidence() -> dict[str, object]:
        items = summarize_agent_loop(Path(".agent-loop"))
        return {"count": len(items), "items": items}


    @api.get("/trading/summary")
    def trading_summary(
        request: Request,
        path: str = Query(default="diversified_risk_v2_1"),
        start: str | None = Query(default=None),
        end: str | None = Query(default=None),
        refresh: bool = Query(default=False),
    ) -> dict[str, object]:
        service: TradingSummaryService = request.app.state.trading
        try:
            return service.summary(path_name=path, start=start, end=end, refresh=refresh)
        except TradingSummaryError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    app.include_router(api)

    if STATIC_DIR.exists():
        assets_dir = STATIC_DIR / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str) -> Response:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = STATIC_DIR / full_path
            if candidate.exists() and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(STATIC_DIR / "index.html")

    return app

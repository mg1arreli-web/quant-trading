import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../api";
import type { OverviewResponse } from "../types";
import { Badge, ErrorBox, Loading, Metric, PageHeader } from "../components/ui";
import { boolLabel, money, num, pct, shortHash } from "../format";

export function OverviewPage() {
  const query = useQuery({
    queryKey: ["overview"],
    queryFn: () => apiGet<OverviewResponse>("/api/overview"),
    refetchInterval: 15_000,
  });

  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorBox error={query.error as Error} />;
  const data = query.data!;
  const research = data.strategy_v3_summary;
  const candidate = research?.candidate;
  const passedGates = research?.update_readiness.gates.filter((gate) => gate.passed).length ?? 0;
  const totalGates = research?.update_readiness.gates.length ?? 0;

  return (
    <div className="stack">
      <PageHeader
        title="Overview"
        subtitle="V3.1 research decision, update gates, evidence ledger, and recent agent activity."
        actions={
          <div className="row">
            <Badge tone={data.strategy_v3_state === "ready" ? "warn" : "bad"}>{research?.research_status ?? data.strategy_v3_state}</Badge>
            <Badge tone={data.evidence.ledger_state === "ready" ? "ok" : "warn"}>{data.evidence.ledger_state} ledger</Badge>
          </div>
        }
      />

      <div className="grid metrics">
        <Metric label="Strategy" value={research?.strategy_id ?? "—"} hint="weekly dynamic selector" />
        <Metric label="No-put CAGR" value={candidate ? pct(candidate.cagr) : "—"} />
        <Metric label="Sharpe" value={candidate ? num(candidate.sharpe) : "—"} />
        <Metric label="Max DD" value={candidate ? pct(candidate.max_drawdown) : "—"} />
        <Metric label="Replay turnover" value={candidate ? `${num(candidate.turnover)}x` : "—"} />
        <Metric label="Costs" value={candidate ? money(candidate.transaction_costs) : "—"} />
      </div>

      <div className="grid two">
        <div className="card">
          <h3>Research decision / readiness</h3>
          <div className="kv">
            <div>decision</div><div><Badge tone="warn">keep as challenger</Badge></div>
            <div>update gates</div><div>{passedGates}/{totalGates} passed</div>
            <div>next gate</div><div>{research?.update_readiness.next_gate ?? "—"}</div>
            <div>hard-cap breaches</div><div>{research?.selection.hard_cap_breaches ?? "—"}</div>
            <div>synthetic put</div><div>{research?.synthetic_put.enabled ? "scenario" : "not constructed"}</div>
            <div>artifact</div>
            <div className="mono">{shortHash(research?.artifact_sha256, 16)}</div>
            <div>settings fingerprint</div>
            <div className="mono">{shortHash(String(data.settings.settings_fingerprint), 16)}</div>
          </div>
        </div>
        <div className="card">
          <h3>Safety settings</h3>
          <div className="kv">
            <div>environment</div><div>{String(data.settings.environment)}</div>
            <div>dry_run</div><div>{boolLabel(Boolean(data.settings.dry_run))}</div>
            <div>order_submission</div><div>{boolLabel(Boolean(data.settings.order_submission_enabled))}</div>
            <div>max gross</div><div>{String(data.settings.max_gross_exposure)}</div>
            <div>max single name</div><div>{String(data.settings.max_single_name_weight)}</div>
            <div>ledger</div><div className="mono">{String(data.settings.db_path)}</div>
          </div>
        </div>
      </div>

      <div className="grid two">
        <div className="card">
          <h3>Evidence counts</h3>
          <table className="data">
            <tbody>
              {Object.entries(data.evidence.counts).map(([key, value]) => (
                <tr key={key}><td>{key}</td><td>{value}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card">
          <h3>Recent agent sessions</h3>
          {data.recent_agent_sessions.length === 0 ? (
            <div className="muted">No Codex/agent sessions yet. Open one from Agent Logs.</div>
          ) : (
            <table className="data">
              <thead>
                <tr><th>Title</th><th>Source</th><th>Status</th><th>Events</th></tr>
              </thead>
              <tbody>
                {data.recent_agent_sessions.map((session) => (
                  <tr key={session.session_id}>
                    <td>{session.title}</td>
                    <td>{session.source}</td>
                    <td>{session.status}</td>
                    <td>{session.event_count ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="card">
        <h3>Recent run attempts</h3>
        {data.evidence.recent_run_attempts.length === 0 ? (
          <div className="muted">No run attempts in the configured ledger.</div>
        ) : (
          <table className="data">
            <thead>
              <tr><th>Command</th><th>Status</th><th>Started</th><th>Detail</th></tr>
            </thead>
            <tbody>
              {data.evidence.recent_run_attempts.slice(0, 12).map((row, index) => (
                <tr key={index}>
                  <td className="mono">{String(row.command ?? row.name ?? "—")}</td>
                  <td>{String(row.status ?? row.exit_code ?? "—")}</td>
                  <td className="mono">{String(row.started_at ?? row.created_at ?? "—")}</td>
                  <td className="mono">{String(row.summary ?? row.detail ?? "").slice(0, 120)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

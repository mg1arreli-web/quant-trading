import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, CircleDashed, Info, ShieldCheck } from "lucide-react";
import { apiGet } from "../api";
import { Badge, ErrorBox, JsonBlock, Loading, Metric, PageHeader } from "../components/ui";
import { money, num, pct, shortHash } from "../format";
import type { SelectionSnapshot, StrategyV31Response } from "../types";

const sleeveLabels = ["Core", "Vol hedge", "Put scenario", "Defensive"];
const sleeveClasses = ["core", "vol", "put", "defensive"];

function SymbolGroup({ title, symbols, empty }: { title: string; symbols: string[]; empty: string }) {
  return (
    <div>
      <div className="section-label">{title} <span>{symbols.length}</span></div>
      {symbols.length ? (
        <div className="symbol-cloud">
          {symbols.map((symbol) => <span className="symbol-chip" key={symbol}>{symbol}</span>)}
        </div>
      ) : <div className="muted compact-copy">{empty}</div>}
    </div>
  );
}

function UniverseFunnel({ selection }: { selection: SelectionSnapshot }) {
  const stages = [
    { label: "Catalog candidates", value: selection.candidate_count, note: "covered equities" },
    { label: "Eligible now", value: selection.eligible_count, note: "history + price + liquidity" },
    { label: "Selected", value: selection.selected_count, note: "rank + trend + buffer" },
    { label: "Target holdings", value: selection.target_core_symbols.length, note: "includes transition names" },
  ];
  return (
    <div className="universe-funnel">
      {stages.map((stage, index) => (
        <div className="funnel-stage" key={stage.label}>
          <div className="funnel-number">{stage.value}</div>
          <div className="funnel-label">{stage.label}</div>
          <div className="muted">{stage.note}</div>
          {index < stages.length - 1 ? <span className="funnel-arrow">→</span> : null}
        </div>
      ))}
    </div>
  );
}

export function StrategyPage() {
  const query = useQuery({
    queryKey: ["strategy-v31"],
    queryFn: () => apiGet<StrategyV31Response>("/api/strategy/v3_1"),
  });

  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorBox error={query.error as Error} />;

  const data = query.data!;
  const candidate = data.metrics.find((metric) => metric.role === "candidate")!;
  const qqq = data.metrics.find((metric) => metric.label === "qqq-100");
  const latest = data.selection.latest;
  const nextGate = data.update_readiness.gates.find((gate) => gate.id === data.update_readiness.next_gate);
  const qqqCagr = qqq ? pct(qqq.cagr) : "unavailable";
  const membershipLimit = data.universe.survivorship_bias_removed
    ? "Point-in-time membership coverage is complete for this replay."
    : "Historical known-at membership coverage is still incomplete.";

  return (
    <div className="stack strategy-lab">
      <PageHeader
        title="Strategy Lab · V3.1"
        subtitle="Dynamic equity selection, risk-policy audit, and update readiness in one decision view."
        actions={<Badge tone="warn">research only</Badge>}
      />

      <div className="decision-banner warning">
        <AlertTriangle size={20} />
        <div>
          <strong>Keep as a challenger — do not promote.</strong>
          <div>
            The honest no-put replay is {pct(candidate.cagr)} CAGR versus QQQ at {qqqCagr}. {membershipLimit}
          </div>
        </div>
        <Badge tone="warn">next: {nextGate?.label ?? "review"}</Badge>
      </div>

      <div className="grid metrics">
        <Metric label="No-put CAGR" value={pct(candidate.cagr)} hint={`QQQ ${qqqCagr}`} />
        <Metric label="Max drawdown" value={pct(candidate.max_drawdown)} hint={qqq ? `QQQ ${pct(qqq.max_drawdown)}` : "QQQ unavailable"} />
        <Metric label="Sharpe" value={num(candidate.sharpe)} hint={qqq ? `QQQ ${num(qqq.sharpe)}` : "QQQ unavailable"} />
        <Metric label="Modeled turnover" value={`${num(candidate.turnover)}x`} hint={money(candidate.transaction_costs)} />
        <Metric label="Hard-cap breaches" value={String(data.selection.hard_cap_breaches)} hint="must remain zero" />
      </div>

      <div className="grid two audit-grid">
        <section className="card">
          <div className="card-heading"><ShieldCheck size={17} /><h3>What this iteration fixed</h3></div>
          <ul className="plain-list success-list">
            {data.audit.fixed_findings.map((finding) => (
              <li key={finding}><CheckCircle2 size={15} />{finding}</li>
            ))}
            <li><CheckCircle2 size={15} />default artifact never constructs the synthetic put</li>
          </ul>
        </section>
        <section className="card">
          <div className="card-heading"><CircleDashed size={17} /><h3>What still blocks an update</h3></div>
          <ul className="plain-list warning-list">
            {data.audit.open_limits.map((limit) => (
              <li key={limit}><CircleDashed size={15} />{limit}</li>
            ))}
          </ul>
        </section>
      </div>

      <section className="card">
        <div className="card-title-row">
          <div>
            <h3>Dynamic universe · latest decision</h3>
            <p className="muted compact-copy">
              Decision {latest.decision_session} → execution {latest.execution_session} · {latest.effective_regime.replaceAll("_", " ")}
            </p>
          </div>
          <div className="row">
            <Badge tone={latest.availability_mode === "observed" ? "ok" : "warn"}>bars {latest.availability_mode}</Badge>
            <Badge tone={data.universe.survivorship_bias_removed ? "ok" : "warn"}>{latest.membership_mode}</Badge>
          </div>
        </div>
        <UniverseFunnel selection={latest} />
        <div className="grid two symbol-sections">
          <SymbolGroup title="Selected by this decision" symbols={latest.selected_core_symbols} empty="No name passed." />
          <SymbolGroup
            title="Transition holdings"
            symbols={latest.transition_core_symbols}
            empty="No buffered holdings are being phased out."
          />
        </div>
        <div className="rejection-row">
          <span>Rejected:</span>
          <Badge>history {latest.rejected_history}</Badge>
          <Badge>price {latest.rejected_price}</Badge>
          <Badge>liquidity {latest.rejected_liquidity}</Badge>
          <Badge tone={latest.rejected_membership ? "warn" : "default"}>membership {latest.rejected_membership}</Badge>
          <Badge tone={latest.membership_uncovered ? "warn" : "default"}>uncovered {latest.membership_uncovered}</Badge>
        </div>
      </section>

      <div className="grid two">
        <section className="card">
          <h3>Exposure by regime</h3>
          <p className="muted compact-copy">Put is zero in every default budget. Unfilled capped exposure stays in cash.</p>
          <div className="budget-list">
            {Object.entries(data.spec.regime_budgets).map(([regime, budgets]) => {
              const total = budgets.reduce((sum, value) => sum + value, 0);
              return (
                <div className="budget-row" key={regime}>
                  <div className="budget-meta"><strong>{regime.replaceAll("_", " ")}</strong><span>{pct(total)}</span></div>
                  <div className="budget-track" aria-label={`${regime} gross ${pct(total)}`}>
                    {budgets.map((value, index) => value > 0 ? (
                      <span
                        className={`budget-segment ${sleeveClasses[index]}`}
                        key={sleeveLabels[index]}
                        style={{ width: `${value * 100}%` }}
                        title={`${sleeveLabels[index]} ${pct(value)}`}
                      />
                    ) : null)}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="budget-legend">
            {sleeveLabels.map((label, index) => <span key={label}><i className={sleeveClasses[index]} />{label}</span>)}
          </div>
        </section>

        <section className="card">
          <h3>Update readiness</h3>
          <p className="muted compact-copy">Passing all gates only enables a human review; it never auto-promotes.</p>
          <div className="gate-list">
            {data.update_readiness.gates.map((gate) => (
              <div className={`gate-item ${gate.passed ? "passed" : "blocked"}`} key={gate.id}>
                {gate.passed ? <CheckCircle2 size={17} /> : <CircleDashed size={17} />}
                <div><strong>{gate.label}</strong><div className="muted">{gate.detail}</div></div>
                <Badge tone={gate.passed ? "ok" : "warn"}>{gate.passed ? "pass" : "blocked"}</Badge>
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="card">
        <h3>Honest comparison · same historical sample</h3>
        <div className="table-scroll">
          <table className="data">
            <thead>
              <tr><th>Path</th><th>CAGR</th><th>Sharpe</th><th>Max DD</th><th>QQQ corr</th><th>Turnover</th><th>Costs</th></tr>
            </thead>
            <tbody>
              {data.metrics.map((metric) => (
                <tr key={metric.label}>
                  <td>{metric.label}</td>
                  <td>{pct(metric.cagr)}</td>
                  <td>{num(metric.sharpe)}</td>
                  <td>{pct(metric.max_drawdown)}</td>
                  <td>{num(metric.qqq_correlation)}</td>
                  <td>{num(metric.turnover)}x</td>
                  <td>{money(metric.transaction_costs)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="evidence-note"><Info size={15} />Same-sample results are diagnostic, not OOS performance proof.</div>
      </section>

      <details className="card advanced-details">
        <summary>Evidence and implementation details</summary>
        <div className="grid two details-grid">
          <div className="kv">
            <div>strategy</div><div>{data.strategy_id}</div>
            <div>fingerprint</div><div className="mono">{shortHash(data.fingerprint, 20)}</div>
            <div>catalog</div><div>{data.catalog}</div>
            <div>artifact</div><div className="mono">{shortHash(data.artifact_sha256, 16)}</div>
            <div>candidate policy</div><div>{data.universe.policy}</div>
            <div>synthetic put</div><div>{data.synthetic_put.enabled ? "scenario enabled" : "not constructed"}</div>
            <div>target-delta cap</div><div>{pct(latest.target_delta_limit)} per scheduled decision</div>
          </div>
          <JsonBlock value={{ selection_rules: data.universe.selection_rules, spec: data.spec }} />
        </div>
      </details>
    </div>
  );
}

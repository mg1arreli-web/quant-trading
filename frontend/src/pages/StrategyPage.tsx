import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiGet } from "../api";
import type { StrategyV21Response } from "../types";
import { Badge, ErrorBox, JsonBlock, Loading, Metric, PageHeader } from "../components/ui";
import { money, num, pct, shortHash } from "../format";

export function StrategyPage() {
  const query = useQuery({
    queryKey: ["strategy-v21"],
    queryFn: () => apiGet<StrategyV21Response>("/api/strategy/v2_1"),
  });
  const [selected, setSelected] = useState("diversified_risk_v2_1");

  const chartData = useMemo(() => {
    if (!query.data) return [];
    return Object.entries(query.data.strategies)
      .map(([name, path]) => {
        const three = path.reporting_horizons?.three_years;
        if (!three) return null;
        return {
          name,
          return: Number(three.total_return) * 100,
          sharpe: Number(three.annualized_sharpe),
          drawdown: Math.abs(Number(three.maximum_drawdown)) * 100,
          turnover: Number(three.total_turnover),
        };
      })
      .filter(Boolean) as Array<{ name: string; return: number; sharpe: number; drawdown: number; turnover: number }>;
  }, [query.data]);

  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorBox error={query.error as Error} />;
  const data = query.data!;
  const path = data.strategies[selected];
  const three = path?.reporting_horizons?.three_years;
  const sleeves = (three?.per_sleeve_return_contribution ?? {}) as Record<string, number>;

  return (
    <div className="stack">
      <PageHeader
        title="Strategy V2.1"
        subtitle="Detailed pruned research freeze: paths, promotion gates, uncertainty, and attribution."
        actions={<Badge tone={data.promotion_assessment.ready_for_forward_shadow ? "ok" : "warn"}>forward-shadow only</Badge>}
      />

      <div className="grid metrics">
        <Metric label="Strategy ID" value={data.strategy_id} hint={data.rebalance_cadence} />
        <Metric label="Candidate 3Y return" value={pct(Number(data.candidate_three_year?.total_return))} />
        <Metric label="Candidate Sharpe" value={num(Number(data.candidate_three_year?.annualized_sharpe))} />
        <Metric label="Artifact" value={shortHash(data.artifact_sha256, 10)} hint={data.artifact_path} />
      </div>

      <div className="card">
        <h3>Path comparison (3Y return %)</h3>
        <div className="chart-box">
          <ResponsiveContainer>
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" opacity={0.3} />
              <XAxis dataKey="name" hide />
              <YAxis />
              <Tooltip />
              <Legend />
              <Bar dataKey="return" name="Return %" fill="#2f81f7" />
              <Bar dataKey="drawdown" name="|Max DD| %" fill="#f85149" />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <table className="data">
          <thead>
            <tr>
              <th>Path</th><th>Return</th><th>Sharpe</th><th>Max DD</th><th>Turnover</th><th>Costs</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(data.strategies).map(([name, item]) => {
              const m = item.reporting_horizons?.three_years;
              if (!m) return null;
              return (
                <tr key={name} style={{ cursor: "pointer" }} onClick={() => setSelected(name)}>
                  <td className={name === selected ? "mono" : ""}>{name}{name === selected ? " ←" : ""}</td>
                  <td>{pct(Number(m.total_return))}</td>
                  <td>{num(Number(m.annualized_sharpe))}</td>
                  <td>{pct(Number(m.maximum_drawdown))}</td>
                  <td>{num(Number(m.total_turnover))}x</td>
                  <td>{money(Number(m.modeled_transaction_costs))}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="grid two">
        <div className="card">
          <h3>Selected path detail: {selected}</h3>
          {three ? (
            <div className="kv">
              <div>total_return</div><div>{pct(Number(three.total_return))}</div>
              <div>annualized_sharpe</div><div>{num(Number(three.annualized_sharpe))}</div>
              <div>maximum_drawdown</div><div>{pct(Number(three.maximum_drawdown))}</div>
              <div>total_turnover</div><div>{num(Number(three.total_turnover))}x</div>
              <div>average_gross</div><div>{pct(Number(three.average_gross_exposure))}</div>
              <div>sessions</div><div>{String(three.sessions)}</div>
              <div>fingerprint</div><div className="mono">{shortHash(path?.strategy_fingerprint, 16)}</div>
            </div>
          ) : <div className="muted">No three-year metrics.</div>}
          <h3 style={{ marginTop: 16 }}>Decision diagnostics</h3>
          <JsonBlock value={path?.decision_diagnostics ?? {}} />
        </div>
        <div className="card">
          <h3>Sleeve contribution (selected)</h3>
          <table className="data">
            <thead><tr><th>Sleeve</th><th>Contribution</th></tr></thead>
            <tbody>
              {Object.entries(sleeves).sort((a, b) => b[1] - a[1]).map(([sleeve, value]) => (
                <tr key={sleeve}><td>{sleeve}</td><td>{pct(value)}</td></tr>
              ))}
            </tbody>
          </table>
          <h3 style={{ marginTop: 16 }}>Promotion assessment</h3>
          <JsonBlock value={data.promotion_assessment} />
        </div>
      </div>

      <div className="grid two">
        <div className="card">
          <h3>Historical uncertainty</h3>
          <JsonBlock value={data.historical_uncertainty} />
        </div>
        <div className="card">
          <h3>Cadence sensitivity / hashes / cost model</h3>
          <JsonBlock value={{
            cadence_sensitivity: data.cadence_sensitivity,
            hashes: data.hashes,
            cost_model: data.cost_model,
            catalog: data.catalog,
            spec: data.spec,
          }} />
        </div>
      </div>
    </div>
  );
}

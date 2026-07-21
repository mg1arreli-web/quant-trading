import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiGet } from "../api";
import { Badge, ErrorBox, JsonBlock, Loading, Metric, PageHeader } from "../components/ui";
import { money, num, pct, shortHash } from "../format";

type TradingSummary = {
  status: Record<string, unknown>;
  selected_path: string;
  available_paths?: string[];
  range: Record<string, string | null | undefined>;
  metrics: Record<string, number | string> | null;
  series: Array<Record<string, number | string>>;
  comparators: Record<string, { metrics: Record<string, number | string>; series: Array<Record<string, number | string>> }>;
  holdings?: Array<{ symbol: string; weight: number }>;
  decisions_in_range?: {
    total: number;
    rebalances: number;
    holds: number;
    risk_off_rebalances: number;
    recent: Array<Record<string, unknown>>;
  };
  provenance?: Record<string, string>;
  research_reference?: Record<string, unknown> | null;
};

const PRESETS: Array<{ id: string; label: string; start?: string; end?: string }> = [
  { id: "all", label: "All available" },
  { id: "3y", label: "3Y from 2023-07-20", start: "2023-07-20" },
  { id: "1y", label: "Last ~1Y", start: "2025-07-20" },
  { id: "6m", label: "Last ~6M", start: "2026-01-20" },
  { id: "1m", label: "Last ~1M", start: "2026-06-20" },
  { id: "2024", label: "Calendar 2024", start: "2024-01-01", end: "2024-12-31" },
  { id: "stress", label: "Stress 2025-2026", start: "2025-01-01", end: "2026-07-20" },
];

export function TradingSummaryPage() {
  const [path, setPath] = useState("diversified_risk_v2_1");
  const [preset, setPreset] = useState("3y");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [refresh, setRefresh] = useState(false);

  const activePreset = PRESETS.find((item) => item.id === preset);
  const start = customStart || activePreset?.start || "";
  const end = customEnd || activePreset?.end || "";

  const query = useQuery({
    queryKey: ["trading-summary", path, start, end, refresh],
    queryFn: () => {
      const params = new URLSearchParams({ path });
      if (start) params.set("start", start);
      if (end) params.set("end", end);
      if (refresh) params.set("refresh", "true");
      return apiGet<TradingSummary>(`/api/trading/summary?${params.toString()}`);
    },
    staleTime: 30_000,
  });

  const chartData = useMemo(() => {
    if (!query.data?.series?.length) return [];
    const base = Number(query.data.series[0].portfolio_value);
    const spy = query.data.comparators.spy_60_monthly?.series ?? [];
    const passive = query.data.comparators.diversified_passive_monthly?.series ?? [];
    const spyMap = new Map(spy.map((point) => [String(point.session), Number(point.portfolio_value)]));
    const passiveMap = new Map(passive.map((point) => [String(point.session), Number(point.portfolio_value)]));
    const spyBase = spy.length ? Number(spy[0].portfolio_value) : null;
    const passiveBase = passive.length ? Number(passive[0].portfolio_value) : null;
    return query.data.series.map((point) => {
      const session = String(point.session);
      const value = Number(point.portfolio_value);
      const row: Record<string, number | string> = {
        session,
        portfolio_value: value,
        wealth_index: base ? value / base : 1,
        drawdown: Number(point.drawdown) * 100,
        gross_exposure: Number(point.gross_exposure) * 100,
        turnover: Number(point.turnover) * 100,
        costs: Number(point.transaction_costs),
      };
      if (spyBase && spyMap.has(session)) {
        row.spy_wealth = Number(spyMap.get(session)) / spyBase;
      }
      if (passiveBase && passiveMap.has(session)) {
        row.passive_wealth = Number(passiveMap.get(session)) / passiveBase;
      }
      return row;
    });
  }, [query.data]);

  if (query.isLoading) {
    return (
      <div className="stack">
        <PageHeader title="Trading Summary" subtitle="Building research-replay equity curves (first run may take a bit)…" />
        <Loading />
      </div>
    );
  }
  if (query.error) return <ErrorBox error={query.error as Error} />;
  const data = query.data!;
  const metrics = data.metrics;
  const status = data.status;
  const live = Boolean(status.live_trading_enabled);

  return (
    <div className="stack">
      <PageHeader
        title="Trading Summary"
        subtitle="Live status (none yet) plus filterable research-replay equity, risk, and decision detail."
        actions={
          <div className="row">
            <Badge tone={live ? "bad" : "ok"}>{live ? "LIVE" : "RESEARCH REPLAY"}</Badge>
            <Badge tone={status.replay_state === "ready" ? "ok" : "warn"}>{String(status.replay_state)}</Badge>
          </div>
        }
      />

      <div className="card">
        <h3>Filters</h3>
        <div className="row" style={{ marginBottom: 10 }}>
          {(data.available_paths ?? [path]).map((item) => (
            <button key={item} className={item === path ? "primary" : undefined} onClick={() => setPath(item)}>
              {item}
            </button>
          ))}
        </div>
        <div className="row" style={{ marginBottom: 10 }}>
          {PRESETS.map((item) => (
            <button
              key={item.id}
              className={item.id === preset && !customStart && !customEnd ? "primary" : undefined}
              onClick={() => {
                setPreset(item.id);
                setCustomStart("");
                setCustomEnd("");
              }}
            >
              {item.label}
            </button>
          ))}
        </div>
        <div className="row">
          <label style={{ minWidth: 160 }}>
            Start
            <input type="date" value={customStart || start} onChange={(event) => setCustomStart(event.target.value)} />
          </label>
          <label style={{ minWidth: 160 }}>
            End
            <input type="date" value={customEnd || end} onChange={(event) => setCustomEnd(event.target.value)} />
          </label>
          <button
            onClick={() => {
              setRefresh(true);
              void query.refetch().finally(() => setRefresh(false));
            }}
          >
            Rebuild cache
          </button>
        </div>
        <p className="muted" style={{ marginTop: 8 }}>
          Applied range: <span className="mono">{String(data.range.applied_start)} → {String(data.range.applied_end)}</span>
          {" · "}
          {String(status.note)}
        </p>
      </div>

      <div className="grid metrics">
        <Metric label="Mode" value={String(status.mode)} hint={`strategy ${String(status.strategy_id)}`} />
        <Metric label="Last decision" value={String(status.last_action ?? "—")} hint={String(status.last_execution_session ?? "")} />
        <Metric label="Open names" value={String(status.open_position_count ?? 0)} hint={`gross ${pct(Number(status.current_target_gross ?? 0))}`} />
        <Metric label="Total return" value={pct(Number(metrics?.total_return))} />
        <Metric label="Sharpe" value={num(Number(metrics?.annualized_sharpe))} />
        <Metric label="Sortino" value={num(Number(metrics?.sortino))} />
        <Metric label="Calmar" value={num(Number(metrics?.calmar))} />
        <Metric label="Max drawdown" value={pct(Number(metrics?.maximum_drawdown))} />
        <Metric label="Ann. vol" value={pct(Number(metrics?.annualized_volatility))} />
        <Metric label="Ann. return" value={pct(Number(metrics?.annualized_return))} />
        <Metric label="Turnover" value={`${num(Number(metrics?.total_turnover))}x`} />
        <Metric label="Costs" value={money(Number(metrics?.modeled_transaction_costs))} />
        <Metric label="Avg gross" value={pct(Number(metrics?.average_gross_exposure))} />
        <Metric label="Win rate" value={pct(Number(metrics?.daily_win_rate))} />
        <Metric label="Best day" value={pct(Number(metrics?.best_day_return))} />
        <Metric label="Worst day" value={pct(Number(metrics?.worst_day_return))} />
        <Metric label="End value" value={money(Number(metrics?.ending_portfolio_value))} hint={`from ${money(Number(metrics?.starting_portfolio_value))}`} />
        <Metric label="Sessions" value={String(metrics?.sessions ?? "—")} />
      </div>

      <div className="card">
        <h3>Wealth index (selected range, rebased to 1.0)</h3>
        <div className="chart-box" style={{ height: 340 }}>
          <ResponsiveContainer>
            <LineChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
              <XAxis dataKey="session" minTickGap={40} tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} domain={["auto", "auto"]} />
              <Tooltip />
              <Legend />
              <Line type="monotone" dataKey="wealth_index" name="V2.1 path" stroke="#2f81f7" dot={false} strokeWidth={2} />
              <Line type="monotone" dataKey="spy_wealth" name="60% SPY" stroke="#8b949e" dot={false} strokeWidth={1.5} />
              <Line type="monotone" dataKey="passive_wealth" name="Passive sleeves" stroke="#3fb950" dot={false} strokeWidth={1.5} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="grid two">
        <div className="card">
          <h3>Drawdown (%)</h3>
          <div className="chart-box">
            <ResponsiveContainer>
              <AreaChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                <XAxis dataKey="session" minTickGap={40} tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Area type="monotone" dataKey="drawdown" name="Drawdown %" stroke="#f85149" fill="#f8514933" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="card">
          <h3>Gross exposure (%)</h3>
          <div className="chart-box">
            <ResponsiveContainer>
              <AreaChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                <XAxis dataKey="session" minTickGap={40} tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} domain={[0, 100]} />
                <Tooltip />
                <Area type="stepAfter" dataKey="gross_exposure" name="Gross %" stroke="#2f81f7" fill="#2f81f733" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="grid two">
        <div className="card">
          <h3>Comparator metrics (same range)</h3>
          <table className="data">
            <thead>
              <tr>
                <th>Path</th>
                <th>Return</th>
                <th>Sharpe</th>
                <th>Max DD</th>
                <th>Turnover</th>
                <th>Costs</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>{data.selected_path}</td>
                <td>{pct(Number(metrics?.total_return))}</td>
                <td>{num(Number(metrics?.annualized_sharpe))}</td>
                <td>{pct(Number(metrics?.maximum_drawdown))}</td>
                <td>{num(Number(metrics?.total_turnover))}x</td>
                <td>{money(Number(metrics?.modeled_transaction_costs))}</td>
              </tr>
              {Object.entries(data.comparators).map(([name, payload]) => (
                <tr key={name}>
                  <td>{name}</td>
                  <td>{pct(Number(payload.metrics.total_return))}</td>
                  <td>{num(Number(payload.metrics.annualized_sharpe))}</td>
                  <td>{pct(Number(payload.metrics.maximum_drawdown))}</td>
                  <td>{num(Number(payload.metrics.total_turnover))}x</td>
                  <td>{money(Number(payload.metrics.modeled_transaction_costs))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card">
          <h3>Current / last holdings (replay)</h3>
          {!data.holdings?.length ? (
            <div className="muted">No holdings in last decision (cash / hold).</div>
          ) : (
            <table className="data">
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th>Weight</th>
                </tr>
              </thead>
              <tbody>
                {data.holdings.map((item) => (
                  <tr key={item.symbol}>
                    <td>{item.symbol}</td>
                    <td>{pct(item.weight)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="muted" style={{ marginTop: 8 }}>
            Reasons: {(status.last_reason_codes as string[] | undefined)?.join(", ") || "—"}
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Decisions in range</h3>
        <div className="row" style={{ marginBottom: 10 }}>
          <Badge>total {data.decisions_in_range?.total ?? 0}</Badge>
          <Badge>rebalances {data.decisions_in_range?.rebalances ?? 0}</Badge>
          <Badge>holds {data.decisions_in_range?.holds ?? 0}</Badge>
          <Badge tone="warn">risk-off rebalances {data.decisions_in_range?.risk_off_rebalances ?? 0}</Badge>
        </div>
        <table className="data">
          <thead>
            <tr>
              <th>Session</th>
              <th>Action</th>
              <th>Reasons</th>
              <th>Gross</th>
              <th>Names</th>
            </tr>
          </thead>
          <tbody>
            {(data.decisions_in_range?.recent ?? []).map((item) => {
              const weights = (item.target_weights as Record<string, string>) || {};
              const gross = Object.values(weights).reduce((sum, value) => sum + Number(value), 0);
              return (
                <tr key={String(item.execution_session)}>
                  <td className="mono">{String(item.execution_session)}</td>
                  <td>{String(item.action)}</td>
                  <td className="mono">{(item.reason_codes as string[]).join(", ")}</td>
                  <td>{pct(gross)}</td>
                  <td>{Object.keys(weights).length}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="grid two">
        <div className="card">
          <h3>Status / provenance</h3>
          <JsonBlock
            value={{
              status: data.status,
              provenance: data.provenance,
              range: data.range,
            }}
          />
        </div>
        <div className="card">
          <h3>Research reference (frozen artifact)</h3>
          <div className="kv" style={{ marginBottom: 10 }}>
            <div>artifact</div>
            <div className="mono">{shortHash(String((data.research_reference as { artifact_sha256?: string } | null)?.artifact_sha256), 16)}</div>
          </div>
          <JsonBlock value={data.research_reference ?? {}} />
        </div>
      </div>
    </div>
  );
}

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../api";
import { Badge, ErrorBox, JsonBlock, Loading, PageHeader } from "../components/ui";
import { boolLabel } from "../format";

export function SafetyPage() {
  const query = useQuery({
    queryKey: ["safety"],
    queryFn: () => apiGet<Record<string, unknown>>("/api/safety"),
  });
  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorBox error={query.error as Error} />;
  const data = query.data!;

  return (
    <div className="stack">
      <PageHeader
        title="Safety"
        subtitle="Paper/dry-run invariants and risk limits. The control plane cannot submit orders."
        actions={<Badge tone="ok">submission disabled</Badge>}
      />
      <div className="grid two">
        <div className="card">
          <h3>Runtime posture</h3>
          <div className="kv">
            <div>environment</div><div>{String(data.environment)}</div>
            <div>dry_run</div><div>{boolLabel(Boolean(data.dry_run))}</div>
            <div>order_submission_enabled</div><div>{boolLabel(Boolean(data.order_submission_enabled))}</div>
            <div>risk_policy_version</div><div>{String(data.risk_policy_version)}</div>
          </div>
        </div>
        <div className="card">
          <h3>Invariants</h3>
          <ul>
            {(data.invariants as string[]).map((item) => <li key={item}>{item}</li>)}
          </ul>
        </div>
      </div>
      <div className="card">
        <h3>Limits</h3>
        <JsonBlock value={data.limits} />
      </div>
    </div>
  );
}

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../api";
import { ErrorBox, JsonBlock, Loading, PageHeader } from "../components/ui";

const TABLES = ["run_attempts", "research_plans", "approval_records", "dry_run_bundles"] as const;

export function EvidencePage() {
  const [table, setTable] = useState<(typeof TABLES)[number]>("run_attempts");
  const overview = useQuery({
    queryKey: ["evidence-overview"],
    queryFn: () => apiGet<Record<string, unknown>>("/api/evidence/overview"),
  });
  const rows = useQuery({
    queryKey: ["evidence-table", table],
    queryFn: () => apiGet<{ table: string; count: number; rows: unknown[] }>(`/api/evidence/${table}?limit=50`),
  });

  if (overview.isLoading) return <Loading />;
  if (overview.error) return <ErrorBox error={overview.error as Error} />;

  return (
    <div className="stack">
      <PageHeader title="Evidence ledger" subtitle="Read-only projection of plans, approvals, dry-run bundles, and CLI run attempts." />
      <div className="card">
        <h3>Ledger overview</h3>
        <JsonBlock value={overview.data} />
      </div>
      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          {TABLES.map((item) => (
            <button key={item} className={item === table ? "primary" : undefined} onClick={() => setTable(item)}>
              {item}
            </button>
          ))}
        </div>
        {rows.isLoading ? <Loading /> : rows.error ? <ErrorBox error={rows.error as Error} /> : (
          <>
            <div className="muted" style={{ marginBottom: 8 }}>{rows.data?.count ?? 0} rows</div>
            <JsonBlock value={rows.data?.rows ?? []} />
          </>
        )}
      </div>
    </div>
  );
}

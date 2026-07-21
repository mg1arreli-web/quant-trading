import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../api";
import { Badge, ErrorBox, Loading, PageHeader } from "../components/ui";
import { shortHash } from "../format";

type CatalogResponse = {
  state: string;
  data_path: string;
  versions: Array<Record<string, unknown>>;
  errors?: string[];
  frozen_universe: string[];
};

export function CatalogPage() {
  const query = useQuery({
    queryKey: ["catalog"],
    queryFn: () => apiGet<CatalogResponse>("/api/catalog"),
  });
  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorBox error={query.error as Error} />;
  const data = query.data!;

  return (
    <div className="stack">
      <PageHeader
        title="Data catalog"
        subtitle="Verified content-addressed bar versions used by research replay."
        actions={<Badge tone={data.state === "ready" ? "ok" : "warn"}>{data.state}</Badge>}
      />
      <div className="card">
        <div className="kv">
          <div>data_path</div><div className="mono">{data.data_path}</div>
          <div>frozen universe</div><div className="mono">{data.frozen_universe.join(", ")}</div>
        </div>
      </div>
      <div className="card">
        <h3>Versions</h3>
        <table className="data">
          <thead>
            <tr>
              <th>Dataset</th><th>Version</th><th>Symbols</th><th>Rows</th><th>Range</th><th>Canonical</th>
            </tr>
          </thead>
          <tbody>
            {data.versions.map((version) => (
              <tr key={`${version.dataset}/${version.data_version}`}>
                <td>{String(version.dataset)}</td>
                <td className="mono">{String(version.data_version)}</td>
                <td>{String(version.symbol_count)}</td>
                <td>{String(version.rows)}</td>
                <td className="mono">{String(version.first_session)} → {String(version.last_session)}</td>
                <td className="mono">{shortHash(String(version.canonical_sha256), 12)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data.errors && data.errors.length > 0 ? (
          <div style={{ marginTop: 12 }}>
            <h3>Manifest errors</h3>
            <ul>
              {data.errors.map((error) => <li key={error} className="mono">{error}</li>)}
            </ul>
          </div>
        ) : null}
      </div>
    </div>
  );
}

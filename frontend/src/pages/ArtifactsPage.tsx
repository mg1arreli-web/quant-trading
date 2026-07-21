import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../api";
import { ErrorBox, Loading, PageHeader } from "../components/ui";
import { shortHash } from "../format";

export function ArtifactsPage() {
  const query = useQuery({
    queryKey: ["artifacts"],
    queryFn: () => apiGet<Record<string, unknown[]>>("/api/artifacts"),
  });
  if (query.isLoading) return <Loading />;
  if (query.error) return <ErrorBox error={query.error as Error} />;
  const data = query.data!;

  return (
    <div className="stack">
      <PageHeader title="Artifacts & docs" subtitle="Research JSON hashes, strategy docs, and agent-loop evidence files." />
      <div className="card">
        <h3>Research artifacts</h3>
        <table className="data">
          <thead><tr><th>Name</th><th>Bytes</th><th>SHA-256</th><th>Path</th></tr></thead>
          <tbody>
            {(data.research_artifacts as Array<Record<string, unknown>>).map((item) => (
              <tr key={String(item.name)}>
                <td>{String(item.name)}</td>
                <td>{String(item.bytes)}</td>
                <td className="mono">{shortHash(String(item.sha256), 16)}</td>
                <td className="mono">{String(item.path)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <h3>Strategy docs</h3>
        <table className="data">
          <thead><tr><th>Name</th><th>Bytes</th><th>Path</th></tr></thead>
          <tbody>
            {(data.strategy_docs as Array<Record<string, unknown>>).map((item) => (
              <tr key={String(item.name)}>
                <td>{String(item.name)}</td>
                <td>{String(item.bytes)}</td>
                <td className="mono">{String(item.path)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <h3>Agent-loop evidence</h3>
        <table className="data">
          <thead><tr><th>Name</th><th>Events</th><th>Last summary</th></tr></thead>
          <tbody>
            {(data.agent_loop_evidence as Array<Record<string, unknown>>).map((item) => (
              <tr key={String(item.name)}>
                <td className="mono">{String(item.name)}</td>
                <td>{String(item.event_count)}</td>
                <td>{String(item.last_summary ?? "—")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

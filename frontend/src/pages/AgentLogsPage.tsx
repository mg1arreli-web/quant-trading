import { FormEvent, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "../api";
import type { AgentEvent, AgentSession } from "../types";
import { Badge, ErrorBox, JsonBlock, Loading, PageHeader } from "../components/ui";

type SessionsResponse = { count: number; sessions: AgentSession[] };
type SessionDetail = { session: AgentSession; events: AgentEvent[] };
type LoopEvidence = { count: number; items: Array<Record<string, unknown>> };

export function AgentLogsPage() {
  const queryClient = useQueryClient();
  const sessionsQuery = useQuery({
    queryKey: ["agent-sessions"],
    queryFn: () => apiGet<SessionsResponse>("/api/agent/sessions"),
    refetchInterval: 10_000,
  });
  const loopQuery = useQuery({
    queryKey: ["agent-loop"],
    queryFn: () => apiGet<LoopEvidence>("/api/agent/loop-evidence"),
  });
  const [selectedId, setSelectedId] = useState<string>("");
  const [title, setTitle] = useState("Codex research session");
  const [summary, setSummary] = useState("");
  const [eventType, setEventType] = useState("note");
  const [role, setRole] = useState("assistant");

  const detailQuery = useQuery({
    queryKey: ["agent-session", selectedId],
    queryFn: () => apiGet<SessionDetail>(`/api/agent/sessions/${selectedId}`),
    enabled: Boolean(selectedId),
    refetchInterval: 5_000,
  });

  const openMutation = useMutation({
    mutationFn: () => apiPost<AgentSession>("/api/agent/sessions", { title, source: "codex", metadata: { surface: "web" } }),
    onSuccess: (session) => {
      setSelectedId(session.session_id);
      queryClient.invalidateQueries({ queryKey: ["agent-sessions"] });
    },
  });

  const appendMutation = useMutation({
    mutationFn: () =>
      apiPost(`/api/agent/sessions/${selectedId}/events`, {
        role,
        event_type: eventType,
        summary,
        detail: { source: "web-ui" },
        artifact_paths: [],
      }),
    onSuccess: () => {
      setSummary("");
      queryClient.invalidateQueries({ queryKey: ["agent-session", selectedId] });
      queryClient.invalidateQueries({ queryKey: ["agent-sessions"] });
    },
  });

  const closeMutation = useMutation({
    mutationFn: () => apiPost(`/api/agent/sessions/${selectedId}/close`, { status: "completed" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agent-session", selectedId] });
      queryClient.invalidateQueries({ queryKey: ["agent-sessions"] });
    },
  });

  const sessions = sessionsQuery.data?.sessions ?? [];
  const active = useMemo(
    () => sessions.find((session) => session.session_id === selectedId) ?? detailQuery.data?.session,
    [sessions, selectedId, detailQuery.data],
  );

  function onAppend(event: FormEvent) {
    event.preventDefault();
    if (!selectedId || !summary.trim()) return;
    appendMutation.mutate();
  }

  return (
    <div className="stack">
      <PageHeader
        title="Agent / Codex logs"
        subtitle="Local append-only conversation and tool activity for the LLM-driven research loop."
      />

      <div className="grid two">
        <div className="card">
          <h3>Open session</h3>
          <div className="stack">
            <label>
              Title
              <input value={title} onChange={(event) => setTitle(event.target.value)} />
            </label>
            <button className="primary" onClick={() => openMutation.mutate()} disabled={openMutation.isPending}>
              Open Codex session
            </button>
            {openMutation.error ? <ErrorBox error={openMutation.error as Error} /> : null}
          </div>
          <h3 style={{ marginTop: 16 }}>Sessions</h3>
          {sessionsQuery.isLoading ? <Loading /> : sessionsQuery.error ? <ErrorBox error={sessionsQuery.error as Error} /> : (
            <table className="data">
              <thead><tr><th>Title</th><th>Source</th><th>Status</th><th>Events</th></tr></thead>
              <tbody>
                {sessions.map((session) => (
                  <tr key={session.session_id} style={{ cursor: "pointer" }} onClick={() => setSelectedId(session.session_id)}>
                    <td>{session.title}</td>
                    <td>{session.source}</td>
                    <td><Badge tone={session.status === "open" ? "ok" : "default"}>{session.status}</Badge></td>
                    <td>{session.event_count ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h3>Session timeline</h3>
          {!selectedId ? <div className="muted">Select or open a session.</div> : detailQuery.isLoading ? <Loading /> : detailQuery.error ? (
            <ErrorBox error={detailQuery.error as Error} />
          ) : (
            <div className="stack">
              <div className="kv">
                <div>id</div><div className="mono">{active?.session_id}</div>
                <div>status</div><div>{active?.status}</div>
                <div>started</div><div className="mono">{active?.started_at}</div>
                <div>ended</div><div className="mono">{active?.ended_at ?? "—"}</div>
              </div>
              <form className="stack" onSubmit={onAppend}>
                <div className="row">
                  <label style={{ flex: 1 }}>
                    Role
                    <select value={role} onChange={(event) => setRole(event.target.value)}>
                      <option value="user">user</option>
                      <option value="assistant">assistant</option>
                      <option value="system">system</option>
                      <option value="tool">tool</option>
                    </select>
                  </label>
                  <label style={{ flex: 1 }}>
                    Event type
                    <input value={eventType} onChange={(event) => setEventType(event.target.value)} />
                  </label>
                </div>
                <label>
                  Summary
                  <input value={summary} onChange={(event) => setSummary(event.target.value)} placeholder="What did Codex/agent do?" />
                </label>
                <div className="row">
                  <button className="primary" type="submit" disabled={appendMutation.isPending || active?.status !== "open"}>
                    Append event
                  </button>
                  <button type="button" onClick={() => closeMutation.mutate()} disabled={closeMutation.isPending || active?.status !== "open"}>
                    Close session
                  </button>
                </div>
              </form>
              <div className="timeline">
                {(detailQuery.data?.events ?? []).map((event) => (
                  <div className="timeline-item" key={event.event_id}>
                    <div className="meta mono">{event.created_at} · {event.role} · {event.event_type}</div>
                    <div>{event.summary}</div>
                    {Object.keys(event.detail).length > 0 ? <JsonBlock value={event.detail} /> : null}
                    {event.artifact_paths.length > 0 ? (
                      <div className="mono muted">{event.artifact_paths.join(", ")}</div>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <h3>Project-loop evidence files (.agent-loop)</h3>
        {loopQuery.isLoading ? <Loading /> : loopQuery.error ? <ErrorBox error={loopQuery.error as Error} /> : (
          <table className="data">
            <thead>
              <tr><th>Name</th><th>Events</th><th>Last summary</th><th>SHA-256</th></tr>
            </thead>
            <tbody>
              {(loopQuery.data?.items ?? []).map((item) => (
                <tr key={String(item.name)}>
                  <td className="mono">{String(item.name)}</td>
                  <td>{String(item.event_count)}</td>
                  <td>{String(item.last_summary ?? "—")}</td>
                  <td className="mono">{String(item.sha256).slice(0, 16)}…</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="muted" style={{ marginTop: 10 }}>
          CLI equivalent: <span className="mono">quant agent-log open --title "..."</span> then
          <span className="mono"> quant agent-log append --session-id ... --event-type note --summary "..."</span>
        </p>
      </div>
    </div>
  );
}

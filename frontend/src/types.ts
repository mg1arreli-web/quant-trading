export type OverviewResponse = {
  settings: Record<string, string | boolean | number>;
  strategy_state: string;
  strategy_error: string | null;
  strategy_summary: {
    strategy_id: string;
    rebalance_cadence: string;
    artifact_sha256: string;
    promotion_assessment: Record<string, unknown>;
    candidate_three_year: Record<string, number | string> | null;
    spec: Record<string, unknown>;
  } | null;
  evidence: {
    ledger_state: string;
    ledger_path: string;
    counts: Record<string, number>;
    recent_run_attempts: Array<Record<string, unknown>>;
    recent_plans: Array<Record<string, unknown>>;
  };
  recent_agent_sessions: AgentSession[];
  research_artifacts: Array<{ name: string; path: string; bytes: number; sha256: string }>;
  strategy_docs: Array<{ name: string; path: string; bytes: number }>;
};

export type StrategyV21Response = {
  artifact_path: string;
  artifact_sha256: string;
  strategy_id: string;
  rebalance_cadence: string;
  promotion_assessment: Record<string, unknown>;
  cadence_sensitivity: Record<string, unknown>;
  historical_uncertainty: Record<string, Record<string, unknown>>;
  regime_decomposition: Record<string, unknown>;
  catalog: Record<string, unknown>;
  cost_model: Record<string, unknown>;
  hashes: Record<string, string | null>;
  strategy_names: string[];
  candidate_three_year: Record<string, number | string> | null;
  strategies: Record<string, StrategyPath>;
  spec: Record<string, unknown>;
};

export type StrategyPath = {
  strategy_fingerprint?: string;
  decision_diagnostics?: Record<string, number | boolean>;
  reporting_horizons?: Record<string, Record<string, number | string | Record<string, number>>>;
  diagnostic_intervals?: Record<string, Record<string, number | string>>;
};

export type AgentSession = {
  session_id: string;
  title: string;
  source: string;
  status: string;
  started_at: string;
  ended_at: string | null;
  metadata: Record<string, unknown>;
  event_count?: number;
};

export type AgentEvent = {
  event_id: string;
  session_id: string;
  created_at: string;
  role: string;
  event_type: string;
  summary: string;
  detail: Record<string, unknown>;
  artifact_paths: string[];
};

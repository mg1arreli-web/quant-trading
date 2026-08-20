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
  strategy_v3_state: string;
  strategy_v3_error: string | null;
  strategy_v3_summary: {
    strategy_id: string;
    research_status: string;
    artifact_sha256: string;
    candidate: StrategyV31Metric | null;
    selection: {
      latest: SelectionSnapshot;
      hard_cap_breaches: number;
      shortfall_decisions: number;
    };
    update_readiness: {
      status: string;
      next_gate: string | null;
      gates: UpdateGate[];
    };
    synthetic_put: { enabled: boolean };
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

export type StrategyV31Metric = {
  label: string;
  role: "candidate" | "benchmark" | "scenario_control";
  sessions: number;
  net_return: number;
  cagr: number;
  sharpe: number;
  sortino: number;
  max_drawdown: number;
  qqq_correlation: number;
  qqq_beta: number;
  information_ratio_vs_qqq: number;
  turnover: number;
  transaction_costs: number;
};

export type UpdateGate = {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
};

export type SelectionSnapshot = {
  decision_session: string;
  execution_session: string;
  decision_cutoff: string;
  effective_regime: string;
  candidate_count: number;
  eligible_count: number;
  selected_count: number;
  selection_shortfall: boolean;
  eligible_core_symbols: string[];
  selected_core_symbols: string[];
  transition_core_symbols: string[];
  target_core_symbols: string[];
  rejected_history: number;
  rejected_price: number;
  rejected_liquidity: number;
  rejected_membership: number;
  membership_uncovered: number;
  membership_mode: string;
  availability_mode: string;
  gross: number;
  gross_limit: number;
  turnover: number;
  turnover_limit: number;
  target_delta_turnover: number;
  target_delta_limit: number;
  forced_derisk_turnover: number;
};

export type StrategyV31Response = {
  artifact_path: string;
  artifact_sha256: string;
  schema_version: number;
  generated_at_utc: string;
  strategy_id: string;
  research_status: string;
  fingerprint: string;
  catalog: string;
  catalog_sha256: string;
  universe_sha256: string;
  synthetic_put: {
    enabled: boolean;
    constructed_in_default_path: boolean;
    promotion_eligible: boolean;
    limitation: string;
  };
  universe: {
    policy: string;
    candidate_symbols: string[];
    candidate_count: number;
    membership_mode: string;
    membership_sha256: string | null;
    survivorship_bias_removed: boolean;
    selection_rules: Record<string, number>;
  };
  selection: {
    latest: SelectionSnapshot;
    recent: SelectionSnapshot[];
    shortfall_decisions: number;
    hard_cap_breaches: number;
  };
  update_readiness: {
    status: string;
    next_gate: string | null;
    all_gates_passed: boolean;
    auto_promote: boolean;
    historical_result_eligible_for_promotion: boolean;
    gates: UpdateGate[];
  };
  audit: {
    decision: string;
    fixed_findings: string[];
    open_limits: string[];
  };
  spec: {
    top_n: number;
    buffer_keep: number;
    max_single_name: number;
    turnover_cap: number;
    rebalance_weekdays: number[];
    monthly_cadence: boolean;
    regime_budgets: Record<string, [number, number, number, number]>;
  };
  metrics: StrategyV31Metric[];
  sleeve_attribution: Record<string, number | null>;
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

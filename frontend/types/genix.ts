export type PipelineStatus = "pending" | "running" | "completed" | "failed" | "cancelled";
export type StageStatus = "pending" | "running" | "completed" | "failed" | "skipped" | "cancelled";
export type ValidationStatus = "pending" | "passed" | "failed" | "environment_unavailable";
export type NoveltyVerdict =
  | "accepted"
  | "rejected_existing"
  | "rejected_bugfix"
  | "rejected_duplicate"
  | "rejected_untestable"
  | "pending";

export interface StageState {
  stage: string;
  order_index: number;
  status: StageStatus;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  attempts: number;
  message: string | null;
  error: string | null;
  artifacts: Record<string, unknown>;
}

export interface PipelineRunSummary {
  run_id: string;
  repository_id: string;
  repository_name: string;
  requested_ref: string;
  resolved_commit: string | null;
  num_tasks: number;
  provider: string;
  model: string;
  status: PipelineStatus;
  current_stage: string | null;
  progress_percent: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  error: string | null;
  tasks_generated: number;
  tasks_validated: number;
}

export interface PipelineRunDetail extends PipelineRunSummary {
  stages: StageState[];
  config_snapshot: Record<string, unknown>;
  baseline_passed: boolean | null;
  baseline_test_output: string | null;
}

export interface PipelineCreateRequest {
  repository_id: string;
  commit_ref?: string;
  num_tasks: number;
  provider?: string;
  model?: string;
  run_harbor_validation?: boolean;
  run_mutation_testing?: boolean;
}

export interface RepositoryListItem {
  id: string;
  name: string;
  display_name: string;
  url: string;
  language: string;
  license: string;
  description: string;
  default_ref: string;
  recommended_refs: string[];
  package_manager: string;
  install_command: string;
  test_framework: string;
  test_command: string;
  cached_commit: string | null;
  has_analysis: boolean;
}

export interface CommitResolution {
  repository_id: string;
  requested_ref: string;
  resolved_commit: string;
  is_tag: boolean;
  tag_name: string | null;
  commit_date: string | null;
  commit_message: string | null;
}

export interface FunctionInfo {
  name: string;
  qualname: string;
  file_path: string;
  line_start: number;
  line_end: number;
  args: string[];
  returns: string | null;
  docstring: string | null;
  is_async: boolean;
  is_public: boolean;
  decorators: string[];
}

export interface ClassInfo {
  name: string;
  file_path: string;
  line_start: number;
  line_end: number;
  bases: string[];
  docstring: string | null;
  methods: FunctionInfo[];
  is_public: boolean;
}

export interface ModuleInfo {
  module_name: string;
  file_path: string;
  line_count: number;
  docstring: string | null;
  imports: string[];
  classes: ClassInfo[];
  functions: FunctionInfo[];
  public_exports: string[];
}

export interface DependencyEdge {
  source: string;
  target: string;
  import_type: string;
}

export interface SourceInventoryItem {
  path: string;
  kind: string;
  language: string;
  size_bytes: number;
  line_count: number;
  symbols_count: number;
}

export interface RepositoryAnalysis {
  repository_id: string;
  repository_name: string;
  commit_hash: string;
  language: string;
  total_files: number;
  source_file_count: number;
  test_file_count: number;
  total_lines: number;
  public_apis: string[];
  architectural_patterns: string[];
  directory_tree: string[];
  modules: ModuleInfo[];
  dependencies: DependencyEdge[];
  source_inventory: SourceInventoryItem[];
  architecture_summary: string;
  analyzed_at: string;
}

export interface FeatureProposal {
  feature_id: string;
  feature_name: string;
  category: string;
  problem_statement: string;
  user_motivation: string;
  expected_behaviour: string;
  functional_requirements: string[];
  relevant_modules: string[];
  potential_api_changes: string[];
  edge_cases: string[];
  acceptance_criteria: string[];
  estimated_complexity: string;
}

export interface NoveltyAssessment {
  feature_id: string;
  verdict: NoveltyVerdict;
  is_novel: boolean;
  similarity_score: number;
  matched_symbols: string[];
  matched_files: string[];
  reasoning: string;
  is_bug_fix: boolean;
  has_testable_criteria: boolean;
}

export interface FeatureRecord {
  feature_id: string;
  run_id: string;
  repository_id: string;
  proposal: FeatureProposal;
  novelty: NoveltyAssessment;
  selected_for_task: boolean;
  created_at: string;
}

export interface TaskSpecification {
  task_id: string;
  feature_id: string;
  title: string;
  category: string;
  complexity: string;
  description: string;
  context: string;
  feature_requirements: string[];
  expected_behaviour: string;
  acceptance_criteria: string[];
  edge_cases: string[];
  constraints: string[];
  technical_context: string;
  relevant_modules: string[];
  instruction_markdown: string;
}

export interface HarborRunOutcome {
  mode: "nop" | "oracle";
  status: ValidationStatus;
  reward: number | null;
  exit_code: number | null;
  tests_total: number;
  tests_passed: number;
  tests_failed: number;
  duration_seconds: number;
  stdout: string;
  stderr: string;
  failure_details: string | null;
  job_dir: string | null;
  command: string | null;
}

export interface TaskValidationSummary {
  task_id: string;
  run_id: string;
  docker_build_status: ValidationStatus;
  patch_apply_status: ValidationStatus;
  nop_outcome: HarborRunOutcome | null;
  oracle_outcome: HarborRunOutcome | null;
  feature_tests_passed_on_oracle: boolean;
  feature_tests_failed_on_nop: boolean;
  regression_tests_passed: boolean;
  overall_valid: boolean;
  validated_at: string | null;
}

export interface MutationAttempt {
  mutation_id: string;
  target_file: string;
  mutation_type: string;
  description: string;
  detected: boolean;
  test_output_excerpt: string;
}

export interface MutationReport {
  task_id: string;
  run_id: string;
  total_mutations: number;
  mutations_detected: number;
  mutations_survived: number;
  mutation_score: number;
  test_effectiveness: string;
  attempts: MutationAttempt[];
}

export interface TaskQualityChecklist {
  task_id: string;
  is_new_feature: boolean;
  uses_same_base_commit: boolean;
  original_baseline_passed: boolean;
  novelty_verified: boolean;
  clear_testable_requirements: boolean;
  feature_tests_fail_on_baseline: boolean;
  feature_tests_pass_on_solution: boolean;
  regression_tests_pass: boolean;
  patch_applies_cleanly: boolean;
  docker_builds: boolean;
  harbor_nop_zero: boolean;
  harbor_oracle_one: boolean;
  all_passed: boolean;
}

export interface TaskRecord {
  task_id: string;
  run_id: string;
  repository_id: string;
  feature_id: string;
  base_commit: string;
  status: string;
  diversity_score: number;
  specification: TaskSpecification;
  package_dir: string | null;
  validation: TaskValidationSummary | null;
  mutation: MutationReport | null;
  quality: TaskQualityChecklist | null;
  created_at: string;
}

export interface ExecutionLogEntry {
  id: number | null;
  run_id: string;
  stage: string | null;
  agent: string | null;
  level: string;
  message: string;
  metadata: Record<string, unknown>;
  timestamp: string;
}

export interface DiversityReport {
  overall_diversity_score: number;
  approved: boolean;
  per_task_scores: Record<string, number>;
  pairwise_comparisons: {
    task_a: string;
    task_b: string;
    similarity: number;
    shared_modules: string[];
    notes: string;
  }[];
  rejected_task_ids: string[];
  summary: string;
}

export interface PipelineReport {
  run_id: string;
  generated_at: string;
  repository_id: string;
  repository_name: string;
  base_commit: string;
  requested_ref: string;
  status: PipelineStatus;
  baseline_verified: boolean;
  feature_proposals_count: number;
  accepted_features_count: number;
  rejected_features_count: number;
  diversity_report: DiversityReport | null;
  tasks: TaskRecord[];
  overall_quality_assessment: string;
  validated_tasks_count: number;
  average_mutation_score: number;
}

export interface OverviewStats {
  total_runs: number;
  completed_runs: number;
  failed_runs: number;
  running_runs: number;
  tasks_generated: number;
  tasks_validated: number;
  oracle_successes: number;
  validation_failures: number;
  average_generation_seconds: number;
  pipeline_success_rate: number;
  repository_distribution: Record<string, number>;
  recent_runs: PipelineRunSummary[];
  recent_errors: ExecutionLogEntry[];
}

export interface ProviderStatusInfo {
  provider_id: string;
  display_name: string;
  base_url: string;
  api_key_env: string;
  api_key_configured: boolean;
  default_model: string;
  available_models: string[];
}

export interface AgentRoleConfigOut {
  role: string;
  description: string;
  provider: string;
  model: string;
  temperature: number;
  max_tokens: number;
}

export interface SystemSettingsInfo {
  providers: ProviderStatusInfo[];
  agent_roles: AgentRoleConfigOut[];
  docker_available: boolean;
  docker_status_message: string;
  harbor_available: boolean;
  harbor_version: string | null;
  git_available: boolean;
  workspace_dir: string;
}

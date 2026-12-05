"""Core Pydantic schemas for GENIX."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PipelineStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class StageName(str, Enum):
    REPOSITORY_SELECTION = "repository_selection"
    COMMIT_RESOLUTION = "commit_resolution"
    REPOSITORY_CLONING = "repository_cloning"
    BASELINE_VERIFICATION = "baseline_verification"
    REPOSITORY_ANALYSIS = "repository_analysis"
    FEATURE_DISCOVERY = "feature_discovery"
    NOVELTY_CHECKING = "novelty_checking"
    TASK_GENERATION = "task_generation"
    DIVERSITY_CHECKING = "diversity_checking"
    TEST_GENERATION = "test_generation"
    REFERENCE_IMPLEMENTATION = "reference_implementation"
    BASELINE_VALIDATION = "baseline_validation"
    ORACLE_VALIDATION = "oracle_validation"
    MUTATION_TESTING = "mutation_testing"
    HARBOR_PACKAGING = "harbor_packaging"
    FINAL_REPORT_GENERATION = "final_report_generation"


PIPELINE_STAGE_ORDER: List[StageName] = [
    StageName.REPOSITORY_SELECTION,
    StageName.COMMIT_RESOLUTION,
    StageName.REPOSITORY_CLONING,
    StageName.BASELINE_VERIFICATION,
    StageName.REPOSITORY_ANALYSIS,
    StageName.FEATURE_DISCOVERY,
    StageName.NOVELTY_CHECKING,
    StageName.TASK_GENERATION,
    StageName.DIVERSITY_CHECKING,
    StageName.TEST_GENERATION,
    StageName.REFERENCE_IMPLEMENTATION,
    StageName.BASELINE_VALIDATION,
    StageName.ORACLE_VALIDATION,
    StageName.MUTATION_TESTING,
    StageName.HARBOR_PACKAGING,
    StageName.FINAL_REPORT_GENERATION,
]


class NoveltyVerdict(str, Enum):
    ACCEPTED = "accepted"
    REJECTED_EXISTING = "rejected_existing"
    REJECTED_BUGFIX = "rejected_bugfix"
    REJECTED_DUPLICATE = "rejected_duplicate"
    REJECTED_UNTESTABLE = "rejected_untestable"
    PENDING = "pending"


class TaskStatus(str, Enum):
    DRAFT = "draft"
    DIVERSITY_APPROVED = "diversity_approved"
    TESTS_GENERATED = "tests_generated"
    IMPLEMENTED = "implemented"
    VALIDATED = "validated"
    PACKAGED = "packaged"
    FAILED = "failed"


class ValidationMode(str, Enum):
    NOP = "nop"
    ORACLE = "oracle"


class ValidationStatus(str, Enum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"
    ENVIRONMENT_UNAVAILABLE = "environment_unavailable"


class PipelineCreateRequest(BaseModel):
    repository_id: str = Field(default="click", description="Supported repository ID: click, zod, or jsoncpp")
    commit_ref: Optional[str] = Field(default=None, description="Release tag, branch, or 40-char commit hash")
    num_tasks: int = Field(default=5, ge=1, le=10)
    provider: Optional[str] = Field(default=None, description="Model provider override")
    model: Optional[str] = Field(default=None, description="Model name override")
    run_harbor_validation: bool = Field(default=True)
    run_mutation_testing: bool = Field(default=True)


class StageState(BaseModel):
    stage: StageName
    order_index: int
    status: StageStatus = StageStatus.PENDING
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    attempts: int = 0
    message: Optional[str] = None
    error: Optional[str] = None
    artifacts: Dict[str, Any] = Field(default_factory=dict)


class PipelineRunSummary(BaseModel):
    run_id: str
    repository_id: str
    repository_name: str
    requested_ref: str
    resolved_commit: Optional[str] = None
    num_tasks: int
    provider: str
    model: str
    status: PipelineStatus
    current_stage: Optional[StageName] = None
    progress_percent: float = 0.0
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    error: Optional[str] = None
    tasks_generated: int = 0
    tasks_validated: int = 0


class PipelineRunDetail(PipelineRunSummary):
    stages: List[StageState] = Field(default_factory=list)
    config_snapshot: Dict[str, Any] = Field(default_factory=dict)
    baseline_passed: Optional[bool] = None
    baseline_test_output: Optional[str] = None


class PipelineEvent(BaseModel):
    event_type: str
    run_id: str
    stage: Optional[str] = None
    status: Optional[str] = None
    message: str
    progress_percent: Optional[float] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime


class RepositoryListItem(BaseModel):
    id: str
    name: str
    display_name: str
    url: str
    language: str
    license: str
    description: str
    default_ref: str
    recommended_refs: List[str]
    package_manager: str
    install_command: str
    test_framework: str
    test_command: str
    cached_commit: Optional[str] = None
    has_analysis: bool = False


class CommitResolution(BaseModel):
    repository_id: str
    requested_ref: str
    resolved_commit: str
    is_tag: bool = False
    tag_name: Optional[str] = None
    commit_date: Optional[str] = None
    commit_message: Optional[str] = None


class FunctionInfo(BaseModel):
    name: str
    qualname: str
    file_path: str
    line_start: int
    line_end: int
    args: List[str] = Field(default_factory=list)
    returns: Optional[str] = None
    docstring: Optional[str] = None
    is_async: bool = False
    is_public: bool = True
    decorators: List[str] = Field(default_factory=list)


class ClassInfo(BaseModel):
    name: str
    file_path: str
    line_start: int
    line_end: int
    bases: List[str] = Field(default_factory=list)
    docstring: Optional[str] = None
    methods: List[FunctionInfo] = Field(default_factory=list)
    is_public: bool = True


class ModuleInfo(BaseModel):
    module_name: str
    file_path: str
    line_count: int
    docstring: Optional[str] = None
    imports: List[str] = Field(default_factory=list)
    classes: List[ClassInfo] = Field(default_factory=list)
    functions: List[FunctionInfo] = Field(default_factory=list)
    public_exports: List[str] = Field(default_factory=list)


class DependencyEdge(BaseModel):
    source: str
    target: str
    import_type: str = "import"


class SourceInventoryItem(BaseModel):
    path: str
    kind: str  # "source" | "test" | "config" | "doc"
    language: str
    size_bytes: int
    line_count: int
    symbols_count: int = 0


class RepositoryAnalysis(BaseModel):
    repository_id: str
    repository_name: str
    commit_hash: str
    language: str
    total_files: int
    source_file_count: int
    test_file_count: int
    total_lines: int
    public_apis: List[str] = Field(default_factory=list)
    architectural_patterns: List[str] = Field(default_factory=list)
    directory_tree: List[str] = Field(default_factory=list)
    modules: List[ModuleInfo] = Field(default_factory=list)
    dependencies: List[DependencyEdge] = Field(default_factory=list)
    source_inventory: List[SourceInventoryItem] = Field(default_factory=list)
    architecture_summary: str = ""
    analyzed_at: datetime


class FeatureProposal(BaseModel):
    feature_id: str
    feature_name: str
    category: str
    problem_statement: str
    user_motivation: str
    expected_behaviour: str
    functional_requirements: List[str] = Field(default_factory=list)
    relevant_modules: List[str] = Field(default_factory=list)
    potential_api_changes: List[str] = Field(default_factory=list)
    edge_cases: List[str] = Field(default_factory=list)
    acceptance_criteria: List[str] = Field(default_factory=list)
    estimated_complexity: str = "medium"  # low, medium, high


class NoveltyAssessment(BaseModel):
    feature_id: str
    verdict: NoveltyVerdict
    is_novel: bool
    similarity_score: float = Field(ge=0.0, le=1.0)
    matched_symbols: List[str] = Field(default_factory=list)
    matched_files: List[str] = Field(default_factory=list)
    reasoning: str
    is_bug_fix: bool = False
    has_testable_criteria: bool = True


class FeatureRecord(BaseModel):
    feature_id: str
    run_id: str
    repository_id: str
    proposal: FeatureProposal
    novelty: NoveltyAssessment
    selected_for_task: bool = False
    created_at: datetime


class TaskSpecification(BaseModel):
    task_id: str
    feature_id: str
    title: str
    category: str
    complexity: str
    description: str
    context: str
    feature_requirements: List[str] = Field(default_factory=list)
    expected_behaviour: str
    acceptance_criteria: List[str] = Field(default_factory=list)
    edge_cases: List[str] = Field(default_factory=list)
    constraints: List[str] = Field(default_factory=list)
    technical_context: str
    relevant_modules: List[str] = Field(default_factory=list)
    instruction_markdown: str = ""


class DiversityScoreEntry(BaseModel):
    task_a: str
    task_b: str
    similarity: float = Field(ge=0.0, le=1.0)
    shared_modules: List[str] = Field(default_factory=list)
    notes: str = ""


class DiversityReport(BaseModel):
    overall_diversity_score: float = Field(ge=0.0, le=1.0)
    approved: bool
    per_task_scores: Dict[str, float] = Field(default_factory=dict)
    pairwise_comparisons: List[DiversityScoreEntry] = Field(default_factory=list)
    rejected_task_ids: List[str] = Field(default_factory=list)
    summary: str = ""


class TestSuiteArtifacts(BaseModel):
    task_id: str
    test_file_path: str
    test_code: str
    fail_to_pass: List[str] = Field(default_factory=list)
    pass_to_pass: List[str] = Field(default_factory=list)
    test_sh: str
    independent_verified: bool = False
    baseline_failed_as_expected: bool = False
    baseline_output: str = ""


class RepairAttemptRecord(BaseModel):
    attempt: int
    succeeded: bool
    feature_tests_passed: int = 0
    feature_tests_total: int = 0
    regression_passed: bool = False
    error_summary: str = ""
    patch_size_bytes: int = 0


class ImplementationResult(BaseModel):
    task_id: str
    patch_content: str
    modified_files: List[str] = Field(default_factory=list)
    patch_applies_cleanly: bool = False
    feature_tests_passed: bool = False
    regression_tests_passed: bool = False
    repair_attempts: List[RepairAttemptRecord] = Field(default_factory=list)
    test_output: str = ""


class HarborRunOutcome(BaseModel):
    mode: ValidationMode
    status: ValidationStatus
    reward: Optional[float] = None
    exit_code: Optional[int] = None
    tests_total: int = 0
    tests_passed: int = 0
    tests_failed: int = 0
    duration_seconds: float = 0.0
    stdout: str = ""
    stderr: str = ""
    failure_details: Optional[str] = None
    job_dir: Optional[str] = None
    command: Optional[str] = None


class TaskValidationSummary(BaseModel):
    task_id: str
    run_id: str
    docker_build_status: ValidationStatus = ValidationStatus.PENDING
    patch_apply_status: ValidationStatus = ValidationStatus.PENDING
    nop_outcome: Optional[HarborRunOutcome] = None
    oracle_outcome: Optional[HarborRunOutcome] = None
    feature_tests_passed_on_oracle: bool = False
    feature_tests_failed_on_nop: bool = False
    regression_tests_passed: bool = False
    overall_valid: bool = False
    validated_at: Optional[datetime] = None


class MutationAttempt(BaseModel):
    mutation_id: str
    target_file: str
    mutation_type: str
    description: str
    detected: bool
    test_output_excerpt: str = ""


class MutationReport(BaseModel):
    task_id: str
    run_id: str
    total_mutations: int = 0
    mutations_detected: int = 0
    mutations_survived: int = 0
    mutation_score: float = 0.0
    test_effectiveness: str = "untested"
    attempts: List[MutationAttempt] = Field(default_factory=list)


class TaskQualityChecklist(BaseModel):
    task_id: str
    is_new_feature: bool = False
    uses_same_base_commit: bool = False
    original_baseline_passed: bool = False
    novelty_verified: bool = False
    clear_testable_requirements: bool = False
    feature_tests_fail_on_baseline: bool = False
    feature_tests_pass_on_solution: bool = False
    regression_tests_pass: bool = False
    patch_applies_cleanly: bool = False
    docker_builds: bool = False
    harbor_nop_zero: bool = False
    harbor_oracle_one: bool = False
    all_passed: bool = False


class TaskRecord(BaseModel):
    task_id: str
    run_id: str
    repository_id: str
    feature_id: str
    base_commit: str
    status: TaskStatus
    diversity_score: float = 0.0
    specification: TaskSpecification
    package_dir: Optional[str] = None
    validation: Optional[TaskValidationSummary] = None
    mutation: Optional[MutationReport] = None
    quality: Optional[TaskQualityChecklist] = None
    created_at: datetime


class ExecutionLogEntry(BaseModel):
    id: Optional[int] = None
    run_id: str
    stage: Optional[str] = None
    agent: Optional[str] = None
    level: str = "INFO"
    message: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime


class PipelineReport(BaseModel):
    run_id: str
    generated_at: datetime
    repository_id: str
    repository_name: str
    base_commit: str
    requested_ref: str
    status: PipelineStatus
    baseline_verified: bool
    feature_proposals_count: int
    accepted_features_count: int
    rejected_features_count: int
    diversity_report: Optional[DiversityReport] = None
    tasks: List[TaskRecord] = Field(default_factory=list)
    overall_quality_assessment: str
    validated_tasks_count: int
    average_mutation_score: float


class OverviewStats(BaseModel):
    total_runs: int
    completed_runs: int
    failed_runs: int
    running_runs: int
    tasks_generated: int
    tasks_validated: int
    oracle_successes: int
    validation_failures: int
    average_generation_seconds: float
    pipeline_success_rate: float
    repository_distribution: Dict[str, int] = Field(default_factory=dict)
    recent_runs: List[PipelineRunSummary] = Field(default_factory=list)
    recent_errors: List[ExecutionLogEntry] = Field(default_factory=list)


class ProviderStatusInfo(BaseModel):
    provider_id: str
    display_name: str
    base_url: str
    api_key_env: str
    api_key_configured: bool
    default_model: str
    available_models: List[str] = Field(default_factory=list)


class AgentRoleConfigOut(BaseModel):
    role: str
    description: str
    provider: str
    model: str
    temperature: float
    max_tokens: int


class SystemSettingsInfo(BaseModel):
    providers: List[ProviderStatusInfo]
    agent_roles: List[AgentRoleConfigOut]
    docker_available: bool
    docker_status_message: str
    harbor_available: bool
    harbor_version: Optional[str] = None
    git_available: bool
    workspace_dir: str

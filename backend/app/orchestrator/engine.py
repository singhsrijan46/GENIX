"""Central 16-stage pipeline orchestrator with persistence, cancellation, and resume."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.config import RepositorySpec, get_settings, load_repositories_config
from app.database.repository import StateStore, get_store
from app.features.discovery import FeatureDiscoveryAgent
from app.features.novelty import NoveltyVerificationAgent
from app.harbor.packager import HarborPackagingAgent
from app.implementation.engineer import ImplementationAgent
from app.intelligence.scout import RepositoryScoutAgent
from app.mutation.tester import MutationTestingAgent
from app.repository.adapters import get_repository_adapter
from app.repository.git_manager import GitManager
from app.schemas.models import (
    PIPELINE_STAGE_ORDER,
    DiversityReport,
    FeatureProposal,
    FeatureRecord,
    HarborRunOutcome,
    ImplementationResult,
    MutationReport,
    NoveltyAssessment,
    PipelineCreateRequest,
    PipelineReport,
    PipelineRunDetail,
    PipelineStatus,
    RepositoryAnalysis,
    StageName,
    StageStatus,
    TaskRecord,
    TaskSpecification,
    TaskStatus,
    TaskValidationSummary,
    TestSuiteArtifacts,
    ValidationStatus,
)
from app.security import redact_secrets, validate_identifier
from app.services.events import EventBroadcaster, get_broadcaster
from app.services.llm_client import LLMConfigurationError, ModelRouter
from app.task_generation.architect import TaskArchitectAgent
from app.task_generation.diversity import DiversityValidationAgent
from app.validation.validator import ValidationAgent


class PipelineCancelledError(Exception):
    """Raised when a pipeline run is cancelled by the user."""


class PipelineOrchestrator:
    """Coordinates all 10 GENIX agents across the 16-stage lifecycle."""

    def __init__(
        self,
        store: Optional[StateStore] = None,
        broadcaster: Optional[EventBroadcaster] = None,
    ) -> None:
        self.settings = get_settings()
        self.store = store or get_store()
        self.broadcaster = broadcaster or get_broadcaster()
        self.git_manager = GitManager(self.settings.genix_workspace_dir)
        self._active_tasks: Dict[str, asyncio.Task[None]] = {}
        self._cancelled_runs: Set[str] = set()

    def _run_dir(self, run_id: str) -> Path:
        validate_identifier(run_id, "run_id")
        d = self.settings.runs_dir / run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _tasks_out_dir(self, run_id: str) -> Path:
        validate_identifier(run_id, "run_id")
        d = self.settings.generated_tasks_dir / run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    async def _log(
        self,
        run_id: str,
        message: str,
        *,
        stage: Optional[StageName] = None,
        agent: Optional[str] = None,
        level: str = "INFO",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        stage_val = stage.value if stage else None
        entry = self.store.append_log(
            run_id,
            message,
            stage=stage_val,
            agent=agent,
            level=level,
            metadata=metadata,
        )
        log_file = self._run_dir(run_id) / "logs.jsonl"
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")

        await self.broadcaster.publish(
            event_type="log",
            run_id=run_id,
            stage=stage_val,
            status=level,
            message=entry.message,
            payload={"agent": agent, "level": level, "metadata": metadata or {}},
        )

    def _check_cancelled(self, run_id: str) -> None:
        if run_id in self._cancelled_runs:
            raise PipelineCancelledError(f"Pipeline run {run_id} was cancelled.")

    def create_run(self, req: PipelineCreateRequest) -> PipelineRunDetail:
        repos = load_repositories_config(self.settings.genix_config_dir)
        if req.repository_id not in repos:
            raise ValueError(
                f"Unsupported repository '{req.repository_id}'. Supported: {', '.join(repos.keys())}"
            )
        spec = repos[req.repository_id]
        run_id = f"run-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        requested_ref = req.commit_ref or spec.default_ref
        provider = req.provider or self.settings.genix_default_provider
        model = req.model or self.settings.genix_default_model

        run = self.store.create_pipeline_run(
            run_id=run_id,
            repository_id=spec.id,
            repository_name=spec.name,
            requested_ref=requested_ref,
            num_tasks=req.num_tasks,
            provider=provider,
            model=model,
            config_snapshot=req.model_dump(),
        )
        return run

    def start_background(self, run_id: str) -> None:
        if run_id in self._active_tasks and not self._active_tasks[run_id].done():
            return
        self._cancelled_runs.discard(run_id)
        task = asyncio.create_task(self.execute_run(run_id))
        self._active_tasks[run_id] = task

    async def cancel_run(self, run_id: str) -> Optional[PipelineRunDetail]:
        self._cancelled_runs.add(run_id)
        active = self._active_tasks.get(run_id)
        if active and not active.done():
            active.cancel()
        run = self.store.update_pipeline_run(
            run_id,
            status=PipelineStatus.CANCELLED,
            finished_at=datetime.now(timezone.utc),
            error="Cancelled by user",
        )
        await self._log(run_id, "Pipeline cancellation requested.", level="WARNING")
        await self.broadcaster.publish(
            event_type="pipeline_status",
            run_id=run_id,
            status=PipelineStatus.CANCELLED.value,
            message="Pipeline cancelled",
        )
        return run

    async def execute_run(self, run_id: str, *, resume: bool = False) -> PipelineRunDetail:
        run = self.store.get_pipeline_run(run_id)
        if not run:
            raise ValueError(f"Unknown run_id: {run_id}")

        repos = load_repositories_config(self.settings.genix_config_dir)
        spec: RepositorySpec = repos[run.repository_id]
        adapter = get_repository_adapter(spec.id)
        cfg = PipelineCreateRequest(**(run.config_snapshot or {"repository_id": spec.id}))
        provider_override = cfg.provider
        model_override = cfg.model
        router = ModelRouter(provider_override=provider_override, model_override=model_override)

        run_dir = self._run_dir(run_id)
        baseline_dir = run_dir / "baseline_repo"
        analysis_dir = run_dir / "analysis"
        tasks_out_dir = self._tasks_out_dir(run_id)

        run_start = time.monotonic()
        self.store.update_pipeline_run(
            run_id,
            status=PipelineStatus.RUNNING,
            started_at=run.started_at or datetime.now(timezone.utc),
            error=None,
        )
        await self._log(
            run_id,
            f"{'Resuming' if resume else 'Starting'} GENIX pipeline for {spec.name} ({run.requested_ref})",
            agent="Orchestrator",
        )

        # Shared state across stages (restorable on resume)
        resolved_commit: str = run.resolved_commit or ""
        baseline_passed: bool = bool(run.baseline_passed)
        analysis: Optional[RepositoryAnalysis] = None
        if (analysis_dir / "repository_analysis.json").exists():
            try:
                analysis = RepositoryAnalysis.model_validate_json(
                    (analysis_dir / "repository_analysis.json").read_text(encoding="utf-8")
                )
            except Exception:
                analysis = None

        completed_stages: Set[StageName] = {
            s.stage for s in run.stages if resume and s.status == StageStatus.COMPLETED
        }

        async def run_stage(stage: StageName, idx: int, fn: Any) -> Any:
            self._check_cancelled(run_id)
            if stage in completed_stages:
                await self._log(
                    run_id,
                    f"Skipping already completed stage: {stage.value}",
                    stage=stage,
                    agent="Orchestrator",
                )
                return None

            stage_start = time.monotonic()
            pct = round((idx / len(PIPELINE_STAGE_ORDER)) * 100.0, 1)
            self.store.update_pipeline_run(
                run_id, current_stage=stage, progress_percent=pct
            )
            self.store.update_stage(
                run_id,
                stage,
                status=StageStatus.RUNNING,
                started_at=datetime.now(timezone.utc),
                attempts=1,
                error=None,
                message=f"Executing {stage.value}",
            )
            await self.broadcaster.publish(
                event_type="stage_update",
                run_id=run_id,
                stage=stage.value,
                status=StageStatus.RUNNING.value,
                progress_percent=pct,
                message=f"Running {stage.value}",
            )
            try:
                result = await fn()
                dur = round(time.monotonic() - stage_start, 2)
                done_pct = round(((idx + 1) / len(PIPELINE_STAGE_ORDER)) * 100.0, 1)
                self.store.update_stage(
                    run_id,
                    stage,
                    status=StageStatus.COMPLETED,
                    finished_at=datetime.now(timezone.utc),
                    duration_seconds=dur,
                    message=f"Completed {stage.value} in {dur}s",
                )
                self.store.update_pipeline_run(run_id, progress_percent=done_pct)
                await self.broadcaster.publish(
                    event_type="stage_update",
                    run_id=run_id,
                    stage=stage.value,
                    status=StageStatus.COMPLETED.value,
                    progress_percent=done_pct,
                    message=f"Completed {stage.value}",
                )
                return result
            except PipelineCancelledError:
                self.store.update_stage(
                    run_id,
                    stage,
                    status=StageStatus.CANCELLED,
                    finished_at=datetime.now(timezone.utc),
                    message="Cancelled",
                )
                raise
            except Exception as exc:
                dur = round(time.monotonic() - stage_start, 2)
                err_msg = redact_secrets(str(exc))
                self.store.update_stage(
                    run_id,
                    stage,
                    status=StageStatus.FAILED,
                    finished_at=datetime.now(timezone.utc),
                    duration_seconds=dur,
                    error=err_msg,
                    message=f"Failed: {err_msg[:200]}",
                )
                await self._log(
                    run_id,
                    f"Stage {stage.value} failed: {err_msg}",
                    stage=stage,
                    agent="Orchestrator",
                    level="ERROR",
                )
                await self.broadcaster.publish(
                    event_type="stage_update",
                    run_id=run_id,
                    stage=stage.value,
                    status=StageStatus.FAILED.value,
                    message=err_msg,
                )
                raise

        try:
            # Stage 1: Repository selection
            async def s1_select() -> None:
                await self._log(
                    run_id,
                    f"Selected repository {spec.name} ({spec.language}, test={spec.test_framework})",
                    stage=StageName.REPOSITORY_SELECTION,
                    agent="Orchestrator",
                )

            await run_stage(StageName.REPOSITORY_SELECTION, 0, s1_select)

            # Stage 2: Commit resolution
            async def s2_commit() -> None:
                nonlocal resolved_commit
                res = await self.git_manager.resolve_commit(spec, run.requested_ref)
                resolved_commit = res.resolved_commit
                self.store.update_pipeline_run(run_id, resolved_commit=resolved_commit)
                self.store.update_stage(
                    run_id,
                    StageName.COMMIT_RESOLUTION,
                    artifacts=res.model_dump(),
                )
                await self._log(
                    run_id,
                    f"Resolved ref '{res.requested_ref}' -> {resolved_commit}",
                    stage=StageName.COMMIT_RESOLUTION,
                    agent="GitManager",
                )

            await run_stage(StageName.COMMIT_RESOLUTION, 1, s2_commit)

            # Stage 3: Repository cloning
            async def s3_clone() -> None:
                await self.git_manager.checkout_clean_copy(
                    spec, resolved_commit, baseline_dir, force_recreate=not resume
                )
                await self._log(
                    run_id,
                    f"Cloned clean checkout at {resolved_commit[:12]} into {baseline_dir}",
                    stage=StageName.REPOSITORY_CLONING,
                    agent="GitManager",
                )

            await run_stage(StageName.REPOSITORY_CLONING, 2, s3_clone)

            # Stage 4: Baseline verification
            async def s4_baseline() -> None:
                nonlocal baseline_passed
                ok, output = await adapter.setup_and_verify_baseline(
                    baseline_dir, timeout=self.settings.genix_test_timeout
                )
                baseline_passed = ok
                self.store.update_pipeline_run(
                    run_id,
                    baseline_passed=ok,
                    baseline_test_output=output[:12000],
                )
                await self._log(
                    run_id,
                    f"Baseline verification {'PASSED' if ok else 'FAILED'}",
                    stage=StageName.BASELINE_VERIFICATION,
                    agent="RepositoryAdapter",
                    level="INFO" if ok else "ERROR",
                )
                if not ok:
                    raise RuntimeError(f"Original repository baseline tests failed:\n{output[:2000]}")

            await run_stage(StageName.BASELINE_VERIFICATION, 3, s4_baseline)

            # Stage 5: Repository analysis (Agent 1)
            async def s5_analysis() -> None:
                nonlocal analysis
                scout = RepositoryScoutAgent(router=router)
                analysis = await scout.run(baseline_dir, spec, resolved_commit, analysis_dir)
                self.store.save_repository_analysis(analysis)
                await self._log(
                    run_id,
                    f"Analyzed {analysis.source_file_count} source files, {analysis.test_file_count} test files, "
                    f"{len(analysis.public_apis)} public APIs",
                    stage=StageName.REPOSITORY_ANALYSIS,
                    agent="RepositoryScoutAgent",
                )

            await run_stage(StageName.REPOSITORY_ANALYSIS, 4, s5_analysis)
            assert analysis is not None

            # Verify LLM configuration before feature discovery
            router.ensure_configured("feature_discovery")

            # Stage 6 & 7: Feature discovery + Novelty checking (Agents 2 & 3)
            # Run discovery and novelty together cleanly across stages 6 and 7
            discovered_proposals: List[FeatureProposal] = []
            existing_feature_records = self.store.list_features(run_id=run_id)

            async def s6_discovery() -> None:
                nonlocal discovered_proposals
                agent = FeatureDiscoveryAgent(router)
                target_batch = max(cfg.num_tasks + 2, 7)
                discovered_proposals = await agent.discover(
                    baseline_dir, spec, analysis, count=target_batch
                )
                await self._log(
                    run_id,
                    f"Discovered {len(discovered_proposals)} candidate feature opportunities",
                    stage=StageName.FEATURE_DISCOVERY,
                    agent="FeatureDiscoveryAgent",
                )

            await run_stage(StageName.FEATURE_DISCOVERY, 5, s6_discovery)

            async def s7_novelty() -> None:
                novelty_agent = NoveltyVerificationAgent(router)
                discovery_agent = FeatureDiscoveryAgent(router)
                accepted_proposals: List[FeatureProposal] = [
                    r.proposal for r in existing_feature_records if r.novelty.is_novel
                ]
                rejected_reasons: List[str] = []
                candidates = list(discovered_proposals)

                for round_idx in range(3):
                    for prop in candidates:
                        self._check_cancelled(run_id)
                        assessment = await novelty_agent.verify(
                            baseline_dir, analysis, prop, accepted_proposals
                        )
                        rec = FeatureRecord(
                            feature_id=prop.feature_id,
                            run_id=run_id,
                            repository_id=spec.id,
                            proposal=prop,
                            novelty=assessment,
                            selected_for_task=False,
                            created_at=datetime.now(timezone.utc),
                        )
                        self.store.save_feature_record(rec)
                        if assessment.is_novel:
                            accepted_proposals.append(prop)
                            await self._log(
                                run_id,
                                f"Novelty ACCEPTED: {prop.feature_name}",
                                stage=StageName.NOVELTY_CHECKING,
                                agent="NoveltyVerificationAgent",
                            )
                        else:
                            rejected_reasons.append(f"{prop.feature_name}: {assessment.reasoning}")
                            await self._log(
                                run_id,
                                f"Novelty REJECTED ({assessment.verdict.value}): {prop.feature_name} - {assessment.reasoning}",
                                stage=StageName.NOVELTY_CHECKING,
                                agent="NoveltyVerificationAgent",
                                level="WARNING",
                            )
                        if len(accepted_proposals) >= cfg.num_tasks:
                            break
                    if len(accepted_proposals) >= cfg.num_tasks:
                        break
                    needed = (cfg.num_tasks - len(accepted_proposals)) + 2
                    await self._log(
                        run_id,
                        f"Regenerating {needed} replacement feature proposals (round {round_idx + 2})",
                        stage=StageName.NOVELTY_CHECKING,
                        agent="FeatureDiscoveryAgent",
                    )
                    candidates = await discovery_agent.discover(
                        baseline_dir,
                        spec,
                        analysis,
                        count=needed,
                        rejected_feedback=rejected_reasons[-6:],
                        existing_feature_names=[p.feature_name for p in accepted_proposals],
                    )

                if len(accepted_proposals) < cfg.num_tasks:
                    raise RuntimeError(
                        f"Only {len(accepted_proposals)}/{cfg.num_tasks} novel features passed novelty verification."
                    )

            await run_stage(StageName.NOVELTY_CHECKING, 6, s7_novelty)

            # Stage 8: Task generation (Agent 4)
            async def s8_tasks() -> None:
                architect = TaskArchitectAgent(router)
                all_features = self.store.list_features(run_id=run_id)
                novel_features = [f for f in all_features if f.novelty.is_novel]
                selected = novel_features[: cfg.num_tasks]
                for idx, feat_rec in enumerate(selected, start=1):
                    self._check_cancelled(run_id)
                    task_id = f"{run_id}-task_{idx:02d}"
                    task_spec = await architect.build_task(
                        task_id, feat_rec.proposal, spec, analysis
                    )
                    feat_rec.selected_for_task = True
                    self.store.save_feature_record(feat_rec)
                    self.store.save_task_record(
                        TaskRecord(
                            task_id=task_id,
                            run_id=run_id,
                            repository_id=spec.id,
                            feature_id=feat_rec.feature_id,
                            base_commit=resolved_commit,
                            status=TaskStatus.DRAFT,
                            diversity_score=0.0,
                            specification=task_spec,
                            created_at=datetime.now(timezone.utc),
                        )
                    )
                    await self._log(
                        run_id,
                        f"Generated task specification {task_id}: {task_spec.title}",
                        stage=StageName.TASK_GENERATION,
                        agent="TaskArchitectAgent",
                    )

            await run_stage(StageName.TASK_GENERATION, 7, s8_tasks)

            # Stage 9: Diversity checking (Agent 5)
            async def s9_diversity() -> None:
                div_agent = DiversityValidationAgent(router)
                architect = TaskArchitectAgent(router)
                tasks_list = self.store.list_tasks(run_id=run_id)
                report = await div_agent.evaluate([t.specification for t in tasks_list])

                # If any task was rejected as non-diverse and we have backup novel features, replace it
                if report.rejected_task_ids:
                    all_novel = [
                        f
                        for f in self.store.list_features(run_id=run_id)
                        if f.novelty.is_novel and not f.selected_for_task
                    ]
                    for bad_id in report.rejected_task_ids:
                        if not all_novel:
                            break
                        replacement = all_novel.pop(0)
                        replacement.selected_for_task = True
                        self.store.save_feature_record(replacement)
                        new_spec = await architect.build_task(
                            bad_id, replacement.proposal, spec, analysis
                        )
                        existing_task = self.store.get_task(bad_id)
                        if existing_task:
                            existing_task.feature_id = replacement.feature_id
                            existing_task.specification = new_spec
                            self.store.save_task_record(existing_task)
                            await self._log(
                                run_id,
                                f"Replaced non-diverse task {bad_id} with '{new_spec.title}'",
                                stage=StageName.DIVERSITY_CHECKING,
                                agent="DiversityValidationAgent",
                            )
                    tasks_list = self.store.list_tasks(run_id=run_id)
                    report = await div_agent.evaluate([t.specification for t in tasks_list])

                self.store.save_diversity_report(run_id, report)
                for t in tasks_list:
                    score = report.per_task_scores.get(t.task_id, report.overall_diversity_score)
                    self.store.save_task_artifacts(
                        t.task_id,
                        diversity_score=score,
                        status=TaskStatus.DIVERSITY_APPROVED if t.task_id not in report.rejected_task_ids else TaskStatus.FAILED,
                    )
                await self._log(
                    run_id,
                    f"Diversity score={report.overall_diversity_score:.2f} (approved={report.approved})",
                    stage=StageName.DIVERSITY_CHECKING,
                    agent="DiversityValidationAgent",
                )

            await run_stage(StageName.DIVERSITY_CHECKING, 8, s9_diversity)

            # Stage 10: Test generation (Agent 6)
            async def s10_tests() -> None:
                test_agent = TestEngineerAgent(router)
                tasks_list = self.store.list_tasks(run_id=run_id)
                for idx, task_rec in enumerate(tasks_list, start=1):
                    self._check_cancelled(run_id)
                    short_dir = tasks_out_dir / f"task_{idx:02d}" / "tests"
                    artifacts = await test_agent.generate_and_verify(
                        task_spec=task_rec.specification,
                        repo_spec=spec,
                        adapter=adapter,
                        analysis=analysis,
                        baseline_repo_dir=baseline_dir,
                        task_output_tests_dir=short_dir,
                    )
                    self.store.save_task_artifacts(
                        task_rec.task_id,
                        tests=artifacts,
                        status=TaskStatus.TESTS_GENERATED,
                    )
                    await self._log(
                        run_id,
                        f"Generated tests for {task_rec.task_id} (baseline_failed={artifacts.baseline_failed_as_expected})",
                        stage=StageName.TEST_GENERATION,
                        agent="TestEngineerAgent",
                    )

            await run_stage(StageName.TEST_GENERATION, 9, s10_tests)

            # Stage 11: Reference implementation & repair (Agent 7)
            async def s11_impl() -> None:
                impl_agent = ImplementationAgent(router, self.git_manager)
                tasks_list = self.store.list_tasks(run_id=run_id)
                for idx, task_rec in enumerate(tasks_list, start=1):
                    self._check_cancelled(run_id)
                    tests = self.store.get_task_tests(task_rec.task_id)
                    if not tests:
                        raise RuntimeError(f"Missing tests for task {task_rec.task_id}")
                    ws_dir = run_dir / "task_workspaces" / f"task_{idx:02d}"
                    sol_dir = tasks_out_dir / f"task_{idx:02d}" / "solution"

                    async def _task_log(msg: str) -> None:
                        await self._log(
                            run_id,
                            msg,
                            stage=StageName.REFERENCE_IMPLEMENTATION,
                            agent="ImplementationAgent",
                        )

                    impl_res = await impl_agent.implement_and_verify(
                        task_spec=task_rec.specification,
                        tests=tests,
                        repo_spec=spec,
                        adapter=adapter,
                        analysis=analysis,
                        base_commit=resolved_commit,
                        task_workspace_dir=ws_dir,
                        solution_output_dir=sol_dir,
                        log_fn=_task_log,
                    )
                    self.store.save_task_artifacts(
                        task_rec.task_id,
                        implementation=impl_res,
                        status=TaskStatus.IMPLEMENTED if (impl_res.feature_tests_passed and impl_res.regression_tests_passed) else TaskStatus.FAILED,
                    )
                    await self._log(
                        run_id,
                        f"Implementation for {task_rec.task_id}: patch_clean={impl_res.patch_applies_cleanly}, "
                        f"feature_pass={impl_res.feature_tests_passed}, regression_pass={impl_res.regression_tests_passed}",
                        stage=StageName.REFERENCE_IMPLEMENTATION,
                        agent="ImplementationAgent",
                        level="INFO" if (impl_res.feature_tests_passed and impl_res.regression_tests_passed) else "WARNING",
                    )

            await run_stage(StageName.REFERENCE_IMPLEMENTATION, 10, s11_impl)

            # Helper: package tasks early if Harbor validation needs the Harbor task directory!
            # Wait: Stage 15 is Harbor packaging in the stage list, while Stages 12 & 13 run Harbor CLI on the packaged dir.
            # So we assemble the Harbor task directory before Stage 12, and finalize/verify packaging in Stage 15!
            def _ensure_packaged_tasks() -> List[Path]:
                packager = HarborPackagingAgent()
                packaged_paths: List[Path] = []
                tasks_list = self.store.list_tasks(run_id=run_id)
                for idx, task_rec in enumerate(tasks_list, start=1):
                    pkg_dir = tasks_out_dir / f"task_{idx:02d}"
                    tests = self.store.get_task_tests(task_rec.task_id)
                    impl = self.store.get_task_implementation(task_rec.task_id)
                    if tests and impl:
                        packager.package_task(
                            package_dir=pkg_dir,
                            task_spec=task_rec.specification,
                            repo_spec=spec,
                            adapter=adapter,
                            base_commit=resolved_commit,
                            tests=tests,
                            implementation=impl,
                        )
                        self.store.save_task_artifacts(task_rec.task_id, package_dir=str(pkg_dir))
                    packaged_paths.append(pkg_dir)
                return packaged_paths

            validator = ValidationAgent()
            nop_outcomes: Dict[str, HarborRunOutcome] = {}
            oracle_outcomes: Dict[str, HarborRunOutcome] = {}

            # Stage 12: Baseline validation (Harbor NOP)
            async def s12_nop() -> None:
                _ensure_packaged_tasks()
                tasks_list = self.store.list_tasks(run_id=run_id)
                for idx, task_rec in enumerate(tasks_list, start=1):
                    self._check_cancelled(run_id)
                    pkg_dir = Path(task_rec.package_dir or (tasks_out_dir / f"task_{idx:02d}"))
                    if not cfg.run_harbor_validation:
                        continue
                    out = await validator.validate_nop(
                        task_dir=pkg_dir,
                        out_dir=run_dir / "harbor_runs" / f"task_{idx:02d}",
                    )
                    nop_outcomes[task_rec.task_id] = out
                    await self._log(
                        run_id,
                        f"Harbor NOP {task_rec.task_id}: status={out.status.value}, reward={out.reward}",
                        stage=StageName.BASELINE_VALIDATION,
                        agent="ValidationAgent",
                        level="INFO" if out.status == ValidationStatus.PASSED else "WARNING",
                    )

            await run_stage(StageName.BASELINE_VALIDATION, 11, s12_nop)

            # Stage 13: Oracle validation (Harbor Oracle)
            async def s13_oracle() -> None:
                tasks_list = self.store.list_tasks(run_id=run_id)
                for idx, task_rec in enumerate(tasks_list, start=1):
                    self._check_cancelled(run_id)
                    pkg_dir = Path(task_rec.package_dir or (tasks_out_dir / f"task_{idx:02d}"))
                    oracle_out: Optional[HarborRunOutcome] = None
                    if cfg.run_harbor_validation:
                        oracle_out = await validator.validate_oracle(
                            task_dir=pkg_dir,
                            out_dir=run_dir / "harbor_runs" / f"task_{idx:02d}",
                        )
                        oracle_outcomes[task_rec.task_id] = oracle_out
                        await self._log(
                            run_id,
                            f"Harbor Oracle {task_rec.task_id}: status={oracle_out.status.value}, reward={oracle_out.reward}",
                            stage=StageName.ORACLE_VALIDATION,
                            agent="ValidationAgent",
                            level="INFO" if oracle_out.status == ValidationStatus.PASSED else "WARNING",
                        )

                    feat_rec = self.store.get_feature(task_rec.feature_id)
                    tests = self.store.get_task_tests(task_rec.task_id)
                    impl = self.store.get_task_implementation(task_rec.task_id)
                    nop_out = nop_outcomes.get(task_rec.task_id)
                    if feat_rec and tests and impl:
                        summary, checklist = validator.build_summary_and_quality(
                            run_id=run_id,
                            task_id=task_rec.task_id,
                            base_commit=resolved_commit,
                            baseline_passed=baseline_passed,
                            novelty=feat_rec.novelty,
                            tests=tests,
                            implementation=impl,
                            nop_outcome=nop_out,
                            oracle_outcome=oracle_out,
                        )
                        self.store.save_task_artifacts(
                            task_rec.task_id,
                            validation=summary,
                            quality=checklist,
                            status=TaskStatus.VALIDATED if summary.overall_valid else task_rec.status,
                        )

            await run_stage(StageName.ORACLE_VALIDATION, 12, s13_oracle)

            # Stage 14: Mutation testing (Agent 9)
            async def s14_mutation() -> None:
                if not cfg.run_mutation_testing:
                    await self._log(
                        run_id,
                        "Mutation testing disabled for this run.",
                        stage=StageName.MUTATION_TESTING,
                        agent="MutationTestingAgent",
                    )
                    return
                mut_agent = MutationTestingAgent(self.git_manager)
                tasks_list = self.store.list_tasks(run_id=run_id)
                for idx, task_rec in enumerate(tasks_list, start=1):
                    self._check_cancelled(run_id)
                    tests = self.store.get_task_tests(task_rec.task_id)
                    impl = self.store.get_task_implementation(task_rec.task_id)
                    if not tests or not impl:
                        continue
                    mut_ws = run_dir / "mutation_workspaces" / f"task_{idx:02d}"
                    mut_report = await mut_agent.run(
                        run_id=run_id,
                        task_id=task_rec.task_id,
                        repo_spec=spec,
                        adapter=adapter,
                        base_commit=resolved_commit,
                        patch_content=impl.patch_content,
                        tests=tests,
                        mutation_workspace_dir=mut_ws,
                    )
                    self.store.save_task_artifacts(task_rec.task_id, mutation=mut_report)
                    await self._log(
                        run_id,
                        f"Mutation testing {task_rec.task_id}: {mut_report.mutations_detected}/{mut_report.total_mutations} detected "
                        f"(score={mut_report.mutation_score}%, effectiveness={mut_report.test_effectiveness})",
                        stage=StageName.MUTATION_TESTING,
                        agent="MutationTestingAgent",
                    )

            await run_stage(StageName.MUTATION_TESTING, 13, s14_mutation)

            # Stage 15: Harbor packaging (Agent 10)
            async def s15_package() -> None:
                packaged = _ensure_packaged_tasks()
                tasks_list = self.store.list_tasks(run_id=run_id)
                for task_rec in tasks_list:
                    if task_rec.validation and task_rec.validation.overall_valid:
                        self.store.save_task_artifacts(task_rec.task_id, status=TaskStatus.PACKAGED)
                await self._log(
                    run_id,
                    f"Verified and packaged {len(packaged)} Harbor 0.25.x task packages at {tasks_out_dir}",
                    stage=StageName.HARBOR_PACKAGING,
                    agent="HarborPackagingAgent",
                )

            await run_stage(StageName.HARBOR_PACKAGING, 14, s15_package)

            # Stage 16: Final report generation
            async def s16_report() -> None:
                features = self.store.list_features(run_id=run_id)
                accepted = [f for f in features if f.novelty.is_novel]
                rejected = [f for f in features if not f.novelty.is_novel]
                tasks_list = self.store.list_tasks(run_id=run_id)
                diversity = self.store.get_diversity_report(run_id)

                validated_count = sum(
                    1 for t in tasks_list if t.validation and t.validation.overall_valid
                )
                mut_scores = [
                    t.mutation.mutation_score for t in tasks_list if t.mutation and t.mutation.total_mutations > 0
                ]
                avg_mut = round(sum(mut_scores) / len(mut_scores), 1) if mut_scores else 0.0

                if validated_count == len(tasks_list) and tasks_list:
                    overall_q = "PASS: All generated tasks passed Harbor NOP (0.0) & Oracle (1.0) validation."
                elif any(
                    t.validation
                    and (
                        (t.validation.nop_outcome and t.validation.nop_outcome.status == ValidationStatus.ENVIRONMENT_UNAVAILABLE)
                        or (t.validation.oracle_outcome and t.validation.oracle_outcome.status == ValidationStatus.ENVIRONMENT_UNAVAILABLE)
                    )
                    for t in tasks_list
                ):
                    overall_q = (
                        f"PARTIAL: {len(tasks_list)} Harbor packages generated & locally tested, "
                        "but Harbor Docker validation could not run because Docker daemon was unavailable."
                    )
                else:
                    overall_q = f"PARTIAL: {validated_count}/{len(tasks_list)} tasks passed full Harbor validation."

                report = PipelineReport(
                    run_id=run_id,
                    generated_at=datetime.now(timezone.utc),
                    repository_id=spec.id,
                    repository_name=spec.name,
                    base_commit=resolved_commit,
                    requested_ref=run.requested_ref,
                    status=PipelineStatus.COMPLETED,
                    baseline_verified=baseline_passed,
                    feature_proposals_count=len(features),
                    accepted_features_count=len(accepted),
                    rejected_features_count=len(rejected),
                    diversity_report=diversity,
                    tasks=tasks_list,
                    overall_quality_assessment=overall_q,
                    validated_tasks_count=validated_count,
                    average_mutation_score=avg_mut,
                )
                self.store.save_pipeline_report(run_id, report)
                (run_dir / "final_report.json").write_text(
                    report.model_dump_json(indent=2), encoding="utf-8"
                )
                self._write_judge_evidence_and_manifest(
                    run_dir=run_dir,
                    run_id=run_id,
                    spec=spec,
                    resolved_commit=resolved_commit,
                    requested_ref=run.requested_ref,
                    router=router,
                    report=report,
                    baseline_output=run.baseline_test_output or "",
                )
                await self._log(
                    run_id,
                    f"Final report, run_manifest.json, and validation_evidence.md generated: {overall_q}",
                    stage=StageName.FINAL_REPORT_GENERATION,
                    agent="Orchestrator",
                )

            await run_stage(StageName.FINAL_REPORT_GENERATION, 15, s16_report)

            total_dur = round(time.monotonic() - run_start, 2)
            updated = self.store.update_pipeline_run(
                run_id,
                status=PipelineStatus.COMPLETED,
                progress_percent=100.0,
                finished_at=datetime.now(timezone.utc),
                duration_seconds=total_dur,
            )
            await self.broadcaster.publish(
                event_type="pipeline_status",
                run_id=run_id,
                status=PipelineStatus.COMPLETED.value,
                progress_percent=100.0,
                message=f"Pipeline completed in {total_dur}s",
            )
            return updated  # type: ignore[return-value]

        except (PipelineCancelledError, asyncio.CancelledError):
            total_dur = round(time.monotonic() - run_start, 2)
            updated = self.store.update_pipeline_run(
                run_id,
                status=PipelineStatus.CANCELLED,
                finished_at=datetime.now(timezone.utc),
                duration_seconds=total_dur,
                error="Pipeline cancelled",
            )
            return updated  # type: ignore[return-value]
        except Exception as exc:
            total_dur = round(time.monotonic() - run_start, 2)
            err_msg = redact_secrets(str(exc))
            updated = self.store.update_pipeline_run(
                run_id,
                status=PipelineStatus.FAILED,
                finished_at=datetime.now(timezone.utc),
                duration_seconds=total_dur,
                error=err_msg,
            )
            await self.broadcaster.publish(
                event_type="pipeline_status",
                run_id=run_id,
                status=PipelineStatus.FAILED.value,
                message=err_msg,
            )
            return updated  # type: ignore[return-value]

    def _write_judge_evidence_and_manifest(
        self,
        *,
        run_dir: Path,
        run_id: str,
        spec: RepositorySpec,
        resolved_commit: str,
        requested_ref: str,
        router: ModelRouter,
        report: PipelineReport,
        baseline_output: str,
    ) -> None:
        """Write run_manifest.json and validation_evidence.md/.json for reproducibility & judging."""
        try:
            harbor_ver = pkg_version("harbor")
        except Exception:
            harbor_ver = "unknown"

        role_declarations: Dict[str, Any] = {}
        for role_name in router.models_config.agent_roles:
            p_spec, m_name, r_cfg = router.resolve_role_config(role_name)
            role_declarations[role_name] = {
                "provider": router.provider_override or r_cfg.provider,
                "model": m_name,
                "temperature": r_cfg.temperature,
                "max_tokens": r_cfg.max_tokens,
                "endpoint": p_spec.base_url,
            }

        package_checksums: Dict[str, Dict[str, str]] = {}
        for t in report.tasks:
            if not t.package_dir:
                continue
            pkg_path = Path(t.package_dir)
            if not pkg_path.exists():
                continue
            file_hashes: Dict[str, str] = {}
            for f in sorted(pkg_path.rglob("*")):
                if f.is_file():
                    rel = f.relative_to(pkg_path).as_posix()
                    file_hashes[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
            package_checksums[t.task_id] = file_hashes

        manifest = {
            "run_id": run_id,
            "generated_at": report.generated_at.isoformat(),
            "repository": {
                "id": spec.id,
                "name": spec.name,
                "url": spec.url,
                "language": spec.language,
                "license": spec.license,
                "requested_ref": requested_ref,
                "base_commit": resolved_commit,
                "test_framework": spec.test_framework,
            },
            "tools_and_versions": {
                "harbor": harbor_ver,
                "genix": "0.1.0",
            },
            "declared_models": role_declarations,
            "package_sha256_checksums": package_checksums,
        }
        (run_dir / "run_manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )

        # Build validation_evidence.json & validation_evidence.md
        evidence_tasks: List[Dict[str, Any]] = []
        md_lines = [
            f"# GENIX Validation Evidence Bundle — `{run_id}`",
            "",
            f"- **Repository:** `{spec.name}` (`{spec.language}`)",
            f"- **Requested Ref:** `{requested_ref}`",
            f"- **Base Commit (40-char):** `{resolved_commit}`",
            f"- **Baseline Tests Passed:** `{report.baseline_verified}`",
            f"- **Overall Quality Assessment:** {report.overall_quality_assessment}",
            f"- **Validated Tasks:** `{report.validated_tasks_count}/{len(report.tasks)}`",
            f"- **Average Mutation Score:** `{report.average_mutation_score}%`",
            "",
            "## Baseline Verification Excerpt",
            "```text",
            baseline_output[:1500] if baseline_output else "Recorded in database.",
            "```",
            "",
            "## Task-by-Task Validation Matrix",
            "",
            "| Task ID | Title | Diversity | Patch Clean | Harbor NOP | Harbor Oracle | Mutation Score | Quality Gate |",
            "|---|---|---:|:---:|---:|---:|---:|:---:|",
        ]

        for t in report.tasks:
            impl = self.store.get_task_implementation(t.task_id)
            nop_r = t.validation.nop_outcome.reward if t.validation and t.validation.nop_outcome else None
            ora_r = t.validation.oracle_outcome.reward if t.validation and t.validation.oracle_outcome else None
            mut_s = t.mutation.mutation_score if t.mutation else None
            patch_ok = impl.patch_applies_cleanly if impl else False
            gate_ok = bool(t.quality and t.quality.all_passed)

            md_lines.append(
                f"| `{t.task_id}` | {t.specification.title} | {t.diversity_score:.2f} | "
                f"{'PASS' if patch_ok else 'FAIL'} | "
                f"{nop_r if nop_r is not None else 'N/A'} | "
                f"{ora_r if ora_r is not None else 'N/A'} | "
                f"{f'{mut_s}%' if mut_s is not None else 'N/A'} | "
                f"{'PASS' if gate_ok else 'FAIL'} |"
            )

            evidence_tasks.append(
                {
                    "task_id": t.task_id,
                    "title": t.specification.title,
                    "diversity_score": t.diversity_score,
                    "patch_applies_cleanly": patch_ok,
                    "repair_attempts": [a.model_dump() for a in impl.repair_attempts] if impl else [],
                    "validation": t.validation.model_dump() if t.validation else None,
                    "mutation": t.mutation.model_dump() if t.mutation else None,
                    "quality_checklist": t.quality.model_dump() if t.quality else None,
                }
            )

        (run_dir / "validation_evidence.json").write_text(
            json.dumps({"run_id": run_id, "tasks": evidence_tasks}, indent=2, default=str),
            encoding="utf-8",
        )
        (run_dir / "validation_evidence.md").write_text(
            "\n".join(md_lines) + "\n", encoding="utf-8"
        )


_orchestrator: Optional[PipelineOrchestrator] = None


def get_orchestrator() -> PipelineOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = PipelineOrchestrator()
    return _orchestrator

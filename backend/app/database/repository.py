"""Persistence repository abstraction and SQLAlchemy implementation."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine, desc, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database.models import (
    Base,
    ExecutionLogRow,
    FeatureProposalRow,
    GeneratedTaskRow,
    PipelineRunRow,
    PipelineStageRow,
    RepositoryAnalysisRow,
)
from app.schemas.models import (
    PIPELINE_STAGE_ORDER,
    DiversityReport,
    ExecutionLogEntry,
    FeatureProposal,
    FeatureRecord,
    ImplementationResult,
    MutationReport,
    NoveltyAssessment,
    OverviewStats,
    PipelineReport,
    PipelineRunDetail,
    PipelineRunSummary,
    PipelineStatus,
    RepositoryAnalysis,
    StageName,
    StageState,
    StageStatus,
    TaskQualityChecklist,
    TaskRecord,
    TaskSpecification,
    TaskStatus,
    TaskValidationSummary,
    TestSuiteArtifacts,
    ValidationStatus,
)
from app.security import redact_secrets


class StateStore(ABC):
    """Abstract persistence interface allowing SQLite now and PostgreSQL later."""

    @abstractmethod
    def create_pipeline_run(
        self,
        run_id: str,
        repository_id: str,
        repository_name: str,
        requested_ref: str,
        num_tasks: int,
        provider: str,
        model: str,
        config_snapshot: Dict[str, Any],
    ) -> PipelineRunDetail: ...

    @abstractmethod
    def get_pipeline_run(self, run_id: str) -> Optional[PipelineRunDetail]: ...

    @abstractmethod
    def list_pipeline_runs(self, limit: int = 50) -> List[PipelineRunSummary]: ...

    @abstractmethod
    def update_pipeline_run(self, run_id: str, **fields: Any) -> Optional[PipelineRunDetail]: ...

    @abstractmethod
    def update_stage(
        self,
        run_id: str,
        stage: StageName,
        *,
        status: Optional[StageStatus] = None,
        started_at: Optional[datetime] = None,
        finished_at: Optional[datetime] = None,
        duration_seconds: Optional[float] = None,
        attempts: Optional[int] = None,
        message: Optional[str] = None,
        error: Optional[str] = None,
        artifacts: Optional[Dict[str, Any]] = None,
    ) -> Optional[StageState]: ...

    @abstractmethod
    def save_repository_analysis(self, analysis: RepositoryAnalysis) -> None: ...

    @abstractmethod
    def get_latest_repository_analysis(self, repository_id: str) -> Optional[RepositoryAnalysis]: ...

    @abstractmethod
    def save_feature_record(self, record: FeatureRecord) -> None: ...

    @abstractmethod
    def list_features(
        self,
        run_id: Optional[str] = None,
        repository_id: Optional[str] = None,
    ) -> List[FeatureRecord]: ...

    @abstractmethod
    def get_feature(self, feature_id: str) -> Optional[FeatureRecord]: ...

    @abstractmethod
    def save_diversity_report(self, run_id: str, report: DiversityReport) -> None: ...

    @abstractmethod
    def get_diversity_report(self, run_id: str) -> Optional[DiversityReport]: ...

    @abstractmethod
    def save_task_record(self, task: TaskRecord) -> None: ...

    @abstractmethod
    def save_task_artifacts(
        self,
        task_id: str,
        *,
        tests: Optional[TestSuiteArtifacts] = None,
        implementation: Optional[ImplementationResult] = None,
        validation: Optional[TaskValidationSummary] = None,
        mutation: Optional[MutationReport] = None,
        quality: Optional[TaskQualityChecklist] = None,
        status: Optional[TaskStatus] = None,
        package_dir: Optional[str] = None,
        diversity_score: Optional[float] = None,
    ) -> None: ...

    @abstractmethod
    def get_task(self, task_id: str) -> Optional[TaskRecord]: ...

    @abstractmethod
    def get_task_tests(self, task_id: str) -> Optional[TestSuiteArtifacts]: ...

    @abstractmethod
    def get_task_implementation(self, task_id: str) -> Optional[ImplementationResult]: ...

    @abstractmethod
    def list_tasks(
        self,
        run_id: Optional[str] = None,
        repository_id: Optional[str] = None,
    ) -> List[TaskRecord]: ...

    @abstractmethod
    def append_log(
        self,
        run_id: str,
        message: str,
        *,
        stage: Optional[str] = None,
        agent: Optional[str] = None,
        level: str = "INFO",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ExecutionLogEntry: ...

    @abstractmethod
    def list_logs(
        self,
        run_id: Optional[str] = None,
        limit: int = 250,
    ) -> List[ExecutionLogEntry]: ...

    @abstractmethod
    def save_pipeline_report(self, run_id: str, report: PipelineReport) -> None: ...

    @abstractmethod
    def get_pipeline_report(self, run_id: str) -> Optional[PipelineReport]: ...

    @abstractmethod
    def get_overview_stats(self) -> OverviewStats: ...


class SQLAlchemyStore(StateStore):
    """SQLAlchemy-backed state store (SQLite by default, PostgreSQL-compatible)."""

    def __init__(self, database_url: str) -> None:
        connect_args: Dict[str, Any] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine = create_engine(database_url, connect_args=connect_args, future=True)
        if database_url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.close()
        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False, class_=Session)

    def _to_run_summary(self, session: Session, row: PipelineRunRow) -> PipelineRunSummary:
        tasks = session.query(GeneratedTaskRow).filter(GeneratedTaskRow.run_id == row.run_id).all()
        validated_count = 0
        for t in tasks:
            if t.validation_json:
                try:
                    v = TaskValidationSummary.model_validate_json(t.validation_json)
                    if v.overall_valid:
                        validated_count += 1
                except Exception:
                    pass
        return PipelineRunSummary(
            run_id=row.run_id,
            repository_id=row.repository_id,
            repository_name=row.repository_name,
            requested_ref=row.requested_ref,
            resolved_commit=row.resolved_commit,
            num_tasks=row.num_tasks,
            provider=row.provider,
            model=row.model,
            status=PipelineStatus(row.status),
            current_stage=StageName(row.current_stage) if row.current_stage else None,
            progress_percent=row.progress_percent,
            created_at=row.created_at,
            started_at=row.started_at,
            finished_at=row.finished_at,
            duration_seconds=row.duration_seconds,
            error=row.error,
            tasks_generated=len(tasks),
            tasks_validated=validated_count,
        )

    def _to_stage_state(self, row: PipelineStageRow) -> StageState:
        return StageState(
            stage=StageName(row.stage),
            order_index=row.order_index,
            status=StageStatus(row.status),
            started_at=row.started_at,
            finished_at=row.finished_at,
            duration_seconds=row.duration_seconds,
            attempts=row.attempts,
            message=row.message,
            error=row.error,
            artifacts=json.loads(row.artifacts_json or "{}"),
        )

    def _to_task_record(self, row: GeneratedTaskRow) -> TaskRecord:
        spec = TaskSpecification.model_validate_json(row.specification_json)
        validation = TaskValidationSummary.model_validate_json(row.validation_json) if row.validation_json else None
        mutation = MutationReport.model_validate_json(row.mutation_json) if row.mutation_json else None
        quality = TaskQualityChecklist.model_validate_json(row.quality_json) if row.quality_json else None
        return TaskRecord(
            task_id=row.task_id,
            run_id=row.run_id,
            repository_id=row.repository_id,
            feature_id=row.feature_id,
            base_commit=row.base_commit,
            status=TaskStatus(row.status),
            diversity_score=row.diversity_score,
            specification=spec,
            package_dir=row.package_dir,
            validation=validation,
            mutation=mutation,
            quality=quality,
            created_at=row.created_at,
        )

    def create_pipeline_run(
        self,
        run_id: str,
        repository_id: str,
        repository_name: str,
        requested_ref: str,
        num_tasks: int,
        provider: str,
        model: str,
        config_snapshot: Dict[str, Any],
    ) -> PipelineRunDetail:
        with self.SessionLocal() as session:
            now = datetime.now(timezone.utc)
            row = PipelineRunRow(
                run_id=run_id,
                repository_id=repository_id,
                repository_name=repository_name,
                requested_ref=requested_ref,
                num_tasks=num_tasks,
                provider=provider,
                model=model,
                status=PipelineStatus.PENDING.value,
                progress_percent=0.0,
                created_at=now,
                config_snapshot_json=json.dumps(config_snapshot),
            )
            session.add(row)
            for idx, stage in enumerate(PIPELINE_STAGE_ORDER):
                session.add(
                    PipelineStageRow(
                        run_id=run_id,
                        stage=stage.value,
                        order_index=idx,
                        status=StageStatus.PENDING.value,
                    )
                )
            session.commit()
            return self.get_pipeline_run(run_id)  # type: ignore[return-value]

    def get_pipeline_run(self, run_id: str) -> Optional[PipelineRunDetail]:
        with self.SessionLocal() as session:
            row = session.get(PipelineRunRow, run_id)
            if not row:
                return None
            summary = self._to_run_summary(session, row)
            stage_rows = (
                session.query(PipelineStageRow)
                .filter(PipelineStageRow.run_id == run_id)
                .order_by(PipelineStageRow.order_index)
                .all()
            )
            return PipelineRunDetail(
                **summary.model_dump(),
                stages=[self._to_stage_state(s) for s in stage_rows],
                config_snapshot=json.loads(row.config_snapshot_json or "{}"),
                baseline_passed=row.baseline_passed,
                baseline_test_output=row.baseline_test_output,
            )

    def list_pipeline_runs(self, limit: int = 50) -> List[PipelineRunSummary]:
        with self.SessionLocal() as session:
            rows = (
                session.query(PipelineRunRow)
                .order_by(desc(PipelineRunRow.created_at))
                .limit(limit)
                .all()
            )
            return [self._to_run_summary(session, r) for r in rows]

    def update_pipeline_run(self, run_id: str, **fields: Any) -> Optional[PipelineRunDetail]:
        with self.SessionLocal() as session:
            row = session.get(PipelineRunRow, run_id)
            if not row:
                return None
            for key, value in fields.items():
                if key == "status" and isinstance(value, PipelineStatus):
                    value = value.value
                elif key == "current_stage" and isinstance(value, StageName):
                    value = value.value
                elif key == "error" and isinstance(value, str):
                    value = redact_secrets(value)
                if hasattr(row, key):
                    setattr(row, key, value)
            session.commit()
        return self.get_pipeline_run(run_id)

    def update_stage(
        self,
        run_id: str,
        stage: StageName,
        *,
        status: Optional[StageStatus] = None,
        started_at: Optional[datetime] = None,
        finished_at: Optional[datetime] = None,
        duration_seconds: Optional[float] = None,
        attempts: Optional[int] = None,
        message: Optional[str] = None,
        error: Optional[str] = None,
        artifacts: Optional[Dict[str, Any]] = None,
    ) -> Optional[StageState]:
        with self.SessionLocal() as session:
            row = (
                session.query(PipelineStageRow)
                .filter(
                    PipelineStageRow.run_id == run_id,
                    PipelineStageRow.stage == stage.value,
                )
                .first()
            )
            if not row:
                return None
            if status is not None:
                row.status = status.value
            if started_at is not None:
                row.started_at = started_at
            if finished_at is not None:
                row.finished_at = finished_at
            if duration_seconds is not None:
                row.duration_seconds = duration_seconds
            if attempts is not None:
                row.attempts = attempts
            if message is not None:
                row.message = redact_secrets(message)
            if error is not None:
                row.error = redact_secrets(error)
            if artifacts is not None:
                existing = json.loads(row.artifacts_json or "{}")
                existing.update(artifacts)
                row.artifacts_json = json.dumps(existing)
            session.commit()
            return self._to_stage_state(row)

    def save_repository_analysis(self, analysis: RepositoryAnalysis) -> None:
        with self.SessionLocal() as session:
            row = (
                session.query(RepositoryAnalysisRow)
                .filter(
                    RepositoryAnalysisRow.repository_id == analysis.repository_id,
                    RepositoryAnalysisRow.commit_hash == analysis.commit_hash,
                )
                .first()
            )
            payload = analysis.model_dump_json()
            if row:
                row.analysis_json = payload
                row.analyzed_at = analysis.analyzed_at
            else:
                session.add(
                    RepositoryAnalysisRow(
                        repository_id=analysis.repository_id,
                        commit_hash=analysis.commit_hash,
                        analysis_json=payload,
                        analyzed_at=analysis.analyzed_at,
                    )
                )
            session.commit()

    def get_latest_repository_analysis(self, repository_id: str) -> Optional[RepositoryAnalysis]:
        with self.SessionLocal() as session:
            row = (
                session.query(RepositoryAnalysisRow)
                .filter(RepositoryAnalysisRow.repository_id == repository_id)
                .order_by(desc(RepositoryAnalysisRow.analyzed_at))
                .first()
            )
            if not row:
                return None
            return RepositoryAnalysis.model_validate_json(row.analysis_json)

    def save_feature_record(self, record: FeatureRecord) -> None:
        with self.SessionLocal() as session:
            row = session.get(FeatureProposalRow, record.feature_id)
            if row:
                row.proposal_json = record.proposal.model_dump_json()
                row.novelty_json = record.novelty.model_dump_json()
                row.selected_for_task = record.selected_for_task
            else:
                session.add(
                    FeatureProposalRow(
                        feature_id=record.feature_id,
                        run_id=record.run_id,
                        repository_id=record.repository_id,
                        proposal_json=record.proposal.model_dump_json(),
                        novelty_json=record.novelty.model_dump_json(),
                        selected_for_task=record.selected_for_task,
                        created_at=record.created_at,
                    )
                )
            session.commit()

    def _to_feature_record(self, row: FeatureProposalRow) -> FeatureRecord:
        return FeatureRecord(
            feature_id=row.feature_id,
            run_id=row.run_id,
            repository_id=row.repository_id,
            proposal=FeatureProposal.model_validate_json(row.proposal_json),
            novelty=NoveltyAssessment.model_validate_json(row.novelty_json),
            selected_for_task=row.selected_for_task,
            created_at=row.created_at,
        )

    def list_features(
        self,
        run_id: Optional[str] = None,
        repository_id: Optional[str] = None,
    ) -> List[FeatureRecord]:
        with self.SessionLocal() as session:
            query = session.query(FeatureProposalRow)
            if run_id:
                query = query.filter(FeatureProposalRow.run_id == run_id)
            if repository_id:
                query = query.filter(FeatureProposalRow.repository_id == repository_id)
            rows = query.order_by(desc(FeatureProposalRow.created_at)).all()
            return [self._to_feature_record(r) for r in rows]

    def get_feature(self, feature_id: str) -> Optional[FeatureRecord]:
        with self.SessionLocal() as session:
            row = session.get(FeatureProposalRow, feature_id)
            return self._to_feature_record(row) if row else None

    def save_diversity_report(self, run_id: str, report: DiversityReport) -> None:
        with self.SessionLocal() as session:
            row = session.get(PipelineRunRow, run_id)
            if row:
                row.diversity_report_json = report.model_dump_json()
                session.commit()

    def get_diversity_report(self, run_id: str) -> Optional[DiversityReport]:
        with self.SessionLocal() as session:
            row = session.get(PipelineRunRow, run_id)
            if row and row.diversity_report_json:
                return DiversityReport.model_validate_json(row.diversity_report_json)
            return None

    def save_task_record(self, task: TaskRecord) -> None:
        with self.SessionLocal() as session:
            row = session.get(GeneratedTaskRow, task.task_id)
            if row:
                row.status = task.status.value
                row.diversity_score = task.diversity_score
                row.specification_json = task.specification.model_dump_json()
                row.package_dir = task.package_dir
                if task.validation:
                    row.validation_json = task.validation.model_dump_json()
                if task.mutation:
                    row.mutation_json = task.mutation.model_dump_json()
                if task.quality:
                    row.quality_json = task.quality.model_dump_json()
            else:
                session.add(
                    GeneratedTaskRow(
                        task_id=task.task_id,
                        run_id=task.run_id,
                        repository_id=task.repository_id,
                        feature_id=task.feature_id,
                        base_commit=task.base_commit,
                        status=task.status.value,
                        diversity_score=task.diversity_score,
                        specification_json=task.specification.model_dump_json(),
                        validation_json=task.validation.model_dump_json() if task.validation else None,
                        mutation_json=task.mutation.model_dump_json() if task.mutation else None,
                        quality_json=task.quality.model_dump_json() if task.quality else None,
                        package_dir=task.package_dir,
                        created_at=task.created_at,
                    )
                )
            session.commit()

    def save_task_artifacts(
        self,
        task_id: str,
        *,
        tests: Optional[TestSuiteArtifacts] = None,
        implementation: Optional[ImplementationResult] = None,
        validation: Optional[TaskValidationSummary] = None,
        mutation: Optional[MutationReport] = None,
        quality: Optional[TaskQualityChecklist] = None,
        status: Optional[TaskStatus] = None,
        package_dir: Optional[str] = None,
        diversity_score: Optional[float] = None,
    ) -> None:
        with self.SessionLocal() as session:
            row = session.get(GeneratedTaskRow, task_id)
            if not row:
                return
            if tests is not None:
                row.tests_json = tests.model_dump_json()
            if implementation is not None:
                row.implementation_json = implementation.model_dump_json()
            if validation is not None:
                row.validation_json = validation.model_dump_json()
            if mutation is not None:
                row.mutation_json = mutation.model_dump_json()
            if quality is not None:
                row.quality_json = quality.model_dump_json()
            if status is not None:
                row.status = status.value
            if package_dir is not None:
                row.package_dir = package_dir
            if diversity_score is not None:
                row.diversity_score = diversity_score
            session.commit()

    def get_task(self, task_id: str) -> Optional[TaskRecord]:
        with self.SessionLocal() as session:
            row = session.get(GeneratedTaskRow, task_id)
            return self._to_task_record(row) if row else None

    def get_task_tests(self, task_id: str) -> Optional[TestSuiteArtifacts]:
        with self.SessionLocal() as session:
            row = session.get(GeneratedTaskRow, task_id)
            if row and row.tests_json:
                return TestSuiteArtifacts.model_validate_json(row.tests_json)
            return None

    def get_task_implementation(self, task_id: str) -> Optional[ImplementationResult]:
        with self.SessionLocal() as session:
            row = session.get(GeneratedTaskRow, task_id)
            if row and row.implementation_json:
                return ImplementationResult.model_validate_json(row.implementation_json)
            return None

    def list_tasks(
        self,
        run_id: Optional[str] = None,
        repository_id: Optional[str] = None,
    ) -> List[TaskRecord]:
        with self.SessionLocal() as session:
            query = session.query(GeneratedTaskRow)
            if run_id:
                query = query.filter(GeneratedTaskRow.run_id == run_id)
            if repository_id:
                query = query.filter(GeneratedTaskRow.repository_id == repository_id)
            rows = query.order_by(GeneratedTaskRow.created_at).all()
            return [self._to_task_record(r) for r in rows]

    def append_log(
        self,
        run_id: str,
        message: str,
        *,
        stage: Optional[str] = None,
        agent: Optional[str] = None,
        level: str = "INFO",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ExecutionLogEntry:
        clean_msg = redact_secrets(message)
        now = datetime.now(timezone.utc)
        meta = metadata or {}
        with self.SessionLocal() as session:
            row = ExecutionLogRow(
                run_id=run_id,
                stage=stage,
                agent=agent,
                level=level.upper(),
                message=clean_msg,
                metadata_json=json.dumps(meta),
                timestamp=now,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return ExecutionLogEntry(
                id=row.id,
                run_id=row.run_id,
                stage=row.stage,
                agent=row.agent,
                level=row.level,
                message=row.message,
                metadata=meta,
                timestamp=row.timestamp,
            )

    def list_logs(
        self,
        run_id: Optional[str] = None,
        limit: int = 250,
    ) -> List[ExecutionLogEntry]:
        with self.SessionLocal() as session:
            query = session.query(ExecutionLogRow)
            if run_id:
                query = query.filter(ExecutionLogRow.run_id == run_id)
            rows = query.order_by(desc(ExecutionLogRow.id)).limit(limit).all()
            rows.reverse()
            return [
                ExecutionLogEntry(
                    id=r.id,
                    run_id=r.run_id,
                    stage=r.stage,
                    agent=r.agent,
                    level=r.level,
                    message=r.message,
                    metadata=json.loads(r.metadata_json or "{}"),
                    timestamp=r.timestamp,
                )
                for r in rows
            ]

    def save_pipeline_report(self, run_id: str, report: PipelineReport) -> None:
        with self.SessionLocal() as session:
            row = session.get(PipelineRunRow, run_id)
            if row:
                row.final_report_json = report.model_dump_json()
                session.commit()

    def get_pipeline_report(self, run_id: str) -> Optional[PipelineReport]:
        with self.SessionLocal() as session:
            row = session.get(PipelineRunRow, run_id)
            if row and row.final_report_json:
                return PipelineReport.model_validate_json(row.final_report_json)
            return None

    def get_overview_stats(self) -> OverviewStats:
        with self.SessionLocal() as session:
            runs = session.query(PipelineRunRow).order_by(desc(PipelineRunRow.created_at)).all()
            tasks = session.query(GeneratedTaskRow).all()
            error_rows = (
                session.query(ExecutionLogRow)
                .filter(ExecutionLogRow.level.in_(["ERROR", "CRITICAL"]))
                .order_by(desc(ExecutionLogRow.id))
                .limit(10)
                .all()
            )

            total_runs = len(runs)
            completed_runs = sum(1 for r in runs if r.status == PipelineStatus.COMPLETED.value)
            failed_runs = sum(1 for r in runs if r.status == PipelineStatus.FAILED.value)
            running_runs = sum(1 for r in runs if r.status == PipelineStatus.RUNNING.value)

            durations = [r.duration_seconds for r in runs if r.duration_seconds is not None]
            avg_duration = sum(durations) / len(durations) if durations else 0.0

            finished_runs = completed_runs + failed_runs
            success_rate = (completed_runs / finished_runs * 100.0) if finished_runs > 0 else 0.0

            repo_dist: Dict[str, int] = {}
            for r in runs:
                repo_dist[r.repository_id] = repo_dist.get(r.repository_id, 0) + 1

            tasks_generated = len(tasks)
            tasks_validated = 0
            oracle_successes = 0
            validation_failures = 0
            for t in tasks:
                if t.validation_json:
                    try:
                        v = TaskValidationSummary.model_validate_json(t.validation_json)
                        if v.overall_valid:
                            tasks_validated += 1
                        if v.oracle_outcome:
                            if v.oracle_outcome.status == ValidationStatus.PASSED and v.oracle_outcome.reward == 1.0:
                                oracle_successes += 1
                            elif v.oracle_outcome.status == ValidationStatus.FAILED:
                                validation_failures += 1
                        elif v.nop_outcome and v.nop_outcome.status == ValidationStatus.FAILED:
                            validation_failures += 1
                    except Exception:
                        pass

            recent_runs = [self._to_run_summary(session, r) for r in runs[:10]]
            recent_errors = [
                ExecutionLogEntry(
                    id=e.id,
                    run_id=e.run_id,
                    stage=e.stage,
                    agent=e.agent,
                    level=e.level,
                    message=e.message,
                    metadata=json.loads(e.metadata_json or "{}"),
                    timestamp=e.timestamp,
                )
                for e in error_rows
            ]

            return OverviewStats(
                total_runs=total_runs,
                completed_runs=completed_runs,
                failed_runs=failed_runs,
                running_runs=running_runs,
                tasks_generated=tasks_generated,
                tasks_validated=tasks_validated,
                oracle_successes=oracle_successes,
                validation_failures=validation_failures,
                average_generation_seconds=round(avg_duration, 2),
                pipeline_success_rate=round(success_rate, 1),
                repository_distribution=repo_dist,
                recent_runs=recent_runs,
                recent_errors=recent_errors,
            )


@lru_cache(maxsize=1)
def get_store() -> StateStore:
    settings = get_settings()
    return SQLAlchemyStore(settings.genix_database_url)

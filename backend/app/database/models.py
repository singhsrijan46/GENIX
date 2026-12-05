"""SQLAlchemy ORM models for GENIX persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class PipelineRunRow(Base):
    __tablename__ = "pipeline_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repository_id: Mapped[str] = mapped_column(String(64), index=True)
    repository_name: Mapped[str] = mapped_column(String(128))
    requested_ref: Mapped[str] = mapped_column(String(128))
    resolved_commit: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    num_tasks: Mapped[int] = mapped_column(Integer, default=5)
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), index=True)
    current_stage: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    progress_percent: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    config_snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    baseline_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    baseline_test_output: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    diversity_report_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    final_report_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class PipelineStageRow(Base):
    __tablename__ = "pipeline_stages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("pipeline_runs.run_id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(64), index=True)
    order_index: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    artifacts_json: Mapped[str] = mapped_column(Text, default="{}")


class RepositoryAnalysisRow(Base):
    __tablename__ = "repository_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[str] = mapped_column(String(64), index=True)
    commit_hash: Mapped[str] = mapped_column(String(64), index=True)
    analysis_json: Mapped[str] = mapped_column(Text)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FeatureProposalRow(Base):
    __tablename__ = "feature_proposals"

    feature_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("pipeline_runs.run_id", ondelete="CASCADE"), index=True)
    repository_id: Mapped[str] = mapped_column(String(64), index=True)
    proposal_json: Mapped[str] = mapped_column(Text)
    novelty_json: Mapped[str] = mapped_column(Text)
    selected_for_task: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GeneratedTaskRow(Base):
    __tablename__ = "generated_tasks"

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("pipeline_runs.run_id", ondelete="CASCADE"), index=True)
    repository_id: Mapped[str] = mapped_column(String(64), index=True)
    feature_id: Mapped[str] = mapped_column(String(64))
    base_commit: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), index=True)
    diversity_score: Mapped[float] = mapped_column(Float, default=0.0)
    specification_json: Mapped[str] = mapped_column(Text)
    tests_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    implementation_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    validation_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    mutation_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quality_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    package_dir: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExecutionLogRow(Base):
    __tablename__ = "execution_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("pipeline_runs.run_id", ondelete="CASCADE"), index=True)
    stage: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    agent: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    level: Mapped[str] = mapped_column(String(16), default="INFO")
    message: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

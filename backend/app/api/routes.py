"""FastAPI REST, SSE, and WebSocket routes for GENIX."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse, StreamingResponse

from app.config import get_settings, load_models_config, load_repositories_config
from app.database.repository import get_store
from app.intelligence.scout import RepositoryScoutAgent
from app.orchestrator.engine import get_orchestrator
from app.repository.git_manager import GitManager
from app.schemas.models import (
    AgentRoleConfigOut,
    CommitResolution,
    ExecutionLogEntry,
    FeatureRecord,
    OverviewStats,
    PipelineCreateRequest,
    PipelineReport,
    PipelineRunDetail,
    PipelineRunSummary,
    PipelineStatus,
    ProviderStatusInfo,
    RepositoryAnalysis,
    RepositoryListItem,
    SystemSettingsInfo,
    TaskRecord,
    TaskValidationSummary,
)
from app.security import validate_git_ref, validate_identifier
from app.services.events import get_broadcaster
from app.services.llm_client import ModelRouter
from app.validation.validator import check_docker_and_harbor_status

router = APIRouter()


@router.get("/api/health")
async def health_check() -> Dict[str, Any]:
    docker_ok, docker_msg, harbor_ok, harbor_ver = await check_docker_and_harbor_status()
    return {
        "status": "ok",
        "docker_available": docker_ok,
        "docker_status": docker_msg,
        "harbor_available": harbor_ok,
        "harbor_version": harbor_ver,
    }


@router.get("/api/overview", response_model=OverviewStats)
async def get_overview() -> OverviewStats:
    store = get_store()
    return store.get_overview_stats()


@router.get("/api/settings", response_model=SystemSettingsInfo)
async def get_system_settings() -> SystemSettingsInfo:
    settings = get_settings()
    models_cfg = load_models_config(settings.genix_config_dir)
    docker_ok, docker_msg, harbor_ok, harbor_ver = await check_docker_and_harbor_status()

    providers: List[ProviderStatusInfo] = []
    for pid, spec in models_cfg.providers.items():
        configured = bool(os.environ.get(spec.api_key_env, "").strip()) or (
            pid == "ollama"
        ) or bool(settings.genix_llm_api_key.strip() and pid == settings.genix_default_provider)
        providers.append(
            ProviderStatusInfo(
                provider_id=pid,
                display_name=spec.display_name,
                base_url=spec.base_url,
                api_key_env=spec.api_key_env,
                api_key_configured=configured,
                default_model=spec.default_model,
                available_models=spec.available_models,
            )
        )

    roles = [
        AgentRoleConfigOut(
            role=role_name,
            description=role_cfg.description,
            provider=role_cfg.provider,
            model=role_cfg.model,
            temperature=role_cfg.temperature,
            max_tokens=role_cfg.max_tokens,
        )
        for role_name, role_cfg in models_cfg.agent_roles.items()
    ]

    return SystemSettingsInfo(
        providers=providers,
        agent_roles=roles,
        docker_available=docker_ok,
        docker_status_message=docker_msg,
        harbor_available=harbor_ok,
        harbor_version=harbor_ver,
        git_available=shutil.which("git") is not None,
        workspace_dir=str(settings.genix_workspace_dir),
    )


@router.post("/api/pipelines", response_model=PipelineRunDetail, status_code=201)
async def create_pipeline(req: PipelineCreateRequest) -> PipelineRunDetail:
    orchestrator = get_orchestrator()
    try:
        if req.commit_ref:
            validate_git_ref(req.commit_ref)
        validate_identifier(req.repository_id, "repository_id")
        run = orchestrator.create_run(req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    orchestrator.start_background(run.run_id)
    return run


@router.get("/api/pipelines", response_model=List[PipelineRunSummary])
async def list_pipelines(limit: int = Query(default=50, ge=1, le=200)) -> List[PipelineRunSummary]:
    return get_store().list_pipeline_runs(limit=limit)


@router.get("/api/pipelines/{run_id}", response_model=PipelineRunDetail)
async def get_pipeline(run_id: str) -> PipelineRunDetail:
    validate_identifier(run_id, "run_id")
    run = get_store().get_pipeline_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Pipeline run '{run_id}' not found")
    return run


@router.post("/api/pipelines/{run_id}/cancel", response_model=PipelineRunDetail)
async def cancel_pipeline(run_id: str) -> PipelineRunDetail:
    validate_identifier(run_id, "run_id")
    run = await get_orchestrator().cancel_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Pipeline run '{run_id}' not found")
    return run


@router.post("/api/pipelines/{run_id}/resume", response_model=PipelineRunDetail)
async def resume_pipeline(run_id: str) -> PipelineRunDetail:
    validate_identifier(run_id, "run_id")
    store = get_store()
    run = store.get_pipeline_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Pipeline run '{run_id}' not found")
    if run.status == PipelineStatus.RUNNING:
        raise HTTPException(status_code=409, detail="Pipeline run is already running")
    orchestrator = get_orchestrator()
    orchestrator._cancelled_runs.discard(run_id)
    task = asyncio.create_task(orchestrator.execute_run(run_id, resume=True))
    orchestrator._active_tasks[run_id] = task
    return store.get_pipeline_run(run_id) or run


@router.get("/api/repositories", response_model=List[RepositoryListItem])
async def list_repositories() -> List[RepositoryListItem]:
    settings = get_settings()
    repos = load_repositories_config(settings.genix_config_dir)
    store = get_store()
    items: List[RepositoryListItem] = []
    for repo_id, spec in repos.items():
        latest = store.get_latest_repository_analysis(repo_id)
        items.append(
            RepositoryListItem(
                id=spec.id,
                name=spec.name,
                display_name=spec.display_name,
                url=spec.url,
                language=spec.language,
                license=spec.license,
                description=spec.description,
                default_ref=spec.default_ref,
                recommended_refs=spec.recommended_refs,
                package_manager=spec.package_manager,
                install_command=spec.install_command,
                test_framework=spec.test_framework,
                test_command=spec.test_command,
                cached_commit=latest.commit_hash if latest else None,
                has_analysis=latest is not None,
            )
        )
    return items


@router.post("/api/repositories/{repository_id}/resolve-commit", response_model=CommitResolution)
async def resolve_repository_commit(
    repository_id: str,
    ref: Optional[str] = Query(default=None),
) -> CommitResolution:
    validate_identifier(repository_id, "repository_id")
    repos = load_repositories_config(get_settings().genix_config_dir)
    if repository_id not in repos:
        raise HTTPException(status_code=404, detail=f"Unsupported repository '{repository_id}'")
    try:
        gm = GitManager()
        return await gm.resolve_commit(repos[repository_id], ref)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/repositories/{repository_id}/analyze", response_model=RepositoryAnalysis)
async def analyze_repository_endpoint(
    repository_id: str,
    ref: Optional[str] = Query(default=None),
) -> RepositoryAnalysis:
    validate_identifier(repository_id, "repository_id")
    settings = get_settings()
    repos = load_repositories_config(settings.genix_config_dir)
    if repository_id not in repos:
        raise HTTPException(status_code=404, detail=f"Unsupported repository '{repository_id}'")
    spec = repos[repository_id]
    gm = GitManager()
    res = await gm.resolve_commit(spec, ref)
    checkout_dir = settings.repositories_dir / repository_id / "preview_checkout"
    await gm.checkout_clean_copy(spec, res.resolved_commit, checkout_dir, force_recreate=False)
    scout = RepositoryScoutAgent(router=ModelRouter())
    analysis_out = settings.repositories_dir / repository_id / "latest_analysis"
    analysis = await scout.run(checkout_dir, spec, res.resolved_commit, analysis_out)
    get_store().save_repository_analysis(analysis)
    return analysis


@router.get("/api/repositories/{repository_id}/analysis", response_model=RepositoryAnalysis)
async def get_repository_analysis(repository_id: str) -> RepositoryAnalysis:
    validate_identifier(repository_id, "repository_id")
    analysis = get_store().get_latest_repository_analysis(repository_id)
    if not analysis:
        raise HTTPException(
            status_code=404,
            detail=f"No analysis available yet for repository '{repository_id}'. Run a pipeline or click Analyze.",
        )
    return analysis


@router.get("/api/features", response_model=List[FeatureRecord])
async def list_features(
    run_id: Optional[str] = Query(default=None),
    repository_id: Optional[str] = Query(default=None),
) -> List[FeatureRecord]:
    return get_store().list_features(run_id=run_id, repository_id=repository_id)


@router.get("/api/features/{feature_id}", response_model=FeatureRecord)
async def get_feature(feature_id: str) -> FeatureRecord:
    validate_identifier(feature_id, "feature_id")
    feat = get_store().get_feature(feature_id)
    if not feat:
        raise HTTPException(status_code=404, detail=f"Feature '{feature_id}' not found")
    return feat


@router.get("/api/tasks", response_model=List[TaskRecord])
async def list_tasks(
    run_id: Optional[str] = Query(default=None),
    repository_id: Optional[str] = Query(default=None),
) -> List[TaskRecord]:
    return get_store().list_tasks(run_id=run_id, repository_id=repository_id)


@router.get("/api/tasks/{task_id}", response_model=TaskRecord)
async def get_task(task_id: str) -> TaskRecord:
    validate_identifier(task_id, "task_id")
    task = get_store().get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    return task


@router.get("/api/tasks/{task_id}/instruction")
async def get_task_instruction(task_id: str) -> Dict[str, Any]:
    validate_identifier(task_id, "task_id")
    task = get_store().get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    return {
        "task_id": task.task_id,
        "title": task.specification.title,
        "instruction_markdown": task.specification.instruction_markdown,
    }


@router.get("/api/validation/{task_id}", response_model=TaskValidationSummary)
async def get_task_validation(task_id: str) -> TaskValidationSummary:
    validate_identifier(task_id, "task_id")
    task = get_store().get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    if not task.validation:
        raise HTTPException(status_code=404, detail=f"Validation has not run yet for '{task_id}'")
    return task.validation


@router.get("/api/validation/{task_id}/logs")
async def get_task_validation_logs(task_id: str) -> Dict[str, Any]:
    validate_identifier(task_id, "task_id")
    store = get_store()
    task = store.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
    impl = store.get_task_implementation(task_id)
    tests = store.get_task_tests(task_id)
    return {
        "task_id": task_id,
        "nop_stdout": task.validation.nop_outcome.stdout if task.validation and task.validation.nop_outcome else "",
        "nop_stderr": task.validation.nop_outcome.stderr if task.validation and task.validation.nop_outcome else "",
        "oracle_stdout": task.validation.oracle_outcome.stdout if task.validation and task.validation.oracle_outcome else "",
        "oracle_stderr": task.validation.oracle_outcome.stderr if task.validation and task.validation.oracle_outcome else "",
        "implementation_test_output": impl.test_output if impl else "",
        "baseline_test_output": tests.baseline_output if tests else "",
        "repair_attempts": [a.model_dump() for a in impl.repair_attempts] if impl else [],
    }


@router.get("/api/logs", response_model=List[ExecutionLogEntry])
async def list_execution_logs(
    run_id: Optional[str] = Query(default=None),
    limit: int = Query(default=250, ge=1, le=1000),
) -> List[ExecutionLogEntry]:
    return get_store().list_logs(run_id=run_id, limit=limit)


@router.get("/api/reports/{run_id}", response_model=PipelineReport)
async def get_run_report(run_id: str) -> PipelineReport:
    validate_identifier(run_id, "run_id")
    report = get_store().get_pipeline_report(run_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Report for run '{run_id}' is not available yet")
    return report


@router.get("/api/reports/{run_id}/download")
async def download_run_report(
    run_id: str,
    format: str = Query(default="json", pattern="^(json|markdown)$"),
) -> PlainTextResponse:
    validate_identifier(run_id, "run_id")
    report = get_store().get_pipeline_report(run_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Report for run '{run_id}' not found")
    if format == "markdown":
        lines = [
            f"# GENIX Pipeline Quality Report: {report.run_id}",
            "",
            f"- **Repository:** `{report.repository_name}` (`{report.repository_id}`)",
            f"- **Requested Ref:** `{report.requested_ref}`",
            f"- **Base Commit:** `{report.base_commit}`",
            f"- **Status:** `{report.status.value}`",
            f"- **Baseline Verified:** `{report.baseline_verified}`",
            f"- **Feature Proposals:** {report.feature_proposals_count} ({report.accepted_features_count} accepted, {report.rejected_features_count} rejected)",
            f"- **Validated Tasks:** {report.validated_tasks_count}/{len(report.tasks)}",
            f"- **Average Mutation Score:** {report.average_mutation_score}%",
            f"- **Overall Assessment:** {report.overall_quality_assessment}",
            "",
            "## Generated Tasks",
        ]
        for t in report.tasks:
            nop_r = t.validation.nop_outcome.reward if t.validation and t.validation.nop_outcome else "N/A"
            ora_r = t.validation.oracle_outcome.reward if t.validation and t.validation.oracle_outcome else "N/A"
            mut_s = f"{t.mutation.mutation_score}%" if t.mutation else "N/A"
            lines.extend([
                f"### {t.task_id}: {t.specification.title}",
                f"- Category: `{t.specification.category}` | Complexity: `{t.specification.complexity}`",
                f"- Diversity Score: {t.diversity_score}",
                f"- Harbor NOP Reward: `{nop_r}` | Harbor Oracle Reward: `{ora_r}` | Mutation Score: `{mut_s}`",
                f"- Package Directory: `{t.package_dir or 'N/A'}`",
                "",
            ])
        return PlainTextResponse(
            content="\n".join(lines),
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{run_id}_report.md"'},
        )
    return PlainTextResponse(
        content=report.model_dump_json(indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{run_id}_report.json"'},
    )


@router.get("/api/pipelines/{run_id}/events")
async def stream_pipeline_events_sse(run_id: str) -> StreamingResponse:
    validate_identifier(run_id, "run_id")
    broadcaster = get_broadcaster()
    queue = await broadcaster.subscribe(run_id)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'event_type': 'connected', 'run_id': run_id})}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {event.model_dump_json()}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            await broadcaster.unsubscribe(run_id, queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.websocket("/ws/pipelines/{run_id}")
async def pipeline_websocket(websocket: WebSocket, run_id: str) -> None:
    await websocket.accept()
    broadcaster = get_broadcaster()
    queue = await broadcaster.subscribe(run_id)
    try:
        await websocket.send_json({"event_type": "connected", "run_id": run_id})
        while True:
            event = await queue.get()
            await websocket.send_text(event.model_dump_json())
    except WebSocketDisconnect:
        pass
    finally:
        await broadcaster.unsubscribe(run_id, queue)

"""GENIX Command-Line Interface (`python -m genix`)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

import typer

# Ensure backend/app is importable regardless of current working directory
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.database.repository import get_store  # noqa: E402
from app.orchestrator.engine import PipelineOrchestrator  # noqa: E402
from app.schemas.models import PipelineCreateRequest, ValidationStatus  # noqa: E402
from app.validation.validator import ValidationAgent  # noqa: E402

cli = typer.Typer(
    name="genix",
    help="GENIX — Autonomous AI-Powered Coding Task Factory CLI",
    no_args_is_help=True,
)


@cli.command("run")
def run_pipeline(
    repository: str = typer.Option("click", "--repository", "-r", help="Repository ID: click, zod, or jsoncpp"),
    commit: Optional[str] = typer.Option(None, "--commit", "-c", help="Release tag or 40-char commit hash"),
    num_tasks: int = typer.Option(5, "--num-tasks", "-n", min=1, max=10, help="Number of tasks to generate"),
    provider: Optional[str] = typer.Option(None, "--provider", help="Model provider override"),
    model: Optional[str] = typer.Option(None, "--model", help="Model name override"),
    skip_harbor: bool = typer.Option(False, "--skip-harbor", help="Skip Harbor Docker validation"),
    skip_mutation: bool = typer.Option(False, "--skip-mutation", help="Skip mutation testing"),
) -> None:
    """Run the full 16-stage GENIX task factory pipeline."""
    orchestrator = PipelineOrchestrator()
    req = PipelineCreateRequest(
        repository_id=repository,
        commit_ref=commit,
        num_tasks=num_tasks,
        provider=provider,
        model=model,
        run_harbor_validation=not skip_harbor,
        run_mutation_testing=not skip_mutation,
    )
    run = orchestrator.create_run(req)
    typer.echo(f"Created pipeline run: {run.run_id} (repo={run.repository_name}, ref={run.requested_ref})")
    result = asyncio.run(orchestrator.execute_run(run.run_id))
    typer.echo(f"Finished run {result.run_id}: status={result.status.value}, progress={result.progress_percent}%")
    if result.error:
        typer.echo(f"Error: {result.error}", err=True)
        raise typer.Exit(code=1)


@cli.command("resume")
def resume_pipeline(
    run_id: str = typer.Option(..., "--run-id", help="Existing run ID to resume"),
) -> None:
    """Resume a failed or interrupted pipeline run from the last completed stage."""
    orchestrator = PipelineOrchestrator()
    result = asyncio.run(orchestrator.execute_run(run_id, resume=True))
    typer.echo(f"Resumed run {result.run_id}: status={result.status.value}")
    if result.error:
        typer.echo(f"Error: {result.error}", err=True)
        raise typer.Exit(code=1)


@cli.command("validate")
def validate_run(
    run_id: str = typer.Option(..., "--run-id", help="Run ID whose packaged tasks should be validated"),
) -> None:
    """Run Harbor NOP and Oracle validation on all packaged tasks for a run."""
    store = get_store()
    run = store.get_pipeline_run(run_id)
    if not run:
        typer.echo(f"Unknown run_id: {run_id}", err=True)
        raise typer.Exit(code=1)

    tasks = store.list_tasks(run_id=run_id)
    if not tasks:
        typer.echo(f"No tasks found for run {run_id}", err=True)
        raise typer.Exit(code=1)

    validator = ValidationAgent()

    async def _validate_all() -> int:
        failures = 0
        for idx, t in enumerate(tasks, start=1):
            if not t.package_dir:
                typer.echo(f"[{t.task_id}] Missing package_dir", err=True)
                failures += 1
                continue
            pkg_dir = Path(t.package_dir)
            out_dir = Path("workspace/runs") / run_id / "harbor_manual" / f"task_{idx:02d}"
            nop_out = await validator.validate_nop(task_dir=pkg_dir, out_dir=out_dir)
            ora_out = await validator.validate_oracle(task_dir=pkg_dir, out_dir=out_dir)
            typer.echo(
                f"[{t.task_id}] NOP={nop_out.status.value} (reward={nop_out.reward}) | "
                f"ORACLE={ora_out.status.value} (reward={ora_out.reward})"
            )
            if nop_out.status != ValidationStatus.PASSED or ora_out.status != ValidationStatus.PASSED:
                failures += 1
        return failures

    fail_count = asyncio.run(_validate_all())
    if fail_count:
        raise typer.Exit(code=1)


@cli.command("report")
def show_report(
    run_id: str = typer.Option(..., "--run-id", help="Run ID to display report for"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Optional path to save JSON report"),
) -> None:
    """Display or export the quality report for a completed pipeline run."""
    store = get_store()
    report = store.get_pipeline_report(run_id)
    if not report:
        typer.echo(f"No report available for run_id={run_id}", err=True)
        raise typer.Exit(code=1)
    payload = report.model_dump_json(indent=2)
    if output:
        output.write_text(payload, encoding="utf-8")
        typer.echo(f"Report saved to {output}")
    else:
        typer.echo(payload)


@cli.command("serve")
def serve_api(
    host: str = typer.Option("0.0.0.0", "--host"),
    port: int = typer.Option(8000, "--port"),
) -> None:
    """Start the GENIX FastAPI backend server."""
    import uvicorn

    uvicorn.run("app.main:app", host=host, port=port, reload=False)


@cli.command("doctor")
def doctor() -> None:
    """Run pre-flight environment diagnostics (Git, Docker, Harbor 0.25.x, repos, API keys)."""
    import os
    import shutil
    import sys as _sys

    from app.config import get_settings, load_models_config, load_repositories_config
    from app.validation.validator import check_docker_and_harbor_status

    settings = get_settings()
    repos = load_repositories_config(settings.genix_config_dir)
    models_cfg = load_models_config(settings.genix_config_dir)
    docker_ok, docker_msg, harbor_ok, harbor_ver = asyncio.run(check_docker_and_harbor_status())

    typer.echo("=== GENIX Environment Doctor ===")
    typer.echo(f"Python:      {_sys.version.split()[0]}")
    typer.echo(f"Git:         {'OK' if shutil.which('git') else 'MISSING'}")
    typer.echo(f"Harbor:      {f'OK (v{harbor_ver})' if harbor_ok else 'MISSING'}")
    typer.echo(f"Docker:      {'OK - ' + docker_msg if docker_ok else 'UNAVAILABLE - ' + docker_msg}")
    typer.echo(f"Repos:       {', '.join(f'{k} ({v.name}@{v.default_ref})' for k, v in repos.items())}")
    configured_providers = [
        pid
        for pid, pspec in models_cfg.providers.items()
        if os.environ.get(pspec.api_key_env, "").strip() or pid == "ollama"
    ]
    typer.echo(f"LLM Keys:    {', '.join(configured_providers) if configured_providers else 'None set (configure .env)'}")
    typer.echo(f"Workspace:   {settings.genix_workspace_dir}")


if __name__ == "__main__":
    cli()

"""Real integration tests against pallets/click and pipeline orchestration."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import get_settings, load_repositories_config
from app.database.repository import SQLAlchemyStore
from app.features.novelty import NoveltyVerificationAgent
from app.intelligence.scout import RepositoryScoutAgent
from app.orchestrator.engine import PipelineOrchestrator
from app.repository.adapters import get_repository_adapter
from app.repository.git_manager import GitManager
from app.schemas.models import (
    FeatureProposal,
    NoveltyVerdict,
    PipelineCreateRequest,
    PipelineStatus,
    StageName,
    StageStatus,
)
from app.services.llm_client import ModelRouter


@pytest.mark.asyncio
async def test_novelty_agent_deterministic_rejections(tmp_path: Path) -> None:
    router = ModelRouter()
    agent = NoveltyVerificationAgent(router)

    # Create minimal analysis
    from app.schemas.models import RepositoryAnalysis
    from datetime import datetime, timezone

    analysis = RepositoryAnalysis(
        repository_id="click",
        repository_name="pallets/click",
        commit_hash="a" * 40,
        language="python",
        total_files=1,
        source_file_count=1,
        test_file_count=0,
        total_lines=10,
        analyzed_at=datetime.now(timezone.utc),
    )

    bugfix_prop = FeatureProposal(
        feature_id="f-bug",
        feature_name="Fix bug in option parsing crash",
        category="cli",
        problem_statement="Fixes a crash when empty string is passed",
        user_motivation="Prevent crash",
        expected_behaviour="Does not crash",
        functional_requirements=["Handle empty string", "Return cleanly"],
        acceptance_criteria=["No exception", "Returns 0"],
    )
    res_bug = await agent.verify(tmp_path, analysis, bugfix_prop, [])
    assert not res_bug.is_novel
    assert res_bug.verdict == NoveltyVerdict.REJECTED_BUGFIX

    untestable_prop = FeatureProposal(
        feature_id="f-untest",
        feature_name="Improve developer ergonomics",
        category="cli",
        problem_statement="Make things feel nicer",
        user_motivation="Better UX",
        expected_behaviour="Feels smoother",
        functional_requirements=["Be nicer"],
        acceptance_criteria=[],
    )
    res_untest = await agent.verify(tmp_path, analysis, untestable_prop, [])
    assert not res_untest.is_novel
    assert res_untest.verdict == NoveltyVerdict.REJECTED_UNTESTABLE


@pytest.mark.asyncio
async def test_real_click_clone_baseline_and_scout(tmp_path: Path) -> None:
    """Real end-to-end verification of Stages 1-5 on pallets/click@8.1.8."""
    repos = load_repositories_config()
    click_spec = repos["click"]
    adapter = get_repository_adapter("click")
    gm = GitManager(workspace_dir=get_settings().genix_workspace_dir)

    # 1. Resolve real 40-char commit hash for release tag 8.5.1
    commit_res = await gm.resolve_commit(click_spec, "8.5.1")
    assert len(commit_res.resolved_commit) == 40
    assert commit_res.is_tag is True

    # 2. Checkout clean isolated copy
    ws_checkout = get_settings().runs_dir / "_pytest_click_it" / "checkout"
    await gm.checkout_clean_copy(
        click_spec, commit_res.resolved_commit, ws_checkout, force_recreate=True
    )
    await gm.verify_clean_at_commit(ws_checkout, commit_res.resolved_commit)

    # 3. Verify baseline tests pass on unmodified upstream commit
    baseline_ok, baseline_out = await adapter.setup_and_verify_baseline(ws_checkout, timeout=300)
    assert baseline_ok, f"Baseline tests failed:\n{baseline_out}"

    # 4. Run Agent 1 (Repository Scout) without LLM to test deterministic AST pipeline
    analysis_out = tmp_path / "scout_artifacts"
    scout = RepositoryScoutAgent(router=None)
    analysis = await scout.run(ws_checkout, click_spec, commit_res.resolved_commit, analysis_out)

    assert analysis.source_file_count >= 10
    assert analysis.test_file_count >= 10
    assert any("click.core.Command" in api for api in analysis.public_apis)
    assert (analysis_out / "repository_analysis.json").exists()
    assert (analysis_out / "architecture_summary.md").exists()
    assert (analysis_out / "dependency_graph.json").exists()
    assert (analysis_out / "source_inventory.json").exists()


@pytest.mark.asyncio
async def test_orchestrator_runs_stages_1_to_5_and_reports_missing_llm_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify orchestrator executes real Stages 1-5 and stops honestly without fabricating AI if no API key."""
    for env_var in ("OPENAI_API_KEY", "GENIX_LLM_API_KEY"):
        monkeypatch.delenv(env_var, raising=False)

    store = SQLAlchemyStore(f"sqlite:///{(tmp_path / 'orch.db').as_posix()}")
    orchestrator = PipelineOrchestrator(store=store)

    run = orchestrator.create_run(
        PipelineCreateRequest(
            repository_id="click",
            commit_ref="8.5.1",
            num_tasks=5,
            provider="openai",
            model="gpt-4o",
        )
    )
    detail = await orchestrator.execute_run(run.run_id)

    # Stages 1-5 succeed cleanly; stops before stage 6 due to missing OPENAI_API_KEY
    assert detail.status == PipelineStatus.FAILED
    assert detail.resolved_commit is not None and len(detail.resolved_commit) == 40
    assert detail.baseline_passed is True
    assert "OPENAI_API_KEY" in (detail.error or "")

    stage_map = {s.stage: s.status for s in detail.stages}
    assert stage_map[StageName.REPOSITORY_SELECTION] == StageStatus.COMPLETED
    assert stage_map[StageName.COMMIT_RESOLUTION] == StageStatus.COMPLETED
    assert stage_map[StageName.REPOSITORY_CLONING] == StageStatus.COMPLETED
    assert stage_map[StageName.BASELINE_VERIFICATION] == StageStatus.COMPLETED
    assert stage_map[StageName.REPOSITORY_ANALYSIS] == StageStatus.COMPLETED

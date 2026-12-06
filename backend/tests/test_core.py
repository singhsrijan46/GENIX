"""Core backend unit and integration tests for GENIX."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import RepositorySpec, load_models_config, load_repositories_config
from app.database.repository import SQLAlchemyStore
from app.harbor.packager import HarborPackagingAgent
from app.intelligence.ast_analyzer import analyze_repository_structure
from app.intelligence.scout import RepositoryScoutAgent
from app.main import app
from app.mutation.tester import _ASTMutantGenerator, _TextLineMutantGenerator, _parse_patch_added_lines
from app.repository.adapters import get_repository_adapter
from app.test_generation.engineer import assert_offline_safe_tests
from app.schemas.models import (
    FeatureProposal,
    ImplementationResult,
    NoveltyAssessment,
    NoveltyVerdict,
    PipelineStatus,
    StageName,
    StageStatus,
    TaskRecord,
    TaskSpecification,
    TaskStatus,
    TestSuiteArtifacts,
)
from app.security import (
    ensure_within_directory,
    redact_secrets,
    validate_git_ref,
    validate_identifier,
    wrap_untrusted_content,
)


def test_configs_load_supported_repos_and_models() -> None:
    repos = load_repositories_config()
    assert set(repos.keys()) == {"click", "zod", "jsoncpp"}
    assert repos["click"].name == "pallets/click"
    assert repos["click"].test_framework == "pytest"
    assert repos["zod"].package_manager == "pnpm"
    assert repos["jsoncpp"].test_framework == "ctest"

    models = load_models_config()
    assert "openai" in models.providers
    assert "feature_discovery" in models.agent_roles
    assert "reference_implementation" in models.agent_roles


def test_security_helpers_block_traversal_and_redact_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-testsecretvalue1234567890")
    redacted = redact_secrets("Error using key sk-testsecretvalue1234567890 in header")
    assert "sk-testsecretvalue1234567890" not in redacted
    assert "REDACTED" in redacted

    assert validate_identifier("run-2026-01") == "run-2026-01"
    with pytest.raises(ValueError):
        validate_identifier("../escape")
    with pytest.raises(ValueError):
        validate_identifier("bad;cmd")

    assert validate_git_ref("8.1.8") == "8.1.8"
    with pytest.raises(ValueError):
        validate_git_ref("--upload-pack=evil")

    inside = ensure_within_directory(tmp_path, tmp_path / "sub" / "file.txt")
    assert inside == (tmp_path / "sub" / "file.txt").resolve()
    with pytest.raises(ValueError):
        ensure_within_directory(tmp_path, tmp_path / ".." / "outside.txt")

    wrapped = wrap_untrusted_content("src/core.py", "print('hello')")
    assert "<UNTRUSTED_DATA" in wrapped
    assert "print('hello')" in wrapped


def test_sqlite_store_lifecycle_and_stats(tmp_path: Path) -> None:
    db_path = tmp_path / "test_genix.db"
    store = SQLAlchemyStore(f"sqlite:///{db_path.as_posix()}")

    run = store.create_pipeline_run(
        run_id="run-test-001",
        repository_id="click",
        repository_name="pallets/click",
        requested_ref="8.1.8",
        num_tasks=5,
        provider="openai",
        model="gpt-4o",
        config_snapshot={"repository_id": "click", "num_tasks": 5},
    )
    assert run.run_id == "run-test-001"
    assert len(run.stages) == 16
    assert run.status == PipelineStatus.PENDING

    store.update_stage(
        "run-test-001",
        StageName.COMMIT_RESOLUTION,
        status=StageStatus.COMPLETED,
        duration_seconds=1.25,
        message="Resolved",
    )
    store.update_pipeline_run(
        "run-test-001",
        status=PipelineStatus.COMPLETED,
        progress_percent=100.0,
        duration_seconds=42.0,
    )
    entry = store.append_log("run-test-001", "Completed run", level="INFO")
    assert entry.message == "Completed run"

    stats = store.get_overview_stats()
    assert stats.total_runs == 1
    assert stats.completed_runs == 1
    assert stats.pipeline_success_rate == 100.0
    assert stats.repository_distribution["click"] == 1


@pytest.mark.asyncio
async def test_ast_analyzer_and_scout_artifacts(tmp_path: Path) -> None:
    repo_dir = tmp_path / "sample_repo"
    (repo_dir / "src" / "click").mkdir(parents=True)
    (repo_dir / "tests").mkdir(parents=True)

    (repo_dir / "src" / "click" / "__init__.py").write_text(
        '__all__ = ["Command", "option"]\nfrom .core import Command\nfrom .decorators import option\n',
        encoding="utf-8",
    )
    (repo_dir / "src" / "click" / "core.py").write_text(
        '"""Core module."""\n\nclass Context:\n    pass\n\nclass Command:\n    """CLI Command."""\n    def invoke(self, ctx: Context) -> None:\n        return None\n',
        encoding="utf-8",
    )
    (repo_dir / "src" / "click" / "decorators.py").write_text(
        'def option(name: str) -> str:\n    return name\n',
        encoding="utf-8",
    )
    (repo_dir / "tests" / "test_core.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )

    spec = RepositorySpec(
        id="click",
        name="pallets/click",
        display_name="Click",
        url="https://github.com/pallets/click.git",
        language="python",
        license="BSD-3-Clause",
        description="Click",
        default_ref="8.1.8",
        package_manager="pip",
        install_command="pip install -e .",
        test_framework="pytest",
        test_command="pytest",
        source_dirs=["src/click"],
        test_dirs=["tests"],
        docker_base_image="python:3.11-slim",
    )

    out_dir = tmp_path / "analysis_out"
    scout = RepositoryScoutAgent(router=None)
    analysis = await scout.run(repo_dir, spec, "a" * 40, out_dir)

    assert analysis.source_file_count == 3
    assert analysis.test_file_count == 1
    assert any("Command" in api for api in analysis.public_apis)
    assert (out_dir / "repository_analysis.json").exists()
    assert (out_dir / "architecture_summary.md").exists()
    assert (out_dir / "dependency_graph.json").exists()
    assert (out_dir / "source_inventory.json").exists()


def test_harbor_packaging_matches_harbor_025_schema(tmp_path: Path) -> None:
    from harbor.models.task.task import Task as HarborTask

    adapter = get_repository_adapter("click")
    packager = HarborPackagingAgent()
    pkg_dir = tmp_path / "task_01"

    task_spec = TaskSpecification(
        task_id="run-1-task_01",
        feature_id="feat-01",
        title="Add --show-default-source flag support to Option",
        category="cli-options",
        complexity="medium",
        description="Expose source metadata for option defaults.",
        context="Users want to know where default values originated.",
        feature_requirements=["Add option attribute", "Format default source"],
        expected_behaviour="Shows source in help output when enabled.",
        acceptance_criteria=["Positive case passes", "Negative case raises ValueError"],
        edge_cases=["Empty default"],
        constraints=["Preserve existing help output when disabled"],
        technical_context="Modify src/click/core.py",
        relevant_modules=["src/click/core.py"],
        instruction_markdown="# Add --show-default-source\n\nImplement the feature.\n",
    )
    tests = TestSuiteArtifacts(
        task_id="run-1-task_01",
        test_file_path="test_feature.py",
        test_code="def test_feature_behavior():\n    assert 1 + 1 == 2\n",
        fail_to_pass=["test_feature.py::test_feature_behavior"],
        pass_to_pass=["tests/test_basic.py"],
        test_sh=adapter.render_test_sh("test_feature.py"),
    )
    impl = ImplementationResult(
        task_id="run-1-task_01",
        patch_content="diff --git a/src/click/core.py b/src/click/core.py\n--- a/src/click/core.py\n+++ b/src/click/core.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n",
        modified_files=["src/click/core.py"],
        patch_applies_cleanly=True,
        feature_tests_passed=True,
        regression_tests_passed=True,
    )

    packager.package_task(
        package_dir=pkg_dir,
        task_spec=task_spec,
        repo_spec=adapter.spec,
        adapter=adapter,
        base_commit="b" * 40,
        tests=tests,
        implementation=impl,
    )

    assert (pkg_dir / "instruction.md").exists()
    assert (pkg_dir / "task.toml").exists()
    assert (pkg_dir / "environment" / "Dockerfile").exists()
    assert (pkg_dir / "solution" / "solution.patch").exists()
    assert (pkg_dir / "solution" / "solve.sh").exists()
    assert (pkg_dir / "tests" / "test_feature.py").exists()
    assert (pkg_dir / "tests" / "fail_to_pass.json").exists()
    assert (pkg_dir / "tests" / "pass_to_pass.json").exists()
    assert (pkg_dir / "tests" / "test.sh").exists()

    # Validate directly using Harbor 0.25.0 Task loader and static linter
    harbor_task = HarborTask(pkg_dir)
    assert harbor_task.config.metadata["base_commit"] == "b" * 40
    assert harbor_task.config.metadata["repository"] == "pallets/click"

    # Check fractional reward grading formula presence in test.sh
    test_sh = (pkg_dir / "tests" / "test.sh").read_text(encoding="utf-8")
    assert "effective_total" in test_sh
    assert "reward = round(passed / effective_total, 4)" in test_sh


def test_offline_test_guard_and_text_mutator() -> None:
    assert_offline_safe_tests("def test_local():\n    assert 1 == 1\n")
    with pytest.raises(ValueError):
        assert_offline_safe_tests("import requests\ndef test_net():\n    requests.get('https://api.example.org')\n")

    ts_src = "export function ok(v: unknown) {\n  if (v === null) { return true; }\n  return false;\n}\n"
    muts = _TextLineMutantGenerator(ts_src, "src/index.ts", {2, 3}).generate(max_mutants=4)
    assert len(muts) >= 2
    assert any(m[0] == "flip_equality" for m in muts)


def test_mutation_ast_generator_and_diff_parser() -> None:
    patch = (
        "diff --git a/src/click/core.py b/src/click/core.py\n"
        "--- a/src/click/core.py\n"
        "+++ b/src/click/core.py\n"
        "@@ -1,2 +1,5 @@\n"
        " def check(x):\n"
        "+    if x == 10:\n"
        "+        return True\n"
        "+    return False\n"
    )
    added = _parse_patch_added_lines(patch)
    assert added["src/click/core.py"] == {2, 3, 4}

    src = "def check(x):\n    if x == 10:\n        return True\n    return False\n"
    mutants = _ASTMutantGenerator(src, "src/click/core.py", added["src/click/core.py"]).generate()
    assert len(mutants) >= 3
    assert any(m[0] == "negate_condition" for m in mutants)


def test_fastapi_endpoints() -> None:
    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_repos = client.get("/api/repositories")
        assert r_repos.status_code == 200
        repo_ids = {item["id"] for item in r_repos.json()}
        assert repo_ids == {"click", "zod", "jsoncpp"}

        r_overview = client.get("/api/overview")
        assert r_overview.status_code == 200
        assert "total_runs" in r_overview.json()

        r_settings = client.get("/api/settings")
        assert r_settings.status_code == 200
        assert "providers" in r_settings.json()
        assert "harbor_available" in r_settings.json()

        r_bad = client.post("/api/pipelines", json={"repository_id": "unknown_repo"})
        assert r_bad.status_code == 400

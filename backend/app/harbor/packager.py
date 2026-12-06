"""Agent 10: Harbor Packaging Agent - packages tasks into Harbor 0.25.x format."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict

from app.config import RepositorySpec
from app.repository.adapters import BaseRepositoryAdapter
from app.schemas.models import (
    ImplementationResult,
    TaskSpecification,
    TestSuiteArtifacts,
)


def _sanitize_task_slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-.").lower()
    return slug or "task"


class HarborPackagingAgent:
    """Agent 10: Produces self-contained Harbor 0.25.x task directories and verifies schema."""

    def build_task_toml(
        self,
        *,
        task_spec: TaskSpecification,
        repo_spec: RepositorySpec,
        base_commit: str,
    ) -> str:
        from harbor.models.task.config import (
            AgentConfig,
            Author,
            EnvironmentConfig,
            NetworkMode,
            PackageInfo,
            TaskConfig,
            TaskOS,
            VerifierConfig,
        )

        pkg_short = _sanitize_task_slug(task_spec.task_id)
        metadata: Dict[str, Any] = {
            "repository": repo_spec.name,
            "repository_id": repo_spec.id,
            "repository_url": repo_spec.url,
            "base_commit": base_commit,
            "license": repo_spec.license,
            "language": repo_spec.language,
            "category": task_spec.category,
            "complexity": task_spec.complexity,
            "feature_id": task_spec.feature_id,
            "relevant_modules": task_spec.relevant_modules,
            "generated_by": "GENIX",
        }

        cfg = TaskConfig(
            schema_version="1.4",
            task=PackageInfo(
                name=f"genix/{pkg_short}",
                version="1.0.0",
                description=task_spec.title,
                authors=[Author(name="GENIX Task Factory")],
                keywords=[repo_spec.id, repo_spec.language, "feature-development"],
            ),
            metadata=metadata,
            verifier=VerifierConfig(
                timeout_sec=900.0,
                network_mode=NetworkMode.NO_NETWORK,
            ),
            agent=AgentConfig(
                timeout_sec=900.0,
                network_mode=NetworkMode.NO_NETWORK,
            ),
            environment=EnvironmentConfig(
                build_timeout_sec=600.0,
                os=TaskOS.LINUX,
                network_mode=NetworkMode.NO_NETWORK,
            ),
        )
        return cfg.model_dump_toml()

    def package_task(
        self,
        *,
        package_dir: Path,
        task_spec: TaskSpecification,
        repo_spec: RepositorySpec,
        adapter: BaseRepositoryAdapter,
        base_commit: str,
        tests: TestSuiteArtifacts,
        implementation: ImplementationResult,
    ) -> Path:
        """Write the complete Harbor 0.25.x task package and validate it with Harbor's Task loader."""
        from harbor.models.task.task import Task as HarborTask

        package_dir.mkdir(parents=True, exist_ok=True)
        env_dir = package_dir / "environment"
        sol_dir = package_dir / "solution"
        tests_dir = package_dir / "tests"
        env_dir.mkdir(parents=True, exist_ok=True)
        sol_dir.mkdir(parents=True, exist_ok=True)
        tests_dir.mkdir(parents=True, exist_ok=True)

        # 1. instruction.md
        (package_dir / "instruction.md").write_text(
            task_spec.instruction_markdown, encoding="utf-8", newline="\n"
        )

        # 2. environment/Dockerfile
        (env_dir / "Dockerfile").write_text(
            adapter.render_dockerfile(base_commit), encoding="utf-8", newline="\n"
        )

        # 3. solution/solution.patch + solution/solve.sh (required by Harbor OracleAgent)
        (sol_dir / "solution.patch").write_text(
            implementation.patch_content, encoding="utf-8", newline="\n"
        )
        solve_sh = (
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "cd /app\n"
            "if [ ! -s /solution/solution.patch ]; then\n"
            "  echo 'Empty solution.patch' >&2\n"
            "  exit 1\n"
            "fi\n"
            "git apply /solution/solution.patch\n"
        )
        (sol_dir / "solve.sh").write_text(solve_sh, encoding="utf-8", newline="\n")

        # 4. tests/
        (tests_dir / tests.test_file_path).write_text(
            tests.test_code, encoding="utf-8", newline="\n"
        )
        (tests_dir / "fail_to_pass.json").write_text(
            json.dumps(tests.fail_to_pass, indent=2), encoding="utf-8", newline="\n"
        )
        (tests_dir / "pass_to_pass.json").write_text(
            json.dumps(tests.pass_to_pass, indent=2), encoding="utf-8", newline="\n"
        )
        (tests_dir / "test.sh").write_text(
            tests.test_sh, encoding="utf-8", newline="\n"
        )

        # 5. task.toml
        toml_text = self.build_task_toml(
            task_spec=task_spec,
            repo_spec=repo_spec,
            base_commit=base_commit,
        )
        (package_dir / "task.toml").write_text(toml_text, encoding="utf-8", newline="\n")

        # Validate package structure against installed Harbor 0.25.0 Task class
        HarborTask(package_dir)

        # Also run Harbor's static linter (excluding shared-verifier & root-agent which apply to multi-container tasks)
        from harbor.lint import lint_task
        from harbor.lint.models import DEFAULT_RULES, LintRule

        rules = set(DEFAULT_RULES) - {LintRule.SHARED_VERIFIER, LintRule.ROOT_AGENT}
        findings = lint_task(package_dir, selected_rules=rules)
        if findings:
            formatted = "; ".join(f"[{f.rule}] {f.message}" for f in findings)
            raise ValueError(f"Harbor lint check failed for {package_dir.name}: {formatted}")

        return package_dir

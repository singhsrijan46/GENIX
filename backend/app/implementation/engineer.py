"""Agent 7: Implementation Agent - generates reference solution, tests it, repairs failures, emits solution.patch."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.config import RepositorySpec, get_settings
from app.repository.adapters import BaseRepositoryAdapter
from app.repository.git_manager import GitManager
from app.schemas.models import (
    ImplementationResult,
    RepairAttemptRecord,
    RepositoryAnalysis,
    TaskSpecification,
    TestSuiteArtifacts,
)
from app.security import ensure_within_directory, wrap_untrusted_content
from app.services.llm_client import ModelRouter


class _FileEdit(BaseModel):
    file_path: str
    content: str


class _ImplementationPlan(BaseModel):
    summary: str
    edits: List[_FileEdit] = Field(default_factory=list)


class ImplementationAgent:
    """Agent 7: Builds the reference implementation in an isolated task workspace and generates solution.patch."""

    def __init__(self, router: ModelRouter, git_manager: GitManager) -> None:
        self.router = router
        self.git_manager = git_manager

    def _gather_target_files(
        self, repo_dir: Path, task_spec: TaskSpecification, analysis: RepositoryAnalysis
    ) -> str:
        blocks: List[str] = []
        seen: set[str] = set()
        candidates = list(task_spec.relevant_modules)
        for mod in analysis.modules:
            if mod.file_path not in candidates and len(candidates) < 6:
                candidates.append(mod.file_path)

        for rel in candidates[:6]:
            if rel in seen:
                continue
            seen.add(rel)
            p = repo_dir / rel
            if p.exists() and p.is_file():
                content = p.read_text(encoding="utf-8", errors="replace")
                blocks.append(wrap_untrusted_content(rel, content, max_chars=14000))
        return "\n\n".join(blocks)

    async def implement_and_verify(
        self,
        *,
        task_spec: TaskSpecification,
        tests: TestSuiteArtifacts,
        repo_spec: RepositorySpec,
        adapter: BaseRepositoryAdapter,
        analysis: RepositoryAnalysis,
        base_commit: str,
        task_workspace_dir: Path,
        solution_output_dir: Path,
        log_fn=None,
    ) -> ImplementationResult:
        settings = get_settings()
        max_attempts = max(1, settings.genix_max_repair_attempts)

        # Create clean isolated checkout for this task
        await self.git_manager.checkout_clean_copy(
            repo_spec,
            base_commit,
            task_workspace_dir,
            force_recreate=True,
        )
        await adapter.setup_and_verify_baseline(task_workspace_dir, timeout=settings.genix_test_timeout)

        source_context = self._gather_target_files(task_workspace_dir, task_spec, analysis)
        repair_attempts: List[RepairAttemptRecord] = []
        last_error_context = ""
        last_test_output = ""
        modified_files: List[str] = []
        patch_content = ""
        feature_passed = False
        regression_passed = False

        system_prompt = (
            "You are Agent 7 (Implementation Agent) in GENIX.\n"
            "Implement the requested new feature cleanly inside the repository source files.\n\n"
            "STRICT RULES:\n"
            "1. Only edit or add repository source files (and __init__.py exports if needed). NEVER edit test files.\n"
            "2. Preserve all existing public APIs, signatures, and behaviours.\n"
            "3. Follow the repository's coding conventions, typing annotations, and docstrings.\n"
            "4. Return complete updated file contents for each modified file in `edits`.\n"
            "5. Avoid unnecessary modifications outside the feature scope."
        )

        for attempt in range(1, max_attempts + 1):
            if log_fn:
                await log_fn(f"Implementation attempt {attempt}/{max_attempts} for {task_spec.task_id}")

            # Reset repo to clean base commit before applying each attempt's edits
            await self.git_manager.checkout_clean_copy(
                repo_spec,
                base_commit,
                task_workspace_dir,
                force_recreate=False,
            )

            user_prompt = (
                f"Repository: {repo_spec.name} ({repo_spec.language})\n"
                f"Task Specification:\n{task_spec.instruction_markdown}\n\n"
                f"Feature Test Requirements (make sure all these behavioural assertions pass):\n"
                f"{wrap_untrusted_content('feature_tests', tests.test_code, max_chars=8000)}\n\n"
                f"Current Source Files:\n{source_context}\n"
            )
            if last_error_context:
                user_prompt += (
                    f"\nPrevious attempt FAILED. Diagnose the root cause and fix the implementation:\n"
                    f"{wrap_untrusted_content('test_failure_logs', last_error_context, max_chars=6000)}\n"
                )

            plan = await self.router.generate_structured(
                role="reference_implementation",
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema=_ImplementationPlan,
            )

            modified_files = []
            for edit in plan.edits:
                rel = edit.file_path.lstrip("/").replace("\\", "/")
                if rel.startswith("tests/") or rel.startswith(".genix"):
                    continue
                target_file = ensure_within_directory(task_workspace_dir, task_workspace_dir / rel)
                target_file.parent.mkdir(parents=True, exist_ok=True)
                target_file.write_text(edit.content, encoding="utf-8")
                modified_files.append(rel)

            # Generate patch immediately (excluding temporary test file)
            patch_content = await self.git_manager.generate_diff_patch(task_workspace_dir)

            # Reinstall editable package if needed & run feature tests + full regression suite
            transient_test = task_workspace_dir / f".genix_verify_{tests.test_file_path}"
            try:
                transient_test.write_text(tests.test_code, encoding="utf-8")
                feat_res = await adapter.run_test_command(
                    task_workspace_dir,
                    test_files=[str(transient_test)],
                    timeout=settings.genix_test_timeout,
                )
            finally:
                if transient_test.exists():
                    transient_test.unlink()

            reg_res = await adapter.run_test_command(
                task_workspace_dir,
                timeout=settings.genix_test_timeout,
            )

            feature_passed = feat_res.ok
            regression_passed = reg_res.ok
            combined_out = (
                f"=== Feature Tests (exit={feat_res.returncode}) ===\n{feat_res.stdout}\n{feat_res.stderr}\n"
                f"=== Regression Suite (exit={reg_res.returncode}) ===\n{reg_res.stdout}\n{reg_res.stderr}"
            )
            last_test_output = combined_out[:8000]

            repair_attempts.append(
                RepairAttemptRecord(
                    attempt=attempt,
                    succeeded=feature_passed and regression_passed,
                    feature_tests_passed=1 if feature_passed else 0,
                    feature_tests_total=1,
                    regression_passed=regression_passed,
                    error_summary="" if (feature_passed and regression_passed) else combined_out[:1200],
                    patch_size_bytes=len(patch_content.encode("utf-8")),
                )
            )

            if feature_passed and regression_passed and patch_content.strip():
                break

            last_error_context = combined_out[:6000]
            # Refresh source_context with failed edits? Keep original clean base files + error logs
            # so repair doesn't drift, or include failed patch for reference:
            if patch_content:
                last_error_context = f"Failed patch:\n{patch_content[:3000]}\n\n{last_error_context}"

        # Verify patch applies cleanly to a clean checkout of base_commit
        await self.git_manager.checkout_clean_copy(
            repo_spec,
            base_commit,
            task_workspace_dir,
            force_recreate=False,
        )
        applies_cleanly, apply_msg = await self.git_manager.check_and_apply_patch(
            task_workspace_dir, patch_content, dry_run=True
        )

        solution_output_dir.mkdir(parents=True, exist_ok=True)
        (solution_output_dir / "solution.patch").write_text(
            patch_content, encoding="utf-8", newline="\n"
        )

        return ImplementationResult(
            task_id=task_spec.task_id,
            patch_content=patch_content,
            modified_files=modified_files,
            patch_applies_cleanly=applies_cleanly,
            feature_tests_passed=feature_passed,
            regression_tests_passed=regression_passed,
            repair_attempts=repair_attempts,
            test_output=last_test_output,
        )

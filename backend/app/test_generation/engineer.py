"""Agent 6: Test Engineer Agent - generates independent feature tests from requirements."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import List

from pydantic import BaseModel, Field

from app.config import RepositorySpec
from app.repository.adapters import BaseRepositoryAdapter
from app.schemas.models import RepositoryAnalysis, TaskSpecification, TestSuiteArtifacts
from app.security import wrap_untrusted_content
from app.services.llm_client import ModelRouter


_DISALLOWED_NET_PATTERNS = [
    re.compile(r"\bimport\s+(?:requests|httpx|aiohttp|urllib\.request)\b"),
    re.compile(r"\bfrom\s+(?:requests|httpx|aiohttp|urllib\.request)\s+import\b"),
    re.compile(r"https?://(?!localhost|127\.0\.0\.1|example\.com)", re.I),
]


def assert_offline_safe_tests(test_code: str) -> None:
    """Reject generated tests that appear to require external network access."""
    for pat in _DISALLOWED_NET_PATTERNS:
        match = pat.search(test_code)
        if match:
            raise ValueError(
                f"Generated test violates offline isolation rule (matched {match.group(0)!r})"
            )


class _GeneratedTestOutput(BaseModel):
    test_code: str
    fail_to_pass_tests: List[str] = Field(default_factory=list)
    regression_checks: List[str] = Field(default_factory=list)


class TestEngineerAgent:
    """Agent 6: Generates requirement-driven feature tests and verifies baseline failure."""

    def __init__(self, router: ModelRouter) -> None:
        self.router = router

    def _gather_test_conventions(self, repo_dir: Path, analysis: RepositoryAnalysis) -> str:
        samples: List[str] = []
        test_items = [i for i in analysis.source_inventory if i.kind == "test"]
        for item in test_items[:2]:
            p = repo_dir / item.path
            if p.exists():
                samples.append(
                    wrap_untrusted_content(item.path, p.read_text(encoding="utf-8", errors="replace")[:2500], 2500)
                )
        for mod_rel in analysis.modules[:4]:
            if any(m in mod_rel.file_path for m in ("core.py", "decorators.py", "__init__.py")):
                p = repo_dir / mod_rel.file_path
                if p.exists():
                    samples.append(
                        wrap_untrusted_content(mod_rel.file_path, p.read_text(encoding="utf-8", errors="replace")[:2500], 2500)
                    )
        return "\n\n".join(samples)

    def _extract_python_test_names(self, test_code: str) -> List[str]:
        names: List[str] = []
        try:
            tree = ast.parse(test_code)
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                    names.append(node.name)
                elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                    for item in node.body:
                        if isinstance(item, ast.FunctionDef) and item.name.startswith("test_"):
                            names.append(f"{node.name}::{item.name}")
        except SyntaxError:
            pass
        return names

    def _collect_existing_test_files(self, analysis: RepositoryAnalysis) -> List[str]:
        return [i.path for i in analysis.source_inventory if i.kind == "test"][:50]

    async def generate_and_verify(
        self,
        *,
        task_spec: TaskSpecification,
        repo_spec: RepositorySpec,
        adapter: BaseRepositoryAdapter,
        analysis: RepositoryAnalysis,
        baseline_repo_dir: Path,
        task_output_tests_dir: Path,
    ) -> TestSuiteArtifacts:
        conventions = self._gather_test_conventions(baseline_repo_dir, analysis)
        relevant_code: List[str] = []
        for rel in task_spec.relevant_modules[:4]:
            p = baseline_repo_dir / rel
            if p.exists() and p.is_file():
                relevant_code.append(
                    wrap_untrusted_content(rel, p.read_text(encoding="utf-8", errors="replace")[:3500], 3500)
                )

        system_prompt = (
            "You are Agent 6 (Test Engineer Agent) in GENIX.\n"
            "Generate thorough, independent feature tests based STRICTLY on the task specification and acceptance criteria.\n\n"
            "CRITICAL RULES:\n"
            "1. Test observable behaviour and public APIs, NOT private implementation details.\n"
            "2. Include:\n"
            "   - Positive cases (core expected behaviour)\n"
            "   - Negative cases (invalid inputs, error conditions)\n"
            "   - Boundary cases (empty values, limits, defaults)\n"
            "   - Edge cases listed in the task specification\n"
            "   - Regression sanity checks ensuring existing library behaviour still works\n"
            "3. Tests must be completely self-contained, deterministic, and require NO external network access or credentials.\n"
            "4. For Python / pytest in Click, use `click.testing.CliRunner` where CLI invocation is tested, and make sure "
            "the test file has ZERO syntax errors.\n"
            "5. The test file MUST fail on the unmodified baseline repository (because the new feature does not exist yet), "
            "not because of broken test syntax."
        )

        user_prompt = (
            f"Repository: {repo_spec.name} ({repo_spec.language}, test framework: {repo_spec.test_framework})\n"
            f"Task Specification:\n{task_spec.instruction_markdown}\n\n"
            f"Relevant Existing Source Context:\n{''.join(relevant_code)}\n\n"
            f"Repository Test Conventions:\n{conventions}\n\n"
            "Return JSON matching _GeneratedTestOutput with complete runnable test code in `test_code`."
        )

        generated = await self.router.generate_structured(
            role="test_generation",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=_GeneratedTestOutput,
        )

        test_code = generated.test_code.strip() + "\n"
        try:
            assert_offline_safe_tests(test_code)
        except ValueError as net_exc:
            repair_prompt = (
                f"{net_exc}. Rewrite the test suite to be 100% offline with zero external network imports or URLs.\n"
                f"Current code:\n```\n{test_code}\n```"
            )
            generated = await self.router.generate_structured(
                role="test_generation",
                system_prompt=system_prompt,
                user_prompt=repair_prompt,
                schema=_GeneratedTestOutput,
            )
            test_code = generated.test_code.strip() + "\n"
            assert_offline_safe_tests(test_code)

        if repo_spec.language == "python":
            # Verify Python syntax validity, retry once if invalid
            try:
                ast.parse(test_code)
            except SyntaxError as exc:
                repair_prompt = (
                    f"The generated Python test file had a SyntaxError: {exc}\n"
                    f"Fix the syntax error and return valid JSON:\n```python\n{test_code}\n```"
                )
                generated = await self.router.generate_structured(
                    role="test_generation",
                    system_prompt=system_prompt,
                    user_prompt=repair_prompt,
                    schema=_GeneratedTestOutput,
                )
                test_code = generated.test_code.strip() + "\n"
                ast.parse(test_code)

        test_rel_path = adapter.feature_test_rel_path()
        task_output_tests_dir.mkdir(parents=True, exist_ok=True)
        test_file_disk = task_output_tests_dir / test_rel_path
        test_file_disk.write_text(test_code, encoding="utf-8")

        # Run independent baseline failure check in a temporary scratch location inside baseline_repo_dir
        # Copy test into a transient path, run test command, and immediately remove it to keep baseline clean
        transient_test = baseline_repo_dir / f".genix_tmp_{test_rel_path}"
        baseline_failed = False
        baseline_output = ""
        independent_verified = False
        try:
            transient_test.write_text(test_code, encoding="utf-8")
            res = await adapter.run_test_command(
                baseline_repo_dir,
                test_files=[str(transient_test)],
                timeout=180,
            )
            baseline_output = f"exit={res.returncode}\n{res.stdout}\n{res.stderr}"
            # Expect non-zero exit (tests fail on baseline) and not collection-time SyntaxError
            has_syntax_err = "SyntaxError" in baseline_output or "IndentationError" in baseline_output
            baseline_failed = (res.returncode != 0) and not has_syntax_err
            independent_verified = not has_syntax_err
        finally:
            if transient_test.exists():
                transient_test.unlink()

        extracted_tests = (
            self._extract_python_test_names(test_code)
            if repo_spec.language == "python"
            else generated.fail_to_pass_tests
        )
        fail_to_pass = [f"{test_rel_path}::{name}" for name in extracted_tests] or generated.fail_to_pass_tests
        pass_to_pass = self._collect_existing_test_files(analysis)

        test_sh = adapter.render_test_sh(test_rel_path)
        (task_output_tests_dir / "fail_to_pass.json").write_text(
            json.dumps(fail_to_pass, indent=2), encoding="utf-8"
        )
        (task_output_tests_dir / "pass_to_pass.json").write_text(
            json.dumps(pass_to_pass, indent=2), encoding="utf-8"
        )
        (task_output_tests_dir / "test.sh").write_text(test_sh, encoding="utf-8", newline="\n")

        return TestSuiteArtifacts(
            task_id=task_spec.task_id,
            test_file_path=test_rel_path,
            test_code=test_code,
            fail_to_pass=fail_to_pass,
            pass_to_pass=pass_to_pass,
            test_sh=test_sh,
            independent_verified=independent_verified,
            baseline_failed_as_expected=baseline_failed,
            baseline_output=baseline_output[:4000],
        )

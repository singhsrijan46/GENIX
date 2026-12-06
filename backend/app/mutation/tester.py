"""Agent 9: Mutation Testing Agent - verifies feature test suite sensitivity."""

from __future__ import annotations

import ast
import copy
import re
from pathlib import Path
from typing import Dict, List, Set, Tuple

from app.config import RepositorySpec
from app.repository.adapters import BaseRepositoryAdapter
from app.repository.git_manager import GitManager
from app.schemas.models import (
    MutationAttempt,
    MutationReport,
    TestSuiteArtifacts,
)
from app.security import ensure_within_directory


def _parse_patch_added_lines(patch_content: str) -> Dict[str, Set[int]]:
    """Parse unified git diff to find new-file line numbers modified or added per file."""
    added_by_file: Dict[str, Set[int]] = {}
    current_file: str | None = None
    new_line = 0

    for line in patch_content.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            added_by_file.setdefault(current_file, set())
        elif line.startswith("@@ ") and current_file:
            match = re.search(r"\+(\d+)(?:,(\d+))?", line)
            if match:
                new_line = int(match.group(1))
        elif current_file and not line.startswith("---"):
            if line.startswith("+"):
                added_by_file[current_file].add(new_line)
                new_line += 1
            elif line.startswith("-"):
                pass
            else:
                new_line += 1
    return added_by_file


class _ASTMutantGenerator:
    """Generates targeted Python AST mutants within lines touched by solution.patch."""

    def __init__(self, source: str, rel_path: str, touched_lines: Set[int]) -> None:
        self.source = source
        self.rel_path = rel_path
        self.touched_lines = touched_lines

    def generate(self, max_mutants: int = 8) -> List[Tuple[str, str, str]]:
        """Return list of (mutation_type, description, mutated_source)."""
        try:
            tree = ast.parse(self.source)
        except SyntaxError:
            return []

        candidates: List[Tuple[str, str, ast.AST]] = []

        # Collect candidate node paths inside touched lines (or whole file if touched_lines empty)
        for idx, node in enumerate(ast.walk(tree)):
            lineno = getattr(node, "lineno", None)
            if self.touched_lines and lineno not in self.touched_lines:
                continue

            if isinstance(node, ast.If) and len(candidates) < max_mutants * 2:
                mutated = copy.deepcopy(tree)
                target = list(ast.walk(mutated))[idx]
                if isinstance(target, ast.If):
                    target.test = ast.UnaryOp(op=ast.Not(), operand=target.test)
                    ast.fix_missing_locations(mutated)
                    candidates.append(
                        (
                            "negate_condition",
                            f"Negated `if` condition at {self.rel_path}:{lineno}",
                            mutated,
                        )
                    )
            elif isinstance(node, ast.Compare) and node.ops and len(candidates) < max_mutants * 2:
                op = node.ops[0]
                swap_map = {
                    ast.Eq: ast.NotEq,
                    ast.NotEq: ast.Eq,
                    ast.Lt: ast.GtE,
                    ast.GtE: ast.Lt,
                    ast.Gt: ast.LtE,
                    ast.LtE: ast.Gt,
                    ast.In: ast.NotIn,
                    ast.NotIn: ast.In,
                    ast.Is: ast.IsNot,
                    ast.IsNot: ast.Is,
                }
                new_op_cls = swap_map.get(type(op))
                if new_op_cls:
                    mutated = copy.deepcopy(tree)
                    target = list(ast.walk(mutated))[idx]
                    if isinstance(target, ast.Compare) and target.ops:
                        target.ops[0] = new_op_cls()
                        ast.fix_missing_locations(mutated)
                        candidates.append(
                            (
                                "flip_comparison",
                                f"Inverted comparison operator at {self.rel_path}:{lineno}",
                                mutated,
                            )
                        )
            elif isinstance(node, ast.Return) and node.value is not None and len(candidates) < max_mutants * 2:
                mutated = copy.deepcopy(tree)
                target = list(ast.walk(mutated))[idx]
                if isinstance(target, ast.Return):
                    target.value = ast.Constant(value=None)
                    ast.fix_missing_locations(mutated)
                    candidates.append(
                        (
                            "return_none",
                            f"Replaced return value with None at {self.rel_path}:{lineno}",
                            mutated,
                        )
                    )
            elif isinstance(node, ast.Constant) and isinstance(node.value, bool) and len(candidates) < max_mutants * 2:
                mutated = copy.deepcopy(tree)
                target = list(ast.walk(mutated))[idx]
                if isinstance(target, ast.Constant) and isinstance(target.value, bool):
                    target.value = not target.value
                    ast.fix_missing_locations(mutated)
                    candidates.append(
                        (
                            "flip_boolean",
                            f"Flipped boolean literal {node.value} -> {not node.value} at {self.rel_path}:{lineno}",
                            mutated,
                        )
                    )

        results: List[Tuple[str, str, str]] = []
        seen_sources: Set[str] = {self.source}
        for mtype, desc, mod_tree in candidates:
            try:
                unparsed = ast.unparse(mod_tree) + "\n"
            except Exception:
                continue
            if unparsed not in seen_sources:
                seen_sources.add(unparsed)
                results.append((mtype, desc, unparsed))
            if len(results) >= max_mutants:
                break
        return results


class _TextLineMutantGenerator:
    """Generates controlled fault mutants on diff-touched lines for TypeScript/C++ files."""

    def __init__(self, source: str, rel_path: str, touched_lines: Set[int]) -> None:
        self.lines = source.splitlines(keepends=True)
        self.rel_path = rel_path
        self.touched_lines = touched_lines

    def generate(self, max_mutants: int = 8) -> List[Tuple[str, str, str]]:
        results: List[Tuple[str, str, str]] = []
        swaps = [
            ("flip_equality", "===", "!=="),
            ("flip_equality", "!==", "==="),
            ("flip_equality", "==", "!="),
            ("flip_equality", "!=", "=="),
            ("flip_boolean", "true", "false"),
            ("flip_boolean", "false", "true"),
        ]
        for idx, line in enumerate(self.lines, start=1):
            if self.touched_lines and idx not in self.touched_lines:
                continue
            stripped = line.strip()
            if stripped.startswith(("//", "/*", "*", "#include", "import ")):
                continue
            for mtype, old, new in swaps:
                if re.search(rf"(?<![A-Za-z0-9_]){re.escape(old)}(?![A-Za-z0-9_])", line):
                    mutated_line = re.sub(
                        rf"(?<![A-Za-z0-9_]){re.escape(old)}(?![A-Za-z0-9_])",
                        new,
                        line,
                        count=1,
                    )
                    mutated_lines = list(self.lines)
                    mutated_lines[idx - 1] = mutated_line
                    results.append(
                        (
                            mtype,
                            f"Replaced '{old}' -> '{new}' at {self.rel_path}:{idx}",
                            "".join(mutated_lines),
                        )
                    )
                    if len(results) >= max_mutants:
                        return results
        return results


class MutationTestingAgent:
    """Agent 9: Introduces controlled faults in an isolated copy to evaluate feature test quality."""

    def __init__(self, git_manager: GitManager) -> None:
        self.git_manager = git_manager

    async def run(
        self,
        *,
        run_id: str,
        task_id: str,
        repo_spec: RepositorySpec,
        adapter: BaseRepositoryAdapter,
        base_commit: str,
        patch_content: str,
        tests: TestSuiteArtifacts,
        mutation_workspace_dir: Path,
        max_mutants: int = 6,
    ) -> MutationReport:
        if not patch_content.strip():
            return MutationReport(
                task_id=task_id,
                run_id=run_id,
                total_mutations=0,
                mutations_detected=0,
                mutations_survived=0,
                mutation_score=0.0,
                test_effectiveness="no_patch",
                attempts=[],
            )

        # Prepare clean isolated copy and apply reference patch
        await self.git_manager.checkout_clean_copy(
            repo_spec,
            base_commit,
            mutation_workspace_dir,
            force_recreate=True,
        )
        await adapter.setup_and_verify_baseline(mutation_workspace_dir, timeout=300)
        ok, msg = await self.git_manager.check_and_apply_patch(
            mutation_workspace_dir, patch_content, dry_run=False
        )
        if not ok:
            return MutationReport(
                task_id=task_id,
                run_id=run_id,
                total_mutations=0,
                mutations_detected=0,
                mutations_survived=0,
                mutation_score=0.0,
                test_effectiveness=f"patch_failed: {msg}",
                attempts=[],
            )

        added_lines = _parse_patch_added_lines(patch_content)
        mutants_to_run: List[Tuple[str, str, str, str]] = []  # (rel_path, mtype, desc, mutated_src)

        for rel_path, line_set in added_lines.items():
            if rel_path.startswith("tests/"):
                continue
            target_file = ensure_within_directory(mutation_workspace_dir, mutation_workspace_dir / rel_path)
            if not target_file.exists():
                continue
            orig_src = target_file.read_text(encoding="utf-8", errors="replace")
            if repo_spec.language == "python" and rel_path.endswith(".py"):
                gen = _ASTMutantGenerator(orig_src, rel_path, line_set)
                for mtype, desc, mut_src in gen.generate(max_mutants=max_mutants):
                    mutants_to_run.append((rel_path, mtype, desc, mut_src))
            elif repo_spec.language in ("typescript", "cpp"):
                gen_txt = _TextLineMutantGenerator(orig_src, rel_path, line_set)
                for mtype, desc, mut_src in gen_txt.generate(max_mutants=max_mutants):
                    mutants_to_run.append((rel_path, mtype, desc, mut_src))
            if len(mutants_to_run) >= max_mutants:
                break

        # Always include a full-feature-removal mutant (unpatched baseline) if no AST mutants were generated
        if not mutants_to_run:
            for rel_path in added_lines:
                target_file = mutation_workspace_dir / rel_path
                if target_file.exists():
                    # Revert just this file to HEAD
                    mutants_to_run.append(
                        (
                            rel_path,
                            "revert_feature_file",
                            f"Reverted implemented changes in {rel_path}",
                            "__REVERT_TO_HEAD__",
                        )
                    )
                    break

        attempts: List[MutationAttempt] = []
        transient_test = mutation_workspace_dir / f".genix_mut_{tests.test_file_path}"

        try:
            transient_test.write_text(tests.test_code, encoding="utf-8")
            for idx, (rel_path, mtype, desc, mut_src) in enumerate(mutants_to_run[:max_mutants], start=1):
                target_file = ensure_within_directory(mutation_workspace_dir, mutation_workspace_dir / rel_path)
                backup = target_file.read_text(encoding="utf-8", errors="replace")
                try:
                    if mut_src == "__REVERT_TO_HEAD__":
                        await self.git_manager.checkout_clean_copy(
                            repo_spec, base_commit, mutation_workspace_dir, force_recreate=False
                        )
                        transient_test.write_text(tests.test_code, encoding="utf-8")
                    else:
                        target_file.write_text(mut_src, encoding="utf-8")

                    res = await adapter.run_test_command(
                        mutation_workspace_dir,
                        test_files=[str(transient_test)],
                        timeout=120,
                    )
                    detected = res.returncode != 0
                    attempts.append(
                        MutationAttempt(
                            mutation_id=f"mut-{idx:02d}",
                            target_file=rel_path,
                            mutation_type=mtype,
                            description=desc,
                            detected=detected,
                            test_output_excerpt=(res.stdout + "\n" + res.stderr)[:500],
                        )
                    )
                finally:
                    if mut_src == "__REVERT_TO_HEAD__":
                        await self.git_manager.check_and_apply_patch(
                            mutation_workspace_dir, patch_content, dry_run=False
                        )
                    else:
                        target_file.write_text(backup, encoding="utf-8")
        finally:
            if transient_test.exists():
                transient_test.unlink()

        total = len(attempts)
        detected_count = sum(1 for a in attempts if a.detected)
        survived_count = total - detected_count
        score = round((detected_count / total) * 100.0, 1) if total > 0 else 0.0

        if total == 0:
            effectiveness = "untested"
        elif score >= 80.0:
            effectiveness = "strong"
        elif score >= 50.0:
            effectiveness = "moderate"
        else:
            effectiveness = "weak"

        return MutationReport(
            task_id=task_id,
            run_id=run_id,
            total_mutations=total,
            mutations_detected=detected_count,
            mutations_survived=survived_count,
            mutation_score=score,
            test_effectiveness=effectiveness,
            attempts=attempts,
        )

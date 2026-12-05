"""Agent 8: Validation Agent - runs Harbor 0.25.x NOP and Oracle validation + quality checks."""

from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

from app.config import get_settings
from app.schemas.models import (
    HarborRunOutcome,
    ImplementationResult,
    NoveltyAssessment,
    TaskQualityChecklist,
    TaskValidationSummary,
    TestSuiteArtifacts,
    ValidationMode,
    ValidationStatus,
)
from app.services.process import run_command_async


def _find_harbor_executable() -> Optional[str]:
    venv_harbor = Path(sys.executable).parent / ("harbor.exe" if sys.platform == "win32" else "harbor")
    if venv_harbor.exists():
        return str(venv_harbor)
    return shutil.which("harbor")


async def check_docker_and_harbor_status() -> Tuple[bool, str, bool, Optional[str]]:
    """Check whether Docker daemon is reachable and Harbor CLI is installed."""
    docker_ok = False
    docker_msg = "Docker CLI not found"
    if shutil.which("docker"):
        res = await run_command_async(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=15)
        if res.ok and res.stdout.strip():
            docker_ok = True
            docker_msg = f"Docker daemon running (Server v{res.stdout.strip()})"
        else:
            docker_msg = (res.stderr or res.stdout or "Docker daemon is not running").strip().splitlines()[0]

    harbor_ok = False
    harbor_ver: Optional[str] = None
    try:
        from importlib.metadata import version

        harbor_ver = version("harbor")
        harbor_ok = _find_harbor_executable() is not None
    except Exception:
        harbor_ok = False

    return docker_ok, docker_msg, harbor_ok, harbor_ver


def _parse_test_counts(text: str) -> Tuple[int, int, int]:
    """Extract (total, passed, failed) from pytest/vitest/ctest logs when available."""
    passed = 0
    failed = 0
    p_match = re.findall(r"(\d+)\s+passed", text)
    f_match = re.findall(r"(\d+)\s+failed", text)
    e_match = re.findall(r"(\d+)\s+error", text)
    if p_match:
        passed = sum(int(x) for x in p_match)
    if f_match:
        failed += sum(int(x) for x in f_match)
    if e_match:
        failed += sum(int(x) for x in e_match)
    return passed + failed, passed, failed


class ValidationAgent:
    """Agent 8: Executes real Harbor NOP and Oracle validations inside Docker."""

    async def _run_harbor_mode(
        self,
        *,
        task_dir: Path,
        out_dir: Path,
        mode: ValidationMode,
        timeout: int,
    ) -> HarborRunOutcome:
        docker_ok, docker_msg, harbor_ok, _ = await check_docker_and_harbor_status()
        if not harbor_ok:
            return HarborRunOutcome(
                mode=mode,
                status=ValidationStatus.ENVIRONMENT_UNAVAILABLE,
                failure_details="Harbor CLI (harbor==0.25.*) is not installed or not found on PATH.",
            )
        if not docker_ok:
            return HarborRunOutcome(
                mode=mode,
                status=ValidationStatus.ENVIRONMENT_UNAVAILABLE,
                failure_details=f"Docker daemon is required for Harbor validation: {docker_msg}",
            )

        harbor_exe = _find_harbor_executable() or "harbor"
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            harbor_exe,
            "run",
            "-p",
            str(task_dir),
            "-a",
            mode.value,
            "-k",
            "1",
            "-o",
            str(out_dir),
            "--no-delete",
            "-y",
        ]
        res = await run_command_async(cmd, cwd=task_dir.parent, timeout=timeout)

        # Parse Harbor's job result.json and trial verifier outputs
        reward: Optional[float] = None
        failure_details: Optional[str] = None
        verifier_log = ""
        job_dir_found: Optional[str] = None

        job_results = sorted(out_dir.glob("*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if job_results:
            job_result_path = job_results[0]
            job_dir = job_result_path.parent
            job_dir_found = str(job_dir)
            try:
                job_data = json.loads(job_result_path.read_text(encoding="utf-8"))
                trials = job_data.get("trial_results", [])
                if trials:
                    t0 = trials[0]
                    v_res = t0.get("verifier_result") or {}
                    rewards = v_res.get("rewards") or {}
                    if "reward" in rewards:
                        reward = float(rewards["reward"])
                    exc_info = t0.get("exception_info")
                    if exc_info:
                        failure_details = f"{exc_info.get('exception_type')}: {exc_info.get('exception_message')}"
            except Exception as exc:
                failure_details = f"Failed to parse Harbor result.json: {exc}"

            # Collect verifier test stdout & reward.txt if present
            for reward_txt in job_dir.glob("*/verifier/reward.txt"):
                if reward is None:
                    try:
                        reward = float(reward_txt.read_text(encoding="utf-8").strip())
                    except Exception:
                        pass
            for v_stdout in job_dir.glob("*/verifier/test-stdout.txt"):
                verifier_log = v_stdout.read_text(encoding="utf-8", errors="replace")
                break

        combined_logs = f"{res.stdout}\n{verifier_log}"
        total, passed, failed = _parse_test_counts(combined_logs)

        expected_reward = 0.0 if mode == ValidationMode.NOP else 1.0
        if reward is not None and reward == expected_reward:
            status = ValidationStatus.PASSED
        else:
            status = ValidationStatus.FAILED
            if not failure_details:
                failure_details = (
                    f"Expected reward={expected_reward} for {mode.value}, got reward={reward} (exit={res.returncode})"
                )

        return HarborRunOutcome(
            mode=mode,
            status=status,
            reward=reward,
            exit_code=res.returncode,
            tests_total=total,
            tests_passed=passed,
            tests_failed=failed,
            duration_seconds=res.duration_seconds,
            stdout=(res.stdout + ("\n--- VERIFIER STDOUT ---\n" + verifier_log if verifier_log else ""))[:16000],
            stderr=res.stderr[:8000],
            failure_details=failure_details,
            job_dir=job_dir_found,
            command=" ".join(cmd),
        )

    async def validate_nop(self, *, task_dir: Path, out_dir: Path) -> HarborRunOutcome:
        settings = get_settings()
        return await self._run_harbor_mode(
            task_dir=task_dir,
            out_dir=out_dir / "nop",
            mode=ValidationMode.NOP,
            timeout=settings.genix_harbor_timeout,
        )

    async def validate_oracle(self, *, task_dir: Path, out_dir: Path) -> HarborRunOutcome:
        settings = get_settings()
        return await self._run_harbor_mode(
            task_dir=task_dir,
            out_dir=out_dir / "oracle",
            mode=ValidationMode.ORACLE,
            timeout=settings.genix_harbor_timeout,
        )

    def build_summary_and_quality(
        self,
        *,
        run_id: str,
        task_id: str,
        base_commit: str,
        baseline_passed: bool,
        novelty: NoveltyAssessment,
        tests: TestSuiteArtifacts,
        implementation: ImplementationResult,
        nop_outcome: Optional[HarborRunOutcome],
        oracle_outcome: Optional[HarborRunOutcome],
    ) -> Tuple[TaskValidationSummary, TaskQualityChecklist]:
        nop_zero = bool(
            nop_outcome
            and nop_outcome.status == ValidationStatus.PASSED
            and nop_outcome.reward == 0.0
        )
        oracle_one = bool(
            oracle_outcome
            and oracle_outcome.status == ValidationStatus.PASSED
            and oracle_outcome.reward == 1.0
        )

        docker_status = ValidationStatus.PENDING
        if nop_outcome and nop_outcome.status == ValidationStatus.ENVIRONMENT_UNAVAILABLE:
            docker_status = ValidationStatus.ENVIRONMENT_UNAVAILABLE
        elif oracle_outcome and oracle_outcome.status == ValidationStatus.ENVIRONMENT_UNAVAILABLE:
            docker_status = ValidationStatus.ENVIRONMENT_UNAVAILABLE
        elif nop_outcome is not None or oracle_outcome is not None:
            any_env_err = any(
                o is not None
                and o.failure_details
                and ("Docker" in o.failure_details or "build" in o.failure_details.lower())
                for o in (nop_outcome, oracle_outcome)
            )
            docker_status = ValidationStatus.FAILED if any_env_err and not (nop_zero or oracle_one) else ValidationStatus.PASSED

        patch_status = (
            ValidationStatus.PASSED
            if implementation.patch_applies_cleanly
            else ValidationStatus.FAILED
        )

        overall_valid = (
            baseline_passed
            and novelty.is_novel
            and tests.baseline_failed_as_expected
            and implementation.patch_applies_cleanly
            and implementation.feature_tests_passed
            and implementation.regression_tests_passed
            and nop_zero
            and oracle_one
        )

        summary = TaskValidationSummary(
            task_id=task_id,
            run_id=run_id,
            docker_build_status=docker_status,
            patch_apply_status=patch_status,
            nop_outcome=nop_outcome,
            oracle_outcome=oracle_outcome,
            feature_tests_passed_on_oracle=oracle_one or implementation.feature_tests_passed,
            feature_tests_failed_on_nop=nop_zero or tests.baseline_failed_as_expected,
            regression_tests_passed=implementation.regression_tests_passed,
            overall_valid=overall_valid,
            validated_at=datetime.now(timezone.utc),
        )

        checklist = TaskQualityChecklist(
            task_id=task_id,
            is_new_feature=not novelty.is_bug_fix,
            uses_same_base_commit=bool(base_commit and len(base_commit) == 40),
            original_baseline_passed=baseline_passed,
            novelty_verified=novelty.is_novel,
            clear_testable_requirements=novelty.has_testable_criteria,
            feature_tests_fail_on_baseline=tests.baseline_failed_as_expected,
            feature_tests_pass_on_solution=implementation.feature_tests_passed,
            regression_tests_pass=implementation.regression_tests_passed,
            patch_applies_cleanly=implementation.patch_applies_cleanly,
            docker_builds=docker_status == ValidationStatus.PASSED,
            harbor_nop_zero=nop_zero,
            harbor_oracle_one=oracle_one,
            all_passed=overall_valid,
        )
        return summary, checklist

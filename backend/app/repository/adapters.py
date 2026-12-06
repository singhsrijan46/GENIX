"""Repository adapters for supported open-source projects (Click, Zod, JsonCpp)."""

from __future__ import annotations

import json
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.config import RepositorySpec, get_settings, load_repositories_config
from app.services.process import CommandResult, run_command_async


class BaseRepositoryAdapter(ABC):
    """Adapter encapsulating build, test, and Harbor environment generation for a repository."""

    def __init__(self, spec: RepositorySpec) -> None:
        self.spec = spec

    @property
    def id(self) -> str:
        return self.spec.id

    @abstractmethod
    async def setup_and_verify_baseline(
        self, repo_dir: Path, timeout: int = 600
    ) -> Tuple[bool, str]:
        """Install/build the repo in an isolated environment and run baseline tests."""

    @abstractmethod
    async def run_test_command(
        self,
        repo_dir: Path,
        *,
        test_files: Optional[List[str]] = None,
        timeout: int = 300,
    ) -> CommandResult:
        """Run repository test suite or specific test files."""

    @abstractmethod
    def render_dockerfile(self, commit_hash: str) -> str:
        """Render a Harbor-compatible Dockerfile starting from the exact base commit."""

    @abstractmethod
    def render_test_sh(self, test_rel_path: str) -> str:
        """Render Harbor tests/test.sh matching the repository's test runner."""

    @abstractmethod
    def feature_test_rel_path(self) -> str:
        """Relative path inside tests/ for the feature test file."""


class ClickRepositoryAdapter(BaseRepositoryAdapter):
    """Adapter for pallets/click (Python / pytest)."""

    def _venv_python(self, repo_dir: Path) -> Path:
        win_py = repo_dir / ".genix_venv" / "Scripts" / "python.exe"
        posix_py = repo_dir / ".genix_venv" / "bin" / "python"
        if win_py.exists():
            return win_py
        if posix_py.exists():
            return posix_py
        return Path(sys.executable)

    async def ensure_isolated_env(self, repo_dir: Path, timeout: int = 300) -> CommandResult:
        venv_dir = repo_dir / ".genix_venv"
        if not venv_dir.exists():
            create_res = await run_command_async(
                [sys.executable, "-m", "venv", str(venv_dir)],
                cwd=repo_dir,
                timeout=120,
            )
            if not create_res.ok:
                return create_res

        py_exe = self._venv_python(repo_dir)
        req_tests = repo_dir / "requirements" / "tests.txt"
        cmd = [str(py_exe), "-m", "pip", "install", "--quiet", "-e", "."]
        if req_tests.exists():
            cmd.extend(["-r", str(req_tests)])
        else:
            cmd.append("pytest>=8.0,<9.0")
        install_res = await run_command_async(
            cmd,
            cwd=repo_dir,
            timeout=timeout,
        )
        return install_res

    async def setup_and_verify_baseline(
        self, repo_dir: Path, timeout: int = 600
    ) -> Tuple[bool, str]:
        install_res = await self.ensure_isolated_env(repo_dir, timeout=timeout)
        logs = [
            f"$ pip install -e . pytest (exit={install_res.returncode})",
            install_res.stdout,
            install_res.stderr,
        ]
        if not install_res.ok:
            return False, "\n".join(part for part in logs if part)

        test_res = await self.run_test_command(repo_dir, timeout=timeout)
        logs.extend([
            f"$ pytest -q (exit={test_res.returncode})",
            test_res.stdout,
            test_res.stderr,
        ])
        return test_res.ok, "\n".join(part for part in logs if part)

    async def run_test_command(
        self,
        repo_dir: Path,
        *,
        test_files: Optional[List[str]] = None,
        timeout: int = 300,
    ) -> CommandResult:
        py_exe = self._venv_python(repo_dir)
        cmd = [str(py_exe), "-m", "pytest", "-q", "--tb=short"]
        if test_files:
            cmd.extend(test_files)
        return await run_command_async(cmd, cwd=repo_dir, timeout=timeout)

    def feature_test_rel_path(self) -> str:
        return "test_feature.py"

    def render_dockerfile(self, commit_hash: str) -> str:
        return (
            "FROM python:3.11-slim\n\n"
            "RUN apt-get update && apt-get install -y --no-install-recommends \\\n"
            "    git curl ca-certificates && \\\n"
            "    rm -rf /var/lib/apt/lists/*\n\n"
            "WORKDIR /app\n\n"
            f"RUN git clone {self.spec.url} /app && \\\n"
            f"    git checkout {commit_hash} && \\\n"
            "    git config user.email 'genix@example.com' && \\\n"
            "    git config user.name 'GENIX'\n\n"
            "RUN if [ -f requirements/tests.txt ]; then \\\n"
            "      pip install --no-cache-dir -e . -r requirements/tests.txt; \\\n"
            "    else \\\n"
            "      pip install --no-cache-dir -e . pytest==8.3.4; \\\n"
            "    fi\n\n"
            "CMD [\"/bin/bash\"]\n"
        )

    def render_test_sh(self, test_rel_path: str) -> str:
        # Harbor mounts /tests inside container and reads float reward from /logs/verifier/reward.txt.
        # Grading formula per Hackathon Spec:
        #   - Any regression test failure => 0.0
        #   - All feature tests pass (and regression passes) => 1.0
        #   - Otherwise => share of passing feature tests (passed / total)
        return (
            "#!/usr/bin/env bash\n"
            "set -uo pipefail\n\n"
            "mkdir -p /logs/verifier\n"
            "cd /app\n\n"
            "echo '=== Running GENIX feature tests ==='\n"
            f"python -m pytest -v /tests/{test_rel_path} --junitxml=/logs/verifier/feature_junit.xml\n"
            "FEATURE_EXIT=$?\n\n"
            "echo '=== Running repository regression tests ==='\n"
            "python -m pytest -q tests --junitxml=/logs/verifier/regression_junit.xml\n"
            "REGRESSION_EXIT=$?\n\n"
            "python - <<'PYEOF' \"$FEATURE_EXIT\" \"$REGRESSION_EXIT\"\n"
            "import json, sys, xml.etree.ElementTree as ET\n"
            "from pathlib import Path\n\n"
            "feat_exit = int(sys.argv[1])\n"
            "reg_exit = int(sys.argv[2])\n"
            "reward = 0.0\n"
            "details = {'feature_exit': feat_exit, 'regression_exit': reg_exit, 'total': 0, 'passed': 0}\n\n"
            "if reg_exit == 0:\n"
            "    junit = Path('/logs/verifier/feature_junit.xml')\n"
            "    if junit.exists():\n"
            "        try:\n"
            "            root = ET.fromstring(junit.read_text(encoding='utf-8'))\n"
            "            suites = [root] if root.tag == 'testsuite' else list(root.findall('.//testsuite'))\n"
            "            total = sum(int(s.attrib.get('tests', 0)) for s in suites)\n"
            "            failures = sum(int(s.attrib.get('failures', 0)) for s in suites)\n"
            "            errors = sum(int(s.attrib.get('errors', 0)) for s in suites)\n"
            "            skipped = sum(int(s.attrib.get('skipped', 0)) for s in suites)\n"
            "            effective_total = max(0, total - skipped)\n"
            "            passed = max(0, effective_total - failures - errors)\n"
            "            details.update({'total': effective_total, 'passed': passed, 'failures': failures, 'errors': errors})\n"
            "            if feat_exit == 0 and effective_total > 0:\n"
            "                reward = 1.0\n"
            "            elif effective_total > 0:\n"
            "                reward = round(passed / effective_total, 4)\n"
            "        except Exception as exc:\n"
            "            details['parse_error'] = str(exc)\n"
            "            reward = 1.0 if feat_exit == 0 else 0.0\n"
            "    else:\n"
            "        reward = 1.0 if feat_exit == 0 else 0.0\n\n"
            "Path('/logs/verifier/reward.txt').write_text(f'{reward}\\n', encoding='utf-8')\n"
            "Path('/logs/verifier/reward_details.json').write_text(json.dumps(details, indent=2), encoding='utf-8')\n"
            "print(f'GENIX Harbor Reward: {reward} ({details})')\n"
            "PYEOF\n"
            "exit 0\n"
        )


class ZodRepositoryAdapter(BaseRepositoryAdapter):
    """Adapter for colinhacks/zod (TypeScript / Vitest / pnpm)."""

    async def setup_and_verify_baseline(
        self, repo_dir: Path, timeout: int = 600
    ) -> Tuple[bool, str]:
        install_res = await run_command_async(
            ["pnpm", "install", "--frozen-lockfile"],
            cwd=repo_dir,
            timeout=timeout,
        )
        if not install_res.ok:
            return False, f"pnpm install failed:\n{install_res.stdout}\n{install_res.stderr}"
        build_res = await run_command_async(["pnpm", "build"], cwd=repo_dir, timeout=timeout)
        if not build_res.ok:
            return False, f"pnpm build failed:\n{build_res.stdout}\n{build_res.stderr}"
        test_res = await self.run_test_command(repo_dir, timeout=timeout)
        return test_res.ok, f"{test_res.stdout}\n{test_res.stderr}"

    async def run_test_command(
        self,
        repo_dir: Path,
        *,
        test_files: Optional[List[str]] = None,
        timeout: int = 300,
    ) -> CommandResult:
        cmd = ["pnpm", "vitest", "run"]
        if test_files:
            cmd.extend(test_files)
        return await run_command_async(cmd, cwd=repo_dir, timeout=timeout)

    def feature_test_rel_path(self) -> str:
        return "test_feature.test.ts"

    def render_dockerfile(self, commit_hash: str) -> str:
        return (
            "FROM node:20-slim\n\n"
            "RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && \\\n"
            "    rm -rf /var/lib/apt/lists/* && corepack enable\n\n"
            "WORKDIR /app\n\n"
            f"RUN git clone {self.spec.url} /app && \\\n"
            f"    git checkout {commit_hash}\n\n"
            "RUN pnpm install && pnpm build\n\n"
            "CMD [\"/bin/bash\"]\n"
        )

    def render_test_sh(self, test_rel_path: str) -> str:
        return (
            "#!/usr/bin/env bash\n"
            "set -uo pipefail\n\n"
            "mkdir -p /logs/verifier\n"
            "cd /app\n"
            f"cp /tests/{test_rel_path} /app/src/__tests__/genix_feature.test.ts\n"
            "pnpm vitest run src/__tests__/genix_feature.test.ts --reporter=json --outputFile=/logs/verifier/feature_vitest.json\n"
            "FEATURE_EXIT=$?\n"
            "pnpm test\n"
            "REGRESSION_EXIT=$?\n"
            "node -e \"\n"
            "const fs = require('fs');\n"
            "const featExit = Number(process.argv[1]);\n"
            "const regExit = Number(process.argv[2]);\n"
            "let reward = 0.0;\n"
            "if (regExit === 0) {\n"
            "  try {\n"
            "    const j = JSON.parse(fs.readFileSync('/logs/verifier/feature_vitest.json', 'utf8'));\n"
            "    const total = j.numTotalTests || 0;\n"
            "    const passed = j.numPassedTests || 0;\n"
            "    reward = total > 0 ? Number((passed / total).toFixed(4)) : (featExit === 0 ? 1.0 : 0.0);\n"
            "  } catch { reward = featExit === 0 ? 1.0 : 0.0; }\n"
            "}\n"
            "fs.writeFileSync('/logs/verifier/reward.txt', String(reward) + '\\n');\n"
            "\" \"$FEATURE_EXIT\" \"$REGRESSION_EXIT\"\n"
            "exit 0\n"
        )


class JsonCppRepositoryAdapter(BaseRepositoryAdapter):
    """Adapter for open-source-parsers/jsoncpp (C++ / CMake / ctest)."""

    async def setup_and_verify_baseline(
        self, repo_dir: Path, timeout: int = 600
    ) -> Tuple[bool, str]:
        cfg_res = await run_command_async(
            ["cmake", "-B", "build", "-DBUILD_SHARED_LIBS=ON", "-DJSONCPP_WITH_TESTS=ON"],
            cwd=repo_dir,
            timeout=timeout,
        )
        if not cfg_res.ok:
            return False, f"cmake configure failed:\n{cfg_res.stdout}\n{cfg_res.stderr}"
        bld_res = await run_command_async(
            ["cmake", "--build", "build", "-j"],
            cwd=repo_dir,
            timeout=timeout,
        )
        if not bld_res.ok:
            return False, f"cmake build failed:\n{bld_res.stdout}\n{bld_res.stderr}"
        test_res = await self.run_test_command(repo_dir, timeout=timeout)
        return test_res.ok, f"{test_res.stdout}\n{test_res.stderr}"

    async def run_test_command(
        self,
        repo_dir: Path,
        *,
        test_files: Optional[List[str]] = None,
        timeout: int = 300,
    ) -> CommandResult:
        cmd = ["ctest", "--test-dir", "build", "--output-on-failure"]
        if test_files:
            cmd.extend(["-R", "|".join(test_files)])
        return await run_command_async(cmd, cwd=repo_dir, timeout=timeout)

    def feature_test_rel_path(self) -> str:
        return "test_feature.cpp"

    def render_dockerfile(self, commit_hash: str) -> str:
        return (
            "FROM gcc:13\n\n"
            "RUN apt-get update && apt-get install -y --no-install-recommends git cmake && \\\n"
            "    rm -rf /var/lib/apt/lists/*\n\n"
            "WORKDIR /app\n\n"
            f"RUN git clone {self.spec.url} /app && \\\n"
            f"    git checkout {commit_hash}\n\n"
            "RUN cmake -B build -DBUILD_SHARED_LIBS=ON -DJSONCPP_WITH_TESTS=ON && cmake --build build -j\n\n"
            "CMD [\"/bin/bash\"]\n"
        )

    def render_test_sh(self, test_rel_path: str) -> str:
        return (
            "#!/usr/bin/env bash\n"
            "set -uo pipefail\n\n"
            "mkdir -p /logs/verifier\n"
            "cd /app\n"
            f"g++ -std=c++17 /tests/{test_rel_path} -I/app/include -L/app/build/lib -ljsoncpp -Wl,-rpath,/app/build/lib -o /tmp/test_feature\n"
            "/tmp/test_feature\n"
            "FEATURE_EXIT=$?\n"
            "ctest --test-dir build --output-on-failure\n"
            "REGRESSION_EXIT=$?\n"
            "if [ \"$REGRESSION_EXIT\" -ne 0 ]; then\n"
            "  echo 0.0 > /logs/verifier/reward.txt\n"
            "elif [ \"$FEATURE_EXIT\" -eq 0 ]; then\n"
            "  echo 1.0 > /logs/verifier/reward.txt\n"
            "else\n"
            "  echo 0.0 > /logs/verifier/reward.txt\n"
            "fi\n"
            "exit 0\n"
        )


_ADAPTER_MAP = {
    "click": ClickRepositoryAdapter,
    "zod": ZodRepositoryAdapter,
    "jsoncpp": JsonCppRepositoryAdapter,
}


def get_repository_adapter(repository_id: str) -> BaseRepositoryAdapter:
    settings = get_settings()
    repos = load_repositories_config(settings.genix_config_dir)
    if repository_id not in repos:
        raise ValueError(
            f"Unsupported repository '{repository_id}'. Supported: {', '.join(repos.keys())}"
        )
    spec = repos[repository_id]
    cls = _ADAPTER_MAP.get(repository_id)
    if cls is None:
        raise ValueError(f"No adapter registered for repository '{repository_id}'")
    return cls(spec)

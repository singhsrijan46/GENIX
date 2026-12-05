"""Git repository cloning, commit resolution, and isolated workspace management."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import stat
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import RepositorySpec, get_settings
from app.schemas.models import CommitResolution
from app.security import ensure_within_directory, validate_git_ref, validate_identifier
from app.services.process import run_command_async

_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
_GIT_NET_ARGS = ["-c", "http.version=HTTP/1.1", "-c", "credential.helper="]
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}


class GitOperationError(RuntimeError):
    """Raised when a Git operation fails or violates repository integrity."""


class GitManager:
    """Manages clean upstream clones, 40-char commit resolution, and per-task workspaces."""

    def __init__(self, workspace_dir: Optional[Path] = None) -> None:
        settings = get_settings()
        self.workspace_dir = workspace_dir or settings.genix_workspace_dir
        self.repos_dir = self.workspace_dir / "repositories"
        self.repos_dir.mkdir(parents=True, exist_ok=True)
        self._repo_locks: Dict[str, asyncio.Lock] = {}

    def _lock_for(self, repository_id: str) -> asyncio.Lock:
        if repository_id not in self._repo_locks:
            self._repo_locks[repository_id] = asyncio.Lock()
        return self._repo_locks[repository_id]

    def origin_dir(self, repository_id: str) -> Path:
        validate_identifier(repository_id, "repository_id")
        return ensure_within_directory(self.repos_dir, self.repos_dir / repository_id / "origin")

    async def _init_origin_repo(self, spec: RepositorySpec) -> Path:
        target = self.origin_dir(spec.id)
        if not (target / ".git").exists():
            target.mkdir(parents=True, exist_ok=True)
            init_res = await run_command_async(["git", "init"], cwd=target, env=_GIT_ENV, timeout=30)
            if not init_res.ok:
                raise GitOperationError(f"Failed to init repo at {target}: {init_res.stderr}")
            await run_command_async(
                ["git", "remote", "add", "origin", spec.url],
                cwd=target,
                env=_GIT_ENV,
                timeout=30,
            )
        return target

    async def ensure_commit_fetched(
        self,
        spec: RepositorySpec,
        commit_hash: str,
        ref_hint: Optional[str] = None,
        timeout: int = 300,
    ) -> Path:
        """Ensure the origin cache repository contains the exact 40-character commit."""
        if not _SHA40_RE.match(commit_hash):
            raise GitOperationError(f"Expected 40-character commit hash, got: {commit_hash!r}")

        async with self._lock_for(spec.id):
            origin = await self._init_origin_repo(spec)

            # Check if commit is already present locally
            exists_res = await run_command_async(
                ["git", "cat-file", "-e", f"{commit_hash}^{{commit}}"],
                cwd=origin,
                env=_GIT_ENV,
                timeout=20,
            )
            if exists_res.ok:
                return origin

            # Fetch targeted ref/commit cleanly with shallow depth=1 over HTTP/1.1
            fetch_targets: List[str] = []
            if ref_hint:
                fetch_targets.append(f"refs/tags/{ref_hint}:refs/tags/{ref_hint}")
                fetch_targets.append(ref_hint)
            fetch_targets.append(commit_hash)

            fetched = False
            last_err = ""
            for target_spec in fetch_targets:
                res = await run_command_async(
                    ["git", *_GIT_NET_ARGS, "fetch", "--depth", "1", "origin", target_spec],
                    cwd=origin,
                    env=_GIT_ENV,
                    timeout=timeout,
                )
                if res.ok:
                    check = await run_command_async(
                        ["git", "cat-file", "-e", f"{commit_hash}^{{commit}}"],
                        cwd=origin,
                        env=_GIT_ENV,
                        timeout=20,
                    )
                    if check.ok:
                        fetched = True
                        break
                last_err = res.stderr or res.stdout

            if not fetched:
                # Full fallback fetch if commit isn't directly reachable via depth=1
                res = await run_command_async(
                    ["git", *_GIT_NET_ARGS, "fetch", "--tags", "origin"],
                    cwd=origin,
                    env=_GIT_ENV,
                    timeout=timeout,
                )
                if not res.ok:
                    raise GitOperationError(
                        f"Failed to fetch commit {commit_hash} from {spec.url}: {last_err or res.stderr}"
                    )

            return origin

    async def resolve_commit(
        self, spec: RepositorySpec, requested_ref: Optional[str] = None
    ) -> CommitResolution:
        """Resolve a tag, branch, or hash to a full 40-character upstream commit SHA."""
        ref = validate_git_ref(requested_ref or spec.default_ref)
        origin = await self._init_origin_repo(spec)

        resolved_sha = ""
        is_tag = False

        # 1. Check local origin cache first if already fetched
        for idx, candidate in enumerate((f"refs/tags/{ref}^{{commit}}", f"{ref}^{{commit}}")):
            local_res = await run_command_async(
                ["git", "rev-parse", "--verify", candidate],
                cwd=origin,
                env=_GIT_ENV,
                timeout=20,
            )
            if local_res.ok:
                sha = local_res.stdout.strip().lower()
                if _SHA40_RE.match(sha):
                    resolved_sha = sha
                    is_tag = idx == 0
                    break

        # 2. If ref is already a 40-char SHA, verify it by fetching it from upstream
        if not resolved_sha and _SHA40_RE.match(ref.lower()):
            resolved_sha = ref.lower()
            await self.ensure_commit_fetched(spec, resolved_sha)

        # 3. Otherwise query upstream via git ls-remote over HTTP/1.1
        if not resolved_sha:
            ls_res = await run_command_async(
                [
                    "git",
                    *_GIT_NET_ARGS,
                    "ls-remote",
                    spec.url,
                    f"refs/tags/{ref}",
                    f"refs/tags/{ref}^{{}}",
                    f"refs/heads/{ref}",
                ],
                env=_GIT_ENV,
                timeout=90,
            )
            if not ls_res.ok:
                raise GitOperationError(
                    f"Failed to query upstream refs for {spec.name}: {ls_res.stderr}"
                )

            peeled_sha = ""
            tag_sha = ""
            head_sha = ""
            for line in ls_res.stdout.splitlines():
                parts = line.strip().split()
                if len(parts) != 2:
                    continue
                sha, refname = parts[0].lower(), parts[1]
                if not _SHA40_RE.match(sha):
                    continue
                if refname == f"refs/tags/{ref}^{{}}":
                    peeled_sha = sha
                elif refname == f"refs/tags/{ref}":
                    tag_sha = sha
                elif refname == f"refs/heads/{ref}":
                    head_sha = sha

            if peeled_sha:
                resolved_sha = peeled_sha
                is_tag = True
            elif tag_sha:
                resolved_sha = tag_sha
                is_tag = True
            elif head_sha:
                resolved_sha = head_sha
                is_tag = False

        if not resolved_sha:
            raise GitOperationError(
                f"Could not resolve '{ref}' to a 40-character commit in {spec.name}"
            )

        await self.ensure_commit_fetched(spec, resolved_sha, ref_hint=ref)

        meta_res = await run_command_async(
            ["git", "show", "-s", "--format=%cI%n%s", resolved_sha],
            cwd=origin,
            env=_GIT_ENV,
            timeout=20,
        )
        commit_date: Optional[str] = None
        commit_message: Optional[str] = None
        if meta_res.ok:
            lines = meta_res.stdout.strip().splitlines()
            if lines:
                commit_date = lines[0]
            if len(lines) > 1:
                commit_message = lines[1]

        return CommitResolution(
            repository_id=spec.id,
            requested_ref=ref,
            resolved_commit=resolved_sha,
            is_tag=is_tag,
            tag_name=ref if is_tag else None,
            commit_date=commit_date,
            commit_message=commit_message,
        )

    async def checkout_clean_copy(
        self,
        spec: RepositorySpec,
        commit_hash: str,
        destination: Path,
        *,
        force_recreate: bool = False,
    ) -> Path:
        """Create an isolated clean clone checked out to the exact 40-character commit."""
        if not _SHA40_RE.match(commit_hash):
            raise GitOperationError(f"Expected 40-character commit hash, got: {commit_hash!r}")

        origin = await self.ensure_commit_fetched(spec, commit_hash)
        dest_resolved = ensure_within_directory(self.workspace_dir, destination)

        if force_recreate and dest_resolved.exists():
            def _handle_readonly(func: Any, path: str, _exc: Any) -> None:
                os.chmod(path, stat.S_IWRITE)
                func(path)

            shutil.rmtree(dest_resolved, onexc=_handle_readonly)

        if not (dest_resolved / ".git").exists():
            dest_resolved.mkdir(parents=True, exist_ok=True)
            # Initialize and fetch exact commit from local origin (works cleanly even for shallow origin)
            init_res = await run_command_async(["git", "init"], cwd=dest_resolved, env=_GIT_ENV, timeout=30)
            if not init_res.ok:
                raise GitOperationError(f"Failed to init workspace {dest_resolved}: {init_res.stderr}")
            await run_command_async(
                ["git", "remote", "add", "origin", str(origin)],
                cwd=dest_resolved,
                env=_GIT_ENV,
                timeout=30,
            )
            fetch_res = await run_command_async(
                ["git", "fetch", "--depth", "1", "origin", commit_hash],
                cwd=dest_resolved,
                env=_GIT_ENV,
                timeout=120,
            )
            if not fetch_res.ok:
                raise GitOperationError(
                    f"Failed to fetch {commit_hash} into isolated workspace {dest_resolved}: {fetch_res.stderr}"
                )

        # Ensure clean working tree and exact commit
        await run_command_async(["git", "reset", "--hard"], cwd=dest_resolved, env=_GIT_ENV, timeout=60)
        await run_command_async(
            ["git", "clean", "-fdx", "-e", ".genix_venv"],
            cwd=dest_resolved,
            env=_GIT_ENV,
            timeout=60,
        )

        checkout_res = await run_command_async(
            ["git", "checkout", "--force", commit_hash],
            cwd=dest_resolved,
            env=_GIT_ENV,
            timeout=60,
        )
        if not checkout_res.ok:
            raise GitOperationError(
                f"Failed to checkout {commit_hash} in {dest_resolved}: {checkout_res.stderr}"
            )

        await self.verify_clean_at_commit(dest_resolved, commit_hash)
        return dest_resolved

    async def verify_clean_at_commit(self, repo_dir: Path, expected_commit: str) -> None:
        """Verify HEAD equals expected_commit and working tree has no tracked modifications."""
        head_res = await run_command_async(
            ["git", "rev-parse", "HEAD"], cwd=repo_dir, env=_GIT_ENV, timeout=30
        )
        if not head_res.ok or head_res.stdout.strip().lower() != expected_commit.lower():
            raise GitOperationError(
                f"HEAD mismatch in {repo_dir}: expected {expected_commit}, got {head_res.stdout.strip()}"
            )

        status_res = await run_command_async(
            ["git", "status", "--porcelain"],
            cwd=repo_dir,
            env=_GIT_ENV,
            timeout=30,
        )
        if not status_res.ok:
            raise GitOperationError(f"git status failed in {repo_dir}: {status_res.stderr}")
        dirty_lines = [
            line
            for line in status_res.stdout.splitlines()
            if line.strip() and ".genix_venv" not in line
        ]
        if dirty_lines:
            raise GitOperationError(
                f"Repository working tree is not clean at {repo_dir}: {dirty_lines[:5]}"
            )

    async def generate_diff_patch(self, repo_dir: Path) -> str:
        """Generate a git diff patch for all modified/added source files (excluding .genix_venv)."""
        await run_command_async(
            ["git", "add", "-N", "--", ".", ":!.genix_venv", ":!*.pyc", ":!__pycache__"],
            cwd=repo_dir,
            env=_GIT_ENV,
            timeout=30,
        )
        diff_res = await run_command_async(
            ["git", "diff", "--no-color", "HEAD", "--", ".", ":!.genix_venv"],
            cwd=repo_dir,
            env=_GIT_ENV,
            timeout=60,
        )
        if not diff_res.ok:
            raise GitOperationError(f"Failed to generate git diff: {diff_res.stderr}")
        return diff_res.stdout

    async def check_and_apply_patch(
        self, repo_dir: Path, patch_content: str, *, dry_run: bool = False
    ) -> tuple[bool, str]:
        """Verify (and optionally apply) a unified diff patch cleanly."""
        if not patch_content.strip():
            return False, "Empty patch content"
        check_res = await run_command_async(
            ["git", "apply", "--check", "-"],
            cwd=repo_dir,
            env=_GIT_ENV,
            input_text=patch_content,
            timeout=30,
        )
        if not check_res.ok:
            return False, f"git apply --check failed: {check_res.stderr}"
        if dry_run:
            return True, "Patch applies cleanly (dry-run)"
        apply_res = await run_command_async(
            ["git", "apply", "-"],
            cwd=repo_dir,
            env=_GIT_ENV,
            input_text=patch_content,
            timeout=30,
        )
        if not apply_res.ok:
            return False, f"git apply failed: {apply_res.stderr}"
        return True, "Patch applied cleanly"

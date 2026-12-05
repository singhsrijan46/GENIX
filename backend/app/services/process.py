"""Safe subprocess execution utilities with timeouts and secret redaction."""

from __future__ import annotations

import asyncio
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Sequence

from app.security import redact_secrets


@dataclass
class CommandResult:
    command: Sequence[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


async def run_command_async(
    args: Sequence[str],
    *,
    cwd: Optional[Path] = None,
    timeout: int = 300,
    env: Optional[Dict[str, str]] = None,
    input_text: Optional[str] = None,
) -> CommandResult:
    """Execute a subprocess asynchronously without shell=True, enforcing timeouts."""
    import time

    start = time.monotonic()
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)

    def _run_sync() -> CommandResult:
        try:
            proc = subprocess.run(
                list(args),
                cwd=str(cwd) if cwd else None,
                env=merged_env,
                input=input_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                shell=False,
            )
            return CommandResult(
                command=list(args),
                returncode=proc.returncode,
                stdout=redact_secrets(proc.stdout or ""),
                stderr=redact_secrets(proc.stderr or ""),
                timed_out=False,
                duration_seconds=round(time.monotonic() - start, 3),
            )
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return CommandResult(
                command=list(args),
                returncode=-1,
                stdout=redact_secrets(out),
                stderr=redact_secrets(err + f"\nCommand timed out after {timeout}s"),
                timed_out=True,
                duration_seconds=round(time.monotonic() - start, 3),
            )

    return await asyncio.to_thread(_run_sync)

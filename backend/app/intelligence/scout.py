"""Agent 1: Repository Scout - analyzes repo structure and writes intelligence artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from app.config import RepositorySpec
from app.intelligence.ast_analyzer import analyze_repository_structure
from app.schemas.models import RepositoryAnalysis
from app.security import wrap_untrusted_content
from app.services.llm_client import LLMConfigurationError, ModelRouter


class RepositoryScoutAgent:
    """Agent 1: Inspects repository structure, AST symbols, dependencies, and architecture."""

    def __init__(self, router: Optional[ModelRouter] = None) -> None:
        self.router = router

    def _build_deterministic_summary(self, analysis: RepositoryAnalysis) -> str:
        lines = [
            f"# Architecture Summary: {analysis.repository_name}",
            "",
            f"- **Repository ID:** `{analysis.repository_id}`",
            f"- **Base Commit:** `{analysis.commit_hash}`",
            f"- **Primary Language:** `{analysis.language}`",
            f"- **Source Files:** {analysis.source_file_count}",
            f"- **Test Files:** {analysis.test_file_count}",
            f"- **Total Lines Indexed:** {analysis.total_lines:,}",
            "",
            "## Architectural Patterns",
        ]
        for pattern in analysis.architectural_patterns:
            lines.append(f"- {pattern}")

        lines.extend(["", "## Core Source Modules"])
        for mod in sorted(analysis.modules, key=lambda m: m.line_count, reverse=True)[:15]:
            class_names = ", ".join(c.name for c in mod.classes[:6]) or "none"
            func_names = ", ".join(f.name for f in mod.functions[:6]) or "none"
            lines.append(
                f"- **`{mod.module_name}`** (`{mod.file_path}`, {mod.line_count} lines) — "
                f"Classes: {class_names}; Functions: {func_names}"
            )

        lines.extend(["", "## Sample Public APIs"])
        for api in analysis.public_apis[:40]:
            lines.append(f"- `{api}`")

        return "\n".join(lines) + "\n"

    async def run(
        self,
        repo_dir: Path,
        spec: RepositorySpec,
        commit_hash: str,
        output_dir: Path,
    ) -> RepositoryAnalysis:
        analysis = analyze_repository_structure(repo_dir, spec, commit_hash)
        deterministic_md = self._build_deterministic_summary(analysis)

        # Optionally enrich architecture summary with LLM synthesis if configured
        summary_md = deterministic_md
        if self.router is not None:
            try:
                self.router.ensure_configured("repository_understanding")
                module_digest = "\n".join(
                    f"- {m.module_name} ({m.file_path}): classes={[c.name for c in m.classes]}, "
                    f"funcs={[f.name for f in m.functions[:10]]}, exports={m.public_exports[:10]}"
                    for m in analysis.modules[:30]
                )
                dep_digest = "\n".join(
                    f"- {d.source} -> {d.target}" for d in analysis.dependencies[:60]
                )
                system_prompt = (
                    "You are the GENIX Repository Scout Agent. "
                    "Synthesize an accurate technical architecture summary in Markdown for a software repository "
                    "using ONLY the verified AST facts provided. Never invent files or APIs."
                )
                user_prompt = (
                    f"Repository: {spec.name} ({spec.language})\n"
                    f"Base Commit: {commit_hash}\n"
                    f"Patterns: {analysis.architectural_patterns}\n\n"
                    f"{wrap_untrusted_content('ast_modules', module_digest)}\n\n"
                    f"{wrap_untrusted_content('dependencies', dep_digest)}\n\n"
                    "Produce a concise, structured Markdown architecture summary covering: "
                    "1) Purpose & Core Abstractions, 2) Module Responsibilities & Data Flow, "
                    "3) Extension Points & Public API Surface, 4) Testing Conventions."
                )
                llm_summary = await self.router.generate_text(
                    role="repository_understanding",
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
                if llm_summary.strip():
                    summary_md = deterministic_md + "\n## AI Architectural Synthesis\n\n" + llm_summary.strip() + "\n"
            except LLMConfigurationError:
                pass

        analysis.architecture_summary = summary_md

        # Persist the 4 required Scout artifacts
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "repository_analysis.json").write_text(
            analysis.model_dump_json(indent=2), encoding="utf-8"
        )
        (output_dir / "architecture_summary.md").write_text(summary_md, encoding="utf-8")
        (output_dir / "dependency_graph.json").write_text(
            json.dumps([d.model_dump() for d in analysis.dependencies], indent=2),
            encoding="utf-8",
        )
        (output_dir / "source_inventory.json").write_text(
            json.dumps([item.model_dump() for item in analysis.source_inventory], indent=2),
            encoding="utf-8",
        )

        return analysis

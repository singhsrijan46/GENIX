"""Agent 2: Feature Discovery Agent."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field

from app.config import RepositorySpec
from app.schemas.models import FeatureProposal, RepositoryAnalysis
from app.security import wrap_untrusted_content
from app.services.llm_client import ModelRouter


class _FeatureProposalBatch(BaseModel):
    proposals: List[FeatureProposal] = Field(default_factory=list)


class FeatureDiscoveryAgent:
    """Agent 2: Discovers realistic, novel, testable feature opportunities."""

    def __init__(self, router: ModelRouter) -> None:
        self.router = router

    def _gather_repo_context(self, repo_dir: Path, analysis: RepositoryAnalysis) -> str:
        sections: List[str] = []
        sections.append(f"Repository: {analysis.repository_name} ({analysis.language})")
        sections.append(f"Commit: {analysis.commit_hash}")
        sections.append(f"Patterns: {', '.join(analysis.architectural_patterns)}")
        sections.append("Public APIs (sample): " + ", ".join(analysis.public_apis[:80]))
        sections.append("\nModules:")
        for mod in sorted(analysis.modules, key=lambda m: m.line_count, reverse=True)[:18]:
            cls_names = [c.name for c in mod.classes]
            fn_names = [f.name for f in mod.functions if f.is_public][:12]
            sections.append(
                f"- {mod.file_path} (module={mod.module_name}, lines={mod.line_count}): "
                f"classes={cls_names}, functions={fn_names}"
            )

        # Include concise excerpts of top source files (wrapped as untrusted data)
        for mod in sorted(analysis.modules, key=lambda m: m.line_count, reverse=True)[:4]:
            fpath = repo_dir / mod.file_path
            if fpath.exists():
                snippet = fpath.read_text(encoding="utf-8", errors="replace")[:3500]
                sections.append(wrap_untrusted_content(mod.file_path, snippet, max_chars=3500))
        return "\n".join(sections)

    async def discover(
        self,
        repo_dir: Path,
        spec: RepositorySpec,
        analysis: RepositoryAnalysis,
        *,
        count: int = 7,
        rejected_feedback: Optional[List[str]] = None,
        existing_feature_names: Optional[List[str]] = None,
    ) -> List[FeatureProposal]:
        context_text = self._gather_repo_context(repo_dir, analysis)
        avoid_list = existing_feature_names or []
        feedback_text = "\n".join(f"- {fb}" for fb in (rejected_feedback or []))

        system_prompt = (
            "You are Agent 2 (Feature Discovery Agent) in GENIX, an autonomous software engineering task factory.\n"
            "Your job is to propose realistic, substantive NEW feature development opportunities for an existing "
            "open-source library.\n\n"
            "STRICT RULES:\n"
            "1. Propose ONLY genuinely NEW features or meaningful new capabilities/extensions to existing APIs.\n"
            "2. NEVER propose bug fixes, typo fixes, refactoring-only changes, or trivial wrappers.\n"
            "3. Every feature MUST be self-contained and testable offline without external network access or real credentials.\n"
            "4. Every feature MUST target real modules present in the repository analysis and follow the repository's idioms.\n"
            "5. All proposals in a batch must be substantively different from each other (different capabilities, APIs, and user workflows).\n"
            "6. Do NOT propose features that already exist in the current codebase at this commit.\n"
            "7. Each proposal must have concrete, unambiguous functional requirements and testable acceptance criteria."
        )

        user_prompt = (
            f"Target Repository: {spec.name} ({spec.language}, test framework: {spec.test_framework})\n"
            f"Please propose {count} distinct, realistic new feature candidates.\n\n"
            f"Already proposed/accepted feature names to AVOID duplicating: {avoid_list}\n"
            + (f"\nFeedback from previously rejected proposals:\n{feedback_text}\n" if feedback_text else "")
            + f"\nRepository Intelligence Context:\n{context_text}\n\n"
            "Return JSON matching the schema with a `proposals` list of objects. For `feature_id`, use short slugs like `feat-01`."
        )

        batch = await self.router.generate_structured(
            role="feature_discovery",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=_FeatureProposalBatch,
        )

        normalized: List[FeatureProposal] = []
        for idx, prop in enumerate(batch.proposals, start=1):
            prop.feature_id = f"feat-{uuid.uuid4().hex[:8]}-{idx:02d}"
            normalized.append(prop)
        return normalized

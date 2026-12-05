"""Agent 4: Task Architect Agent - converts approved features into detailed task specs & instruction.md."""

from __future__ import annotations

from app.config import RepositorySpec
from app.schemas.models import FeatureProposal, RepositoryAnalysis, TaskSpecification
from app.services.llm_client import ModelRouter


class TaskArchitectAgent:
    """Agent 4: Generates self-contained coding task specifications without leaking solutions or tests."""

    def __init__(self, router: ModelRouter) -> None:
        self.router = router

    def _render_instruction_markdown(self, spec_obj: TaskSpecification, repo_spec: RepositorySpec) -> str:
        reqs = "\n".join(f"- {r}" for r in spec_obj.feature_requirements)
        criteria = "\n".join(f"- {c}" for c in spec_obj.acceptance_criteria)
        edges = "\n".join(f"- {e}" for e in spec_obj.edge_cases)
        constraints = "\n".join(f"- {c}" for c in spec_obj.constraints)
        modules = "\n".join(f"- `{m}`" for m in spec_obj.relevant_modules)

        return (
            f"# {spec_obj.title}\n\n"
            f"**Task ID:** `{spec_obj.task_id}`  \n"
            f"**Repository:** `{repo_spec.name}` ({repo_spec.language})  \n"
            f"**Category:** {spec_obj.category}  \n"
            f"**Complexity:** {spec_obj.complexity}\n\n"
            "## Problem Description\n\n"
            f"{spec_obj.description}\n\n"
            "## Context\n\n"
            f"{spec_obj.context}\n\n"
            "## Feature Requirements\n\n"
            f"{reqs}\n\n"
            "## Expected Behaviour\n\n"
            f"{spec_obj.expected_behaviour}\n\n"
            "## Acceptance Criteria\n\n"
            f"{criteria}\n\n"
            "## Edge Cases to Handle\n\n"
            f"{edges}\n\n"
            "## Technical Context & Relevant Modules\n\n"
            f"{spec_obj.technical_context}\n\n"
            f"{modules}\n\n"
            "## Constraints\n\n"
            f"{constraints}\n"
        )

    async def build_task(
        self,
        task_id: str,
        feature: FeatureProposal,
        repo_spec: RepositorySpec,
        analysis: RepositoryAnalysis,
    ) -> TaskSpecification:
        system_prompt = (
            "You are Agent 4 (Task Architect Agent) in GENIX.\n"
            "Convert the approved feature proposal into a crystal-clear, engineering-grade coding task specification.\n\n"
            "CRITICAL RULES:\n"
            "1. The specification and instruction will be given to an autonomous coding agent that ONLY sees "
            "`instruction.md` and the repository checkout.\n"
            "2. Specify exact public API names, parameter names, types, defaults, return values, and error behaviour "
            "so independent tests can verify the exact contract.\n"
            "3. Do NOT include any solution code, patch snippets, or hidden test code.\n"
            "4. Preserve backward compatibility with all existing repository APIs and tests.\n"
            "5. Ensure no external network access or credentials are needed."
        )

        user_prompt = (
            f"Task ID: {task_id}\n"
            f"Repository: {repo_spec.name} (commit: {analysis.commit_hash}, language: {repo_spec.language})\n"
            f"Approved Feature Proposal:\n{feature.model_dump_json(indent=2)}\n\n"
            f"Relevant Repository Patterns: {analysis.architectural_patterns}\n"
            "Return a TaskSpecification JSON object (leave `instruction_markdown` empty; it will be rendered cleanly)."
        )

        task_spec = await self.router.generate_structured(
            role="task_generation",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=TaskSpecification,
        )
        task_spec.task_id = task_id
        task_spec.feature_id = feature.feature_id
        if not task_spec.relevant_modules:
            task_spec.relevant_modules = feature.relevant_modules
        task_spec.instruction_markdown = self._render_instruction_markdown(task_spec, repo_spec)
        return task_spec

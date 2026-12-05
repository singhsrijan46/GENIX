"""Agent 5: Diversity Validation Agent - ensures all generated tasks are substantively distinct."""

from __future__ import annotations

import re
from typing import Dict, List, Set

from pydantic import BaseModel, Field

from app.schemas.models import DiversityReport, DiversityScoreEntry, TaskSpecification
from app.services.llm_client import ModelRouter


class _LLMDiversityReview(BaseModel):
    overall_diversity_score: float = Field(ge=0.0, le=1.0)
    approved: bool
    rejected_task_ids: List[str] = Field(default_factory=list)
    summary: str
    pair_notes: Dict[str, str] = Field(default_factory=dict)


def _tokenize(text: str) -> Set[str]:
    stop = {"the", "and", "for", "with", "that", "this", "from", "into", "when", "must", "should", "will", "click", "task"}
    return {
        tok
        for tok in re.findall(r"[a-z0-9_]{3,}", text.lower())
        if tok not in stop
    }


class DiversityValidationAgent:
    """Agent 5: Evaluates pairwise diversity across generated tasks."""

    def __init__(self, router: ModelRouter) -> None:
        self.router = router

    def _lexical_similarity(self, a: TaskSpecification, b: TaskSpecification) -> float:
        text_a = " ".join([a.title, a.description, a.expected_behaviour, *a.feature_requirements])
        text_b = " ".join([b.title, b.description, b.expected_behaviour, *b.feature_requirements])
        tok_a = _tokenize(text_a)
        tok_b = _tokenize(text_b)
        if not tok_a or not tok_b:
            return 0.0
        return round(len(tok_a & tok_b) / len(tok_a | tok_b), 3)

    async def evaluate(self, tasks: List[TaskSpecification]) -> DiversityReport:
        if len(tasks) <= 1:
            scores = {t.task_id: 1.0 for t in tasks}
            return DiversityReport(
                overall_diversity_score=1.0,
                approved=True,
                per_task_scores=scores,
                pairwise_comparisons=[],
                rejected_task_ids=[],
                summary="Single task generated; trivially distinct.",
            )

        pairwise: List[DiversityScoreEntry] = []
        max_sim_by_task: Dict[str, float] = {t.task_id: 0.0 for t in tasks}

        for i in range(len(tasks)):
            for j in range(i + 1, len(tasks)):
                ta, tb = tasks[i], tasks[j]
                sim = self._lexical_similarity(ta, tb)
                shared_mods = sorted(set(ta.relevant_modules) & set(tb.relevant_modules))
                pairwise.append(
                    DiversityScoreEntry(
                        task_a=ta.task_id,
                        task_b=tb.task_id,
                        similarity=sim,
                        shared_modules=shared_mods,
                        notes=f"Lexical similarity={sim:.2f}",
                    )
                )
                max_sim_by_task[ta.task_id] = max(max_sim_by_task[ta.task_id], sim)
                max_sim_by_task[tb.task_id] = max(max_sim_by_task[tb.task_id], sim)

        # LLM semantic diversity review
        digest = "\n\n".join(
            f"### {t.task_id}: {t.title}\n"
            f"Category: {t.category}\n"
            f"Modules: {t.relevant_modules}\n"
            f"Description: {t.description[:400]}\n"
            f"Requirements: {t.feature_requirements[:5]}"
            for t in tasks
        )
        system_prompt = (
            "You are Agent 5 (Diversity Validation Agent) in GENIX.\n"
            "Evaluate whether the generated coding tasks are substantively different from one another across:\n"
            "- Feature behaviour\n- User interaction\n- API changes\n- Functional rules\n- Source modules\n- Expected outputs\n\n"
            "Reject any task IDs that are merely reworded, renamed, or minor variations of an earlier task."
        )
        user_prompt = (
            f"Tasks to evaluate ({len(tasks)}):\n\n{digest}\n\n"
            "Return JSON matching _LLMDiversityReview."
        )
        llm_review = await self.router.generate_structured(
            role="quality_verification",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=_LLMDiversityReview,
        )

        rejected: Set[str] = set(llm_review.rejected_task_ids)
        for entry in pairwise:
            pair_key = f"{entry.task_a}:{entry.task_b}"
            if pair_key in llm_review.pair_notes:
                entry.notes = f"{entry.notes}; {llm_review.pair_notes[pair_key]}"
            if entry.similarity >= 0.65:
                rejected.add(entry.task_b)

        per_task_scores = {
            tid: round(max(0.0, 1.0 - max_sim), 3)
            for tid, max_sim in max_sim_by_task.items()
        }
        avg_lexical_div = sum(per_task_scores.values()) / len(per_task_scores)
        overall = round((avg_lexical_div + llm_review.overall_diversity_score) / 2.0, 3)

        approved = llm_review.approved and len(rejected) == 0 and overall >= 0.45
        return DiversityReport(
            overall_diversity_score=overall,
            approved=approved,
            per_task_scores=per_task_scores,
            pairwise_comparisons=pairwise,
            rejected_task_ids=sorted(rejected),
            summary=llm_review.summary,
        )

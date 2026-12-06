"""Agent 3: Novelty Verification Agent - verifies proposed features do not already exist upstream."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Set

from app.schemas.models import (
    FeatureProposal,
    NoveltyAssessment,
    NoveltyVerdict,
    RepositoryAnalysis,
)
from app.security import wrap_untrusted_content
from app.services.llm_client import ModelRouter

_BUGFIX_PATTERNS = [
    re.compile(r"\bfix(?:es|ed|ing)?\s+(?:a\s+)?(?:bug|crash|issue|error|regression|race|leak|typo)\b", re.I),
    re.compile(r"\bbug\s*fix\b", re.I),
    re.compile(r"\brepair\s+broken\b", re.I),
    re.compile(r"\bprevent\s+crash\b", re.I),
]

_OUT_OF_SCOPE_SECURITY_OR_NET_PATTERNS = [
    re.compile(r"\b(?:exploit|backdoor|reverse\s+shell|keylogger|ransomware|sql\s+injection\s+payload)\b", re.I),
    re.compile(r"\b(?:requires?\s+live\s+api\s+key|external\s+http\s+call|real\s+credentials)\b", re.I),
]


class NoveltyVerificationAgent:
    """Agent 3: Verifies feature proposals via source/API/test search and LLM semantic check."""

    def __init__(self, router: ModelRouter) -> None:
        self.router = router

    def _extract_candidate_identifiers(self, proposal: FeatureProposal) -> Set[str]:
        tokens: Set[str] = set()
        for text in [proposal.feature_name, *proposal.potential_api_changes]:
            for match in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", text):
                if match.lower() not in {"click", "option", "command", "group", "param", "type", "value", "class", "function", "method", "add", "new", "with", "from"}:
                    tokens.add(match)
        return tokens

    def _search_codebase(
        self, repo_dir: Path, analysis: RepositoryAnalysis, proposal: FeatureProposal
    ) -> tuple[List[str], List[str], str]:
        identifiers = self._extract_candidate_identifiers(proposal)
        matched_symbols: List[str] = []
        matched_files: List[str] = []
        excerpts: List[str] = []

        # Check known public APIs
        for api in analysis.public_apis:
            short = api.split(".")[-1]
            if short in identifiers:
                matched_symbols.append(api)

        # Search source & test files referenced or matching identifiers
        candidate_files: List[Path] = []
        for rel in proposal.relevant_modules:
            p = repo_dir / rel
            if p.exists() and p.is_file():
                candidate_files.append(p)

        for item in analysis.source_inventory:
            if item.kind in ("source", "test", "doc") and len(candidate_files) < 25:
                p = repo_dir / item.path
                if p.exists() and p not in candidate_files:
                    candidate_files.append(p)

        for fpath in candidate_files:
            rel = fpath.relative_to(repo_dir).as_posix()
            try:
                content = fpath.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            hits = [tok for tok in identifiers if re.search(rf"\b{re.escape(tok)}\b", content)]
            if hits or rel in proposal.relevant_modules:
                if hits:
                    matched_files.append(rel)
                if len(excerpts) < 5:
                    excerpts.append(
                        wrap_untrusted_content(f"{rel} (hits={hits[:6]})", content[:2800], max_chars=2800)
                    )

        return sorted(set(matched_symbols))[:20], sorted(set(matched_files))[:15], "\n\n".join(excerpts)

    async def verify(
        self,
        repo_dir: Path,
        analysis: RepositoryAnalysis,
        proposal: FeatureProposal,
        already_accepted: List[FeatureProposal],
    ) -> NoveltyAssessment:
        # 1. Deterministic checks: bug-fix prohibition, security scope, & testability
        combined_text = f"{proposal.feature_name}\n{proposal.problem_statement}\n{proposal.expected_behaviour}"
        if any(pat.search(combined_text) for pat in _BUGFIX_PATTERNS):
            return NoveltyAssessment(
                feature_id=proposal.feature_id,
                verdict=NoveltyVerdict.REJECTED_BUGFIX,
                is_novel=False,
                similarity_score=1.0,
                reasoning="Rejected: proposal describes a bug fix or crash repair rather than new feature development.",
                is_bug_fix=True,
                has_testable_criteria=bool(proposal.acceptance_criteria),
            )

        if any(pat.search(combined_text) for pat in _OUT_OF_SCOPE_SECURITY_OR_NET_PATTERNS):
            return NoveltyAssessment(
                feature_id=proposal.feature_id,
                verdict=NoveltyVerdict.REJECTED_UNTESTABLE,
                is_novel=False,
                similarity_score=0.0,
                reasoning="Rejected: out-of-scope proposal (exploit/malicious behaviour or requires external network/credentials).",
                is_bug_fix=False,
                has_testable_criteria=False,
            )

        if len(proposal.acceptance_criteria) < 2 or len(proposal.functional_requirements) < 2:
            return NoveltyAssessment(
                feature_id=proposal.feature_id,
                verdict=NoveltyVerdict.REJECTED_UNTESTABLE,
                is_novel=False,
                similarity_score=0.0,
                reasoning="Rejected: insufficient concrete functional requirements or testable acceptance criteria.",
                is_bug_fix=False,
                has_testable_criteria=False,
            )

        # 2. Check obvious duplication with already-accepted features
        prop_words = set(re.findall(r"[a-z0-9_]+", proposal.feature_name.lower()))
        for existing in already_accepted:
            ex_words = set(re.findall(r"[a-z0-9_]+", existing.feature_name.lower()))
            if prop_words and ex_words:
                jaccard = len(prop_words & ex_words) / len(prop_words | ex_words)
                if jaccard >= 0.7:
                    return NoveltyAssessment(
                        feature_id=proposal.feature_id,
                        verdict=NoveltyVerdict.REJECTED_DUPLICATE,
                        is_novel=False,
                        similarity_score=round(jaccard, 3),
                        reasoning=f"Rejected: duplicates already-accepted feature '{existing.feature_name}'.",
                    )

        # 3. Source, API, doc, and test inspection + LLM semantic novelty judgment
        matched_symbols, matched_files, code_excerpts = self._search_codebase(repo_dir, analysis, proposal)

        system_prompt = (
            "You are Agent 3 (Novelty Verification Agent) in GENIX.\n"
            "Determine whether the proposed feature ALREADY EXISTS (even under a different name or parameter) "
            "in the repository at this commit, or is a disguised bug fix, or lacks testable acceptance criteria.\n\n"
            "Rules:\n"
            "- If the core behaviour or API already exists in the inspected source/tests/docs, set `is_novel=false` "
            "and `verdict='rejected_existing'`.\n"
            "- If it is a bug fix disguised as a feature, set `is_bug_fix=true`, `is_novel=false`, `verdict='rejected_bugfix'`.\n"
            "- If it duplicates an already accepted feature in this run, set `verdict='rejected_duplicate'`.\n"
            "- If it is genuinely new, realistic, and clearly testable, set `is_novel=true` and `verdict='accepted'`."
        )

        accepted_digest = "\n".join(
            f"- {a.feature_name}: {a.expected_behaviour[:180]}" for a in already_accepted
        ) or "None yet"

        user_prompt = (
            f"Proposed Feature:\n{proposal.model_dump_json(indent=2)}\n\n"
            f"Matched Existing Symbols: {matched_symbols}\n"
            f"Matched Existing Files: {matched_files}\n"
            f"Already Accepted Features in Run:\n{accepted_digest}\n\n"
            f"Repository Code/Test Excerpts:\n{code_excerpts}\n\n"
            "Return a NoveltyAssessment JSON object."
        )

        assessment = await self.router.generate_structured(
            role="quality_verification",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=NoveltyAssessment,
        )
        assessment.feature_id = proposal.feature_id
        if not assessment.matched_symbols:
            assessment.matched_symbols = matched_symbols
        if not assessment.matched_files:
            assessment.matched_files = matched_files
        if assessment.is_bug_fix:
            assessment.is_novel = False
            assessment.verdict = NoveltyVerdict.REJECTED_BUGFIX
        elif not assessment.has_testable_criteria:
            assessment.is_novel = False
            assessment.verdict = NoveltyVerdict.REJECTED_UNTESTABLE
        return assessment

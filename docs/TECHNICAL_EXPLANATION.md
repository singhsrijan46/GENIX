# GENIX — Technical Explanation & Hackathon Submission Specification

This document fulfills the **Technical Explanation** deliverable for **Track 1: Coding Task Factory** of the Innodata AI Hackathon, detailing design decisions, core assumptions, reused components, declared models/tools, task variation strategy, and validation rigor.

---

## 1. Design Decisions & Architecture Standards

1. **Strict Information Isolation (Anti-Leakage Design):**
   - `TaskArchitectAgent` produces `instruction.md` strictly from approved `FeatureProposal` specs and repository AST context—never touching tests or patches.
   - `TestEngineerAgent` generates `tests/test_feature.*` strictly from `instruction.md` and repository test conventions **before** any reference implementation exists, and verifies that the generated tests fail on the unmodified base commit.
   - `ImplementationAgent` operates in a separate isolated clone (`workspace/runs/<run_id>/task_workspaces/task_XX/`), never edits `tests/`, and emits `solution/solution.patch`.

2. **Pristine Base Commits & Concurrency Safety:**
   - `GitManager` resolves any requested tag or ref to an exact **40-character upstream commit SHA** and verifies `HEAD == base_commit` with a clean working tree.
   - Every task runs in its own isolated directory; destructive operations never run concurrently against the same working copy.

3. **Harbor `0.25.x` Compliance & Fractional Reward Grading:**
   - `HarborPackagingAgent` validates every task package using `harbor.models.task.task.Task` and `harbor.lint.lint_task`.
   - `tests/test.sh` implements the exact Track 1 reward matrix:
     - Any regression test failure $\rightarrow$ `0.0`
     - All feature tests pass (with regression passing) $\rightarrow$ `1.0`
     - Partial feature test pass (with regression passing) $\rightarrow$ `round(passed / total, 4)`
   - `task.toml` enforces `network_mode = "no-network"` across `[environment]`, `[agent]`, and `[verifier]`, and stores the 40-character `base_commit` under `[metadata]`.

4. **Resumability & Honest Failure Reporting:**
   - Every stage's status, duration, error, and artifacts are persisted via `StateStore` (`SQLAlchemyStore` on SQLite WAL, swappable to PostgreSQL).
   - Failed runs can resume from the last completed stage via `POST /api/pipelines/{run_id}/resume` or `python -m genix resume --run-id <run_id>`.
   - Missing API credentials or an unavailable Docker daemon are surfaced explicitly—GENIX never fabricates AI outputs or passing Harbor rewards.

---

## 2. Declared Models & Tools

All models are routed via an OpenAI-compatible interface configured in `configs/models.yaml` (credentials sourced exclusively from environment variables):

| Agent Role | Default Provider | Default Model | Purpose |
|---|---|---|---|
| `repository_understanding` | `openai` | `gpt-4o-mini` | Architectural synthesis from AST digests |
| `feature_discovery` | `openai` | `gpt-4o` | Novel feature opportunity discovery |
| `quality_verification` | `openai` | `gpt-4o-mini` | Novelty verification & pairwise diversity review |
| `task_generation` | `openai` | `gpt-4o` | Self-contained `instruction.md` specification |
| `test_generation` | `openai` | `gpt-4o` | Requirement-driven feature & regression tests |
| `reference_implementation` | `openai` | `gpt-4o` | Reference `solution.patch` & error-driven repair |

### Declared Libraries & Tools
- **Harbor:** `harbor==0.25.0` (`Task`, `lint_task`, `harbor run -a nop|oracle`)
- **Backend:** Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy, Typer, OpenAI Python SDK
- **Static Analysis & Mutation:** Python `ast` (`ast.parse`, `ast.unparse`), Git CLI (`HTTP/1.1` shallow fetch & `git apply --check`)
- **Target Runners:** `pytest` (`pallets/click`), `vitest` + `pnpm` (`colinhacks/zod`), `CMake` + `ctest` (`open-source-parsers/jsoncpp`)
- **Frontend:** Next.js 15, TypeScript, Tailwind CSS, Recharts, TanStack React Query, Lucide Icons

---

## 3. Task Variation Strategy (5 Substantively Different Tasks)

1. **Batch Over-Generation & Novelty Filtering:** `FeatureDiscoveryAgent` generates `num_tasks + 2` candidates with explicit anti-bugfix and anti-duplication instructions. `NoveltyVerificationAgent` inspects source symbols, existing tests, and documentation to reject existing behaviour, bug fixes, or out-of-scope security/network requests, regenerating replacements up to 3 rounds.
2. **Dual Lexical + Semantic Diversity Gate:** `DiversityValidationAgent` computes pairwise token Jaccard similarity across task descriptions, requirements, and target modules, combined with an LLM semantic review comparing behaviour, user interaction, API changes, and outputs. Any task exceeding similarity threshold (`>= 0.65`) or flagged semantically as a variation/rewording is rejected and replaced.

---

## 4. Reused Components & Core Assumptions

- **Reused Components:** `harbor==0.25.0` task/verifier/lint models, `pallets/click`'s pinned `requirements/tests.txt` (`pytest==8.3.4`), `AsyncOpenAI` client, and SQLAlchemy ORM.
- **Core Assumptions:**
  - Docker Engine must be running on the evaluation host to execute Harbor `nop` and `oracle` containers.
  - A valid LLM provider API key (or local Ollama instance) must be set via environment variables for Stages 6–11.
  - Repositories are strictly restricted to the allowlisted Track 1 targets (`click`, `zod`, `jsoncpp`) defined in `configs/repositories.yaml`.

---

## 5. Validation Evidence & Reproducibility Artifacts

Each completed pipeline run writes to `workspace/runs/<run_id>/`:
- `run_manifest.json`: Full declaration of models, temperatures, tool versions, 40-char `base_commit`, and SHA-256 checksums of all generated task files.
- `validation_evidence.md` & `validation_evidence.json`: Baseline test logs, Harbor `nop` (`0.0`) and `oracle` (`1.0`) outcomes, repair attempt histories, mutation testing kill scores, and the 12-point quality checklist.
- `final_report.json`: Machine-readable report powering `/api/reports/{run_id}` and downloadable Markdown/JSON exports.

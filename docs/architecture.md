# GENIX System Architecture

GENIX (Generative Engineering Intelligence eXecutor) is a modular, multi-agent coding task factory composed of four primary layers:

## 1. Repository & Intelligence Layer (`backend/app/repository/`, `backend/app/intelligence/`)
- **Repository Adapters** (`ClickRepositoryAdapter`, `ZodRepositoryAdapter`, `JsonCppRepositoryAdapter`) encapsulate dependency installation, baseline test execution, Dockerfile synthesis, and Harbor `test.sh` runner generation.
- **GitManager** maintains a pristine upstream mirror under `workspace/repositories/<id>/origin`, resolves release tags/refs to full 40-character commit hashes, and provisions isolated per-task clones.
- **AST & Static Analyzer** parses Python ASTs (`ast.parse`) and TypeScript/C++ modules to build `repository_analysis.json`, `dependency_graph.json`, `source_inventory.json`, and `architecture_summary.md`.

## 2. Multi-Agent Generation & Verification Layer (`backend/app/features/`, `task_generation/`, `test_generation/`, `implementation/`, `mutation/`)
- Routes each cognitive role through `ModelRouter` (`configs/models.yaml`), using OpenAI-compatible structured JSON outputs with retry/rate-limit backoff and `<UNTRUSTED_DATA>` prompt-injection isolation.

## 3. Harbor 0.25.x Packaging & Validation Layer (`backend/app/harbor/`, `backend/app/validation/`)
- Emits Harbor 0.25.0-compliant task directories verified via `harbor.models.task.task.Task`.
- Executes `harbor run -a nop` (expected reward `0.0`) and `harbor run -a oracle` (expected reward `1.0`) in isolated Docker containers.

## 4. Persistence, API & Command Center (`backend/app/database/`, `api/`, `genix/`, `frontend/`)
- SQLAlchemy persistence behind `StateStore` (SQLite default, PostgreSQL-ready).
- FastAPI REST + WebSocket/SSE live streaming + Typer CLI sharing the exact same `PipelineOrchestrator`.
- Next.js + TypeScript + Tailwind CSS Command Center dashboard.

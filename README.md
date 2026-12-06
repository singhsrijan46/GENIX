# GENIX — Generative Engineering Intelligence eXecutor

**GENIX** is an autonomous multi-agent coding task factory built for Track 1 of the Innodata AI Hackathon. Given a supported open-source repository and upstream release tag/commit, GENIX clones the repository cleanly, verifies the original baseline tests, performs AST-driven architectural analysis, discovers novel feature opportunities, generates five substantively distinct feature-development tasks, creates independent requirement-driven tests, builds and repairs reference implementations, runs mutation testing, validates tasks with **Harbor 0.25.x** inside Docker, and packages self-contained Harbor task directories.

---

## Key Capabilities

- **Supported Repositories (`configs/repositories.yaml`)**:
  - `pallets/click` (Python / `pytest` / `pip install -e .`) — default
  - `colinhacks/zod` (TypeScript / `vitest` / `pnpm install && pnpm build`)
  - `open-source-parsers/jsoncpp` (C++ / `CMake` + `ctest`)
- **10 Coordinated Agents** across a **16-Stage Resumable Pipeline**:
  1. Repository Scout (`ast_analyzer.py`, `scout.py`)
  2. Feature Discovery (`discovery.py`)
  3. Novelty Verification (`novelty.py`)
  4. Task Architect (`architect.py`)
  5. Diversity Validation (`diversity.py`)
  6. Test Engineer (`engineer.py`)
  7. Implementation & Automated Repair (`implementation/engineer.py`)
  8. Validation Agent (`validator.py` — Harbor NOP `0.0` & Oracle `1.0`)
  9. Mutation Testing (`mutation/tester.py`)
  10. Harbor Packaging (`harbor/packager.py`)
- **Two Execution Modes Sharing One Backend Engine**:
  - **GENIX Command Center (Web UI)**: Next.js + TypeScript + Tailwind + Recharts + React Query + WebSocket live progress.
  - **GENIX CLI**: `python -m genix run`, `resume`, `validate`, `report`, `serve`.

---

## Project Structure

```
GENIX/
├── backend/
│   ├── app/
│   │   ├── api/              # FastAPI REST, SSE, and WebSocket endpoints
│   │   ├── database/         # SQLAlchemy ORM + StateStore repository abstraction
│   │   ├── features/         # Feature Discovery & Novelty Verification agents
│   │   ├── harbor/           # Harbor 0.25.x task packager
│   │   ├── implementation/   # Reference Implementation & Repair agent
│   │   ├── intelligence/     # Python AST / static analyzer & Repository Scout
│   │   ├── mutation/         # AST Mutation Testing agent
│   │   ├── orchestrator/     # Central 16-stage pipeline orchestrator
│   │   ├── repository/       # GitManager + Click/Zod/JsonCpp adapters
│   │   ├── schemas/          # Pydantic v2 domain schemas
│   │   ├── services/         # OpenAI-compatible ModelRouter, EventBroadcaster, process runner
│   │   ├── task_generation/  # Task Architect & Diversity Validation agents
│   │   ├── test_generation/  # Independent Test Engineer agent
│   │   ├── validation/       # Harbor NOP & Oracle validation runner + quality checklist
│   │   └── main.py
│   ├── genix/                # `python -m genix` Typer CLI
│   ├── tests/                # Pytest test suite
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/                 # Next.js 15 TypeScript Command Center
├── configs/
│   ├── repositories.yaml
│   └── models.yaml
├── docs/
│   ├── architecture.md
│   ├── pipeline.md
│   ├── agents.md
│   └── validation.md
├── workspace/                # Cloned repos, run artifacts, SQLite DB, generated Harbor tasks
├── .env.example
├── docker-compose.yml
└── README.md
```

---

## Installation & Setup

### 1. Prerequisites
- Python **3.11+**
- Git
- Docker Engine / Docker Desktop (required running for Harbor container validation)
- Node.js **20+** (for running the Next.js Command Center locally)

### 2. Backend & Harbor 0.25.x Setup

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install --upgrade pip
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
.\.venv\Scripts\pip.exe install setuptools
.\.venv\Scripts\pip.exe install --no-build-isolation --no-deps -e .\backend
```

Verify Harbor & CLI:

```powershell
.\.venv\Scripts\harbor.exe --help
.\.venv\Scripts\python.exe -m genix --help
```

### 3. Environment Configuration

Copy `.env.example` to `.env` and configure your LLM provider API key via environment variables (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

Supported providers in `configs/models.yaml` (all via OpenAI-compatible API abstraction):
- `openai` (`OPENAI_API_KEY`)
- `openrouter` (`OPENROUTER_API_KEY`)
- `gemini` (`GEMINI_API_KEY`)
- `groq` (`GROQ_API_KEY`)
- `ollama` (local `http://localhost:11434/v1`)
- `custom` (`GENIX_LLM_BASE_URL` + `GENIX_LLM_API_KEY`)

Per-agent models, temperatures, token limits, and timeouts are configured in `configs/models.yaml`.

### 4. Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

---

## Running GENIX

### Mode A: Web Command Center
Start the backend API server:
```powershell
.\.venv\Scripts\python.exe -m genix serve --host 0.0.0.0 --port 8000
```
Then open `http://localhost:3000`, navigate to **New Pipeline**, choose `pallets/click` (or `zod`/`jsoncpp`), resolve a commit hash, and start execution.

### Mode B: CLI

Run the complete pipeline:
```powershell
.\.venv\Scripts\python.exe -m genix run --repository click --commit 8.5.1 --num-tasks 5
```

Resume an interrupted/failed run:
```powershell
.\.venv\Scripts\python.exe -m genix resume --run-id <run_id>
```

Re-run Harbor validation for a run:
```powershell
.\.venv\Scripts\python.exe -m genix validate --run-id <run_id>
```

Export final quality report:
```powershell
.\.venv\Scripts\python.exe -m genix report --run-id <run_id> --output report.json
```

Run pre-flight environment diagnostics (Python, Git, Harbor `0.25.0`, Docker, repo configs, API keys):
```powershell
.\.venv\Scripts\python.exe -m genix doctor
```

---

## Outputs

- **Packaged Harbor Tasks**: `workspace/generated_tasks/<run_id>/task_01/` .. `task_05/`
  - `instruction.md`, `task.toml`, `environment/Dockerfile`, `solution/solution.patch`, `solution/solve.sh`, `tests/test_feature.py`, `tests/fail_to_pass.json`, `tests/pass_to_pass.json`, `tests/test.sh`
- **Run Artifacts**: `workspace/runs/<run_id>/`
  - `analysis/` (`repository_analysis.json`, `architecture_summary.md`, `dependency_graph.json`, `source_inventory.json`)
  - `harbor_runs/` (Harbor NOP & Oracle job results and verifier logs)
  - `logs.jsonl`, `final_report.json`, `run_manifest.json`, `validation_evidence.md`, and `validation_evidence.json`
- **Technical Explanation**: [docs/TECHNICAL_EXPLANATION.md](docs/TECHNICAL_EXPLANATION.md)

---

## Assumptions, Limitations & Troubleshooting

- **LLM Credentials**: Stages 1–5 (commit resolution, cloning, baseline tests, AST analysis) run without external LLM credentials; Stages 6–11 require a valid API key for the configured provider. GENIX fails fast with a clear configuration message rather than fabricating outputs.
- **Docker Requirement**: Harbor 0.25.x executes `nop` and `oracle` trials inside Docker containers. If the Docker daemon is stopped, GENIX records `environment_unavailable` and will not falsely mark tasks validated.
- **Zod & JsonCpp Toolchains**: Local baseline verification (outside Docker) requires `pnpm` for `zod` and `cmake` + C++ compiler for `jsoncpp`; inside Harbor Docker containers, `environment/Dockerfile` provisions the full toolchain automatically.
- **Prompt Injection Defense**: Repository source code and test outputs passed to LLM prompts are wrapped inside `<UNTRUSTED_DATA>` isolation blocks and secrets are redacted before persistence or streaming.

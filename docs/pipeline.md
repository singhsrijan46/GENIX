# 16-Stage Pipeline Lifecycle

1. **Repository Selection**: Validates the target repository against `configs/repositories.yaml` (`click`, `zod`, `jsoncpp`).
2. **Commit Resolution**: Resolves the release tag or ref to a full 40-character commit hash.
3. **Repository Cloning**: Clones an isolated clean checkout at the exact base commit.
4. **Baseline Verification**: Installs dependencies and verifies all upstream tests pass before generation.
5. **Repository Analysis (Agent 1)**: Runs AST/static analysis and generates Scout artifacts.
6. **Feature Discovery (Agent 2)**: Proposes candidate new features (bug fixes prohibited).
7. **Novelty Checking (Agent 3)**: Searches source, APIs, docs, and tests; rejects existing features, bug fixes, duplicates, or untestable proposals and triggers regeneration if needed.
8. **Task Generation (Agent 4)**: Converts approved features into 5 detailed task specifications and `instruction.md` files.
9. **Diversity Checking (Agent 5)**: Scores pairwise similarity across behaviour, APIs, rules, and modules; replaces overly similar tasks.
10. **Test Generation (Agent 6)**: Produces independent `tests/test_feature.*`, `fail_to_pass.json`, `pass_to_pass.json`, and `test.sh`, verifying baseline failure.
11. **Reference Implementation (Agent 7)**: Implements each feature in an isolated task workspace, runs feature + regression tests, repairs failures (up to `GENIX_MAX_REPAIR_ATTEMPTS`), and emits `solution/solution.patch`.
12. **Baseline Validation (Agent 8 - NOP)**: Runs `harbor run -a nop` and verifies reward `0.0`.
13. **Oracle Validation (Agent 8 - Oracle)**: Runs `harbor run -a oracle` and verifies reward `1.0`.
14. **Mutation Testing (Agent 9)**: Injects targeted AST faults in an isolated copy and calculates mutation kill score.
15. **Harbor Packaging (Agent 10)**: Finalizes and schema-validates each `task_01`..`task_05` Harbor package.
16. **Final Report Generation**: Persists `final_report.json` and downloadable JSON/Markdown quality reports.

## Failure Recovery & Resumption
Every stage's status, timing, error, and artifacts are persisted in SQLite. Calling `POST /api/pipelines/{run_id}/resume` or `python -m genix resume --run-id <run_id>` skips `completed` stages and resumes from the failed stage without discarding earlier outputs.

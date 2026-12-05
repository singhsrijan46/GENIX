# GENIX Multi-Agent Specifications

| # | Agent | Role Config Key | Primary Inputs | Outputs |
|---|-------|-----------------|----------------|---------|
| 1 | Repository Scout | `repository_understanding` | Clean repo checkout | `repository_analysis.json`, `architecture_summary.md`, `dependency_graph.json`, `source_inventory.json` |
| 2 | Feature Discovery | `feature_discovery` | AST analysis, source excerpts | Structured `FeatureProposal` batch |
| 3 | Novelty Verification | `quality_verification` | Proposals, source/test search matches | `NoveltyAssessment` (`accepted` or typed rejection) |
| 4 | Task Architect | `task_generation` | Accepted proposals, repo patterns | `TaskSpecification` + `instruction.md` |
| 5 | Diversity Validation | `quality_verification` | Generated tasks | `DiversityReport` + per-task scores |
| 6 | Test Engineer | `test_generation` | `instruction.md`, repo conventions | `test_feature.*`, `fail_to_pass.json`, `pass_to_pass.json`, `test.sh` |
| 7 | Implementation Agent | `reference_implementation` | `instruction.md`, feature tests, source files | `solution/solution.patch` + repair attempt logs |
| 8 | Validation Agent | N/A (Deterministic) | Packaged Harbor task dir | `TaskValidationSummary` (NOP + Oracle outcomes) |
| 9 | Mutation Testing Agent | N/A (AST + pytest) | `solution.patch`, feature tests | `MutationReport` + mutation score |
| 10 | Harbor Packaging Agent | N/A (Deterministic) | Spec, patch, tests, Dockerfile | Validated Harbor 0.25.x task directory |

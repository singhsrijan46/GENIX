# Harbor 0.25.x Packaging & Validation Guide

GENIX packages each validated task under `workspace/generated_tasks/<run_id>/task_XX/`:

```
task_01/
├── instruction.md
├── task.toml
├── environment/
│   └── Dockerfile
├── solution/
│   ├── solution.patch
│   └── solve.sh
└── tests/
    ├── test_feature.py
    ├── fail_to_pass.json
    ├── pass_to_pass.json
    └── test.sh
```

## Harbor 0.25.x Compatibility Notes
- `Harbor` (`harbor==0.25.0`) `OracleAgent` executes `solution/solve.sh` inside `/app`, which applies `/solution/solution.patch` via `git apply`. Both `solution.patch` and `solve.sh` are packaged.
- `Harbor` `Verifier` executes `tests/test.sh` and reads `/logs/verifier/reward.txt` (`1` when both feature tests and repository regression tests pass; `0` otherwise).
- `task.toml` uses `schema_version = "1.4"` and sets `network_mode = "no-network"` for `[environment]`, `[agent]`, and `[verifier]`.
- Validation commands executed by `ValidationAgent`:
  - `harbor run -p <task_dir> -a nop -k 1 -o <out_dir> --no-delete -y` (expected reward `0.0`)
  - `harbor run -p <task_dir> -a oracle -k 1 -o <out_dir> --no-delete -y` (expected reward `1.0`)
- If Docker is unavailable, GENIX records `environment_unavailable` and does **not** mark the task validated.

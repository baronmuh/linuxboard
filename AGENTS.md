# Agent protocol

Entry point for AI-assisted work in this repository. Read only the documents and source files needed for the task.

## Workflow

1. Clarify the requested outcome and constraints.
2. Read `docs/PROJECT_MAP.md` to locate the module and tests.
3. Load only the relevant specs and contracts listed there.
4. Check `docs/CONTRACTS.md` before changing any public interface, schema, CLI command, setting or UI result.
5. Identify observable behavior that must not change.
6. Implement the smallest coherent change.
7. Write self-explanatory code; keep rationale in `docs/DECISIONS.md`, not in comments.
8. Run the checks listed in `docs/PROJECT_MAP.md` and the non-regression gate in `docs/STATUS.md`.
9. Compare against `audit/evidence/restructure/baseline/` using `audit/scripts/capture_baseline_snapshot.py`.
10. Update only the documentation affected by the change and report concisely: what changed, evidence, remaining risks.

## Permanent rules

- Do not read the entire repository when a targeted path is enough.
- Do not edit files outside the task scope.
- Do not add unnecessary abstraction, dependencies or layers.
- Do not duplicate functionality or documentation; one source of truth per fact.
- Do not silently break a contract, schema, CLI behavior or user data format.
- Do not use comments or docstrings to compensate for unclear code.
- Do not claim success without objective verification.
- Do not modify tests to hide regressions; never delete or weaken assertions.
- Do not edit files under `audit/evidence/` except when producing a new evidence artifact; baseline evidence is immutable.
- Prefer deterministic tools/scripts over repeating manual AI reasoning.
- Keep code, contracts, specs, project map and tests consistent.

## Commands

```bash
cd /workspace/linuxboard
source /workspace/linuxboard_env.sh
/usr/bin/python3 -m unittest discover -s tests
/usr/bin/python3 audit/scripts/capture_baseline_snapshot.py --out /tmp/linuxboard-current --compare audit/evidence/linuxboard/contracts
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
bash tests/e2e/run_e2e.sh
```

Full baseline/campaign commands: `audit/evidence/restructure/baseline/VERIFICATION.md`.

## Escalate to a human

Stop and ask before: changing public behavior, changing persisted data/schema incompatibly, altering install/autostart/IBus integration, deleting user data, large architectural moves, or changing a baseline fixture otherwise than by regenerating a new versioned baseline.

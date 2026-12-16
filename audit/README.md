# Engineering audit — working notes

This directory holds the requirements checklist, findings, reproducible probe
scripts and raw evidence for the engineering audit of Gboard for Linux.

Baseline commit: see `git log --oneline | tail -1` (initial import).

## Reproduce

```bash
source /workspace/gboard/build/env.sh      # container private sysroot

# unit/integration suite
/usr/bin/python3 -m unittest discover -s tests -v

# configuration window driven through real GTK4 widgets
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py

# self-contained real desktop E2E (Xvfb + openbox + D-Bus + IBus + GTK4 client)
bash tests/e2e/run_e2e.sh

# performance + profile
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py 20
```

Raw logs live under `audit/evidence/baseline/` and `audit/evidence/final/`.

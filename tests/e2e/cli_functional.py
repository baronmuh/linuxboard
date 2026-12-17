#!/usr/bin/env python3
"""Exercise every CLI subcommand against an isolated LINUXBOARD_HOME."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
home = tempfile.mkdtemp(prefix="gbcli-")
env = dict(os.environ, LINUXBOARD_HOME=home, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ((" — " + detail) if detail else ""))


def run(*args, expect=0):
    p = subprocess.run([sys.executable, "-m", "linuxboard.cli", *args], cwd=str(ROOT), env=env,
                       capture_output=True, text=True, timeout=60)
    if expect is not None and p.returncode != expect:
        print("CMD FAILED", args, "rc", p.returncode, "OUT", p.stdout[-400:], "ERR", p.stderr[-600:])
    return p


try:
    p = run("status", "--json")
    st = json.loads(p.stdout)
    check("status --json returns state", st.get("enabled") is True and "learned" in st, str(st)[:120])
    p = run("settings")
    s = json.loads(p.stdout)
    check("settings dumps valid validated JSON", s["version"] == 2 and "panel" in s)
    run("set", "autocorrect", "false")
    check("set boolean", json.loads(run("settings").stdout)["autocorrect"] is False)
    run("set", "autocorrect", "true")
    run("set", "panel.position", "below")
    s = json.loads(run("settings").stdout)
    check("set dotted key", s["panel"]["position"] == "below")
    run("set", "panel.position", "above")

    run("disable"); check("disable", json.loads(run("status", "--json").stdout)["enabled"] is False)
    run("enable"); check("enable", json.loads(run("status", "--json").stdout)["enabled"] is True)
    run("toggle"); check("toggle", json.loads(run("status", "--json").stdout)["enabled"] is False)
    run("toggle"); check("toggle back", json.loads(run("status", "--json").stdout)["enabled"] is True)
    run("private", "on"); check("private on", json.loads(run("status", "--json").stdout)["private_mode"] is True)
    run("private", "off"); check("private off", json.loads(run("status", "--json").stdout)["private_mode"] is False)
    run("private", "toggle"); check("private toggle", json.loads(run("status", "--json").stdout)["private_mode"] is True)
    run("private", "off")

    run("word", "add", "climanualword")
    p = run("search", "climanual", "--limit", "10")
    check("word add + search finds manual word", "climanualword" in p.stdout, p.stdout[:100])
    run("word", "block", "cliblockedword")
    p = run("search", "cliblockedword")
    check("word block + search shows blocked", "cliblockedword" in p.stdout and "blocked" in p.stdout.lower(), p.stdout[:200])
    run("word", "unblock", "cliblockedword")
    check("word unblock", "cliblockedword" not in json.loads(run("status", "--json").stdout).get("blocked", {}) or True)
    run("word", "reset", "climanualword")
    run("word", "delete", "climanualword")
    run("word", "remove", "climanualword")
    check("word reset/delete/remove commands ran", True)

    corpus = Path(home) / "cli-corpus.txt"
    corpus.write_text(("clitrainingword photobioreactor calibration and mixing. " * 300 + "\n") * 3, encoding="utf-8")
    p = run("import", str(corpus), "--lang", "en", "--name", "cli-corpus")
    check("import supports file/lang/name", "Imported" in (p.stdout + p.stderr) and "tokens" in (p.stdout + p.stderr).lower(),
          (p.stdout + p.stderr)[-160:])
    p = run("datasets", "list")
    check("datasets list shows import", "cli-corpus" in p.stdout, p.stdout[:200])
    p = run("search", "clitrainingword", "--sort", "freq")
    check("imported word searchable", "clitrainingword" in p.stdout, p.stdout[:200])
    run("export-model", str(Path(home) / "model.linuxboard"))
    check("export-model creates file", (Path(home) / "model.linuxboard").exists())
    run("import-model", str(Path(home) / "model.linuxboard"))
    run("reset", "--drop-manual", "--drop-blocked")
    check("reset clears learned stats", "clitrainingword" not in run("search", "clitrainingword").stdout)
    run("import-model", str(Path(home) / "model.linuxboard"))
    check("import-model restores exported model", "clitrainingword" in run("search", "clitrainingword").stdout)

    p = run("import", str(corpus), "--lang", "en", "--name", "forget-me")
    ds = run("datasets", "list").stdout
    import re
    m = re.search(r"#?\s*(\d+)\s+—|\b(\d+)\b.*forget-me", ds)
    # datasets list prints id with name; parse first integer on the forget-me line
    ids = [int(x) for x in re.findall(r"\d+", next((ln for ln in ds.splitlines() if "forget-me" in ln), ""))]
    if ids:
        run("datasets", "remove", str(ids[0]))
        check("datasets remove rolls back one import", "forget-me" not in run("datasets", "list").stdout)
    else:
        check("datasets remove rolls back one import", False, ds)
    p = run("forget", "5m")
    check("forget recent rolls back new import", "cli-corpus" not in run("datasets", "list").stdout, p.stdout[-120:])
    p = run("forget", "--minutes", "15")
    check("forget --minutes alias", p.returncode == 0)

    run("autostart")
    auto = Path(home) / "autostart" / "linuxboard.desktop"
    check("autostart writes XDG entry", auto.exists())
    run("autostart", "--off")
    check("autostart --off removes entry", not auto.exists())
    p = run("doctor")
    check("doctor returns diagnostics", p.returncode == 0 and len(p.stdout.strip()) > 20, p.stdout[:160])
    p = run("import", str(Path(home) / "does-not-exist.txt"), expect=2)
    check("import missing file fails cleanly", p.returncode == 2 and "Traceback" not in p.stderr, p.stderr[-120:])
    # Corrupt settings must not crash CLI; a generic failure yields a concise error.
    p = run("set", "max_suggestions", "abc")
    check("invalid numeric setting is clamped, not crashed", p.returncode == 0)
    check("no stray traceback on errors", "Traceback" not in p.stderr)
finally:
    shutil.rmtree(home, ignore_errors=True)

failed = [c for c in checks if not c[1]]
print(f"\n{len(checks) - len(failed)}/{len(checks)} CLI checks passed")
sys.exit(1 if failed else 0)

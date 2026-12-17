#!/usr/bin/env python3
"""Kill processes whose argv matches a substring, never the invoking shell tree."""
import os, sys, signal

needles = sys.argv[1:]
me = os.getpid()
protected = {me}
pid = me
for _ in range(8):
    try:
        stat = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
        pid = int(stat[1])
        protected.add(pid)
        if pid <= 1:
            break
    except Exception:
        break

killed = []
for entry in os.listdir("/proc"):
    if not entry.isdigit():
        continue
    p = int(entry)
    if p in protected:
        continue
    try:
        argv = open(f"/proc/{p}/cmdline", "rb").read().split(b"\0")
        argv = [a.decode("utf-8", "replace") for a in argv if a]
    except Exception:
        continue
    joined = " ".join(argv)
    if any(n in joined for n in needles):
        # only kill our helper categories, not unrelated shells mentioning them
        if any(k in joined for k in ("ibus-daemon", "ibus-ui-gtk3", "linuxboard.ibus_engine",
                                    "tests/e2e/gtk4_", "tests/e2e/gtk_client.py", "tests/e2e/gtk3_client.py",
                                    "tests/e2e/test_panel", "dbus-monitor", "linuxboard-daemon",
                                    "linuxboard-config", "Xvfb", "openbox")):
            if "proc_kill.py" in joined:
                continue
            try:
                os.kill(p, signal.SIGTERM)
                killed.append((p, joined[:90]))
            except Exception:
                pass
print("killed", killed)

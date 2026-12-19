#!/usr/bin/env python3
"""Self-contained end-to-end verification of LinuxBoard.

Starts a private X server (Xvfb), a window manager (openbox), dbus + IBus with
the real GTK IBus panel, the LinuxBoard IBus engine and a real GTK4 client with the
IBus input module.  It then types through the full stack with xdotool and
checks what the application actually received (not what the engine intended).

Run through tests/e2e/run_e2e.sh so the container sysroot environment is loaded
and dbus-run-session provides a session bus.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DISPLAY = os.environ.get("LINUXBOARD_E2E_DISPLAY", ":96")

SYSROOT = os.environ.get("LINUXBOARD_SYSROOT", "")
IBUS_DAEMON = shutil.which("ibus-daemon") or "/usr/bin/ibus-daemon"
IBUS = shutil.which("ibus") or "/usr/bin/ibus"
OPENBOX = shutil.which("openbox")
XVFB = shutil.which("Xvfb")
XDOTOOL = shutil.which("xdotool")
XWININFO = shutil.which("xwininfo")
XWD = shutil.which("xwd")
PANEL = os.path.join(SYSROOT, "usr/libexec/ibus-ui-gtk3") if SYSROOT else "ibus-ui-gtk3"

TEST_ROOT = Path(os.environ.get("LINUXBOARD_E2E_ROOT") or "/tmp/linuxboard_e2e_run")
SHOTS = TEST_ROOT / "screenshots"
STATE_FILE = TEST_ROOT / "state.json"


class Fail(Exception):
    pass


def log(*a):
    print(*a, flush=True)


def check(name: str, cond: bool, detail: str = ""):
    log(("PASS  " if cond else "FAIL  ") + name + ((" — " + detail) if detail else ""))
    if not cond:
        raise Fail(name + ((" — " + detail) if detail else ""))


def wait_for(pred, timeout=8.0, interval=0.08, what="condition"):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = pred()
            if last:
                return last
        except Exception as exc:
            last = exc
        time.sleep(interval)
    raise Fail(f"timeout waiting for {what} (last={last!r})")


def run(cmd, timeout=10, check_rc=False, env=None, text=True):
    p = subprocess.run(cmd, capture_output=True, text=text, timeout=timeout, env=env)
    if check_rc and p.returncode != 0:
        raise Fail(f"command failed {cmd}: {p.stderr[:300]}")
    return p


def main() -> int:
    if os.geteuid() == 0:
        pass
    shutil.rmtree(TEST_ROOT, ignore_errors=True)
    for d in ("config", "data", "cache", "run", "screenshots"):
        (TEST_ROOT / d).mkdir(parents=True, exist_ok=True)
    os.chmod(TEST_ROOT / "run", 0o700)

    env = dict(os.environ)
    env.update({
        "DISPLAY": DISPLAY,
        "XDG_CONFIG_HOME": str(TEST_ROOT / "config"),
        "XDG_DATA_HOME": str(TEST_ROOT / "data"),
        "XDG_CACHE_HOME": str(TEST_ROOT / "cache"),
        "XDG_RUNTIME_DIR": str(TEST_ROOT / "run"),
        "XDG_CURRENT_DESKTOP": "GNOME",
        "GTK_IM_MODULE": "ibus",
        "QT_IM_MODULE": "ibus",
        "XMODIFIERS": "@im=ibus",
        "LINUXBOARD_DEBUG": "1",
        "LINUXBOARD_DEBUG_TEXT": "1",
        "HOME": os.environ.get("HOME", "/opt/data"),
    })
    if SYSROOT:
        env["GTK_PATH"] = f"{SYSROOT}/usr/lib/x86_64-linux-gnu/gtk-4.0"
        env["IBUS_COMPONENT_PATH"] = f"{TEST_ROOT}/data/ibus/component:{SYSROOT}/usr/share/ibus/component"
    else:
        env["IBUS_COMPONENT_PATH"] = f"{TEST_ROOT}/data/ibus/component:/usr/share/ibus/component"
    env.pop("LINUXBOARD_HOME", None)
    os.environ.update({k: env[k] for k in ("DISPLAY", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
                                           "XDG_RUNTIME_DIR", "LINUXBOARD_DEBUG")})

    procs: list[subprocess.Popen] = []

    def spawn(cmd, **kw):
        p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        procs.append(p)
        return p

    try:
        # ---------------------------------------------------------- display
        if not (XVFB and XDOTOOL and XWININFO and XWD):
            raise Fail("Xvfb / xdotool / xwininfo / xwd are required for the E2E test")
        xvfb_log = open(TEST_ROOT / "xvfb.log", "wb")
        procs.append(subprocess.Popen(
            [XVFB, DISPLAY, "-screen", "0", "1280x800x24", "-nolisten", "tcp"]
            + (["-xkbdir", f"{SYSROOT}/usr/share/X11/xkb"] if SYSROOT else []),
            env=env, stdout=xvfb_log, stderr=xvfb_log))
        try:
            wait_for(lambda: run([XDOTOOL, "getmouselocation"], timeout=2).returncode == 0, what="Xvfb")
        except Exception:
            try:
                log("Xvfb log:", (TEST_ROOT / "xvfb.log").read_text(errors="replace")[:800])
            except Exception:
                pass
            raise
        time.sleep(0.4)
        if OPENBOX:
            ob_log = open(TEST_ROOT / "openbox.log", "wb")
            procs.append(subprocess.Popen([OPENBOX, "--sm-disable"], env=env,
                                          stdout=ob_log, stderr=ob_log))
            wait_for(lambda: run([XWININFO, "-root"], timeout=2).stdout.find("_NET_SUPPORTING_WM_CHECK") >= 0
                     or run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], timeout=2).returncode == 0,
                     what="window manager")
            time.sleep(0.5)

        # ------------------------------------------------------------- data
        from linuxboard import config
        from linuxboard.store import PersonalStore
        config.save_settings(config.DEFAULTS)
        st = PersonalStore()
        st.reset_learning(keep_manual=False, keep_blocked=False)
        st.close()

        comp_dir = TEST_ROOT / "data/ibus/component"
        comp_dir.mkdir(parents=True, exist_ok=True)
        comp_src = (ROOT / "ibus/org.freedesktop.IBus.LinuxBoard.xml").read_text()
        comp_src = re.sub(r"<exec>.*?</exec>", f"<exec>{ROOT}/scripts/linuxboard-engine-run</exec>", comp_src)
        (comp_dir / "linuxboard.xml").write_text(comp_src)

        # ------------------------------------------------------------- ibus
        ibus_cmd = [IBUS_DAEMON, "-d", "-r", "--config=disable", "--emoji-extension=disable"]
        if os.path.exists(PANEL):
            ibus_cmd.insert(2, f"--panel={PANEL}")
        run(ibus_cmd, env=env, timeout=10)
        wait_for(lambda: "linuxboard" in run([IBUS, "list-engine"], env=env, timeout=4).stdout, timeout=10, what="ibus engine list")
        run([IBUS, "engine", "linuxboard"], env=env, timeout=8)
        wait_for(lambda: run([IBUS, "engine"], env=env, timeout=3).stdout.strip().endswith("linuxboard"), timeout=8, what="engine activation")
        time.sleep(0.8)

        # ----------------------------------------------------------- client
        client_env = dict(env)
        client_env["LINUXBOARD_E2E_OUT"] = str(STATE_FILE)
        client = subprocess.Popen([sys.executable, str(ROOT / "tests/e2e/gtk_client.py")],
                                  cwd=str(ROOT), env=client_env,
                                  stdout=open(TEST_ROOT / "client.log", "wb"), stderr=subprocess.STDOUT)
        procs.append(client)
        wid = wait_for(lambda: run([XDOTOOL, "search", "--onlyvisible", "--name", "LinuxBoard E2E Client"], timeout=2).stdout.strip().splitlines()[-1] if run([XDOTOOL, "search", "--onlyvisible", "--name", "LinuxBoard E2E Client"], timeout=2).stdout.strip() else None,
                      timeout=10, what="client window")
        time.sleep(1.2)
        act = run([XDOTOOL, "windowactivate", "--sync", wid], timeout=4)
        time.sleep(0.4)
        run([XDOTOOL, "windowfocus", "--sync", wid], timeout=4)
        log(f"client window {wid}; activate rc={act.returncode} err={act.stderr.strip()!r}")

        def state():
            return json.loads(STATE_FILE.read_text())

        def wait_state(pred, timeout=6.0, what="state"):
            def get():
                s = state()
                if pred(s):
                    return s
                return None
            return wait_for(get, timeout=timeout, what=what)

        def click_rel(x, y):
            run([XDOTOOL, "mousemove", "--window", wid, str(x), str(y), "click", "1"], timeout=4)
            time.sleep(0.25)

        def click_field(field_name):
            current_state = wait_state(lambda s: field_name in s.get("field_bounds", {}),
                                       what=f"{field_name} widget bounds")
            field_x, field_y, field_width, field_height = current_state["field_bounds"][field_name]
            click_rel(field_x + field_width // 2, field_y + field_height // 2)
            wait_state(lambda s: s.get("focus_widget") == field_name, what=f"{field_name} field focus")

        def key(k, delay=0.0, pause=0.12):
            run([XDOTOOL, "key", "--delay", str(int(delay)), k], timeout=4)
            time.sleep(pause)

        def keys(seq, delay=70, pause=0.17):
            for k in seq:
                key(k, delay=0, pause=pause)

        def clear_main():
            click_field("main")
            run([XDOTOOL, "key", "--clearmodifiers", "ctrl+a"], timeout=4)
            time.sleep(0.2)
            key("BackSpace", pause=0.35)

        def engine_log():
            p = Path(env["XDG_RUNTIME_DIR"]) / "linuxboard" / "engine.log"
            return p.read_text(errors="replace") if p.exists() else ""

        def engine_window():
            out = run([XWININFO, "-root", "-tree"], timeout=4).stdout
            for line in out.splitlines():
                if '"ibus_engine.py"' in line and "10x10" not in line:
                    m = re.search(r"(0x[0-9a-f]+)\s+\"ibus_engine.py\".*?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", line)
                    if m:
                        wid_s, w, h, x, y = m.groups()
                        if int(w) >= 60:
                            return wid_s, int(w), int(h), int(x), int(y)
            return None

        def panel_mapped():
            info = engine_window()
            if not info:
                return False
            w = run([XWININFO, "-id", info[0]], timeout=2).stdout
            return "IsViewable" in w

        def shot(name: str):
            xwd = SHOTS / f"{name}.xwd"
            run([XWD, "-root", "-silent", "-display", DISPLAY, "-out", str(xwd)], timeout=8)
            png_py = Path("/opt/hermes/.venv/bin/python")
            if png_py.exists():
                run([str(png_py), str(ROOT / "tests/e2e/xwd2png.py"), str(xwd), str(SHOTS / f"{name}.png")], timeout=10)

        click_field("main")
        time.sleep(0.3)
        check("GTK4 IBus client focused", wait_state(lambda s: s.get("active") is True and s.get("focus") == "GtkText", what="client ready"))

        # 1 ----------------------------------------------------- word completion
        keys(["d", "e", "v"])
        s = wait_state(lambda s: s.get("preedit") == "development", what="inline completion")
        check("typing dev shows inline completion 'development'", s["preedit"] == "development")
        panel_id, pw, ph, px, py = wait_for(lambda: engine_window(), timeout=4, what="suggestion bar window")
        win_info = run([XWININFO, "-id", wid], timeout=2).stdout
        m = re.search(r"Absolute upper-left Y:\s*(-?\d+)", win_info)
        wy = int(m.group(1)) if m else 0
        _entry_x, entry_relative_y, _entry_width, entry_height = s["field_bounds"]["main"]
        entry_y = wy + entry_relative_y
        check("suggestion bar is positioned above the entry line", py + ph <= entry_y + entry_height // 2 and 30 <= ph <= 70,
              f"bar y={py} h={ph}, entry y={entry_y}")
        check("suggestion bar visible on screen", panel_mapped(), f"id={panel_id} geom={pw}x{ph}+{px}+{py}")
        shot("01_inline_completion")
        key("space")
        s = wait_state(lambda s: s.get("main") == "development ", what="space accepts completion")
        check("Space accepts completion and inserts normal trailing space", s["main"] == "development " and s["preedit"] == "")
        shot("02_after_space")

        # 2 -------------------------------------------------- next-word prediction
        clear_main()
        check("entry cleared", wait_state(lambda s: s.get("main") == "", what="cleared entry"))
        keys(["shift+i", "space", "w", "o", "u", "l", "d", "space", "l", "i", "k", "e", "space", "t", "o", "space"])
        s = wait_state(lambda s: s.get("main") == "I would like to ", what="sentence typed")
        time.sleep(0.5)
        log_tail = engine_log()
        check("next-word predictions offered after space",
              all(w in log_tail.replace('"', "'") or w in log_tail for w in ("see", "know", "understand")),
              "expected see/know/understand candidates")
        shot("03_next_word_predictions")
        key("space")
        s = wait_state(lambda s: s.get("main") == "I would like to  ", what="plain Space after prediction")
        check("Space never auto-inserts a next-word prediction (only a space is added)", s["main"] == "I would like to  ")
        key("BackSpace")
        s = wait_state(lambda s: s.get("main") == "I would like to ", what="extra space removed")
        check("next-word predictions stay available after removing the extra space", panel_mapped())
        key("Tab")
        s = wait_state(lambda s: s.get("preedit") != "", what="selection mode preedit")
        check("Tab enters suggestion-selection mode", s["preedit"] == "see", f"preedit={s['preedit']!r}")
        key("Down"); key("Down")
        s = wait_state(lambda s: s.get("preedit") == "understand", what="arrow navigation")
        check("arrow keys navigate suggestions", s["preedit"] == "understand")
        shot("04_selection_highlight")
        key("Return")
        s = wait_state(lambda s: s.get("main") == "I would like to understand", what="Enter commits selection")
        check("Enter accepts the highlighted next-word suggestion", s["main"] == "I would like to understand" and s["preedit"] == "")

        # 3 ----------------------------------------------------------- autocorrection
        clear_main()
        keys(["r", "e", "c", "i", "e", "v", "e"])
        s = wait_state(lambda s: s.get("preedit") == "recieve", what="typing misspelling")
        time.sleep(0.4)
        lw = engine_log()
        check("autocorrection candidate 'receive' offered", "receive" in lw and "relieve" in lw)
        shot("05_autocorrection_candidates")
        key("space")
        s = wait_state(lambda s: s.get("main") == "receive ", what="autocorrect on Space")
        check("Space applies confident autocorrection 'receive '", s["main"] == "receive ")
        clear_main()
        key("i", pause=0.15)
        wait_state(lambda s: s.get("preedit") == "i", what="English pronoun composed")
        key("space", pause=0.3)
        s = wait_state(lambda s: s.get("main") == "I ", what="English pronoun capitalised")
        check("English pronoun 'i' is corrected to 'I'", s["main"] == "I ", repr(s["main"]))

        # 4 -------------------------------------------------- mouse click candidate
        clear_main()
        keys(["d", "e", "v"])
        wait_state(lambda s: s.get("preedit") == "development", what="completion for click test")
        panel_id, pw, ph, px, py = wait_for(lambda: engine_window(), timeout=4, what="panel geometry")
        run([XDOTOOL, "mousemove", str(px + 155), str(py + ph // 2)], timeout=3)
        time.sleep(0.15)
        run([XDOTOOL, "click", "1"], timeout=3)
        s = wait_state(lambda s: s.get("main") == "devil ", what="click candidate")
        check("clicking a suggestion commits it (focus is not stolen)", s["main"] == "devil ")
        key("x")
        s = wait_state(lambda s: s.get("preedit") == "x", what="typing after click")
        check("typing continues in the entry after clicking the panel", s["preedit"] == "x" and s["main"] == "devil " and s["focus"] == "GtkText")

        # 5 -------------------------------------------------- password / terminal field
        run([XDOTOOL, "key", "--clearmodifiers", "ctrl+a"], timeout=3); time.sleep(0.15)
        key("BackSpace")
        key("F6", pause=0.4)
        click_field("password")
        keys(["s", "e", "c", "r", "e", "t", "space"])
        s = wait_state(lambda s: len(s.get("password", "")) >= 6, what="password typing")
        time.sleep(0.4)
        st = PersonalStore()
        check("password field: text arrived, no suggestions, nothing learned",
              len(s["password"]) >= 6 and st.word_counts("en", "secret") == (0, 0) and not panel_mapped(),
              f"password={s['password']!r}")
        st.close()
        key("F7", pause=0.4)
        click_field("terminal")
        keys(["l", "s", "space", "minus", "l", "a"])
        s = wait_state(lambda s: s.get("terminal") == "ls -la", what="terminal typing")
        time.sleep(0.3)
        lw = engine_log()
        st = PersonalStore()
        check("terminal-purpose field: normal raw input, no learning",
              s["terminal"] == "ls -la" and st.word_counts("en", "ls") == (0, 0) and not panel_mapped())
        st.close()
        key("F11", pause=0.4)
        wait_state(lambda s: s.get("focus_widget") == "number", what="number field focus")
        keys(["4", "2", "period", "5"], pause=0.2)
        s = state()
        check("number field: no preedit or prediction panel while typing",
              s.get("number") == "42.5" and s.get("preedit") == "" and not panel_mapped(),
              f"number={s.get('number')!r} preedit={s.get('preedit')!r}")
        key("space", pause=0.3)
        s = wait_state(lambda s: s.get("number") == "42.5 ", what="number field space")
        check("number field: Space is left to the application exactly once",
              s.get("number") == "42.5 " and not panel_mapped(), repr(s.get("number")))
        key("F5", pause=0.4)
        click_field("main")

        # 6 -------------------------------------------------- global shortcuts + private mode
        def settings():
            return config.load_settings()
        s0 = settings()
        if s0["private_mode"]:
            run([XDOTOOL, "key", "ctrl+alt+p"], timeout=3); time.sleep(0.5)
        clear_main()
        run([XDOTOOL, "key", "ctrl+alt+p"], timeout=3)
        wait_for(lambda: settings()["private_mode"] is True, what="private shortcut")
        check("global shortcut toggles private typing mode", True)
        clear_main()
        keys(["s", "e", "l", "f", "t", "e", "s", "t", "space"])
        s = wait_state(lambda s: s.get("main") == "selftest ", what="private typing")
        time.sleep(0.3)
        st = PersonalStore()
        c_priv = st.word_counts("en", "selftest"); st.close()
        check("private mode predicts but learns nothing", c_priv == (0, 0), str(c_priv))
        run([XDOTOOL, "key", "ctrl+alt+p"], timeout=3)
        wait_for(lambda: settings()["private_mode"] is False, what="private shortcut off")
        clear_main()
        keys(["s", "e", "l", "f", "t", "e", "s", "t", "space"])
        wait_state(lambda s: s.get("main") == "selftest ", what="normal typing")
        time.sleep(0.3)
        st = PersonalStore()
        c_norm = st.word_counts("en", "selftest"); st.close()
        check("leaving private mode resumes learning", c_norm == (0, 1), str(c_norm))

        run([XDOTOOL, "key", "ctrl+alt+g"], timeout=3)
        wait_for(lambda: settings()["enabled"] is False, what="toggle shortcut off")
        clear_main()
        keys(["h", "i"], pause=0.2)
        s = wait_state(lambda s: s.get("main") == "hi", what="disabled passthrough")
        check("global shortcut disables assistant; keys pass through untouched", s["main"] == "hi" and s["preedit"] == "" and not panel_mapped())
        shot("06_disabled_passthrough")
        run([XDOTOOL, "key", "ctrl+alt+g"], timeout=3)
        wait_for(lambda: settings()["enabled"] is True, what="toggle shortcut on")
        key("space", pause=0.3); keys(["d", "e", "v"])
        s = wait_state(lambda s: s.get("preedit") == "development", what="re-enabled completion")
        check("assistant re-enables instantly without restarting the application", s["preedit"] == "development")

        # 7 ------------------------------------------------------- app exclusion list
        clear_main()
        config.update_settings(lambda s: s["exclusions"]["apps"].append("org.linuxboard.e2eclient")
                               if "org.linuxboard.e2eclient" not in s["exclusions"]["apps"] else None)
        key("F6", pause=0.3); key("F5", pause=0.4); click_field("main")
        key("End", pause=0.2)
        keys(["a", "b", "c"], pause=0.22)
        s = wait_state(lambda s: s.get("main", "").endswith("abc"), what="excluded app typing")
        check("per-application exclusion (GTK app id) turns assistance off", s["main"].endswith("abc") and s["preedit"] == "" and not panel_mapped(), s["main"])
        config.update_settings(lambda s: s["exclusions"].__setitem__(
            "apps", [a for a in s["exclusions"]["apps"] if a != "org.linuxboard.e2eclient"]))
        key("F6", pause=0.3); key("F5", pause=0.4); click_field("main")
        key("End", pause=0.2); key("space", pause=0.35); keys(["d", "e", "v"])
        s = wait_state(lambda s: s.get("preedit") == "development", what="assistance restored")
        check("removing the exclusion restores assistance immediately", s["preedit"] == "development")

        # 8 ---------------------------------------------------------- Escape / Tab basics
        clear_main()
        keys(["h", "e", "l", "l", "o"])
        s = wait_state(lambda s: s.get("preedit") == "hello", what="plain typing")
        key("Escape")
        s = wait_state(lambda s: s.get("main") == "hello", what="Escape commits raw text")
        check("Escape outside selection mode leaves the typed word untouched and passes Escape through", s["main"] == "hello" and s["preedit"] == "")

        # 8b ------------------------------------------ live settings + privacy transitions
        key("F9", pause=0.35)
        wait_state(lambda s: s.get("password") == "", what="password field cleared for privacy transition")
        clear_main()
        keys(["l", "a", "n", "g"])
        wait_state(lambda s: s.get("preedit") == "language", what="composition before settings change")
        first_id, first_w, first_h, _x, _y = wait_for(lambda: engine_window(), timeout=4, what="initial panel geometry")
        config.update_settings(lambda st: st["panel"].__setitem__("size", "compact"))
        small = wait_for(lambda: (lambda g: g if g and g[1] < first_w else None)(engine_window()),
                         timeout=5, what="panel size hot-reload")
        check("panel.size hot-reloads while composing", small[1] < first_w, f"{first_w} -> {small[1]}")
        config.update_settings(lambda st: st["panel"].__setitem__("mode", "native"))
        wait_for(lambda: engine_window() is None, timeout=5, what="custom panel closed in native mode")
        time.sleep(0.3)
        s = state()
        check("switching panel mode to native closes the overlay and keeps the composition in the app",
              s.get("preedit") == "language", repr(s.get("preedit")))
        config.update_settings(lambda st: (st["panel"].__setitem__("mode", "auto"),
                                           st["panel"].__setitem__("size", "normal")))
        wait_for(panel_mapped, timeout=5, what="custom panel recreated")
        s = wait_state(lambda s: s.get("preedit") == "language", what="composition after panel mode restore")
        check("returning to auto recreates the overlay with the live composition", s["preedit"] == "language")

        # active composition followed by a transition into a password field must
        # be discarded, never committed there or learned
        key("F6", pause=0.45)
        click_field("password")
        keys(["s", "e", "c", "r", "e", "t", "space"])
        s = wait_state(lambda s: s.get("password") == "secret ", what="password typing after composition")
        time.sleep(0.3)
        st = PersonalStore()
        check("moving from active composition into password discards the preedit and never leaks it",
              s.get("main") == "" and s.get("password") == "secret " and s.get("preedit") == ""
              and not panel_mapped() and st.word_counts("en", "secret") == (0, 0)
              and st.word_counts("en", "lang") == (0, 0),
              f"main={s.get('main')!r} password={s.get('password')!r} lang={st.word_counts('en','lang')}")
        st.close()
        # direct mouse click from an active composition into the password field
        key("F9", pause=0.35)  # client clears all fields
        click_field("main")
        keys(["c", "o", "m", "p"])
        wait_state(lambda s: s.get("preedit") == "company", what="composition before direct password click")
        click_field("password")
        wait_state(lambda s: s.get("focus_widget") == "password", what="password focus via click")
        time.sleep(0.35)
        s = state()
        check("direct click into password discards composition without leaking or committing it",
              s.get("password") == "" and s.get("preedit") == "" and s.get("main") == "",
              f"main={s.get('main')!r} password={s.get('password')!r} preedit={s.get('preedit')!r}")
        key("F9", pause=0.35)
        click_field("main")
        keys(["k", "e", "y", "b"])
        wait_state(lambda s: s.get("preedit") == "keyboard", what="composition before disable")
        run([XDOTOOL, "key", "ctrl+alt+g"], timeout=3)
        wait_for(lambda: settings()["enabled"] is False, what="disable while composing")
        s = wait_state(lambda s: s.get("main") == "keyb" and s.get("preedit") == "", what="disabled commits raw")
        check("disabling the assistant mid-composition commits plain text and hides the panel",
              s["main"] == "keyb" and not panel_mapped())
        run([XDOTOOL, "key", "ctrl+alt+g"], timeout=3)
        wait_for(lambda: settings()["enabled"] is True, what="re-enable after mid-composition disable")
        clear_main()

        # 8c --------------------------------- in-place editing of a committed word
        config.update_settings(lambda st: (st.__setitem__("languages", ["fr"]),
                                           st.__setitem__("primary_language", "fr")))
        time.sleep(0.35)
        clear_main()
        keys(["l", "apostrophe", "e", "c", "o", "l", "e"], pause=0.1)
        wait_state(lambda s: s.get("preedit") == "l'ecole", what="French elision composed")
        key("space", pause=0.35)
        s = wait_state(lambda s: s.get("main") == "l'école ", what="French elision accent correction")
        check("French elision gets accent correction on Space", s["main"] == "l'école ", repr(s["main"]))
        clear_main()
        keys(["j", "e", "space"], pause=0.12)
        wait_state(lambda s: s.get("main") == "je ", what="French context word")
        keys(["m", "a", "n", "g", "e"], pause=0.1)
        wait_state(lambda s: s.get("preedit") == "mange", what="valid French word composed")
        key("space", pause=0.35)
        s = wait_state(lambda s: s.get("main") == "je mange ", what="valid French word kept")
        check("valid French word 'mange' is not silently accent-corrected", s["main"] == "je mange ",
              repr(s["main"]))
        clear_main()
        keys(["m", "a", "m", "a", "n"], pause=0.12)
        wait_state(lambda s: s.get("main") == "" and s.get("preedit") == "maman",
                   what="French word composed before committing raw")
        key("Escape", pause=0.35)
        s = wait_state(lambda s: s.get("main") == "maman" and s.get("preedit") == "",
                       what="raw committed word ready for editing")
        key("BackSpace", pause=0.25)
        wait_state(lambda s: s.get("main") == "mama", what="first backspace into committed word")
        key("BackSpace", pause=0.3)
        s = wait_state(lambda s: s.get("main") == "mam", what="second backspace to mam")
        check("backspacing into a committed word offers in-place suggestions",
              s.get("main") == "mam" and s.get("preedit") == "" and panel_mapped(),
              f"main={s.get('main')!r} preedit={s.get('preedit')!r}")
        key("space", pause=0.45)
        s = wait_state(lambda s: s.get("main") == "maman ", what="Space accepts in-place completion")
        check("Space replaces the edited committed word with its completion once",
              s.get("main") == "maman " and s.get("preedit") == "", repr(s.get("main")))
        config.update_settings(lambda st: (st.__setitem__("languages", ["en"]),
                                           st.__setitem__("primary_language", "en")))
        time.sleep(0.35)
        clear_main()

        # 9 ---------------------------------------------------------- rapid typing stress
        # High-speed synthetic key input: reset(30ms) callbacks from GTK interleave
        # with the next press; the final text must contain every character once.
        clear_main()
        fast_text = "the quick brown fox jumps over the lazy dog "
        fast_keys = []
        for ch in fast_text:
            fast_keys.append("space" if ch == " " else ch)
        run([XDOTOOL, "key", "--delay", os.environ.get("LINUXBOARD_E2E_KEY_DELAY", "2")] + fast_keys, timeout=15)
        s = wait_state(lambda s: s.get("main") == fast_text and s.get("preedit") == "",
                       timeout=12, what="rapid typing result")
        check("rapid typing loses/duplicates nothing",
              s["main"] == fast_text and s["preedit"] == "", f"main={s['main']!r} preedit={s['preedit']!r}")

        log("\nAll end-to-end checks passed. Real screenshots are in", SHOTS)
        return 0
    except Fail as exc:
        log("\nE2E FAILURE:", exc)
        try:
            lp = Path(env["XDG_RUNTIME_DIR"]) / "linuxboard" / "engine.log"
            if lp.exists():
                log("--- engine log tail ---")
                log("\n".join(lp.read_text(errors="replace").splitlines()[-25:]))
        except Exception:
            pass
        try:
            cl = TEST_ROOT / "client.log"
            if cl.exists():
                log("--- client log tail ---")
                log("\n".join(cl.read_text(errors="replace").splitlines()[-12:]))
        except Exception:
            pass
        return 1
    finally:
        try:
            run([IBUS, "exit"], env=env, timeout=4)
        except Exception:
            pass
        for p in reversed(procs):
            try:
                p.terminate()
            except Exception:
                pass
        deadline = time.time() + 3
        for p in procs:
            try:
                p.wait(timeout=max(0.1, deadline - time.time()))
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


if __name__ == "__main__":
    sys.exit(main())

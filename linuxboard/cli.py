from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, config, paths
from .autostart import autostart_apply as _autostart_apply


def _fmt_time(ts: int) -> str:
    if not ts:
        return "never"
    delta = max(0, int(time.time()) - int(ts))
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{delta // 60} min ago"
    if delta < 86400:
        return f"{delta // 3600} h ago"
    if delta < 86400 * 30:
        return f"{delta // 86400} d ago"
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def autostart_apply(enabled: bool) -> Path:
    return _autostart_apply(enabled)


def set_enabled(value: bool) -> dict:
    return config.update_settings(lambda s: s.__setitem__("enabled", bool(value)))


def toggle_enabled() -> dict:
    return config.update_settings(lambda s: s.__setitem__("enabled", not bool(s.get("enabled", True))))


def set_private(value: bool) -> dict:
    return config.update_settings(lambda s: s.__setitem__("private_mode", bool(value)))


def toggle_private() -> dict:
    return config.update_settings(lambda s: s.__setitem__("private_mode", not bool(s.get("private_mode", False))))


def cmd_status(args) -> int:
    s = config.load_settings()
    from .store import PersonalStore
    st = PersonalStore()
    try:
        summary = st.summary()
    except Exception:
        summary = {}
    finally:
        st.close()
    info = {
        "enabled": s["enabled"],
        "private_mode": s["private_mode"],
        "languages": s["languages"],
        "primary_language": s["primary_language"],
        "engine": "linuxboard" if _ibus_engine() == "linuxboard" else "not selected",
        "settings_file": str(paths.settings_path()),
        "data_file": str(paths.db_path()),
        "learned": {k: summary.get(k) for k in ("words", "ngrams", "typing_events", "import_events",
                                                  "manual_words", "blocked_words")},
    }
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    state = "on" if info["enabled"] else "off"
    print(f"Assistant: {state}{' (private mode)' if info['private_mode'] else ''}")
    print(f"Languages: {', '.join(info['languages'])}  (primary: {info['primary_language']})")
    print(f"IBus engine: {info['engine']}")
    l = info["learned"]
    print(f"Learned: {l['words']} words, {l['ngrams']} phrases, {l['typing_events']} typing events, "
          f"{l['import_events']} imported batches, {l['manual_words']} manual words, "
          f"{l['blocked_words']} blocked words")
    return 0


def _ibus_engine() -> str:
    exe = shutil.which("ibus")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "engine"], capture_output=True, text=True, timeout=2)
        lines = [x.strip() for x in out.stdout.splitlines() if x.strip() and "machine-id" not in x]
        return lines[-1] if lines else None
    except Exception:
        return None


def cmd_enable(args) -> int:
    set_enabled(True); print("Assistant enabled"); return 0


def cmd_disable(args) -> int:
    set_enabled(False); print("Assistant disabled"); return 0


def cmd_toggle(args) -> int:
    s = toggle_enabled()
    print("Assistant enabled" if s["enabled"] else "Assistant disabled")
    return 0


def cmd_private(args) -> int:
    if args.state == "toggle":
        s = toggle_private()
    else:
        s = set_private(args.state == "on")
    print("Private mode on (predictions stay on, nothing is learned)" if s["private_mode"]
          else "Private mode off")
    return 0


def _parse_duration(text: str) -> float:
    text = text.strip().lower()
    units = {"s": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "hr": 3600, "d": 86400}
    for suf in sorted(units, key=len, reverse=True):
        if text.endswith(suf):
            num = text[:-len(suf)].strip()
            if not num:
                break
            return float(num) * units[suf]
    return float(text)


def cmd_forget(args) -> int:
    from .store import PersonalStore
    try:
        seconds = _parse_duration(args.period) if not args.custom else _parse_duration(args.custom)
    except ValueError:
        print(f"Invalid duration: {args.custom or args.period!r}", file=sys.stderr)
        return 2
    if args.minutes is not None:
        seconds = float(args.minutes) * 60
    if not (seconds > 0 and seconds < 1e10):
        print("Duration must be positive", file=sys.stderr)
        return 2
    st = PersonalStore()
    try:
        res = st.forget_recent(seconds=seconds)
    finally:
        st.close()
    label = _duration_label(seconds)
    print(f"Forgot learning from the last {label}: removed {res.get('events', 0)} events; "
          f"restored {res.get('words', 0)} words, {res.get('ngrams', 0)} phrases, "
          f"{res.get('associations', 0)} associations, {res.get('corrections', 0)} correction adjustments; "
          f"{res.get('datasets', 0)} recent dataset(s) rolled back")
    return 0


def _duration_label(seconds: float) -> str:
    if seconds % 3600 == 0:
        return f"{int(seconds // 3600)} h"
    if seconds % 60 == 0:
        return f"{int(seconds // 60)} min"
    return f"{seconds:g} s"


def cmd_import(args) -> int:
    from .importer import import_text_file
    from .store import PersonalStore
    path = Path(args.file).expanduser()
    if not path.exists():
        print(f"File not found: {path}", file=sys.stderr)
        return 2
    lang = config.normalize_lang_code(args.lang)
    if not lang:
        print(f"Invalid language code: {args.lang!r}", file=sys.stderr)
        return 2
    args.lang = lang
    st = PersonalStore()
    last = {"t": time.time()}

    def progress(d: dict):
        now = time.time()
        total = max(1, int(d.get("total", 0)))
        done = int(d.get("bytes", 0))
        if now - last["t"] >= 0.5 or d.get("stage") == "done":
            pct = 100.0 if not total else min(100.0, done * 100.0 / total)
            print(f"\rImporting: {pct:5.1f}%  {int(d.get('tokens', 0)):,} tokens  "
                  f"batch {int(d.get('batch', 0))}", end="", flush=True, file=sys.stderr)
            last["t"] = now

    try:
        res = import_text_file(path, args.lang, st, progress=None if args.quiet else progress,
                               dataset_name=args.name)
        config.update_settings(lambda cfg: (
            cfg.__setitem__("languages", cfg["languages"] if args.lang in cfg["languages"]
                            else cfg["languages"] + [args.lang]),
            cfg.setdefault("primary_language", args.lang)))
    finally:
        st.close()
    print(f"\nImported {path.name} ({args.lang}) as “{res.get('name', path.name)}”: "
          f"{int(res.get('tokens', 0)):,} tokens, {res.get('batches', 0)} batches, "
          f"{res.get('seconds', 0)} s, {res.get('tokens_per_second', 0):,} tokens/s, "
          f"{res.get('bytes', 0) / 1e6:.1f} MB",
          file=sys.stderr if not args.quiet else sys.stdout)
    return 0


def cmd_datasets(args) -> int:
    from .store import PersonalStore
    st = PersonalStore()
    try:
        action = getattr(args, "action", None) or "list"
        ds = st.list_datasets()
        if action == "list":
            if not ds:
                print("No imported datasets")
            for d in ds:
                print(f"#{d['id']}  {d['name']}  [{d['lang']}]  {d.get('tokens', 0):,} tokens  "
                      f"{d.get('bytes', 0) / 1e6:.1f} MB  {time.strftime('%Y-%m-%d %H:%M', time.localtime(d['imported_at']))}")
            return 0
        if action == "remove":
            res = st.remove_dataset(int(args.id))
            print(f"Removed dataset #{args.id}: rolled back {res.get('events', 0)} learning events")
            return 0
    finally:
        st.close()
    return 0


def cmd_word(args) -> int:
    from .store import PersonalStore
    st = PersonalStore()
    try:
        lang = args.lang
        w = args.word.strip()
        if args.action == "add":
            st.add_manual_word(lang, w)
            print(f"Added {w!r} to the {lang} personal dictionary")
        elif args.action == "remove":
            st.remove_manual_word(lang, w)
            print(f"Removed {w!r} from the {lang} personal dictionary")
        elif args.action == "block":
            st.block_word(lang, w)
            print(f"Blocked {w!r} ({lang}) from predictions and learning")
        elif args.action == "unblock":
            st.unblock_word(lang, w)
            print(f"Unblocked {w!r} ({lang})")
        elif args.action == "reset":
            ok = st.reset_word_statistics(lang, w)
            print(f"Reset learned statistics for {w!r}" if ok else f"No learned statistics for {w!r}")
        elif args.action == "delete":
            res = st.delete_words(lang, [w], block=args.block)
            print(f"Deleted {w!r}: {res}")
    finally:
        st.close()
    return 0


def cmd_search(args) -> int:
    from .store import PersonalStore
    st = PersonalStore()
    try:
        rows = st.search_vocabulary(args.query, lang=args.lang, sort=args.sort, limit=args.limit)
        for r in rows:
            flags = []
            if r.get("manual"):
                flags.append("manual")
            if r.get("blocked"):
                flags.append("blocked")
            print(f"{r['word']}\t{r['lang']}\ttotal {r.get('total', 0)} "
                  f"(typing {r.get('learn_count', 0)}, imported {r.get('import_count', 0)})\t"
                  f"last {_fmt_time(r.get('last_used', 0))}" + ("\t" + ",".join(flags) if flags else ""))
    finally:
        st.close()
    return 0


def cmd_language(args) -> int:
    from .store import PersonalStore
    st = PersonalStore()
    action = getattr(args, "action", None) or "list"
    try:
        if action == "list":
            s = config.load_settings()
            active = set(s.get("languages", []))
            rows = st.list_languages()
            if not rows:
                print("No languages registered. Add one with: linuxboard language add CODE --name NAME")
            for r in rows:
                prof = r.get("profile", {})
                summ = r.get("summary", {})
                flags = []
                if r["lang"] in active:
                    flags.append("active" + (" primary" if s.get("primary_language") == r["lang"] else ""))
                print(f"{r['lang']}\t{r.get('name') or '-'}\tmode={prof.get('mode', 'word')}\t"
                      f"words={summ.get('words', 0)}\tdatasets={r.get('datasets', 0)}\t"
                      f"{','.join(flags) or 'inactive'}")
            return 0
        code = config.normalize_lang_code(getattr(args, "code", ""))
        if not code:
            print("Invalid language code. Use a BCP-47-like tag such as zh, ar, pt-BR.", file=sys.stderr)
            return 2
        if action == "add":
            cont = -1 if getattr(args, "mode", "auto") == "auto" else (1 if args.mode == "continuous" else 0)
            st.ensure_language(code, name=getattr(args, "name", "") or "",
                               script=getattr(args, "script", "") or "",
                               direction=getattr(args, "direction", "auto") or "auto",
                               continuous=cont)
            config.update_settings(lambda cfg: (
                cfg.__setitem__("languages", cfg["languages"] if code in cfg["languages"]
                                else cfg["languages"] + [code]),
                cfg.__setitem__("primary_language", cfg.get("primary_language") or code)))
            print(f"Language {code} is ready. Import a .txt dataset with: linuxboard import FILE.txt --lang {code}")
            return 0
        if action == "set":
            st.update_language(code, name=getattr(args, "name", None),
                               script=getattr(args, "script", None),
                               direction=getattr(args, "direction", None),
                               continuous=(None if getattr(args, "mode", "auto") == "auto"
                                           else (1 if args.mode == "continuous" else 0)))
            if getattr(args, "enable", False) or getattr(args, "disable", False):
                def mut(cfg):
                    langs = list(cfg.get("languages", []))
                    if args.enable and code not in langs:
                        langs.append(code)
                    if args.disable and code in langs and len(langs) > 1:
                        langs.remove(code)
                    if args.primary and code in langs:
                        langs = [code] + [l for l in langs if l != code]
                    cfg["languages"] = langs
                    if args.primary and code in langs:
                        cfg["primary_language"] = code
                    elif cfg.get("primary_language") not in langs:
                        cfg["primary_language"] = langs[0]
                config.update_settings(mut)
            print(f"Updated language {code}")
            return 0
        if action == "remove":
            if getattr(args, "purge", False):
                res = st.delete_language(code)
                print(f"Deleted all learned data for {code}: {res}")
            def mut(cfg):
                langs = [l for l in cfg.get("languages", []) if l != code]
                if not langs:
                    langs = ["en"]
                cfg["languages"] = langs
                if cfg.get("primary_language") not in langs:
                    cfg["primary_language"] = langs[0]
            config.update_settings(mut)
            print(f"Removed {code} from active languages" + (" and deleted its data" if getattr(args, "purge", False) else "; learned data was preserved"))
            return 0
    finally:
        st.close()
    return 0


def cmd_export_model(args) -> int:
    from .store import PersonalStore
    st = PersonalStore()
    try:
        st.export_to(args.path)
        print(f"Personal model exported to {args.path} ({os.path.getsize(args.path) / 1024:.0f} KB)")
    finally:
        st.close()
    return 0


def cmd_import_model(args) -> int:
    from .store import PersonalStore
    st = PersonalStore()
    try:
        res = st.import_from(args.path)
        print(f"Personal model imported from {args.path}: {res}")
    finally:
        st.close()
    return 0


def cmd_reset(args) -> int:
    from .store import PersonalStore
    st = PersonalStore()
    try:
        st.reset_learning(keep_manual=not args.drop_manual, keep_blocked=not args.drop_blocked)
        print("All learned statistics were reset" + (" (manual words kept)" if not args.drop_manual else ""))
    finally:
        st.close()
    return 0


def cmd_autostart(args) -> int:
    p = autostart_apply(not args.off)
    config.update_settings(lambda s: s.__setitem__("start_at_login", not args.off))
    print(("Autostart enabled: " if not args.off else "Autostart disabled: ") + str(p))
    return 0


def cmd_settings(args) -> int:
    s = config.load_settings()
    print(json.dumps(s, ensure_ascii=False, indent=2))
    return 0


def cmd_set(args) -> int:
    def mut(s):
        config.set_dotted(s, args.key, _coerce(args.value))
    s = config.update_settings(mut)
    print(f"{args.key} = {config.get_dotted(s, args.key)}")
    return 0


def _coerce(v: str):
    low = v.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def cmd_gui(args) -> int:
    from .gui import main as gui_main
    argv = ["--page", args.page] if getattr(args, "page", None) else []
    return gui_main(argv)


def cmd_tray(args) -> int:
    from .tray import main as tray_main
    return tray_main([])


def cmd_update(args) -> int:
    from . import update
    if args.action == "check":
        try:
            info = update.check_for_update(feed_url=getattr(args, "feed_url", None))
        except update.UpdateError as exc:
            if os.environ.get("LINUXBOARD_DEBUG"):
                raise
            print(f"Update check failed: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(f"Installed: {info['current']}")
            print(f"Latest stable release: {info['latest']}")
            print("Update available" if info["update_available"] else "LinuxBoard is up to date")
            if info.get("release_url"):
                print(f"Release: {info['release_url']}")
        return 0
    if args.action == "install":
        verbose = not getattr(args, "json", False)

        def progress(phase, fraction, message):
            if verbose and phase != "done":
                print(f"[{int(fraction * 100):3d}%] {message}", file=sys.stderr)

        try:
            res = update.update_from_feed(feed_url=getattr(args, "feed_url", None),
                                          force=bool(getattr(args, "force", False)),
                                          root=getattr(args, "root", None),
                                          progress=progress,
                                          restart=not bool(getattr(args, "no_restart", False)))
        except update.UpdateError as exc:
            if os.environ.get("LINUXBOARD_DEBUG"):
                raise
            print(f"Update failed: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif res.get("up_to_date"):
            print(f"LinuxBoard {res['installed']} is up to date")
        else:
            print(f"LinuxBoard updated from {res['previous']} to {res['installed']} and validated")
        return 0
    print("Unknown update action", file=sys.stderr)
    return 2


def cmd_doctor(args) -> int:
    s = config.load_settings()
    print("LinuxBoard health check")
    print(f"  version: {__version__}")
    print(f"  settings: {paths.settings_path()} ({'OK' if paths.settings_path().exists() else 'defaults'})")
    print(f"  personal data: {paths.db_path()} ({'OK' if paths.db_path().exists() else 'not created yet'})")
    model_paths = {}
    for d in (paths.base_model_dir(), Path(__file__).resolve().parent / "data"):
        try:
            for p in sorted(d.glob("base_*.db")):
                model_paths.setdefault(p.name, p)
        except Exception:
            pass
    print(f"  base models: {paths.base_model_dir()} -> " + (", ".join(
        f"{name} ({p.stat().st_size / 1e6:.1f} MB)" for name, p in sorted(model_paths.items())) or "none"))
    print(f"  IBus engine selected: {_ibus_engine() or 'none'}")
    print(f"  enabled={s['enabled']} private={s['private_mode']} languages={s['languages']}")
    print(f"  autostart file: {paths.autostart_path()} ({'present' if paths.autostart_path().exists() else 'absent'})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="linuxboard", description="LinuxBoard typing assistant")
    sub = p.add_subparsers(dest="command", required=True)
    sp = sub.add_parser("status", help="show state and learned statistics"); sp.add_argument("--json", action="store_true"); sp.set_defaults(func=cmd_status)
    sp = sub.add_parser("enable", help="enable assistance"); sp.set_defaults(func=cmd_enable)
    sp = sub.add_parser("disable", help="disable assistance"); sp.set_defaults(func=cmd_disable)
    sp = sub.add_parser("toggle", help="toggle assistance"); sp.set_defaults(func=cmd_toggle)
    sp = sub.add_parser("private", help="private typing mode"); sp.add_argument("state", choices=["on", "off", "toggle"], default="toggle", nargs="?"); sp.set_defaults(func=cmd_private)
    sp = sub.add_parser("forget", help="undo learning from a recent time window")
    sp.add_argument("period", nargs="?", default="15m", help="e.g. 5m, 15m, 30m, 60m, 2h (default 15m)")
    sp.add_argument("--custom", help="custom duration, e.g. 7m or 90s")
    sp.add_argument("--minutes", type=float, help="custom duration in minutes")
    sp.set_defaults(func=cmd_forget)
    sp = sub.add_parser("import", help="import a .txt training file for any language"); sp.add_argument("file"); sp.add_argument("--lang", default="en", help="language code, e.g. en, fr, ar, zh, th, sw"); sp.add_argument("--name"); sp.add_argument("--quiet", action="store_true"); sp.set_defaults(func=cmd_import)
    sp = sub.add_parser("datasets", help="manage imported datasets"); dsub = sp.add_subparsers(dest="action")
    dsub.add_parser("list"); rm = dsub.add_parser("remove"); rm.add_argument("id", type=int); sp.set_defaults(func=cmd_datasets)
    sp = sub.add_parser("word", help="personal dictionary / learned vocabulary"); sp.add_argument("action", choices=["add", "remove", "block", "unblock", "reset", "delete"]); sp.add_argument("word"); sp.add_argument("--lang", default="en"); sp.add_argument("--block", action="store_true"); sp.set_defaults(func=cmd_word)
    sp = sub.add_parser("search", help="search learned vocabulary"); sp.add_argument("query", nargs="?", default=""); sp.add_argument("--lang", default=""); sp.add_argument("--sort", choices=["recent", "freq", "alpha", "learned"], default="recent"); sp.add_argument("--limit", type=int, default=50); sp.set_defaults(func=cmd_search)
    lp = sub.add_parser("language", help="create, configure, switch and remove languages")
    lsub = lp.add_subparsers(dest="action")
    lsub.add_parser("list"); la = lsub.add_parser("add"); la.add_argument("code"); la.add_argument("--name", default=""); la.add_argument("--script", default=""); la.add_argument("--direction", choices=["auto", "ltr", "rtl"], default="auto"); la.add_argument("--mode", choices=["auto", "word", "continuous"], default="auto")
    ls = lsub.add_parser("set"); ls.add_argument("code"); ls.add_argument("--name"); ls.add_argument("--script"); ls.add_argument("--direction", choices=["auto", "ltr", "rtl"]); ls.add_argument("--mode", choices=["auto", "word", "continuous"], default="auto"); ls.add_argument("--enable", action="store_true"); ls.add_argument("--disable", action="store_true"); ls.add_argument("--primary", action="store_true")
    lr = lsub.add_parser("remove"); lr.add_argument("code"); lr.add_argument("--purge", action="store_true")
    lp.set_defaults(func=cmd_language)
    sp = sub.add_parser("export-model", help="export the personal language model"); sp.add_argument("path"); sp.set_defaults(func=cmd_export_model)
    sp = sub.add_parser("import-model", help="import a personal language model"); sp.add_argument("path"); sp.set_defaults(func=cmd_import_model)
    sp = sub.add_parser("reset", help="reset all learned statistics"); sp.add_argument("--drop-manual", action="store_true"); sp.add_argument("--drop-blocked", action="store_true"); sp.set_defaults(func=cmd_reset)
    sp = sub.add_parser("autostart", help="enable/disable start at login"); sp.add_argument("--off", action="store_true"); sp.set_defaults(func=cmd_autostart)
    sp = sub.add_parser("settings", help="dump settings JSON"); sp.set_defaults(func=cmd_settings)
    sp = sub.add_parser("set", help="change one setting, e.g. linuxboard set autocorrect false"); sp.add_argument("key"); sp.add_argument("value"); sp.set_defaults(func=cmd_set)
    sp = sub.add_parser("gui", help="open the configuration application"); sp.add_argument("--page", help="open a specific page (assistant, suggestions, appearance, learning, dictionary, vocabulary, training, applications, shortcuts, advanced)"); sp.set_defaults(func=cmd_gui)
    sp = sub.add_parser("tray", help="run the system tray indicator"); sp.set_defaults(func=cmd_tray)
    sp = sub.add_parser("update", help="check for or install LinuxBoard updates from GitHub")
    usub = sp.add_subparsers(dest="action", required=True)
    uc = usub.add_parser("check", help="check the latest stable release")
    uc.add_argument("--json", action="store_true")
    uc.add_argument("--feed-url", help=argparse.SUPPRESS)
    uc.set_defaults(func=cmd_update)
    ui = usub.add_parser("install", help="download, verify, install and validate the update")
    ui.add_argument("--force", action="store_true", help="reinstall the latest stable release")
    ui.add_argument("--json", action="store_true")
    ui.add_argument("--feed-url", help=argparse.SUPPRESS)
    ui.add_argument("--root", help=argparse.SUPPRESS)
    ui.add_argument("--no-restart", action="store_true", help=argparse.SUPPRESS)
    ui.set_defaults(func=cmd_update)
    sp = sub.add_parser("doctor", help="diagnostics"); sp.set_defaults(func=cmd_doctor)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        if os.environ.get("LINUXBOARD_DEBUG"):
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

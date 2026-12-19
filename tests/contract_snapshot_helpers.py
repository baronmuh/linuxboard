from __future__ import annotations

import importlib
import inspect
import os
import tempfile
from pathlib import Path


def runtime_api() -> dict:
    names = ("paths", "hotkeys", "tokenizer", "config", "store", "base", "prediction",
             "engine", "importer", "dataset_prompt", "cli", "apps")
    out = {}
    for name in names:
        mod = importlib.import_module(f"linuxboard.{name}")
        api = {}
        exported = set(getattr(mod, "__all__", ()))
        for attr, obj in sorted(vars(mod).items()):
            if attr.startswith("_"):
                continue
            if getattr(obj, "__module__", "") != mod.__name__ and attr not in exported:
                continue
            if getattr(obj, "__module__", "") != mod.__name__ and not getattr(obj, "__module__", "").startswith("linuxboard"):
                continue
            if inspect.isfunction(obj):
                api[attr] = {"kind": "function", "signature": str(inspect.signature(obj))}
            elif inspect.isclass(obj):
                methods = {}
                for mname in sorted(dir(obj)):
                    if mname.startswith("_") and mname != "__init__":
                        continue
                    member = getattr(obj, mname)
                    if callable(member) and getattr(member, "__module__", "").startswith("linuxboard"):
                        try:
                            methods[mname] = str(inspect.signature(member))
                        except (TypeError, ValueError):
                            methods[mname] = "?"
                api[attr] = {"kind": "class", "methods": methods}
        out[name] = api
    return out


def parser_snapshot(parser, depth=0):
    out = {"prog": parser.prog, "description": parser.description, "options": [], "subcommands": {}}
    for action in parser._actions:
        if action.__class__.__name__ == "SubParsersAction":
            for name, sub in sorted(action.choices.items()):
                out["subcommands"][name] = parser_snapshot(sub, depth + 1)
        else:
            out["options"].append({
                "option_strings": list(action.option_strings),
                "dest": action.dest,
                "default": action.default if isinstance(action.default, (str, int, float, bool, type(None))) else repr(action.default),
                "choices": list(action.choices) if action.choices is not None else None,
                "nargs": action.nargs,
                "required": bool(getattr(action, "required", False)),
                "help": action.help,
            })
    return out


def tokenizer_golden() -> dict:
    from linuxboard import tokenizer as t
    samples = [
        "L'école d'aujourd'hui — « déjà vu » !",
        "مرحبا بالعالم؟ كيف حالك؟",
        "हिन्दी में लिखना सीख रहा हूँ।",
        "你好世界！Hello 世界。",
        "ภาษาไทยไม่มีช่องว่าง",
        "İstanbul'da güzel bir gün.",
        "line1\nline2 123 abc-def",
        "e\u0301tude",
        "👨‍👩‍👧‍👦 family",
    ]
    out = {}
    for s in samples:
        out[s] = {
            "graphemes": t.graphemes(s),
            "word": list(t.tokenize(s, "word")),
            "continuous": list(t.tokenize(s, "continuous")),
            "split_words_prefix": t.split_words_prefix(s, 4, "word"),
            "trailing_token_len": t.trailing_token_len(s, "word"),
            "last_token": t.last_token(s, "word"),
            "fold_key": t.fold_key(s),
            "compact_key": t.compact_key(s),
            "normalize_text": t.normalize_text(s),
        }
    for label, s in (("zh", "你好世界。今天天气很好。" * 5), ("ar", "مرحبا بالعالم الجميل في هذا اليوم. " * 5),
                     ("en", "The quick brown fox jumps over the lazy dog. " * 5)):
        out["detect_continuous_" + label] = t.detect_continuous(s)
    return out


def schema_snapshot() -> dict:
    from linuxboard import store
    os.environ["LINUXBOARD_HOME"] = tempfile.mkdtemp(prefix="gbbase-schema-")
    st = store.PersonalStore()
    tables = {}
    indexes = []
    for r in st.con.execute("select type,name,sql from sqlite_master where type in ('table','index') order by type,name"):
        if r["type"] == "table":
            cols = [[c[1], c[2], bool(c[3]), bool(c[5]), c[4]] for c in st.con.execute(f'pragma table_info("{r["name"]}")')]
            tables[r["name"]] = cols
        else:
            indexes.append(r["name"])
    snap = {"schema_version": store.SCHEMA_VERSION,
            "user_version": st.con.execute("pragma user_version").fetchone()[0],
            "tables": tables, "indexes": indexes,
            "journal_mode": st.con.execute("pragma journal_mode").fetchone()[0],
            "foreign_keys": st.con.execute("pragma foreign_keys").fetchone()[0]}
    st.close()
    return snap


def engine_golden() -> dict:
    from linuxboard import config
    from linuxboard.store import PersonalStore
    from linuxboard.importer import import_text_file
    from linuxboard.prediction import PredictionEngine
    from linuxboard.engine import TypingSession
    tmp = Path(tempfile.mkdtemp(prefix="gbbase-engine-"))
    os.environ["LINUXBOARD_HOME"] = str(tmp)
    os.environ["LINUXBOARD_BASE_DIR"] = str(tmp / "empty_base"); (tmp / "empty_base").mkdir()
    st = PersonalStore()
    texts = {
        "en": "we develop development devices every day. development device develop. data science and machine learning. please receive the proposal today. " * 4,
        "ar": "مرحبا بالعالم الجميل في هذا اليوم الجميل. " * 5,
        "zh": "你好世界。今天天气很好。你好世界。今天天气很好。",
    }
    for lang, body in texts.items():
        p = tmp / f"{lang}.txt"; p.write_text(body, encoding="utf-8")
        import_text_file(p, lang, st, dataset_name=f"{lang}.txt", timestamp=1700000000)
    settings = config.validate({"languages": ["en", "ar", "zh"], "primary_language": "en",
                                "learning": {"enabled": False}})
    pred = PredictionEngine(st)
    out = {"settings_languages": settings["languages"],
           "language_modes": {l: st.language_mode(l) for l in ("en", "ar", "zh")},
           "summary": st.summary(),
           "completions_dev": [c["word"] for c in pred.completions("dev", ["en"], settings, limit=5)],
           "next_words_we_develop": [c["word"] for c in pred.next_words(["we", "develop"], ["en"], settings, limit=5)],
           "corrections_recieve": [(c["word"], c["kind"]) for c in pred.corrections("recieve", [], ["en"], settings, limit=5)],
           "guess_lang_ar": pred.guess_lang("مرحبا", [], ["en", "ar", "zh"], "en"),
           "guess_lang_zh": pred.guess_lang("你", [], ["en", "ar", "zh"], "en")}
    ts = TypingSession(st, settings, pred, primary="en")
    keys = []
    for ch in "dev":
        r = ts.handle_char(ch)
        keys.append({"ch": ch, "consume": r["consume"], "commit": r.get("commit"),
                     "preedit": r["ui"].get("preedit"),
                     "active_completion": (r["ui"].get("active_completion") or {}).get("word")})
    r = ts.handle_space()
    out["typing_en"] = {"keys": keys, "space_commit": r.get("commit")}
    ts2 = TypingSession(st, settings, pred, primary="zh")
    r = ts2.handle_char("你")
    cands = r["ui"].get("candidates") or []
    out["typing_zh"] = {"consume": r["consume"], "commit": r.get("commit"),
                        "top_candidate": cands[0]["word"] if cands else None}
    ds = [d for d in st.list_datasets() if d["lang"] == "en"]
    before = {w: st.word_counts("en", w) for w in ("development", "receive", "photobioreactor")}
    rr = st.remove_dataset(ds[0]["id"])
    after = {w: st.word_counts("en", w) for w in ("development", "receive", "photobioreactor")}
    out["rollback"] = {"events": rr.get("events"), "before": before, "after": after,
                       "datasets_left": len(st.list_datasets())}
    pred.close(); st.close()
    return out


def error_contracts() -> dict:
    from linuxboard import config
    from linuxboard.importer import import_text_file
    from linuxboard.prediction import PredictionEngine
    from linuxboard.store import PersonalStore
    out = {}
    tmp = Path(tempfile.mkdtemp(prefix="gbbase-errors-"))
    valid = tmp / "sample.txt"; valid.write_text("hello world", encoding="utf-8")
    os.environ["LINUXBOARD_HOME"] = str(tmp / "home")
    os.environ["LINUXBOARD_BASE_DIR"] = str(tmp / "empty")
    (tmp / "empty").mkdir()
    for lang in ("", "bad code!", "x" * 40):
        st = PersonalStore()
        try:
            import_text_file(valid, lang, st)
            out[f"import_lang_{lang!r}"] = "no-error"
        except Exception as e:
            out[f"import_lang_{lang!r}"] = {"type": type(e).__name__, "message": str(e)}
        finally:
            st.close()
    st = PersonalStore()
    try:
        import_text_file(Path("/nonexistent/linuxboard-missing.txt"), "en", st)
    except Exception as e:
        out["import_missing_file"] = {"type": type(e).__name__, "message": str(e)}
    finally:
        st.close()
    out["normalize_lang_code"] = {s: config.normalize_lang_code(s) for s in
                                  ["EN", "zh-Hans", "pt_BR", "bad code!", "", "x" * 40]}
    return out

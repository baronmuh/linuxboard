#!/usr/bin/env python3
"""Capture deterministic baseline snapshots before structural refactoring."""
from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "audit" / "evidence" / "restructure" / "baseline"


def ast_api() -> dict:
    api = {}
    for f in sorted((ROOT / "gboard_linux").glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        mod = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                mod[node.name] = {
                    "kind": "function",
                    "args": ast.unparse(node.args),
                    "returns": ast.unparse(node.returns) if node.returns else None,
                    "decorators": [ast.unparse(d) for d in node.decorator_list],
                }
            elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                methods = {}
                for m in node.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                            not m.name.startswith("_") or m.name == "__init__"):
                        methods[m.name] = {
                            "args": ast.unparse(m.args),
                            "returns": ast.unparse(m.returns) if m.returns else None,
                        }
                mod[node.name] = {"kind": "class", "bases": [ast.unparse(b) for b in node.bases],
                                  "methods": methods}
        api[f.stem] = mod
    return api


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
    from gboard_linux import tokenizer as t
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
    from gboard_linux import store
    os.environ["GBOARD_HOME"] = tempfile.mkdtemp(prefix="gbbase-schema-")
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
    from gboard_linux import config
    from gboard_linux.store import PersonalStore
    from gboard_linux.importer import import_text_file
    from gboard_linux.prediction import PredictionEngine
    from gboard_linux.engine import TypingSession
    tmp = Path(tempfile.mkdtemp(prefix="gbbase-engine-"))
    os.environ["GBOARD_HOME"] = str(tmp)
    os.environ["GBOARD_BASE_DIR"] = str(tmp / "empty_base"); (tmp / "empty_base").mkdir()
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
    out["typing_zh"] = {"consume": r["consume"], "commit": r.get("commit"),
                        "candidates": [c["word"] for c in (r["ui"].get("candidates") or [])[:5]]}
    ds = [d for d in st.list_datasets() if d["lang"] == "en"]
    before = {w: st.word_counts("en", w) for w in ("development", "receive", "photobioreactor")}
    rr = st.remove_dataset(ds[0]["id"])
    after = {w: st.word_counts("en", w) for w in ("development", "receive", "photobioreactor")}
    out["rollback"] = {"events": rr.get("events"), "before": before, "after": after,
                       "datasets_left": len(st.list_datasets())}
    pred.close(); st.close()
    return out


def error_contracts() -> dict:
    from gboard_linux import config
    from gboard_linux.importer import import_text_file
    from gboard_linux.prediction import PredictionEngine
    from gboard_linux.store import PersonalStore
    out = {}
    tmp = Path(tempfile.mkdtemp(prefix="gbbase-errors-"))
    valid = tmp / "sample.txt"; valid.write_text("hello world", encoding="utf-8")
    os.environ["GBOARD_HOME"] = str(tmp / "home")
    os.environ["GBOARD_BASE_DIR"] = str(tmp / "empty")
    (tmp / "empty").mkdir()
    for lang in ("", "bad code!", "x" * 40):
        try:
            import_text_file(valid, lang, PersonalStore())
            out[f"import_lang_{lang!r}"] = "no-error"
        except Exception as e:
            out[f"import_lang_{lang!r}"] = {"type": type(e).__name__, "message": str(e)}
    try:
        import_text_file(tmp / "missing.txt", "en", PersonalStore())
    except Exception as e:
        out["import_missing_file"] = {"type": type(e).__name__, "message": str(e)}
    out["normalize_lang_code"] = {s: config.normalize_lang_code(s) for s in
                                  ["EN", "zh-Hans", "pt_BR", "bad code!", "", "x" * 40]}
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    files = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
    manifest = {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "status": subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True),
                "captured_at": int(time.time()), "files": {}}
    for name in files:
        p = ROOT / name
        if p.is_file():
            manifest["files"][name] = {"bytes": p.stat().st_size,
                                       "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    from gboard_linux import cli, config
    snapshots = {
        "manifest.json": manifest,
        "api_snapshot.json": ast_api(),
        "cli_parser.json": parser_snapshot(cli.build_parser()),
        "config_defaults.json": config.DEFAULTS,
        "schema_snapshot.json": schema_snapshot(),
        "tokenizer_golden.json": tokenizer_golden(),
        "engine_golden.json": engine_golden(),
        "error_contracts.json": error_contracts(),
    }
    for name, data in snapshots.items():
        (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    print(f"wrote {len(snapshots)} baseline snapshots to {OUT}")
    print("files hashed:", len(manifest["files"]), "commit:", manifest["commit"])


if __name__ == "__main__":
    main()

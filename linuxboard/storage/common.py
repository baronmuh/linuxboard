from __future__ import annotations

import json
import os
import random
import sqlite3
import time
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable

from .. import paths

SCHEMA_VERSION = 6

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(
    key TEXT PRIMARY KEY, value TEXT
);
CREATE TABLE IF NOT EXISTS words(
    lang TEXT NOT NULL, word TEXT NOT NULL,
    import_count INTEGER NOT NULL DEFAULT 0,
    learn_count INTEGER NOT NULL DEFAULT 0,
    first_seen INTEGER NOT NULL DEFAULT 0,
    last_used INTEGER NOT NULL DEFAULT 0,
    caps_count INTEGER NOT NULL DEFAULT 0,
    corpus_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, word)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS words_lang_last ON words(lang, last_used);
CREATE TABLE IF NOT EXISTS ngrams(
    lang TEXT NOT NULL, ord INTEGER NOT NULL, ctx TEXT NOT NULL, word TEXT NOT NULL,
    import_count INTEGER NOT NULL DEFAULT 0,
    learn_count INTEGER NOT NULL DEFAULT 0,
    last_used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, ord, ctx, word)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ngrams_word ON ngrams(lang, word);
CREATE TABLE IF NOT EXISTS assoc(
    lang TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL,
    import_count INTEGER NOT NULL DEFAULT 0,
    learn_count INTEGER NOT NULL DEFAULT 0,
    last_used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, a, b)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS assoc_b ON assoc(lang, b);
CREATE TABLE IF NOT EXISTS corrections(
    lang TEXT NOT NULL, wrong TEXT NOT NULL, right TEXT NOT NULL,
    accepted INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, wrong, right)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS corrections_right ON corrections(lang, right);
CREATE TABLE IF NOT EXISTS correction_rejections(
    lang TEXT NOT NULL, wrong TEXT NOT NULL, right TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, wrong, right)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS blocked(
    lang TEXT NOT NULL, word TEXT NOT NULL, added_at INTEGER NOT NULL,
    PRIMARY KEY(lang, word)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS manual_words(
    lang TEXT NOT NULL, word TEXT NOT NULL, added_at INTEGER NOT NULL,
    PRIMARY KEY(lang, word)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    lang TEXT NOT NULL,
    source TEXT NOT NULL,
    session INTEGER NOT NULL DEFAULT 0,
    dataset_id INTEGER,
    updated_at INTEGER,
    payload BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS events_lang_ts ON events(lang, ts);
CREATE INDEX IF NOT EXISTS events_dataset ON events(dataset_id);
CREATE TABLE IF NOT EXISTS datasets(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, path TEXT NOT NULL, lang TEXT NOT NULL,
    bytes INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
    words_learned INTEGER NOT NULL DEFAULT 0,
    ngrams_learned INTEGER NOT NULL DEFAULT 0,
    imported_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'done',
    error TEXT
);
CREATE TABLE IF NOT EXISTS style(
    lang TEXT NOT NULL, key TEXT NOT NULL, value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS style_lang ON style(lang);
CREATE TABLE IF NOT EXISTS languages(
    lang TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    script TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'auto',
    continuous INTEGER NOT NULL DEFAULT -1,
    notes TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;
"""


def _connect(path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path), timeout=10.0, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=8000")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA cache_size=-8000")
    return con


def encode_payload(payload: dict) -> bytes:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > 240:
        return b"\x01" + zlib.compress(raw, 6)
    return b"\x00" + raw


def decode_payload(blob: bytes) -> dict:
    if not blob:
        return {}
    if blob[0:1] == b"\x01":
        return json.loads(zlib.decompress(blob[1:]).decode("utf-8"))
    return json.loads(blob[1:].decode("utf-8"))


def merge_payload(dst: dict, src: dict) -> None:
    w = dst.setdefault("w", {})
    for k, v in src.get("w", {}).items():
        w[k] = w.get(k, 0) + v
    n = dst.setdefault("n", {})
    for o, c, x, v in src.get("n", []):
        key = (o, c, x)
        n[key] = n.get(key, 0) + v
    a = dst.setdefault("a", {})
    for x, y, v in src.get("a", []):
        key = (x, y)
        a[key] = a.get(key, 0) + v
    c = dst.setdefault("c", {})
    for x, y, v in src.get("c", []):
        key = (x, y)
        c[key] = c.get(key, 0) + v
    r = dst.setdefault("r", {})
    for x, y, v in src.get("r", []):
        key = (x, y)
        r[key] = r.get(key, 0) + v
    s = dst.setdefault("s", {})
    for k, v in src.get("s", {}).items():
        s[k] = s.get(k, 0) + v
    kd = dst.setdefault("k", {})
    for word, pair in src.get("k", {}).items():
        cur = kd.get(word, [0, 0])
        kd[word] = [cur[0] + int(pair[0]), cur[1] + int(pair[1])]


def finalize_payload(p: dict) -> dict:
    out: dict[str, Any] = {}
    if p.get("w"):
        out["w"] = p["w"]
    n = p.get("n")
    if isinstance(n, dict):
        out["n"] = [[o, c, x, v] for (o, c, x), v in n.items()]
    elif n:
        out["n"] = [[o, c, x, v] for o, c, x, v in n]
    a = p.get("a")
    if isinstance(a, dict):
        out["a"] = [[x, y, v] for (x, y), v in a.items()]
    elif a:
        out["a"] = [[x, y, v] for x, y, v in a]
    c = p.get("c")
    if isinstance(c, dict):
        out["c"] = [[x, y, v] for (x, y), v in c.items()]
    elif c:
        out["c"] = [[x, y, v] for x, y, v in c]
    r = p.get("r")
    if isinstance(r, dict):
        out["r"] = [[x, y, v] for (x, y), v in r.items()]
    elif r:
        out["r"] = [[x, y, v] for x, y, v in r]
    if p.get("s"):
        out["s"] = p["s"]
    k = p.get("k")
    if k:
        if isinstance(k, dict):
            out["k"] = {w: [int(v[0]), int(v[1])] for w, v in k.items() if int(v[0]) or int(v[1])}
        else:
            out["k"] = [[w, int(v[0]), int(v[1])] for w, v in k if int(v[0]) or int(v[1])]
    return out



__all__ = ['Any', 'Callable', 'Iterable', 'Path', 'SCHEMA_VERSION', '_SCHEMA', '_connect', 'contextmanager', 'decode_payload', 'encode_payload', 'finalize_payload', 'json', 'merge_payload', 'os', 'paths', 'random', 'sqlite3', 'time', 'zlib']

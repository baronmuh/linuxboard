"""User settings: JSON file, atomic writes, defaults and validation."""
from __future__ import annotations

import copy
import fcntl
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from . import paths

DEFAULTS: dict[str, Any] = {
    "version": 2,
    "enabled": True,
    "private_mode": False,
    "start_at_login": False,
    "languages": ["en"],
    "primary_language": "en",
    "autocomplete": True,
    "accept_completion_on_space": True,
    "inline_completion": True,
    "autocorrect": True,
    "typo_correction": True,
    "accent_correction": True,
    "auto_capitalize": False,
    "next_word_predictions": True,
    "show_suggestions": True,
    "max_suggestions": 5,
    "panel": {
        "mode": "auto",                # auto (custom overlay on X11, native IBus on Wayland) | custom | native
        "position": "above",           # above | below (custom panel; native IBus panel decides on Wayland)
        "size": "normal",              # compact | normal | large
        "suffix_style": "underline",   # underline | double | low | color
        "suffix_color": "#7a7a7a",
        "show_predictions_after_space": True,
        "min_confidence": 0.0,
    },
    "learning": {
        "enabled": True,
        "learn_words": True,
        "learn_context": True,
        "learn_corrections": True,
        "learn_style": True,
        "history_days": 30,            # 0 = keep rollback history forever
        "import_weight": 1.0,
    },
    "exclusions": {
        "mode": "blacklist",           # blacklist = everything except apps; whitelist = only apps
        "apps": [
            "gnome-terminal", "org.gnome.Terminal", "konsole", "org.kde.konsole",
            "xterm", "kitty", "alacritty", "wezterm", "org.wezfurlong.wezterm",
            "tilix", "terminator", "xfce4-terminal", "code", "Code", "codium",
            "VSCodium", "jetbrains-idea", "jetbrains-pycharm", "nvim", "vim",
            "emacs", "org.gnome.TextEditor", "gedit", "kate", "sublime_text",
        ],
        "exclude_terminals": True,     # IBus content purpose TERMINAL
    },
    "shortcuts": {
        "toggle": "<Control><Alt>g",
        "private": "<Control><Alt>p",
        "enabled": True,
    },
    "advanced": {
        "base_weight": 1.0,
        "personal_boost": 2.0,
        "recency_half_life_days": 14.0,
        "min_word_length_completion": 2,
        "max_candidates": 48,
    },
    "tray": {"enabled": True},
}

# Keys that must be booleans / numbers / lists for validation
_BOOL_KEYS = {
    "enabled", "private_mode", "start_at_login", "autocomplete",
    "accept_completion_on_space", "inline_completion", "autocorrect",
    "typo_correction", "accent_correction", "auto_capitalize",
    "next_word_predictions", "show_suggestions",
}
_LANG_SET = {"en", "fr"}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def validate(raw: Any) -> dict:
    s = deep_merge(DEFAULTS, raw if isinstance(raw, dict) else {})
    for k in _BOOL_KEYS:
        s[k] = bool(s.get(k, DEFAULTS[k]))
    langs = [l for l in s.get("languages") or [] if l in _LANG_SET]
    if not langs:
        langs = ["en"]
    # preserve order, drop duplicates
    seen = []
    for l in langs:
        if l not in seen:
            seen.append(l)
    s["languages"] = seen
    if s.get("primary_language") not in _LANG_SET:
        s["primary_language"] = seen[0]
    if s["primary_language"] not in seen:
        s["primary_language"] = seen[0]
    s["max_suggestions"] = max(1, min(5, int(s.get("max_suggestions", 5))))
    s["autocorrect_threshold"] = max(0.05, min(0.99, float(s.get("autocorrect_threshold", 0.72))))
    s.setdefault("autocorrect_threshold", 0.72)
    # support older files that did not contain the threshold at top level
    if "autocorrect_threshold" not in (raw or {}):
        s["autocorrect_threshold"] = 0.72
    p = s["panel"]
    if p.get("mode") not in ("auto", "custom", "native"):
        p["mode"] = "auto"
    if p.get("position") not in ("above", "below"):
        p["position"] = "above"
    if p.get("size") not in ("compact", "normal", "large"):
        p["size"] = "normal"
    if p.get("suffix_style") not in ("underline", "double", "low", "color"):
        p["suffix_style"] = "underline"
    p["min_confidence"] = max(0.0, min(1.0, float(p.get("min_confidence", 0.0))))
    l = s["learning"]
    l["history_days"] = max(0, int(l.get("history_days", 30)))
    l["import_weight"] = max(0.0, min(10.0, float(l.get("import_weight", 1.0))))
    e = s["exclusions"]
    if e.get("mode") not in ("blacklist", "whitelist"):
        e["mode"] = "blacklist"
    e["apps"] = [str(a).strip() for a in (e.get("apps") or []) if str(a).strip()]
    a = s["advanced"]
    a["base_weight"] = max(0.0, min(100.0, float(a.get("base_weight", 1.0))))
    a["personal_boost"] = max(0.0, min(20.0, float(a.get("personal_boost", 2.0))))
    a["recency_half_life_days"] = max(0.5, min(365.0, float(a.get("recency_half_life_days", 14.0))))
    a["min_word_length_completion"] = max(1, min(6, int(a.get("min_word_length_completion", 2))))
    a["max_candidates"] = max(8, min(400, int(a.get("max_candidates", 48))))
    return s


def load_settings(path: Path | None = None) -> dict:
    p = path or paths.settings_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    return validate(raw)


def _atomic_write(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def save_settings(settings: dict, path: Path | None = None) -> dict:
    p = path or paths.settings_path()
    data = validate(settings)
    _atomic_write(p, data)
    return data


def update_settings(mutator: Callable[[dict], Any], path: Path | None = None) -> dict:
    """Read-modify-write under an advisory lock so concurrent writers do not
    lose each other's toggles (config app vs. tray/global shortcut)."""
    p = path or paths.settings_path()
    lock = p.parent / (p.name + ".lock")
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a+") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            s = load_settings(p)
            mutator(s)
            return save_settings(s, p)
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def get_dotted(d: dict, key: str, default=None):
    cur: Any = d
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def set_dotted(d: dict, key: str, value: Any) -> None:
    parts = key.split(".")
    cur = d
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value


class SettingsCache:
    """Cheap mtime-based cache for hot paths such as the IME engine."""

    def __init__(self, path: Path | None = None):
        self.path = path or paths.settings_path()
        self._key = None
        self._settings = None

    def get(self) -> dict:
        try:
            st = self.path.stat()
            key = (st.st_mtime_ns, st.st_size)
        except OSError:
            key = None
        if key != self._key or self._settings is None:
            self._settings = load_settings(self.path)
            self._key = key
        return self._settings

    def invalidate(self) -> None:
        self._key = None

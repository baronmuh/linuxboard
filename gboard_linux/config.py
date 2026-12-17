"""User settings: JSON file, atomic writes, defaults and validation."""
from __future__ import annotations

import copy
import fcntl
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from . import hotkeys, paths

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
    "autocorrect_threshold": 0.72,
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
_LANG_CODE_RE = re.compile(r"^[a-z]{2,8}(?:[-_][a-z0-9]{2,8})*$")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TRUE_STRINGS = {"true", "1", "yes", "on"}
_FALSE_STRINGS = {"false", "0", "no", "off", ""}


def _as_bool(value: Any, default: bool) -> bool:
    """Coerce hand-edited JSON values without treating the string "false" as True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        low = value.strip().lower()
        if low in _TRUE_STRINGS:
            return True
        if low in _FALSE_STRINGS:
            return False
    return bool(default)


def _as_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        if isinstance(value, str):
            value = float(value.strip()) if value.strip() else default
        n = int(float(value))
    except (TypeError, ValueError, OverflowError):
        n = default
    return max(lo, min(hi, n))


def _as_float(value: Any, default: float, lo: float, hi: float) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        n = float(value)
        if n != n or n in (float("inf"), float("-inf")):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        n = default
    return max(lo, min(hi, n))


def _section(raw: dict, key: str) -> dict:
    """Return a copy of the nested settings dict or the defaults for it."""
    value = raw.get(key)
    if not isinstance(value, dict):
        return copy.deepcopy(DEFAULTS[key])
    return deep_merge(DEFAULTS[key], value)


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def normalize_lang_code(code: Any) -> str | None:
    """Normalize a BCP-47-like language tag; return None when invalid."""
    if not isinstance(code, str):
        return None
    c = code.strip().lower().replace("_", "-")
    return c if _LANG_CODE_RE.match(c) else None


def validate(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    s = copy.deepcopy(DEFAULTS)
    # Preserve unknown top-level keys for forward compatibility, but only merge
    # known sections when they are actually dictionaries.
    for key, value in raw.items():
        if key in DEFAULTS:
            continue
        s[key] = value
    s["version"] = _as_int(raw.get("version", DEFAULTS["version"]), DEFAULTS["version"], 0, 1000)
    for k in _BOOL_KEYS:
        s[k] = _as_bool(raw.get(k, DEFAULTS[k]), DEFAULTS[k])

    raw_langs = raw.get("languages", DEFAULTS["languages"])
    if not isinstance(raw_langs, (list, tuple)):
        raw_langs = DEFAULTS["languages"]
    seen: list[str] = []
    for item in raw_langs:
        if not isinstance(item, str):
            continue
        code = item.strip().lower().replace("_", "-")
        if _LANG_CODE_RE.match(code) and code not in seen:
            seen.append(code)
    s["languages"] = seen or ["en"]
    primary = raw.get("primary_language", s["languages"][0])
    s["primary_language"] = primary if primary in s["languages"] else s["languages"][0]

    s["max_suggestions"] = _as_int(raw.get("max_suggestions", 5), 5, 1, 5)
    s["autocorrect_threshold"] = _as_float(raw.get("autocorrect_threshold", 0.72), 0.72, 0.05, 0.99)

    p = _section(raw, "panel")
    if p.get("mode") not in ("auto", "custom", "native"):
        p["mode"] = "auto"
    if p.get("position") not in ("above", "below"):
        p["position"] = "above"
    if p.get("size") not in ("compact", "normal", "large"):
        p["size"] = "normal"
    if p.get("suffix_style") not in ("underline", "double", "low", "color"):
        p["suffix_style"] = "underline"
    color = p.get("suffix_color", "#7a7a7a")
    p["suffix_color"] = color.lower() if isinstance(color, str) and _HEX_COLOR_RE.match(color) else "#7a7a7a"
    p["show_predictions_after_space"] = _as_bool(p.get("show_predictions_after_space", True), True)
    p["min_confidence"] = _as_float(p.get("min_confidence", 0.0), 0.0, 0.0, 1.0)
    s["panel"] = p

    l = _section(raw, "learning")
    for key in ("enabled", "learn_words", "learn_context", "learn_corrections", "learn_style"):
        l[key] = _as_bool(l.get(key, DEFAULTS["learning"][key]), DEFAULTS["learning"][key])
    l["history_days"] = _as_int(l.get("history_days", 30), 30, 0, 36500)
    l["import_weight"] = _as_float(l.get("import_weight", 1.0), 1.0, 0.0, 10.0)
    s["learning"] = l

    e = _section(raw, "exclusions")
    if e.get("mode") not in ("blacklist", "whitelist"):
        e["mode"] = "blacklist"
    raw_apps = e.get("apps", DEFAULTS["exclusions"]["apps"])
    if isinstance(raw_apps, str):
        raw_apps = [raw_apps]
    if not isinstance(raw_apps, (list, tuple)):
        raw_apps = DEFAULTS["exclusions"]["apps"]
    apps: list[str] = []
    for a in raw_apps:
        if isinstance(a, str) and a.strip() and a.strip() not in apps:
            apps.append(a.strip())
    e["apps"] = apps
    e["exclude_terminals"] = _as_bool(e.get("exclude_terminals", True), True)
    s["exclusions"] = e

    sc = _section(raw, "shortcuts")
    for key in ("toggle", "private"):
        v = sc.get(key)
        if isinstance(v, str) and v.strip():
            try:
                sc[key] = hotkeys.normalize(v)
            except ValueError:
                sc[key] = DEFAULTS["shortcuts"][key]
        else:
            sc[key] = DEFAULTS["shortcuts"][key]
    sc["enabled"] = _as_bool(sc.get("enabled", True), True)
    s["shortcuts"] = sc

    a = _section(raw, "advanced")
    a["base_weight"] = _as_float(a.get("base_weight", 1.0), 1.0, 0.0, 100.0)
    a["personal_boost"] = _as_float(a.get("personal_boost", 2.0), 2.0, 0.0, 20.0)
    a["recency_half_life_days"] = _as_float(a.get("recency_half_life_days", 14.0), 14.0, 0.5, 365.0)
    a["min_word_length_completion"] = _as_int(a.get("min_word_length_completion", 2), 2, 1, 6)
    a["max_candidates"] = _as_int(a.get("max_candidates", 48), 48, 8, 400)
    s["advanced"] = a

    t = _section(raw, "tray")
    t["enabled"] = _as_bool(t.get("enabled", True), True)
    s["tray"] = t
    return s


def load_settings(path: Path | None = None) -> dict:
    p = path or paths.settings_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        raw = {}
    try:
        return validate(raw)
    except Exception:
        # Validation is intentionally total, but a malformed file must never
        # prevent the engine or configuration app from starting.
        return validate({})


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
            key = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            key = None
        if key != self._key or self._settings is None:
            self._settings = load_settings(self.path)
            self._key = key
        return self._settings

    def invalidate(self) -> None:
        self._key = None

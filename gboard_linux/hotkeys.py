"""Parsing and matching of user-configurable keyboard shortcuts.

Shortcut syntax follows the GTK accelerator convention, e.g. ``<Control><Alt>g``
or ``<Control><Shift>space``.  Only the modifier set is compared (Caps Lock and
Num Lock are ignored), which is what users expect from a global hotkey.
"""
from __future__ import annotations

import re

_MOD_TOKEN = {
    "<control>": "control", "<ctrl>": "control", "<primary>": "control",
    "<alt>": "alt", "<mod1>": "alt",
    "<shift>": "shift",
    "<super>": "super", "<meta>": "super", "<mod4>": "super",
}
_ORDER = ["control", "alt", "shift", "super"]


def parse(spec: str) -> tuple[frozenset[str], str]:
    """Return (modifiers, key).  Raises ValueError for malformed shortcuts."""
    if not spec or not isinstance(spec, str):
        raise ValueError("empty shortcut")
    mods: set[str] = set()
    rest = spec.strip()
    while rest.startswith("<"):
        end = rest.find(">")
        if end < 0:
            raise ValueError(f"unterminated modifier in shortcut: {spec!r}")
        tok = rest[:end + 1].lower()
        if tok not in _MOD_TOKEN:
            raise ValueError(f"unknown modifier {tok!r} in shortcut: {spec!r}")
        mods.add(_MOD_TOKEN[tok])
        rest = rest[end + 1:]
    rest = rest.strip()
    if not rest:
        raise ValueError(f"missing key in shortcut: {spec!r}")
    low = rest.lower()
    named = {"space", "tab", "return", "enter", "escape", "backspace", "delete", "insert",
             "home", "end", "page_up", "page_down", "up", "down", "left", "right", "print",
             "pause", "menu", "comma", "period", "slash", "minus", "equal", "plus"}
    if not (len(rest) == 1 or low in named or re.match(r"^f([1-9]|1[0-2])$", low)
            or low.startswith("kp_") and len(low) > 3):
        raise ValueError(f"invalid key in shortcut: {spec!r}")
    return frozenset(mods), low


def normalize(spec: str) -> str:
    """Canonical display form, e.g. '<Control><Alt>g'."""
    mods, key = parse(spec)
    names = {"control": "<Control>", "alt": "<Alt>", "shift": "<Shift>", "super": "<Super>"}
    return "".join(names[m] for m in _ORDER if m in mods) + key


def matches(parsed: tuple[frozenset[str], str], pressed_mods: set[str], key: str,
            char: str | None = None) -> bool:
    req_mods, req_key = parsed
    if frozenset(pressed_mods) != req_mods:
        return False
    k = (key or "").lower()
    if k == req_key:
        return True
    if char:
        ch = char.lower()
        if ch == req_key:
            return True
        if req_key.startswith("kp_") and ch == req_key[3:]:
            return True
    return False

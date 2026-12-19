from __future__ import annotations

import os
import re
import sys
import threading
import time
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Adw, Gio, GLib, Pango, Gdk  # noqa: E402

from ... import config, hotkeys, paths  # noqa: E402
from ...autostart import autostart_apply  # noqa: E402
from ...dataset_prompt import SIZE_PRESETS, build_prompt, prompt_summary  # noqa: E402
from ...store import PersonalStore  # noqa: E402
from ...tokenizer import CONNECTORS, normalize_word, tokenize

APP_ID = "org.linuxboard.Config"


def _valid_dictionary_word(word: str) -> bool:
    normalized = normalize_word(word)
    if not normalized or len(normalized) > 40:
        return False
    parts = re.split(f"[{re.escape(CONNECTORS)}]", normalized)
    return all(part and [token for token, _capitalized in tokenize(part)] == [part] for part in parts)


def _fmt_when(ts: int) -> str:
    if not ts:
        return "never"
    delta = max(0, int(time.time()) - int(ts))
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{delta // 60} min ago"
    if delta < 86400:
        return f"{delta // 3600} h ago"
    if delta < 86400 * 60:
        return f"{delta // 86400} d ago"
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _fmt_bytes(n: int) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000.0
    return f"{n:.1f} GB"


_CSS = """
.preview-card {
    background-color: @theme_bg_color;
    border: 1px solid @borders;
    border-radius: 9px;
    padding: 14px 16px;
    min-height: 92px;
}
.preview-entry { font-size: 16pt; }
.preview-preedit { letter-spacing: 0.2px; }
.preview-bar {
    background-color: @theme_bg_color;
    border: 1px solid @borders;
    border-radius: 7px;
    padding: 3px;
}
.preview-chip {
    padding: 5px 12px;
    border-radius: 5px;
    color: @theme_fg_color;
}
.preview-chip.selected {
    background-color: @theme_selected_bg_color;
    color: @theme_selected_fg_color;
}
.preview-chip.small { font-size: 9pt; }
.preview-chip.medium { font-size: 11pt; }
.preview-chip.large { font-size: 13pt; }
.preview-caption { font-size: 9pt; }
.vocab-word { font-weight: 600; }
.prompt-view { font-size: 0.95rem; }
.badge {
    font-size: 8.5pt;
    padding: 1px 6px;
    border-radius: 4px;
    background-color: alpha(@theme_fg_color, 0.08);
}
"""



__all__ = ['APP_ID', 'Adw', 'GLib', 'Gdk', 'Gio', 'Gtk', 'Pango', 'Path', 'PersonalStore', 'SIZE_PRESETS', '_CSS', '_fmt_bytes', '_fmt_when', '_valid_dictionary_word', 'autostart_apply', 'build_prompt', 'config', 'gi', 'hotkeys', 'os', 'paths', 'prompt_summary', 're', 'sys', 'threading', 'time']

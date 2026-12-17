"""GTK4 / libadwaita configuration application for Gboard for Linux.

A native preferences window, organised like GNOME Settings: sidebar categories,
grouped settings with plain switches/fields, destructive actions confirmed, and
everything applied immediately through the atomic settings file.
"""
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

from . import config, hotkeys, paths  # noqa: E402
from .cli import autostart_apply  # noqa: E402
from .dataset_prompt import LANGUAGE_NAMES, SIZE_PRESETS, build_prompt, prompt_summary  # noqa: E402
from .store import PersonalStore  # noqa: E402

APP_ID = "com.gboardlinux.Config"
_DICT_WORD_RE = re.compile(r"^[^\W\d_]+(?:['’\-][^\W\d_]+)*$", re.UNICODE)


def _valid_dictionary_word(word: str) -> bool:
    return bool(word) and len(word) <= 40 and bool(_DICT_WORD_RE.match(word))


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


class ConfigWindow(Adw.ApplicationWindow):
    def __init__(self, app, start_page: str | None = None):
        super().__init__(application=app, title="Gboard for Linux")
        self.set_default_size(1040, 780)
        self.settings = config.load_settings()
        self.store = PersonalStore()
        try:
            self.store.ensure_language("en", name="English")
        except Exception:
            pass
        self._loading = True
        self._switches: list[tuple[Adw.SwitchRow, str]] = []
        self._combos: list[tuple[Adw.ComboRow, str, list]] = []
        self._spins: list[tuple[Adw.SpinRow, str, callable, callable]] = []
        self._entries: list[tuple[Adw.EntryRow, str, callable]] = []
        self._pages: dict[str, tuple[int, str, Adw.PreferencesPage]] = {}
        self._page_list: list[tuple[str, str, str]] = []
        self._vocab_checks: list[tuple[Gtk.CheckButton, str, str]] = []
        self._vocab_limit = 200
        self._import_busy = False
        self._import_cancel = None
        self._import_gen = 0
        self._mtime = self._settings_mtime()
        self._install_css()
        self._build()
        self._build_pages()
        self._loading = False
        self._finish_nav(start_page)
        self._refresh_after_data_change()
        self._poll_id = GLib.timeout_add(800, self._poll_external)
        self.connect("close-request", self._on_close_request)

    def _on_close_request(self, *_args):
        if self._import_cancel is not None:
            self._import_cancel.set()
        try:
            if self._poll_id:
                GLib.source_remove(self._poll_id)
                self._poll_id = None
        except Exception:
            pass
        try:
            self.store.close()
        except Exception:
            pass
        return False

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _settings_mtime():
        try:
            return paths.settings_path().stat().st_mtime_ns
        except OSError:
            return None

    def _install_css(self):
        try:
            provider = Gtk.CssProvider()
            provider.load_from_data(_CSS.encode("utf-8"))
            Gtk.StyleContext.add_provider_for_display(
                self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass

    def toast(self, text: str):
        t = Adw.Toast.new(text)
        t.set_timeout(3)
        self.toasts.add_toast(t)

    def _get(self, path: str):
        return config.get_dotted(self.settings, path)

    def _apply(self, mut, toast: str | None = None):
        self.settings = config.update_settings(mut)
        self._mtime = self._settings_mtime()
        if toast:
            self.toast(toast)
        self._update_status()
        self._update_preview()

    def _set_value(self, path: str, value, toast: str | None = None):
        self._apply(lambda s: config.set_dotted(s, path, value), toast)

    # ------------------------------------------------------------ widget makers
    def _sw(self, title: str, subtitle: str, key: str, on_change=None) -> Adw.SwitchRow:
        row = Adw.SwitchRow()
        row.set_title(title)
        if subtitle:
            row.set_subtitle(subtitle)
        row.set_active(bool(self._get(key)))
        row.connect("notify::active", lambda r, ps: self._on_switch(r, key, on_change))
        self._switches.append((row, key))
        return row

    def _on_switch(self, row, key, on_change):
        if self._loading:
            return
        val = bool(row.get_active())
        self._set_value(key, val)
        if on_change:
            on_change(val)

    def _combo(self, title: str, subtitle: str, key: str, options: list[tuple[str, object]],
               on_change=None) -> Adw.ComboRow:
        row = Adw.ComboRow()
        row.set_title(title)
        if subtitle:
            row.set_subtitle(subtitle)
        labels = [o[0] for o in options]
        values = [o[1] for o in options]
        row.set_model(Gtk.StringList.new(labels))
        cur = self._get(key)
        idx = next((i for i, v in enumerate(values) if v == cur), 0)
        row.set_selected(idx)

        def changed(r, ps):
            if self._loading:
                return
            sel = r.get_selected()
            if sel >= len(values):
                return
            val = values[sel]
            self._set_value(key, val)
            if on_change:
                on_change(val)
        row.connect("notify::selected", changed)
        self._combos.append((row, key, values))
        return row

    def _spin(self, title: str, subtitle: str, key: str, lo: float, hi: float, step: float,
              digits: int = 0, getter=None, setter=None) -> Adw.SpinRow:
        cur = getter(self.settings) if getter else self._get(key)
        adj = Gtk.Adjustment(value=float(cur), lower=lo, upper=hi, step_increment=step,
                             page_increment=max(step, (hi - lo) / 10.0), page_size=0)
        row = Adw.SpinRow.new(adj, step, digits)
        row.set_title(title)
        if subtitle:
            row.set_subtitle(subtitle)

        def changed(r, ps):
            if self._loading:
                return
            val = r.get_value()
            if setter:
                self._apply(lambda s: setter(s, val))
            else:
                self._set_value(key, val if digits else int(round(val)))
        row.connect("notify::value", changed)
        self._spins.append((row, key, getter, setter))
        return row

    def _action(self, title: str, subtitle: str, button: str, cb, destructive: bool = False,
                icon: str | None = None) -> Adw.ActionRow:
        row = Adw.ActionRow()
        row.set_title(title)
        if subtitle:
            row.set_subtitle(subtitle)
        btn = Gtk.Button()
        if icon:
            btn.set_icon_name(icon)
            btn.set_tooltip_text(button)
        else:
            btn.set_label(button)
        btn.set_valign(Gtk.Align.CENTER)
        if destructive:
            btn.add_css_class("destructive-action")
        else:
            btn.add_css_class("flat")
        btn.connect("clicked", cb)
        row.add_suffix(btn)
        row.set_activatable_widget(btn)
        return row

    def _group(self, title: str = "", description: str = "") -> Adw.PreferencesGroup:
        g = Adw.PreferencesGroup()
        if title:
            g.set_title(title)
        if description:
            g.set_description(description)
        return g

    def _boxed_list(self) -> Gtk.ListBox:
        lb = Gtk.ListBox()
        lb.add_css_class("boxed-list")
        lb.set_selection_mode(Gtk.SelectionMode.NONE)
        return lb

    def _confirm(self, heading: str, body: str, label: str, cb, destructive: bool = True):
        d = Adw.AlertDialog()
        d.set_heading(heading)
        d.set_body(body)
        d.add_response("cancel", "Cancel")
        d.add_response("ok", label)
        if destructive:
            try:
                d.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
            except Exception:
                pass
        d.set_default_response("cancel")
        d.set_close_response("cancel")

        def done(dlg, res):
            try:
                if res == "ok":
                    cb()
            except Exception as exc:
                self.toast(f"Operation failed: {exc}")
        d.choose(self, None, done)

    def _entry_row_apply(self, row: Adw.EntryRow, path: str):
        if self._loading:
            return
        raw = row.get_text().strip()
        try:
            val = hotkeys.normalize(raw) if path.startswith("shortcuts.") else raw
        except ValueError as exc:
            self.toast(str(exc))
            row.set_text(str(self._get(path)))
            return
        if val == self._get(path):
            return
        self._set_value(path, val)
        row.set_text(val)
        self.toast("Shortcut updated")

    # ---------------------------------------------------------------------- UI
    def _build(self):
        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        self.split = Adw.NavigationSplitView()
        self.split.set_min_sidebar_width(215)
        self.split.set_max_sidebar_width(235)
        self.toasts.set_child(self.split)

        # Sidebar
        side_tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        hb.set_title_widget(Adw.WindowTitle(title="Gboard", subtitle="Typing assistant"))
        side_tv.add_top_bar(hb)
        self.sidebar = Gtk.ListBox()
        self.sidebar.add_css_class("navigation-sidebar")
        self.sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar.set_activate_on_single_click(True)
        self.sidebar.connect("row-selected", self._on_sidebar_row)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(self.sidebar)
        side_tv.set_content(scroll)
        self.sidebar_page = Adw.NavigationPage(child=side_tv, title="Gboard")
        self.split.set_sidebar(self.sidebar_page)

        # Content
        content_tv = Adw.ToolbarView()
        chb = Adw.HeaderBar()
        self.title_widget = Adw.WindowTitle(title="Assistant", subtitle="")
        chb.set_title_widget(self.title_widget)
        content_tv.add_top_bar(chb)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        content_tv.set_content(self.stack)
        self.content_page = Adw.NavigationPage(child=content_tv, title="Assistant")
        self.split.set_content(self.content_page)

        self._page_list = [
            ("assistant", "Assistant", "preferences-system-symbolic"),
            ("suggestions", "Suggestions", "input-keyboard-symbolic"),
            ("appearance", "Appearance", "preferences-desktop-appearance-symbolic"),
            ("learning", "Learning and privacy", "security-high-symbolic"),
            ("dictionary", "Personal dictionary", "accessories-dictionary-symbolic"),
            ("vocabulary", "Learned vocabulary", "starred-symbolic"),
            ("training", "Training data", "folder-download-symbolic"),
            ("applications", "Applications", "applications-utilities-symbolic"),
            ("shortcuts", "Shortcuts and startup", "system-run-symbolic"),
            ("advanced", "Advanced", "emblem-system-symbolic"),
        ]
        for idx, (name, title, icon) in enumerate(self._page_list):
            row = Gtk.ListBoxRow()
            row._page_name = name
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            box.set_margin_start(10)
            box.set_margin_end(10)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            img = Gtk.Image.new_from_icon_name(icon)
            lbl = Gtk.Label(label=title, xalign=0)
            lbl.set_hexpand(True)
            box.append(img)
            box.append(lbl)
            row.set_child(box)
            self.sidebar.append(row)

    def _finish_nav(self, start_page):
        if not self.sidebar.get_row_at_index(0):
            return
        target = 0
        if start_page:
            for i, (name, _t, _i) in enumerate(self._page_list):
                if name == start_page:
                    target = i
                    break
        row = self.sidebar.get_row_at_index(target)
        self.sidebar.select_row(row)
        if target == 0:
            self.stack.set_visible_child_name(self._page_list[0][0])
            self.content_page.set_title(self._page_list[0][1])
            self.title_widget.set_title(self._page_list[0][1])

    def _on_sidebar_row(self, lb, row):
        if row is None or not hasattr(row, "_page_name"):
            return
        self._show_page(row._page_name)

    def _show_page(self, name: str):
        entry = self._pages.get(name)
        if not entry:
            return
        _idx, title, page = entry
        self.stack.set_visible_child_name(name)
        self.content_page.set_title(title)
        self.title_widget.set_title(title)
        # collapse the split view sidebar on narrow windows automatically
        try:
            if self.split.get_collapsed():
                self.split.set_show_content(True)
        except Exception:
            pass
        if name == "vocabulary":
            self._refresh_vocab()
        elif name == "dictionary":
            self._refresh_dictionary()
        elif name == "training":
            self._refresh_datasets()
        self._update_status()

    def _make_page(self, name: str) -> Adw.PreferencesPage:
        idx, title, _icon = next((i, t, ic) for i, (n, t, ic) in enumerate(self._page_list) if n == name)
        page = Adw.PreferencesPage()
        self._pages[name] = (idx, title, page)
        self.stack.add_named(page, name)
        return page

    # ---------------------------------------------------------------- pages
    def _build_pages(self):
        self._page_assistant()
        self._page_suggestions()
        self._page_appearance()
        self._page_learning()
        self._page_dictionary()
        self._page_vocabulary()
        self._page_training()
        self._page_applications()
        self._page_shortcuts()
        self._page_advanced()

    # 1 ------------------------------------------------------------- Assistant
    def _page_assistant(self):
        page = self._make_page("assistant")
        page.set_description("A local typing assistant that works inside any application through IBus. Everything runs offline on this computer.")

        g = self._group("Assistant")
        g.add(self._sw("Assistant enabled", "Suggestions, corrections and learning are active", "enabled"))
        g.add(self._sw("Private typing mode", "Keep predictions and autocorrection, but learn nothing and keep no statistics", "private_mode"))
        self.status_row = Adw.ActionRow()
        self.status_row.set_title("Status")
        g.add(self.status_row)
        page.add(g)

        g = self._group("Languages", "Enable, switch and add any language. English is installed by default; every other language is learned from .txt datasets you import. Turning a language off never deletes its learned data.")
        self.lang_listbox = self._boxed_list()
        g.add(self.lang_listbox)

        self.primary_combo = Adw.ComboRow()
        self.primary_combo.set_title("Primary language")
        self.primary_combo.set_subtitle("Used when the context does not make the language clear")
        self.primary_combo.connect("notify::selected", self._on_primary_changed)
        g.add(self.primary_combo)

        self.new_lang_code = Adw.EntryRow()
        self.new_lang_code.set_title("Add a language: code (e.g. ar, zh, hi, th, sw, tr, pt-BR)")
        self.new_lang_code.set_show_apply_button(False)
        add_lang_btn = Gtk.Button.new_from_icon_name("list-add-symbolic")
        add_lang_btn.set_tooltip_text("Add language")
        add_lang_btn.add_css_class("flat")
        add_lang_btn.set_valign(Gtk.Align.CENTER)
        add_lang_btn.connect("clicked", lambda *a: self._add_language_from_form())
        self.new_lang_code.connect("entry-activated", lambda *a: self._add_language_from_form())
        self.new_lang_code.add_suffix(add_lang_btn)
        g.add(self.new_lang_code)
        self.new_lang_name = Adw.EntryRow()
        self.new_lang_name.set_title("Display name (optional, e.g. Arabic, 中文, Türkçe)")
        self.new_lang_name.set_show_apply_button(False)
        self.new_lang_name.connect("entry-activated", lambda *a: self._add_language_from_form())
        g.add(self.new_lang_name)
        self.new_lang_mode = Adw.ComboRow()
        self.new_lang_mode.set_title("Word segmentation when adding")
        self.new_lang_mode.set_model(Gtk.StringList.new(["Automatic — learn from imported text", "Spaces separate words", "Continuous script — grapheme tokens"]))
        self.new_lang_mode.set_selected(0)
        g.add(self.new_lang_mode)
        page.add(g)

        g = self._group("Language profile", "Configure how a language is presented and segmented. Mode “Automatic” derives from the imported corpus; word mode groups letters into words, continuous mode predicts one grapheme cluster at a time for scripts without spaces.")
        self.lang_profile_combo = Adw.ComboRow()
        self.lang_profile_combo.set_title("Language")
        self.lang_profile_combo.connect("notify::selected", lambda *a: self._load_language_profile())
        g.add(self.lang_profile_combo)
        self.lang_profile_name = Adw.EntryRow()
        self.lang_profile_name.set_title("Display name")
        self.lang_profile_name.set_show_apply_button(False)
        g.add(self.lang_profile_name)
        self.lang_profile_script = Adw.EntryRow()
        self.lang_profile_script.set_title("Writing system / script (optional, e.g. Arabic, Devanagari, Han/Kana, Latin)")
        self.lang_profile_script.set_show_apply_button(False)
        g.add(self.lang_profile_script)
        self.lang_profile_mode = Adw.ComboRow()
        self.lang_profile_mode.set_title("Segmentation mode")
        self.lang_profile_mode.set_model(Gtk.StringList.new(["Automatic — learn from data", "Spaces separate words", "Continuous script — grapheme tokens"]))
        g.add(self.lang_profile_mode)
        self.lang_profile_dir = Adw.ComboRow()
        self.lang_profile_dir.set_title("Text direction")
        self.lang_profile_dir.set_model(Gtk.StringList.new(["Automatic / native", "Left-to-right", "Right-to-left"]))
        g.add(self.lang_profile_dir)
        self.lang_profile_save = self._action("Save language profile", "Changes apply to the configuration assistant prompt immediately; tokenization changes take effect on new imports and new typing.", "Save", self._save_language_profile)
        g.add(self.lang_profile_save)
        page.add(g)

        g = self._group("Installed languages", "Languages with metadata or learned statistics. Deleting a language removes only that language's imported and typed data; other languages and settings are untouched.")
        self.installed_langs_list = self._boxed_list()
        g.add(self.installed_langs_list)
        page.add(g)
        self._refresh_language_controls()

        g = self._group("Startup")
        g.add(self._sw("Start automatically at login",
                      "Launch the tray indicator when you sign in; the typing engine itself starts with IBus",
                      "start_at_login", on_change=self._on_autostart))
        page.add(g)

    # ------------------------------------------------------ language manager
    def _language_name(self, code: str) -> str:
        try:
            name = (self.store.language_meta(code).get("name") or "").strip()
        except Exception:
            name = ""
        if not name:
            name = "English" if code == "en" else code
        return name

    def _language_label(self, code: str, with_code: bool = True) -> str:
        name = self._language_name(code)
        if with_code and name.lower() != code.lower():
            return f"{name} ({code})"
        return name

    def _available_language_codes(self) -> list[str]:
        active = [c for c in self.settings.get("languages", ["en"]) if isinstance(c, str) and c]
        codes: list[str] = []
        for c in active:
            if c not in codes:
                codes.append(c)
        try:
            for item in self.store.list_languages():
                c = item.get("lang")
                if c and c not in codes:
                    codes.append(c)
            meta = self.store.language_meta("en")
            if not meta.get("created_at") and "en" not in codes:
                codes.append("en")
        except Exception:
            pass
        if "en" not in codes:
            codes.append("en")
        return codes

    def _add_language_from_form(self):
        raw = self.new_lang_code.get_text().strip()
        code = config.normalize_lang_code(raw)
        if not code:
            self.toast("Enter a language code such as ar, zh, hi, th, sw, tr or pt-BR")
            return
        name = self.new_lang_name.get_text().strip()
        mode = int(self.new_lang_mode.get_selected())
        cont = -1 if mode == 0 else (1 if mode == 2 else 0)
        try:
            self.store.ensure_language(code, name=name, continuous=cont)
        except Exception as exc:
            self.toast(f"Could not add language: {exc}")
            return
        def mut(cfg):
            langs = list(cfg.get("languages", []))
            if code not in langs:
                langs.append(code)
            cfg["languages"] = langs
            if not cfg.get("primary_language"):
                cfg["primary_language"] = langs[0]
        self._apply(mut)
        self.new_lang_code.set_text("")
        self.new_lang_name.set_text("")
        self.new_lang_mode.set_selected(0)
        self._refresh_language_controls()
        self.toast(f"Added {self._language_label(code)} — import a .txt dataset in Training data to teach it")

    def _load_language_profile(self):
        if self._loading or not hasattr(self, "lang_profile_combo"):
            return
        vals = getattr(self, "_lang_profile_values", [])
        sel = int(self.lang_profile_combo.get_selected())
        if not (0 <= sel < len(vals)):
            return
        code = vals[sel]
        meta = self.store.language_meta(code)
        self._loading = True
        try:
            self.lang_profile_name.set_text(str(meta.get("name") or ("English" if code == "en" else "")))
            self.lang_profile_script.set_text(str(meta.get("script") or ""))
            cont = int(meta.get("continuous", -1))
            self.lang_profile_mode.set_selected(0 if cont == -1 else (2 if cont == 1 else 1))
            direction = str(meta.get("direction") or "auto").lower()
            self.lang_profile_dir.set_selected(0 if direction == "auto" else (2 if direction == "rtl" else 1))
        finally:
            self._loading = False

    def _save_language_profile(self, _btn=None):
        if self._loading:
            return
        vals = getattr(self, "_lang_profile_values", [])
        sel = int(self.lang_profile_combo.get_selected())
        if not (0 <= sel < len(vals)):
            return
        code = vals[sel]
        name = self.lang_profile_name.get_text().strip()
        script = self.lang_profile_script.get_text().strip()
        mode = int(self.lang_profile_mode.get_selected())
        cont = -1 if mode == 0 else (1 if mode == 2 else 0)
        direction = {0: "auto", 1: "ltr", 2: "rtl"}.get(int(self.lang_profile_dir.get_selected()), "auto")
        try:
            self.store.update_language(code, name=name, script=script, direction=direction, continuous=cont)
            self.store.invalidate_caches()
        except Exception as exc:
            self.toast(f"Could not save profile: {exc}")
            return
        self._refresh_language_controls()
        self._refresh_dataset_prompt()
        self.toast(f"Saved language profile for {self._language_label(code)}")

    def _delete_language_data(self, code: str):
        def go():
            try:
                self.store.delete_language(code)
                self.store.invalidate_caches()
            except Exception as exc:
                self.toast(f"Could not delete language data: {exc}")
                return
            def mut(cfg):
                langs = [l for l in cfg.get("languages", []) if l != code]
                if not langs:
                    langs = ["en"]
                cfg["languages"] = langs
                if cfg.get("primary_language") not in langs:
                    cfg["primary_language"] = langs[0]
            self._apply(mut)
            self._refresh_language_controls()
            self._refresh_after_data_change()
            self.toast(f"Deleted learned data for {code}")
        self._confirm(f"Delete learned data for “{code}”?",
                      "This permanently removes its imported datasets, typed statistics, dictionary entries and correction preferences, and disables the language. Other languages are untouched.",
                      "Delete data", go)

    def _refresh_language_controls(self):
        active = [c for c in self.settings.get("languages", ["en"]) if isinstance(c, str) and c]
        if not active:
            active = ["en"]
        codes = self._available_language_codes()
        # Enabled switches: show active languages and any language with data/meta.
        if hasattr(self, "lang_listbox"):
            self._clear_list(self.lang_listbox)
            self._lang_rows = {}
            for code in codes:
                row = Adw.SwitchRow()
                row.set_title(self._language_label(code))
                try:
                    meta = self.store.language_meta(code)
                    prof = self.store.language_profile(code)
                    summ = self.store.summary(code)
                    sub = (f"{prof.get('mode', 'word')} mode · {int(summ.get('words', 0)):,} words · "
                           f"{int(summ.get('ngrams', 0)):,} phrases")
                except Exception:
                    sub = "no data yet"
                row.set_subtitle(sub)
                row.set_active(code in active)
                row.connect("notify::active", lambda r, pspec=None, c=code: self._on_language_toggled(c, r))
                self.lang_listbox.append(row)
                self._lang_rows[code] = row

        enabled = [(self._language_label(c), c) for c in active]
        self._loading = True
        try:
            self.primary_combo.set_model(Gtk.StringList.new([e[0] for e in enabled]))
            self._primary_values = [e[1] for e in enabled]
            cur = self.settings.get("primary_language", enabled[0][1])
            idx = next((i for i, v in enumerate(self._primary_values) if v == cur), 0)
            self.primary_combo.set_selected(idx)
        finally:
            self._loading = False

        # Installed languages rows + profile selector.
        if hasattr(self, "installed_langs_list"):
            self._clear_list(self.installed_langs_list)
            if not codes:
                self.installed_langs_list.append(self._empty_row("No languages yet."))
            for code in codes:
                try:
                    prof = self.store.language_profile(code)
                    summ = self.store.summary(code)
                    ds = int(self.store.con.execute("SELECT COUNT(*) FROM datasets WHERE lang=?", (code,)).fetchone()[0])
                except Exception:
                    prof, summ, ds = {}, {}, 0
                name = self._language_name(code)
                sub = (f"{name} · {prof.get('mode', 'word')} mode · {int(summ.get('words', 0)):,} words · "
                       f"{int(summ.get('ngrams', 0)):,} phrases · {ds} dataset(s)")
                self.installed_langs_list.append(self._simple_item_row(
                    code, sub, "Delete data", lambda _b, c=code: self._delete_language_data(c), destructive=True))
        if hasattr(self, "lang_profile_combo"):
            self._loading = True
            try:
                self._lang_profile_values = codes
                self.lang_profile_combo.set_model(Gtk.StringList.new([self._language_label(c) for c in codes]))
                sel = next((i for i, c in enumerate(codes) if c == self.settings.get("primary_language")), 0)
                self.lang_profile_combo.set_selected(sel)
            finally:
                self._loading = False
            self._load_language_profile()
        self._refresh_dynamic_language_combos(codes, active)

    def _refresh_dynamic_language_combos(self, codes: list[str] | None = None, active: list[str] | None = None):
        codes = codes or self._available_language_codes()
        active = active or [c for c in self.settings.get("languages", ["en"]) if isinstance(c, str) and c] or ["en"]
        self._loading = True
        try:
            if hasattr(self, "dict_lang_row"):
                self._dict_langs = codes
                self.dict_lang_row.set_model(Gtk.StringList.new([self._language_label(c) for c in codes]))
                want = self.settings.get("primary_language", codes[0])
                self.dict_lang_row.set_selected(codes.index(want) if want in codes else 0)
            if hasattr(self, "vocab_lang"):
                self._vocab_langs = [""] + codes
                self.vocab_lang.set_model(Gtk.StringList.new(["All languages"] + [self._language_label(c) for c in codes]))
                want = getattr(self, "_vocab_lang_current", "")
                self.vocab_lang.set_selected(self._vocab_langs.index(want) if want in self._vocab_langs else 0)
            if hasattr(self, "import_lang"):
                imp_codes = active if active else codes
                self._import_langs = imp_codes
                self.import_lang.set_model(Gtk.StringList.new([self._language_label(c) for c in imp_codes]))
                want = self.settings.get("primary_language", imp_codes[0])
                self.import_lang.set_selected(imp_codes.index(want) if want in imp_codes else 0)
            if hasattr(self, "dataset_lang"):
                self._dataset_langs = codes
                self.dataset_lang.set_model(Gtk.StringList.new([self._language_label(c) for c in codes]))
                want = self.settings.get("primary_language", codes[0])
                self.dataset_lang.set_selected(codes.index(want) if want in codes else 0)
        finally:
            self._loading = False

    def _on_language_toggled(self, code, row):
        if self._loading:
            return
        want = bool(row.get_active())
        cur = list(self.settings.get("languages", ["en"]))
        if want and code not in cur:
            cur = cur + [code]
        elif not want:
            if code not in cur:
                return
            if len(cur) <= 1:
                self._loading = True
                row.set_active(True)
                self._loading = False
                self.toast("At least one language must stay enabled")
                return
            cur = [c for c in cur if c != code]

        def mut(s):
            s["languages"] = cur
            if s.get("primary_language") not in cur:
                s["primary_language"] = cur[0]
        self._apply(mut)
        self._refresh_language_controls()
        self.toast("Languages: " + ", ".join(self._language_label(c) for c in cur))

    def _on_primary_changed(self, row, ps):
        if self._loading:
            return
        sel = row.get_selected()
        if 0 <= sel < len(self._primary_values):
            code = self._primary_values[sel]
            if code != self.settings.get("primary_language"):
                # primary first in the language list
                langs = [code] + [c for c in self.settings.get("languages", []) if c != code]

                def mut(s):
                    s["primary_language"] = code
                    s["languages"] = langs
                self._apply(mut)

    def _on_autostart(self, val):
        try:
            autostart_apply(bool(val))
            self.toast("Startup entry updated" if val else "Autostart removed")
        except Exception as exc:
            self.toast(f"Could not update autostart: {exc}")

    def _update_status(self):
        try:
            summ = self.store.summary()
            words = summ.get("words", 0)
            phrases = summ.get("ngrams", 0)
            text = "On" if self.settings.get("enabled") else "Off"
            if self.settings.get("private_mode") and self.settings.get("enabled"):
                text = "On · private mode"
            self.status_row.set_subtitle(
                f"{text} · {words:,} learned words · {phrases:,} phrases · {summ.get('typing_events', 0):,} typing events")
        except Exception:
            self.status_row.set_subtitle("On" if self.settings.get("enabled") else "Off")

    # 2 ----------------------------------------------------------- Suggestions
    def _page_suggestions(self):
        page = self._make_page("suggestions")
        page.set_description("Independent switches for every kind of help while typing. Changes take effect immediately, in every application.")

        g = self._group("Suggestions")
        g.add(self._sw("Show suggestions", "Display the ranking panel while you type", "show_suggestions"))
        g.add(self._sw("Word autocompletion", "Suggest completions for the word you are typing", "autocomplete"))
        g.add(self._sw("Accept completion with Space", "Space accepts the active inline completion before inserting a space", "accept_completion_on_space"))
        g.add(self._sw("Show completion inline", "Show the remaining characters as uncommitted underlined text; when off, completions require explicit selection", "inline_completion"))
        g.add(self._sw("Next-word predictions", "Suggest likely words after a space; these always need an explicit choice", "next_word_predictions"))
        page.add(g)

        g = self._group("Spelling and corrections")
        g.add(self._sw("Intelligent autocorrection", "Correct misspelled words when confidence and your threshold allow it", "autocorrect"))
        g.add(self._sw("Typo detection", "Fix transpositions, omissions and extra letters", "typo_correction"))
        g.add(self._sw("Accent and diacritic correction", "Restore accents, diacritics, elisions and spelling variants learned from data for any script", "accent_correction"))
        g.add(self._sw("Capitalize suggestions at sentence start", "Display suggestions capitalized after . ! ? or a new line", "auto_capitalize"))
        page.add(g)

        g = self._group("Limits")
        g.add(self._spin("Suggestions shown", "Maximum number of suggestions in the panel", "max_suggestions", 1, 5, 1, 0))

        def get_pct(s):
            return int(round(float(s.get("autocorrect_threshold", 0.72)) * 100))

        def set_pct(s, val):
            s["autocorrect_threshold"] = max(0.05, min(0.99, float(val) / 100.0))

        g.add(self._spin("Autocorrection confidence", "Minimum confidence before a correction is applied automatically",
                         "autocorrect_threshold", 50, 99, 1, 0, getter=get_pct, setter=set_pct))
        page.add(g)

    # 3 ------------------------------------------------------------ Appearance
    def _page_appearance(self):
        page = self._make_page("appearance")
        page.set_description("How the floating suggestion panel looks and where it appears. The preview below updates with your choices.")

        g = self._group("Preview")
        self.preview_holder = Gtk.Box()
        self.preview_holder.set_halign(Gtk.Align.START)
        self.preview_holder.set_margin_top(4)
        self.preview_holder.set_margin_bottom(4)
        g.add(self.preview_holder)
        page.add(g)

        g = self._group("Suggestion panel")
        g.add(self._combo("Placement", "Where the panel sits relative to the text cursor",
                          "panel.position", [("Above the cursor", "above"), ("Below the cursor", "below")]))
        g.add(self._combo("Size", "Text and padding of the suggestion panel",
                          "panel.size", [("Compact", "compact"), ("Normal", "normal"), ("Large", "large")]))
        g.add(self._combo("Inline completion style", "How the uncommitted suffix is shown in the application",
                          "panel.suffix_style", [("Underline", "underline"), ("Double underline", "double"),
                                                 ("Low underline", "low"), ("Grey text", "color")],
                          on_change=self._on_suffix_style_changed))

        self.color_row = Adw.ActionRow()
        self.color_row.set_title("Suffix colour")
        self.color_row.set_subtitle("Used when the inline completion style is Grey text")
        self.color_btn = Gtk.ColorDialogButton()
        self.color_btn.set_dialog(Gtk.ColorDialog())
        rgba = self._hex_to_rgba(str(self.settings["panel"].get("suffix_color", "#7a7a7a")))
        self.color_btn.set_rgba(rgba)
        self.color_btn.set_valign(Gtk.Align.CENTER)
        self.color_btn.connect("notify::rgba", self._on_color_changed)
        self.color_row.add_suffix(self.color_btn)
        g.add(self.color_row)
        self._on_suffix_style_changed(self.settings["panel"].get("suffix_style", "underline"))
        g.add(self._sw("Show next-word predictions after Space",
                      "Keep the panel open with predictions after a word or space", "panel.show_predictions_after_space"))
        page.add(g)

    @staticmethod
    def _hex_to_rgba(hexstr: str):
        try:
            h = str(hexstr).lstrip("#")
            if len(h) != 6:
                raise ValueError
            rgba = Gdk.RGBA()
            if not rgba.parse("#" + h):
                raise ValueError
            return rgba
        except Exception:
            rgba = Gdk.RGBA()
            rgba.parse("#7a7a7a")
            return rgba

    def _on_suffix_style_changed(self, val):
        """The colour picker only applies to the 'Grey text' suffix style."""
        try:
            active = val == "color"
            self.color_row.set_sensitive(active)
            self.color_btn.set_sensitive(active)
        except Exception:
            pass

    def _on_color_changed(self, btn, ps):
        if self._loading:
            return
        rgba = btn.get_rgba()
        hexstr = "#%02x%02x%02x" % (round(rgba.red * 255), round(rgba.green * 255), round(rgba.blue * 255))
        if hexstr != self.settings["panel"].get("suffix_color"):
            self._apply(lambda s: s["panel"].__setitem__("suffix_color", hexstr))
            self._update_preview()

    def _update_preview(self):
        if not hasattr(self, "preview_holder"):
            return
        try:
            panel = self.settings["panel"]
            size = panel.get("size", "normal")
            style = panel.get("suffix_style", "underline")
            color = str(panel.get("suffix_color", "#7a7a7a"))
            above = panel.get("position", "above") == "above"
            child = self.preview_holder.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                self.preview_holder.remove(child)
                child = nxt

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.add_css_class("preview-card")
            card.set_size_request(520, -1)

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            cap = Gtk.Label(label="Typed text with inline completion")
            cap.add_css_class("preview-caption")
            cap.add_css_class("dim-label")
            cap.set_halign(Gtk.Align.START)
            row.append(cap)
            card.append(row)

            entry = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            entry.add_css_class("preview-entry")
            typed = Gtk.Label(label="dev")
            typed.add_css_class("preview-preedit")
            suffix = Gtk.Label(label="elopment")
            suffix.add_css_class("preview-preedit")
            attrs = Pango.AttrList()
            if style == "double":
                attrs.insert(Pango.attr_underline_new(Pango.Underline.DOUBLE))
            elif style == "low":
                attrs.insert(Pango.attr_underline_new(Pango.Underline.LOW))
            elif style == "color":
                rgba = self._hex_to_rgba(color)
                attrs.insert(Pango.attr_foreground_new(int(rgba.red * 65535), int(rgba.green * 65535),
                                                       int(rgba.blue * 65535)))
            else:
                attrs.insert(Pango.attr_underline_new(Pango.Underline.SINGLE))
            suffix.set_attributes(attrs)
            entry.append(typed)
            entry.append(suffix)
            cursor = Gtk.Label(label="▏")
            cursor.add_css_class("preview-caption")
            cursor.add_css_class("dim-label")
            entry.append(cursor)
            card.append(entry)

            bar_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            bar_caption = Gtk.Label(label="Suggested panel — " + ("above the cursor" if above else "below the cursor"))
            bar_caption.add_css_class("preview-caption")
            bar_caption.add_css_class("dim-label")
            bar_caption.set_halign(Gtk.Align.START)
            bar_wrap.append(bar_caption)

            bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
            bar.add_css_class("preview-bar")
            bar.set_halign(Gtk.Align.START)
            for i, w in enumerate(["development", "devil", "device", "developed", "develop"]):
                chip = Gtk.Label(label=w)
                chip.add_css_class("preview-chip")
                chip.add_css_class({"compact": "small", "normal": "medium", "large": "large"}.get(size, "medium"))
                if i == 0:
                    chip.add_css_class("selected")
                bar.append(chip)
            bar_wrap.append(bar)
            card.append(bar_wrap)
            self.preview_holder.append(card)
        except Exception:
            pass

    # 4 ------------------------------------------------------- Learning and privacy
    def _page_learning(self):
        page = self._make_page("learning")
        page.set_description("You decide what is remembered. Learning never stores raw conversations: only word, phrase and correction statistics with timestamps, so any recent window can be undone.")

        g = self._group("Learning")
        g.add(self._sw("Learn from my typing", "Master switch for all personal learning", "learning.enabled"))
        g.add(self._sw("Word frequencies", "Remember words you use and how often", "learning.learn_words"))
        g.add(self._sw("Word combinations and context", "Remember which words follow other words", "learning.learn_context"))
        g.add(self._sw("Corrections I accept", "Remember when a correction was right or rejected", "learning.learn_corrections"))
        g.add(self._sw("Writing style", "Remember capitalization and punctuation habits", "learning.learn_style"))
        history_opts = [("7 days", 7), ("30 days", 30), ("90 days", 90), ("Forever", 0)]
        cur_history = self.settings.get("learning", {}).get("history_days", 30)
        if cur_history not in (7, 30, 90, 0):
            history_opts.insert(0, (f"{cur_history} days", cur_history))
        g.add(self._combo("Keep rollback history", "How long timestamped changes are kept for Forget recent learning",
                          "learning.history_days", history_opts))
        page.add(g)

        g = self._group("Forget recent learning",
                        "Undo everything learned during a recent window — new words, frequency changes, word associations, recent imports and correction preferences. Everything recorded before the window stays untouched.")
        for label, secs in (("Last 5 minutes", 300), ("Last 15 minutes", 900),
                            ("Last 30 minutes", 1800), ("Last 60 minutes", 3600)):
            g.add(self._action(f"Last {secs // 60} minutes", "Restore the model to how it was before this window",
                               "Forget", lambda _b, s=secs, l=f"{secs // 60} minutes": self._forget(s, l)))
        g.add(self._action("Custom duration…", "Choose any period in minutes", "Choose…", self._forget_custom))
        page.add(g)

        g = self._group("Reset")
        g.add(self._action("Reset all learned data", "Remove learned words, phrases and correction preferences. Your personal dictionary and blocked words are kept.",
                           "Reset…", self._reset_learning, destructive=True))
        page.add(g)

    def _forget(self, seconds: int, label: str):
        try:
            res = self.store.forget_recent(seconds=seconds)
            self.store.invalidate_caches()
            events = res.get("events", 0) if isinstance(res, dict) else 0
            self.toast(f"Forgot the last {label}: {events} learning change{'s' if events != 1 else ''} undone")
            self._refresh_after_data_change()
            self._update_status()
        except Exception as exc:
            self.toast(f"Could not forget learning: {exc}")

    def _forget_custom(self, _btn):
        d = Adw.AlertDialog()
        d.set_heading("Forget a custom period")
        d.set_body("Delete all learning recorded during the last…")
        d.add_response("cancel", "Cancel")
        d.add_response("ok", "Forget")
        d.set_default_response("cancel")
        d.set_close_response("cancel")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        spin = Gtk.SpinButton.new_with_range(1, 7 * 24 * 60, 1)
        spin.set_value(10)
        spin.set_halign(Gtk.Align.CENTER)
        lbl = Gtk.Label(label="minutes")
        lbl.add_css_class("dim-label")
        box.append(spin)
        box.append(lbl)
        d.set_extra_child(box)

        def done(dlg, res):
            if res == "ok":
                mins = int(round(spin.get_value()))
                self._forget(mins * 60, f"{mins} minutes")
        d.choose(self, None, done)

    def _reset_learning(self, _btn):
        def go():
            self.store.reset_learning(keep_manual=True, keep_blocked=True)
            self.store.invalidate_caches()
            self.toast("Learned data was reset; your personal dictionary was kept")
            self._refresh_after_data_change()
        self._confirm("Reset all learned data?",
                      "This removes every learned word, phrase and correction preference, including imported training data. Personal dictionary entries and blocked words stay.",
                      "Reset", go)

    # 5 ------------------------------------------------------ Personal dictionary
    def _page_dictionary(self):
        page = self._make_page("dictionary")
        page.set_description("Words you add here are always part of the vocabulary and are never autocorrected away. Blocked words are never suggested, corrected or learned.")

        g = self._group("Language")
        self.dict_lang_row = Adw.ComboRow()
        self.dict_lang_row.set_title("Editing")
        self._dict_langs = ["en"]
        self.dict_lang_row.set_model(Gtk.StringList.new(["English (en)"]))
        self.dict_lang_row.connect("notify::selected", lambda *a: self._refresh_dictionary())
        g.add(self.dict_lang_row)
        page.add(g)

        g = self._group("Personal dictionary", "Add words, names or specialised terminology. They are not part of the standard language dictionary until you add them.")
        self.dict_add = Adw.EntryRow()
        self.dict_add.set_title("Add a word…")
        self.dict_add.set_show_apply_button(False)
        add_btn = Gtk.Button.new_from_icon_name("list-add-symbolic")
        add_btn.set_tooltip_text("Add to personal dictionary")
        add_btn.add_css_class("flat")
        add_btn.set_valign(Gtk.Align.CENTER)
        add_btn.connect("clicked", lambda *a: self._dict_add_word())
        self.dict_add.connect("entry-activated", lambda *a: self._dict_add_word())
        self.dict_add.add_suffix(add_btn)
        g.add(self.dict_add)
        page.add(g)

        g = self._group("My words")
        self.dict_list = self._boxed_list()
        g.add(self.dict_list)
        page.add(g)

        g = self._group("Blocked words", "Permanent exclusion from suggestions, autocorrection and learning — separate from deleting statistics.")
        self.block_add = Adw.EntryRow()
        self.block_add.set_title("Block a word…")
        self.block_add.set_show_apply_button(False)
        bbtn = Gtk.Button.new_from_icon_name("list-add-symbolic")
        bbtn.set_tooltip_text("Block word")
        bbtn.add_css_class("flat")
        bbtn.set_valign(Gtk.Align.CENTER)
        bbtn.connect("clicked", lambda *a: self._block_add_word())
        self.block_add.connect("entry-activated", lambda *a: self._block_add_word())
        self.block_add.add_suffix(bbtn)
        g.add(self.block_add)
        self.block_list = self._boxed_list()
        g.add(self.block_list)
        page.add(g)

        self._refresh_dictionary()
        self._refresh_dynamic_language_combos()

    def _dict_lang(self) -> str:
        langs = getattr(self, "_dict_langs", ["en"])
        sel = int(self.dict_lang_row.get_selected())
        return langs[sel] if 0 <= sel < len(langs) else (langs[0] if langs else "en")

    def _clear_list(self, lb: Gtk.ListBox):
        child = lb.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt

    def _empty_row(self, text: str) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        row.set_selectable(False)
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.add_css_class("dim-label")
        lbl.set_margin_top(10)
        lbl.set_margin_bottom(10)
        lbl.set_margin_start(12)
        lbl.set_margin_end(12)
        row.set_child(lbl)
        return row

    def _simple_item_row(self, title: str, subtitle: str, button_label: str, cb,
                         destructive: bool = False) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.set_hexpand(True)
        t = Gtk.Label(label=title, xalign=0)
        t.add_css_class("vocab-word")
        texts.append(t)
        if subtitle:
            s = Gtk.Label(label=subtitle, xalign=0)
            s.add_css_class("dim-label")
            s.set_wrap(True)
            texts.append(s)
        box.append(texts)
        btn = Gtk.Button(label=button_label)
        btn.set_valign(Gtk.Align.CENTER)
        btn.add_css_class("flat")
        if destructive:
            btn.add_css_class("error")
        btn.connect("clicked", cb)
        box.append(btn)
        row.set_child(box)
        return row

    def _refresh_dictionary(self):
        lang = self._dict_lang()
        # personal words
        self._clear_list(self.dict_list)
        words = sorted(self.store.manual_words(lang), key=str.lower)
        if not words:
            self.dict_list.append(self._empty_row("No personal words yet for this language."))
        for w in words:
            self.dict_list.append(self._simple_item_row(
                w, "", "Remove",
                lambda _b, word=w, l=lang: self._dict_remove_word(l, word)))
        # blocked words
        self._clear_list(self.block_list)
        blocked = sorted(self.store.blocked_set(lang))
        if not blocked:
            self.block_list.append(self._empty_row("No blocked words for this language."))
        for w in blocked:
            self.block_list.append(self._simple_item_row(
                w, "", "Unblock",
                lambda _b, word=w, l=lang: self._block_remove(l, word)))

    def _dict_add_word(self):
        w = self.dict_add.get_text().strip()
        if not w:
            return
        if not _valid_dictionary_word(w):
            self.toast("Use a single word: letters, apostrophes or hyphens only (max 40 characters)")
            return
        lang = self._dict_lang()
        self.store.add_manual_word(lang, w)
        self.store.invalidate_caches()
        self.dict_add.set_text("")
        self._refresh_dictionary()
        self._refresh_after_data_change()
        self.toast(f"Added “{w}” to your {'English' if lang == 'en' else 'French'} dictionary")

    def _dict_remove_word(self, lang, word):
        self.store.remove_manual_word(lang, word)
        self.store.invalidate_caches()
        self._refresh_dictionary()
        self._refresh_after_data_change()

    def _block_add_word(self):
        w = self.block_add.get_text().strip()
        if not w:
            return
        if not _valid_dictionary_word(w):
            self.toast("Use a single word: letters, apostrophes or hyphens only (max 40 characters)")
            return
        lang = self._dict_lang()
        self.store.block_word(lang, w)
        self.store.invalidate_caches()
        self.block_add.set_text("")
        self._refresh_dictionary()
        self._refresh_after_data_change()
        self.toast(f"“{w}” will not be suggested or learned again")

    def _block_remove(self, lang, word):
        self.store.unblock_word(lang, word)
        self.store.invalidate_caches()
        self._refresh_dictionary()
        self._refresh_after_data_change()

    # 6 --------------------------------------------------------- Learned vocabulary
    def _page_vocabulary(self):
        page = self._make_page("vocabulary")
        page.set_description("Everything the assistant has learned or imported, with usage counts and last-used dates. Delete words, reset their statistics or block them permanently — per language.")

        g = self._group("Find")
        self.vocab_search = Adw.EntryRow()
        self.vocab_search.set_title("Search learned words…")
        self.vocab_search.set_show_apply_button(False)
        try:
            self.vocab_search.add_prefix(Gtk.Image.new_from_icon_name("edit-find-symbolic"))
        except Exception:
            pass
        self.vocab_search.connect("changed", lambda *a: self._vocab_search_debounced())
        g.add(self.vocab_search)

        self.vocab_lang = Adw.ComboRow()
        self.vocab_lang.set_title("Language")
        self._vocab_langs = ["", "en"]
        self.vocab_lang.set_model(Gtk.StringList.new(["All languages", "English (en)"]))
        self.vocab_lang.connect("notify::selected", lambda *a: self._refresh_vocab())
        g.add(self.vocab_lang)
        self.vocab_sort = Adw.ComboRow()
        self.vocab_sort.set_title("Sort by")
        self.vocab_sort.set_model(Gtk.StringList.new(["Most recent", "Most used", "Alphabetical", "Most learned"]))
        self.vocab_sort.connect("notify::selected", lambda *a: self._refresh_vocab())
        g.add(self.vocab_sort)
        page.add(g)

        self.vocab_group = self._group("Learned words")
        self.vocab_delete_btn = Gtk.Button(label="Delete selected")
        self.vocab_delete_btn.add_css_class("flat")
        self.vocab_delete_btn.connect("clicked", self._vocab_delete_selected)
        self.vocab_block_btn = Gtk.Button(label="Block selected")
        self.vocab_block_btn.add_css_class("flat")
        self.vocab_block_btn.connect("clicked", self._vocab_block_selected)
        hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hb.append(self.vocab_block_btn)
        hb.append(self.vocab_delete_btn)
        self.vocab_group.set_header_suffix(hb)
        self.vocab_list = self._boxed_list()
        self.vocab_group.add(self.vocab_list)
        self.vocab_more = self._action("", "", "Load more", self._vocab_load_more)
        self.vocab_group.add(self.vocab_more)
        page.add(self.vocab_group)
        self._vocab_debounce_id = None
        self._refresh_vocab()

    def _vocab_params(self):
        q = self.vocab_search.get_text().strip()
        li = int(self.vocab_lang.get_selected())
        vl = getattr(self, "_vocab_langs", ["", "en"])
        lang = vl[li] if 0 <= li < len(vl) else ""
        sort = {0: "recent", 1: "frequency", 2: "alpha", 3: "learned"}.get(self.vocab_sort.get_selected(), "recent")
        return q, lang, sort

    def _vocab_search_debounced(self):
        if self._vocab_debounce_id:
            GLib.source_remove(self._vocab_debounce_id)
        self._vocab_debounce_id = GLib.timeout_add(160, self._vocab_search_fired)

    def _vocab_search_fired(self):
        self._vocab_debounce_id = None
        self._vocab_limit = 200
        self._refresh_vocab()
        return False

    def _vocab_load_more(self, _b=None):
        self._vocab_limit += 200
        self._refresh_vocab()

    def _refresh_vocab(self):
        if not hasattr(self, "vocab_list"):
            return
        q, lang, sort = self._vocab_params()
        self._vocab_checks = []
        self._clear_list(self.vocab_list)
        try:
            rows = self.store.search_vocabulary(q, lang=lang, sort=sort, limit=self._vocab_limit, offset=0)
            total = self.store.vocabulary_count(q, lang=lang)
        except Exception:
            rows, total = [], 0
        self.vocab_group.set_description(
            f"Showing {len(rows):,} of {total:,} words" + (f" matching “{q}”" if q else ""))

        if not rows:
            msg = "Nothing matches your search." if q else (
                "No learned vocabulary yet for this language. Words you type and import will appear here.")
            self.vocab_list.append(self._empty_row(msg))
        for item in rows:
            self.vocab_list.append(self._vocab_row(item))

        self.vocab_more.set_visible(len(rows) < total)
        self.vocab_more.set_title(f"Load more ({len(rows):,} of {total:,})" if total else "")
        self.vocab_group.set_title(f"Learned words ({total:,})" if total else "Learned words")
        self._update_vocab_buttons()

    def _vocab_row(self, item: dict) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(12)
        box.set_margin_end(8)

        chk = Gtk.CheckButton()
        chk.set_valign(Gtk.Align.CENTER)
        chk.connect("toggled", lambda *a: self._update_vocab_buttons())
        box.append(chk)
        self._vocab_checks.append((chk, item["word"], item["lang"]))

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.set_hexpand(True)
        word = item["word"]
        total = int(item.get("total", 0))
        badges = []
        if item.get("manual"):
            badges.append("personal")
        if item.get("blocked"):
            badges.append("blocked")
        badges.append(str(item.get("lang", "")).upper() or "?")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        wlbl = Gtk.Label(label=word, xalign=0)
        wlbl.add_css_class("vocab-word")
        head.append(wlbl)
        for b in badges:
            bl = Gtk.Label(label=b)
            bl.add_css_class("badge")
            bl.add_css_class("dim-label")
            bl.set_valign(Gtk.Align.CENTER)
            head.append(bl)
        texts.append(head)

        if total > 0:
            sub = f"{total:,} use{'s' if total != 1 else ''} · last used {_fmt_when(item.get('last_used', 0))}"
        elif item.get("manual"):
            sub = "Personal dictionary · not used yet"
        else:
            sub = "Blocked" if item.get("blocked") else "No statistics"
        slbl = Gtk.Label(label=sub, xalign=0)
        slbl.add_css_class("dim-label")
        texts.append(slbl)
        box.append(texts)

        lang = item["lang"]
        for label, tip, cb in (
            ("Reset", "Reset learned statistics for this word",
             lambda _b, l=lang, w=word: self._vocab_reset_word(l, w)),
            ("Unblock" if item.get("blocked") else "Block",
             "Remove from blocked words" if item.get("blocked") else "Never suggest or learn this word",
             lambda _b, l=lang, w=word, blocked=bool(item.get("blocked")): self._vocab_toggle_block(l, w, blocked)),
            ("Delete", "Delete this word from learned vocabulary",
             lambda _b, l=lang, w=word: self._vocab_delete_one(l, w)),
        ):
            btn = Gtk.Button(label=label)
            btn.add_css_class("flat")
            btn.set_valign(Gtk.Align.CENTER)
            btn.set_tooltip_text(tip)
            if label == "Delete":
                btn.add_css_class("error")
            btn.connect("clicked", cb)
            box.append(btn)
        row.set_child(box)
        return row

    def _update_vocab_buttons(self):
        n = sum(1 for c, _w, _l in self._vocab_checks if c.get_active())
        self.vocab_delete_btn.set_label(f"Delete selected ({n})" if n else "Delete selected")
        self.vocab_block_btn.set_label(f"Block selected ({n})" if n else "Block selected")
        self.vocab_delete_btn.set_sensitive(n > 0)
        self.vocab_block_btn.set_sensitive(n > 0)

    def _vocab_selected(self):
        return [(w, l) for c, w, l in self._vocab_checks if c.get_active()]

    def _vocab_delete_one(self, lang, word):
        self.store.delete_words(lang, [word], block=False)
        self.store.invalidate_caches()
        self._refresh_vocab()
        self._refresh_after_data_change()
        self.toast(f"Deleted “{word}” from learned vocabulary")

    def _vocab_reset_word(self, lang, word):
        ok = self.store.reset_word_statistics(lang, word)
        self.store.invalidate_caches()
        self._refresh_vocab()
        self._refresh_after_data_change()
        self.toast(f"Reset statistics for “{word}”" if ok else f"No statistics to reset for “{word}”")

    def _vocab_toggle_block(self, lang, word, was_blocked):
        if was_blocked:
            self.store.unblock_word(lang, word)
            self.toast(f"Unblocked “{word}”")
        else:
            self.store.block_word(lang, word)
            self.toast(f"Blocked “{word}” — it will not be suggested or learned")
        self.store.invalidate_caches()
        self._refresh_vocab()
        self._refresh_dictionary()
        self._refresh_after_data_change()

    def _vocab_delete_selected(self, _btn):
        sel = self._vocab_selected()
        if not sel:
            return
        n = len(sel)
        self._confirm(f"Delete {n} selected word{'s' if n != 1 else ''}?",
                      "Their learned statistics and any word associations involving them are removed. Standard dictionary words remain available; this does not block them.",
                      "Delete", lambda: self._delete_bulk(sel, block=False))

    def _vocab_block_selected(self, _btn):
        sel = self._vocab_selected()
        if not sel:
            return
        n = len(sel)
        self._confirm(f"Block {n} selected word{'s' if n != 1 else ''}?",
                      "They are removed from learned statistics and will never be suggested, corrected or learned again. This is a permanent exclusion until you unblock them.",
                      "Block", lambda: self._delete_bulk(sel, block=True))

    def _delete_bulk(self, sel, block: bool):
        by_lang: dict[str, list[str]] = {}
        for w, l in sel:
            by_lang.setdefault(l, []).append(w)
        for l, ws in by_lang.items():
            self.store.delete_words(l, ws, block=block)
        self.store.invalidate_caches()
        self._refresh_vocab()
        self._refresh_dictionary()
        self._refresh_after_data_change()
        self.toast(f"{'Blocked' if block else 'Deleted'} {len(sel)} word{'s' if len(sel) != 1 else ''}")

    # 7 ------------------------------------------------------------- Training data
    def _page_training(self):
        page = self._make_page("training")
        page.set_description("Personalize the prediction engine with your own writing. Use the dataset assistant to create tailored training text with an AI assistant, then import the resulting .txt files — books, documentation, work notes or generated sample text. Importing is incremental and runs in the background.")

        g = self._group("Personalized dataset assistant",
                        "Create a ready-to-copy prompt for ChatGPT or another AI assistant. It interviews you about your languages, work, interests and writing habits, then asks for natural, varied text that matches how this engine learns: word frequencies, 2–4-word context statistics, spelling patterns and capitalization.")
        self.dataset_lang = Adw.ComboRow()
        self.dataset_lang.set_title("Target language")
        self.dataset_lang.set_subtitle("Any added language: the prompt adapts to its script, direction, spacing and casing")
        self._dataset_langs = ["en"]
        self.dataset_lang.set_model(Gtk.StringList.new(["English (en)"]))
        self.dataset_lang.connect("notify::selected", lambda *a: self._refresh_dataset_prompt())
        g.add(self.dataset_lang)

        self.dataset_size = Adw.ComboRow()
        self.dataset_size.set_title("Dataset size")
        self.dataset_size.set_subtitle("Larger files give the engine more examples of each phrase in context")
        self.dataset_size.set_model(Gtk.StringList.new([label for label, _words in SIZE_PRESETS]))
        self.dataset_size.set_selected(1)
        self.dataset_size.connect("notify::selected", lambda *a: self._refresh_dataset_prompt())
        g.add(self.dataset_size)

        self.ds_profession = Adw.EntryRow()
        self.ds_profession.set_title("Profession or field (optional)")
        self.ds_profession.set_show_apply_button(False)
        self.ds_profession.connect("changed", lambda *a: self._refresh_dataset_prompt())
        g.add(self.ds_profession)

        self.ds_interests = Adw.EntryRow()
        self.ds_interests.set_title("Interests, hobbies or topics (optional)")
        self.ds_interests.set_show_apply_button(False)
        self.ds_interests.connect("changed", lambda *a: self._refresh_dataset_prompt())
        g.add(self.ds_interests)

        self.ds_style = Adw.EntryRow()
        self.ds_style.set_title("Writing style or habits (optional)")
        self.ds_style.set_show_apply_button(False)
        self.ds_style.connect("changed", lambda *a: self._refresh_dataset_prompt())
        g.add(self.ds_style)

        self.ds_dialect = Adw.EntryRow()
        self.ds_dialect.set_title("Dialect or regional variety (optional, e.g. Egyptian Arabic, 繁體中文, Canadian French)")
        self.ds_dialect.set_show_apply_button(False)
        self.ds_dialect.connect("changed", lambda *a: self._refresh_dataset_prompt())
        g.add(self.ds_dialect)

        self.ds_conversations = Adw.SwitchRow()
        self.ds_conversations.set_title("Conversations and messages")
        self.ds_conversations.set_subtitle("Chats, replies, email exchanges and short dialogues")
        self.ds_conversations.set_active(True)
        self.ds_conversations.connect("notify::active", lambda *a: self._refresh_dataset_prompt())
        g.add(self.ds_conversations)

        self.ds_professional = Adw.SwitchRow()
        self.ds_professional.set_title("Professional terminology")
        self.ds_professional.set_subtitle("Specialist vocabulary embedded in real sentences")
        self.ds_professional.set_active(True)
        self.ds_professional.connect("notify::active", lambda *a: self._refresh_dataset_prompt())
        g.add(self.ds_professional)

        self.ds_everyday = Adw.SwitchRow()
        self.ds_everyday.set_title("Everyday expressions")
        self.ds_everyday.set_subtitle("Common phrases, practical situations and natural collocations")
        self.ds_everyday.set_active(True)
        self.ds_everyday.connect("notify::active", lambda *a: self._refresh_dataset_prompt())
        g.add(self.ds_everyday)

        self.dataset_prompt_summary = Gtk.Label(label="", xalign=0)
        self.dataset_prompt_summary.add_css_class("dim-label")
        self.dataset_prompt_summary.set_margin_top(6)
        g.add(self.dataset_prompt_summary)

        self.dataset_prompt_view = Gtk.TextView()
        self.dataset_prompt_view.set_editable(False)
        self.dataset_prompt_view.set_cursor_visible(False)
        self.dataset_prompt_view.set_can_focus(False)
        self.dataset_prompt_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.dataset_prompt_view.set_left_margin(10)
        self.dataset_prompt_view.set_right_margin(10)
        self.dataset_prompt_view.set_top_margin(8)
        self.dataset_prompt_view.set_bottom_margin(8)
        self.dataset_prompt_view.add_css_class("prompt-view")
        prompt_scroll = Gtk.ScrolledWindow()
        prompt_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        prompt_scroll.set_min_content_height(240)
        prompt_scroll.set_max_content_height(380)
        prompt_scroll.set_has_frame(True)
        prompt_scroll.set_child(self.dataset_prompt_view)
        g.add(prompt_scroll)

        prompt_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        prompt_actions.set_margin_top(4)
        self.dataset_copy_btn = Gtk.Button.new_with_label("Copy prompt")
        self.dataset_copy_btn.add_css_class("suggested-action")
        self.dataset_copy_btn.set_halign(Gtk.Align.START)
        self.dataset_copy_btn.connect("clicked", self._copy_dataset_prompt)
        prompt_actions.append(self.dataset_copy_btn)
        self.dataset_prompt_status = Gtk.Label(label="", xalign=0)
        self.dataset_prompt_status.add_css_class("dim-label")
        prompt_actions.append(self.dataset_prompt_status)
        g.add(prompt_actions)
        page.add(g)

        g = self._group("How to use the generated file",
                        "The assistant asks for a clean text file that this engine can learn from directly.")
        for title, sub in (
            ("1. Copy the prompt", "Send it to ChatGPT or another AI assistant and answer its questions about your language, work, interests and writing habits."),
            ("2. Save the text as .txt", "Ask the assistant for plain text only, save the reply as a UTF-8 .txt file and keep the text as one document."),
            ("3. Import it here", "Choose the same language above under “Import a text file”, select your .txt file and let the import finish."),
            ("4. Review and remove anytime", "Imported datasets appear below. Removing one rolls back exactly the statistics learned from it."),
        ):
            row = Adw.ActionRow()
            row.set_title(title)
            row.set_subtitle(sub)
            g.add(row)
        page.add(g)
        self._refresh_dataset_prompt()

        g = self._group("Import a text file", "Plain UTF-8 text, any size. A large file is read in small batches; typing stays responsive and partial imports are rolled back if cancelled.")
        self.import_lang = Adw.ComboRow()
        self.import_lang.set_title("Language of the file")
        self._import_langs = ["en"]
        self.import_lang.set_model(Gtk.StringList.new(["English (en)"]))
        g.add(self.import_lang)
        self.import_row = self._action("Choose a .txt file…", "No file selected",
                                       "Choose…", self._choose_import_file)
        g.add(self.import_row)
        self.progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.progress_box.set_margin_top(8)
        self.progress_box.set_margin_bottom(8)
        self.progress_label = Gtk.Label(label="", xalign=0)
        self.progress_label.add_css_class("dim-label")
        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.set_show_text(False)
        self.progress_box.append(self.progress_label)
        self.progress_box.append(self.progress_bar)
        self.progress_box.set_visible(False)
        g.add(self.progress_box)
        self.import_cancel_btn = Gtk.Button.new_with_label("Cancel import")
        self.import_cancel_btn.add_css_class("destructive-action")
        self.import_cancel_btn.set_halign(Gtk.Align.START)
        self.import_cancel_btn.connect("clicked", self._cancel_import)
        self.import_cancel_btn.set_visible(False)
        g.add(self.import_cancel_btn)
        page.add(g)

        g = self._group("Imported datasets", "Removing a dataset undoes the statistics learned from it — including changes to existing word frequencies — without touching anything else.")
        self.dataset_list = self._boxed_list()
        g.add(self.dataset_list)
        page.add(g)
        self._refresh_datasets()
        self._refresh_dynamic_language_combos()
        self._refresh_dataset_prompt()

    def _dataset_lang_code(self) -> str:
        langs = getattr(self, "_dataset_langs", ["en"])
        sel = int(self.dataset_lang.get_selected())
        return langs[sel] if 0 <= sel < len(langs) else (langs[0] if langs else "en")

    def _dataset_prompt_text(self) -> str:
        lang = self._dataset_lang_code()
        idx = max(0, min(len(SIZE_PRESETS) - 1, int(self.dataset_size.get_selected())))
        words = int(SIZE_PRESETS[idx][1])
        try:
            meta = self.store.language_meta(lang)
            prof = self.store.language_profile(lang)
        except Exception:
            meta, prof = {}, {}
        mode = prof.get("mode", "word")
        spaced = False if mode == "continuous" else ("auto" if not prof.get("stats") else True)
        return build_prompt(
            lang=lang,
            target_words=words,
            profession=self.ds_profession.get_text() or "",
            interests=self.ds_interests.get_text() or "",
            style=self.ds_style.get_text() or "",
            include_conversations=bool(self.ds_conversations.get_active()),
            include_professional=bool(self.ds_professional.get_active()),
            include_everyday=bool(self.ds_everyday.get_active()),
            name=str(meta.get("name") or self._language_name(lang)),
            script=str(meta.get("script") or ""),
            direction=str(meta.get("direction") or "auto"),
            spaced=spaced,
            cased="auto",
            dialect=self.ds_dialect.get_text() or "",
        )

    def _refresh_dataset_prompt(self):
        if not hasattr(self, "dataset_prompt_view"):
            return
        try:
            lang = self._dataset_lang_code()
            idx = max(0, min(len(SIZE_PRESETS) - 1, int(self.dataset_size.get_selected())))
            words = int(SIZE_PRESETS[idx][1])
            self.dataset_prompt_summary.set_text(prompt_summary(lang, words, name=self._language_name(lang)))
            self.dataset_prompt_view.get_buffer().set_text(self._dataset_prompt_text())
            self.dataset_prompt_status.set_text("")
        except Exception:
            pass

    def _copy_dataset_prompt(self, _btn=None):
        try:
            text = self._dataset_prompt_text()
            display = self.get_display() or Gdk.Display.get_default()
            clipboard = display.get_clipboard()
            clipboard.set(text)
            self.dataset_prompt_status.set_text("Copied — paste it into your AI assistant")
            self.toast("Dataset prompt copied to the clipboard")
        except Exception as e:
            try:
                self.dataset_prompt_status.set_text(f"Could not copy: {e}")
            except Exception:
                pass
            self.toast("Could not copy the prompt to the clipboard")

    def _choose_import_file(self, _btn):
        if self._import_busy:
            return
        d = Gtk.FileDialog()
        d.set_title("Choose a training text file")
        filt = Gtk.FileFilter()
        filt.set_name("Text files")
        filt.add_pattern("*.txt")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(filt)
        d.set_filters(filters)
        d.set_default_filter(filt)

        def done(dlg, res):
            try:
                f = dlg.open_finish(res)
            except GLib.Error:
                return
            except Exception:
                return
            p = f.get_path()
            if p:
                self._start_import(p)
        d.open(self, None, done)

    def _start_import(self, path: str):
        p = Path(path)
        if not p.is_file():
            self.toast("File not found")
            return
        imp_langs = getattr(self, "_import_langs", ["en"])
        sel = int(self.import_lang.get_selected())
        lang = imp_langs[sel] if 0 <= sel < len(imp_langs) else (imp_langs[0] if imp_langs else "en")
        self._import_busy = True
        self._import_gen += 1
        gen = self._import_gen
        self._import_cancel = threading.Event()
        self.import_row.set_sensitive(False)
        self.import_cancel_btn.set_sensitive(True)
        self.progress_box.set_visible(True)
        self.progress_bar.set_fraction(0.0)
        self.progress_label.set_text(f"Preparing {p.name}…")
        self.import_cancel_btn.set_visible(True)

        def progress_cb(d):
            GLib.idle_add(self._import_progress, gen, dict(d))

        def worker():
            from .importer import import_text_file, ImportCancelled
            st = PersonalStore()
            try:
                res = import_text_file(p, lang, st, progress=progress_cb,
                                       cancel_event=self._import_cancel,
                                       dataset_name=p.name)
                GLib.idle_add(self._import_finished, gen, res, None, p.name)
            except ImportCancelled:
                GLib.idle_add(self._import_finished, gen, None, "cancelled", p.name)
            except Exception as e:
                GLib.idle_add(self._import_finished, gen, None, str(e), p.name)
            finally:
                st.close()
        threading.Thread(target=worker, daemon=True).start()

    def _import_progress(self, gen, d):
        if gen != self._import_gen:
            return False
        try:
            total = max(1, int(d.get("total", 1)))
            done = int(d.get("bytes", 0))
            self.progress_bar.set_fraction(min(1.0, done / total))
            pct = min(100, int(done * 100 / total))
            self.progress_label.set_text(
                f"Importing {d.get('dataset', 'file')} — {pct}% · {int(d.get('tokens', 0)):,} tokens · "
                f"{int(d.get('batch', 0))} batches")
        except Exception:
            pass
        return False

    def _import_finished(self, gen, res, err, name):
        if gen != self._import_gen:
            return False
        self._import_busy = False
        self._import_cancel = None
        self.import_row.set_sensitive(True)
        self.import_cancel_btn.set_visible(False)
        self.import_cancel_btn.set_sensitive(True)
        self.progress_box.set_visible(False)
        if err == "cancelled":
            self.toast(f"Import of {name} cancelled; partial data was rolled back")
        elif err:
            self.toast(f"Import failed: {err}")
        else:
            self.toast(f"Imported {name}: {int(res.get('tokens', 0)):,} tokens in {res.get('seconds', 0)} s")
            self.store.invalidate_caches()
        try:
            self.store.invalidate_caches()
            self._refresh_datasets()
            self._refresh_after_data_change()
        except Exception:
            pass
        return False

    def _cancel_import(self, _btn):
        if self._import_cancel is not None:
            self._import_cancel.set()
            self.progress_label.set_text("Cancelling import and rolling back partial data…")
            self.import_cancel_btn.set_sensitive(False)

    def _refresh_datasets(self):
        if not hasattr(self, "dataset_list"):
            return
        self._clear_list(self.dataset_list)
        try:
            ds = self.store.list_datasets()
        except Exception:
            ds = []
        if not ds:
            self.dataset_list.append(self._empty_row(
                "No imported datasets yet. Choose a .txt file above to personalize the engine."))
            return
        for d in ds:
            sub = (f"{self._language_label(str(d.get('lang', '')))} · "
                   f"{int(d.get('tokens', 0)):,} tokens · {_fmt_bytes(int(d.get('bytes', 0)))} · "
                   f"imported {_fmt_when(int(d.get('imported_at', 0)))}")
            self.dataset_list.append(self._simple_item_row(
                d.get("name", "dataset"), sub, "Remove",
                lambda _b, did=d["id"], nm=d.get("name", ""): self._remove_dataset(did, nm),
                destructive=True))

    def _remove_dataset(self, did, name):
        def go():
            def worker():
                try:
                    st = PersonalStore()
                    try:
                        res = st.remove_dataset(did)
                    finally:
                        st.close()
                    GLib.idle_add(self._dataset_removed, res, None, name)
                except Exception as e:
                    GLib.idle_add(self._dataset_removed, None, str(e), name)
            threading.Thread(target=worker, daemon=True).start()
        self._confirm(f"Remove “{name}”?",
                      "All statistics learned from this dataset are rolled back, including its contributions to existing word frequencies. Other imported datasets and your typed learning are kept.",
                      "Remove", go)

    def _dataset_removed(self, res, err, name):
        self.store.invalidate_caches()
        self._refresh_datasets()
        self._refresh_after_data_change()
        if err:
            self.toast(f"Could not remove dataset: {err}")
        else:
            self.toast(f"Removed “{name}” and rolled back its learning")
        return False

    # 8 ------------------------------------------------------------ Applications
    def _page_applications(self):
        page = self._make_page("applications")
        page.set_description("Decide where the assistant may help. Password and PIN fields are always protected and are never learned from, regardless of this list.")

        g = self._group("Assistance rule")
        g.add(self._combo("Where to assist", "Listed applications are excluded, or, in whitelist mode, are the only ones assisted",
                          "exclusions.mode", [("Everywhere except listed applications", "blacklist"),
                                              ("Only in listed applications", "whitelist")]))
        g.add(self._sw("Exclude terminal fields", "IBus can mark a field as a terminal; assistance stays off there", "exclusions.exclude_terminals"))
        page.add(g)

        g = self._group("Applications", "Match by application ID (for example org.gnome.Nautilus) or window class (for example code). Terminals and code editors are listed by default.")
        self.app_add = Adw.EntryRow()
        self.app_add.set_title("Add an excluded or allowed application…")
        self.app_add.set_show_apply_button(False)
        ab = Gtk.Button.new_from_icon_name("list-add-symbolic")
        ab.set_tooltip_text("Add application")
        ab.add_css_class("flat")
        ab.set_valign(Gtk.Align.CENTER)
        ab.connect("clicked", lambda *a: self._app_add_item())
        self.app_add.connect("entry-activated", lambda *a: self._app_add_item())
        self.app_add.add_suffix(ab)
        g.add(self.app_add)
        self.app_list = self._boxed_list()
        g.add(self.app_list)
        page.add(g)
        self._refresh_app_list()

    def _refresh_app_list(self):
        self._clear_list(self.app_list)
        apps = list(self.settings["exclusions"].get("apps", []))
        if not apps:
            self.app_list.append(self._empty_row("No applications listed."))
        for a in apps:
            self.app_list.append(self._simple_item_row(a, "", "Remove",
                                                       lambda _b, app=a: self._app_remove(app)))
        mode = self.settings["exclusions"].get("mode", "blacklist")
        self.app_add.set_title("Add an application ID or window class…" if mode == "blacklist"
                               else "Add an application to allow…")

    def _app_add_item(self):
        val = self.app_add.get_text().strip()
        if not val:
            return
        cur = list(self.settings["exclusions"].get("apps", []))
        if any(a.lower() == val.lower() for a in cur):
            self.toast("That application is already listed")
            return
        cur.append(val)
        self._set_value("exclusions.apps", cur)
        self.app_add.set_text("")
        self._refresh_app_list()

    def _app_remove(self, app):
        cur = [a for a in self.settings["exclusions"].get("apps", []) if a != app]
        self._set_value("exclusions.apps", cur)
        self._refresh_app_list()

    # 9 --------------------------------------------------------- Shortcuts
    def _page_shortcuts(self):
        page = self._make_page("shortcuts")
        page.set_description("Global shortcuts are handled by the input engine itself, so they work in every application on X11 and Wayland. They only consume the exact chords below; all other keys pass through unchanged.")

        g = self._group("Keyboard shortcuts")
        g.add(self._sw("Enable global shortcuts", "The toggle and private-mode chords stay available even while assistance is off", "shortcuts.enabled"))
        self.sc_toggle = Adw.EntryRow()
        self.sc_toggle.set_title("Toggle assistant")
        self.sc_toggle.set_text(str(self.settings["shortcuts"].get("toggle", "")))
        self.sc_toggle.set_show_apply_button(True)
        self.sc_toggle.connect("apply", lambda *a: self._entry_row_apply(self.sc_toggle, "shortcuts.toggle"))
        self.sc_toggle.connect("entry-activated", lambda *a: self._entry_row_apply(self.sc_toggle, "shortcuts.toggle"))
        g.add(self.sc_toggle)
        self.sc_private = Adw.EntryRow()
        self.sc_private.set_title("Toggle private typing mode")
        self.sc_private.set_text(str(self.settings["shortcuts"].get("private", "")))
        self.sc_private.set_show_apply_button(True)
        self.sc_private.connect("apply", lambda *a: self._entry_row_apply(self.sc_private, "shortcuts.private"))
        self.sc_private.connect("entry-activated", lambda *a: self._entry_row_apply(self.sc_private, "shortcuts.private"))
        g.add(self.sc_private)
        g.set_description("Accelerator syntax: modifiers in angle brackets followed by a key — for example &lt;Control&gt;&lt;Alt&gt;g. Press Enter or the apply button to save.")
        page.add(g)

        g = self._group("Tray")
        g.add(self._sw("Show system tray indicator", "When the desktop has a system tray (XFCE, KDE, MATE, Cinnamon…)", "tray.enabled"))
        page.add(g)

        g = self._group("Command line")
        cli_row = Adw.ActionRow()
        cli_row.set_title("gboard toggle / gboard private toggle")
        cli_row.set_subtitle("Useful for desktop custom shortcut bindings, scripts and Wayland compositors that prefer client shortcuts.")
        g.add(cli_row)
        page.add(g)

    # 10 ----------------------------------------------------------- Advanced
    def _page_advanced(self):
        page = self._make_page("advanced")
        page.set_description("Fine-tuning for power users. The defaults work well for most people.")

        g = self._group("Suggestion engine")
        g.add(self._spin("Standard dictionary weight", "Lower this to favour your own vocabulary over the base dictionary",
                         "advanced.base_weight", 0.0, 5.0, 0.1, 1))
        g.add(self._spin("Personal vocabulary boost", "How strongly words you use or added are preferred",
                         "advanced.personal_boost", 0.0, 10.0, 0.5, 1))
        g.add(self._spin("Recency half-life", "Days after which a word's extra weight halves",
                         "advanced.recency_half_life_days", 1.0, 90.0, 1.0, 0))
        g.add(self._spin("Minimum prefix length for completion", "Characters needed before showing an inline completion",
                         "advanced.min_word_length_completion", 1, 6, 1, 0))
        g.add(self._spin("Maximum candidates to consider", "Larger search depth can improve suggestions for big personalized vocabularies",
                         "advanced.max_candidates", 12, 200, 4, 0))
        page.add(g)

        g = self._group("Suggestion panel", "On X11 the assistant draws its own floating panel above or below the caret and never takes focus. On Wayland it uses the desktop's IBus candidate popup. Automatic picks the right one.")
        g.add(self._combo("Rendering", "Automatic is recommended; Native always uses the IBus popup",
                          "panel.mode", [("Automatic", "auto"), ("Custom overlay (X11 only)", "custom"),
                                         ("Native IBus popup", "native")]))
        page.add(g)

        g = self._group("Personal language model", "The model contains learned statistics, personal dictionary entries, blocked words and imported datasets. Export it as a backup or to move to another computer.")
        g.add(self._action("Export personal model…", "Save a portable copy of your learned language model", "Export…", self._export_model))
        g.add(self._action("Import personal model…", "Replace the current personal model with a previously exported one", "Import…", self._import_model))
        page.add(g)

        g = self._group("Settings")
        g.add(self._action("Reset settings to defaults", "Restore every preference on these pages. Learned vocabulary and personal words are not touched.",
                           "Reset…", self._reset_settings, destructive=True))
        page.add(g)

        g = self._group("About")
        about = Adw.ActionRow()
        about.set_title("Gboard for Linux")
        about.set_subtitle("Local, private, language-agnostic typing assistant for IBus — English by default, any language from .txt imports")
        g.add(about)
        pathrow = Adw.ActionRow()
        pathrow.set_title("Personal data")
        pathrow.set_subtitle(str(paths.data_dir()))
        pathrow.set_subtitle_selectable(True)
        g.add(pathrow)
        page.add(g)

    def _export_model(self, _btn):
        def chosen(f, path=None, err=None):
            if f is not None:
                path = f.get_path()
            if not path:
                return
            try:
                self.store.export_to(path)
                self.toast(f"Personal model exported to {os.path.basename(path)}")
            except Exception as exc:
                self.toast(f"Export failed: {exc}")

        def start():
            d = Gtk.FileDialog()
            d.set_title("Export personal language model")
            d.set_initial_name("gboard-model.gboard")
            filt = Gtk.FileFilter()
            filt.set_name("Gboard personal model (*.gboard)")
            filt.add_pattern("*.gboard")
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(filt)
            d.set_filters(filters)
            d.set_default_filter(filt)

            def done(dlg, res):
                try:
                    f = dlg.save_finish(res)
                except GLib.Error:
                    return
                except Exception:
                    return
                chosen(f)
            d.save(self, None, done)
        start()

    def _import_model(self, _btn):
        def go():
            def choose():
                d = Gtk.FileDialog()
                d.set_title("Import personal language model")
                filt = Gtk.FileFilter()
                filt.set_name("Gboard personal model (*.gboard)")
                filt.add_pattern("*.gboard")
                filters = Gio.ListStore.new(Gtk.FileFilter)
                filters.append(filt)
                d.set_filters(filters)
                d.set_default_filter(filt)

                def done(dlg, res):
                    try:
                        f = dlg.open_finish(res)
                    except GLib.Error:
                        return
                    except Exception:
                        return
                    path = f.get_path()
                    if not path:
                        return
                    try:
                        self.store.import_from(path)
                        self.store.invalidate_caches()
                        self.toast("Personal model imported")
                        self._refresh_after_data_change()
                    except Exception as exc:
                        self.toast(f"Import failed: {exc}")
                d.open(self, None, done)
            choose()
        self._confirm("Replace your personal language model?",
                      "Importing a personal model replaces the current learned words, phrases, correction preferences, personal dictionary, blocked words and imported datasets.",
                      "Import", go)
        # Note: choose() opens the file dialog after confirmation without showing
        # the action until a file is picked; nothing is overwritten before that.

    def _reset_settings(self, _btn):
        def go():
            config.save_settings(config.DEFAULTS)
            self.settings = config.load_settings()
            self._mtime = self._settings_mtime()
            self._loading = True
            self._sync_all_controls()
            self._loading = False
            self._refresh_language_controls()
            self._refresh_app_list()
            self._refresh_dictionary()
            self._update_preview()
            self._update_status()
            self.toast("Settings restored to defaults")
        self._confirm("Reset settings to defaults?",
                      "All switches, appearance, shortcuts and exclusions return to their default values. Your learned vocabulary, personal dictionary and imported data are kept.",
                      "Reset", go)

    def _sync_all_controls(self):
        for row, key in self._switches:
            try:
                row.set_active(bool(self._get(key)))
            except Exception:
                pass
        for row, key, values in self._combos:
            try:
                cur = self._get(key)
                if key == "learning.history_days" and cur not in values:
                    opts = [(f"{cur} days", cur), ("7 days", 7), ("30 days", 30), ("90 days", 90), ("Forever", 0)]
                    values[:] = [v for _, v in opts]
                    row.set_model(Gtk.StringList.new([lbl for lbl, _ in opts]))
                idx = next((i for i, v in enumerate(values) if v == cur), 0)
                row.set_selected(idx)
            except Exception:
                pass
        for row, key, getter, setter in self._spins:
            try:
                row.set_value(float(getter(self.settings) if getter else self._get(key)))
            except Exception:
                pass
        try:
            self.sc_toggle.set_text(str(self.settings["shortcuts"].get("toggle", "")))
            self.sc_private.set_text(str(self.settings["shortcuts"].get("private", "")))
        except Exception:
            pass
        try:
            rgba = self._hex_to_rgba(str(self.settings["panel"].get("suffix_color", "#7a7a7a")))
            self.color_btn.set_rgba(rgba)
            self._on_suffix_style_changed(self.settings["panel"].get("suffix_style", "underline"))
        except Exception:
            pass
        self._refresh_language_controls()

    def _poll_external(self):
        try:
            mt = self._settings_mtime()
            if mt != self._mtime:
                self.settings = config.load_settings()
                self._mtime = mt
                self._loading = True
                self._sync_all_controls()
                self._loading = False
                self._refresh_language_controls()
                self._refresh_app_list()
                self._update_preview()
                self._update_status()
        except Exception:
            pass
        return True

    def _refresh_after_data_change(self):
        self._refresh_dict_if_needed()
        self._refresh_vocab_if_needed()
        if hasattr(self, "dataset_list"):
            self._refresh_datasets()
        self._update_status()

    def _refresh_dict_if_needed(self):
        if hasattr(self, "dict_list"):
            self._refresh_dictionary()

    def _refresh_vocab_if_needed(self):
        if hasattr(self, "vocab_list"):
            self._refresh_vocab()


class ConfigApp(Adw.Application):
    def __init__(self, start_page=None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.start_page = start_page
        self.win = None

    def do_activate(self):
        if self.win is None:
            self.win = ConfigWindow(self, self.start_page)
        self.win.present()


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="gboard-gui")
    ap.add_argument("--page", default=os.environ.get("GBOARD_GUI_PAGE"))
    argv_in = sys.argv[1:] if argv is None else argv
    args, rest = ap.parse_known_args(argv_in)
    ok = Gtk.init_check()
    if not ok:
        sys.stderr.write("gboard: cannot open the configuration window (no display)\n")
        return 1
    app = ConfigApp(args.page)
    return int(app.run([sys.argv[0], *rest]) or 0)


if __name__ == "__main__":
    sys.exit(main())

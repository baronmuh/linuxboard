from __future__ import annotations

from .common import *  # noqa: F401,F403
from .assistant import AssistantPages
from .suggestions import SuggestionsPages
from .appearance import AppearancePages
from .learning import LearningPages
from .dictionary import DictionaryPages
from .vocabulary import VocabularyPages
from .training import TrainingPages
from .applications import ApplicationsPages
from .shortcuts_advanced import ShortcutsAdvancedPages
from .update import UpdatePages


class ConfigWindow(AssistantPages, SuggestionsPages, AppearancePages, LearningPages, DictionaryPages, VocabularyPages, TrainingPages, ApplicationsPages, ShortcutsAdvancedPages, UpdatePages, Adw.ApplicationWindow):
    def __init__(self, app, start_page: str | None = None):
        super().__init__(application=app, title="LinuxBoard")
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
        self._update_preview()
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


    def _build(self):
        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        self.split = Adw.NavigationSplitView()
        self.split.set_min_sidebar_width(215)
        self.split.set_max_sidebar_width(235)
        self.toasts.set_child(self.split)

        side_tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        hb.set_title_widget(Adw.WindowTitle(title="LinuxBoard", subtitle="Typing assistant"))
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
        self.sidebar_page = Adw.NavigationPage(child=side_tv, title="LinuxBoard")
        self.split.set_sidebar(self.sidebar_page)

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
            ("update", "Updates", "software-update-symbolic"),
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
        elif name == "update":
            self._refresh_update_page()
        self._update_status()


    def _make_page(self, name: str) -> Adw.PreferencesPage:
        idx, title, _icon = next((i, t, ic) for i, (n, t, ic) in enumerate(self._page_list) if n == name)
        page = Adw.PreferencesPage()
        self._pages[name] = (idx, title, page)
        self.stack.add_named(page, name)
        return page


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
        self._page_update()
        self._page_advanced()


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
    ap = argparse.ArgumentParser(prog="linuxboard-gui")
    ap.add_argument("--page", default=os.environ.get("LINUXBOARD_GUI_PAGE"))
    argv_in = sys.argv[1:] if argv is None else argv
    args, rest = ap.parse_known_args(argv_in)
    ok = Gtk.init_check()
    if not ok:
        sys.stderr.write("linuxboard: cannot open the configuration window (no display)\n")
        return 1
    app = ConfigApp(args.page)
    return int(app.run([sys.argv[0], *rest]) or 0)


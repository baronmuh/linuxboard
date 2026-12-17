from __future__ import annotations

from .common import *  # noqa: F401,F403


class AssistantPages:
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


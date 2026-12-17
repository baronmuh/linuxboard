from __future__ import annotations

from .common import *  # noqa: F401,F403


class TrainingPages:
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
            from ...importer import import_text_file, ImportCancelled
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


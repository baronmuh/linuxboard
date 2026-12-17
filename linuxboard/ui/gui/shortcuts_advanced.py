from __future__ import annotations

from .common import *  # noqa: F401,F403


class ShortcutsAdvancedPages:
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
        cli_row.set_title("linuxboard toggle / linuxboard private toggle")
        cli_row.set_subtitle("Useful for desktop custom shortcut bindings, scripts and Wayland compositors that prefer client shortcuts.")
        g.add(cli_row)
        page.add(g)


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
        about.set_title("LinuxBoard")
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
            d.set_initial_name("linuxboard-model.linuxboard")
            filt = Gtk.FileFilter()
            filt.set_name("LinuxBoard personal model (*.linuxboard)")
            filt.add_pattern("*.linuxboard")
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
                filt.set_name("LinuxBoard personal model (*.linuxboard)")
                filt.add_pattern("*.linuxboard")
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


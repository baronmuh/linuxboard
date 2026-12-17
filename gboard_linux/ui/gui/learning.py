from __future__ import annotations

from .common import *  # noqa: F401,F403


class LearningPages:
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


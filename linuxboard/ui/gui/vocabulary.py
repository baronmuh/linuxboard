from __future__ import annotations

from .common import *  # noqa: F401,F403


class VocabularyPages:
    def _page_vocabulary(self):
        page = self._make_page("vocabulary")
        page.set_description("Search and manage the words LinuxBoard has learned.")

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
        wlbl.set_ellipsize(Pango.EllipsizeMode.END)
        wlbl.set_tooltip_text(word)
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
        actions = Gtk.MenuButton(icon_name="view-more-symbolic")
        actions.set_tooltip_text(f"Actions for {word}")
        actions.set_valign(Gtk.Align.CENTER)
        actions.add_css_class("flat")
        popover = Gtk.Popover()
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        popover.set_child(menu)
        actions.set_popover(popover)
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
            def activate_action(button, callback=cb):
                popover.popdown()
                callback(button)
            btn.connect("clicked", activate_action)
            menu.append(btn)
        box.append(actions)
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


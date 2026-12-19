from __future__ import annotations

from .common import *  # noqa: F401,F403


class DictionaryPages:
    def _page_dictionary(self):
        page = self._make_page("dictionary")
        group = self._group("Vocabulary")
        group.add(self._navigation_action("Learned words", "Search, inspect or remove words LinuxBoard learned", "vocabulary"))
        page.add(group)
        page.set_description("Add words to keep or block words you never want suggested.")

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


    def _refresh_dictionary(self):
        lang = self._dict_lang()
        self._clear_list(self.dict_list)
        words = sorted(self.store.manual_words(lang), key=str.lower)
        if not words:
            self.dict_list.append(self._empty_row("No personal words yet for this language."))
        for w in words:
            self.dict_list.append(self._simple_item_row(
                w, "", "Remove",
                lambda _b, word=w, l=lang: self._dict_remove_word(l, word)))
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
            self.toast("Use a single word, including native accents or connectors (max 40 characters)")
            return
        lang = self._dict_lang()
        self.store.add_manual_word(lang, w)
        self.store.invalidate_caches()
        self.dict_add.set_text("")
        self._refresh_dictionary()
        self._refresh_after_data_change()
        self.toast(f"Added “{w}” to the {self._language_label(lang)} dictionary")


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
            self.toast("Use a single word, including native accents or connectors (max 40 characters)")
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


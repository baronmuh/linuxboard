from __future__ import annotations

from .common import *  # noqa: F401,F403


class SuggestionsPages:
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


from __future__ import annotations

from .common import *  # noqa: F401,F403


class SuggestionsPages:
    def _page_suggestions(self):
        page = self._make_page("suggestions")
        page.set_description("Choose the help you need while typing.")

        g = self._group("Suggestions")
        g.add(self._sw("Show suggestions", "Display the ranking panel while you type", "show_suggestions"))
        g.add(self._sw("Word autocompletion", "Suggest completions for the word you are typing", "autocomplete"))
        g.add(self._sw("Next-word predictions", "Suggest likely words after a space; these always need an explicit choice", "next_word_predictions"))
        page.add(g)

        g = self._group("Spelling and corrections")
        g.add(self._sw("Intelligent autocorrection", "Correct misspelled words when confidence and your threshold allow it", "autocorrect"))
        details = Adw.ExpanderRow(title="Correction options")
        details.add_row(self._sw("Fix typos", "Correct missing, extra or swapped letters", "typo_correction"))
        details.add_row(self._sw("Restore accents", "Use learned spelling and diacritics", "accent_correction"))
        details.add_row(self._sw("Capitalize sentence starts", "", "auto_capitalize"))
        g.add(details)
        page.add(g)

        g = self._group("Fine-tune typing")
        completion_options = Adw.ExpanderRow(title="Completion options")
        completion_options.add_row(self._sw("Accept completion with Space", "", "accept_completion_on_space"))
        completion_options.add_row(self._sw("Show completion inline", "", "inline_completion"))
        g.add(completion_options)
        g.add(self._spin("Suggestions shown", "Maximum number of suggestions in the panel", "max_suggestions", 1, 5, 1, 0))

        def get_pct(s):
            return int(round(float(s.get("autocorrect_threshold", 0.72)) * 100))

        def set_pct(s, val):
            s["autocorrect_threshold"] = max(0.05, min(0.99, float(val) / 100.0))

        g.add(self._spin("Autocorrection confidence", "Minimum confidence before a correction is applied automatically",
                         "autocorrect_threshold", 50, 99, 1, 0, getter=get_pct, setter=set_pct))
        page.add(g)


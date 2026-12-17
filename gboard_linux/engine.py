"""Framework-independent typing session (the IME state machine).

The IBus adapter feeds key events and surrounding/content-type updates into a
``TypingSession`` and renders the returned UI state (preedit text, completion
suffix, candidate list, selection highlight).  Keeping the state machine free
of IBus/GTK lets the exact same logic be exercised by unit tests and a headless
integration harness.
"""
from __future__ import annotations

import re
import time
import unicodedata
from typing import Any

from .prediction import PredictionEngine
from .store import PersonalStore
from .tokenizer import (normalize_apostrophes, split_words_prefix, tokenize, trailing_token_len,
                        SENTENCE_END as TOKEN_SENTENCE_END, BOUNDARY_PUNCT as TOKEN_BOUNDARY_PUNCT,
                        OPENING_PUNCT as TOKEN_OPENING_PUNCT, CLOSING_PUNCT as TOKEN_CLOSING_PUNCT,
                        CONNECTORS, is_letter, is_mark, is_cased)

BOUNDARY_PUNCT = set(TOKEN_BOUNDARY_PUNCT)
SENTENCE_END = set(TOKEN_SENTENCE_END)
WORD_EXTRA = set(CONNECTORS)
# Fields where predictive text and autocorrection get in the way: numbers,
# phone numbers, URLs and e-mail addresses are edited literally.  IBus reports
# these through InputPurpose; passing keys straight through also avoids adding
# trailing spaces or capitalising domain/filename fragments.
NON_PROSE_PURPOSES = {"NUMBER", "DIGITS", "PHONE", "URL", "EMAIL"}
# Trailing word immediately before the caret (letters/digits joined by
# apostrophes or hyphens). Used for in-place suggestions while editing an
# already committed word.
_TRAILING_WORD_RE = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*$", re.UNICODE)
_EMPTY_SUGGESTION = {"candidates": [], "active_completion": None, "active_correction": None}
_OPENING_PUNCT = set(TOKEN_OPENING_PUNCT)
_CLOSING_PUNCT = set(TOKEN_CLOSING_PUNCT)


class TypingSession:
    def __init__(self, store: PersonalStore, settings: dict, predict: PredictionEngine | None = None,
                 primary: str | None = None, now_fn=None):
        self.store = store
        self.settings = settings
        self.predict = predict or PredictionEngine(store)
        self.primary = primary or settings.get("primary_language", "en")
        self._now = now_fn or time.time
        # gate inputs
        self.purpose = "FREE_FORM"
        self.hint = 0
        self.private_hint = False
        self.app_excluded = False
        self.pending_dead_combining: str | None = None
        self.pending_dead_spacing = ""
        self.pending_dead_visual = ""
        self.active = True
        self.learning_allowed = True
        self._update_gate()
        # composition state
        self.buffer = ""
        self.context_words: list[str] = []
        self.sentence_start = True
        self.sentence_len = 0
        self.selection_mode = False
        self.selected_index = -1
        self.candidates: list[dict] = []
        self._suggestion: dict = dict(_EMPTY_SUGGESTION)
        self.preedit = ""
        self.preedit_visible = False
        self.suffix_len = 0
        self.lookup_visible = False
        self._last_surrounding: tuple[str, int, int] | None = None
        # In-place editing of an already committed word at the caret (e.g.
        # "maman" -> Backspace twice -> suggestions for "mam").  The word stays
        # in the application; suggestions are rendered only in the panel and an
        # accepted choice replaces exactly len(edit_word) characters before the
        # caret via IBus DeleteSurroundingText + CommitText.
        self.edit_word: str = ""
        self._edit_pending = False
        self._edit_dirty = False

    # ------------------------------------------------------------------- gate
    def _update_gate(self) -> None:
        s = self.settings
        lang_ok = bool(s.get("enabled", True))
        sensitive = self.purpose in ("PASSWORD", "PIN") or self.private_hint
        terminal_excluded = self.purpose == "TERMINAL" and s.get("exclusions", {}).get("exclude_terminals", True)
        excluded = self.app_excluded or terminal_excluded or self.purpose in NON_PROSE_PURPOSES
        self.active = bool(lang_ok and not sensitive and not excluded)
        self.learning_allowed = bool(
            self.active and s.get("learning", {}).get("enabled", True) and not s.get("private_mode", False)
        )
        if not self.active:
            # Drop displayed results immediately so a sensitive/excluded field can
            # never keep showing stale suggestions from the previous context.
            self.candidates = []
            self.selection_mode = False
            self.selected_index = -1
            self.lookup_visible = False
            self.preedit = ""
            self.preedit_visible = False
            self.suffix_len = 0

    def update_settings(self, settings: dict) -> None:
        self.settings = settings
        self.primary = settings.get("primary_language", self.primary)
        self._update_gate()

    def set_content_type(self, purpose: str, hint: int = 0, private_hint: bool = False) -> None:
        self.purpose = purpose or "FREE_FORM"
        self.hint = hint
        self.private_hint = bool(private_hint)
        self._update_gate()
        if not self.active and (self.buffer or self.selection_mode):
            # Entering a password/PIN/private or terminal-excluded field must
            # never carry an in-progress word into it; discard it silently.
            sensitive = self.purpose in ("PASSWORD", "PIN") or self.private_hint or self.purpose == "TERMINAL"
            if sensitive:
                self.discard()
            else:
                self._abandon_composition()

    def set_app_excluded(self, excluded: bool) -> None:
        self.app_excluded = bool(excluded)
        self._update_gate()
        if not self.active and (self.buffer or self.selection_mode):
            self._abandon_composition()

    def deactivate(self) -> None:
        """Called when the global toggle disables assistance mid-composition."""
        self._update_gate()
        self._abandon_composition()

    def _abandon_composition(self) -> None:
        """Commit whatever has been typed as raw text, drop all UI."""
        commit = None
        if self.buffer:
            commit = self.buffer
            self._learn_commit(self.buffer, typed=self.buffer, context=list(self.context_words),
                               lang=self.predict.guess_lang(self.buffer, self.context_words,
                                                            list(self.settings.get("languages", ["en"])), self.primary))
            tok = self._context_token(self.buffer)
            if tok:
                self.context_words = (self.context_words + [tok])[-4:]
            self.sentence_len += 1
            self.sentence_start = False
        self.buffer = ""
        self.selection_mode = False
        self.selected_index = -1
        self.candidates = []
        self.lookup_visible = False
        self.preedit = ""
        self.preedit_visible = False
        self.suffix_len = 0
        self.edit_word = ""
        self._edit_pending = False
        self._edit_dirty = False
        self._last_commit_hint = commit

    def take_abandon_commit(self) -> str | None:
        c = getattr(self, "_last_commit_hint", None)
        self._last_commit_hint = None
        return c

    # -------------------------------------------------------------- UI state
    def ui(self) -> dict:
        cands = self.candidates if (self.lookup_visible and self.active) else []
        return {
            "active": self.active,
            "preedit": self.preedit if self.active else "",
            "preedit_visible": bool(self.preedit_visible and self.active),
            "suffix_len": self.suffix_len if self.active else 0,
            "candidates": [dict(c) for c in cands],
            "lookup_visible": bool(self.lookup_visible and cands and self.active),
            "selection": bool(self.selection_mode and self.active),
            "selected": self.selected_index if (self.selection_mode and self.active) else -1,
            "buffer": self.buffer,
            "context": list(self.context_words),
            "sentence_start": self.sentence_start,
            "editing_word": self.edit_word,
        }

    def _result(self, consume: bool, commit: str | None = None) -> dict:
        return {"consume": bool(consume), "commit": commit, "ui": self.ui()}

    # ------------------------------------------------------- in-place editing
    def _token_mode(self) -> str:
        """Tokenization mode for surrounding context, learned per language."""
        try:
            return "continuous" if any(self.predict.is_continuous(l) for l in self._langs()) else "word"
        except Exception:
            return "word"

    def _use_continuous_mode(self) -> bool:
        try:
            return bool(self.predict.is_continuous(self.primary or "en"))
        except Exception:
            return False

    def _caret_word_context(self, text: str, cursor: int, anchor: int | None = None):
        """Classify the caret relative to a committed word/token before it.

        Returns (kind, word, prefix) where kind is selection, boundary, mid or
        end.  Uses Unicode grapheme/token rules rather than ASCII letters.
        """
        if anchor is not None and cursor != anchor:
            return "selection", "", text[:cursor]
        before = text[:cursor]
        after = text[cursor:]
        mode = self._token_mode()
        n = trailing_token_len(before, mode=mode)
        if not n:
            return "boundary", "", before
        word = before[len(before) - n:]
        prefix = before[:len(before) - n]
        nxt = after[:1]
        if nxt and (is_letter(nxt) or is_mark(nxt) or nxt.isdigit() or nxt in WORD_EXTRA):
            return "mid", word, prefix
        return "end", word, prefix

    def _set_context_from_prefix(self, prefix: str) -> None:
        words, sstart = self._derive_context(prefix, len(prefix))
        self.context_words = words
        self.sentence_len = len(words)
        self.sentence_start = sstart

    def _hide_suggestions(self) -> None:
        self.selection_mode = False
        self.selected_index = -1
        self.candidates = []
        self.lookup_visible = False
        self.preedit = ""
        self.preedit_visible = False
        self.suffix_len = 0
        self._suggestion = dict(_EMPTY_SUGGESTION)

    def _leave_edit_mode(self) -> None:
        self.edit_word = ""
        self._edit_pending = False
        self._edit_dirty = False
        self._hide_suggestions()

    def _refresh_edit_suggestions(self) -> None:
        if not self.active or not self.edit_word:
            self._hide_suggestions()
            return
        sug = self.predict.suggest(self.edit_word, list(self.context_words),
                                   self.sentence_start, self.settings, self.primary)
        if not self.settings.get("show_suggestions", True):
            # Edit-mode suggestions are only visible in the panel (no inline
            # preedit can be shown without duplicating the committed word), so
            # hiding the panel also disables automatic acceptance.
            sug = dict(_EMPTY_SUGGESTION)
        self._suggestion = sug
        self.selection_mode = False
        self.selected_index = -1
        self.candidates = list(sug.get("candidates", []))
        self.lookup_visible = bool(self.candidates) and bool(self.settings.get("show_suggestions", True))
        self._compute_preedit()

    def _begin_edit_context(self, word: str, prefix: str, dirty: bool = False) -> None:
        self.edit_word = word
        self._edit_pending = False
        self._edit_dirty = bool(dirty)
        self._set_context_from_prefix(prefix)
        self._refresh_edit_suggestions()

    def _note_local_insert(self, text: str) -> None:
        """Apply our expected insertion to the cached surrounding snapshot.

        Used only for keys we pass through while editing in place, so a rapid
        next key sees the same context the application has even if its
        surrounding-text signal has not arrived yet.
        """
        if not text or self._last_surrounding is None:
            return
        t, c, a = self._last_surrounding
        if c != a:
            return
        self._last_surrounding = (t[:c] + text + t[c:], c + len(text), c + len(text))

    def _note_local_backspace(self) -> None:
        if self._last_surrounding is None:
            return
        t, c, a = self._last_surrounding
        if c != a or c <= 0:
            return
        self._last_surrounding = (t[:c - 1] + t[c:], c - 1, c - 1)

    def note_commit(self, text: str, delete_before: int = 0) -> None:
        """Adapter callback: we deleted ``delete_before`` chars and committed ``text``."""
        if self._last_surrounding is None:
            return
        t, c, a = self._last_surrounding
        if c != a:
            return
        start = max(0, c - max(0, int(delete_before)))
        new_text = text or ""
        new_cursor = start + len(new_text)
        self._last_surrounding = (t[:start] + new_text + t[c:], new_cursor, new_cursor)

    def _expect_backspace_context(self):
        """Predict the caret word after the application deletes one character."""
        if self._last_surrounding is None:
            return None
        text, cursor, anchor = self._last_surrounding
        if cursor != anchor or cursor <= 0:
            return None
        new_text = text[:cursor - 1] + text[cursor:]
        kind, word, prefix = self._caret_word_context(new_text, cursor - 1, cursor - 1)
        deleted_word_char = (is_letter(text[cursor - 1]) or is_mark(text[cursor - 1])
                             or text[cursor - 1].isdigit() or text[cursor - 1] in WORD_EXTRA)
        return kind, word, prefix, new_text, cursor - 1, deleted_word_char

    # -------------------------------------------------------------- context
    def _derive_context(self, text: str, cursor: int) -> tuple[list[str], bool]:
        before = text[:cursor]
        # Context never bleeds across a sentence boundary or a line break: the
        # n-gram model uses <s> start markers, so previous-sentence words must
        # not masquerade as the current sentence's context.
        boundary = -1
        for i in range(len(before) - 1, -1, -1):
            ch = before[i]
            if ch in SENTENCE_END or ch == "\n":
                boundary = i
                break
        segment = before[boundary + 1:] if boundary >= 0 else before
        words, _ends = split_words_prefix(segment, 4, mode=self._token_mode())
        stripped = before.rstrip(" \t")
        # Opening/closing quotes and brackets around the end do not change
        # whether the previous sentence ended: `"`, `(Hello.)` and `Hello. "`
        # are all sentence starts for suggestion capitalization.
        while stripped and stripped[-1] in _CLOSING_PUNCT:
            stripped = stripped[:-1].rstrip(" \t")
        while stripped and stripped[-1] in _OPENING_PUNCT:
            stripped = stripped[:-1].rstrip(" \t")
        if not stripped or stripped.endswith("\n") or stripped[-1] in SENTENCE_END:
            sstart = True
        else:
            sstart = False
        return words, sstart

    def sync_surrounding(self, text: str, cursor: int, anchor: int) -> str | None:
        """Native surrounding-text update.  Returns text to commit if the user
        moved the caret while a composition was in progress.

        When no composition is active this also classifies the caret: at a word
        boundary predictions are shown normally; inside a committed word the
        panel is suppressed (accepting a prediction there would inject text in
        the middle of a word); at the end of a word reached by Backspace or
        continuing to type, in-place suggestions are offered for that word.
        """
        key = (text, cursor, anchor)
        if self._last_surrounding == key:
            return None
        old = self._last_surrounding
        self._last_surrounding = key
        commit = None
        if old is not None and self.buffer:
            # The surrounding text is reported without the preedit, so any
            # change while composing means the caret/selection moved.
            commit = self.buffer
            raw = self.buffer
            self._learn_commit(raw, typed=raw, context=list(self.context_words),
                               lang=self.predict.guess_lang(raw, self.context_words,
                                                            list(self.settings.get("languages", ["en"])), self.primary))
            tok = self._context_token(raw)
            if tok:
                self.context_words = (self.context_words + [tok])[-4:]
            self.sentence_len += 1
            self.buffer = ""
            self.selection_mode = False
            self._clear_dead()
            self.edit_word = ""
            self._edit_pending = False
            self._edit_dirty = False
            self.candidates = []
            self.lookup_visible = False
            self.preedit = ""
            self.preedit_visible = False
            self.suffix_len = 0
            self._suggestion = dict(_EMPTY_SUGGESTION)
        if self.buffer:
            words, sstart = self._derive_context(text, cursor)
            if words != self.context_words:
                self.context_words = words
                self.sentence_len = len(words)
            self.sentence_start = sstart
            return commit

        # No active composition: classify the caret against committed text.
        if cursor != anchor:
            if self.edit_word:
                self._leave_edit_mode()
            self._edit_pending = False
            self._hide_suggestions()
            words, sstart = self._derive_context(text, cursor)
            self.context_words = words
            self.sentence_len = len(words)
            self.sentence_start = sstart
            return commit

        kind, word, prefix = self._caret_word_context(text, cursor, anchor)
        if kind == "mid":
            if self.edit_word:
                self._leave_edit_mode()
            self._edit_pending = False
            self._set_context_from_prefix(prefix)
            self._hide_suggestions()
            return commit

        if kind == "end":
            if self.edit_word or self._edit_pending:
                was_dirty = self._edit_dirty if self.edit_word else True
                self._edit_pending = False
                self._begin_edit_context(word, prefix, dirty=was_dirty)
            else:
                # Caret resting at the end of an existing word (mouse/arrow
                # navigation): do not offer next-word predictions that would be
                # inserted directly after the word without a space.
                self._set_context_from_prefix(prefix)
                self._hide_suggestions()
            return commit

        # At a word boundary (start of text, whitespace or punctuation).
        if self.edit_word:
            self._leave_edit_mode()
        self._edit_pending = False
        words, sstart = self._derive_context(text, cursor)
        context_changed = words != self.context_words or sstart != self.sentence_start
        if words != self.context_words:
            self.context_words = words
            self.sentence_len = len(words)
        self.sentence_start = sstart
        if not text:
            # A cleared/empty field should stay quiet instead of popping up
            # generic start-of-sentence predictions.
            self._hide_suggestions()
            return commit
        if context_changed and self.active and not self.selection_mode:
            # The application edited committed text (Space/Backspace, a mouse
            # edit, …): refresh next-word predictions for the new context.
            if text[:cursor].endswith(" "):
                self._refresh_after_space()
            else:
                self._refresh()
        return commit

    def discard(self) -> None:
        """Drop an in-progress composition without committing or learning it.

        Used on focus-out and on entering a sensitive field: an IBus
        commit_text emitted from a focus-out handler can be routed by the
        daemon to whatever widget gained focus (observed with GTK4 switching
        to a password entry), which would leak the unfinished word into the
        password field.  The raw text was still only a visual preedit in the
        old field, so nothing is removed from the application either.
        """
        self.buffer = ""
        self.selection_mode = False
        self.selected_index = -1
        self.candidates = []
        self.lookup_visible = False
        self.preedit = ""
        self.preedit_visible = False
        self.suffix_len = 0
        self._clear_dead()
        self._suggestion = dict(_EMPTY_SUGGESTION)
        self._last_surrounding = None
        self._last_commit_hint = None
        self.edit_word = ""
        self._edit_pending = False
        self._edit_dirty = False

    def reset(self) -> str | None:
        """Reset from the application (caret move inside the field): preserve typed text."""
        commit = None
        if self.buffer and self.active:
            commit = self._commit_raw_word(self.buffer)
        self.buffer = ""
        self.selection_mode = False
        self.selected_index = -1
        self.candidates = []
        self.lookup_visible = False
        self.preedit = ""
        self.preedit_visible = False
        self.suffix_len = 0
        self._clear_dead()
        self._suggestion = dict(_EMPTY_SUGGESTION)
        self._last_surrounding = None
        self.edit_word = ""
        self._edit_pending = False
        self._edit_dirty = False
        return commit

    def focus_out(self) -> str | None:
        """Leaving the field: never commit an uncommitted word to the next one."""
        self.discard()
        self.context_words = []
        self.sentence_start = True
        self.sentence_len = 0
        return None

    # -------------------------------------------------------------- refresh
    def _langs(self) -> list[str]:
        langs = [str(l) for l in self.settings.get("languages", ["en"]) if isinstance(l, str) and l]
        return langs or ["en"]

    def _refresh(self, keep_selection: bool = False) -> None:
        """Recompute suggestions and UI presentation from buffer + context."""
        if not self.active:
            self.candidates = []
            self.lookup_visible = False
            self.preedit = ""
            self.preedit_visible = False
            self.suffix_len = 0
            return
        langs = self._langs()
        # strip anything that is not word-like from the buffer for lookup
        self._suggestion = self.predict.suggest(self.buffer, list(self.context_words),
                                                self.sentence_start, self.settings, self.primary)
        cands = list(self._suggestion.get("candidates", []))
        if not self.settings.get("show_suggestions", True):
            cands = []
        if not keep_selection:
            self.selection_mode = False
            self.selected_index = -1
        if self.selection_mode:
            if not cands:
                self.selection_mode = False
                self.selected_index = -1
            else:
                self.selected_index = max(0, min(self.selected_index, len(cands) - 1))
        self.candidates = cands
        self.lookup_visible = bool(cands) and bool(self.settings.get("show_suggestions", True))
        self._compute_preedit()

    def _refresh_after_space(self) -> None:
        """Refresh predictions after a space, honouring the panel preference."""
        if self.settings.get("panel", {}).get("show_predictions_after_space", True):
            self._refresh()
            return
        self._suggestion = dict(_EMPTY_SUGGESTION)
        self.candidates = []
        self.lookup_visible = False
        self.selection_mode = False
        self.selected_index = -1
        self._compute_preedit()

    def _compute_preedit(self) -> None:
        if not self.active:
            self.preedit = ""
            self.preedit_visible = False
            self.suffix_len = 0
            return
        if self.edit_word and not self.buffer:
            # The word being edited is already committed in the application;
            # showing a preedit here would duplicate it visually.
            self.preedit = ""
            self.preedit_visible = False
            self.suffix_len = 0
            return
        if self.pending_dead_combining and not self.selection_mode:
            visual = self.pending_dead_visual or self.pending_dead_spacing
            self.preedit = self.buffer + visual
            self.suffix_len = len(visual)
            self.preedit_visible = bool(self.preedit)
            return
        if self.selection_mode and 0 <= self.selected_index < len(self.candidates):
            c = self.candidates[self.selected_index]
            text = c.get("text") or c.get("word") or ""
            if c.get("kind") == "completion" and c.get("word", "").lower().startswith(self.buffer.lower()) \
                    and len(text) >= len(self.buffer):
                self.preedit = text
                self.suffix_len = len(text) - len(self.buffer)
            else:
                self.preedit = text
                self.suffix_len = len(text)
            self.preedit_visible = bool(self.preedit)
            return
        if self.buffer:
            ac = self._suggestion.get("active_completion") if self.settings.get("inline_completion", True) else None
            if ac and self.settings.get("autocomplete", True) and self.settings.get("inline_completion", True) \
                    and ac.get("text", "").lower().startswith(self.buffer.lower()):
                self.preedit = ac["text"]
                self.suffix_len = max(0, len(ac["text"]) - len(self.buffer))
            else:
                self.preedit = self.buffer
                self.suffix_len = 0
            self.preedit_visible = True
        else:
            self.preedit = ""
            self.preedit_visible = False
            self.suffix_len = 0

    # -------------------------------------------------------------- learning
    def _ctx_for_next(self, context: list[str], k: int) -> str:
        if len(context) >= k:
            c = context[-k:]
        else:
            c = ["<s>"] * (k - len(context)) + context
        return " ".join(c)

    def learning_enabled(self) -> bool:
        return bool(self.learning_allowed)

    @staticmethod
    def _context_token(word: str) -> str:
        """Normalise a committed token for learning/context.

        Surrounding straight/typographic apostrophes and hyphens are quotation
        punctuation (e.g. 'hello'), not part of the word.
        """
        w = (word or "").lower().strip("'-’")
        return w if any(ch.isalnum() for ch in w) else ""

    def _learn_commit(self, word: str, typed: str, context: list[str], lang: str,
                      correction: tuple[str, str, int] | None = None,
                      style: dict[str, int] | None = None,
                      surface: str | None = None) -> None:
        """Record one committed word as a reversible learning event."""
        if not self.learning_enabled() or not word:
            return
        lrn = self.settings.get("learning", {})
        w = self._context_token(word)
        if not w:
            return
        blocked = self.store.blocked_set(lang)
        if w in blocked:
            return
        payload: dict[str, Any] = {}
        if lrn.get("learn_words", True):
            payload["w"] = {w: 1}
        if lrn.get("learn_style", True) or lrn.get("learn_words", True):
            obs = surface if surface is not None else (typed or word)
            payload["k"] = {w: [1 if obs[:1].isupper() else 0, 1]}
        if lrn.get("learn_context", True):
            n = []
            for ord_ in (2, 3, 4):
                n.append([ord_, self._ctx_for_next(context, ord_ - 1), w, 1])
            payload["n"] = n
            if len(context) >= 2:
                payload["a"] = [[context[-2], w, 1]]
        if correction and lrn.get("learn_corrections", True) and self.learning_allowed:
            wrong, right, delta = correction
            payload["c"] = [[wrong.lower(), right.lower(), int(delta)]]
        if lrn.get("learn_style", True):
            st = {"words": 1}
            if typed[:1].isupper():
                st["capitalized_words"] = 1
            if style:
                for k, v in style.items():
                    st[k] = st.get(k, 0) + int(v)
            payload["s"] = st
        try:
            self.store.apply_typing_update(lang, payload, ts=int(self._now()))
        except Exception:
            # Learning must never break typing; keep the composition alive.
            return
        self.predict.invalidate()

    def _record_sentence_end(self, punct: str, lang: str | None = None) -> None:
        if not self.learning_enabled():
            return
        lrn = self.settings.get("learning", {})
        if not lrn.get("learn_style", True):
            return
        if self.sentence_len <= 0:
            return
        style = {"sentences": 1, "sentence_words": int(self.sentence_len)}
        if "?" in punct:
            style["questions"] = 1
            style["periods"] = 1
        elif "!" in punct:
            style["exclamations"] = 1
            style["periods"] = 1
        else:
            style["periods"] = 1
        lang = lang or self.predict.context_lang(self.context_words, self._langs(), self.primary)
        try:
            self.store.apply_typing_update(lang, {"s": style}, ts=int(self._now()))
        except Exception:
            return
        self.predict.invalidate()

    def _finish_word_state(self, word: str, typed: str = "", lang: str | None = None,
                           correct_punct: str | None = None, extra_style: dict | None = None) -> None:
        """Update list context/sentence counters after a word is committed.
        Does not record learning: callers handle that with _learn_commit."""
        tok = self._context_token(word)
        if tok:
            self.context_words = (self.context_words + [tok])[-4:]
        self.sentence_len += 1
        self.sentence_start = False
        self.buffer = ""
        self.selection_mode = False
        self.selected_index = -1

    # -------------------------------------------------------------- commits
    def _commit_raw_word(self, raw: str, record: bool = True) -> str:
        langs = self._langs()
        lang = self.predict.guess_lang(raw, self.context_words, langs, self.primary)
        if record:
            self._learn_commit(raw, typed=raw, context=list(self.context_words), lang=lang)
        self._finish_word_state(raw, raw, lang)
        return raw

    def _simple_reset_ui(self) -> None:
        self.buffer = ""
        self.selection_mode = False
        self.selected_index = -1
        self.candidates = []
        self.lookup_visible = False
        self.preedit = ""
        self.preedit_visible = False
        self.suffix_len = 0
        self.edit_word = ""
        self._edit_pending = False
        self._edit_dirty = False
        self._suggestion = dict(_EMPTY_SUGGESTION)
        self._clear_dead()

    def _clear_dead(self) -> None:
        self.pending_dead_combining = None
        self.pending_dead_spacing = ""
        self.pending_dead_visual = ""

    # ------------------------------------------------------------ dead keys
    def handle_dead(self, combining: str, spacing: str, visual: str = "") -> dict:
        """Handle an XKB dead key (dead_acute, dead_circumflex, dead_cedilla…)."""
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.edit_word:
            self._leave_edit_mode()
        if self.selection_mode:
            self.selection_mode = False
            self.selected_index = -1
        # A second dead key flushes the first as its spacing form.
        if self.pending_dead_combining:
            if self.pending_dead_spacing:
                self.buffer += self.pending_dead_spacing
            self._clear_dead()
        self.pending_dead_combining = combining
        self.pending_dead_spacing = spacing
        self.pending_dead_visual = visual or spacing
        self.candidates = []
        self.lookup_visible = False
        self._compute_preedit()
        return self._result(True)

    def _commit_with_correction(self, punct: str, allow_completion: bool = True) -> dict:
        """Called when buffer is non-empty and a sentence/clause boundary key
        (space or punctuation) is pressed."""
        langs = self._langs()
        sug = self._suggestion
        active_comp = None
        if allow_completion and self.settings.get("autocomplete", True) \
                and self.settings.get("accept_completion_on_space", True):
            active_comp = sug.get("active_completion")
        active_corr = None
        if self.settings.get("autocorrect", True):
            active_corr = self.predict.accept_autocorrect(sug.get("active_correction"), self.settings)
        typed = self.buffer
        context_before = list(self.context_words)
        lang = None
        if active_comp is not None:
            word = active_comp["word"]
            lang = active_comp.get("lang")
            display = active_comp["text"]
            self._learn_commit(word, typed=typed, context=context_before, lang=lang,
                               style={"completions_accepted": 1}, surface=display)
        elif active_corr is not None:
            word = active_corr["word"]
            lang = active_corr.get("lang")
            display = active_corr["text"]
            self._learn_commit(word, typed=typed, context=context_before, lang=lang,
                               correction=(typed, word, 1), style={"corrections_accepted": 1},
                               surface=display)
        else:
            word = typed
            lang = self.predict.guess_lang(typed, context_before, langs, self.primary)
            display = typed
            self._learn_commit(word, typed=typed, context=context_before, lang=lang, surface=display)
        self._finish_word_state(word, typed, lang)
        self._simple_reset_ui()
        return {"word": word, "display": display, "lang": lang, "typed": typed}

    # --------------------------------------------------------------- keys
    def handle_char(self, ch: str) -> dict:
        if not self.active:
            self._update_gate()
            return self._result(False)
        ch = normalize_apostrophes(ch)
        if not ch:
            return self._result(False)
        if self.pending_dead_combining:
            combining = self.pending_dead_combining
            spacing = self.pending_dead_spacing
            composed = None
            if ch.isalpha():
                norm = unicodedata.normalize("NFC", ch + combining)
                if len(norm) == 1 and norm != ch:
                    composed = norm
            self._clear_dead()
            if composed is None:
                if spacing:
                    self.buffer += spacing
            else:
                ch = composed
        is_word_ch = (is_letter(ch) or ch.isdigit() or ch in WORD_EXTRA
                      or (is_mark(ch) and bool(self.buffer or self.edit_word)))
        if self.edit_word:
            if is_word_ch:
                # Continue/edit an existing committed word in place: let the
                # application insert the character and update suggestions for
                # the new word without any preedit duplication.
                self.edit_word += ch
                self.selection_mode = False
                self.selected_index = -1
                self._edit_dirty = True
                self._note_local_insert(ch)
                self._refresh_edit_suggestions()
                return self._result(False)
            # Punctuation/symbol ends the in-place edit and is handled natively.
            self._leave_edit_mode()
            return self._handle_punct(ch)
        if not self.buffer and is_word_ch and self._last_surrounding is not None:
            t, cur, anc = self._last_surrounding
            if cur == anc:
                kind, word, prefix = self._caret_word_context(t, cur, anc)
                if kind == "end" and word:
                    # Typing at the end of an existing word extends that word;
                    # pass the key through and suggest for the combined word.
                    self.edit_word = word + ch
                    self._edit_pending = False
                    self._edit_dirty = True
                    self._set_context_from_prefix(prefix)
                    self._note_local_insert(ch)
                    self._refresh_edit_suggestions()
                    return self._result(False)
                if kind == "mid":
                    # Editing inside a word: literal pass-through, no
                    # suggestions that could be injected mid-word.
                    self._hide_suggestions()
                    return self._result(False)
        if is_word_ch and not self.buffer and not self.edit_word and is_letter(ch) \
                and not is_cased(ch) and self.predict.is_continuous(self.primary):
            # Continuous-script token (Han/Kana/Thai/...): commit the grapheme
            # immediately without a separating space, learn it, and show
            # learned next-grapheme predictions from the new context.
            tok = ch.lower()
            context_before = list(self.context_words)
            langs = self._langs()
            lang = self.predict.guess_lang(tok, context_before, langs, self.primary)
            self._learn_commit(tok, typed=tok, context=context_before, lang=lang, surface=ch)
            self._finish_word_state(tok, tok, lang)
            self._simple_reset_ui()
            self._note_local_insert(ch)
            self._refresh_after_space()
            return self._result(True, ch)
        if is_word_ch:
            if self.selection_mode:
                self.selection_mode = False
                self.selected_index = -1
            # Auto-capitalisation is presentational: it capitalises suggestions
            # and completions at sentence start (display_word with cap_start),
            # but never changes characters the user actually typed.  Declining
            # a suggestion therefore preserves the user's lowercase text.
            if ch in "'’" and not self.buffer:
                # Leading apostrophe (French elision typing) starts a word.
                ch = "'"
            self.buffer += ch
            self.selected_index = -1
            self._refresh()
            return self._result(True)
        # Punctuation / symbols
        return self._handle_punct(ch)

    def _handle_punct(self, ch: str) -> dict:
        is_boundary = ch in BOUNDARY_PUNCT
        if self.buffer:
            if is_boundary:
                # Autocorrection applies before punctuation, but automatic word
                # completion is only accepted by Space or an explicit choice.
                info = self._commit_with_correction(ch, allow_completion=False)
                commit = info["display"] + ch
                sent_end = ch in SENTENCE_END
                if sent_end:
                    # sentence style is recorded on the word commit's counters
                    self._record_sentence_end(ch, info.get("lang"))
                    self.context_words = []
                    self.sentence_start = True
                    self.sentence_len = 0
                    self._refresh()
                else:
                    self._refresh()
                return self._result(True, commit)
            else:
                # Non-boundary symbol: commit the typed word untouched and let
                # the application insert the symbol itself.
                raw = self.buffer
                commit = self._commit_raw_word(raw, record=True)
                self._simple_reset_ui()
                self.sentence_start = False
                self._last_surrounding = None
                return self._result(False, commit)
        # empty buffer
        if is_boundary:
            if ch in SENTENCE_END:
                self._record_sentence_end(ch)
                self.context_words = []
                self.sentence_len = 0
                self.sentence_start = True
                self._refresh()
            # For punctuation typed with no word composing, the application
            # inserts it; refresh predictions for the new context.
            return self._result(False)
        self._simple_reset_ui()
        return self._result(False)

    def handle_space(self) -> dict:
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.selection_mode:
            return self._accept_selected(add_space=True)
        if self.pending_dead_combining:
            if self.pending_dead_spacing:
                self.buffer += self.pending_dead_spacing
            self._clear_dead()
        if self.edit_word:
            sug = self._suggestion
            active_comp = sug.get("active_completion") if self.settings.get("autocomplete", True) \
                and self.settings.get("accept_completion_on_space", True) \
                and self.settings.get("inline_completion", True) else None
            active_corr = self.predict.accept_autocorrect(sug.get("active_correction"), self.settings) \
                if self.settings.get("autocorrect", True) else None
            if active_comp is not None:
                return self._commit_edit_choice(active_comp, add_space=True)
            if active_corr is not None:
                return self._commit_edit_choice(active_corr, add_space=True)
            # No automatic choice: leave the committed word alone and let the
            # application insert a normal Space.  Update predictions as if the
            # word had just been committed.
            word = self.edit_word
            context_before = list(self.context_words)
            lang = self.predict.guess_lang(word, context_before,
                                           list(self.settings.get("languages", ["en"])), self.primary)
            if self._edit_dirty:
                # Only record a new observation when the user actually changed
                # the word; deleting and restoring a trailing space must not
                # inflate word frequencies.
                self._learn_commit(word, typed=word, context=context_before, lang=lang)
            self.edit_word = ""
            self._edit_pending = False
            self._edit_dirty = False
            self._simple_reset_ui()
            tok = self._context_token(word)
            if tok:
                self.context_words = (context_before + [tok])[-4:]
            self.sentence_len += 1
            self.sentence_start = False
            self._note_local_insert(" ")
            self._refresh_after_space()
            return self._result(False)
        if not self.buffer:
            # Normal space: refresh predictions for the context (the application
            # inserts the space itself).  If the caret is not at a word boundary,
            # wait for the application's surrounding update instead of showing
            # predictions for a context that is about to change.
            if self._last_surrounding is not None:
                t, cur, anc = self._last_surrounding
                kind, _, _ = self._caret_word_context(t, cur, anc)
                if kind != "boundary":
                    self._hide_suggestions()
                    return self._result(False)
            self._refresh_after_space()
            return self._result(False)
        sug = self._suggestion
        active_comp = sug.get("active_completion") if self.settings.get("autocomplete", True) \
            and self.settings.get("accept_completion_on_space", True) else None
        active_corr = self.predict.accept_autocorrect(sug.get("active_correction"), self.settings) \
            if self.settings.get("autocorrect", True) else None
        if active_comp is not None or active_corr is not None:
            info = self._commit_with_correction(" ")
            self._refresh_after_space()  # next-word predictions for the new context
            return self._result(True, info["display"] + " ")
        # No change to the word: commit typed text together with the space.
        # Committing the space ourselves (instead of letting the toolkit insert
        # it after an engine-side commit) keeps the caret/selection state sane
        # in GTK4's GtkText and produces identical text in the application.
        raw = self.buffer
        self._commit_raw_word(raw, record=True)
        self._simple_reset_ui()
        self.sentence_start = False
        self._refresh_after_space()  # predictions after the space; preedit stays hidden
        return self._result(True, raw + " ")

    def handle_backspace(self) -> dict:
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.pending_dead_combining:
            self._clear_dead()
            self._refresh()
            return self._result(True)
        if self.selection_mode:
            self.selection_mode = False
            self.selected_index = -1
            self._compute_preedit()
            self.lookup_visible = bool(self.candidates)
            return self._result(True)
        if self.buffer:
            self.buffer = self.buffer[:-1]
            self._refresh()
            return self._result(True)
        # No active composition: editing committed text.
        if self.edit_word:
            self._edit_pending = False
            self._edit_dirty = True
            self.edit_word = self.edit_word[:-1]
            self._note_local_backspace()
            if self.edit_word:
                self._refresh_edit_suggestions()
            else:
                self._leave_edit_mode()
                if self._last_surrounding is not None:
                    t, c, _a = self._last_surrounding
                    words, sstart = self._derive_context(t, c)
                    self.context_words = words
                    self.sentence_len = len(words)
                    self.sentence_start = sstart
                    if not t:
                        self._hide_suggestions()
                    elif t[:c].endswith(" "):
                        self._refresh_after_space()
                    else:
                        self._hide_suggestions()
            return self._result(False)
        self._edit_pending = False
        ctx = self._expect_backspace_context()
        if ctx is not None:
            kind, word, prefix, new_text, new_cursor, deleted_word_char = ctx
            if kind == "end" and word:
                # Backspace moved the caret into an existing word: keep the
                # word in the application, offer in-place suggestions for the
                # shortened form and let the application delete the character.
                self._last_surrounding = (new_text, new_cursor, new_cursor)
                self._begin_edit_context(word, prefix, dirty=deleted_word_char)
                return self._result(False)
            if kind == "mid":
                self._set_context_from_prefix(prefix)
                self._hide_suggestions()
                self._last_surrounding = (new_text, new_cursor, new_cursor)
                return self._result(False)
            if kind == "selection":
                self._hide_suggestions()
                return self._result(False)
            # Deleting at a boundary (space/start): let the surrounding update
            # reconcile; keep the cached text current for the next key.
            self._edit_pending = False
            self._last_surrounding = (new_text, new_cursor, new_cursor)
        # Let the application delete committed text, then keep context-aware
        # predictions up to date (for example after removing an extra space).
        self.selection_mode = False
        self.selected_index = -1
        self._clear_dead()
        after_space = False
        if self._last_surrounding is not None:
            text, cursor, _anchor = self._last_surrounding
            after_space = text[:cursor].endswith(" ")
        if after_space:
            self._refresh_after_space()
        elif ctx is None:
            self._refresh()
        else:
            self._hide_suggestions()
        return self._result(False)

    def handle_tab(self) -> dict:
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.pending_dead_combining:
            if self.pending_dead_spacing:
                self.buffer += self.pending_dead_spacing
            self._clear_dead()
        if self.candidates and self.lookup_visible:
            if self.selection_mode:
                self.selected_index = (self.selected_index + 1) % len(self.candidates)
            else:
                self.selection_mode = True
                self.selected_index = 0
            self._compute_preedit()
            return self._result(True)
        return self._leave_composition_for_navigation()

    def handle_escape(self) -> dict:
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.pending_dead_combining:
            self._clear_dead()
            self._compute_preedit()
            return self._result(True)
        if self.selection_mode:
            self.selection_mode = False
            self.selected_index = -1
            self._compute_preedit()
            return self._result(True)
        # Outside selection mode: keep typed text, let Escape do its normal job.
        if self.buffer:
            # Record rejection of a proposed correction when the user escapes.
            ac = self._suggestion.get("active_correction")
            recorded = False
            if ac and self.settings.get("autocorrect", True):
                langs = self._langs()
                lang = ac.get("lang") or self.predict.guess_lang(self.buffer, self.context_words, langs, self.primary)
                self._learn_commit(self.buffer, typed=self.buffer, context=list(self.context_words), lang=lang,
                                   correction=(self.buffer, ac["word"], -1))
                recorded = self.learning_enabled()
            raw = self.buffer
            self._commit_raw_word(raw, record=not recorded)
            self._simple_reset_ui()
            return self._result(False, raw)
        self._simple_reset_ui()
        self._last_surrounding = None
        return self._result(False)

    def handle_arrow(self, direction: str) -> dict:
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.pending_dead_combining:
            if self.pending_dead_spacing:
                self.buffer += self.pending_dead_spacing
            self._clear_dead()
        if self.selection_mode and self.candidates:
            delta = -1 if direction in ("up", "left") else 1
            self.selected_index = max(0, min(len(self.candidates) - 1, self.selected_index + delta))
            self._compute_preedit()
            return self._result(True)
        return self._leave_composition_for_navigation()

    def handle_enter(self) -> dict:
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.selection_mode:
            return self._accept_selected(add_space=False)
        if self.pending_dead_combining:
            if self.pending_dead_spacing:
                self.buffer += self.pending_dead_spacing
            self._clear_dead()
        if self.buffer:
            # Newline/search submit: preserve typed text untouched, no auto-change.
            raw = self.buffer
            self._commit_raw_word(raw, record=True)
            self._simple_reset_ui()
            self.sentence_start = True
            self.context_words = []
            self.sentence_len = 0
            self._last_surrounding = None
            return self._result(False, raw)
        self._simple_reset_ui()
        self.sentence_start = True
        self.context_words = []
        self.sentence_len = 0
        return self._result(False)

    def handle_other(self) -> dict:
        """Unhandled keys (function keys, dead keys, etc.)."""
        if not self.active:
            self._update_gate()
            return self._result(False)
        if self.pending_dead_combining:
            if self.pending_dead_spacing:
                self.buffer += self.pending_dead_spacing
            self._clear_dead()
        if self.buffer:
            raw = self.buffer
            self._commit_raw_word(raw, record=True)
            self._simple_reset_ui()
            return self._result(False, raw)
        if self.edit_word or self.selection_mode or self.candidates:
            self._simple_reset_ui()
        return self._result(False)

    def candidate_clicked(self, index: int) -> dict:
        """Mouse/touch click on a suggestion in the native panel."""
        if not self.active or not (0 <= index < len(self.candidates)):
            return self._result(False)
        self.selection_mode = True
        self.selected_index = index
        return self._accept_selected(add_space=True)

    def _leave_composition_for_navigation(self) -> dict:
        """Commit raw text and get out of the way for Tab/arrows/etc.
        Returns consume=False so the application keeps its normal key behavior."""
        if self.buffer:
            raw = self.buffer
            self._commit_raw_word(raw, record=True)
            self._simple_reset_ui()
            self.sentence_start = False
            return self._result(False, raw)
        if self.edit_word or self.selection_mode or self.candidates:
            self._simple_reset_ui()
        return self._result(False)

    # ------------------------------------------------------------ selection
    def _finish_choice(self, c: dict, add_space: bool, typed: str, delete_before: int = 0) -> dict:
        """Commit a chosen suggestion/prediction, optionally replacing a
        committed in-place edit word (``delete_before`` characters before the
        caret are removed by the adapter via DeleteSurroundingText)."""
        kind = c.get("kind")
        word = c.get("word", "")
        text = c.get("text") or word
        context_before = list(self.context_words)
        langs = self._langs()
        lang = c.get("lang") or self.predict.guess_lang(word, context_before, langs, self.primary)
        style_extra = {}
        correction = None
        if kind == "completion":
            style_extra["completions_accepted"] = 1
        elif kind == "correction":
            correction = (typed or word, word, 1)
            style_extra["corrections_accepted"] = 1
        elif kind == "prediction":
            style_extra["predictions_accepted"] = 1
        self._learn_commit(word, typed=typed or word, context=context_before, lang=lang,
                           correction=correction, style=style_extra, surface=text)
        self.buffer = ""
        self.edit_word = ""
        self._edit_pending = False
        self._edit_dirty = False
        self.selected_index = -1
        self.selection_mode = False
        self._clear_dead()
        self.sentence_start = False
        tok = self._context_token(word)
        self.context_words = (context_before + ([tok] if tok else []))[-4:]
        self.sentence_len += 1
        continuous_token = bool(self.predict.is_continuous(lang) and kind in ("prediction", "completion"))
        if continuous_token:
            add_space = False
        commit = text + (" " if add_space else "")
        if add_space:
            self._refresh_after_space()  # next-word predictions after the inserted space
        elif continuous_token:
            self._refresh_after_space()  # next-grapheme predictions without a space
        else:
            self._simple_reset_ui()
        res = self._result(True, commit)
        if delete_before:
            res["delete_before"] = int(delete_before)
        return res

    def _accept_selected(self, add_space: bool) -> dict:
        if not (0 <= self.selected_index < len(self.candidates)):
            self.selection_mode = False
            self.selected_index = -1
            return self._result(True)
        c = self.candidates[self.selected_index]
        if self.edit_word and not self.buffer:
            return self._finish_choice(c, add_space, self.edit_word, len(self.edit_word))
        return self._finish_choice(c, add_space, self.buffer)

    def _commit_edit_choice(self, active: dict, add_space: bool) -> dict:
        c = dict(active)
        if not c.get("kind"):
            c["kind"] = "correction"
        return self._finish_choice(c, add_space, self.edit_word, len(self.edit_word))

from __future__ import annotations

from ..tokenizer import compact_key, fold_key, graphemes


def _deletion_keys(word: str, units: list[str] | None = None) -> set[str]:
    if word.isascii():
        return {word[:position] + word[position + 1:] for position in range(len(word))}
    clusters = graphemes(word) if units is None else units
    return {"".join(clusters[:position] + clusters[position + 1:]) for position in range(len(clusters))}


def _single_edit_cost(typed_units: list[str], candidate_units: list[str]) -> float | None:
    length_difference = len(candidate_units) - len(typed_units)
    if abs(length_difference) > 1:
        return None
    if length_difference == 0:
        differences = [position for position, (typed, candidate) in
                       enumerate(zip(typed_units, candidate_units)) if typed != candidate]
        if len(differences) == 1:
            return 1.0
        if len(differences) == 2:
            first, second = differences
            if (second == first + 1 and typed_units[first] == candidate_units[second]
                    and typed_units[second] == candidate_units[first]):
                return 0.7
        return None
    shorter, longer = ((typed_units, candidate_units) if length_difference > 0
                       else (candidate_units, typed_units))
    mismatch = next((position for position, (left, right) in enumerate(zip(shorter, longer))
                     if left != right), len(shorter))
    if shorter[mismatch:] == longer[mismatch + 1:]:
        return 0.9 if length_difference > 0 else 0.85
    return None


class _SingleEditLexicon:
    def __init__(self, words):
        self._words: set[str] = set()
        self._words_by_deletion: dict[str, str | list[str]] = {}
        self._words_by_folded_key: dict[str, list[str]] = {}
        self._words_by_compact_key: dict[str, list[str]] = {}
        self.add_words(words)

    def add_words(self, words) -> None:
        for word in words:
            if not word or len(word) > 64 or word in self._words:
                continue
            self._words.add(word)
            if not (word.isascii() and word.isalpha() and word.islower()):
                folded = fold_key(word)
                compact = compact_key(word)
                if folded != word:
                    self._words_by_folded_key.setdefault(folded, []).append(word)
                if compact != folded:
                    self._words_by_compact_key.setdefault(compact, []).append(word)
            for deletion in _deletion_keys(word):
                previous = self._words_by_deletion.get(deletion)
                if previous is None:
                    self._words_by_deletion[deletion] = word
                elif isinstance(previous, str):
                    self._words_by_deletion[deletion] = [previous, word]
                else:
                    previous.append(word)

    def aliases(self, word: str, compact: bool = False, include_plain: bool = True) -> list[str]:
        key = compact_key(word) if compact else fold_key(word)
        matches = set(self._words_by_folded_key.get(key, ()))
        if compact:
            matches.update(self._words_by_compact_key.get(key, ()))
        if include_plain and key in self._words:
            matches.add(key)
        matches.discard(word)
        return sorted(matches)

    def _add_words_with_deletion(self, deletion: str, candidates: set[str]) -> None:
        matches = self._words_by_deletion.get(deletion)
        if isinstance(matches, str):
            candidates.add(matches)
        elif matches:
            candidates.update(matches)

    def candidates(self, typed_word: str) -> dict[str, float]:
        typed_units = graphemes(typed_word)
        candidates: set[str] = set()
        self._add_words_with_deletion(typed_word, candidates)
        for deletion in _deletion_keys(typed_word, typed_units):
            if deletion in self._words:
                candidates.add(deletion)
            self._add_words_with_deletion(deletion, candidates)
        candidates.discard(typed_word)
        ranked = {}
        for candidate in sorted(candidates):
            cost = _single_edit_cost(typed_units, graphemes(candidate))
            if cost is not None:
                ranked[candidate] = cost
        return ranked

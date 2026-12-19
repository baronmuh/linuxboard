from __future__ import annotations

import math
from collections import Counter
from ..tokenizer import graphemes


class _PersonalSpellingModel:
    def __init__(self, word_counts):
        self._character_counts = Counter()
        self._bigram_counts = Counter()
        self._trigram_counts = Counter()
        self._bigram_context_counts = Counter()
        self._trigram_context_counts = Counter()
        self._character_total = 0
        self.observe(word_counts)

    def observe(self, word_counts) -> None:
        for word, count in word_counts:
            if count <= 0:
                continue
            padded = ["^", "^", *graphemes(word), "$", "$"]
            self._character_total += count * len(padded)
            for position, unit in enumerate(padded):
                self._character_counts[unit] += count
                if position:
                    previous = padded[position - 1]
                    self._bigram_counts[previous, unit] += count
                    self._bigram_context_counts[previous] += count
                if position >= 2:
                    context = (padded[position - 2], padded[position - 1])
                    self._trigram_counts[(*context, unit)] += count
                    self._trigram_context_counts[context] += count

    def log_probability(self, word: str) -> float:
        if not self._character_total:
            return 0.0
        vocabulary_size = len(self._character_counts) + 1
        padded = ["^", "^", *graphemes(word.lower()), "$", "$"]
        log_probability = 0.0
        for position, unit in enumerate(padded):
            probability = (self._character_counts[unit] + 0.1) / (
                self._character_total + 0.1 * vocabulary_size)
            if position:
                previous = padded[position - 1]
                probability = (self._bigram_counts[previous, unit] + 0.5 * probability) / (
                    self._bigram_context_counts[previous] + 0.5)
            if position >= 2:
                context = (padded[position - 2], padded[position - 1])
                probability = (self._trigram_counts[(*context, unit)] + 0.5 * probability) / (
                    self._trigram_context_counts[context] + 0.5)
            log_probability += math.log(max(probability, 1e-12))
        return log_probability / len(padded)

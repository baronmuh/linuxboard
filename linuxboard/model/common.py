from __future__ import annotations

import math
import time
from collections import defaultdict
from typing import Any

from ..base import BaseModel, EmptyBaseModel
from ..store import PersonalStore
from ..tokenizer import (compact_key, fold_key, strip_accents, graphemes,
                        is_letter, is_mark, CONNECTORS)

ORDER_PRIOR = 1.0
IMPORT_PRIOR = 1.0
ORDER_SMOOTH_K = 4.0
RECENCY_BOOST = 0.5
ASSOC_WEIGHT = 0.3
EDIT_WEIGHT = 0.9
CHAR_WEIGHT = 0.45
PERSONAL_CHAR_WEIGHT = 0.85
BASE_PRIOR_MULTIPLIER = 8.0
CONTEXT_WEIGHT = 0.6
VARIANT_COST = 0.15
VALID_VARIANT_COST = 0.85
OOV_KEEP_SCORE = 0.15
OOV_KEEP_SCORE_NO_BASE = 0.8
CAP_MIN_PROB = 0.80
CAP_MIN_EVIDENCE = 4.0


def _now() -> float:
    return time.time()



__all__ = ['ASSOC_WEIGHT', 'Any', 'BASE_PRIOR_MULTIPLIER', 'BaseModel', 'CAP_MIN_EVIDENCE', 'CAP_MIN_PROB', 'CHAR_WEIGHT', 'CONNECTORS', 'CONTEXT_WEIGHT', 'EDIT_WEIGHT', 'EmptyBaseModel', 'IMPORT_PRIOR', 'OOV_KEEP_SCORE', 'OOV_KEEP_SCORE_NO_BASE', 'ORDER_PRIOR', 'ORDER_SMOOTH_K', 'PERSONAL_CHAR_WEIGHT', 'PersonalStore', 'RECENCY_BOOST', 'VALID_VARIANT_COST', 'VARIANT_COST', '_now', 'compact_key', 'defaultdict', 'fold_key', 'graphemes', 'is_letter', 'is_mark', 'math', 'strip_accents', 'time']

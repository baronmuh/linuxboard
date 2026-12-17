# Research report — language-agnostic statistical typing architecture

This report records the external research consulted before changing the
architecture, the alternatives compared, and the experiments that decided the
implemented design. All reproduced results are under `audit/evidence/universal/`.

## 1. Research questions

1. Which smoothing/backoff family gives reliable probabilities and good
   held-out next-token quality at keyboard latency with small personal corpora?
2. How can one tokenizer support spaced alphabetic scripts, complex
   morphology, combining marks, right-to-left scripts and space-free writing
   systems without hardcoded language rules?
3. How should spelling correction and completion work for arbitrary scripts?
4. How should personalization and imported domain knowledge be combined while
   keeping exact, reversible updates and offline privacy?
5. Which corpus characteristics should the dataset-generation assistant ask
   for?

## 2. Sources consulted

- **Unicode Standard Annex #29, Unicode Text Segmentation** — extended
  grapheme clusters and default word boundaries; basis for grouping combining
  marks, ZWJ sequences, regional-indicator pairs and Indic virama conjuncts.
  https://www.unicode.org/reports/tr29/
- **Unicode Standard Annex #15, Unicode Normalization Forms** — canonical
  equivalence and normalization (text is NFC-normalized before tokenization;
  accent folding uses NFKD plus combining-mark removal).
  https://www.unicode.org/reports/tr15/
- **Unicode Standard Annex #9, Unicode Bidirectional Algorithm** — RTL text is
  stored and committed in logical order; GTK/Pango handles display direction.
  https://www.unicode.org/reports/tr9/
- **ICU Boundary Analysis** — dictionary-based break iterators are the mature
  industry approach for Thai, Lao, Khmer, Burmese and CJK word segmentation;
  they require script dictionaries/libraries. Our runtime is stdlib-only and
  language-agnostic, so we use corpus-profiled word/grapheme segmentation and
  document the difference.
  https://unicode-org.github.io/icu/userguide/boundaryanalysis/
- **Kudo & Richardson (2018), SentencePiece: A simple and language independent
  subword tokenizer and detokenizer for Neural Text Processing** — subword
  tokenization is language-independent and handles unseen vocabulary, but
  requires training a vocabulary/model and detokenization machinery.
  https://arxiv.org/abs/1808.06226
- **Chen & Goodman (1996/1999), An Empirical Study of Smoothing Techniques for
  Language Modeling** — systematic comparison of smoothing/backoff families
  (additive, Jelinek-Mercer, Witten-Bell, absolute discounting, Kneser-Ney).
  https://aclanthology.org/P96-1041.pdf
- **Kneser & Ney (1995), Improved backing-off for M-gram language modeling** —
  absolute discounting with continuation counts.
  https://www-i6.informatik.rwth-aachen.de/publications/download/951/Kneser-ICASSP-1995.pdf
- **Brants et al. (2007), Large Language Models in Machine Translation** —
  Stupid Backoff; simple and scalable, but explicitly an unnormalized score
  rather than a probability.
  https://aclanthology.org/www.mt-archive.info/EMNLP-2007-Brants.pdf
- **Norvig (2009), How to Write a Spelling Corrector** — noisy-channel spelling
  correction with edit candidates and word-frequency priors.
  https://www.norvig.com/spell-correct.html
- **SymSpell (Garbe)** — symmetric-delete spelling correction with a bounded
  dictionary index; useful for large word lists, but edit generation over a
  learned grapheme alphabet proved sufficient at our vocabulary sizes.
  https://github.com/wolfgarbe/SymSpell
- **Google Research, The Machine Intelligence Behind LinuxBoard** — on-device
  statistical/neural suggestion and personalization; privacy motivates our
  fully local, reversible personal ledger instead of cloud learning.
  https://research.google/blog/the-machine-intelligence-behind-linuxboard/
- **Hunspell** — affix/morphology dictionaries for spelling; a powerful
  language-specific approach that would violate the no-hardcoded-rules
  requirement for arbitrary languages. (https://hunspell.github.io/)
- **Witten & Bell (1991), The Zero-Frequency Problem** — Witten-Bell
  interpolation/escape probabilities; used in our recursive order smoothing.

## 3. Alternatives compared

### 3.1 Smoothing / backoff

Implemented and measured under identical import-only, held-out conditions
(`audit/scripts/compare_smoothing.py`, results in
`evidence/universal/smoothing_comparison.txt`):

| Variant | EN top5/MRR | FR | AR | DE | TR | ES | Mean top5 |
|---|---|---|---|---|---|---|---|
| Witten-Bell K=1 | .262/.175 | .266/.185 | .159/.112 | .162/.099 | .119/.081 | .223/.140 | .1985 |
| **Witten-Bell K=4 (chosen)** | .260/.175 | .266/.185 | .159/.112 | .162/.099 | .119/.081 | .223/.140 | .1982 |
| Witten-Bell K=8 | .261/.174 | .266/.185 | .159/.111 | .162/.099 | .120/.081 | .224/.140 | .1987 |
| Absolute discounting D=.25 | .259/.174 | .262/.184 | .160/.112 | .164/.100 | .118/.080 | .223/.140 | .1978 |
| Absolute discounting D=.5 | .259/.174 | .262/.184 | .160/.112 | .163/.100 | .118/.080 | .223/.140 | .1976 |
| Absolute discounting D=.75 | .261/.175 | .262/.184 | .160/.112 | .162/.099 | .118/.080 | .224/.140 | .1979 |
| Absolute discounting D=1.0 | .262/.175 | .263/.184 | .159/.112 | .162/.099 | .118/.080 | .224/.140 | .1981 |

Conclusion: smoothing-family choice changes held-out quality by <0.15 points
on these corpora. Witten-Bell recursive interpolation with pooled base/typed
counts and an evidence-shrunk imported source was retained because it produces
calibrated probabilities for the correction posterior and is simple; absolute
discounting was not better. K sensitivity is flat (K=1–8).

### 3.2 Tokenization and segmentation

- **Hardcoded alphabetical word regex (previous approach)** — failed on
  combining marks (Hindi matras), CJK/Thai no-space text, and had implicit
  English word length assumptions. Rejected.
- **SentencePiece/BPE subword tokenization** — strong for unseen morphology
  and any script, but adds a learned vocabulary/model lifecycle, detokenization
  and boundary reconstruction complexity that is disproportionate for a
  local keyboard engine, and token boundaries differ from typing preedits.
  Not chosen as the primary tokenizer.
- **ICU dictionary segmentation** — best mature solution for Thai/CJK word
  boundaries, but requires optional native dictionaries and language-specific
  data; runtime has no third-party dependencies. Not available in this
  environment.
- **Chosen: Unicode extended grapheme clusters + script-aware word runs +
  corpus-profiled mode** (`tokenizer.py`): NFC normalization; grapheme clusters
  follow UAX #29-style rules; space-delimited/morphological languages group
  letters + marks + connectors into words; continuous scripts detected from
  imported whitespace/chunk/casing statistics use one uncased grapheme cluster
  per token while cased-script runs remain words (mixed-script typing). The
  language profile can override the mode. Trade-off: no dictionary word
  segmentation for space-free scripts; next-grapheme prediction is used instead
  and is documented as a limitation.

### 3.3 Spelling / autocorrection

- **Norvig-style noisy channel**: generic edit candidates + frequency prior.
  Chosen as the conceptual basis, extended to grapheme edits (so a Thai or
  Devanagari cluster is one edit unit), learned alphabet from base+personal
  vocabularies, learned character n-gram spelling score, context PMI, and
  accepted/rejected correction bias.
- **Hunspell affix rules**: high precision for known languages but introduces
  language-specific morphology; rejected for universal core.
- **SymSpell symmetric-delete index**: fast for large static lexicons; our
  candidate generation only runs for unattested forms and already completes in
  <0.1 ms per prediction on evaluated languages, so an extra index and memory
  footprint were not justified.
- **Result**: typo precision 0.87–0.97, recall 0.28–0.56 on small import-only
  corpora across Latin/Cyrillic/Arabic/Devanagari; character model ablation
  raises typo recall by ~6–10 points (see §3.5).

### 3.4 Personalization and incremental/reversible learning

- LinuxBoard-style cloud/federated personalization is incompatible with the
  project's offline/no-transmission/privacy requirement.
- Chosen: local SQLite personal ledger of reversible deltas (words, n-grams,
  associations, casing stats, correction bias, datasets, style/profile stats).
  Base/typed counts are pooled with configured weights and recency decay;
  imported datasets are an evidence-shrunk normalized source; `forget_recent`
  and `remove_dataset` replay the ledger backwards exactly. No bundled base
  dictionary is required for a language (`EmptyBaseModel`).

### 3.5 Combined-model ablation

`audit/scripts/ablation_components.py` (import-only, held-out):

| Component | Evidence |
|---|---|
| Skip-gram association term | Improves top-1/top-5/MRR on FR, TR, SW, DE, AR; EN top-5 .2578→.2600, FR top-1 .1344→.1411, DE MRR .0947→.0992. Kept. |
| Character n-gram spelling model | Typo recall EN .455→.515, FR .353→.437, TR .288→.377, AR .248→.331, DE .410→.451; precision mostly stable/up (TR .875→.902, FR .857→.867; AR/DE slightly lower). Kept. |
| Context PMI for completion ranking | Neutral/slightly negative in the tiny Tatoeba import-only check (EN savings .291→.288, DE .279→.276); retained at a small weight (.6) for contextual domain adaptation, with this trade-off disclosed. |
| Learned casing + valid-word posterior + OOV floor | False-correction rate EN 0%, FR .6–.8%, DE 0%, AR/TR ~1.3–1.9% on import-only corpora; existing en/fr held-out evaluation has EN .8% and FR 0%. |

### 3.6 Corpus characteristics experiment (what the prompt should ask for)

`audit/scripts/evaluate_corpus_quality.py` starts from the same English
training text and builds realistic failure-mode variants, then evaluates on the
same held-out file:

| Corpus variant | Next top1 | Next top5 | MRR | Completion key savings | Typo recall |
|---|---:|---:|---:|---:|---:|
| **Natural varied sentences** | **.127** | **.260** | **.175** | **.292** | **.500** |
| Repetitive small subset | .082 | .167 | .115 | .162 | .408 |
| Shuffled words (no syntax) | .066 | .142 | .092 | .297 | .469 |
| Rare-heavy invented words | .003 | .150 | .059 | .284 | .378 |
| Word list only | .000 | .000 | .000 | .223 | .010 |
| Low-diversity template | .004 | .057 | .022 | .007 | .061 |

Conclusion: coherent, varied natural running text with realistic word
frequency, repeated collocations in different contexts, and diverse sentence
structures is dramatically better than word lists, repetitive templates,
shuffled bags of words or rare-word-heavy text. The prompt therefore requires
the AI to interview the user, write natural coherent prose in the target
language variety, repeat frequent phrases in varied contexts, balance common
and technical vocabulary (roughly 45/20/15/10/10 across everyday, professional,
explanatory, formal, idiomatic registers), preserve native orthography, and
avoid artificial repetition, keyword stuffing or word lists.

## 4. Decisions carried into the implementation

1. Universal Unicode tokenizer with strict/continuous modes learned from corpus
   profile; explicit user override; grapheme edits for correction.
2. Optional/empty base models; every language can be created and learned from
   `.txt` imports alone; English is the only bundled/default language.
3. Pooled Witten-Bell smoothed word/grapheme n-gram model + skip-gram
   associations + learned character spelling model + learned casing model +
   correction preference bias; absolute discounting tested, not better.
4. Local reversible personal ledger with exact rollback and no network.
5. Language-adaptive dataset prompt and GUI language manager.

## 5. Reproduce

```bash
cd /workspace/linuxboard
source /workspace/linuxboard_env.sh
/usr/bin/python3 audit/scripts/prepare_multilingual_data.py /path/to/tatoeba_cache
/usr/bin/python3 audit/scripts/evaluate_universal.py
/usr/bin/python3 audit/scripts/compare_smoothing.py
/usr/bin/python3 audit/scripts/ablation_components.py
/usr/bin/python3 audit/scripts/evaluate_corpus_quality.py
/usr/bin/python3 audit/scripts/evaluate_scaling.py
```

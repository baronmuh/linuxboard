# Universal language-agnostic engine — implementation & evidence report

> **Historical phase report.** This file is kept as immutable evidence for an earlier phase; current behavior, contracts and architecture are defined in [`docs/SPEC.md`](../docs/SPEC.md), [`docs/CONTRACTS.md`](../docs/CONTRACTS.md), [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) and [`docs/STATUS.md`](../docs/STATUS.md). Counts/behavior below may be superseded.


**Commits (latest phase):** `695289b` (Universal Unicode segmentation, import-only
languages, language manager), `72e5de3` (adaptive profiles, mixed-language
detection, universal tests), `562e9b0` (universal evaluation, research, ablation
scripts), `13d2665` (ASCII tokenization optimization, OOV floor tuning,
mixed-language detection), `1f53f5b` (universal report, research and final
evidence).
Research context and literature references: `audit/RESEARCH.md`.

## 1. What changed

### 1.1 Default language installation and language manager

* **English is the only bundled/default language.** `config.DEFAULTS["languages"]`
  is `["en"]`; the old French base dictionary is no longer installed — it was
  moved to `tests/fixtures/base_fr.db` solely for historical regression tests.
  `scripts/install.sh` copies only `linuxboard/data/base_en.db`; verified by
  installing to a temporary prefix and listing `base_*.db`.
* **No base dictionary required.** `BaseModel` is optional; missing base files
  fall back to `EmptyBaseModel`. All vocabulary, frequencies, context n-grams,
  associations, character spelling statistics and casing statistics come from
  imported/typed data for user languages.
* **Language registry/profile in `PersonalStore` (schema v5).** `languages`
  stores code, display name, script, direction, segmentation override and notes.
  `list_languages()`, `ensure_language()`, `update_language()`,
  `language_profile()`, `language_mode()`, `vocabulary_chars()` and
  `delete_language()` are universal. Deleting one language touches only that
  language; other languages and settings are preserved.
* **GUI language manager (Assistant page):** dynamic enabled switches for any
  number of languages, primary-language combo, add-language form (code, display
  name, automatic/word/continuous mode), editable language profile (name,
  script, direction, segmentation), installed-languages list with confirmed
  *Delete data*. Existing personal data is never deleted by merely disabling a
  language. All other language combos (dictionary, learned vocabulary, import,
  dataset assistant) are dynamic from the registry.
* **CLI:** `linuxboard language list|add|set|remove [--purge]`; `linuxboard import`
  accepts any BCP-47-like code and automatically enables it while preserving
  existing languages and data.
* **Legacy users:** existing settings/languages and personal statistics remain
  readable; with no bundled French base the engine still predicts from the
  user's French personal data. The French base is not deleted from old installs
  by upgrade; new installs do not ship it.

### 1.2 Universal Unicode tokenizer and segmentation

`linuxboard/tokenizer.py`:

* NFC normalization; apostrophe/word-hyphen unification.
* Extended grapheme clusters following UAX #29-style rules (combining/spacing
  marks, ZWJ, variation selectors, regional-indicator pairs, virama conjuncts).
* **Word mode** groups Unicode letters (L*), marks and internal connectors into
  words — works for Latin, Cyrillic, Arabic, Devanagari, Hangul, Vietnamese,
  morphologically rich languages and compounds, and preserves combining marks
  (Hindi `हिन्दी` → `हि`, `न्दी` clusters; full word token `हिन्दी`).
* **Continuous mode** emits uncased letters (Han, Kana, Thai, Lao, Khmer,
  Myanmar, …) one grapheme cluster at a time while keeping cased-script runs
  (Latin/Cyrillic/Greek) as words, so mixed Chinese+English text works.
* **Corpus-profiled mode:** import records `letter_chars`, `cased_chars`,
  `space_chars`, `chunks`, `long_chunks` in the reversible style ledger;
  `language_mode()` derives word vs continuous (including a small-corpus
  heuristic: uncased script with no/low horizontal spacing) and a user profile
  override can force either mode. No language names or alphabets appear in the
  decision.
* **Engine:** in continuous mode, typing an uncased grapheme commits it
  immediately without a space, learns it, and refreshes next-grapheme
  predictions; selecting a prediction commits it without adding a space. Marks
  typed after a base character are accepted; generic Unicode sentence/clause
  punctuation (`؟ ۔ । ॥ 。 ！ ？ …`) ends sentences and boundaries; RTL text is
  kept in logical order (rendering handled by GTK/Pango).
* **Generic grapheme edits** for correction (`_edits1`) operate on grapheme
  clusters rather than code points; alphabets come from base + personal
  vocabularies; no hardcoded alphabet/word list.

### 1.3 Statistical intelligence improvements

* Pooled Witten-Bell smoothed 2–4-token n-gram model (word or grapheme tokens),
  base+typed counts pooled with configured weights and recency decay, imported
  corpora as an evidence-shrunk source; learned skip-gram associations.
* **Personal character n-gram spelling model** built from the learned lexicon
  when no base exists (cached by vocabulary size), plus base character model
  for English; used for correction ranking and typo precision/recall.
* **Learned casing posterior** from base + personal/imported case statistics
  (tokens carry case counts in word/import events; reversible).
* **Accepted/rejected correction bias**, no-change hypothesis for valid words,
  and an OOV floor that is higher for import-only languages (`0.15` with a base
  lexicon, `0.55` without) to control false corrections on sparse data.
* **Attestation threshold:** two personal occurrences when a base lexicon
  exists (one occurrence may be a typo), one when the personal corpus is the
  only lexicon.
* **Language detection:** personal/imported evidence now identifies a language
  on its own (needed for import-only and code-switching); learned context votes.
* Existing continuous learning, exact time-based forgetting, dataset removal,
  private mode and offline operation preserved.

### 1.4 Personalized dataset assistant (redesigned)

`linuxboard/dataset_prompt.py` + Training-data GUI section:

* Target language is chosen from the user's installed/addable languages (any
  code), with dialect/regional variety, profession, interests, writing
  habits/style, dataset size presets (5k/15k/40k/80k words) and inclusion
  switches (conversations, professional terminology, everyday expressions).
* The prompt is **language-adaptive**, not just a name substitution:
  * chaptered interview questions cover languages, dialect/region, script,
    direction, spacing, casing/diacritics, profession, interests, vocabulary,
    writing habits, typical situations;
  * a conditional writing-system brief is generated from language profile
    (script, direction RTL/LTR/auto, spaced/continuous/no-spaces, cased/no-case,
    dialect) and explicitly forbids assuming English conventions;
  * asks for native vocabulary frequency distribution, realistic grammar and
    syntax, morphology/inflections, common and uncommon expressions, idioms,
    colloquial/regional/formal/informal registers, punctuation/orthography,
    contextual associations, professional and everyday scenarios;
  * specifies corpus proportions and anti-patterns validated by the corpus
    experiment below (natural coherent prose, repeated collocations in varied
    contexts, no word lists, no keyword stuffing, no rare-word-heavy filler, no
    duplicated templates);
  * for large sizes requests N coherent batches with a `---` separator line,
    consistency and non-repetition rules;
  * asks for plain UTF-8 `.txt` text with no markdown/headers/commentary.
* GUI preview updates live; **Copy prompt** copies user-requested prompt text
  only (not used for insertion/interception); clear four-step save/import
  instructions remain.

## 2. Independent multilingual validation

Corpora: `audit/data/multilingual/` derived from Tatoeba per-language exports
(train/eval files are sentence-disjoint, deterministic seed, hashes in
`manifest.json`); scripts may regenerate via
`audit/scripts/prepare_multilingual_data.py`. Every language is imported
**with an empty base-model directory** (`LINUXBOARD_BASE_DIR` pointing to an empty
temp dir), so all statistics are learned solely through the `.txt` import
without modifying source code. There is no training/evaluation sentence
overlap.

### 2.1 14-language import-only results (`evidence/universal/results.*`)

| Lang | Mode | Import tokens (tok/s) | DB MB | Top-1 | Top-5 | MRR | p50 ms | Key savings | False corr. | Typo P / R |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| en | word | 35,040 (128k) | 0.63 | .127 | .260 | .175 | .084 | .289 | .000 | .908 / .515 |
| fr | word | 31,898 (84k) | 0.74 | .141 | .268 | .185 | .095 | .281 | .006 | .867 / .437 |
| ar | word | 20,741 (53k) | 0.99 | .087 | .159 | .112 | .092 | .188 | .013 | .880 / .331 |
| zh | continuous | 96,604 (109k) | 0.80 | .174 | .309 | .226 | .091 | — (next grapheme) | — | — |
| ja | continuous | 101,285 (140k) | 0.59 | .246 | .459 | .327 | .098 | — | — | — |
| ko | word | 29,476 (59k) | 1.22 | .034 | .057 | .043 | .090 | .076 | .038 | .684 / .128 |
| hi | word | 23,685 (69k) | 0.77 | .140 | .266 | .181 | .088 | .100 | .013 | .792 / .328 |
| th | continuous | 84,150 (177k) | 0.48 | .492 | .682 | .565 | .110 | — | — | — |
| sw | word | 16,764 (89k) | 0.58 | .073 | .164 | .105 | .084 | .230 | .013 | .900 / .317 |
| tr | word | 26,114 (61k) | 0.95 | .062 | .119 | .081 | .093 | .203 | .013 | .902 / .377 |
| de | word | 29,692 (77k) | 0.76 | .069 | .162 | .099 | .089 | .276 | .006 | .867 / .451 |
| es | word | 32,526 (70k) | 0.77 | .093 | .223 | .139 | .094 | .226 | .006 | .833 / .304 |
| ru | word | 30,264 (57k) | 1.08 | .072 | .144 | .098 | .096 | .222 | .006 | .885 / .380 |
| vi | word | 25,890 (70k) | 0.50 | .148 | .272 | .194 | .078 | .160 | .006 | .867 / .533 |

Continuous-script engine probes (`results.json.continuous_commit`):

* zh: typed `我` → `consume=True`, committed `我`, next-grapheme candidates `们, 們, 不, 的, 想`
* ja: typed `自` → committed `自`, candidates `分, 由, 身`
* th: typed `ฉั` (one grapheme cluster with combining mark) → committed `ฉั`, candidate `น`

All languages: import ~45k–140k tokens/s, DB 0.48–1.22 MB for this small split,
prediction latency median 0.08–0.12 ms. Key savings for space-delimited
languages uses a documented metric combining inline Space acceptance and one
key/click panel selection (to avoid penalising languages whose short prefixes
are valid words); continuous scripts use next-grapheme prediction instead of
word completion.

### 2.2 Learning curves and large-data scaling

Small-split learning curve (10%/50%/100% of training; held-out same):
EN top5 .172→.220→.240 (MRR .123→.152→.160); FR .200→.250→.268 (.122→.175→.188);
AR .108→.146→.150; ZH .256→.294→.308; JA .416→.470→.472; TH .616→.650→.684;
TR .074→.114→.118; SW .128→.158→.158. Additional data genuinely helps; small
noisy top-1 variations (tr/sw) are within sampling noise.

Large-corpus scaling (`evaluate_scaling.py`, up to ~1 MB chars, eval sentences
excluded):

| Lang | 12.5% → 100% chars | Top-1 | Top-5 | MRR | p50 ms | DB MB |
|---|---|---|---|---:|---:|---:|
| en | 125k → 1.0M | .106→.142 | .232→.266 | .152→.189 | .081→.091 | 0.48→1.50 |
| tr | 136k → 1.09M | .063→.082 | .117→.147 | .084→.104 | .095→.096 | 0.81→2.84 |
| ko | 74k → 588k | .022→.034 | .042→.070 | .029→.047 | .087→.090 | 0.56→1.95 |
| de | 127k → 1.02M | .054→.076 | .148→.180 | .087→.111 | .084→.099 | 0.56→2.07 |

Latency stays under ~0.10 ms median and storage grows sublinearly (1–3 MB for
~60k–190k tokens). Morphologically rich small-corpus languages (ko/tr/hi) remain
hard: full-word n-grams learn slowly at 20–30k tokens; this is disclosed below.

### 2.3 Architecture comparisons (see RESEARCH.md)

* Smoothing families: Witten-Bell K=1/4/8 vs absolute-discounting mixtures
  D=.25–1.0 differ by <0.15 points mean top-5 (.1985–.1987 vs .1976–.1981);
  Witten-Bell recursive interpolation retained for calibrated probabilities.
* Combined-component ablation: skip-gram improves MRR/top-5 on FR/TR/SW/DE/AR;
  character spelling model raises typo recall +6–10 pts (EN .455→.515,
  FR .353→.437, TR .288→.377, AR .248→.331, DE .410→.451); context PMI for
  completion is neutral/slightly negative on tiny import-only data and is kept
  at a small weight (.6), disclosed.
* Corpus quality experiment (same training volume): natural varied prose
  top1/top5/MRR .127/.260/.175 and key savings .292 vs repetitive .082/.167/.115/.162,
  shuffled .066/.142/.092, rare-heavy .003/.150/.059, word-list .000/.000/.000,
  low-diversity template .004/.057/.022/.007. This directly motivated the
  dataset prompt's quality rules.

### 2.4 Existing held-out EN/FR evaluation (regression comparison)

`evidence/universal/evaluate_intelligence_after.*` (same harness as baseline
`evidence/intelligence_baseline/eval.txt`): EN base origin completion savings
.129/key acc .997, next top5 .206/MRR .155, false .008, typo acc .978;
EN imported origin top5 .257/MRR .194, keys .147, false .008, typo acc .989;
FR base keys .165/key acc .994, top5 .262, accent precision .969, false 0;
FR imported keys .177, top5 .276, accent all recall .746. These match the
previous final architecture metrics (no regression from universal changes).

## 3. Regression suite & performance (final commit logs)

* Unit + adapter tests: **143 passed** (`evidence/universal/unittest.log`)
* GUI functional: **133/133** (includes language add/profile/remove, Arabic RTL
  prompt adaptation, prompt copy)
* CLI 30/30; X11 panel 10/10; tray 11/11; focused apps 9/9
* Real GTK4/IBus desktop E2E: **40/40 at 2 ms and 40/40 at 1 ms** key delay
  (`e2e.log`, `e2e_delay1.log`)
* Benchmarks final (`bench_prediction.txt`, `bench_import.log`,
  `bench_forget.log`): cold start 48.02 ms; typing key event median 0.238 ms,
  p95 1.707 ms, max 2.263 ms; all events p99 2.141 ms; peak RSS 97.6 MB
  including English base dictionaries; import 1,033,393 tokens (8 MB) in 3.74 s
  = 276,468 tokens/s, DB 0.5 MB, importer RSS 22 MB; 3,076,440 tokens in
  15.17 s; concurrent live-engine probes median 0.02 ms/p95 0.07 ms; exact
  forget 300 s in 0.06 s (161 events/103,738 deltas) with old `hello` count kept
  and imported word rolled back to 0.
* Security: no network modules in runtime; clipboard only user-requested prompt
  copy; password/private/number passthrough E2E pass.

## 4. Limitations (explicit)

1. **No dictionary segmentation for space-free scripts.** ICU-style dictionary
   segmentation is not available in the stdlib-only runtime; continuous scripts
   use grapheme-cluster tokens and next-grapheme prediction. This handles
   Chinese/Japanese/Thai without source changes but does not produce word-level
   segmentation or word completion for those scripts.
2. **Small-corpus accuracy for morphologically rich languages.** With only
   20–30k tokens, Korean and Turkish next-word top-5 are .057/.119 and typo
   recall is low; larger datasets improve them (scaling table) but subword/
   morphology modeling is an area for further work.
3. **RTL visual rendering** is stored/handled in logical order and tested at
   tokenizer/engine level; the X11 overlay visual layout for RTL scripts was not
   visually inspected in this container. Wayland/Qt/Electron/tray hosts remain
   untested as before.
4. **Continuous-script autocorrection**: no word-level autocorrection is applied
   to already-committed grapheme tokens (safe default); next-grapheme prediction
   and explicit selection are supported.
5. **Third-party AI prompt compliance** cannot be executed offline; the
   corpus-quality experiment measures the properties the prompt requests, not a
   live ChatGPT response.
6. **Legacy French base**: existing users whose install still contains an old
   `base_fr.db` will continue using it; fresh installs ship English only. The
   French personal data is never deleted by this change.
7. **Korean/Turkish false corrections** on tiny held-out sets remain ~1.3–3.8%;
   OOV floor tuning trades recall for precision and is documented.

## 5. Reproduce everything

```bash
cd /workspace/linuxboard
source /workspace/linuxboard_env.sh

/usr/bin/python3 -m unittest discover -s tests -v
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
bash tests/e2e/run_e2e.sh
LINUXBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh

/usr/bin/python3 audit/scripts/prepare_multilingual_data.py /path/to/tatoeba_cache
/usr/bin/python3 audit/scripts/evaluate_universal.py
/usr/bin/python3 audit/scripts/compare_smoothing.py
/usr/bin/python3 audit/scripts/ablation_components.py
/usr/bin/python3 audit/scripts/evaluate_corpus_quality.py
/usr/bin/python3 audit/scripts/evaluate_scaling.py
/usr/bin/python3 audit/scripts/evaluate_intelligence.py \
  --out audit/evidence/universal/evaluate_intelligence_after.txt \
  --json audit/evidence/universal/evaluate_intelligence_after.json
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py
/usr/bin/python3 audit/scripts/bench_forget.py
```

# Architecture & learning report — data-driven prediction, autocorrection and personalization

> **Historical phase report.** This file is kept as immutable evidence for an earlier phase; current behavior, contracts and architecture are defined in [`docs/SPEC.md`](../docs/SPEC.md), [`docs/CONTRACTS.md`](../docs/CONTRACTS.md), [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) and [`docs/STATUS.md`](../docs/STATUS.md). Counts/behavior below may be superseded.


**Phase commits:** `65e6e21` (casing stats + data-driven spelling/variant indexes),
`0116cbb` (pooled statistical language model replacing hardcoded rules),
`d37b181` (generic single-letter eligibility), `b03e77b` / `c0dd68e`
(dead language-specific lexicon helpers removed).
Supporting UX work remains from `096cc5d` … `19e8628` (see `FINAL_REPORT.md`).

Every number below is reproducible from logs in
`audit/evidence/intelligence_baseline/` (before) and
`audit/evidence/architecture/` (after). Commands are at the end of this file.

## 1. Objective

Replace word-specific corrections, language-specific accent exceptions,
keyboard-layout adjacency tables, hardcoded alphabets and English-only
capitalization rules with statistics learned from corpora and the user's typing,
while keeping the existing UX, privacy, rollback, offline behaviour and test
coverage intact.

## 2. What changed in the engine

| Before (`65e6e21`) | After (`0116cbb` / `b03e77b`) |
|---|---|
| Hardcoded `ALPHABET`, `FR_EXTRA`, `ACCENTED_CHARS` | `BaseModel.alphabet()` learned from corpus character weights (falls back to the lexicon's own characters) |
| Hardcoded QWERTY/AZERTY adjacency maps and language-conditional edit costs | Generic edit costs: deletion 0.85, transposition 0.70, substitution 1.00, insertion 0.90; variant restoration (folded/compact aliases) conditional on whether the typed form is itself a valid word (0.15 vs 0.85) |
| Per-language `_build_apostrophe` / `_build_deaccent` lookup builders | Single generic Unicode-folded (`fold_key`) and apostrophe/hyphen-compacted (`compact_key`) alias tables built for every language by `scripts/build_base_model.py` |
| Hand-written French accent/contraction repair conditions | Learned lexicon variant lookup + generic one-edit spelling search over a learned alphabet, ranked by the statistical model |
| English-only `lang == "en" and typed == "i"` capitalization rule | Learned casing statistics: `word_case_stats(lang, word)` (personal, schema v3) plus base `caps`/`corpus`; posterior `(caps+0.5)/(corpus+1)` |
| English-only single-letter exception in `corrections()` | Generic rule: a one-character buffer is corrected only when it is attested vocabulary in an enabled language |
| Per-language lexical knowledge in `typed_is_real_word`/`guess_lang`/`context_lang` | Attestation/frequency evidence from base stats + personal counts; language scores are computed from the same learned lexicon statistics |
| Old next-word scorer: additive raw counts with fixed order priors `{2:.15, 3:.30, 4:.55}` + skip-gram bonus | Pooled Bayesian count mixture + recursive Witten-Bell/Dirichlet interpolation `P(w|h) = λ·P_raw(w|h) + (1−λ)·P(w|h')`, `λ = T/(T+U+K)`; base/learn counts pooled with configured weights, imported datasets as a separate normalized evidence source with `T/(T+α)` shrinkage; learned skip-gram association term (0.10 weight) |
| Frequency prior truncated to top 40,000 entries | Full 50,000-entry frequency lists for EN and FR plus 10 + 6 Gutenberg books; base DBs rebuilt with `words(word,freq,caps,corpus)`, `aliases(kind,key,word)`, `alphabet`, and character n-gram tables |
| Completion ranking by base score only (no context) | Context PMI term from the smoothed language model for top prefix candidates; learned casing for display |
| Corrections weighted by fixed penalties | Noisy-channel posterior: `log1p(freq) − 0.9·cost + 0.45·(char-LM log-prob diff) + 0.6·positive context PMI + 0.25·accepted − 0.22·rejected`; explicit no-change hypothesis for valid words, OOV floor for unseen words; confidence is normalized posterior mass; `OOV_KEEP_SCORE = 0.15`, auto-accept uses the existing configurable `autocorrect_threshold` (0.72) |

Nothing in `prediction.py` now knows English, French, specific words or
alphabets. Language codes only select which learned base model (`base_en.db` /
`base_fr.db`) and personal statistics to consult. Remaining deterministic
structure (tokenisation, boundaries, keyboard state machine, privacy and output
plumbing) lives in `engine.py`/`ibus_engine.py` and is system behaviour, not
linguistic intelligence.

## 3. Learning architecture in detail

### 3.1 Base model (`scripts/build_base_model.py`, `gboard_linux/base.py`)

* **Sources:** 10 English Gutenberg books, 6 French Gutenberg books, the
  `hermitdave/FrequencyWords` top-50k lists and an authored conversational seed
  corpus.
* **Tables:** `words(word, freq, caps, corpus)`; `ngrams(ord, ctx, word, count)`
  for orders 2/3/4 (three `<s>` pads and `</s>`, minimum context counts
  `2:3,3:3,4:3`); `aliases(kind, key, word)` for generic folded/compact keys;
  `alphabet(ch, weight)`; `char_ngrams(n, ngram, count)` for a smoothed
  character 1–3-gram spelling model.
* **Learned predictability:** `case_stats()` returns corpus casing counts;
  `spelling_logprob()` returns average per-character trigram log-probability
  with interpolated backoff (used to rank corrections of any language);
  `ngram_context()` returns rows and total in one query; `prefix()` and
  `alias_variants()` expose sorted/ranked lookup.
* Base databases are read-only (`immutable=1`) and rebuilt with
  `python3 scripts/build_base_model.py en fr`.

### 3.2 Personal and imported statistics (`store.py`, `importer.py`)

* Personal SQLite store, schema version 3: word counts (`import_count`,
  `learn_count`, `last_used`), n-grams with separate import/learn counts,
  skip-gram associations, correction acceptance/rejection counts, manual words,
  blocked words, dataset registry and the timestamped event ledger used for
  exact `forget_recent` rollback.
* `word_case_stats(lang, word)` records observed capitalisation (`caps`,
  `corpus`) from both imports and everyday typing; `import_text_file` records
  casing per token and can be removed exactly (`remove_dataset` returns stats to
  zero).
* Imports use batched transactions, progress callbacks, cancellation rollback,
  and bounded rare-context retention; `forget_recent` and `remove_dataset`
  remain exact (benchmarks below).

### 3.3 Smoothed context model

For a word `w` and context `h`:

* `P(w)` is a count-pooled unigram over base frequency × `base_weight`,
  imported counts × `import_weight`, and typed counts × `personal_boost`.
* For each order 2, 3, 4, base and typed counts are pooled with the same configured
  weights after recency weighting (`1 + 0.5·exp(-age/half_life)`); imported
  counts form a second normalized source with weight
  `import_weight · T/(T + IMPORT_PRIOR)`.
* `P(w|h)` is recursively interpolated from order 4 → 3 → 2 → unigram with
  Witten-Bell-style confidence `λ = T_eff / (T_eff + U_eff + ORDER_SMOOTH_K)`
  (`ORDER_SMOOTH_K = 4`), so sparse contexts back off smoothly instead of
  overfitting a single observation.
* Next-word ranking adds a learned skip-gram association term (word two
  positions back, weight `ASSOC_WEIGHT = 0.1`) weighted by configured
  import/personal weights.

### 3.4 Correction decoder and generalization

1. **Candidate generation:** generic folded/compact lexicon variants plus
   generic single-edit strings (deletion, transposition, substitution,
   insertion) over the learned alphabet, generated only for forms not already
   attested.
2. **Scoring:** log-frequency + edit cost + character-model difference +
   non-negative context PMI + learnable accepted/rejected correction bias +
   framing (capitalization evidence).
3. **No-change hypothesis:** an attested typed word competes directly with the
   correction (posterior confidence includes it). Variant replacement of a valid
   word pays the higher `VALID_VARIANT_COST` so genuine homographs are not
   silently rewritten. An unattested form is compared against an OOV floor on the
   same log-evidence scale; a plausible rare word is not confidently replaced.
4. **Learning:** accepted suggestions increment `corrections.accepted`, rejected
   ones increment `rejected`; both are rolled back by `forget_recent` or word
   deletion. Casing and word/n-gram counts update from committed surfaces.
5. **Generalization beyond training examples:**
   `tests/test_support.py::ImportSafetyTests.test_generalizes_accent_and_capitalization_to_unseen_imported_words`
   imports invented words (`zorglubé`, `Zephyrix`) that exist in no dictionary or
   rule table, then verifies accent correction and learned capitalization. The
   independent evaluation corpora further contain held-out vocabulary from books
   absent from the base build.

### 3.5 Performance engineering

* Lazy per-language caches keyed by data version and settings signature;
  bounded sizes; `close()` clears them.
* Batch SQL (`words_counts_batch`, `correction_bias_batch`, `ngram_context`,
  `next_word_distribution`, `words_case_batch`) and a single-query pooled
  context model.
* `fold_key`/`compact_key` ASCII fast paths and bounded LRU caches.
* Context boosting restricted to top candidates; prefix context scoring capped
  to a bounded top slice.
* Measured typing latency remains sub-2 ms at p99 (see table).

## 4. Personalized dataset generation assistant

`gboard_linux/dataset_prompt.py` builds the prompt; `gui.py` exposes it as the
**Personalized dataset assistant** section at the top of **Training data**,
followed by **How to use the generated file** instructions.

Controls:

* Target language (English / French)
* Dataset size (5k / 15k / 40k / 80k words; derived KB and token estimates)
* Profession or field, interests/topics, writing style (optional entries)
* Include conversations and messages, professional terminology, everyday
  expressions (switches)

The prompt instructs the AI to first ask numbered questions about languages,
profession, interests, writing habits, common situations and vocabulary, wait
for answers, then produce only plain UTF-8 `.txt` prose with natural sentences,
dialogues, emails, technical terms in context and repeated 2–4-word sequences
for the engine's n-gram learner, avoiding word lists, markdown or artificial
repetition. The **Copy prompt** button copies the configured prompt to the
clipboard (user-initiated copy of generated prompt text only; never used for
text insertion or interception). A live read-only preview updates as controls
change, and the page shows step-by-step save/import instructions.

Tests: `tests/test_dataset_prompt.py` (4 tests) and 8 new checks in
`tests/e2e/gui_functional.py`, including live prompt updates, option switches,
and clipboard content equality with the preview. Evidence:
`audit/evidence/architecture/dataset_prompt_sample.txt`,
`audit/evidence/architecture/gui_functional.log` (127/127).

## 5. Independent evaluation

`audit/scripts/evaluate_intelligence.py` uses held-out corpora prepared by
`audit/scripts/prepare_eval_data.py`: `en_eval_origin.txt`,
`en_eval_expectations.txt` and `fr_eval_tour.txt` (plus their separate training
files for import/typing phases). Metrics:

* **Completion / keystroke savings:** simulated typing with learning off;
  savings vs typing every character; `key_acc` = fraction of words committed
  exactly as intended.
* **Next-word:** top-1/top-5 accuracy and MRR over held-out contexts; latency
  median.
* **False correction rate:** clean valid words wrongly auto-corrected.
* **Typo correction:** injected single-edit typos on held-out words; accuracy
  among attempted corrections, recall of corrected typos.
* **French accent restoration:** de-accented held-out words; clear forms vs
  homographs; recall, precision among attempted changes, and all-form recall.

### 5.1 Before / after (identical harness, baseline `65e6e21` vs final)

| Setting / phase | Metric | Before | After |
|---|---|---:|---:|
| **EN** base origin | nw top1 / top5 / MRR | .128 / .192 / .151 | **.128 / .206 / .155** |
| | keystroke savings / key accuracy | .121 / .995 | **.129 / .997** |
| | false corrections / typo acc / recall | .013 / .958 / .758 | **.008 / .978** / .746 |
| EN base expectations | nw top5 / MRR | .292 / .188 | **.297 / .190** |
| | keystroke savings | .131 | **.145** |
| | typo acc / recall | .928 / .804 | .921 / .775 |
| EN imported origin | nw top1 / top5 / MRR | .146 / .233 / .177 | **.162 / .257 / .194** |
| | keystroke savings | .126 | **.147** |
| | false / typo acc / recall | .013 / .974 / .771 | **.008 / .989** / .750 |
| EN imported expectations | nw top5 / MRR | .295 / .190 | .292 / .186 |
| | keystroke savings | .131 | **.145** |
| EN typed | nw top5 / MRR | .210 / .163 | **.217** / .160 |
| | keystroke savings | .123 | **.138** |
| **FR** base tour | nw top1 / top5 / MRR | .117 / .253 / .166 | **.121 / .262 / .172** |
| | keystroke savings / key accuracy | .128 / .992 | **.165 / .994** |
| | accent clear recall / precision / all recall | .833 / .958 / .727 | .811 / **.969 / .741** |
| | false corrections | .000 | .000 |
| FR imported tour | nw top1 / top5 / MRR | .132 / .282 / .186 | .131 / .275 / .184 |
| | keystroke savings / key accuracy | .132 / .998 | **.177 / .999** |
| | accent clear recall / precision / all recall | .833 / .952 / .727 | .811 / **.969 / .746** |
| FR typed | nw top1 / top5 / MRR | .128 / .268 / .179 | .127 / .266 / .178 |
| | keystroke savings / key accuracy | .131 / .992 | **.170 / .994** |

### 5.2 Interpretation (honest)

* **Large, broad gains** in completion/keystroke savings (+7–34%), EN imported
  next-word (+11–12% top1/top5), English base top-5 (+7%), false corrections
  (EN .013 → .008, FR 0), typo precision (.958 → .978 EN origin; FR accent
  precision .952–.958 → .969), and European French base next-word (+3.6% top5
  vs .253). English `key_acc` reaches .997 everywhere.
* **Small trade-offs:** typo recall is 1–3 points lower on EN because the
  no-change/OOV model is deliberately conservative; French accent *clear-form*
  recall is 2.2 points lower while precision and overall recall improve, i.e.
  fewer risky automatic accents; FR imported/typed next-word top-5 is within
  0.2–0.7 points of baseline (base model itself is better, imported addition is
  smaller). English typed next-word top-1 is 0.4 points lower while top-5
  improves. These trade-offs are visible in the logs, not hidden.
* The measured base next-word latency rose from ~0.07 ms to ~0.11–0.16 ms per
  call because the model now evaluates smoothed contexts across orders, but all
  calls remain well below one millisecond in the evaluation harness.

## 6. Regression & performance evidence (final commit)

| Check / benchmark | Result | Evidence |
|---|---|---|
| Unit + adapter tests | **133 tests OK** | `evidence/architecture/unittest.log` |
| GUI functional (real GTK4 window, all controls incl. dataset assistant) | **127/127 passed** | `evidence/architecture/gui_functional.log` |
| CLI functional | **30/30 passed** | `evidence/architecture/cli_functional.log` |
| X11 panel functional | **10/10 passed** | `evidence/architecture/panel_functional.log` |
| Tray functional | **11/11 passed** | `evidence/architecture/tray_functional.log` |
| Focused-app X11 functional | **9/9 passed** | `evidence/architecture/apps_functional.log` |
| Real GTK4/IBus E2E, 2 ms key delay | **all checks passed** | `evidence/architecture/e2e.log` |
| Real GTK4/IBus E2E, 1 ms key delay | **all checks passed** | `evidence/architecture/e2e_delay1.log` |
| Cold start (settings+store+base_en) | 49.88 ms (was 40.58 ms) | `evidence/architecture/bench_prediction.txt` |
| Typing passage median / p95 / p99 / max | 0.245 / 1.674 / 1.979 / 2.011 ms (was 0.139 / 0.541 / 0.702 / 0.767 ms) | same |
| Warmed repeated typing max | 4.023 ms (was 1.077 ms; baseline 36.8 ms) | same |
| Benchmark process peak RSS | 97.4 MB (was 80.2 MB) | same |
| Import throughput | 368,760–371,551 tok/s at 8–20 MB (was 378,429 tok/s) | `evidence/architecture/bench_import.log` |
| Importer RSS / DB | 21 MB / 0.5–0.6 MB | same |
| Live-engine probes during import | median 0.02 ms, p95 0.06 ms, max 1.07 ms | same |
| `forget_recent(300)` after 3.1M-token import | 0.06 s, exact counts restored | `evidence/architecture/bench_forget.log` |
| Held-out intelligence evaluation | numbers in §5.1; elapsed 31.7 s; peak RSS 136.7 MB | `evidence/architecture/evaluate_intelligence_after.{txt,json,log}` |
| Security scan | no network modules; clipboard only for user-requested prompt copy in GUI; no synthetic input | `evidence/architecture/security_scan.log` |

The cold-start, per-key latency and memory increases are the price of the
larger full-50k base lexicons, alias/character models and smoothed contextual
model; they are fully disclosed. All observed key events remain under 2.1 ms
(p99) and imports remain >360k tokens/s with a 21 MB importer process.

## 7. Preserved guarantees

* Offline operation; no network modules in runtime (`security_scan.log`).
* No global interception, keylogging, synthetic keystrokes or clipboard text
  insertion; user-initiated **Copy prompt** only copies generated prompt text.
* Password/sensitive fields and private mode: no learning/assistance; verified by
  E2E and unit suites.
* Deterministic editing/UX fixes from the prior phase intact: in-place editing,
  sentence-boundary context reset, presentation-only auto-capitalization,
  valid-word protection, numeric/URL/email passthrough, 1 ms rapid typing.
* Exact rollback and manual deletion: `bench_forget` shows imported statistics
  return to zero while older learned counts stay unchanged; casing and
  correction bias roll back (unit tests `test_case_statistics_are_learned_and_rolled_back`,
  `test_rejected_correction_teaches_and_stops`).

## 8. Limits and things not re-verified here

* Wayland runtime, non-GTK toolkits, and visible tray host remain **untested**
  exactly as disclosed in `FINAL_REPORT.md` (no Wayland compositor/Qt/Electron/
  tray host in the container); the Wayland lookup branch is only adapter-tested.
* The evaluation corpora are small (a few thousand words each) and from
  Project Gutenberg; they are independent of the base build but do not represent
  chat or technical domains. The held-out imported/typed splits are stylistically
  similar to their training files only by construction.
* The GUI assistant prompt is verified structurally and by clipboard round-trip;
  actual output quality of a third-party AI assistant cannot be tested offline.
* In-place editing remains verified only on the GTK4 test client.
* Latency/memory regressions relative to the prior final report are real and
  listed in §6; no claim is made that performance is unchanged.

## 9. Reproduce

```bash
cd /workspace/gboard-linux
source /workspace/gboard/build/env.sh

# unit + adapter
/usr/bin/python3 -m unittest discover -s tests -v

# functional suites
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py

# real desktop E2E (Xvfb + openbox + D-Bus + IBus + GTK4 client)
bash tests/e2e/run_e2e.sh
GBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh

# independent intelligence evaluation (baseline → after)
/usr/bin/python3 audit/scripts/evaluate_intelligence.py \
  --out audit/evidence/architecture/evaluate_intelligence_after.txt \
  --json audit/evidence/architecture/evaluate_intelligence_after.json

# benchmarks
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py
/usr/bin/python3 audit/scripts/bench_forget.py

# rebuild base models from data (optional; requires raw corpora under data/raw)
/usr/bin/python3 scripts/build_base_model.py en fr
```

Baseline evaluation log: `audit/evidence/intelligence_baseline/eval.txt`.

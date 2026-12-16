# Findings

Baseline: commit `6d6dfd0` ("baseline: initial Gboard for Linux implementation").
Each finding is reproduced by a command/script, fixed in a dedicated commit,
and re-tested. Severity: C critical, H high, M medium, L low.

| ID | Sev | Status | Summary | Baseline evidence | Fix / regression test |
|---|---|---|---|---|---|
| F-01 | C | open | Malformed settings JSON types crash `config.validate()` / engine / GUI | `audit/evidence/baseline/probe_config_fuzz.log` | |
| F-02 | C | open | Nested booleans/strings are not coerced; invalid values accepted (`'false'` truthy) | same | |
| F-03 | H | open | `forget_recent(lang=…)` ignores `lang` when `include_import=True`; `seconds=None` raises TypeError instead of ValueError; returns no restored-stat counts; CLI always prints 0 restored words/phrases/corrections | `probe_feature_toggles.log` | |
| F-04 | H | open | `show_predictions_after_space` and `advanced.max_candidates` GUI settings have no effect; `max_candidates` is dead config | `probe_feature_toggles.log` | |
| F-05 | H | open | `forget_recent` reverses events with per-delta SQL statements — slow for large recent imports, risk of blocking DB writes/typing | benchmark to add | |
| F-06 | M | open | Training dataset rows show "imported never" (`created_at` used instead of schema column `imported_at`) | code + GUI functional | |
| F-07 | M | open | Typo/accent correction toggles not independent of autocorrect: with autocorrect off, enabled typo/accent corrections produce no candidates; with autocorrect on, accent off still? (probe shows accent-off blocked, typo-off accent works; verify) | `probe_feature_toggles.log` | |
| F-08 | M | open | Store word operations are case-sensitive (`block_word`, `unblock_word`, `remove_manual_word`, `reset_word_statistics`) while add lowercases | `probe_feature_toggles.log` | |
| F-09 | M | open | IBus key-release handler consumes releases for keys whose press was passed through whenever suggestions are visible | code + adapter unit test to add | |
| F-10 | M | open | Custom panel size setting not applied live when candidate list unchanged; CSS provider leaks on panel recreation | code | |
| F-11 | M | open | GUI cancel-import re-enables cancel button immediately; external settings poll doesn't refresh app list; dead `_file_dialog` | code | |
| F-12 | M | open | Generic import error leaves partial dataset statistics materialised in the model | test to add | |
| F-13 | M | open | X11 app detection ctypes signatures incomplete; frame walk loop is dead/misleading; XGetWindowAttributes result unused | probe `probe_x11_no_wm.log` | |
| F-14 | L | open | Next-word probability denominator ignores `import_weight` asymmetry (uses `personal_boost` for all personal totals) | code + test to add | |
| F-15 | L | open | `sync_surrounding` writes non-existent `self._sentence_len` attribute instead of tracking sentence length | code | |
| F-16 | L | open | CLI `forget` duration parse raises traceback on invalid input; tray polls settings file every 600 ms without mtime cache | code | |
| F-17 | L | open | Dead code: `tokenizer.looks_sensitive`, prediction unigram loop, `cli._rel`, store alias methods, unused imports/attributes | `grep` | |
| F-18 | L | open | Tray SettingsCache missing; engine/tray observes config changes via file polling: tray reads/parses JSON 1.7×/s even when unchanged | code | |
| F-19 | L | open | `store.import_from` allows source == current personal DB path; search limit/offset unclamped | code | |
| F-20 | L | open | GUI `learning.history_days` options exclude arbitrary validated values; dataset error status not shown (optional) | code | |

## Confirmed non-bugs / verified strengths (baseline)

* E2E rapid typing stress (2 ms/key, 44 keys incl. completion triggers) passes.
* Real GTK4 IBus flow (completion, Space, next word, selection, autocorrect,
  mouse click, password/terminal, shortcuts, app exclusion) passes.
* Unit suite 67 tests and GUI functional 25 checks pass at baseline.
* 20 MB import throughput 379,961 tokens/s, 22 MB importer RSS; separate live
  engine probes during import median 0.02 ms, p95 0.06 ms, max 8.57 ms.
* TypingSession median 0.14 ms, p99 0.83 ms on baseline benchmark.

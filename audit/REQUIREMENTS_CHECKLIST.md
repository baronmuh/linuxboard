# Requirements checklist

Status legend: **V** verified with executed evidence · **P** partially verified
(platform-dependent part untested) · **F** failed at baseline, fixed and
re-verified · **U** untested in this environment.

Evidence root: `audit/evidence/baseline/` (before fixes) and
`audit/evidence/final/` (after fixes). Requirement IDs are used in
`FINDINGS.md` and the final report.

| ID | Requirement | Baseline | Final | Evidence / notes |
|---|---|---|---|---|
| 1.1 | Native IME using standard framework (IBus/Fcitx5) | V | | Real IBus daemon + engine + component XML in `tests/e2e/run_e2e.sh` |
| 1.2 | Support both Wayland and X11 | P | | X11 verified E2E; Wayland branch implemented (native IBus popup), no Wayland compositor in container |
| 1.3 | Integrate with GTK, Qt, Electron, browsers, editors | P | | Real GTK4 IBus client verified; other toolkits use standard IBus and were not installed |
| 1.4 | Preserve user's existing keyboard layout | V | | Engine consumes keyval unicode, never changes XKB; FR accent/dead-key unit tests |
| 1.5 | Native composition, cursor, surrounding text, insertion | V | | Preedit/commit/lookup D-Bus calls; surrounding pull + push; panel uses SetCursorLocation; E2E |
| 1.6 | No global interception, keylogging, synthetic keys or clipboard | V | | Code audit: only IBus ProcessKeyEvent + CommitText; no uinput/xdo/XTest/clipboard APIs |
| 1.7 | Never interfere with mouse, scrolling, shortcuts, window manager | V | | Overlay is override-redirect, non-focusable; E2E mouse click + typing continues; non-chord keys passed through |
| 1.8 | Normal typing when unavailable/disabled | V | | E2E disabled pass-through `hi`; unit tests disabled/password/terminal; engine init failure fallback |
| 1.9 | Auto-disable assistance/learning in password & sensitive fields | V | | E2E password field masked, no panel/no learning; unit PASSWORD/PIN/PRIVATE hint |
| 2.1 | Context-aware predictive text | V | | Next-word context queries; E2E `I would like to` predictions; unit context tests |
| 2.2 | Word autocompletion | V | | `dev` → `development` E2E; unit tests |
| 2.3 | Next-word prediction | V | | E2E; unit tests; explicit-selection rule |
| 2.4 | Intelligent autocorrection | V | | `recieve` → `receive` E2E; threshold/bias tests |
| 2.5 | Typographical error detection | V | | `adn` → `and`; unit tests; independent toggle gap found (F-08) |
| 2.6 | Context-aware spelling & accent correction (EN/FR) | V | | `etre`/`recu` → `être`/`reçu`; `resume` context; E2E French unit tests |
| 2.7 | Personalized vocabulary | V | | Store + dictionary + import tests; E2E app exclusion/learning |
| 2.8 | Continuous learning from writing habits | V | | Typing ledger; unit counts/context tests; E2E normal vs private mode |
| 2.9 | Learn frequencies, word combinations, sentence patterns, style | V | | words/ngrams/assoc/corrections/style tables; importer and engine tests; style usage limited to statistics |
| 2.10 | Consider current word + surrounding sentence context | V | | `sync_surrounding`, context words, E2E Backspace/sentence context |
| 3.1 | Lightweight non-intrusive floating panel, up to 5 ranked suggestions, above cursor | V | | X11 overlay geometry verified in E2E (`above entry line`, mapped); screenshot |
| 3.2 | Follow cursor without stealing focus / interfering mouse/scroll | V | | E2E click suggestion then typing continues; SetCursorLocation repositions |
| 3.3 | Tab enters suggestion-selection mode | V | | E2E selection screenshot + state; unit tests |
| 3.4 | Arrow keys navigate suggestions | V | | E2E Down Down → `understand`; unit tests |
| 3.5 | Enter accepts highlighted suggestion | V | | E2E commit `understand` |
| 3.6 | Escape exits suggestion-selection mode | V | | Unit selection escape; E2E Escape outside selection passthrough/rejection |
| 3.7 | Space accepts active automatic completion then inserts space | V | | E2E `development ` |
| 3.8 | Outside selection navigation keys normal; Tab normal with no suggestions | V | | Unit Tab/arrow native tests; E2E observed Tab focus movement when no candidates |
| 4.1 | Distinct completion vs next-word vs autocorrection | V | | Unit + E2E scenarios; active fields separated |
| 4.2 | `dev`→`development` suffix uncommitted visually distinct; Space→`development `; typing updates/dismisses | V | | E2E + real screenshot with underlined suffix crop; unit continuation tests |
| 4.3 | Next-word predictions never auto-inserted by Space; explicit selection | V | | E2E double-Space stays `I would like to  `; Tab/Enter chooses |
| 4.4 | `recieve`+Space→`receive ` when enabled & confidence threshold met | V | | E2E; unit threshold/disabled tests |
| 4.5 | Space behaves normally when nothing active | V | | E2E double space; unit empty-buffer native test |
| 4.6 | All automatic acceptance behaviors configurable | F | | `show_predictions_after_space` setting had no effect (F-07); independent toggles gap (F-08) |
| 5.1 | Import large `.txt` datasets | V | | 20 MB: 2.58M tokens, 6.79 s, 22 MB RSS; CLI/GUI import tests |
| 5.2 | Learn vocab/frequencies/sequences/context/probabilities/expressions/sentence structures/style/terminology | V | | Importer builder payload tables; unit import assertions; `photobioreactor` completion |
| 5.3 | Efficient incremental processing, no memory blowup/freeze | V | | Importer benchmark; separate live-engine probe median 0.02 ms during import |
| 5.4 | Combine imports with continuous learning | V | | Unit forget-window/import + typing tests; E2E learning |
| 5.5 | Support user-generated training datasets (any UTF-8 text) | V | | Plain `.txt` import; docs mention generated sample text |
| 6.1 | Customizable global shortcut toggle | V | | E2E default + custom shortcut probe; GUI validation; hotkey unit tests |
| 6.2 | Config app on/off switch | V | | GUI functional switch test; E2E |
| 6.3 | Tray indicator/toggle where supported | P | | Tray menu/toggle logic exercised; no StatusIcon host in container |
| 6.4 | Clearly indicate active state | V | | Tray tooltip/pixbuf logic test; GUI status row; E2E status JSON |
| 6.5 | Instant activation/deactivation without restarting apps | V | | E2E shortcut off→on restores completion |
| 6.6 | Preserve settings/vocabulary/stats when disabled | V | | Disable only gates; unit/E2E counts persist |
| 6.7 | Disabled stops predictions/suggestions/corrections/learning | V | | E2E disabled passthrough; unit gate tests |
| 6.8 | Restore normal keyboard behavior immediately | V | | E2E pass-through `hi`; unit disabled tests |
| 6.9 | Configure start at login | V | | GUI autostart switch functional test; CLI `autostart` test |
| 6.10 | Global activation respects app exclusions | V | | App exclusion gate independent of enabled; E2E exclusion added/removed |
| 7.1 | Searchable vocabulary manager: view/search/filter/sort/frequency/dates | F | | GUI works, but dataset date bug and some word casing issues (F-05/GUI); vocab itself verified |
| 7.2 | Delete single/multi, reset per-word stats, remove associations/context/correction prefs | V | | Unit `delete_words` tests; GUI functional; association cleanup in store |
| 7.3 | Block words separately; per language; base dictionary untouched when deleting stats | V | | Unit tests; GUI; dictionary functional test |
| 7.4 | Time forgetting 5/15/30/60/custom reverses all recent learning incl. imports/corrections/ngrams | F | | Core works; `lang` filter ignored with imports + CLI zero counts (F-03/F-04) |
| 7.5 | Exact rollback example 100+5→100; preserve older knowledge; immediate cache invalidation | V | | Unit rollback tests; cache invalidation; benchmark to add for large windows |
| 7.6 | Rollback without full rebuild; ledger deltas, no raw conversations | V | | Event ledger design; no raw text stored; pruning keeps counts |
| 7.7 | Private mode: predictions on, learning off; config/tray/shortcut | V | | E2E private shortcut learns 0 vs normal 1; tray/GUI handlers |
| 8.1 | Configuration app: language selection/switching | V | | GUI functional English/French toggle + primary combo |
| 8.2 | Prediction/autocorrect/autocomplete/auto-accept/confidence/thresholds | F | | Present; two toggles were inert (F-07/F-08) |
| 8.3 | Keyboard shortcuts | V | | GUI functional valid/invalid shortcut; E2E |
| 8.4 | Panel appearance/size/positioning | F | | GUI controls & preview work; live panel did not update size until candidate change (F-09) |
| 8.5 | Training dataset import & management | F | | Import/cancel/remove work; dataset date wrong (`created_at`) (F-06) |
| 8.6 | Personal dictionary management | V | | GUI functional add/list; per language; case normalization gap F-12 |
| 8.7 | Learned vocabulary/stats management | F | | GUI functional search/block; case normalization gap |
| 8.8 | Recent learning deletion/custom durations | V | | GUI functional forget; CLI; custom dialog |
| 8.9 | Learning prefs/private mode | V | | GUI switches; E2E |
| 8.10 | Application-specific settings, whitelist/blacklist, terminal/editor exclusions | V | | GUI functional add/remove; unit app_excluded; E2E |
| 8.11 | Import/export/reset/backup personal models; reset settings | V | | Unit round trip; GUI/CLI paths; export/import/reset handlers |
| 8.12 | Global activation/startup preferences | V | | Assistant page switches; autostart test |
| 8.13 | Every feature independently enabled/disabled/customized | F | | Accent/typo toggles did not operate independently of autocorrect (F-08) |
| 9.1 | Clean native GTK4/Adwaita visual design, light/dark, hierarchy, no AI clichés | V | | 10-page screenshots reviewed; Adwaita theme colors; settings page screenshot in `docs/screenshots` |
| 9.2 | Sensible defaults, advanced separated, labels/descriptions/feedback | V | | Defaults tests; Advanced page; toasts/status; minor description fix noted |
| 10.1 | Near-instant predictions/corrections, no perceptible latency | V | | Baseline typing median 0.14 ms, p99 0.83 ms; cold prefix & prewarm optimization pending |
| 10.2 | Minimal CPU/RAM, efficient algorithms | V | | Engine RSS ~71 MB incl. GTK3 overlay, importer 22 MB; baseline profile in `bench_prediction.txt` |
| 10.3 | Incremental reversible learning, timestamped storage | V | | Ledger/events; retention pruning now called; benchmark |
| 10.4 | Non-blocking background processing (imports/rollback) | V | | GUI background thread + separate-process import benchmark; forget blocking benchmark to add |
| 10.5 | Fast startup | V | | Cold start measured 35.9 ms (base_en load + store); prewarm optimization pending |
| 10.6 | Stable, graceful fallback on unsupported apps/failure | V | | Per-key try/except returns False; panel fallback; engine init fallback; disabled tests |
| 10.7 | Fully local/offline, no transmission/API | V | | No network code in runtime package; audit grep |
| 10.8 | No unnecessary raw text; configurable retention | V | | Delta payloads only; `history_days` prunes typing ledger at startup/periodic/settings change |
| 10.9 | Learning/import/forgetting never interrupt typing | V | | Live-engine probes during 20 MB import median 0.02 ms; large-forget optimization pending |
| 11.1 | Powerful without complicated, intelligent without intrusive, complete user control | V | | Feature/UX review + screenshots; limitations documented |

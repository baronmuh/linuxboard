# Project status

LinuxBoard 1.0.x — status after the rejected-correction, native-interface, LinuxBoard rename/migration and GitHub-updater work.

## Verified results

| Check | Result | Evidence (`audit/evidence/linuxboard/final/`) |
|---|---|---|
| Unit / integration / contract tests | 175 passed, 0 failed, 0 skipped | `unittest.log` |
| CLI functional | 30/30 | `cli_functional.log` |
| GUI functional | 140/140 | `gui_functional.log` |
| Suggestion panel X11 | 10/10 | `panel_functional.log` |
| Tray indicator | 11/11 | `tray_functional.log` |
| Focused apps / native-interface classification | 12/12 | `apps_functional.log` |
| Real GTK4 + IBus + X11 E2E | 40/40 at 2 ms and 40/40 at 1 ms | `e2e.log`, `e2e_delay1.log` |
| Contract snapshots | Refreshed for LinuxBoard; active tests pass | `audit/evidence/linuxboard/contracts/` |
| Cold start / prediction | 48.44 ms cold; warm suggestions 0.002–0.016 ms median | `bench_prediction.txt` |
| Import | 277,051 tok/s on 8 MB corpus, 22 MB RSS, 0.5 MB DB; live engine median 0.03 ms | `bench_import.log` |
| Update mechanism | Local feed success, checksum failure, unsafe archive, interrupted recovery, post-health rollback pass; real GitHub `v1.0.3` check + install/verify passed (`github_update_actual.log`) | `tests/test_update.py`, update section in `REPORT.md` |
| Migration | User data/autostart migration, legacy layout cleanup, schema v5→v6 upgrade pass | `tests/test_migration.py` |

Performance is equivalent to the pre-rename baseline (50.21 ms cold, 274,620 tok/s import); no regression observed.

## Implemented in this change set

- **Rejected autocorrections:** deleting an automatically corrected word and deliberately retyping the original records explicit negative feedback (`corrections` rejected, `correction_rejections` deliberate marker, positive personal vocabulary/context evidence, style counter). The correction is no longer applied automatically; the preference persists across restarts and is reversible by forget/delete/reset, and respects private mode.
- **Native OS interface protection:** EWMH window types, compositor process identity, XDG desktop-entry `Categories` and logind `LockedHint` disable assistance by default in launchers, panels, menus, system settings, desktop search and lock/login screens. `exclusions.native_interfaces` and `exclusions.native_overrides` expose the default and per-application overrides in the Applications page; lock/login and password fields stay protected.
- **LinuxBoard rename + migration:** package `linuxboard`, command `linuxboard`, IBus engine/component `linuxboard`/`org.freedesktop.IBus.LinuxBoard`, D-Bus `org.linuxboard.*`, XDG paths `linuxboard`, `LINUXBOARD_*` environment variables, updated docs/tests/screenshots/repository references. `linuxboard/migration.py` migrates legacy user config, personal DB, autostart and installed entrypoints idempotently; schema v5→v6 is additive.
- **GitHub updates:** Updates page + `linuxboard update check|install`; official repository `baronmuh/linuxboard`; release archive + `SHA256SUMS`; HTTPS host validation; staged and post-install health checks; atomic swap with journal/backup; automatic rollback; IBus reload and settings relaunch on success. Normal typing/learning stays offline.
- **Docs/contracts:** refreshed `README.md`, `AGENTS.md`, `docs/SPEC.md`, `ARCHITECTURE.md`, `CONTRACTS.md`, `PROJECT_MAP.md`, `DECISIONS.md` (ADR-010…014), active contract baseline under `audit/evidence/linuxboard/contracts/`.

## Known limitations / unverified

- No dictionary word segmentation for space-free scripts; grapheme-level next-token prediction (top-1 ≈0.17 for Chinese in the 14-language evaluation).
- Accuracy on very small corpora for morphologically rich languages (Korean/Turkish/Hindi) is modest.
- RTL overlay visual layout was not inspected visually; logical tokenization/prediction and the adaptive prompt were tested.
- Continuous scripts do not retroactively autocorrect already-committed characters.
- Live third-party AI compliance with the dataset prompt cannot be tested offline; corpus-quality properties were evaluated experimentally.
- Wayland native windows do not expose focused application identity through IBus; automatic native-interface window classification is X11-only, while lock detection uses logind and manual exclusions still work.
- Wayland/Qt/Electron/browser integration was not all E2E tested; X11 E2E is included.
- Update mechanism was verified with a local HTTP release server for all failure modes and with the published GitHub release for real release metadata/artifact installation; GitHub rate limits or network outages surface as clear errors without modifying the installation.
- Line coverage/type checking are not configured.

## Non-regression gate

```bash
cd /workspace/linuxboard
source /workspace/linuxboard_env.sh
export LINUXBOARD_BASE_DIR="$PWD/tests/fixtures"
/usr/bin/python3 -m unittest discover -s tests
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
bash tests/e2e/run_e2e.sh
/usr/bin/python3 audit/scripts/capture_baseline_snapshot.py --out /tmp/linuxboard-current --compare audit/evidence/linuxboard/contracts
```

Performance benchmark comparison against `audit/evidence/restructure/baseline/bench_*.log` is required when touching prediction, tokenizer, store or importer hot paths.

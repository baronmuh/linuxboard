# LinuxBoard validation report

This report accompanies objective evidence for the rejected-auto-correction, native-interface, LinuxBoard rename/migration and GitHub-updater work. All logs are under `audit/evidence/linuxboard/final/` and active contract snapshots are under `audit/evidence/linuxboard/contracts/`. Historical pre-restructure snapshots remain under `audit/evidence/restructure/baseline/` and were not used to hide changes.

## Reproduction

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
LINUXBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py
/usr/bin/python3 audit/scripts/capture_baseline_snapshot.py --out /tmp/linuxboard-current --compare audit/evidence/linuxboard/contracts
```

## Results

- Unit/integration/contract suite: **175 passed, 0 failed, 0 skipped** (`final/unittest.log`).
- CLI functional: **30/30** (`final/cli_functional.log`).
- GUI functional: **140/140** (`final/gui_functional.log`), including check/error/success UI flows of the Updates page.
- Panel: **10/10**; tray: **11/11**; focused apps/native-interface classification: **12/12**.
- Real GTK4 + IBus + X11 E2E: **40/40 at 2 ms** and **40/40 at 1 ms** (`final/e2e.log`, `final/e2e_delay1.log`).
- Contract snapshots: 9 snapshots regenerated for LinuxBoard and all 7 active contract tests pass.
- Performance: cold start **48.44 ms** (baseline 50.21 ms); warm suggestion medians 0.002–0.016 ms; import **277,051 tok/s** on 8 MB (baseline 274,620 tok/s), 22 MB RSS, 0.5 MB DB, live engine median 0.03 ms (`final/bench_prediction.txt`, `final/bench_import.log`).

## New verification coverage

### Rejected autocorrections (`tests/test_engine.py::RejectedCorrectionTests`)
- Automatic correction of `recieve` → `receive`, then deleting the corrected word and retyping `recieve` records accepted/rejected `(1,1)` plus deliberate rejection `{receive:1}`, learns the original in vocabulary and context associations, suppresses automatic correction in new sessions, and survives restarts.
- Works for English, French fixture (`etre` → `être`) and import-only Spanish (`cancion` → `canción`), with no base dictionary for Spanish.
- Ordinary replacement (`other`) and partial retyping are not misclassified as rejection.
- `forget_recent` restores exactly zero bias/deliberate/word counts; `delete_words` removes feedback; private mode persists no feedback while suppressing in-session; new sessions remain uncorrected after restart.

### Native OS interface protection (`tests/test_support.py`, `tests/e2e/apps_functional.py`)
- Default exclusion for desktop shell, window-type and desktop-entry categories.
- Per-app `native_overrides` allows non-sensitive interfaces, while lock-screen context always excludes and cannot be overridden.
- Real EWMH `_NET_WM_WINDOW_TYPE_DOCK` window classified as native interface via `x11_interface_info`; override honored on a real X11 window.
- Desktop `.desktop` `Categories=Settings` detected without hardcoded app-name lists; lock detection path tested with logind result mocked and real `loginctl` fallback.

### Rename and migration (`tests/test_migration.py`)
- Legacy config directory, personal database (with a manual word), and autostart entry migrate into LinuxBoard paths; modes 0700/0600 preserved; autostart rewritten without legacy branding.
- Migration is idempotent and does not overwrite new settings.
- Legacy environment override remains honored as a migration identifier.
- `scripts/install.sh` migrates legacy personal DB and removes legacy root/bin/IBus component while installing new `linuxboard` command/component.
- Old schema v5 database upgrades additively to v6 and keeps manual words/learning.
- Repository search: no legacy branding outside `linuxboard/migration.py`, migration tests/constants, and the legitimate English word `springboard` in the raw frequency corpus.

### GitHub update mechanism (`tests/test_update.py`)
Using a local HTTP feed (explicit test override) and isolated installed prefixes:
- Release metadata check: installed 1.0.0 → latest 1.0.1, notes and asset URLs.
- Full update: checksum verified, staged health check, journaled backup, atomic program swap, post-install health check, data preserved (manual word retained), launcher/IBus component refreshed, backup/journal cleaned.
- Checksum mismatch: rejected before swap; old version and data intact.
- Unsafe archive (`../evil`): rejected; no path escape; old version intact.
- Post-install health failure (simulated after swap): automatic rollback restores old version, launcher/component, database/settings backup, journal/backup cleaned; error message says previous version restored.
- Interrupted update: stale journal + partial swap recovery restores the previous version.
- Security validation rejects non-GitHub HTTPS and untrusted HTTP URLs except explicit local test feed; version parsing rejects non-semver.

## Real GitHub release verification

- Public repository: `https://github.com/baronmuh/linuxboard` (renamed from the previous repository; default branch `main`).
- Published stable releases: `v1.0.0`, `v1.0.1`, `v1.0.2`, `v1.0.3`, each with `linuxboard-<version>.tar.gz` and `SHA256SUMS` assets.
- Installed `v1.0.3` from the public tag into an isolated prefix, added a personal word, then ran `linuxboard update check --json` and `linuxboard update install --force --json` against the real GitHub release (no local feed override):
  - Check reported `current=1.0.3`, `latest=1.0.3`, release URL `https://github.com/baronmuh/linuxboard/releases/tag/v1.0.3`.
  - Install returned `ok=true`, `installed=1.0.3`, `health=ok`, `rolled_back=false` after downloading the official asset over HTTPS, verifying SHA-256, staged and post-install health checks, and preserving the manual word (`manual_words=1`).
  - Logs: `audit/evidence/linuxboard/final/github_update_check.json`, `github_update_install.json`, `github_update_actual.log`.
- `v1.0.3` switched latest-release discovery to GitHub's official `/releases/latest` redirect (no unauthenticated API quota). Earlier `v1.0.0`–`v1.0.2` artifacts used the GitHub API and were subject to shared-IP unauthenticated rate limiting during testing; true version-upgrade, checksum failure, unsafe archive, rollback and interruption recovery are verified by `tests/test_update.py` against a local HTTP feed.

## Remaining limitations

See `docs/STATUS.md` (space-free segmentation, small-corpus morphology, RTL visual layout, Wayland focused-window identity, live third-party AI compliance, update network errors handled without modifying install).

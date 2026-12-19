# Project status

LinuxBoard supports local Unicode-aware word prediction, completion and correction, personalized language models, reversible learning and dataset management through the CLI and graphical settings application. The IBus adapter supports native candidate popups and an optional floating suggestion panel on X11.

## Known limitations

- Continuous writing systems use grapheme-level prediction. Dictionary word segmentation and retroactive correction of already-committed characters are currently unavailable.
- Prediction quality depends on the size and relevance of the user's training corpus.
- Generated training text depends on the external model's ability to follow the dataset prompt.
- Wayland does not universally expose focused application identity through IBus. Automatic native-interface window classification is available on X11. Manual exclusions and logind lock detection are supported.
- Wayland, Qt, Electron, browsers and right-to-left overlay presentation require additional platform-specific verification.

## Verification

Run the following suites from the repository root with the dependencies listed in the README. Contract tests use the fixtures in `tests/fixtures/contracts/`.

```bash
export LINUXBOARD_BASE_DIR="$PWD/tests/fixtures"
/usr/bin/python3 -m unittest discover -s tests
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
bash tests/e2e/run_e2e.sh
```

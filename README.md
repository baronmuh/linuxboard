# Gboard for Linux

**Gboard-style typing suggestions for your Linux keyboard — local, private, open source.**

Gboard for Linux adds smart word completion, next-word suggestions and autocorrection to any text field on your Linux desktop, using your normal physical keyboard. It works as a native IBus input method, so it can help you in your browser, email client, chat app, text editor and office applications without cloud services, telemetry or keyboard interception.

![Completion](docs/screenshots/completion.png)

## What does it do?

- **Suggests the rest of your word** as you type. Press `Space` to accept an inline completion (for example `dev` → `development `).
- **Predicts your next words** from what you just wrote. Predictions are only suggestions — `Space` never inserts them automatically.
- **Corrects typos confidently** when you press `Space` (for example `recieve ` → `receive `) and restores missing accents/diacritics learned from your data.
- **Learns your vocabulary and style** as you type, and can learn much more from `.txt` files you import.
- **Speaks your language** — English is included out of the box; Spanish, Arabic, Chinese, Japanese, Korean, Hindi, Thai, Turkish, German and any other language can be added and taught from a text file, with no code changes.
- **Respects your privacy** — everything stays on your computer. No account, no internet connection, no raw typing history.
- **Stays out of the way** — pauses in password fields, terminals and apps you exclude, and has a private mode where it suggests without learning.
- **Includes a friendly settings app** to change behaviour, manage languages, import training text and create a personalised dataset prompt for ChatGPT or another assistant.
- **Includes a command-line tool** for scripts and desktop shortcuts.

| Next-word suggestions | Keyboard selection |
|---|---|
| ![Next word](docs/screenshots/next_word.png) | ![Selection](docs/screenshots/selection.png) |

## Requirements

- A Linux desktop using **IBus** (standard on GNOME, Zorin, Ubuntu, Fedora, and most desktops).
- Python 3.10 or newer.
- PyGObject with GTK 4, libadwaita, Pango and IBus GI bindings.
- X11 or Wayland. The settings app, typing, predictions, learning and shortcuts work on both. The optional floating suggestion bar is drawn directly on X11; on Wayland the desktop's native IBus suggestion popup is used instead.

## Installation

Installing does **not** need `root` after the system packages below are installed. Everything goes into your personal `~/.local` folder.

### 1. Install the system packages

**Debian / Ubuntu / Zorin OS**

```bash
sudo apt update
sudo apt install -y python3 python3-gi python3-gi-cairo \
  gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-pango-1.0 \
  gir1.2-ibus-1.0 ibus ibus-gtk4 fonts-cantarell
```

**Fedora**

```bash
sudo dnf install -y python3-gobject gtk4 libadwaita ibus ibus-gtk4
```

**Arch Linux / Manjaro**

```bash
sudo pacman -S --needed python-gobject gtk4 libadwaita ibus
```

### 2. Download the project

```bash
git clone https://github.com/baronmuh/gboard-linux.git
cd gboard-linux
```

If you prefer not to use Git, download the ZIP from the GitHub page, unzip it and open a terminal in that folder.

### 3. Install it for your user

```bash
chmod +x scripts/install.sh scripts/uninstall.sh scripts/gboard-engine-run
./scripts/install.sh
```

This installs the program in `~/.local/share/gboard-linux` and creates the `gboard` command in `~/.local/bin`.

If `gboard` is not found afterwards, make sure `~/.local/bin` is in your `PATH`:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc
```

### 4. Turn it on

Restart IBus so it finds the new input method, then select Gboard:

```bash
ibus restart
ibus engine gboard
```

You can also log out and log back in, then choose **Gboard Assistant** in your desktop's IBus input-source settings.

### 5. Open the settings window

```bash
gboard gui
```

If the command is not on your `PATH`, run `~/.local/bin/gboard gui`.

## Try it in 30 seconds

1. Open any text field — a browser search box, a text editor, an email or a chat message.
2. Type `dev` slowly: an inline completion such as `development` appears. Press **Space** to accept it.
3. Type `recieve` and press **Space**: it is corrected to `receive `.
4. Press **Tab** to enter suggestion selection, use the **arrow keys** to choose, and press **Enter** to accept. Press **Esc** to cancel.
5. Open a password field: suggestions and learning switch off automatically.
6. Run `gboard doctor` if you want a quick health check.

## Using the keyboard

| Key | What it does |
|---|---|
| **Space** | Accepts the shown inline completion or applies a confident autocorrection. If there is nothing to accept, it types a normal space. Next-word predictions are never inserted automatically. |
| **Tab** | Enters suggestion-selection mode, or moves to the next suggestion when already selecting. |
| **Arrow keys** | Move through suggestions in selection mode; otherwise they move the text cursor normally. |
| **Enter** | Accepts the highlighted suggestion in selection mode; otherwise behaves as a normal Enter. |
| **Esc** | Cancels selection, or dismisses/corrects the current suggestion and passes through normally. |
| **Mouse click** | Clicking a suggestion in the bar inserts it without taking focus away from your app. |

Default shortcuts: `Ctrl+Alt+G` turns the assistant on/off; `Ctrl+Alt+P` toggles private mode. Both can be changed in the settings.

## Screenshots

| Settings — Appearance |
|---|
| ![Settings window](docs/screenshots/settings-appearance.png) |

## Settings at a glance

Open **`gboard gui`** to find:

- **Assistant** — on/off, private mode, current languages, add/remove languages (any language code), primary language and start-at-login.
- **Suggestions** — switch completion, next-word suggestions, autocorrection, accent restoration and capitalisation on or off; adjust suggestion count and confidence.
- **Appearance** — live preview, suggestion bar position and size, suffix style and colour.
- **Learning & privacy** — control what is learned, undo recent learning for a time window, reset learned data.
- **Personal dictionary** — add your own words or block unwanted ones.
- **Learned vocabulary** — search, inspect, delete, reset or block learned words.
- **Training data** — import `.txt` training files with progress and exact cancellation, manage imported datasets, and use the **dataset assistant** to create a ready-to-copy prompt for ChatGPT or another AI to generate personalised training text.
- **Applications** — choose apps where Gboard should be excluded (or only included), and exclude terminals.
- **Shortcuts & startup** — set global shortcuts and enable the tray indicator.
- **Advanced** — fine-tune weights, backup/restore your personal model, reset settings.

All settings are saved locally and picked up automatically.

## Adding languages and training data

English works immediately with the included English model. Any other language can be added in **Settings → Assistant → Add a language** (for example `es`, `ar`, `zh`, `tr`, `hi`, `sw`), or from the terminal:

```bash
gboard language add es --name "Español"
gboard import my_spanish_texts.txt --lang es --name "My Spanish corpus"
```

The `.txt` file should be natural sentences and paragraphs in that language. **Training data → Personalized dataset assistant** can generate a prompt to give to ChatGPT or another AI so it writes a large, varied, personalised training file in the language you choose.

You can also delete or reset learned data per language or per word without touching other languages. Removing a language from the active list keeps its learned statistics unless you explicitly choose to delete them.

## Privacy and safety

- **100% local and offline.** No network calls, no telemetry, no accounts.
- **No keyboard interception or keylogging.** Gboard only receives key events that IBus sends to the active input method.
- **No raw typing history.** Learning stores small counts and statistical model entries, not sentences or documents.
- **Passwords and sensitive fields are skipped automatically** through IBus input-purpose hints. Excluded apps and terminals are skipped too.
- **Private mode** keeps suggestions working but turns learning off temporarily.
- **Undo learning exactly:** forget recent learning from a chosen time window, remove a training dataset and its exact contribution, or reset everything.
- **Private local files:** personal data is stored in your user data directory with owner-only permissions.
- Typed text and personal statistics are never sent anywhere.

## Troubleshooting

**`gboard: command not found`** — add `~/.local/bin` to your `PATH` (see step 3 above), or run `~/.local/bin/gboard`.

**`ibus engine gboard` does nothing / says no engine** — run `ibus restart`, then `ibus list-engine | grep -i gboard`. Check that `~/.local/share/ibus/component/gboard.xml` exists; log out and back in if needed. On minimal systems start the daemon with `ibus-daemon -drx`.

**Suggestions do not appear in an app** — click inside the text field and make sure Gboard is the active IBus engine (the IBus tray/indicator should show Gboard). Terminal apps are excluded by default; you can change exclusions in Settings → Applications. Some apps that bypass IBus or use native Wayland input methods may not support any IBus engine.

**`gi` / GTK / Adwaita import errors** — install the system packages from step 1; Gboard is tested with the distribution Python and needs the GI typelibs listed above.

**Suggestion bar does not appear on Wayland** — this is expected: Wayland applications cannot position arbitrary windows at the text caret, so Gboard uses the desktop's native IBus suggestion popup instead. Typing, predictions, corrections, learning and the settings window still work.

**GNOME has no tray icon** — stock GNOME Shell does not show legacy tray icons; use the settings app, `gboard` commands or the global shortcuts instead.

**`gboard doctor`** prints the settings path, personal data path, installed model files, IBus engine and autostart status.

**Uninstall**

```bash
./scripts/uninstall.sh
```

This removes the program and IBus component. Your personal settings and learned data are kept. You can delete them yourself if you want a completely fresh start (see the paths printed by `gboard doctor`).

## How it works (short version)

Gboard registers a standard IBus input method called `gboard`. When Gboard is active, IBus sends it your typing events, and Gboard shows completions, predictions and corrections using a small local statistical model. When you accept a suggestion, it is inserted through IBus's normal commit mechanism — the same mechanism other input methods use. If Gboard is disabled, excluded, in a password field, or has nothing to suggest, your keys pass through untouched.

The engine is written in Python and uses SQLite for local statistics. It has no third-party Python dependencies beyond the system GTK/IBus bindings.

## Development and documentation

Technical documentation lives in the repository:

- [`AGENTS.md`](AGENTS.md) — workflow and rules for AI-assisted work.
- [`docs/SPEC.md`](docs/SPEC.md) — functional specification and acceptance criteria.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — modules, data flow and boundaries.
- [`docs/CONTRACTS.md`](docs/CONTRACTS.md) — public APIs, schema, CLI and configuration contracts.
- [`docs/PROJECT_MAP.md`](docs/PROJECT_MAP.md) — feature → files → tests map.
- [`docs/DECISIONS.md`](docs/DECISIONS.md) — architectural decisions and rationale.
- [`docs/STATUS.md`](docs/STATUS.md) — verified status, limitations and backlog.
- [`audit/`](audit/README.md) — reproducible evidence, benchmarks and audit history.

Run the test suites from a clone:

```bash
source /workspace/gboard/build/env.sh   # only in the original development container; not needed on a normal desktop
python3 -m unittest discover -s tests
python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" python3 tests/e2e/gui_functional.py
bash tests/e2e/run_e2e.sh
```

## Known limitations

- No dictionary-based word segmentation for languages written without spaces (Chinese, Japanese, Thai); these use character-level prediction instead.
- Accuracy on very small training corpora for morphologically rich languages (Korean, Turkish, Hindi) is modest; more text improves results.
- The X11 suggestion overlay layout for right-to-left languages has not been visually verified in this environment, although RTL text is handled logically.
- Continuous-script mode predicts the next character but does not retroactively autocorrect already-committed characters.
- Third-party AI compliance with the dataset-generation prompt cannot be tested offline; the prompt's guidance is based on corpus-quality experiments included in `audit/`.
- Wayland, Qt, Electron and browser integration were not all end-to-end tested in this environment; X11 E2E tests are included.

## License

MIT — see [`LICENSE`](LICENSE).

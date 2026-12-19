# LinuxBoard

**Smart typing assistance for Linux. Free, open source and offline.**

LinuxBoard helps you type faster with word completion, next-word predictions and autocorrection. It runs as an IBus input method and works with your existing keyboard in applications that support IBus.

![LinuxBoard word completion](docs/screenshots/completion.png)

## Features

- Predicts and completes words as you type.
- Corrects typos and restores accents using learned vocabulary.
- Learns your writing style and remembers corrections you reject.
- Supports English out of the box and learns other languages from text files.
- Offers private mode, application exclusions and a personal dictionary.
- Includes graphical settings, a command-line tool and automatic update rollback.

| Next-word suggestions | Training data |
|---|---|
| ![Next-word suggestions](docs/screenshots/next_word.png) | ![Training data](docs/screenshots/settings-training.png) |

## Install

You need a Linux desktop with **IBus**, Python 3.10 or newer, and the following system packages.

### 1. Install dependencies

**Ubuntu / Debian / Zorin OS**

```bash
sudo apt update
sudo apt install -y python3 python3-gi python3-gi-cairo \
  gir1.2-gtk-4.0 gir1.2-gtk-3.0 gir1.2-adw-1 gir1.2-pango-1.0 \
  gir1.2-ibus-1.0 ibus ibus-gtk4 fonts-cantarell
```

**Fedora**

```bash
sudo dnf install -y python3-gobject gtk4 gtk3 libadwaita ibus ibus-gtk4
```

**Arch Linux / Manjaro**

```bash
sudo pacman -S --needed python-gobject gtk4 gtk3 libadwaita ibus
```

### 2. Install and activate LinuxBoard

```bash
git clone https://github.com/baronmuh/linuxboard.git
cd linuxboard
bash scripts/install.sh
ibus restart
ibus engine linuxboard
```

LinuxBoard installs in `~/.local` and preserves existing personal data when upgrading. You can also select **LinuxBoard Assistant** in your desktop's IBus input-source settings.

Open the settings with:

```bash
linuxboard gui
```

If the command is unavailable, run `~/.local/bin/linuxboard gui`. In **Overview**, choose **Activate** if another input method is selected.

## Using LinuxBoard

Type normally in a text field. For example, `dev` may suggest `development`, and `recieve` may be corrected to `receive` when you press Space.

| Key | Action |
|---|---|
| Space | Accept an inline completion or confident correction, otherwise type a space. |
| Tab | Select or cycle through suggestions. |
| Arrow keys | Navigate suggestions in selection mode. |
| Enter | Accept the selected suggestion. |
| Esc | Cancel selection. |
| Ctrl+Alt+G | Toggle LinuxBoard. |
| Ctrl+Alt+P | Toggle private mode. |

Next-word predictions require explicit selection. Keyboard shortcuts can be changed in settings.

## Languages and training

English is included. To add another language, open **Languages → Add a language**, then import natural text in **Training data**.

**Training data → Create training text** creates a prompt for ChatGPT or another AI to generate training text suited to your vocabulary, language and writing habits. Save the generated text as a UTF-8 `.txt` file and import it into LinuxBoard.

You can also import a language from the terminal:

```bash
linuxboard language add es --name "Español"
linuxboard import my_spanish_texts.txt --lang es
```

Manage or remove datasets, add dictionary words and undo learning through the settings window.

## Privacy

Typing and learning happen entirely on your computer, without accounts or telemetry. LinuxBoard stores learned statistics locally and pauses assistance in password fields and excluded applications. Private mode keeps suggestions available while pausing learning. Network access is used when you explicitly check for or install updates.

## Update or uninstall

Open **More settings → Updates** to install the latest stable release. Updates are verified, preserve personal data and roll back automatically if installation fails.

Alternatively, use the terminal:

```bash
linuxboard update check
linuxboard update install
```

To uninstall LinuxBoard while keeping your personal data, run `bash scripts/uninstall.sh` from the project folder.

## Help

- Run `linuxboard doctor` to check your installation.
- If suggestions are missing, verify that LinuxBoard is the active IBus engine and that the application is not excluded.
- On X11, LinuxBoard can display a floating suggestion bar. On Wayland, it uses the native IBus popup.
- Languages without spaces use grapheme-based predictions. Some desktop integrations are platform dependent.

See the [functional specification](docs/SPEC.md), [architecture](docs/ARCHITECTURE.md) and [project status](docs/STATUS.md) for technical details and verification commands.

## License

[MIT](LICENSE)

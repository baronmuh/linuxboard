# Gboard for Linux

A local, private, language-agnostic typing assistant for Linux that brings completion, next-word prediction and autocorrection to a physical keyboard through a native **IBus input-method engine**. It works without keyboard interception, synthetic keystrokes, clipboard editing or network access.

English is the only bundled/default language. Any other language can be added in the configuration app or CLI and learned from `.txt` imports — no source-code changes or per-language rules.

## Documentation (source of truth)

- [`AGENTS.md`](AGENTS.md) — permanent workflow/protocol for AI-assisted work.
- [`docs/SPEC.md`](docs/SPEC.md) — functional specification and acceptance criteria.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — modules, dependencies and data flow.
- [`docs/CONTRACTS.md`](docs/CONTRACTS.md) — APIs, SQLite/config/CLI/event contracts.
- [`docs/PROJECT_MAP.md`](docs/PROJECT_MAP.md) — task → files → tests → contract map.
- [`docs/DECISIONS.md`](docs/DECISIONS.md) — architectural decisions and rationale.
- [`docs/STATUS.md`](docs/STATUS.md) — verified state, limitations, backlog, verification commands.
- [`audit/README.md`](audit/README.md) — reproducible evidence and historical phase reports.

## Quick start

Runtime requires Python 3 with PyGObject, GTK 4 + libadwaita, Pango and IBus GI bindings. In this container they are available via:

```bash
cd /workspace/gboard-linux
source /workspace/gboard/build/env.sh
bash scripts/install.sh          # per-user install; --prefix PREFIX also supported
gboard gui                       # configuration application
gboard doctor                    # diagnostics
```

Typical CLI commands:

```bash
gboard status [--json]
gboard enable | disable | toggle
gboard private [on|off|toggle]
gboard import FILE.txt --lang any-code [--name NAME]
gboard language list|add|set|remove [--purge]
gboard datasets list|remove ID
gboard word add|remove|block|unblock|reset|delete WORD --lang CODE
gboard search [QUERY] [--lang CODE] [--sort recent|freq|alpha|learned]
gboard forget 5m|15m|--minutes N
gboard export-model PATH; gboard import-model PATH
gboard reset [--drop-manual] [--drop-blocked]
gboard set KEY VALUE
gboard gui [--page assistant|suggestions|appearance|learning|dictionary|vocabulary|training|applications|shortcuts|advanced]
gboard tray
```

## Features

- **Prediction and correction**: inline completion with distinct suffix, next-word/grapheme predictions, Tab/arrows/Enter selection, confident Space autocorrection, diacritic/accent restoration, learned casing, correction-preference learning; Space never auto-inserts next-word suggestions.
- **Privacy and control**: private mode, password/PIN gating, per-application rules, optional terminal exclusion, exact time-window rollback, dataset rollback, manual/blocked words, export/import, private file permissions, fully offline.
- **Universal languages**: English bundled (`base_en.db`); every other language is import-only via `EmptyBaseModel`; Unicode grapheme/word tokenizer supports combining marks, RTL, no-space scripts, mixed-script typing; per-language metadata/profile and GUI/CLI manager.
- **Dataset assistant**: Training data page builds a language-adaptive interview prompt with dialect/script/direction/spacing/casing guidance, corpus-quality rules and multi-batch generation separated by `---`.
- **Linux integration**: native IBus engine, X11 overlay or Wayland native lookup, tray indicator, XDG autostart, global shortcuts, GTK4/Adwaita settings with live preview.

Screenshots: [`docs/screenshots/`](docs/screenshots/).

## Tests and benchmarks

```bash
source /workspace/gboard/build/env.sh
/usr/bin/python3 -m unittest discover -s tests          # unit + adapter + contract tests
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
bash tests/e2e/run_e2e.sh
GBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py
/usr/bin/python3 audit/scripts/bench_forget.py
```

Baseline results and non-regression snapshots: `audit/evidence/restructure/baseline/VERIFICATION.md` and `docs/STATUS.md`.

## Layout

```text
gboard_linux/   runtime package (core model, storage, engine, adapters, GUI/CLI)
tests/          unit, adapter, contract and E2E tests + benchmark
scripts/        install/uninstall/engine launcher/base-model builder
data/, audit/   corpora, evidence and reproducible experiment scripts
docs/           living specifications, contracts and project map
ibus/           IBus component XML
```

License: MIT — see [`LICENSE`](LICENSE).

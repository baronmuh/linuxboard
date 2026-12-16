"""Gboard for Linux — a private, local typing assistant IME for the Linux desktop.

The package is split into framework-independent core logic (tokenizer, base
language models, personal statistics store, prediction engine, learning ledger,
dataset importer) and thin desktop adapters (IBus engine, D-Bus daemon/tray,
GTK4/Adwaita configuration app).
"""

__version__ = "1.0.0"
APP_ID = "gboard-linux"
DBUS_NAME = "com.gboardlinux.Assistant"
DBUS_PATH = "/com/gboardlinux/Assistant"

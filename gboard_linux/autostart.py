from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import paths


def autostart_apply(enabled: bool) -> Path:
    p = paths.autostart_path()
    if enabled:
        p.parent.mkdir(parents=True, exist_ok=True)
        launcher = shutil.which("gboard")
        if launcher:
            exec_line = launcher
        else:
            exec_line = f"{sys.executable} -m gboard_linux.cli"
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Gboard for Linux\n"
            "Comment=Typing assistant tray indicator\n"
            f"Exec={exec_line} tray\n"
            "Icon=input-keyboard\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
            "Categories=Utility;\n"
        )
        p.write_text(content, encoding="utf-8")
        try:
            os.chmod(p, 0o644)
        except OSError:
            pass
    else:
        try:
            p.unlink()
        except FileNotFoundError:
            pass
    return p

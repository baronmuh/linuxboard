from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

LEGACY_APP_DIR = "gboard-linux"
LEGACY_ENV_HOME = "GBOARD_HOME"
LEGACY_ENV_BASE = "GBOARD_BASE_DIR"
LEGACY_COMMAND = "gboard"
LEGACY_MODULE = "gboard_linux"
LEGACY_AUTOSTART = "gboard-linux.desktop"
LEGACY_COMPONENT = "gboard.xml"
LEGACY_DISPLAY = "Gboard for Linux"
_PERSONAL_FILES = ("personal.db", "personal.db-wal", "personal.db-shm")
_MIGRATED = False


def reset_migration_state() -> None:
    global _MIGRATED
    _MIGRATED = False


def legacy_env_home() -> str | None:
    return os.environ.get(LEGACY_ENV_HOME)


def legacy_env_base() -> str | None:
    return os.environ.get(LEGACY_ENV_BASE)


def _private_mode(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _copy_missing_tree(src: Path, dst: Path) -> None:
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target, follow_symlinks=False)
        _private_mode(target, 0o600)


def _migrate_config_dir(home: Path) -> None:
    base = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    old = base / LEGACY_APP_DIR
    new = base / "linuxboard"
    if old.is_dir() and old.resolve() != new.resolve():
        if not new.exists():
            try:
                shutil.move(str(old), str(new))
            except OSError:
                new.mkdir(parents=True, exist_ok=True)
                _copy_missing_tree(old, new)
        else:
            _copy_missing_tree(old, new)
        _private_mode(new, 0o700)


def _migrate_data_dir(home: Path) -> None:
    base = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))
    old = base / LEGACY_APP_DIR
    new = base / "linuxboard"
    if not old.is_dir() or old.resolve() == new.resolve():
        return
    new.mkdir(parents=True, exist_ok=True)
    _private_mode(new, 0o700)
    for name in _PERSONAL_FILES:
        src = old / name
        dst = new / name
        if src.is_file() and not dst.exists():
            shutil.copy2(src, dst)
            _private_mode(dst, 0o600)


def _migrate_autostart(home: Path) -> None:
    base = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "autostart"
    old = base / LEGACY_AUTOSTART
    new = base / "linuxboard.desktop"
    if not old.is_file() or new.exists():
        return
    try:
        text = old.read_text(encoding="utf-8")
    except OSError:
        return
    text = (text.replace(LEGACY_MODULE, "linuxboard")
                .replace(LEGACY_COMMAND, "linuxboard")
                .replace(LEGACY_DISPLAY, "LinuxBoard"))
    base.mkdir(parents=True, exist_ok=True)
    new.write_text(text, encoding="utf-8")
    _private_mode(new, 0o644)
    try:
        old.unlink()
    except OSError:
        pass


def migrate_legacy_layout() -> None:
    global _MIGRATED
    if _MIGRATED:
        return
    _MIGRATED = True
    if os.environ.get("LINUXBOARD_HOME") or os.environ.get(LEGACY_ENV_HOME):
        return
    home = Path.home()
    _migrate_config_dir(home)
    _migrate_data_dir(home)
    _migrate_autostart(home)


def cleanup_legacy_install(prefix: str | Path) -> bool:
    prefix = Path(prefix).expanduser()
    share = prefix / "share"
    old_root = share / LEGACY_APP_DIR
    new_root = share / "linuxboard"
    migrated = False
    if old_root.is_dir():
        if (new_root / "linuxboard").is_dir():
            new_root.mkdir(parents=True, exist_ok=True)
            for name in _PERSONAL_FILES:
                src = old_root / name
                dst = new_root / name
                if src.is_file() and not dst.exists():
                    shutil.copy2(src, dst)
                    _private_mode(dst, 0o600)
                    migrated = True
            shutil.rmtree(old_root, ignore_errors=True)
    old_bin = prefix / "bin" / LEGACY_COMMAND
    if old_bin.exists() or old_bin.is_symlink():
        try:
            old_bin.unlink()
            migrated = True
        except OSError:
            pass
    old_component = share / "ibus" / "component" / LEGACY_COMPONENT
    if old_component.exists():
        try:
            old_component.unlink()
            migrated = True
        except OSError:
            pass
    return migrated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="linuxboard-migration")
    parser.add_argument("--prefix", default="")
    args = parser.parse_args(argv)
    migrate_legacy_layout()
    did = False
    if args.prefix:
        did = cleanup_legacy_install(args.prefix)
    if did:
        print("LinuxBoard migrated legacy installation data.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

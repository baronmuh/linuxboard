from __future__ import annotations

import os
from pathlib import Path

from . import migration

APP = "linuxboard"


def _home_override() -> str | None:
    return os.environ.get("LINUXBOARD_HOME") or migration.legacy_env_home()


def _prepare() -> None:
    if not _home_override():
        migration.migrate_legacy_layout()


def _home() -> Path:
    override = _home_override()
    if override:
        return Path(override).expanduser()
    return Path.home()

def _private_mkdir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def config_dir() -> Path:
    override = _home_override()
    if override:
        p = Path(override) / "config"
    else:
        _prepare()
        p = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP
    return _private_mkdir(p)


def data_dir() -> Path:
    override = _home_override()
    if override:
        p = Path(override) / "data"
    else:
        _prepare()
        p = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP
    return _private_mkdir(p)

def settings_path() -> Path:
    return config_dir() / "settings.json"

def db_path() -> Path:
    return data_dir() / "personal.db"

def lock_path() -> Path:
    return data_dir() / "personal.lock"

def base_model_dir() -> Path:
    env = os.environ.get("LINUXBOARD_BASE_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent / "data"

def base_model_path(lang: str) -> Path:
    p = base_model_dir() / f"base_{lang}.db"
    if p.exists():
        return p
    if os.environ.get("LINUXBOARD_BASE_DIR"):
        return p
    packaged = Path(__file__).resolve().parent / "data" / f"base_{lang}.db"
    return packaged if packaged.exists() else p

def run_dir() -> Path:
    override = os.environ.get("LINUXBOARD_HOME")
    if override:
        p = Path(override) / "run"
    else:
        p = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / APP
    return _private_mkdir(p)

def autostart_path() -> Path:
    override = os.environ.get("LINUXBOARD_HOME")
    if override:
        return Path(override) / "autostart" / "linuxboard.desktop"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "linuxboard.desktop"

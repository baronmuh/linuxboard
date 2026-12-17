"""Filesystem locations.  Everything is XDG-based and overridable for tests."""
from __future__ import annotations

import os
from pathlib import Path

APP = "gboard-linux"


def _home() -> Path:
    override = os.environ.get("GBOARD_HOME")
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
    override = os.environ.get("GBOARD_HOME")
    if override:
        p = Path(override) / "config"
    else:
        p = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP
    return _private_mkdir(p)


def data_dir() -> Path:
    override = os.environ.get("GBOARD_HOME")
    if override:
        p = Path(override) / "data"
    else:
        p = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP
    return _private_mkdir(p)

def settings_path() -> Path:
    return config_dir() / "settings.json"

def db_path() -> Path:
    return data_dir() / "personal.db"

def lock_path() -> Path:
    return data_dir() / "personal.lock"

def base_model_dir() -> Path:
    """Directory containing the bundled read-only language models."""
    env = os.environ.get("GBOARD_BASE_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent / "data"

def base_model_path(lang: str) -> Path:
    """Path to a bundled/overlay base model, if one exists.

    ``GBOARD_BASE_DIR`` may contain user-installed language models.  Languages
    without a base model are fully supported: they learn only from imported
    datasets and typing (see ``EmptyBaseModel``).
    """
    p = base_model_dir() / f"base_{lang}.db"
    if p.exists():
        return p
    if os.environ.get("GBOARD_BASE_DIR"):
        # An explicit base directory is authoritative; missing models mean the
        # language is learned from imports/typing only.
        return p
    packaged = Path(__file__).resolve().parent / "data" / f"base_{lang}.db"
    return packaged if packaged.exists() else p

def run_dir() -> Path:
    override = os.environ.get("GBOARD_HOME")
    if override:
        p = Path(override) / "run"
    else:
        p = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / APP
    return _private_mkdir(p)

def autostart_path() -> Path:
    override = os.environ.get("GBOARD_HOME")
    if override:
        return Path(override) / "autostart" / "gboard-linux.desktop"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "gboard-linux.desktop"

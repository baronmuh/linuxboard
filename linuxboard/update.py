from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import __version__, paths
from .migration import cleanup_legacy_install, migrate_legacy_layout

OFFICIAL_REPO = "baronmuh/linuxboard"
OFFICIAL_RELEASES_URL = f"https://api.github.com/repos/{OFFICIAL_REPO}/releases/latest"
OFFICIAL_REPO_URL = f"https://github.com/{OFFICIAL_REPO}"
MAX_DOWNLOAD_BYTES = 80 * 1024 * 1024
MAX_EXTRACT_BYTES = 160 * 1024 * 1024
ALLOWED_ASSET_HOSTS = {"github.com", "api.github.com", "objects.githubusercontent.com",
                       "release-assets.githubusercontent.com"}
_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_ALLOWED_PHASES = {"download", "verify", "extract", "backup", "install", "health", "rollback", "done"}


class UpdateError(RuntimeError):
    pass


def installed_version() -> str:
    return str(__version__)


def parse_version(value: str) -> tuple[int, int, int]:
    m = _SEMVER_RE.match(str(value or "").strip())
    if not m:
        raise UpdateError(f"Invalid release version: {value!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _validate_url(url: str, allowed_local: bool = False) -> None:
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme == "https" and parsed.hostname in ALLOWED_ASSET_HOSTS:
        return
    if allowed_local and parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return
    raise UpdateError(f"Refusing to download an update from an untrusted URL: {url}")


def _feed_url(feed_url: str | None = None) -> str:
    url = feed_url or os.environ.get("LINUXBOARD_UPDATE_FEED_URL") or OFFICIAL_RELEASES_URL
    _validate_url(url, allowed_local=bool(feed_url) or bool(os.environ.get("LINUXBOARD_UPDATE_FEED_URL")))
    return url


def _http_get(url: str, timeout: float = 20.0, limit: int = MAX_DOWNLOAD_BYTES,
              progress=None, allowed_local: bool = False) -> bytes:
    _validate_url(url, allowed_local=allowed_local)
    headers = {"User-Agent": f"LinuxBoard/{installed_version()}",
               "Accept": "application/vnd.github+json, application/octet-stream"}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            buf = bytearray()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > limit:
                    raise UpdateError("Update download exceeds the allowed size")
                if progress and total > 0:
                    progress(min(1.0, len(buf) / float(total)), len(buf), total)
            return bytes(buf)
    except UpdateError:
        raise
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"GitHub returned HTTP {exc.code} while downloading the update") from exc
    except urllib.error.URLError as exc:
        raise UpdateError(f"Could not reach GitHub: {exc.reason}") from exc
    except TimeoutError as exc:
        raise UpdateError("The GitHub request timed out") from exc


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _release_info_from_tag(tag: str) -> dict:
    tag = str(tag or "").strip()
    latest = tag[1:] if tag.startswith("v") else tag
    parse_version(latest)
    current = installed_version()
    parse_version(current)
    asset_name = f"linuxboard-{latest}.tar.gz"
    base = f"https://github.com/{OFFICIAL_REPO}/releases/download/{tag}"
    return {
        "current": current,
        "latest": latest,
        "tag": tag,
        "update_available": parse_version(latest) > parse_version(current),
        "release_url": f"https://github.com/{OFFICIAL_REPO}/releases/tag/{tag}",
        "published_at": "",
        "notes": "",
        "tarball_url": f"{base}/{asset_name}",
        "tarball_size": 0,
        "checksum_url": f"{base}/SHA256SUMS",
    }


def _check_official_release(timeout: float = 20.0) -> dict:
    url = f"https://github.com/{OFFICIAL_REPO}/releases/latest"
    _validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": f"LinuxBoard/{installed_version()}"})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as resp:
            final = resp.geturl()
        parsed = urllib.parse.urlparse(final)
        location = final
    except urllib.error.HTTPError as exc:
        location = str(exc.headers.get("Location") or "")
        parsed = urllib.parse.urlparse(location)
        if exc.code not in (301, 302, 303, 307, 308) or not location:
            raise UpdateError(f"GitHub returned HTTP {exc.code} while checking for updates") from exc
    except urllib.error.URLError as exc:
        raise UpdateError(f"Could not reach GitHub: {exc.reason}") from exc
    except TimeoutError as exc:
        raise UpdateError("The GitHub request timed out") from exc
    owner, repo = OFFICIAL_REPO.split("/", 1)
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if parsed.scheme != "https" or parsed.hostname != "github.com" or len(parts) != 5 \
            or parts[0] != owner or parts[1] != repo or parts[2] != "releases" or parts[3] != "tag":
        raise UpdateError("GitHub did not redirect to a stable release tag")
    return _release_info_from_tag(parts[4])


def check_for_update(feed_url: str | None = None, timeout: float = 20.0) -> dict:
    if not feed_url and not os.environ.get("LINUXBOARD_UPDATE_FEED_URL"):
        return _check_official_release(timeout=timeout)
    url = _feed_url(feed_url)
    local_ok = bool(feed_url) or bool(os.environ.get("LINUXBOARD_UPDATE_FEED_URL"))
    raw = _http_get(url, timeout=timeout, limit=2 * 1024 * 1024, allowed_local=local_ok)
    try:
        release = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise UpdateError("GitHub returned an unreadable release description") from exc
    if not isinstance(release, dict):
        raise UpdateError("GitHub returned an invalid release description")
    if release.get("draft") or release.get("prerelease"):
        raise UpdateError("The latest release is a draft or pre-release, not a stable release")
    tag = str(release.get("tag_name") or "").strip()
    latest = tag[1:] if tag.startswith("v") else tag
    parse_version(latest)
    current = installed_version()
    parse_version(current)
    assets = release.get("assets") or []
    if not isinstance(assets, list):
        raise UpdateError("The release has no downloadable assets")
    asset_name = f"linuxboard-{latest}.tar.gz"
    tarball = None
    checksum = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        if name == asset_name:
            tarball = asset
        elif name == "SHA256SUMS":
            checksum = asset
    if tarball is None or checksum is None:
        raise UpdateError(f"Release {tag} is missing {asset_name} or SHA256SUMS")
    turl = str(tarball.get("browser_download_url") or "")
    curl = str(checksum.get("browser_download_url") or "")
    _validate_url(turl, allowed_local=local_ok)
    _validate_url(curl, allowed_local=local_ok)
    return {
        "current": current,
        "latest": latest,
        "tag": tag,
        "update_available": parse_version(latest) > parse_version(current),
        "release_url": str(release.get("html_url") or OFFICIAL_REPO_URL),
        "published_at": str(release.get("published_at") or ""),
        "notes": str(release.get("body") or ""),
        "tarball_url": turl,
        "tarball_size": int(tarball.get("size") or 0),
        "checksum_url": curl,
    }


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _expected_checksum(text: str, filename: str) -> str:
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == filename:
            value = parts[0].lower()
            if len(value) == 64 and all(c in "0123456789abcdef" for c in value):
                return value
    raise UpdateError(f"SHA256SUMS has no valid entry for {filename}")


def _safe_extract(archive: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        with tarfile.open(archive, "r:gz") as tf:
            members = tf.getmembers()
            top = None
            for member in members:
                name = member.name.replace("\\", "/")
                if not name or name.startswith("/") or ".." in Path(name).parts:
                    raise UpdateError("The update archive contains an unsafe path")
                if member.issym() or member.islnk() or member.isdev():
                    raise UpdateError("The update archive contains an unsupported link or device")
                if member.isdir() or member.isfile():
                    total += int(member.size)
                    if total > MAX_EXTRACT_BYTES:
                        raise UpdateError("The update archive is too large once extracted")
                    parts = Path(name).parts
                    if top is None and parts:
                        top = parts[0]
                    elif parts and parts[0] != top:
                        raise UpdateError("The update archive must contain a single top-level folder")
                else:
                    raise UpdateError("The update archive contains an unsupported member type")
            if not top:
                raise UpdateError("The update archive is empty")
            for member in members:
                target = dest / member.name.replace("\\", "/")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    raise UpdateError("The update archive is corrupted")
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    except UpdateError:
        raise
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise UpdateError("The downloaded update archive is corrupted") from exc
    root = dest / top
    if not (root / "linuxboard" / "__init__.py").is_file() or not (root / "VERSION").is_file():
        raise UpdateError("The update archive does not contain a complete LinuxBoard package")
    return root


def _install_root() -> Path:
    override = os.environ.get("LINUXBOARD_UPDATE_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def _prefix_for(root: Path) -> Path:
    override = os.environ.get("LINUXBOARD_UPDATE_PREFIX")
    if override:
        return Path(override).expanduser().resolve()
    if root.parent.name == "share":
        return root.parent.parent
    return root.parent


def _program_entries() -> tuple[str, ...]:
    return ("linuxboard", "ibus", "scripts", "README.md", "LICENSE")


def _atomic_write(path: Path, content: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(content, encoding="utf-8")
    try:
        os.chmod(tmp, mode)
    except OSError:
        pass
    os.replace(tmp, path)


def _launcher_text(root: Path) -> str:
    dest = str(root).replace('"', '\\"')
    return f'''#!/usr/bin/env bash
export PYTHONPATH="{dest}${{PYTHONPATH:+:$PYTHONPATH}}"
if [ -z "${{LINUXBOARD_SYSROOT:-}}" ] && [ -f /workspace/linuxboard_env.sh ]; then
    # shellcheck disable=SC1091
    source /workspace/linuxboard_env.sh
fi
PY=/usr/bin/python3
if [ ! -x "$PY" ] || ! "$PY" -c 'import gi' >/dev/null 2>&1; then
    PY=python3
fi
exec "$PY" -c 'import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module("linuxboard.cli", run_name="__main__", alter_sys=True)' "{dest}" "$@"
'''


def _component_text(root: Path) -> str:
    xml = (root / "ibus" / "org.freedesktop.IBus.LinuxBoard.xml").read_text(encoding="utf-8")
    return xml.replace("/workspace/linuxboard/scripts/linuxboard-engine-run",
                       str(root / "scripts" / "linuxboard-engine-run"))


def _refresh_launchers(root: Path, prefix: Path) -> None:
    bin_path = prefix / "bin" / "linuxboard"
    _atomic_write(bin_path, _launcher_text(root), 0o755)
    comp = prefix / "share" / "ibus" / "component" / "linuxboard.xml"
    _atomic_write(comp, _component_text(root), 0o644)


def _check_python() -> None:
    if sys.version_info < (3, 10):
        raise UpdateError("LinuxBoard requires Python 3.10 or newer")


def _backup_runtime_state(backup_dir: Path) -> dict:
    backup_dir.mkdir(parents=True, exist_ok=True)
    info = {"db": None, "settings": None}
    try:
        db = paths.db_path()
        if db.is_file():
            target = backup_dir / "personal.db"
            src = sqlite3.connect(str(db), timeout=5.0)
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            os.chmod(target, 0o600)
            info["db"] = str(target)
    except Exception:
        info["db"] = None
    try:
        settings = paths.settings_path()
        if settings.is_file():
            target = backup_dir / "settings.json"
            shutil.copy2(settings, target)
            os.chmod(target, 0o600)
            info["settings"] = str(target)
    except Exception:
        info["settings"] = None
    return info


def _restore_runtime_state(backup_info: dict) -> None:
    try:
        if backup_info.get("db"):
            target = paths.db_path()
            src = sqlite3.connect(backup_info["db"], timeout=5.0)
            dst = sqlite3.connect(str(target), timeout=5.0)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
    except Exception:
        pass
    try:
        if backup_info.get("settings"):
            target = paths.settings_path()
            shutil.copy2(backup_info["settings"], target)
            os.chmod(target, 0o600)
    except Exception:
        pass


def _health_probe_code(root: Path, expected_version: str) -> str:
    return f'''
import os, sys, tempfile, shutil
sys.path.insert(0, {str(root)!r})
from linuxboard import __version__, config, paths
assert __version__ == {expected_version!r}, "installed version mismatch: " + __version__
config.load_settings()
from linuxboard.store import PersonalStore
from linuxboard.engine import TypingSession
st = PersonalStore()
st.close()
home = tempfile.mkdtemp(prefix="linuxboard-health-")
try:
    os.environ["LINUXBOARD_HOME"] = home
    st = PersonalStore()
    ts = TypingSession(st, config.load_settings())
    for ch in "dev":
        ts.handle_char(ch)
    if not ts._suggestion.get("active_completion"):
        raise AssertionError("prediction smoke check failed")
    st.close()
finally:
    shutil.rmtree(home, ignore_errors=True)
import linuxboard.ibus_engine
import linuxboard.ui.gui.window
print("LINUXBOARD_HEALTH_OK")
'''


def _run_health_check(root: Path, expected_version: str) -> None:
    env = dict(os.environ)
    old_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(root) + (os.pathsep + old_pp if old_pp else "")
    try:
        cp = subprocess.run([sys.executable, "-c", _health_probe_code(root, expected_version)],
                            env=env, capture_output=True, text=True, timeout=45)
    except Exception as exc:
        raise UpdateError(f"Post-update health check could not run: {exc}") from exc
    if cp.returncode != 0 or "LINUXBOARD_HEALTH_OK" not in cp.stdout:
        detail = (cp.stderr or cp.stdout or "").strip().splitlines()
        tail = " | ".join(detail[-3:]) if detail else "unknown error"
        raise UpdateError(f"Post-update health check failed: {tail}")


def _write_journal(prefix: Path, data: dict) -> Path:
    path = prefix / ".linuxboard-update-journal.json"
    _atomic_write(path, json.dumps(data, indent=2), 0o600)
    return path


def _read_journal(prefix: Path) -> dict | None:
    path = prefix / ".linuxboard-update-journal.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def recover_interrupted_update(root: Path | None = None) -> dict:
    root = root or _install_root()
    prefix = _prefix_for(root)
    journal = _read_journal(prefix)
    if not journal:
        return {"recovered": False}
    backup = Path(str(journal.get("backup") or ""))
    staging = Path(str(journal.get("staging") or ""))
    restored = False
    try:
        if backup.is_dir():
            for name in _program_entries():
                dst = root / name
                src = backup / name
                if src.exists():
                    if dst.exists():
                        if dst.is_dir():
                            shutil.rmtree(dst, ignore_errors=True)
                        else:
                            dst.unlink(missing_ok=True)
                    shutil.move(str(src), str(dst))
            b_bin = backup / "bin-linuxboard"
            if b_bin.is_file():
                _atomic_write(prefix / "bin" / "linuxboard", b_bin.read_text(encoding="utf-8"), 0o755)
            b_comp = backup / "linuxboard.xml"
            if b_comp.is_file():
                _atomic_write(prefix / "share" / "ibus" / "component" / "linuxboard.xml",
                              b_comp.read_text(encoding="utf-8"), 0o644)
            restored = True
        if journal.get("runtime_backup"):
            _restore_runtime_state(journal["runtime_backup"])
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(backup, ignore_errors=True)
        journal_path = prefix / ".linuxboard-update-journal.json"
        try:
            journal_path.unlink()
        except OSError:
            pass
    return {"recovered": restored, "old_version": journal.get("old_version"),
            "new_version": journal.get("new_version")}


def _restart_ibus() -> None:
    try:
        subprocess.run(["ibus", "restart"], capture_output=True, timeout=8)
    except Exception:
        pass


def download_and_install(release: dict, root: str | Path | None = None,
                         feed_url: str | None = None,
                         progress=None, restart: bool = True) -> dict:
    _check_python()
    root = Path(root).resolve() if root else _install_root()
    if (root / ".git").exists() and not os.environ.get("LINUXBOARD_UPDATE_ROOT"):
        raise UpdateError("This is a development checkout. Install LinuxBoard first, then use its updater.")
    prefix = _prefix_for(root)
    if not (root / "linuxboard").is_dir():
        raise UpdateError(f"LinuxBoard is not installed at {root}")
    latest = str(release.get("latest") or "")
    parse_version(latest)
    local_ok = bool(feed_url) or bool(os.environ.get("LINUXBOARD_UPDATE_FEED_URL"))
    turl = str(release.get("tarball_url") or "")
    curl = str(release.get("checksum_url") or "")
    _validate_url(turl, allowed_local=local_ok)
    _validate_url(curl, allowed_local=local_ok)
    asset_name = f"linuxboard-{latest}.tar.gz"
    old_version = installed_version()

    def emit(phase: str, fraction: float, message: str) -> None:
        if progress:
            try:
                progress(phase, max(0.0, min(1.0, float(fraction))), str(message))
            except Exception:
                pass

    recover_interrupted_update(root)
    prefix.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".linuxboard-update-", dir=str(prefix)))
    backup = prefix / f".linuxboard-backup-{int(time.time())}"
    runtime_backup = {}
    swapped = False
    journal = None
    try:
        emit("download", 0.05, "Downloading update…")
        archive = staging / asset_name
        data_bytes = _http_get(turl, limit=MAX_DOWNLOAD_BYTES, allowed_local=local_ok,
                               progress=lambda done, got, total: emit(
                                   "download", 0.05 + 0.45 * done,
                                   f"Downloading update… {got // 1024} / {max(1, total // 1024)} KB"))
        archive.write_bytes(data_bytes)
        try:
            os.chmod(archive, 0o600)
        except OSError:
            pass
        emit("verify", 0.55, "Verifying SHA-256 checksum…")
        sums = _http_get(curl, limit=1024 * 1024, allowed_local=local_ok).decode("utf-8", "replace")
        expected = _expected_checksum(sums, asset_name)
        actual = _sha256_bytes(data_bytes)
        if actual != expected:
            raise UpdateError("Update checksum mismatch — the download was rejected")
        emit("extract", 0.65, "Unpacking update…")
        extracted = _safe_extract(archive, staging / "extracted")
        version_file = extracted / "VERSION"
        if version_file.read_text(encoding="utf-8").strip() != latest:
            raise UpdateError("The update archive version does not match the release")
        init_text = (extracted / "linuxboard" / "__init__.py").read_text(encoding="utf-8")
        if f'__version__ = "{latest}"' not in init_text and f"__version__ = '{latest}'" not in init_text:
            raise UpdateError("The update package version does not match the release")
        emit("health", 0.72, "Checking the new version before installing…")
        _run_health_check(extracted, latest)

        emit("backup", 0.78, "Backing up current installation…")
        backup.mkdir(parents=True, exist_ok=True)
        journal = {
            "root": str(root), "prefix": str(prefix), "staging": str(staging),
            "backup": str(backup), "old_version": old_version, "new_version": latest,
            "runtime_backup": {}, "phase": "backup",
        }
        _write_journal(prefix, journal)
        bin_path = prefix / "bin" / "linuxboard"
        if bin_path.is_file():
            shutil.copy2(bin_path, backup / "bin-linuxboard")
        comp = prefix / "share" / "ibus" / "component" / "linuxboard.xml"
        if comp.is_file():
            shutil.copy2(comp, backup / "linuxboard.xml")
        runtime_backup = _backup_runtime_state(backup / "runtime")
        journal["runtime_backup"] = runtime_backup
        journal["phase"] = "install"
        _write_journal(prefix, journal)
        for name in _program_entries():
            src = root / name
            if src.exists():
                shutil.move(str(src), str(backup / name))
        emit("install", 0.82, "Installing update…")
        for name in _program_entries():
            src = extracted / name
            if src.exists():
                dst = root / name
                shutil.move(str(src), str(dst))
        _refresh_launchers(root, prefix)
        swapped = True
        emit("health", 0.9, "Running post-update health checks…")
        _run_health_check(root, latest)
        emit("done", 1.0, "Update installed and verified.")
        try:
            shutil.rmtree(backup, ignore_errors=True)
            journal_path = prefix / ".linuxboard-update-journal.json"
            journal_path.unlink(missing_ok=True)
        except Exception:
            pass
        if restart:
            _restart_ibus()
        return {
            "ok": True, "installed": latest, "previous": old_version,
            "version": latest, "restart_ibus": bool(restart),
            "health": "ok", "rolled_back": False,
        }
    except Exception as exc:
        rolled_back = False
        if swapped or backup.is_dir():
            emit("rollback", 0.92, "Update failed — restoring previous version…")
            try:
                for name in _program_entries():
                    src = backup / name
                    if not src.exists():
                        continue
                    dst = root / name
                    if dst.exists():
                        if dst.is_dir():
                            shutil.rmtree(dst, ignore_errors=True)
                        else:
                            dst.unlink(missing_ok=True)
                    shutil.move(str(src), str(dst))
                if (backup / "bin-linuxboard").is_file():
                    _atomic_write(prefix / "bin" / "linuxboard",
                                  (backup / "bin-linuxboard").read_text(encoding="utf-8"), 0o755)
                if (backup / "linuxboard.xml").is_file():
                    _atomic_write(prefix / "share" / "ibus" / "component" / "linuxboard.xml",
                                  (backup / "linuxboard.xml").read_text(encoding="utf-8"), 0o644)
                if runtime_backup:
                    _restore_runtime_state(runtime_backup)
                rolled_back = True
            except Exception:
                rolled_back = False
        shutil.rmtree(staging, ignore_errors=True)
        if rolled_back:
            shutil.rmtree(backup, ignore_errors=True)
        if journal:
            try:
                (prefix / ".linuxboard-update-journal.json").unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(exc, UpdateError):
            err = UpdateError(str(exc))
        else:
            err = UpdateError(f"Update failed: {exc}")
        err.rolled_back = rolled_back
        if rolled_back:
            raise UpdateError(f"{exc} (previous version restored)") from exc
        raise err from exc


def update_from_feed(feed_url: str | None = None, force: bool = False,
                     root: str | Path | None = None, progress=None,
                     restart: bool = True) -> dict:
    info = check_for_update(feed_url=feed_url)
    if not info["update_available"] and not force:
        return {"ok": True, "up_to_date": True, "installed": info["current"],
                "latest": info["latest"], "release_url": info["release_url"]}
    result = download_and_install(info, root=root, feed_url=feed_url,
                                  progress=progress, restart=restart)
    result["up_to_date"] = False
    result["release_url"] = info["release_url"]
    result["notes"] = info.get("notes", "")
    return result

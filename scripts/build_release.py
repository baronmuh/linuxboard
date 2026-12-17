#!/usr/bin/env python3
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import re
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from linuxboard import __version__  # noqa: E402

PACKAGE_FILES = (
    "linuxboard",
    "ibus/org.freedesktop.IBus.LinuxBoard.xml",
    "scripts/linuxboard-engine-run",
    "README.md",
    "LICENSE",
)


def _add_bytes(tf: tarfile.TarFile, arcname: str, data: bytes, mode: int = 0o644) -> None:
    info = tarfile.TarInfo(arcname)
    info.size = len(data)
    info.mode = mode
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    info.mtime = 0
    tf.addfile(info, io.BytesIO(data))


def build_release(version: str | None = None, out_dir: str | Path | None = None,
                  source_root: str | Path | None = None) -> dict:
    version = str(version or __version__)
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"invalid version: {version}")
    src = Path(source_root).resolve() if source_root else ROOT
    out = Path(out_dir).resolve() if out_dir else src / "dist"
    out.mkdir(parents=True, exist_ok=True)
    top = f"linuxboard-{version}"
    archive = out / f"{top}.tar.gz"
    files: list[tuple[str, bytes, int]] = []
    pkg_dir = src / "linuxboard"
    for p in sorted(pkg_dir.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        rel = p.relative_to(src).as_posix()
        data = p.read_bytes()
        if rel == "linuxboard/__init__.py":
            text = data.decode("utf-8")
            text = re.sub(r'__version__\s*=\s*["\'][^"\']+["\']',
                          f'__version__ = "{version}"', text, count=1)
            data = text.encode("utf-8")
        files.append((rel, data, 0o644))
    for rel in PACKAGE_FILES[1:]:
        p = src / rel
        if not p.is_file():
            raise FileNotFoundError(rel)
        mode = 0o755 if rel.startswith("scripts/") else 0o644
        files.append((rel, p.read_bytes(), mode))
    files.append(("VERSION", (version + "\n").encode("utf-8"), 0o644))
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for rel, data, mode in sorted(files):
                _add_bytes(tf, f"{top}/{rel}", data, mode)
    data = buf.getvalue()
    archive.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    sums = out / "SHA256SUMS"
    sums.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    return {"version": version, "archive": str(archive), "checksum_file": str(sums),
            "sha256": digest, "size": len(data)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a LinuxBoard release archive")
    parser.add_argument("--version", default=__version__)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    res = build_release(args.version, args.out)
    print(f"Built {res['archive']} ({res['size']} bytes, sha256 {res['sha256']})")
    print(f"Checksums: {res['checksum_file']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

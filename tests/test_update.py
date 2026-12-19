"""Offline tests for the GitHub update mechanism using a local HTTP feed."""
from __future__ import annotations

import contextlib
import hashlib
import http.server
import importlib.util
import io
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LINUXBOARD_BASE_DIR", str(ROOT / "tests" / "fixtures"))

from linuxboard import update  # noqa: E402
from linuxboard.store import PersonalStore  # noqa: E402

CURRENT = update.installed_version()
NEXT = ".".join((CURRENT.split(".")[0], CURRENT.split(".")[1], str(int(CURRENT.split(".")[2]) + 1)))


def _load_builder():
    spec = importlib.util.spec_from_file_location("linuxboard_release_builder",
                                                  ROOT / "scripts" / "build_release.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Feed:
    def __init__(self):
        self.routes: dict[str, bytes] = {}
        self.redirects: dict[str, str] = {}
        feed = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path in feed.redirects:
                    self.send_response(302)
                    self.send_header("Location", feed.redirects[self.path])
                    self.end_headers()
                    return
                data = feed.routes.get(self.path)
                if data is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def publish(self, version: str, out_dir: Path, *, bad_checksum: bool = False,
                archive_bytes: bytes | None = None, notes: str = "Test release notes") -> dict:
        builder = _load_builder()
        if archive_bytes is None:
            built = builder.build_release(version, out_dir)
            archive = Path(built["archive"]).read_bytes()
            checksum = built["sha256"]
        else:
            archive = archive_bytes
            checksum = hashlib.sha256(archive).hexdigest()
        name = f"linuxboard-{version}.tar.gz"
        self.routes[f"/assets/{name}"] = archive
        sums = f"{'0' * 64}  {name}\n" if bad_checksum else f"{checksum}  {name}\n"
        self.routes["/assets/SHA256SUMS"] = sums.encode()
        release = {
            "tag_name": f"v{version}", "draft": False, "prerelease": False,
            "html_url": f"{self.base}/release/v{version}", "published_at": "2026-01-01T00:00:00Z",
            "body": notes,
            "assets": [
                {"name": name, "size": len(archive),
                 "browser_download_url": f"{self.base}/assets/{name}"},
                {"name": "SHA256SUMS", "size": len(sums),
                 "browser_download_url": f"{self.base}/assets/SHA256SUMS"},
            ],
        }
        self.routes["/releases/latest"] = json.dumps(release).encode()
        return release


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="linuxboard-update-test-"))
        self.prefix = self.tmp / "prefix"
        self.root = self.prefix / "share" / "linuxboard"
        self.home = self.tmp / "home"
        self._env = {k: os.environ.get(k) for k in (
            "LINUXBOARD_HOME", "LINUXBOARD_UPDATE_ROOT", "LINUXBOARD_UPDATE_PREFIX",
            "LINUXBOARD_UPDATE_FEED_URL")}
        os.environ["LINUXBOARD_HOME"] = str(self.home)
        os.environ.pop("LINUXBOARD_UPDATE_ROOT", None)
        os.environ.pop("LINUXBOARD_UPDATE_PREFIX", None)
        os.environ.pop("LINUXBOARD_UPDATE_FEED_URL", None)
        self.feed = _Feed()
        self.install_current()

    def tearDown(self):
        self.feed.close()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def install_current(self):
        env = dict(os.environ)
        env["LINUXBOARD_HOME"] = str(self.home)
        cp = subprocess.run(["bash", str(ROOT / "scripts" / "install.sh"), "--prefix", str(self.prefix)],
                            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(cp.returncode, 0, cp.stderr + cp.stdout)
        self.assertTrue((self.root / "linuxboard" / "__init__.py").is_file())

    def _add_personal_word(self, word: str = "keepsake"):
        st = PersonalStore()
        st.add_manual_word("en", word)
        st.close()

    def test_check_reports_update_and_metadata(self):
        self.feed.publish(NEXT, self.tmp / "dist")
        url = self.feed.base + "/releases/latest"
        info = update.check_for_update(feed_url=url)
        self.assertEqual(info["current"], CURRENT)
        self.assertEqual(info["latest"], NEXT)
        self.assertTrue(info["update_available"])
        self.assertEqual(info["notes"], "Test release notes")
        self.assertIn(f"linuxboard-{NEXT}.tar.gz", info["tarball_url"])

    def test_local_http_feed_requires_explicit_test_override(self):
        self.feed.publish(NEXT, self.tmp / "dist")
        old = os.environ.pop("LINUXBOARD_UPDATE_FEED_URL", None)
        try:
            with mock.patch.object(update, "_check_official_release",
                                   side_effect=update.UpdateError("official feed only")):
                with self.assertRaises(update.UpdateError):
                    update.check_for_update()
        finally:
            if old is not None:
                os.environ["LINUXBOARD_UPDATE_FEED_URL"] = old

    def test_official_redirect_parsing_rejects_untrusted_location(self):
        with mock.patch.object(update, "installed_version", return_value=CURRENT):
            info = update._release_info_from_tag(f"v{NEXT}")
        self.assertEqual(info["latest"], NEXT)
        self.assertEqual(info["tarball_url"],
                         f"https://github.com/baronmuh/linuxboard/releases/download/v{NEXT}/linuxboard-{NEXT}.tar.gz")
        self.assertTrue(info["update_available"])
        with self.assertRaises(update.UpdateError):
            update._release_info_from_tag("latest")

    def test_full_update_preserves_data_and_installs_verified_version(self):
        self._add_personal_word("keepsake")
        self.feed.publish(NEXT, self.tmp / "dist")
        url = self.feed.base + "/releases/latest"
        info = update.check_for_update(feed_url=url)
        phases = []
        res = update.download_and_install(info, root=self.root, feed_url=url,
                                          progress=lambda p, f, m: phases.append(p),
                                          restart=False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["installed"], NEXT)
        self.assertIn(f'__version__ = "{NEXT}"', (self.root / "linuxboard" / "__init__.py").read_text())
        self.assertIn("verify", phases)
        self.assertIn("health", phases)
        self.assertTrue((self.prefix / "bin" / "linuxboard").is_file())
        self.assertTrue((self.prefix / "share" / "ibus" / "component" / "linuxboard.xml").is_file())
        st = PersonalStore()
        self.assertIn("keepsake", st.manual_words("en"))
        st.close()
        self.assertFalse((self.prefix / ".linuxboard-update-journal.json").exists())
        self.assertEqual(list(self.prefix.glob(".linuxboard-backup-*")), [])

    def test_checksum_mismatch_aborts_before_installing(self):
        self._add_personal_word("keepme")
        release = self.feed.publish(NEXT, self.tmp / "dist", bad_checksum=True)
        url = self.feed.base + "/releases/latest"
        info = update.check_for_update(feed_url=url)
        with self.assertRaises(update.UpdateError) as cm:
            update.download_and_install(info, root=self.root, feed_url=url, restart=False)
        self.assertIn("checksum", str(cm.exception).lower())
        self.assertIn(f'__version__ = "{CURRENT}"', (self.root / "linuxboard" / "__init__.py").read_text())
        self.assertFalse((self.root / "VERSION").exists())
        st = PersonalStore()
        self.assertIn("keepme", st.manual_words("en"))
        st.close()
        self.assertEqual(list(self.prefix.glob(".linuxboard-update-*")), [])

    def test_post_install_health_failure_rolls_back(self):
        self._add_personal_word("rollbackword")
        self.feed.publish(NEXT, self.tmp / "dist")
        url = self.feed.base + "/releases/latest"
        info = update.check_for_update(feed_url=url)
        with mock.patch.object(update, "_run_health_check",
                               side_effect=[None, update.UpdateError("simulated failure")]) as hc:
            with self.assertRaises(update.UpdateError) as cm:
                update.download_and_install(info, root=self.root, feed_url=url, restart=False)
        self.assertEqual(hc.call_count, 2)
        self.assertIn("previous version restored", str(cm.exception))
        self.assertIn(f'__version__ = "{CURRENT}"', (self.root / "linuxboard" / "__init__.py").read_text())
        self.assertFalse((self.root / "VERSION").exists())
        st = PersonalStore()
        self.assertIn("rollbackword", st.manual_words("en"))
        st.close()
        self.assertFalse((self.prefix / ".linuxboard-update-journal.json").exists())
        self.assertEqual(list(self.prefix.glob(".linuxboard-backup-*")), [])

    def test_failed_update_does_not_discard_learning_after_runtime_backup(self):
        self._add_personal_word("existing")
        self.feed.publish(NEXT, self.tmp / "dist")
        url = self.feed.base + "/releases/latest"
        info = update.check_for_update(feed_url=url)
        health_checks = 0

        def fail_after_installation(root, expected_version):
            nonlocal health_checks
            health_checks += 1
            if health_checks == 2:
                self._add_personal_word("writtenwhileupdating")
                raise update.UpdateError("simulated failure")

        with mock.patch.object(update, "_run_health_check", side_effect=fail_after_installation):
            with self.assertRaisesRegex(update.UpdateError, "previous version restored"):
                update.download_and_install(info, root=self.root, feed_url=url, restart=False)
        store = PersonalStore()
        try:
            self.assertIn("existing", store.manual_words("en"))
            self.assertIn("writtenwhileupdating", store.manual_words("en"))
        finally:
            store.close()

    def test_unsafe_archive_is_rejected_without_touching_install(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            for name, data in ((f"linuxboard-{NEXT}/VERSION", f"{NEXT}\n".encode()),
                               (f"linuxboard-{NEXT}/linuxboard/__init__.py",
                                f'__version__ = "{NEXT}"\n'.encode()),
                               (f"linuxboard-{NEXT}/../evil", b"bad")):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
        self.feed.publish(NEXT, self.tmp / "dist", archive_bytes=buf.getvalue())
        url = self.feed.base + "/releases/latest"
        info = update.check_for_update(feed_url=url)
        with self.assertRaises(update.UpdateError):
            update.download_and_install(info, root=self.root, feed_url=url, restart=False)
        self.assertFalse((self.tmp / "evil").exists())
        self.assertIn(f'__version__ = "{CURRENT}"', (self.root / "linuxboard" / "__init__.py").read_text())

    def test_interrupted_update_journal_recovers_previous_version(self):
        backup = self.prefix / ".linuxboard-backup-interrupted"
        backup.mkdir()
        shutil.move(str(self.root / "linuxboard"), str(backup / "linuxboard"))
        (self.root / "linuxboard").mkdir()
        (self.root / "linuxboard" / "__init__.py").write_text('__version__ = "9.9.9"\n')
        shutil.copy2(self.prefix / "bin" / "linuxboard", backup / "bin-linuxboard")
        comp = self.prefix / "share" / "ibus" / "component" / "linuxboard.xml"
        shutil.copy2(comp, backup / "linuxboard.xml")
        staging = self.prefix / ".linuxboard-update-stale"
        staging.mkdir()
        journal = self.prefix / ".linuxboard-update-journal.json"
        journal.write_text(json.dumps({
            "root": str(self.root), "prefix": str(self.prefix), "staging": str(staging),
            "backup": str(backup), "old_version": CURRENT, "new_version": NEXT,
            "runtime_backup": {}, "phase": "install", "nested": {"a": 1},
        }))
        res = update.recover_interrupted_update(self.root)
        self.assertTrue(res["recovered"])
        self.assertIn(f'__version__ = "{CURRENT}"', (self.root / "linuxboard" / "__init__.py").read_text())
        self.assertFalse(journal.exists())
        self.assertFalse(staging.exists())
        self.assertFalse(backup.exists())

    def test_download_redirect_is_validated_before_following_it(self):
        self.feed.redirects["/trusted-redirect"] = self.feed.base + "/payload"
        self.feed.routes["/payload"] = b"expected"
        self.assertEqual(update._http_get(self.feed.base + "/trusted-redirect", allowed_local=True), b"expected")
        self.feed.redirects["/unsafe-redirect"] = "http://127.0.0.2:1/payload"
        with self.assertRaisesRegex(update.UpdateError, "untrusted URL"):
            update._http_get(self.feed.base + "/unsafe-redirect", allowed_local=True)

    def test_incomplete_update_journal_cannot_delete_unrelated_directories(self):
        journal = self.prefix / ".linuxboard-update-journal.json"
        original_version = (self.root / "linuxboard" / "__init__.py").read_text()
        unrelated_directory = self.tmp / "unrelated"
        unrelated_directory.mkdir()
        sentinel = unrelated_directory / "keep.txt"
        sentinel.write_text("preserve me")
        journal.write_text(json.dumps({"root": str(self.root), "prefix": str(self.prefix), "phase": "install"}))
        with self.assertRaisesRegex(update.UpdateError, "invalid directory"):
            update.recover_interrupted_update(self.root)
        journal.write_text(json.dumps({"root": str(self.root), "prefix": str(self.prefix), "phase": "install",
                                       "staging": str(unrelated_directory), "backup": str(unrelated_directory)}))
        with self.assertRaisesRegex(update.UpdateError, "unsafe directory"):
            update.recover_interrupted_update(self.root)
        self.assertEqual(sentinel.read_text(), "preserve me")
        self.assertEqual((self.root / "linuxboard" / "__init__.py").read_text(), original_version)
        self.assertTrue(journal.exists())

    def test_failed_recovery_preserves_the_backup_for_retry(self):
        backup = self.prefix / ".linuxboard-backup-retry"
        backup.mkdir()
        shutil.move(str(self.root / "linuxboard"), str(backup / "linuxboard"))
        staging = self.prefix / ".linuxboard-update-retry"
        staging.mkdir()
        journal = self.prefix / ".linuxboard-update-journal.json"
        journal.write_text(json.dumps({"root": str(self.root), "prefix": str(self.prefix), "phase": "install",
                                       "staging": str(staging), "backup": str(backup)}))
        with mock.patch.object(update.shutil, "move", side_effect=OSError("simulated recovery failure")):
            with self.assertRaisesRegex(update.UpdateError, "backup was preserved"):
                update.recover_interrupted_update(self.root)
        self.assertTrue(journal.exists())
        self.assertTrue((backup / "linuxboard" / "__init__.py").is_file())
        self.assertTrue(update.recover_interrupted_update(self.root)["recovered"])
        self.assertFalse(journal.exists())

    def test_update_lock_prevents_concurrent_recovery_or_installation(self):
        with update._update_lock(self.prefix):
            with self.assertRaisesRegex(update.UpdateError, "already running"):
                update.recover_interrupted_update(self.root)

    def test_version_comparison_and_invalid_versions(self):
        self.assertTrue(update.parse_version("v1.2.3") > update.parse_version("1.2.2"))
        with self.assertRaises(update.UpdateError):
            update.parse_version("latest")
        with self.assertRaises(update.UpdateError):
            update._validate_url("http://example.com/x.tar.gz")
        update._validate_url("https://github.com/baronmuh/linuxboard/releases/download/v1/x.tar.gz")


if __name__ == "__main__":
    unittest.main()

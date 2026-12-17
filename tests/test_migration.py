"""Installation and data migration tests for the LinuxBoard rename."""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LINUXBOARD_BASE_DIR", str(ROOT / "tests" / "fixtures"))

from linuxboard import config, migration, paths  # noqa: E402
from linuxboard.store import PersonalStore  # noqa: E402


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="linuxboard-migration-test-"))
        self._env = {k: os.environ.get(k) for k in (
            "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "LINUXBOARD_HOME",
            "GBOARD_HOME", "LINUXBOARD_BASE_DIR", "GBOARD_BASE_DIR")}
        for k in ("LINUXBOARD_HOME", "GBOARD_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            os.environ.pop(k, None)
        os.environ["HOME"] = str(self.tmp / "home")
        Path(os.environ["HOME"]).mkdir(parents=True)
        migration.reset_migration_state()

    def tearDown(self):
        migration.reset_migration_state()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_legacy_home(self):
        home = Path(os.environ["HOME"])
        cfg = home / ".config" / migration.LEGACY_APP_DIR
        cfg.mkdir(parents=True)
        (cfg / "settings.json").write_text('{"autocorrect": false, "languages": ["en", "fr"]}',
                                           encoding="utf-8")
        data = home / ".local" / "share" / migration.LEGACY_APP_DIR
        data.mkdir(parents=True)
        db = data / "personal.db"
        st = PersonalStore(path=db)
        st.add_manual_word("en", "migratedword")
        st.close()
        auto = home / ".config" / "autostart" / migration.LEGACY_AUTOSTART
        auto.parent.mkdir(parents=True)
        auto.write_text(f"[Desktop Entry]\nName={migration.LEGACY_DISPLAY}\n"
                        f"Exec=/home/user/.local/bin/{migration.LEGACY_COMMAND} tray\n",
                        encoding="utf-8")
        return cfg, data, auto

    def test_user_config_data_and_autostart_migrate_without_loss(self):
        cfg, data, auto = self._make_legacy_home()
        migration.migrate_legacy_layout()
        new_cfg = Path(os.environ["HOME"]) / ".config" / "linuxboard"
        new_data = Path(os.environ["HOME"]) / ".local" / "share" / "linuxboard"
        new_auto = Path(os.environ["HOME"]) / ".config" / "autostart" / "linuxboard.desktop"
        self.assertTrue((new_cfg / "settings.json").is_file())
        self.assertEqual(config.load_settings()["autocorrect"], False)
        self.assertIn("fr", config.load_settings()["languages"])
        self.assertTrue((new_data / "personal.db").is_file())
        st = PersonalStore()
        self.assertIn("migratedword", st.manual_words("en"))
        st.close()
        self.assertFalse(auto.exists())
        self.assertTrue(new_auto.is_file())
        content = new_auto.read_text(encoding="utf-8")
        self.assertIn("Name=LinuxBoard", content)
        self.assertIn("/linuxboard tray", content)
        self.assertNotIn(migration.LEGACY_COMMAND, content.lower())
        self.assertEqual((new_cfg.stat().st_mode & 0o777), 0o700)
        self.assertEqual(((new_data / "personal.db").stat().st_mode & 0o777), 0o600)

    def test_migration_is_idempotent_and_does_not_overwrite_new_data(self):
        self._make_legacy_home()
        migration.migrate_legacy_layout()
        new_cfg = Path(os.environ["HOME"]) / ".config" / "linuxboard"
        (new_cfg / "settings.json").write_text('{"autocorrect": true}', encoding="utf-8")
        migration.reset_migration_state()
        migration.migrate_legacy_layout()
        self.assertTrue(config.load_settings()["autocorrect"])

    def test_legacy_environment_override_is_still_honoured(self):
        old_home = self.tmp / "legacy_override"
        old_home.mkdir()
        os.environ["GBOARD_HOME"] = str(old_home)
        migration.reset_migration_state()
        self.assertEqual(paths.config_dir(), old_home / "config")
        self.assertEqual(paths.data_dir(), old_home / "data")

    def test_installer_migrates_legacy_install_and_removes_old_entrypoints(self):
        prefix = self.tmp / "prefix"
        old_root = prefix / "share" / migration.LEGACY_APP_DIR
        old_root.mkdir(parents=True)
        old_db = old_root / "personal.db"
        st = PersonalStore(path=old_db)
        st.add_manual_word("en", "installerword")
        st.close()
        old_bin = prefix / "bin" / migration.LEGACY_COMMAND
        old_bin.parent.mkdir(parents=True)
        old_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        old_bin.chmod(0o755)
        old_comp = prefix / "share" / "ibus" / "component" / migration.LEGACY_COMPONENT
        old_comp.parent.mkdir(parents=True)
        old_comp.write_text("<component/>", encoding="utf-8")
        env = dict(os.environ, LINUXBOARD_HOME=str(self.tmp / "isolated_home"))
        cp = subprocess.run(["bash", str(ROOT / "scripts" / "install.sh"), "--prefix", str(prefix)],
                            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(cp.returncode, 0, cp.stderr + cp.stdout)
        new_root = prefix / "share" / "linuxboard"
        self.assertTrue((new_root / "linuxboard" / "__init__.py").is_file())
        self.assertTrue((new_root / "personal.db").is_file())
        st = PersonalStore(path=new_root / "personal.db")
        self.assertIn("installerword", st.manual_words("en"))
        st.close()
        self.assertFalse(old_root.exists())
        self.assertFalse(old_bin.exists())
        self.assertFalse(old_comp.exists())
        self.assertTrue((prefix / "bin" / "linuxboard").is_file())
        self.assertTrue((prefix / "share" / "ibus" / "component" / "linuxboard.xml").is_file())
        self.assertIn("linuxboard", (prefix / "bin" / "linuxboard").read_text())
        cli_env = dict(os.environ, LINUXBOARD_HOME=str(self.tmp / "cli_home"))
        cli_env.pop("LINUXBOARD_BASE_DIR", None)
        cli_env.pop("GBOARD_BASE_DIR", None)
        cp = subprocess.run([str(prefix / "bin" / "linuxboard"), "doctor"], cwd=str(ROOT),
                            env=cli_env, capture_output=True, text=True, timeout=30)
        self.assertEqual(cp.returncode, 0, cp.stderr + cp.stdout)
        self.assertIn(str(new_root / "linuxboard" / "data"), cp.stdout)

    def test_old_database_schema_upgrades_without_losing_learning(self):
        db = self.tmp / "old.db"
        st = PersonalStore(path=db)
        st.add_manual_word("en", "olddbword")
        st.close()
        con = sqlite3.connect(str(db))
        con.execute("DROP TABLE IF EXISTS correction_rejections")
        con.execute("UPDATE meta SET value='5' WHERE key='schema_version'")
        con.commit()
        con.close()
        st = PersonalStore(path=db)
        self.assertIn("olddbword", st.manual_words("en"))
        row = st.con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='correction_rejections'").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(st.con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "6")
        st.close()


if __name__ == "__main__":
    unittest.main()

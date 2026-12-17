"""Tests for shortcuts, exclusions, configuration validation, CLI and import safety."""
from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LINUXBOARD_BASE_DIR", str(ROOT / "tests" / "fixtures"))

from linuxboard import cli, config, hotkeys, paths  # noqa: E402
from linuxboard.apps import app_excluded, native_interface_reason, session_is_locked  # noqa: E402
from linuxboard.importer import ImportCancelled, NGRAM_BATCH_LIMITS, import_text_file  # noqa: E402
from linuxboard.store import PersonalStore  # noqa: E402


class HotkeyTests(unittest.TestCase):
    def test_parse_and_normalize(self):
        mods, key = hotkeys.parse("<Control><Alt>g")
        self.assertEqual(mods, frozenset({"control", "alt"}))
        self.assertEqual(key, "g")
        self.assertEqual(hotkeys.normalize("<alt><ctrl>G"), "<Control><Alt>g")
        self.assertEqual(hotkeys.normalize("<Primary><Shift>space"), "<Control><Shift>space")
        self.assertEqual(hotkeys.normalize("<Super>k"), "<Super>k")

    def test_invalid_specs(self):
        for bad in ("", "<Control>", "<Hyper>a", "gg", "<Control><Alt>", "<Control>++", "<Control>returnx"):
            with self.assertRaises(ValueError, msg=bad):
                hotkeys.parse(bad)
        # uppercase single-letter shortcuts are valid and normalize to lowercase
        self.assertEqual(hotkeys.normalize("<Control>G"), "<Control>g")

    def test_matches_requires_exact_modifiers(self):
        p = hotkeys.parse("<Control><Alt>g")
        self.assertTrue(hotkeys.matches(p, {"control", "alt"}, "g", "g"))
        self.assertTrue(hotkeys.matches(p, {"control", "alt"}, "G", "g"))
        self.assertFalse(hotkeys.matches(p, {"control"}, "g", "g"))
        self.assertFalse(hotkeys.matches(p, {"control", "alt", "shift"}, "g", "g"))
        self.assertFalse(hotkeys.matches(p, {"control", "alt"}, "h", "h"))
        sp = hotkeys.parse("<Control>space")
        self.assertTrue(hotkeys.matches(sp, {"control"}, "space", " "))
        self.assertTrue(hotkeys.matches(sp, {"control"}, "space", None))
        self.assertFalse(hotkeys.matches(sp, {"control"}, "g", "g"))
        self.assertTrue(hotkeys.matches(hotkeys.parse("<Control><Alt>G"), {"control", "alt"}, "g", None))
        # keypad variants map to the base key
        self.assertTrue(hotkeys.matches(hotkeys.parse("<Control>kp_1"), {"control"}, "KP_1", None))
        self.assertTrue(hotkeys.matches(hotkeys.parse("F5"), set(), "F5", None))


class ExclusionRuleTests(unittest.TestCase):
    def test_blacklist_matching(self):
        s = {"exclusions": {"mode": "blacklist", "apps": ["code", "org.gnome.Terminal"]}}
        self.assertTrue(app_excluded(s, {"code", "python3"}))
        self.assertTrue(app_excluded(s, {"org.gnome.Terminal"}))
        self.assertFalse(app_excluded(s, {"firefox"}))
        self.assertFalse(app_excluded(s, None))  # unknown app: allow in blacklist mode

    def test_whitelist_matching_fails_closed(self):
        s = {"exclusions": {"mode": "whitelist", "apps": ["org.gnome.TextEditor"]}}
        self.assertFalse(app_excluded(s, {"org.gnome.TextEditor"}))
        self.assertTrue(app_excluded(s, {"firefox"}))
        self.assertTrue(app_excluded(s, None))  # unknown app: never assist in whitelist mode

    def test_prefix_matching_for_gtk_application_ids(self):
        s = {"exclusions": {"mode": "blacklist", "apps": ["org.gnome.nautilus"]}}
        self.assertTrue(app_excluded(s, {"org.gnome.nautilus"}))
        self.assertTrue(app_excluded(s, {"org.gnome.nautilus-desktop"}))
        self.assertFalse(app_excluded(s, {"org.gnome.nautilusx"}))

    def test_native_os_interfaces_are_excluded_by_default(self):
        s = config.validate({})
        for reason in ("desktop_shell", "window_type", "system_interface"):
            self.assertTrue(app_excluded(s, {"firefox"}, {"native_reason": reason}), reason)
            self.assertTrue(native_interface_reason(s, {"firefox"}, {"native_reason": reason}))
        self.assertFalse(app_excluded(s, {"firefox"}, {"native_reason": None}))
        s["exclusions"]["native_interfaces"] = False
        self.assertFalse(app_excluded(s, {"firefox"}, {"native_reason": "system_interface"}))

    def test_native_interface_override_and_lock_screen_protection(self):
        s = config.validate({})
        s["exclusions"]["native_overrides"] = ["org.gnome.Settings"]
        self.assertFalse(app_excluded(s, {"org.gnome.Settings"}, {"native_reason": "system_interface"}))
        self.assertTrue(app_excluded(s, {"firefox"}, {"native_reason": "system_interface"}))
        self.assertTrue(app_excluded(s, {"org.gnome.Settings"}, {"native_reason": "lock_screen"}))
        self.assertTrue(app_excluded(s, {"org.gnome.Settings"}, {"locked": True}))
        self.assertTrue(app_excluded(s, None, {"native_reason": "desktop_shell"}))

    def test_desktop_entry_categories_detect_system_interfaces(self):
        import linuxboard.apps as apps_mod
        tmp = tempfile.mkdtemp()
        try:
            apps_dir = Path(tmp) / "applications"
            apps_dir.mkdir(parents=True)
            (apps_dir / "org.example.Settings.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Example Settings\n"
                "Categories=GTK;Settings;DesktopSettings;\n", encoding="utf-8")
            (apps_dir / "org.example.Editor.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Example Editor\n"
                "Categories=Utility;TextEditor;\n", encoding="utf-8")
            old = {k: os.environ.get(k) for k in ("XDG_DATA_HOME", "XDG_DATA_DIRS")}
            os.environ["XDG_DATA_HOME"] = tmp
            os.environ["XDG_DATA_DIRS"] = str(Path(tmp) / "none")
            apps_mod._DESKTOP_INDEX.clear()
            apps_mod._DESKTOP_INDEX_TS = 0.0
            self.assertIn("settings", apps_mod._desktop_native_categories(["org.example.Settings"]))
            self.assertFalse(apps_mod._desktop_native_categories(["org.example.Editor"]))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            apps_mod._DESKTOP_INDEX.clear()
            apps_mod._DESKTOP_INDEX_TS = 0.0
            shutil.rmtree(tmp, ignore_errors=True)

    def test_focused_monitor_reports_lock_screen_context(self):
        from unittest import mock
        import linuxboard.apps as apps_mod
        with mock.patch.object(apps_mod, "session_is_locked", return_value=True), \
                mock.patch.object(apps_mod, "x11_interface_info",
                                  return_value={"ids": {"firefox"}, "window_types": set(),
                                                "shell_process": False}):
            mon = apps_mod.FocusedAppMonitor(ttl=0.0)
            ctx = mon.context(force=True)
        self.assertTrue(ctx["locked"])
        self.assertEqual(ctx["native_reason"], "lock_screen")
        self.assertTrue(app_excluded(config.validate({}), ctx["ids"], ctx))

    def test_native_interface_config_validation(self):
        s = config.validate({"exclusions": {"native_interfaces": False,
                                            "native_overrides": [" org.gnome.Settings ", "", 3]}})
        self.assertFalse(s["exclusions"]["native_interfaces"])
        self.assertEqual(s["exclusions"]["native_overrides"], ["org.gnome.Settings"])
        self.assertTrue(config.validate({})["exclusions"]["native_interfaces"])


class ConfigTests(unittest.TestCase):
    def test_defaults_are_sane(self):
        s = config.validate({})
        self.assertEqual(s["languages"], ["en"])
        self.assertEqual(s["primary_language"], "en")
        self.assertTrue(s["enabled"])
        self.assertFalse(s["private_mode"])
        self.assertTrue(s["autocorrect"])
        self.assertEqual(s["max_suggestions"], 5)
        self.assertEqual(s["panel"]["position"], "above")
        self.assertEqual(s["panel"]["mode"], "auto")
        self.assertEqual(s["shortcuts"]["toggle"], "<Control><Alt>g")

    def test_validation_clamps_and_repairs(self):
        s = config.validate({"languages": ["de", "fr", "fr"], "primary_language": "de",
                             "max_suggestions": 99, "autocorrect_threshold": 5,
                             "panel": {"position": "left", "size": "huge", "mode": "bogus"},
                             "learning": {"history_days": -1},
                             "exclusions": {"mode": "weird", "apps": [" x ", ""]},
                             "advanced": {"min_word_length_completion": 0}})
        # Any valid BCP-47-like code is accepted (no hardcoded en/fr allowlist).
        self.assertEqual(s["languages"], ["de", "fr"])
        self.assertEqual(s["primary_language"], "de")
        s2 = config.validate({"languages": ["zh-Hans", "!!", "fr", "zh-hans"], "primary_language": "zh-Hans"})
        self.assertEqual(s2["languages"], ["zh-hans", "fr"])
        self.assertEqual(s2["primary_language"], "zh-hans")
        self.assertEqual(s["max_suggestions"], 5)
        self.assertTrue(0.05 <= s["autocorrect_threshold"] <= 0.99)
        self.assertEqual(s["panel"]["position"], "above")
        self.assertEqual(s["panel"]["size"], "normal")
        self.assertEqual(s["panel"]["mode"], "auto")
        self.assertEqual(s["learning"]["history_days"], 0)
        self.assertEqual(s["exclusions"]["mode"], "blacklist")
        self.assertEqual(s["exclusions"]["apps"], ["x"])
        self.assertEqual(s["advanced"]["min_word_length_completion"], 1)

    def test_partial_merge_preserves_nested_defaults(self):
        s = config.validate({"panel": {"size": "large"}, "learning": {"learn_words": False}})
        self.assertEqual(s["panel"]["size"], "large")
        self.assertEqual(s["panel"]["position"], "above")  # nested default kept
        self.assertTrue(s["learning"]["enabled"])
        self.assertFalse(s["learning"]["learn_words"])
        self.assertTrue(s["learning"]["learn_context"])

    def test_malformed_settings_never_crash_and_are_coerced(self):
        bad_inputs = [
            None, [], "text", 42,
            {"panel": "nope"}, {"advanced": []}, {"learning": "no"},
            {"exclusions": "never"}, {"languages": 5}, {"languages": {"en": True}},
            {"max_suggestions": "abc"}, {"autocorrect_threshold": "loud"},
            {"autocorrect_threshold": float("nan")},
            {"exclusions": {"apps": "code"}}, {"exclusions": {"apps": [1, None, " ok ", "ok"]}},
            {"shortcuts": []}, {"shortcuts": {"toggle": "", "private": 7}},
            {"tray": "off"}, {"panel": {"min_confidence": "NaN"}},
            {"shortcuts": {"toggle": "not a shortcut", "private": "<Control><Alt>P"}},
            {"panel": {"suffix_color": "red"}, "learning": {"history_days": "many"}},
            {"advanced": {"base_weight": "inf", "max_candidates": None}},
        ]
        for raw in bad_inputs:
            s = config.validate(raw)
            self.assertIsInstance(s, dict, raw)
            self.assertIn("panel", s)
            self.assertIn("learning", s)
            self.assertIn("languages", s)
            self.assertTrue(s["languages"])
            self.assertIn(s["primary_language"], s["languages"])
            self.assertIsInstance(s["exclusions"]["apps"], list)
            self.assertTrue(0.0 <= s["panel"]["min_confidence"] <= 1.0)
            self.assertRegex(s["panel"]["suffix_color"], r"^#[0-9a-f]{6}$")
        self.assertEqual(config.validate({"exclusions": {"apps": "code"}})["exclusions"]["apps"], ["code"])
        self.assertEqual(config.validate({"exclusions": {"apps": [1, None, " ok ", "ok"]}})["exclusions"]["apps"], ["ok"])
        s = config.validate({"learning": {"enabled": "false"}, "shortcuts": {"enabled": "0"},
                             "tray": {"enabled": "off"}, "panel": {"show_predictions_after_space": "no"}})
        self.assertIs(s["learning"]["enabled"], False)
        self.assertIs(s["shortcuts"]["enabled"], False)
        self.assertIs(s["tray"]["enabled"], False)
        self.assertIs(s["panel"]["show_predictions_after_space"], False)
        self.assertEqual(config.validate({"shortcuts": {"toggle": "", "private": 7}})["shortcuts"],
                         {"toggle": "<Control><Alt>g", "private": "<Control><Alt>p", "enabled": True})
        self.assertEqual(config.validate({"max_suggestions": "abc"})["max_suggestions"], 5)
        self.assertEqual(config.validate({"autocorrect_threshold": "loud"})["autocorrect_threshold"], 0.72)
        self.assertEqual(config.validate({"panel": {"suffix_color": "red"}})["panel"]["suffix_color"], "#7a7a7a")
        self.assertEqual(config.validate({"shortcuts": {"toggle": "not a shortcut", "private": "<Control><Alt>P"}})["shortcuts"],
                         {"toggle": "<Control><Alt>g", "private": "<Control><Alt>p", "enabled": True})

    def test_personal_data_files_are_owner_only(self):
        tmp = tempfile.mkdtemp(prefix="gbperm-")
        old = os.environ.get("LINUXBOARD_HOME")
        os.environ["LINUXBOARD_HOME"] = tmp
        st = PersonalStore()
        try:
            st.record_event("en", "typing", {"w": {"privateword": 1}})
            tmp_root = Path(tmp)
            os.chmod(tmp_root, 0o755)
            for p in (paths.config_dir(), paths.data_dir(), paths.db_path()):
                self.assertEqual(p.stat().st_mode & 0o077, 0, f"{p} mode {oct(p.stat().st_mode)}")
            for suffix in ("-wal", "-shm"):
                p = Path(str(paths.db_path()) + suffix)
                if p.exists():
                    self.assertEqual(p.stat().st_mode & 0o077, 0, f"{p} mode {oct(p.stat().st_mode)}")
            out = Path(tmp) / "exported.linuxboard"
            st.export_to(out)
            self.assertEqual(out.stat().st_mode & 0o077, 0, oct(out.stat().st_mode))
        finally:
            st.close()
            if old is None:
                os.environ.pop("LINUXBOARD_HOME", None)
            else:
                os.environ["LINUXBOARD_HOME"] = old
            shutil.rmtree(tmp, ignore_errors=True)

    def test_concurrent_settings_updates_do_not_lose_changes(self):
        from concurrent.futures import ThreadPoolExecutor
        s = config.validate({})
        keys = ["enabled", "private_mode", "autocorrect", "typo_correction",
                "accent_correction", "inline_completion", "auto_capitalize",
                "next_word_predictions", "show_suggestions"]
        # deterministic target values distinct from defaults so lost updates are visible
        targets = {"enabled": False, "private_mode": True, "autocorrect": False,
                   "typo_correction": False, "accent_correction": False,
                   "inline_completion": False, "auto_capitalize": True,
                   "next_word_predictions": False, "show_suggestions": False}

        def writer(key):
            config.update_settings(lambda st: st.__setitem__(key, targets[key]))

        with ThreadPoolExecutor(max_workers=len(keys)) as ex:
            list(ex.map(writer, keys))
        got = config.load_settings()
        for k in keys:
            self.assertEqual(got[k], targets[k], f"lost concurrent update for {k}")
        self.assertEqual(config.update_settings(lambda st: None), got)

    def test_settings_cache_sees_atomic_updates_immediately(self):
        tmp = tempfile.mkdtemp(prefix="gbcache-")
        try:
            p = Path(tmp) / "settings.json"
            config.save_settings(config.validate({"enabled": True}), p)
            cache = config.SettingsCache(p)
            self.assertTrue(cache.get()["enabled"])
            config.update_settings(lambda s: s.__setitem__("enabled", False), p)
            self.assertFalse(cache.get()["enabled"])
            config.update_settings(lambda s: s.__setitem__("enabled", True), p)
            self.assertTrue(cache.get()["enabled"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_load_settings_survives_malformed_file(self):
        tmp = tempfile.mkdtemp(prefix="gbcfg-")
        try:
            p = Path(tmp) / "settings.json"
            for content in ("{not json", "[]", "null", '{"panel": "nope", "languages": 5}', "\xff\xfe"):
                p.write_text(content, encoding="utf-8", errors="ignore")
                s = config.load_settings(p)
                self.assertEqual(s["languages"], ["en"])
                self.assertEqual(s["panel"]["mode"], "auto")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class CliAndAutostartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gbcli-")
        self._old_env = {k: os.environ.get(k) for k in ("LINUXBOARD_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR")}
        os.environ["LINUXBOARD_HOME"] = self.tmp

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_toggle_private_and_status(self):
        code, out, _ = self.run_cli("status", "--json")
        self.assertEqual(code, 0)
        self.assertIn('"enabled": true', out)
        self.run_cli("disable")
        self.assertFalse(config.load_settings()["enabled"])
        self.run_cli("toggle")
        self.assertTrue(config.load_settings()["enabled"])
        self.run_cli("private", "on")
        self.assertTrue(config.load_settings()["private_mode"])
        self.run_cli("private", "toggle")
        self.assertFalse(config.load_settings()["private_mode"])
        code, out, _ = self.run_cli("status")
        self.assertIn("Assistant: on", out)

    def test_set_coercion(self):
        self.run_cli("set", "autocorrect", "false")
        self.assertFalse(config.load_settings()["autocorrect"])
        self.run_cli("set", "max_suggestions", "3")
        self.assertEqual(config.load_settings()["max_suggestions"], 3)
        self.run_cli("set", "advanced.personal_boost", "3.5")
        s = config.load_settings()
        self.assertEqual(s["advanced"]["personal_boost"], 3.5)

    def test_word_management_and_forget(self):
        self.run_cli("word", "add", "photobioreactor", "--lang", "en")
        self.run_cli("word", "block", "badword", "--lang", "fr")
        st = PersonalStore()
        try:
            self.assertIn("photobioreactor", st.manual_words("en"))
            self.assertIn("badword", st.blocked_set("fr"))
        finally:
            st.close()
        code, out, _ = self.run_cli("forget", "15m")
        self.assertEqual(code, 0)
        self.assertIn("last 15 min", out)

    def test_import_command_updates_word_and_dataset(self):
        p = Path(self.tmp) / "train.txt"
        p.write_text("The photobioreactor calibration is precise.\n" * 100, encoding="utf-8")
        code, out, err = self.run_cli("import", str(p), "--lang", "en", "--name", "my-notes", "--quiet")
        self.assertEqual(code, 0)
        self.assertIn("Imported train.txt", out)
        st = PersonalStore()
        try:
            self.assertGreater(st.word_counts("en", "photobioreactor")[0], 0)
            ds = st.list_datasets()
            self.assertEqual(len(ds), 1)
            self.assertEqual(ds[0]["name"], "my-notes")
            did = ds[0]["id"]
        finally:
            st.close()
        code, out, _ = self.run_cli("datasets", "remove", str(did))
        self.assertEqual(code, 0)
        self.assertIn("Removed dataset", out)
        st = PersonalStore()
        try:
            self.assertEqual(st.word_counts("en", "photobioreactor"), (0, 0))
            self.assertEqual(st.list_datasets(), [])
        finally:
            st.close()

    def test_export_and_import_model(self):
        st = PersonalStore()
        st.add_manual_word("en", "exportword")
        st.close()
        dest = Path(self.tmp) / "backup.linuxboard"
        code, out, _ = self.run_cli("export-model", str(dest))
        self.assertEqual(code, 0)
        self.assertTrue(dest.exists())
        self.run_cli("word", "remove", "exportword", "--lang", "en")
        st = PersonalStore()
        self.assertNotIn("exportword", st.manual_words("en"))
        st.close()
        self.run_cli("import-model", str(dest))
        st = PersonalStore()
        self.assertIn("exportword", st.manual_words("en"))
        st.close()

    def test_autostart_file_lifecycle(self):
        self.run_cli("autostart")
        ap = paths.autostart_path()
        self.assertTrue(ap.exists())
        text = ap.read_text()
        self.assertIn("Exec=", text)
        self.assertIn("tray", text)
        self.assertTrue(config.load_settings()["start_at_login"])
        self.run_cli("autostart", "--off")
        self.assertFalse(ap.exists())
        self.assertFalse(config.load_settings()["start_at_login"])

    def test_doctor_runs(self):
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 0)
        self.assertIn("LinuxBoard health check", out)
        self.assertIn("base_en.db", out)


    def test_forget_reports_restored_counts_and_rejects_bad_duration(self):
        st = PersonalStore()
        st.record_event("en", "typing", {"w": {"recentword": 3}, "n": [[2, "<s>", "recentword", 3]]},
                        ts=int(time.time()) - 10)
        st.close()
        code, out, _ = self.run_cli("forget", "5m")
        self.assertEqual(code, 0)
        self.assertIn("removed 1 events", out)
        self.assertIn("restored 1 words", out)
        st = PersonalStore()
        self.assertEqual(st.word_counts("en", "recentword"), (0, 0))
        st.close()
        for bad in ("banana", "5x", "--custom"):
            args = ["forget", bad] if bad != "--custom" else ["forget", "--custom", "nope"]
            code, _, err = self.run_cli(*args)
            self.assertEqual(code, 2, (bad, code, err))
            self.assertIn("Invalid duration", err)
        code, _, err = self.run_cli("forget", "--minutes", "-5")
        self.assertEqual(code, 2)
        self.assertIn("Duration must be positive", err)

    def test_word_commands_normalise_case_and_search_sort_learned(self):
        code, out, _ = self.run_cli("word", "add", "MixedCaseWord")
        self.assertEqual(code, 0)
        st = PersonalStore()
        self.assertIn("mixedcaseword", st.manual_words("en"))
        st.close()
        code, out, _ = self.run_cli("search", "MIXED", "--sort", "learned")
        self.assertEqual(code, 0)
        self.assertIn("mixedcaseword", out)
        self.run_cli("word", "add", "OtherMixed")
        self.run_cli("word", "block", "OtherMixed")
        st = PersonalStore()
        self.assertIn("othermixed", st.blocked_set("en"))
        # blocking does not destroy the explicit personal dictionary entry
        self.assertIn("othermixed", st.manual_words("en"))
        st.close()
        self.run_cli("word", "unblock", "OTHERMIXED")
        st = PersonalStore()
        self.assertNotIn("othermixed", st.blocked_set("en"))
        self.assertIn("othermixed", st.manual_words("en"))
        st.close()
        self.run_cli("word", "remove", "OTHERMIXED")
        st = PersonalStore()
        self.assertNotIn("othermixed", st.manual_words("en"))
        st.close()


class UniversalLanguageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gbuniv-")
        self._home = os.environ.get("LINUXBOARD_HOME")
        self._base = os.environ.get("LINUXBOARD_BASE_DIR")
        os.environ["LINUXBOARD_HOME"] = self.tmp
        os.environ["LINUXBOARD_BASE_DIR"] = os.path.join(self.tmp, "no_bases")
        os.makedirs(os.environ["LINUXBOARD_BASE_DIR"], exist_ok=True)
        self.store = PersonalStore()

    def tearDown(self):
        self.store.close()
        if self._home is None:
            os.environ.pop("LINUXBOARD_HOME", None)
        else:
            os.environ["LINUXBOARD_HOME"] = self._home
        if self._base is None:
            os.environ.pop("LINUXBOARD_BASE_DIR", None)
        else:
            os.environ["LINUXBOARD_BASE_DIR"] = self._base
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _import(self, lang, text):
        from linuxboard.importer import import_text_file
        p = Path(self.tmp) / f"{lang}.txt"
        p.write_text(text, encoding="utf-8")
        return import_text_file(p, lang, self.store, dataset_name=f"{lang}.txt")

    def test_default_install_ships_english_only(self):
        from linuxboard import config
        data_dir = Path(paths.__file__).resolve().parent / "data"
        bases = sorted(p.name for p in data_dir.glob("base_*.db"))
        self.assertEqual(bases, ["base_en.db"])
        self.assertEqual(config.DEFAULTS["languages"], ["en"])
        self.assertEqual(config.DEFAULTS["primary_language"], "en")

    def test_unicode_grapheme_and_token_segmentation(self):
        from linuxboard.tokenizer import graphemes, tokenize, detect_continuous, SENTENCE_END
        self.assertEqual(graphemes("हिन्दी"), ["हि", "न्दी"])
        self.assertEqual(len(graphemes("ภาษาไทย")), 7)
        self.assertEqual([w for w, _ in tokenize("مرحبا بالعالم", "word")], ["مرحبا", "بالعالم"])
        self.assertEqual([w for w, _ in tokenize("你好世界Hello世界", "continuous")],
                         ["你", "好", "世", "界", "hello", "世", "界"])
        self.assertTrue(detect_continuous("你好世界。今天天气很好。\n" * 30))
        self.assertFalse(detect_continuous("The quick brown fox jumps over the lazy dog. " * 30))
        for ch in "؟۔।॥。！？":
            self.assertIn(ch, SENTENCE_END)

    def test_import_only_arbitrary_language_corrects_and_predicts(self):
        from linuxboard import config
        text = ("مرحبا بالعالم الجميل في هذا اليوم الجميل. " * 20)
        self._import("qaa", text)  # invented/private-use code, no source change
        meta = self.store.language_meta("qaa")
        self.assertTrue(meta)
        self.assertEqual(self.store.language_mode("qaa"), "word")
        s = config.validate({"languages": ["qaa"], "primary_language": "qaa"})
        from linuxboard.prediction import PredictionEngine
        pred = PredictionEngine(self.store)
        try:
            nw = pred.next_words(["مرحبا"], ["qaa"], s, limit=5, primary="qaa")
            self.assertIn("بالعالم", [r["word"] for r in nw])
            # A misspelling of an imported word is corrected from learned lexicon.
            self.assertTrue(pred.typed_is_real_word("بالعالم", ["qaa"]))
        finally:
            pred.close()

    def test_continuous_script_direct_commit_and_next_grapheme_prediction(self):
        from linuxboard import config
        from linuxboard.engine import TypingSession
        from linuxboard.prediction import PredictionEngine
        self._import("zh", "你好世界。今天天气很好。\n" * 25)
        self.assertEqual(self.store.language_mode("zh"), "continuous")
        s = config.validate({"languages": ["zh"], "primary_language": "zh", "learning": {"enabled": False}})
        pred = PredictionEngine(self.store)
        try:
            ts = TypingSession(self.store, s, pred, primary="zh")
            r = ts.handle_char("你")
            self.assertTrue(r["consume"])
            self.assertEqual(r["commit"], "你")
            cands = [c["word"] for c in (r["ui"].get("candidates") or [])]
            self.assertIn("好", cands)
            r2 = ts.candidate_clicked(cands.index("好"))
            self.assertEqual(r2["commit"], "好")  # no artificial space in continuous text
            self.assertFalse(r2["commit"].endswith(" "))
        finally:
            pred.close()

    def test_language_deletion_purges_only_target_and_preserves_other_languages(self):
        self._import("ar", "مرحبا بالعالم الجميل في هذا اليوم. " * 20)
        self._import("fr", "bonjour tout le monde dans ce beau jour. " * 20)
        self.assertEqual(len(self.store.list_datasets()), 2)
        self.assertGreater(self.store.word_counts("fr", "bonjour")[0], 0)
        res = self.store.delete_language("ar")
        self.assertGreater(res["words"], 0)
        self.assertEqual(self.store.word_counts("ar", "مرحبا"), (0, 0))
        self.assertEqual(self.store.language_meta("ar").get("name"), "")
        self.assertEqual([d for d in self.store.list_datasets() if d["lang"] == "ar"], [])
        # Other languages are untouched.
        self.assertGreater(self.store.word_counts("fr", "bonjour")[0], 0)
        self.assertEqual(self.store.language_mode("fr"), "word")

    def test_cli_language_create_switch_remove(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(["language", "add", "qab", "--name", "Test Language", "--direction", "rtl"])
            rc2 = cli.main(["language", "set", "qab", "--primary", "--enable"])
            rc3 = cli.main(["language", "remove", "qab"])
            out2 = io.StringIO()
            with redirect_stdout(out2):
                cli.main(["language", "list"])
        self.assertEqual((rc, rc2, rc3), (0, 0, 0))
        s = config.load_settings()
        self.assertNotIn("qab", s["languages"])
        self.assertEqual(self.store.language_meta("qab").get("name"), "Test Language")
        self.assertIn("Test Language", out2.getvalue())


class StatisticalBaseModelTests(unittest.TestCase):
    def test_generic_folded_and_compact_lexicon_indexes(self):
        from linuxboard.base import BaseModel
        en = BaseModel("en")
        fr = BaseModel("fr")
        try:
            # Folded keys are built from Unicode decomposition for any language.
            self.assertIn("mangé", [r[0] for r in fr.alias_variants(0, "mange")])
            self.assertIn("être", [r[0] for r in fr.alias_variants(0, "etre")])
            self.assertIn("l'école", [r[0] for r in fr.alias_variants(0, "l'ecole")])
            # Compact keys restore apostrophes/hyphens without language rules.
            self.assertIn("don't", [r[0] for r in en.alias_variants(1, "dont")])
            # Alphabet and character model are learned from the data.
            self.assertTrue({"a", "e", "t"} <= set(en.alphabet()))
            self.assertIn("é", fr.alphabet())
            valid = en.spelling_logprob("development")
            gibberish = en.spelling_logprob("xzqvjkw")
            self.assertGreater(valid, gibberish)
        finally:
            en.close()
            fr.close()


class ImportSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gbimp-")
        self._home = os.environ.get("LINUXBOARD_HOME")
        os.environ["LINUXBOARD_HOME"] = self.tmp
        self.store = PersonalStore()

    def tearDown(self):
        self.store.close()
        if self._home is None:
            os.environ.pop("LINUXBOARD_HOME", None)
        else:
            os.environ["LINUXBOARD_HOME"] = self._home
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_generalizes_accent_and_capitalization_to_unseen_imported_words(self):
        from linuxboard import config
        from linuxboard.prediction import PredictionEngine
        p = Path(self.tmp) / "personal_domain.txt"
        p.write_text(
            ("Le zorglubé rayonne dans l'atelier. Zephyrix construit le zorglubé. "
             "Zephyrix vérifie chaque zorglubé. ") * 20, encoding="utf-8")
        import_text_file(p, "fr", self.store, dataset_name="personal_domain.txt")
        s = config.validate({"languages": ["fr"], "primary_language": "fr"})
        pred = PredictionEngine(self.store)
        try:
            # Invented accented word: no rule or word list contains it; the
            # learned lexicon/variant index + spelling model corrects it.
            rows = pred.corrections("zorglube", [], ["fr"], s)
            self.assertTrue(rows and rows[0]["word"] == "zorglubé", rows)
            self.assertGreaterEqual(rows[0]["confidence"], float(s["autocorrect_threshold"]))
            # Invented proper noun: capitalization probability is learned from
            # corpus observations rather than from a name list.
            r = pred.suggest("zephyrix", [], False, s)
            self.assertIsNotNone(r["active_correction"])
            self.assertEqual(r["active_correction"]["text"], "Zephyrix")
            caps, corpus = self.store.word_case_stats("fr", "zephyrix")
            self.assertGreaterEqual(corpus, 20)
            self.assertGreater(caps / corpus, 0.95)
        finally:
            pred.close()

    def test_import_progress_is_incremental_by_batch(self):
        p = Path(self.tmp) / "big.txt"
        p.write_text(("Generic sentence about calibration and measurement. " * 2000 + "\n") * 3,
                     encoding="utf-8")
        seen = []
        res = import_text_file(p, "en", self.store, progress=lambda d: seen.append(dict(d)),
                               batch_tokens=3000)
        self.assertGreater(res["batches"], 3)
        self.assertEqual([d["stage"] for d in seen][-1], "done")
        self.assertEqual(seen[-1]["bytes"], seen[-1]["total"])
        # batches are monotonic and there is more than one progress callback
        batches = [d["batch"] for d in seen]
        self.assertEqual(batches, sorted(batches))
        self.assertGreaterEqual(len(seen), 3)

    def test_failed_import_rolls_back_partial_statistics(self):
        class FailingStore(PersonalStore):
            def __init__(self, path):
                super().__init__(path)
                self.import_batches = 0

            def record_event(self, lang, source, payload, ts=None, dataset_id=None, session=None):
                if source == "import":
                    self.import_batches += 1
                    if self.import_batches >= 2:
                        raise RuntimeError("simulated write failure")
                return super().record_event(lang, source, payload, ts=ts, dataset_id=dataset_id, session=session)

        failing = FailingStore(str(self.store.path) + ".failing")
        try:
            failing.record_event("en", "typing", {"w": {"preexisting": 2}}, ts=int(time.time()) - 100)
            p = Path(self.tmp) / "fail.txt"
            p.write_text("needle " * 30000, encoding="utf-8")
            with self.assertRaises(RuntimeError):
                import_text_file(p, "en", failing, dataset_name="fail", batch_tokens=50)
            self.assertEqual(failing.list_datasets(), [])
            self.assertEqual(failing.word_counts("en", "needle"), (0, 0))
            self.assertEqual(failing.word_counts("en", "preexisting"), (0, 2))
            self.assertEqual(failing.summary()["import_events"], 0)
            # cache size restored after the failed import
            row = failing.con.execute("PRAGMA cache_size").fetchone()
            self.assertEqual(int(row[0]), -8000)
        finally:
            failing.close()

    def test_cancel_rolls_back_partial_import(self):
        p = Path(self.tmp) / "cancel.txt"
        p.write_text(("Another long calibration text with many words and repetitions. " * 1000 + "\n") * 3,
                     encoding="utf-8")
        before_words = self.store.word_counts("en", "calibration")
        seen = []
        def progress(d):
            seen.append(d)
            if d["batch"] >= 1:
                import threading
                ev.set()
        import threading
        ev = threading.Event()
        with self.assertRaises(ImportCancelled):
            import_text_file(p, "en", self.store, progress=progress, cancel_event=ev, batch_tokens=1000)
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.store.list_datasets(), [])
        self.assertEqual(self.store.word_counts("en", "calibration"), before_words)
        self.assertFalse(self.store.con.execute(
            "SELECT 1 FROM events WHERE dataset_id IS NOT NULL").fetchone())

    def test_import_bounds_rare_ngram_explosion(self):
        import random
        import string
        rng = random.Random(7)
        vocab = ["".join(rng.choice(string.ascii_lowercase) for _ in range(rng.randint(4, 8)))
                 for _ in range(2000)]
        parts = []
        for i in range(5000):
            parts.append(rng.choice(vocab))
            if i % 40 == 0:
                parts.append("common repeated phrase")  # high-count context survives
        p = Path(self.tmp) / "diverse.txt"
        p.write_text(" ".join(parts), encoding="utf-8")
        res = import_text_file(p, "en", self.store, dataset_name="diverse", batch_tokens=20000)
        summ = self.store.summary()
        max_ngrams = NGRAM_BATCH_LIMITS[2] + NGRAM_BATCH_LIMITS[3] + NGRAM_BATCH_LIMITS[4]
        self.assertLessEqual(summ["ngrams"], max_ngrams)
        self.assertLess(res["tokens"] / max(1, summ["ngrams"]), 10)
        # repeated common context is retained for next-word prediction
        pairs = self.store.next_word_counts("en", 2, "common")
        self.assertIn("repeated", [p[0] for p in pairs])
        # all vocabulary is still learned
        self.assertGreaterEqual(summ["words"], 500)

    def test_import_uses_supplied_timestamp_and_last_used(self):
        p = Path(self.tmp) / "old.txt"
        p.write_text("Old imported knowledge about spectroscopy.\n" * 10, encoding="utf-8")
        old_ts = int(time.time()) - 7200
        import_text_file(p, "en", self.store, timestamp=old_ts)
        imp, learn = self.store.word_counts("en", "spectroscopy")
        self.assertGreater(imp, 0)
        ts = self.store.con.execute(
            "SELECT MIN(ts), MAX(ts) FROM events WHERE source='import'").fetchone()
        self.assertEqual(ts[0], old_ts)
        self.assertEqual(ts[1], old_ts)
        self.store.forget_recent(seconds=300)
        # old import is outside the window and must stay
        self.assertGreater(self.store.word_counts("en", "spectroscopy")[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

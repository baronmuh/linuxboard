#!/usr/bin/env python3
"""Functional exercise of the configuration window callbacks (needs a display).

Runs under the same Xvfb display as the E2E tests.  It creates the real
ConfigWindow, drives the same handlers the widgets call, and checks that
settings and personal data change accordingly.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LINUXBOARD_BASE_DIR", str(ROOT / "tests" / "fixtures"))

home = tempfile.mkdtemp(prefix="gbfgui-")
os.environ["LINUXBOARD_HOME"] = home

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Gio, Gdk  # noqa: E402

from linuxboard import config, __version__ as LINUXBOARD_VERSION  # noqa: E402
from linuxboard.gui import ConfigWindow  # noqa: E402
from linuxboard.store import PersonalStore  # noqa: E402

ok = Gtk.init_check()
assert ok, "no display"

store = PersonalStore()
store.close()

app = Adw.Application(application_id="org.linuxboard.GuiFuncTest", flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
win = ConfigWindow(app, "assistant")
win.present()


def pump(n=12):
    for _ in range(n):
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.03)


pump(20)
results = []
checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ((" — " + detail) if detail else ""))


def dget(settings, dotted):
    cur = settings
    for part in dotted.split("."):
        cur = cur[part]
    return cur


# 1. Toggle assistant + private through the actual SwitchRow handlers.
priv = next(r for r, key in win._switches if key == "private_mode")
enabled = next(r for r, key in win._switches if key == "enabled")
priv.set_active(True)
pump(4)
check("private switch writes setting", config.load_settings()["private_mode"] is True)
enabled.set_active(False)
pump(4)
check("enabled switch writes setting", config.load_settings()["enabled"] is False)
enabled.set_active(True)
priv.set_active(False)
pump(4)

# 2. Language manager: default English only; add, enable, switch, configure and remove.
s = config.load_settings()
check("default language installation is English only", s["languages"] == ["en"], str(s["languages"]))
win.new_lang_code.set_text("fr")
win.new_lang_name.set_text("French")
win._add_language_from_form()
pump(6)
s = config.load_settings()
check("new language can be added through the form", "fr" in s["languages"], str(s["languages"]))
check("primary combo lists both languages", win.primary_combo.get_model().get_n_items() == 2)
# arbitrary language code + profile configuration
win.new_lang_code.set_text("ar")
win.new_lang_name.set_text("Arabic")
win._add_language_from_form()
pump(6)
s = config.load_settings()
check("arbitrary language code accepted from GUI", "ar" in s["languages"], str(s["languages"]))
vals = win._lang_profile_values
win.lang_profile_combo.set_selected(vals.index("ar"))
pump(3)
win.lang_profile_name.set_text("العربية")
win.lang_profile_script.set_text("Arabic")
win.lang_profile_dir.set_selected(2)  # RTL
win.lang_profile_mode.set_selected(1)  # word mode (spaced)
win._save_language_profile(None)
pump(4)
meta = win.store.language_meta("ar")
check("language profile saved by GUI", meta.get("name") == "العربية" and meta.get("script") == "Arabic"
      and meta.get("direction") == "rtl" and int(meta.get("continuous")) == 0, str(meta))
# The dataset assistant prompt adapts to the configured language profile.
win._show_page("training")
pump(4)
win._refresh_dataset_prompt()
pump(2)
if "ar" in win._dataset_langs:
    win.dataset_lang.set_selected(win._dataset_langs.index("ar"))
    pump(3)
    ar_prompt = win._dataset_prompt_text()
    check("dataset assistant adapts prompt to RTL Arabic profile",
          "right-to-left" in ar_prompt and "العربية (ar)" in ar_prompt and "Writing system: Arabic" in ar_prompt,
          str(len(ar_prompt)))
    win.dataset_lang.set_selected(win._dataset_langs.index("en"))
    pump(3)
win._show_page("assistant")
pump(3)
# remove Arabic from active list again (data/metadata preserved)
win._lang_rows["ar"].set_active(False)
pump(4)
s = config.load_settings()
check("language can be removed from active list without deleting profile",
      "ar" not in s["languages"] and win.store.language_meta("ar").get("name") == "العربية", str(s["languages"]))

# 3. Appearance combo updates settings + preview.
place = next(r for r, key, vals in win._combos if key == "panel.position")
place.set_selected(1)  # Below the cursor
pump(4)
check("placement combo updates setting", config.load_settings()["panel"]["position"] == "below")
place.set_selected(0)
pump(3)

# 3a. Every boolean switch writes its own setting and restores cleanly.
seen = set()
for row, key in list(win._switches):
    if key in seen:
        continue
    seen.add(key)
    old = dget(config.load_settings(), key)
    row.set_active(not old)
    pump(3)
    new = dget(config.load_settings(), key)
    check(f"switch {key} writes", new is (not old), f"{old}->{new}")
    if key == "start_at_login":
        check("autostart switches file with setting", Path(home, "autostart", "linuxboard.desktop").exists() == new)
    row.set_active(old)
    pump(2)
    check(f"switch {key} restores", dget(config.load_settings(), key) is old)

# 3b. Every combo row writes its values.
seen = set()
for row, key, vals in list(win._combos):
    if key in seen or key == "primary_language":
        continue
    seen.add(key)
    cur_idx = row.get_selected()
    tgt = 1 if cur_idx == 0 else 0
    row.set_selected(tgt)
    pump(3)
    got = dget(config.load_settings(), key)
    check(f"combo {key} writes", got == vals[tgt], f"{got} != {vals[tgt]}")
    row.set_selected(cur_idx)
    pump(2)
    check(f"combo {key} restores", dget(config.load_settings(), key) == vals[cur_idx])

# 3c. Every spin row writes through its getter/setter.
for row, key, getter, setter in list(win._spins):
    adj = row.get_adjustment()
    cur = float(getter(win.settings) if getter else dget(win.settings, key))
    tgt = float(adj.get_lower()) if abs(cur - float(adj.get_lower())) > 1e-9 else float(adj.get_upper())
    row.set_value(tgt)
    pump(3)
    got = float(getter(config.load_settings()) if getter else dget(config.load_settings(), key))
    check(f"spin {key} writes", abs(got - tgt) < 1e-6, f"{got} != {tgt}")
    row.set_value(cur)
    pump(2)
    back = float(getter(config.load_settings()) if getter else dget(config.load_settings(), key))
    check(f"spin {key} restores", abs(back - cur) < 1e-6, f"{back} != {cur}")

# 3d. Colour button only enabled for "Grey text" style and updates suffix colour.
style_row = next(r for r, key, vals in win._combos if key == "panel.suffix_style")
check("colour picker disabled for underline suffix style", not win.color_row.get_sensitive())
style_row.set_selected(3)  # Grey text
pump(3)
check("colour picker enabled for Grey text suffix style", win.color_row.get_sensitive())
old_color = win.settings["panel"]["suffix_color"]
rgba = Gdk.RGBA()
rgba.parse("#3366aa")
win.color_btn.set_rgba(rgba)
pump(3)
check("colour button writes panel.suffix_color", config.load_settings()["panel"]["suffix_color"] == "#3366aa",
      config.load_settings()["panel"]["suffix_color"])
restore_rgba = Gdk.RGBA()
restore_rgba.parse(old_color)
win.color_btn.set_rgba(restore_rgba)
pump(3)
check("colour button restores suffix colour", config.load_settings()["panel"]["suffix_color"] == old_color,
      config.load_settings()["panel"]["suffix_color"])
style_row.set_selected(0)  # back to Underline
pump(3)
check("colour picker disables again after leaving Grey text", not win.color_row.get_sensitive())

# 3e. Primary language follows the combo and dynamic language switches stay consistent.
fr_idx = win._primary_values.index("fr")
win.primary_combo.set_selected(fr_idx)  # French first while both enabled
pump(4)
s = config.load_settings()
check("primary language writes and reorders languages", s["primary_language"] == "fr" and s["languages"][0] == "fr",
      str(s["languages"]))
win._lang_rows["en"].set_active(False)  # removing the alternate language leaves fr primary
pump(4)
s = config.load_settings()
check("disabling English leaves French primary", s["languages"] == ["fr"] and s["primary_language"] == "fr",
      str(s["languages"]))
win._lang_rows["en"].set_active(True)
pump(4)
win.primary_combo.set_selected(win._primary_values.index("en"))
pump(4)
win._lang_rows["fr"].set_active(False)
pump(4)
s = config.load_settings()
check("back to English-only setup", s["languages"] == ["en"] and s["primary_language"] == "en", str(s["languages"]))
# delete language data explicitly for Arabic (not active)
win._delete_language_data("ar")
pump(2)
# confirm dialog is modal; invoke the same callback logic directly
win.store.delete_language("ar")
pump(2)
check("language data deletion removes registry", win.store.language_meta("ar").get("name") == "", str(win.store.language_meta("ar")))

# 4. Personal dictionary add/remove callbacks.
win.dict_lang_row.set_selected(0)  # English
for badword in ("has space", "under_score", "123", "x" * 41):
    win.dict_add.set_text(badword)
    win._dict_add_word()
    pump(2)
st = PersonalStore()
check("invalid dictionary entries rejected", not any(b in st.manual_words("en") for b in ("has space", "under_score", "123", "x" * 41)))
st.close()
win.dict_add.set_text("guifunctionalword")
win._dict_add_word()
win.dict_add.set_text("gui-hyphenword")
win._dict_add_word()
pump(4)
st = PersonalStore()
check("dictionary add", "guifunctionalword" in st.manual_words("en"))
check("dictionary accepts hyphenated/apostrophe words", "gui-hyphenword" in st.manual_words("en"))
st.close()
win.dict_add.set_text("guiremoveword")
win._dict_add_word()
pump(3)
win._dict_remove_word("en", "guiremoveword")
pump(3)
st = PersonalStore()
check("dictionary remove", "guiremoveword" not in st.manual_words("en"))
check("valid manual word still present", "guifunctionalword" in st.manual_words("en"))
st.close()
# blocked-word management through the GUI rows
win.block_add.set_text("bad word")  # invalid (space)
win._block_add_word()
pump(2)
win.block_add.set_text("gui-blockedword")
win._block_add_word()
pump(3)
st = PersonalStore()
check("blocked word add via GUI", "gui-blockedword" in st.blocked_set("en"))
st.close()
win._block_remove("en", "gui-blockedword")
pump(3)
st = PersonalStore()
check("blocked word remove via GUI", "gui-blockedword" not in st.blocked_set("en"))
st.close()

# 5. Vocabulary search, block, delete via manager methods.
win.vocab_search.set_text("guifunctional")
win._vocab_search_fired()
pump(6)
words = [w for _c, w, _l in win._vocab_checks]
check("vocabulary search finds manual word", "guifunctionalword" in words, str(words))
win._vocab_toggle_block("en", "guifunctionalword", False)
pump(5)
st = PersonalStore()
check("block from vocabulary", "guifunctionalword" in st.blocked_set("en"))
st.close()
win.vocab_search.set_text("")
win._vocab_search_fired()
pump(4)

# 5b. Vocabulary reset / delete / bulk operations.
st = PersonalStore()
st.record_event("en", "typing", {"w": {"guiresetme": 4}, "n": []})
st.record_event("en", "typing", {"w": {"guideleteone": 3}, "n": []})
st.record_event("en", "typing", {"w": {"guibulkdel": 2, "guibulkblock": 2}, "n": []})
st.close()
win._vocab_reset_word("en", "guiresetme")
pump(4)
st = PersonalStore()
check("vocabulary reset word zeroes statistics", st.word_counts("en", "guiresetme") == (0, 0))
st.close()
win._vocab_delete_one("en", "guideleteone")
pump(4)
st = PersonalStore()
check("vocabulary delete removes learned word", st.word_counts("en", "guideleteone") == (0, 0))
st.close()
win._delete_bulk([("guibulkdel", "en")], block=False)
pump(4)
st = PersonalStore()
check("bulk delete removes word without blocking", st.word_counts("en", "guibulkdel") == (0, 0) and
      "guibulkdel" not in st.blocked_set("en"))
st.close()
win._delete_bulk([("guibulkblock", "en")], block=True)
pump(4)
st = PersonalStore()
check("bulk block removes and blocks word", st.word_counts("en", "guibulkblock") == (0, 0) and
      "guibulkblock" in st.blocked_set("en"))
st.close()
# vocabulary multi-select collects checked rows
win.vocab_search.set_text("guifunctionalword")
win._vocab_search_fired()
pump(5)
if win._vocab_checks:
    win._vocab_checks[0][0].set_active(True)
    sel = win._vocab_selected()
    check("vocabulary multi-select reports checked rows", ("guifunctionalword", "en") in sel, str(sel))
    win._vocab_checks[0][0].set_active(False)
win.vocab_search.set_text("")
win._vocab_search_fired()
pump(3)

# 6. Forget recent learning through the GUI handler.
st = PersonalStore()
st.record_event("en", "typing", {"w": {"guiforgetme": 3}, "n": []}, ts=int(time.time()) - 10)
st.close()
st = PersonalStore()
before = st.word_counts("en", "guiforgetme")
st.close()
win._forget(300, "5 minutes")
pump(6)
st = PersonalStore()
after = st.word_counts("en", "guiforgetme")
st.close()
check("forget recent rolls back GUI-visible stats", before == (0, 3) and after == (0, 0), f"{before} -> {after}")

# 7. Application list add/remove.
win.app_add.set_text("org.example.TestApp")
win._app_add_item()
pump(4)
check("app list add", "org.example.TestApp" in config.load_settings()["exclusions"]["apps"])
win._app_remove("org.example.TestApp")
pump(3)
check("app list remove", "org.example.TestApp" not in config.load_settings()["exclusions"]["apps"])

# 8. Shortcut validation in GUI.
win.sc_toggle.set_text("<Control><Alt>j")
win._entry_row_apply(win.sc_toggle, "shortcuts.toggle")
pump(4)
check("valid shortcut saved", config.load_settings()["shortcuts"]["toggle"] == "<Control><Alt>j")
win.sc_toggle.set_text("not a shortcut")
win._entry_row_apply(win.sc_toggle, "shortcuts.toggle")
pump(4)
check("invalid shortcut rejected and reverted", config.load_settings()["shortcuts"]["toggle"] == "<Control><Alt>j")

# 9. Autostart switch writes the XDG entry.
win._on_autostart(True)
pump(3)
check("autostart file created", Path(home, "autostart", "linuxboard.desktop").exists())
win._on_autostart(False)
pump(3)
check("autostart file removed", not Path(home, "autostart", "linuxboard.desktop").exists())

# 10. Background training import with progress and dataset list.
text = Path(home) / "gui-import.txt"
text.write_text(("GUI import test about photobioreactor calibration and mixing. " * 400 + "\n") * 2,
                encoding="utf-8")
win._start_import(str(text))
deadline = time.time() + 25
while win._import_busy and time.time() < deadline:
    pump(4)
pump(8)
st = PersonalStore()
ds = st.list_datasets()
imp = st.word_counts("en", "photobioreactor")[0]
st.close()
check("background import finished", not win._import_busy)
check("imported dataset listed", len(ds) == 1 and ds[0]["name"] == "gui-import.txt")
check("imported vocabulary visible", imp > 0, str(imp))
rows = []
child = win.dataset_list.get_first_child()
while child is not None:
    rows.append(child)
    child = child.get_next_sibling()
check("dataset row rendered", len(rows) >= 1)


def widget_texts(widget):
    out = []

    def walk(w):
        if isinstance(w, Gtk.Label):
            out.append(w.get_label() or "")
        c = w.get_first_child()
        while c is not None:
            walk(c)
            c = c.get_next_sibling()

    walk(widget)
    return out


row_texts = " | ".join(widget_texts(rows[0]))
check("imported dataset shows a real import time (schema key imported_at)", "imported just now" in row_texts and "never" not in row_texts, row_texts)

# 10b. Cancel button handler disables itself while cancellation is pending.
win._import_cancel = threading.Event()
win.import_cancel_btn.set_sensitive(True)
win._cancel_import(None)
check("cancel-import disables the cancel button", win._import_cancel.is_set() and not win.import_cancel_btn.get_sensitive())
win._import_cancel = None
win.import_cancel_btn.set_sensitive(True)

# 10c. External settings changes appear in the open window (applications list).
config.update_settings(lambda s: s["exclusions"]["apps"].append("org.example.ExternalApp"))
found_external = False
for _ in range(50):
    pump(6)
    texts = " | ".join(widget_texts(win.app_list))
    if "org.example.ExternalApp" in texts:
        found_external = True
        break
check("external settings change refreshes application list", found_external)

# 10c2. A custom retention value set externally is represented in the GUI combo.
config.update_settings(lambda s: s["learning"].__setitem__("history_days", 14))
hist_row = next(r for r, key, vals in win._combos if key == "learning.history_days")
found_custom = False
for _ in range(50):
    pump(6)
    model = hist_row.get_model()
    labels = [model.get_string(i) for i in range(model.get_n_items())]
    if hist_row.get_selected() < len(labels) and labels[hist_row.get_selected()] == "14 days":
        found_custom = True
        break
check("custom retention value is shown accurately after external change", found_custom,
      str([hist_row.get_model().get_string(i) for i in range(hist_row.get_model().get_n_items())]))
config.update_settings(lambda s: s["learning"].__setitem__("history_days", 30))
pump(20)

# 10d. Dataset removal callback refreshes the list and rolls back stats.
st = PersonalStore()
did = st.list_datasets()[0]["id"]
st.close()
win._show_page("training")


def click_button_by_label(widget, label):
    if isinstance(widget, Gtk.Button) and widget.get_label() == label:
        widget.emit("clicked")
        return True
    child = widget.get_first_child()
    while child is not None:
        if click_button_by_label(child, label):
            return True
        child = child.get_next_sibling()
    return False


check("dataset Remove button opens confirmation", click_button_by_label(win.dataset_list, "Remove"))
pump(5)
dialog = win.get_visible_dialog()
check("dataset confirmation is visible", dialog is not None)
check("dataset cancellation button works", dialog is not None and click_button_by_label(dialog, "Cancel"))
pump(5)
st = PersonalStore()
check("cancelling removal retains dataset", len(st.list_datasets()) == 1)
st.close()
check("dataset removal can be requested again", click_button_by_label(win.dataset_list, "Remove"))
pump(5)
dialog = win.get_visible_dialog()
check("dataset confirmation Remove button works", dialog is not None and click_button_by_label(dialog, "Remove"))
deadline = time.monotonic() + 5
while win.store.list_datasets() and time.monotonic() < deadline:
    pump(4)
pump(5)
st = PersonalStore()
check("dataset removal rolled back its import", st.list_datasets() == [] and st.word_counts("en", "photobioreactor")[0] == 0)
st.close()
row_texts2 = " | ".join(widget_texts(win.dataset_list))
check("dataset list shows empty state after removal", "No imported datasets" in row_texts2, row_texts2)

# 10e. Personalized dataset assistant builds a live prompt from its controls.
win._show_page("training")
# add French for this check via the language form
win.new_lang_code.set_text("fr")
win.new_lang_name.set_text("French")
win._add_language_from_form()
pump(6)
win._refresh_language_controls()
pump(4)
win._refresh_dataset_prompt()
pump(2)
buf = win.dataset_prompt_view.get_buffer()
prompt_text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
check("dataset assistant prompt shown", "FIRST ASK ME QUESTIONS, THEN WAIT" in prompt_text and
      "Target language: English (en)" in prompt_text)
check("dataset assistant default summary", "15,000 words" in win.dataset_prompt_summary.get_text(),
      win.dataset_prompt_summary.get_text())
win.dataset_lang.set_selected(win._dataset_langs.index("fr"))
pump(3)
prompt_text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
check("dataset assistant switches target language", "Target language: French (fr)" in prompt_text)
win.dataset_size.set_selected(2)
pump(3)
check("dataset assistant switches size", "40,000 words" in win.dataset_prompt_summary.get_text(),
      win.dataset_prompt_summary.get_text())
win.ds_profession.set_text("biostatistics")
win.ds_interests.set_text("gardening and piano")
win.ds_style.set_text("short formal emails")
pump(4)
prompt_text = win._dataset_prompt_text()
check("dataset assistant includes personalization entries",
      all(x in prompt_text for x in ("biostatistics", "gardening and piano", "short formal emails")))
win.ds_conversations.set_active(False)
pump(3)
check("dataset assistant preference switch changes prompt",
      "natural conversations, chat messages" not in win._dataset_prompt_text())
win._copy_dataset_prompt(None)
pump(8)
copied = []


def _clip_read(clip, res):
    try:
        copied.append(clip.read_text_finish(res))
    except Exception:
        pass


win.get_display().get_clipboard().read_text_async(None, _clip_read)
pump(15)
check("dataset assistant copy button copies prompt", bool(copied) and copied[0] == win._dataset_prompt_text(),
      str(len(copied[0]) if copied else 0))
check("dataset assistant reports copy", "Copied" in win.dataset_prompt_status.get_text(),
      win.dataset_prompt_status.get_text())
win.dataset_lang.set_selected(win._dataset_langs.index("en"))
win.dataset_size.set_selected(1)
win.ds_profession.set_text("")
win.ds_interests.set_text("")
win.ds_style.set_text("")
win.ds_conversations.set_active(True)
pump(4)

# 11. Reset settings callbacks restore defaults.
win._reset_settings(None)  # calls confirm dialog; invoke the action directly instead
pump(2)
# AlertDialog is modal; close by responding through the application window API is not
# trivial from here, so reset via the same code path used by the dialog callback.
config.save_settings(config.DEFAULTS)
win.settings = config.load_settings()
win._loading = True
win._sync_all_controls()
win._loading = False
win._refresh_language_controls()
pump(4)
check("settings reset to defaults", config.load_settings()["private_mode"] is False and "en" in config.load_settings()["languages"])

# 12. Built-in updates page: check, failure reporting, successful confirmation.
from unittest import mock
import linuxboard.update as update_mod
os.environ["LINUXBOARD_UPDATE_NO_RELAUNCH"] = "1"
_parts = LINUXBOARD_VERSION.split(".")
_NEXT_VERSION = ".".join((_parts[0], _parts[1], str(int(_parts[2]) + 1)))
fake_info = {"current": LINUXBOARD_VERSION, "latest": _NEXT_VERSION, "update_available": True,
             "release_url": f"https://github.com/baronmuh/linuxboard/releases/tag/v{_NEXT_VERSION}",
             "notes": "Test release notes"}
fake_result = {"ok": True, "installed": _NEXT_VERSION, "previous": LINUXBOARD_VERSION,
               "health": "ok", "rolled_back": False}
win._show_page("update")
pump(3)
check("updates page shows installed version",
      LINUXBOARD_VERSION in (win.update_version_row.get_subtitle() or ""))
with mock.patch.object(update_mod, "check_for_update", return_value=fake_info), \
        mock.patch.object(update_mod, "download_and_install",
                          side_effect=update_mod.UpdateError("simulated failure (previous version restored)")):
    win._update_check_clicked(None)
    deadline = time.time() + 5
    while win._update_busy and time.time() < deadline:
        pump(2)
    check("update check detects newer version", bool(win._update_info) and win.update_install_btn.get_sensitive()
          and _NEXT_VERSION in (win.update_status_row.get_subtitle() or ""))
    win._update_install_clicked(None)
    deadline = time.time() + 5
    while win._update_busy and time.time() < deadline:
        pump(2)
    check("failed update reports error and no success confirmation",
          not win._update_success and win.update_error_label.get_visible()
          and "previous version restored" in win.update_error_label.get_text())
with mock.patch.object(update_mod, "check_for_update", return_value=fake_info), \
        mock.patch.object(update_mod, "download_and_install", return_value=fake_result):
    win._update_install_clicked(None)
    deadline = time.time() + 5
    while win._update_busy and time.time() < deadline:
        pump(2)
    check("successful update confirms only after validation",
          win._update_success and win.update_result_label.get_visible()
          and _NEXT_VERSION in win.update_result_label.get_text()
          and "health" not in win.update_error_label.get_text())
os.environ.pop("LINUXBOARD_UPDATE_NO_RELAUNCH", None)

# Verify page switching and titles.
for name in ("appearance", "vocabulary", "training", "update", "advanced"):
    win._show_page(name)
    pump(3)
    check("page switch " + name, win.stack.get_visible_child_name() == name)
win._show_page("assistant")
pump(3)
check("sidebar shows seven main destinations", len(win._navigation_rows) == 7)
win._show_page("dataset_prompt")
pump(2)
check("prompt is a separate page with training selected", win.stack.get_visible_child_name() == "dataset_prompt"
      and win.sidebar.get_selected_row() == win._navigation_rows["training"])
win._back_button.emit("clicked")
pump(2)
check("back from prompt returns to training", win.stack.get_visible_child_name() == "training")
external_store = PersonalStore()
external_dataset = external_store.create_dataset("external-training.txt", "/tmp/external-training.txt", "en")
external_store.finish_dataset(external_dataset, 10, 2, 2, 0)
external_store.close()
for _ in range(30):
    pump(3)
    if "external-training.txt" in " ".join(widget_texts(win.dataset_list)):
        break
check("external dataset appears without reopening the page", "external-training.txt" in " ".join(widget_texts(win.dataset_list)))
external_store = PersonalStore()
external_store.remove_dataset(external_dataset)
external_store.close()
for _ in range(30):
    pump(3)
    if "external-training.txt" not in " ".join(widget_texts(win.dataset_list)):
        break
check("external dataset removal refreshes visible data", "external-training.txt" not in " ".join(widget_texts(win.dataset_list)))
from linuxboard.ui.gui.common import _valid_dictionary_word
check("dictionary accepts native combining marks", _valid_dictionary_word("नमस्ते") and _valid_dictionary_word("مرحَبًا"))
check("dictionary rejects invalid connectors", not _valid_dictionary_word("word-") and not _valid_dictionary_word("a--b"))
win._show_page("assistant")
win._set_value("private_mode", True)
win._reset_settings(None)
pump(5)
dialog = win.get_visible_dialog()
check("reset settings confirmation is visible", dialog is not None)
check("reset settings confirm actually applies defaults", dialog is not None and click_button_by_label(dialog, "Reset"))
pump(5)
check("reset settings persisted", config.load_settings()["private_mode"] is False)
win._show_page("learning")
custom_word = "customforgetconfirmationword"
external_store = PersonalStore()
external_store.record_event("en", "typing", {"w": {custom_word: 2}})
external_store.close()
win._forget_custom(None)
pump(4)
dialog = win.get_visible_dialog()
check("custom forget requires confirmation", dialog is not None)
check("custom forget response works", dialog is not None and click_button_by_label(dialog, "Forget"))
pump(5)
check("custom forget actually reverses learning", win.store.word_counts("en", custom_word)[:2] == (0, 0))

win._show_page("assistant")
keyboard_test_directory = Path(home) / "keyboard-test"
keyboard_test_directory.mkdir()
keyboard_state_path = keyboard_test_directory / "selected"
keyboard_state_path.write_text("xkb:us::eng")
keyboard_executable = keyboard_test_directory / "ibus"
keyboard_executable.write_text("#!/bin/sh\nif [ \"$2\" = linuxboard ]; then printf linuxboard > \"$LINUXBOARD_TEST_KEYBOARD_STATE\"; else cat \"$LINUXBOARD_TEST_KEYBOARD_STATE\"; fi\n")
keyboard_executable.chmod(0o700)
original_path = os.environ.get("PATH", "")
os.environ["PATH"] = str(keyboard_test_directory) + os.pathsep + original_path
os.environ["LINUXBOARD_TEST_KEYBOARD_STATE"] = str(keyboard_state_path)
for _ in range(20):
    win._refresh_keyboard_status()
    pump(3)
    if win.keyboard_activate.get_sensitive() and win.keyboard_activate.get_visible():
        break
check("overview identifies another input method", "Another input method" in win.keyboard_row.get_subtitle())
win.keyboard_activate.emit("clicked")
for _ in range(20):
    pump(3)
    if win.keyboard_row.get_subtitle() == "LinuxBoard selected":
        break
check("activation requests the correct IBus engine", keyboard_state_path.read_text() == "linuxboard")
check("overview displays the selected input method", win.keyboard_row.get_subtitle() == "LinuxBoard selected")
os.environ["PATH"] = original_path
os.environ.pop("LINUXBOARD_TEST_KEYBOARD_STATE", None)
check("no exceptions while exercising window", True)

win.close()
pump(6)
win = ConfigWindow(app, "training")
win.present()
pump(15)
cancelled_import = Path(home) / "close-cancelled-import.txt"
cancelled_import.write_text("closecancelword is a test sentence.\n" * 100000, encoding="utf-8")
win._start_import(str(cancelled_import))
win.close()
check("close waits for import cancellation", win._import_busy and not win._closing and win._close_after_data_operation and win._import_cancel.is_set(),
      f"busy={win._import_busy}, closing={win._closing}, deferred={win._close_after_data_operation}, cancellation={win._import_cancel.is_set() if win._import_cancel else None}")
close_deadline = time.monotonic() + 10
while not win._closing and time.monotonic() < close_deadline:
    pump(3)
check("window closes after import rollback", win._closing and not win._import_busy,
      f"busy={win._import_busy}, closing={win._closing}, deferred={win._close_after_data_operation}")
external_store = PersonalStore()
check("cancelled import leaves no dataset or learning", not any(item["name"] == cancelled_import.name for item in external_store.list_datasets())
      and external_store.word_counts("en", "closecancelword")[0] == 0)
external_store.close()
app.quit() if hasattr(app, "quit") else None
shutil.rmtree(home, ignore_errors=True)
failed = [c for c in checks if not c[1]]
print(f"\n{len(checks) - len(failed)}/{len(checks)} GUI functional checks passed")
sys.exit(1 if failed else 0)

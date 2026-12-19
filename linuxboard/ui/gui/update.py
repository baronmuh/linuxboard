from __future__ import annotations

from .common import *  # noqa: F401,F403
from ... import __version__


class UpdatePages:
    def _page_update(self):
        page = self._make_page("update")
        page.set_description(
            "Keep LinuxBoard up to date from the official GitHub repository. "
            "Typing and learning stay completely offline; the network is used only when you check or install an update.")

        g = self._group("Installed version")
        self.update_version_row = Adw.ActionRow()
        self.update_version_row.set_title("LinuxBoard")
        self.update_version_row.set_subtitle(f"Version {__version__}")
        g.add(self.update_version_row)
        page.add(g)

        g = self._group("Updates",
                        "Updates are downloaded over HTTPS from github.com/baronmuh/linuxboard, checked with SHA-256, "
                        "installed safely and validated. Settings, languages, datasets and learned statistics are preserved.")
        self.update_status_row = Adw.ActionRow()
        self.update_status_row.set_title("Status")
        self.update_status_row.set_subtitle("Not checked yet")
        g.add(self.update_status_row)

        self.update_notes = Gtk.Label(label="", xalign=0)
        self.update_notes.set_wrap(True)
        self.update_notes.set_selectable(True)
        self.update_notes.add_css_class("dim-label")
        self.update_notes.set_visible(False)
        g.add(self.update_notes)

        self.update_result_label = Gtk.Label(label="", xalign=0)
        self.update_result_label.set_wrap(True)
        self.update_result_label.add_css_class("success")
        self.update_result_label.set_visible(False)
        g.add(self.update_result_label)

        self.update_error_label = Gtk.Label(label="", xalign=0)
        self.update_error_label.set_wrap(True)
        self.update_error_label.add_css_class("error")
        self.update_error_label.set_visible(False)
        g.add(self.update_error_label)

        self.update_progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.update_progress_box.set_margin_top(6)
        self.update_progress_box.set_margin_bottom(6)
        self.update_progress_label = Gtk.Label(label="", xalign=0)
        self.update_progress_label.add_css_class("dim-label")
        self.update_progress_bar = Gtk.ProgressBar()
        self.update_progress_box.append(self.update_progress_label)
        self.update_progress_box.append(self.update_progress_bar)
        self.update_progress_box.set_visible(False)
        g.add(self.update_progress_box)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_margin_top(6)
        self.update_spinner = Gtk.Spinner()
        self.update_spinner.set_visible(False)
        actions.append(self.update_spinner)
        self.update_check_btn = Gtk.Button.new_with_label("Check for updates")
        self.update_check_btn.connect("clicked", self._update_check_clicked)
        actions.append(self.update_check_btn)
        self.update_install_btn = Gtk.Button.new_with_label("Update LinuxBoard")
        self.update_install_btn.add_css_class("suggested-action")
        self.update_install_btn.set_sensitive(False)
        self.update_install_btn.connect("clicked", self._update_install_clicked)
        actions.append(self.update_install_btn)
        g.add(actions)
        page.add(g)

        g = self._group("Safety",
                        "The update is installed atomically. If the new version fails its health checks, "
                        "LinuxBoard automatically restores the previous working version.")
        row = Adw.ActionRow()
        row.set_title("Official repository")
        row.set_subtitle("https://github.com/baronmuh/linuxboard")
        row.set_activatable(False)
        g.add(row)
        page.add(g)

        self._update_busy = False
        self._update_mode = ""
        self._update_info = None
        self._update_success = False
        self._update_relaunch_id = None

    def _refresh_update_page(self):
        try:
            self.update_version_row.set_subtitle(f"Version {__version__}")
        except Exception:
            pass

    def _set_update_busy(self, busy: bool):
        self._update_busy = bool(busy)
        self.update_check_btn.set_sensitive(not busy)
        available = bool(self._update_info and self._update_info.get("update_available")) \
            and not self._update_success
        self.update_install_btn.set_sensitive((not busy) and available)
        self.update_spinner.set_visible(bool(busy))
        if busy:
            self.update_spinner.start()
        else:
            self.update_spinner.stop()

    def _update_check_clicked(self, _button=None):
        if self._update_busy:
            return
        self._update_mode = "check"
        self._update_success = False
        self._update_info = None
        self._set_update_busy(True)
        self.update_result_label.set_visible(False)
        self.update_error_label.set_visible(False)
        self.update_notes.set_visible(False)
        self.update_status_row.set_subtitle("Checking GitHub for the latest stable release…")
        self.update_progress_label.set_text("Contacting GitHub…")
        self.update_progress_bar.set_fraction(0.0)
        self.update_progress_box.set_visible(True)
        from ... import update as update_mod
        threading.Thread(target=self._update_check_worker, args=(update_mod,), daemon=True).start()

    def _update_check_worker(self, update_mod):
        try:
            info = update_mod.check_for_update()
            GLib.idle_add(self._update_check_done, info, None)
        except Exception as exc:
            GLib.idle_add(self._update_check_done, None, str(exc))

    def _update_check_done(self, info, error):
        if self._closing:
            return False
        if error:
            self._set_update_busy(False)
            self.update_progress_box.set_visible(False)
            self.update_status_row.set_subtitle("Could not check for updates")
            self.update_error_label.set_text(str(error))
            self.update_error_label.set_visible(True)
            return False
        self._update_info = info
        self.update_check_btn.set_sensitive(True)
        if info.get("update_available"):
            self.update_status_row.set_subtitle(
                f"Version {info['latest']} is available (installed: {info['current']})")
            self.update_install_btn.set_sensitive(True)
            notes = str(info.get("notes") or "").strip()
            if notes:
                self.update_notes.set_text(notes[:2000])
                self.update_notes.set_visible(True)
        else:
            self.update_status_row.set_subtitle(
                f"LinuxBoard {info['current']} is up to date (latest stable: {info['latest']})")
            self.update_install_btn.set_sensitive(False)
        self._set_update_busy(False)
        self.update_progress_box.set_visible(False)
        return False

    def _update_install_clicked(self, _button=None):
        if self._update_busy:
            return
        self._update_mode = "install"
        self._update_success = False
        self._set_update_busy(True)
        self.update_result_label.set_visible(False)
        self.update_error_label.set_visible(False)
        self.update_notes.set_visible(False)
        self.update_status_row.set_subtitle("Checking the latest stable release…")
        self.update_progress_label.set_text("Preparing update…")
        self.update_progress_bar.set_fraction(0.0)
        self.update_progress_box.set_visible(True)
        from ... import update as update_mod
        threading.Thread(target=self._update_install_worker, args=(update_mod,), daemon=True).start()

    def _update_install_worker(self, update_mod):
        try:
            info = update_mod.check_for_update()
            if not info.get("update_available"):
                result = {"up_to_date": True, "installed": info.get("current"),
                          "latest": info.get("latest")}
                GLib.idle_add(self._update_install_done, result, None)
                return
            def progress(phase, fraction, message):
                GLib.idle_add(self._update_progress, phase, fraction, message)
            result = update_mod.download_and_install(info, progress=progress)
            result["notes"] = info.get("notes", "")
            result["release_url"] = info.get("release_url", "")
            GLib.idle_add(self._update_install_done, result, None)
        except Exception as exc:
            GLib.idle_add(self._update_install_done, None, str(exc))

    def _update_progress(self, phase, fraction, message):
        if self._closing:
            return False
        self.update_progress_label.set_text(str(message))
        self.update_progress_bar.set_fraction(float(fraction))
        return False

    def _update_install_done(self, result, error):
        if self._closing:
            return False
        self._set_update_busy(False)
        if error:
            self.update_status_row.set_subtitle("Update failed")
            self.update_error_label.set_text(str(error))
            self.update_error_label.set_visible(True)
            self.update_progress_label.set_text("Update failed; the previous version is still active.")
            available = bool(self._update_info and self._update_info.get("update_available"))
            self.update_install_btn.set_sensitive(available)
            try:
                self.toast("Update failed — previous version restored")
            except Exception:
                pass
            return False
        if result.get("up_to_date"):
            self.update_progress_box.set_visible(False)
            self.update_status_row.set_subtitle(
                f"LinuxBoard {result.get('installed')} is up to date (latest stable: {result.get('latest')})")
            self.update_install_btn.set_sensitive(False)
            return False
        self._update_success = True
        self.update_progress_bar.set_fraction(1.0)
        self.update_progress_label.set_text("Update installed and validated.")
        self.update_status_row.set_subtitle(
            f"Updated from {result.get('previous')} to {result.get('installed')} and verified")
        self.update_result_label.set_text(
            f"LinuxBoard {result.get('installed')} was installed and passed all health checks. "
            "Your settings, languages, datasets and learned statistics are preserved.")
        self.update_result_label.set_visible(True)
        notes = str(result.get("notes") or "").strip()
        if notes:
            self.update_notes.set_text(notes[:2000])
            self.update_notes.set_visible(True)
        self.update_install_btn.set_sensitive(False)
        try:
            self.toast(f"LinuxBoard updated to {result.get('installed')}")
        except Exception:
            pass
        if os.environ.get("LINUXBOARD_UPDATE_NO_RELAUNCH") != "1":
            self._update_relaunch_id = GLib.timeout_add(1500, self._relaunch_after_update)
        return False

    def _relaunch_after_update(self):
        import shutil
        import subprocess
        self._update_relaunch_id = None
        try:
            env = dict(os.environ)
            launcher = shutil.which("linuxboard")
            if launcher:
                cmd = [launcher, "gui", "--page", "update"]
                cwd = None
            else:
                cmd = [sys.executable, "-m", "linuxboard.cli", "gui", "--page", "update"]
                cwd = "/"
            subprocess.Popen(cmd, env=env, cwd=cwd, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception:
            pass
        try:
            self.close()
        except Exception:
            pass
        try:
            self.get_application().quit()
        except Exception:
            pass
        return False

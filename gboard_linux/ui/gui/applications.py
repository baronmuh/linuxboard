from __future__ import annotations

from .common import *  # noqa: F401,F403


class ApplicationsPages:
    def _page_applications(self):
        page = self._make_page("applications")
        page.set_description("Decide where the assistant may help. Password and PIN fields are always protected and are never learned from, regardless of this list.")

        g = self._group("Assistance rule")
        g.add(self._combo("Where to assist", "Listed applications are excluded, or, in whitelist mode, are the only ones assisted",
                          "exclusions.mode", [("Everywhere except listed applications", "blacklist"),
                                              ("Only in listed applications", "whitelist")]))
        g.add(self._sw("Exclude terminal fields", "IBus can mark a field as a terminal; assistance stays off there", "exclusions.exclude_terminals"))
        g.add(self._sw("Disable in system interfaces",
                       "Launchers, panels, menus, system settings, desktop search and lock/login screens are detected automatically",
                       "exclusions.native_interfaces"))
        page.add(g)

        g = self._group("Applications", "Match by application ID (for example org.gnome.Nautilus) or window class (for example code). Terminals and code editors are listed by default.")
        self.app_add = Adw.EntryRow()
        self.app_add.set_title("Add an excluded or allowed application…")
        self.app_add.set_show_apply_button(False)
        ab = Gtk.Button.new_from_icon_name("list-add-symbolic")
        ab.set_tooltip_text("Add application")
        ab.add_css_class("flat")
        ab.set_valign(Gtk.Align.CENTER)
        ab.connect("clicked", lambda *a: self._app_add_item())
        self.app_add.connect("entry-activated", lambda *a: self._app_add_item())
        self.app_add.add_suffix(ab)
        g.add(self.app_add)
        self.app_list = self._boxed_list()
        g.add(self.app_list)
        page.add(g)

        g = self._group("System interface exceptions",
                        "Allow suggestions in an otherwise excluded non-sensitive system interface (for example a desktop search field). Lock and login screens stay protected. Match by application ID or window class.")
        self.native_add = Adw.EntryRow()
        self.native_add.set_title("Allow in this system interface…")
        self.native_add.set_show_apply_button(False)
        nb = Gtk.Button.new_from_icon_name("list-add-symbolic")
        nb.set_tooltip_text("Add exception")
        nb.add_css_class("flat")
        nb.set_valign(Gtk.Align.CENTER)
        nb.connect("clicked", lambda *a: self._native_add_item())
        self.native_add.connect("entry-activated", lambda *a: self._native_add_item())
        self.native_add.add_suffix(nb)
        g.add(self.native_add)
        self.native_list = self._boxed_list()
        g.add(self.native_list)
        page.add(g)
        self._refresh_app_list()


    def _refresh_app_list(self):
        self._clear_list(self.app_list)
        apps = list(self.settings["exclusions"].get("apps", []))
        if not apps:
            self.app_list.append(self._empty_row("No applications listed."))
        for a in apps:
            self.app_list.append(self._simple_item_row(a, "", "Remove",
                                                       lambda _b, app=a: self._app_remove(app)))
        mode = self.settings["exclusions"].get("mode", "blacklist")
        self.app_add.set_title("Add an application ID or window class…" if mode == "blacklist"
                               else "Add an application to allow…")
        if hasattr(self, "native_list"):
            self._refresh_native_list()


    def _app_add_item(self):
        val = self.app_add.get_text().strip()
        if not val:
            return
        cur = list(self.settings["exclusions"].get("apps", []))
        if any(a.lower() == val.lower() for a in cur):
            self.toast("That application is already listed")
            return
        cur.append(val)
        self._set_value("exclusions.apps", cur)
        self.app_add.set_text("")
        self._refresh_app_list()


    def _app_remove(self, app):
        cur = [a for a in self.settings["exclusions"].get("apps", []) if a != app]
        self._set_value("exclusions.apps", cur)
        self._refresh_app_list()



    def _refresh_native_list(self):
        self._clear_list(self.native_list)
        overrides = list(self.settings["exclusions"].get("native_overrides", []))
        if not overrides:
            self.native_list.append(self._empty_row("No system-interface exceptions."))
        for app in overrides:
            self.native_list.append(self._simple_item_row(app, "", "Remove",
                                                          lambda _b, a=app: self._native_remove(a)))


    def _native_add_item(self):
        val = self.native_add.get_text().strip()
        if not val:
            return
        cur = list(self.settings["exclusions"].get("native_overrides", []))
        if any(a.lower() == val.lower() for a in cur):
            self.toast("That system interface is already listed")
            return
        cur.append(val)
        self._set_value("exclusions.native_overrides", cur)
        self.native_add.set_text("")
        self._refresh_native_list()


    def _native_remove(self, app):
        cur = [a for a in self.settings["exclusions"].get("native_overrides", []) if a != app]
        self._set_value("exclusions.native_overrides", cur)
        self._refresh_native_list()

from __future__ import annotations

from .common import *  # noqa: F401,F403


class AppearancePages:
    def _page_appearance(self):
        page = self._make_page("appearance")
        page.set_description("How the floating suggestion panel looks and where it appears. The preview below updates with your choices.")

        g = self._group("Preview")
        self.preview_holder = Gtk.Box()
        self.preview_holder.set_halign(Gtk.Align.START)
        self.preview_holder.set_margin_top(4)
        self.preview_holder.set_margin_bottom(4)
        g.add(self.preview_holder)
        page.add(g)

        g = self._group("Suggestion panel")
        g.add(self._combo("Placement", "Where the panel sits relative to the text cursor",
                          "panel.position", [("Above the cursor", "above"), ("Below the cursor", "below")]))
        g.add(self._combo("Size", "Text and padding of the suggestion panel",
                          "panel.size", [("Compact", "compact"), ("Normal", "normal"), ("Large", "large")]))
        g.add(self._combo("Inline completion style", "How the uncommitted suffix is shown in the application",
                          "panel.suffix_style", [("Underline", "underline"), ("Double underline", "double"),
                                                 ("Low underline", "low"), ("Grey text", "color")],
                          on_change=self._on_suffix_style_changed))

        self.color_row = Adw.ActionRow()
        self.color_row.set_title("Suffix colour")
        self.color_row.set_subtitle("Used when the inline completion style is Grey text")
        self.color_btn = Gtk.ColorDialogButton()
        self.color_btn.set_dialog(Gtk.ColorDialog())
        rgba = self._hex_to_rgba(str(self.settings["panel"].get("suffix_color", "#7a7a7a")))
        self.color_btn.set_rgba(rgba)
        self.color_btn.set_valign(Gtk.Align.CENTER)
        self.color_btn.connect("notify::rgba", self._on_color_changed)
        self.color_row.add_suffix(self.color_btn)
        g.add(self.color_row)
        self._on_suffix_style_changed(self.settings["panel"].get("suffix_style", "underline"))
        g.add(self._sw("Show next-word predictions after Space",
                      "Keep the panel open with predictions after a word or space", "panel.show_predictions_after_space"))
        page.add(g)


    @staticmethod
    def _hex_to_rgba(hexstr: str):
        try:
            h = str(hexstr).lstrip("#")
            if len(h) != 6:
                raise ValueError
            rgba = Gdk.RGBA()
            if not rgba.parse("#" + h):
                raise ValueError
            return rgba
        except Exception:
            rgba = Gdk.RGBA()
            rgba.parse("#7a7a7a")
            return rgba


    def _on_suffix_style_changed(self, val):
        try:
            active = val == "color"
            self.color_row.set_sensitive(active)
            self.color_btn.set_sensitive(active)
        except Exception:
            pass


    def _on_color_changed(self, btn, ps):
        if self._loading:
            return
        rgba = btn.get_rgba()
        hexstr = "#%02x%02x%02x" % (round(rgba.red * 255), round(rgba.green * 255), round(rgba.blue * 255))
        if hexstr != self.settings["panel"].get("suffix_color"):
            self._apply(lambda s: s["panel"].__setitem__("suffix_color", hexstr))
            self._update_preview()


    def _update_preview(self):
        if not hasattr(self, "preview_holder"):
            return
        try:
            panel = self.settings["panel"]
            size = panel.get("size", "normal")
            style = panel.get("suffix_style", "underline")
            color = str(panel.get("suffix_color", "#7a7a7a"))
            above = panel.get("position", "above") == "above"
            child = self.preview_holder.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                self.preview_holder.remove(child)
                child = nxt

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.add_css_class("preview-card")
            card.set_size_request(520, -1)

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            cap = Gtk.Label(label="Typed text with inline completion")
            cap.add_css_class("preview-caption")
            cap.add_css_class("dim-label")
            cap.set_halign(Gtk.Align.START)
            row.append(cap)
            card.append(row)

            entry = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            entry.add_css_class("preview-entry")
            typed = Gtk.Label(label="dev")
            typed.add_css_class("preview-preedit")
            suffix = Gtk.Label(label="elopment")
            suffix.add_css_class("preview-preedit")
            attrs = Pango.AttrList()
            if style == "double":
                attrs.insert(Pango.attr_underline_new(Pango.Underline.DOUBLE))
            elif style == "low":
                attrs.insert(Pango.attr_underline_new(Pango.Underline.LOW))
            elif style == "color":
                rgba = self._hex_to_rgba(color)
                attrs.insert(Pango.attr_foreground_new(int(rgba.red * 65535), int(rgba.green * 65535),
                                                       int(rgba.blue * 65535)))
            else:
                attrs.insert(Pango.attr_underline_new(Pango.Underline.SINGLE))
            suffix.set_attributes(attrs)
            entry.append(typed)
            entry.append(suffix)
            cursor = Gtk.Label(label="▏")
            cursor.add_css_class("preview-caption")
            cursor.add_css_class("dim-label")
            entry.append(cursor)
            card.append(entry)

            bar_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            bar_caption = Gtk.Label(label="Suggested panel — " + ("above the cursor" if above else "below the cursor"))
            bar_caption.add_css_class("preview-caption")
            bar_caption.add_css_class("dim-label")
            bar_caption.set_halign(Gtk.Align.START)
            bar_wrap.append(bar_caption)

            bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
            bar.add_css_class("preview-bar")
            bar.set_halign(Gtk.Align.START)
            for i, w in enumerate(["development", "devil", "device", "developed", "develop"]):
                chip = Gtk.Label(label=w)
                chip.add_css_class("preview-chip")
                chip.add_css_class({"compact": "small", "normal": "medium", "large": "large"}.get(size, "medium"))
                if i == 0:
                    chip.add_css_class("selected")
                bar.append(chip)
            bar_wrap.append(bar)
            card.append(bar_wrap)
            self.preview_holder.append(card)
        except Exception:
            pass


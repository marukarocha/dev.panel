"""Aplicação GTK4 / libadwaita."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, Gtk

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_ID = os.environ.get("DEVPANEL_APP_ID") or "io.github.vertica.DevPanel"

from .window import DevPanelWindow


class DevPanelApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )

    def do_startup(self):
        Adw.Application.do_startup(self)

        display = Gdk.Display.get_default()
        if display is not None:
            theme = Gtk.IconTheme.get_for_display(display)
            icons = os.path.join(BASE_DIR, "icons")
            if os.path.isdir(icons):
                theme.add_search_path(icons)

            provider = Gtk.CssProvider()
            provider.load_from_path(os.path.join(BASE_DIR, "ui", "style.css"))
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        self.set_accels_for_action("win.new", ["<Control>n"])
        self.set_accels_for_action("win.quit", ["<Control>q"])
        self.set_accels_for_action("win.detect", ["<Control>d"])

    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            window = DevPanelWindow(self)
            window.set_icon_name("vertica-devpanel")
        window.present()


def main(argv=None):
    app = DevPanelApp()
    return app.run(argv if argv is not None else [])

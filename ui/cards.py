"""Cartão de um serviço na lista principal."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from core import npm
from core.runner import (
    FAILED,
    PAUSED,
    RUNNING,
    STARTING,
    STOPPED,
    STOPPING,
)

STATUS_LABEL = {
    STOPPED: "Parado",
    STARTING: "Iniciando",
    RUNNING: "No ar",
    PAUSED: "Pausado",
    STOPPING: "Parando",
    FAILED: "Falhou",
}

STATUS_CLASS = {
    STOPPED: "dot-off",
    STARTING: "dot-starting",
    RUNNING: "dot-running",
    PAUSED: "dot-paused",
    STOPPING: "dot-off",
    FAILED: "dot-failed",
}

PILL_CLASS = {
    STOPPED: "pill-off",
    STARTING: "pill-starting",
    RUNNING: "pill-on",
    PAUSED: "pill-paused",
    STOPPING: "pill-off",
    FAILED: "pill-failed",
}


def icon_button(icon_name: str, tooltip: str, callback, extra_classes=None) -> Gtk.Button:
    button = Gtk.Button(
        icon_name=icon_name,
        css_classes=["flat", "icon-button", *(extra_classes or [])],
        valign=Gtk.Align.CENTER,
    )
    button.set_tooltip_text(tooltip)
    button.connect("clicked", lambda *_: callback())
    return button


def human_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


class ServiceCard(Gtk.Box):
    """Cartão com status, ações e console de saída de um serviço."""

    def __init__(self, window, service, runner):
        super().__init__(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=0,
            css_classes=["card"],
        )
        self.window_ref = window
        self.service = service
        self.runner = runner
        self._build()

    # ---------------------------------------------------------------- construção
    def _build(self) -> None:
        header = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=12,
            margin_top=12,
            margin_bottom=12,
            margin_start=16,
            margin_end=12,
        )

        self.dot = Gtk.Label(
            label="●", css_classes=["status-dot", "dot-off"], valign=Gtk.Align.CENTER
        )

        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True
        )
        self.name_label = Gtk.Label(
            xalign=0,
            ellipsize=Pango.EllipsizeMode.END,
            css_classes=["service-name"],
        )
        self.sub_label = Gtk.Label(
            xalign=0,
            ellipsize=Pango.EllipsizeMode.MIDDLE,
            css_classes=["service-sub"],
        )
        texts.append(self.name_label)
        texts.append(self.sub_label)

        self.pill = Gtk.Label(
            css_classes=["pill", "pill-off"], valign=Gtk.Align.CENTER
        )
        self.pill.set_label(STATUS_LABEL[STOPPED])

        actions = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=2,
            valign=Gtk.Align.CENTER,
        )

        service_id = self.service.id
        self.open_btn = icon_button(
            "web-browser-symbolic",
            "Abrir no navegador",
            lambda: self.window_ref.open_url(service_id),
        )
        self.pause_btn = icon_button(
            "media-playback-pause-symbolic",
            "Pausar",
            lambda: self._toggle_pause(),
        )
        self.restart_btn = icon_button(
            "view-refresh-symbolic",
            "Reiniciar",
            lambda: self.window_ref.restart_service(service_id),
        )
        self.logs_btn = Gtk.ToggleButton(
            icon_name="utilities-terminal-symbolic",
            css_classes=["flat", "icon-button"],
            valign=Gtk.Align.CENTER,
        )
        self.logs_btn.set_tooltip_text("Mostrar saída")
        self.logs_btn.connect("toggled", self._on_logs_toggled)

        self.run_btn = icon_button(
            "media-playback-start-symbolic",
            "Iniciar",
            lambda: self._toggle_run(),
            ["suggested-action"],
        )

        self.menu_btn = self._build_menu()

        for widget in (
            self.open_btn,
            self.run_btn,
            self.pause_btn,
            self.restart_btn,
            self.logs_btn,
            self.menu_btn,
        ):
            actions.append(widget)

        header.append(self.dot)
        header.append(texts)
        header.append(self.pill)
        header.append(actions)
        self.append(header)

        self.log_revealer = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
            transition_duration=180,
        )
        self.log_revealer.set_child(self._build_console())
        self.append(self.log_revealer)

        initial = self.runner.log_text()
        if initial:
            self._buffer_set(initial)
        self.refresh()

    def _build_console(self) -> Gtk.Widget:
        frame = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=0,
            css_classes=["console-frame"],
            margin_start=12,
            margin_end=12,
            margin_bottom=12,
        )

        head = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
            margin_top=6,
            margin_bottom=2,
            margin_start=12,
            margin_end=6,
        )
        label = Gtk.Label(
            label="Saída",
            xalign=0,
            hexpand=True,
            css_classes=["tiny", "console-head"],
        )
        copy_btn = icon_button(
            "edit-copy-symbolic",
            "Copiar saída",
            self._copy_log,
            ["small"],
        )
        clear_btn = icon_button(
            "user-trash-symbolic",
            "Limpar saída",
            self._clear_log,
            ["small"],
        )
        clear_btn.add_css_class("flat")
        head.append(label)
        head.append(copy_btn)
        head.append(clear_btn)

        self.scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
            propagate_natural_height=False,
        )
        self.scroller.set_size_request(-1, 210)

        self.textview = Gtk.TextView(
            editable=False,
            cursor_visible=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            css_classes=["console"],
            left_margin=4,
            right_margin=4,
            top_margin=2,
            bottom_margin=6,
        )
        self.scroller.set_child(self.textview)

        frame.append(head)
        frame.append(self.scroller)
        return frame

    def _build_menu(self) -> Gtk.MenuButton:
        service_id = self.service.id
        menu = Gio.Menu()

        open_item = Gio.MenuItem.new("Abrir no navegador", None)
        open_item.set_action_and_target_value(
            "win.open-url", GLib.Variant("s", service_id)
        )
        folder_item = Gio.MenuItem.new("Abrir pasta do projeto", None)
        folder_item.set_action_and_target_value(
            "win.open-folder", GLib.Variant("s", service_id)
        )
        copy_item = Gio.MenuItem.new("Copiar comando", None)
        copy_item.set_action_and_target_value(
            "win.copy-command", GLib.Variant("s", service_id)
        )
        edit_item = Gio.MenuItem.new("Editar serviço…", None)
        edit_item.set_action_and_target_value(
            "win.edit", GLib.Variant("s", service_id)
        )
        remove_item = Gio.MenuItem.new("Remover do painel", None)
        remove_item.set_action_and_target_value(
            "win.remove", GLib.Variant("s", service_id)
        )

        first = Gio.Menu()
        first.append_item(open_item)
        first.append_item(folder_item)
        first.append_item(copy_item)

        second = Gio.Menu()
        second.append_item(edit_item)
        second.append_item(remove_item)

        menu.append_section(None, first)
        menu.append_section(None, second)

        button = Gtk.MenuButton(
            icon_name="view-more-symbolic",
            menu_model=menu,
            css_classes=["flat", "icon-button"],
            valign=Gtk.Align.CENTER,
        )
        button.set_tooltip_text("Mais ações")
        return button

    # ----------------------------------------------------------------- ações
    def _toggle_run(self) -> None:
        if self.runner.status in (STOPPED, FAILED):
            self.window_ref.start_service(self.service.id)
        else:
            self.window_ref.stop_service(self.service.id)

    def _toggle_pause(self) -> None:
        if self.runner.status == PAUSED:
            self.runner.resume()
        elif self.runner.status in (STARTING, RUNNING):
            self.runner.pause()

    def _on_logs_toggled(self, button: Gtk.ToggleButton) -> None:
        shown = button.get_active()
        self.log_revealer.set_reveal_child(shown)
        button.set_tooltip_text("Ocultar saída" if shown else "Mostrar saída")
        if shown:
            GLib.idle_add(self._scroll_bottom)

    def _scroll_bottom(self):
        adjustment = self.scroller.get_vadjustment()
        adjustment.set_value(max(0.0, adjustment.get_upper() - adjustment.get_page_size()))
        return False

    def _buffer_set(self, text: str) -> None:
        buffer = self.textview.get_buffer()
        buffer.set_text(text)
        self._scroll_bottom()

    def _copy_log(self) -> None:
        clipboard = Gdk.Display.get_default().get_clipboard()
        clipboard.set(self.runner.log_text())
        self.window_ref.toast("Saída copiada.")

    def _clear_log(self) -> None:
        self.textview.get_buffer().set_text("")

    # ---------------------------------------------------------------- atualização
    def append_log(self, line: str) -> None:
        buffer = self.textview.get_buffer()
        if buffer.get_char_count() > 250_000:
            buffer.delete(buffer.get_start_iter(), buffer.get_iter_at_offset(30_000))
        buffer.insert(buffer.get_end_iter(), line + "\n")
        if self.log_revealer.get_reveal_child():
            self._scroll_bottom()

    def refresh(self) -> None:
        runner = self.runner
        status = runner.status

        for css_class in set(PILL_CLASS.values()):
            self.pill.remove_css_class(css_class)
        for css_class in set(STATUS_CLASS.values()):
            self.dot.remove_css_class(css_class)
        self.pill.add_css_class(PILL_CLASS.get(status, "pill-off"))
        self.dot.add_css_class(STATUS_CLASS.get(status, "dot-off"))
        self.pill.set_label(STATUS_LABEL.get(status, status))

        self.name_label.set_label(self.service.name or os.path.basename(self.service.path))
        self.sub_label.set_label(self._subtitle(status))
        tooltip = self.service.path
        if runner.url:
            tooltip = f"{tooltip}\n{runner.url}"
        self.sub_label.set_tooltip_text(tooltip)

        if status in (STOPPED, FAILED):
            self.run_btn.set_icon_name("media-playback-start-symbolic")
            self.run_btn.set_tooltip_text("Iniciar")
            self.run_btn.add_css_class("suggested-action")
        else:
            self.run_btn.set_icon_name("media-playback-stop-symbolic")
            self.run_btn.set_tooltip_text("Parar")
            self.run_btn.remove_css_class("suggested-action")

        paused = status == PAUSED
        live = status in (STARTING, RUNNING, PAUSED)
        self.pause_btn.set_icon_name(
            "media-playback-start-symbolic" if paused else "media-playback-pause-symbolic"
        )
        self.pause_btn.set_tooltip_text("Retomar" if paused else "Pausar")
        self.pause_btn.set_sensitive(live)

        self.restart_btn.set_sensitive(live)
        self.open_btn.set_sensitive(bool(runner.url) and live)
        self.open_btn.set_visible(bool(runner.url) and live)
        self.pause_btn.set_visible(live)
        self.restart_btn.set_visible(live)
        self.run_btn.set_sensitive(status != STOPPING)
        self.menu_btn.set_sensitive(True)

    def _subtitle(self, status: str) -> str:
        path = self.service.path
        folder = os.path.basename(path.rstrip("/")) or path
        if (self.service.kind or "npm") == "command":
            parts = (self.service.command or "").split()
            if parts and "/" in parts[0]:
                parts[0] = os.path.basename(parts[0])
            command = " ".join(parts)
            if len(command) > 40:
                command = command[:37] + "…"
            bits = [folder, command or "comando"]
        else:
            manager = npm.detect_manager(path) if os.path.isdir(path) else "npm"
            bits = [folder, f"{manager} run {self.service.script}"]

        runner = self.runner
        if runner.url and status in (RUNNING, PAUSED):
            bits.append(short_url(runner.url))
        elif self.service.port:
            bits.append(f"porta {self.service.port}")

        if status in (RUNNING, PAUSED) and runner.started_at:
            bits.append(f"há {human_duration(GLib.get_real_time() / 1_000_000 - runner.started_at)}")
        if runner.external and status in (RUNNING, PAUSED):
            bits.append("em segundo plano")
        if status == FAILED and runner.exit_code is not None:
            bits.append(f"código {runner.exit_code}")
        return "  ·  ".join(bits)

    def update_service(self, service) -> None:
        self.service = service
        self.refresh()


def short_url(url: str) -> str:
    """Mostra só host:porta na linha de apoio; a URL completa fica no tooltip."""
    try:
        parts = urlsplit(url)
        return parts.netloc or url
    except ValueError:
        return url

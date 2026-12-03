"""Janela principal do DevPanel."""

from __future__ import annotations

import os
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from core import npm
from core.runner import (
    ACTIVE,
    FAILED,
    PAUSED,
    RUNNING,
    STARTING,
    STOPPED,
    STOPPING,
    ServiceRunner,
)
from core.procs import find_running_for_services
from core.state import (
    clear_running,
    load_running,
    pid_alive,
    read_cmdline,
    save_running,
)
from core.store import Service, Store
from core.vault import Vault

from .cards import ServiceCard
from .dialogs import DetectDialog, ServiceEditor


class DevPanelWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.set_title("DevPanel")
        self.set_default_size(1000, 700)
        self.set_size_request(620, 480)
        self.add_css_class("devpanel")

        self.store = Store()
        self.store.load()
        self.vault = Vault()
        self.runners: dict[str, ServiceRunner] = {}
        self.cards: dict[str, ServiceCard] = {}
        self._closing = False

        self._build_ui()
        self._add_actions()

        for service in self.store.services:
            self._create_card(service)
        self._restore_running()
        self._recover_running(quiet=True)
        self._refresh_summary()

        GLib.timeout_add_seconds(10, self._tick)
        self.connect("close-request", self._on_close_request)

    # ------------------------------------------------------------------- IU
    def _build_ui(self) -> None:
        header = Adw.HeaderBar()

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title = Gtk.Label(label="DevPanel", xalign=0, css_classes=["brand-title"])
        self.subtitle_label = Gtk.Label(
            label="Carregando…", xalign=0, css_classes=["brand-sub"]
        )
        title_box.append(title)
        title_box.append(self.subtitle_label)
        header.set_title_widget(title_box)

        new_button = Gtk.Button(css_classes=["suggested-action"])
        new_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        new_content.append(Gtk.Image.new_from_icon_name("list-add-symbolic"))
        new_content.append(Gtk.Label(label="Novo serviço"))
        new_button.set_child(new_content)
        new_button.connect("clicked", lambda *_: self._open_new_dialog())
        new_button.set_tooltip_text("Adicionar ou criar um serviço npm (Ctrl+N)")

        menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic", css_classes=["flat"]
        )
        menu_button.set_menu_model(self._build_window_menu())
        menu_button.set_tooltip_text("Menu")

        header.pack_end(new_button)
        header.pack_end(menu_button)

        self.toast_overlay = Adw.ToastOverlay()

        scrolled = Gtk.ScrolledWindow(
            vexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        clamp = Adw.Clamp(maximum_size=960, tightening_threshold=780)
        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=18,
            margin_top=22,
            margin_bottom=40,
            margin_start=20,
            margin_end=20,
        )
        clamp.set_child(content)
        scrolled.set_child(clamp)

        # Cabeçalho da página
        head_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        head_text = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True
        )
        
        title_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head_title = Gtk.Label(label="Serviços", xalign=0, css_classes=["page-title"])
        self.count_badge = Gtk.Label(
            label="0", css_classes=["badge-count"], valign=Gtk.Align.CENTER
        )
        title_line.append(head_title)
        title_line.append(self.count_badge)
        
        head_sub = Gtk.Label(
            label="Inicie, pause e acompanhe os servidores npm dos seus projetos.",
            xalign=0,
            css_classes=["muted"],
            wrap=True,
        )
        head_text.append(title_line)
        head_text.append(head_sub)

        detect_button = Gtk.Button(css_classes=["flat"], valign=Gtk.Align.CENTER)
        detect_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        detect_content.append(Gtk.Image.new_from_icon_name("system-search-symbolic"))
        detect_content.append(Gtk.Label(label="Detectar"))
        detect_button.set_child(detect_content)

        head_row.append(head_text)
        head_row.append(detect_button)

        # Cartões de resumo
        self.stats_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True
        )
        self.stat_on = self._make_stat("No ar", "stat-on")
        self.stat_paused = self._make_stat("Pausados", "stat-paused")
        self.stat_off = self._make_stat("Parados", "stat-off")
        for card in (self.stat_on["box"], self.stat_paused["box"], self.stat_off["box"]):
            self.stats_box.append(card)

        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        self.empty_box = self._build_empty_state()

        content.append(head_row)
        content.append(self.stats_box)
        content.append(self.list_box)
        content.append(self.empty_box)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(scrolled)
        self.toast_overlay.set_child(toolbar)
        self.set_content(self.toast_overlay)

    def _make_stat(self, label: str, css_class: str) -> dict:
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            css_classes=["stat-card"],
            hexpand=True,
        )
        value = Gtk.Label(
            label="0", xalign=0, css_classes=["stat-value", css_class]
        )
        caption = Gtk.Label(label=label, xalign=0, css_classes=["stat-label"])
        box.append(value)
        box.append(caption)
        return {"box": box, "value": value, "caption": caption}

    def _build_empty_state(self) -> Gtk.Widget:
        page = Adw.StatusPage(
            icon_name="utilities-terminal-symbolic",
            title="Nenhum serviço ainda",
            description=(
                "Adicione um projeto npm que já existe — ou crie um servidor Node do zero. "
                "Depois é só iniciar, pausar, reiniciar e acompanhar a saída por aqui."
            ),
            vexpand=True,
        )
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        add = Gtk.Button(label="Adicionar serviço", css_classes=["suggested-action"])
        add.connect("clicked", lambda *_: self._open_new_dialog())
        detect = Gtk.Button(label="Detectar projetos", css_classes=["flat"])
        detect.connect("clicked", lambda *_: self._open_detect_dialog())
        buttons.set_halign(Gtk.Align.CENTER)
        buttons.append(add)
        buttons.append(detect)
        page.set_child(buttons)
        page.set_visible(False)
        return page

    def _build_window_menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        menu.append("Novo serviço", "win.new")
        menu.append("Adicionar detectados…", "win.detect")

        running = Gio.Menu()
        running.append("Iniciar todos", "win.start-all")
        running.append("Parar todos", "win.stop-all")
        running.append("Recuperar serviços em execução", "win.recover")
        menu.append_section(None, running)

        other = Gio.Menu()
        other.append("Sobre o DevPanel", "win.about")
        other.append("Sair", "win.quit")
        menu.append_section(None, other)
        return menu

    # --------------------------------------------------------------- ações
    def _add_actions(self) -> None:
        definitions = [
            ("new", None, lambda *_: self._open_new_dialog()),
            ("detect", None, lambda *_: self._open_detect_dialog()),
            ("start-all", None, self._on_start_all),
            ("recover", None, self._on_recover),
            ("stop-all", None, self._on_stop_all),
            ("about", None, self._on_about),
            ("quit", None, lambda *_: self.close()),
            ("open-url", "s", self._on_open_url),
            ("open-folder", "s", self._on_open_folder),
            ("copy-command", "s", self._on_copy_command),
            ("edit", "s", self._on_edit),
            ("remove", "s", self._on_remove),
        ]
        for name, param_type, callback in definitions:
            action = Gio.SimpleAction.new(
                name, GLib.VariantType.new(param_type) if param_type else None
            )
            action.connect("activate", callback)
            self.add_action(action)

    # ------------------------------------------------------------ serviços
    def _create_card(self, service: Service) -> None:
        runner = self.runners.get(service.id)
        if runner is None:
            runner = ServiceRunner(
                service,
                lambda kind, payload, sid=service.id: GLib.idle_add(
                    self._on_runner_event, sid, kind, payload
                ),
            )
            self.runners[service.id] = runner
        else:
            runner.service = service

        card = ServiceCard(self, service, runner)
        self.cards[service.id] = card
        self.list_box.append(card)

    def _on_runner_event(self, service_id: str, kind: str, payload) -> bool:
        if self._closing:
            return False
        card = self.cards.get(service_id)
        if card is None:
            return False
        if kind == "log":
            card.append_log(payload)
        else:
            card.refresh()
            if kind in ("status", "exit", "url"):
                self._refresh_summary()
        return False

    def _refresh_summary(self) -> None:
        total = len(self.cards)
        on = paused = off = 0
        for runner in self.runners.values():
            if runner.status in (STARTING, RUNNING):
                on += 1
            elif runner.status == PAUSED:
                paused += 1
            else:
                off += 1

        for stat, count in (
            (self.stat_on, on),
            (self.stat_paused, paused),
            (self.stat_off, off),
        ):
            stat["value"].set_label(str(count))
            stat["value"].set_sensitive(count > 0)
        self.count_badge.set_label(str(total))
        self.count_badge.set_visible(total > 0)

        if total == 0:
            self.subtitle_label.set_label("Nenhum serviço")
        else:
            plural = "s" if total != 1 else ""
            running_text = f"{on} no ar" if on else "nenhum no ar"
            self.subtitle_label.set_label(f"{total} serviço{plural} · {running_text}")

        self.stats_box.set_visible(total > 0)
        self.list_box.set_visible(total > 0)
        self.empty_box.set_visible(total == 0)

    def _tick(self) -> bool:
        if self._closing:
            return False
        for card in self.cards.values():
            card.refresh()
        return True

    # ------------------------------------------------------------- operações
    def start_service(self, service_id: str) -> str | None:
        runner = self.runners.get(service_id)
        if runner is None:
            return "Serviço não encontrado."
        service = runner.service
        if service.port and npm.port_in_use(service.port):
            self.toast(f"A porta {service.port} já está em uso — iniciando mesmo assim.")
        error = runner.start()
        if error:
            self.toast(error)
        return error

    def stop_service(self, service_id: str) -> None:
        runner = self.runners.get(service_id)
        if runner is not None:
            runner.stop()

    def restart_service(self, service_id: str) -> None:
        runner = self.runners.get(service_id)
        if runner is None:
            return
        if runner.status in (STOPPED, FAILED):
            self.start_service(service_id)
            return
        self.toast(f"Reiniciando “{runner.service.name}”…")

        def work():
            error = runner.restart()
            if error:
                GLib.idle_add(self.toast, error)

        threading.Thread(target=work, daemon=True).start()

    def open_url(self, service_id: str) -> None:
        runner = self.runners.get(service_id)
        url = runner.url if runner else None
        if not url:
            self.toast("O serviço ainda não informou uma URL.")
            return
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except GLib.Error as exc:
            self.toast(f"Não foi possível abrir o navegador: {exc.message}")

    def toast(self, message: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _on_start_all(self, *_):
        started = 0
        for service_id, runner in list(self.runners.items()):
            if runner.status in (STOPPED, FAILED):
                if self.start_service(service_id) is None:
                    started += 1
        if started:
            self.toast(f"{started} serviço(s) iniciado(s).")

    def _on_recover(self, *_):
        count = self._recover_running(quiet=False)
        if not count and not self._any_running():
            self.toast("Nenhum serviço em execução encontrado.")

    def _any_running(self) -> bool:
        return any(r.status in (STARTING, RUNNING, PAUSED) for r in self.runners.values())

    def _recover_running(self, quiet: bool = True) -> int:
        active_ids = {
            sid
            for sid, runner in self.runners.items()
            if runner.status in (STARTING, RUNNING, PAUSED, STOPPING)
        }
        candidates = [
            service for service in self.store.services if service.id not in active_ids
        ]
        recovered = 0
        for found in find_running_for_services(candidates):
            runner = self.runners.get(found["service_id"])
            if runner is None:
                continue
            if runner.adopt(
                found["pid"],
                found.get("pgid"),
                found.get("url"),
                found.get("started_at"),
            ):
                recovered += 1
        if recovered:
            if not quiet:
                self.toast(f"{recovered} serviço(s) reconectado(s).")
            else:
                self.toast(f"{recovered} serviço(s) já estavam rodando e foram reconectados.")
            self._refresh_summary()
        return recovered

    def _on_stop_all(self, *_):
        active = [r for r in self.runners.values() if r.status in ACTIVE]
        for runner in active:
            runner.stop()
        if active:
            self.toast(f"Parando {len(active)} serviço(s)…")
        else:
            self.toast("Nenhum serviço em execução.")

    # ------------------------------------------------------------- diálogos
    def _open_new_dialog(self) -> None:
        editor = ServiceEditor(self, self._create_service)
        editor.present(self)

    def _create_service(self, service: Service, notes: str | None = None) -> None:
        if self.store.find_by_path(service.path):
            self.toast("Esse projeto já está no painel.")
            return
        self.store.add(service)
        self._create_card(service)
        if notes is not None:
            self._store_notes(service.id, notes)
        self._refresh_summary()
        self.toast(f"“{service.name}” adicionado ao painel.")

    def _on_edit(self, action, parameter) -> None:
        service_id = parameter.get_string()
        runner = self.runners.get(service_id)
        service = self.store.get(service_id)
        if service is None:
            return
        if runner and runner.status in ACTIVE:
            self.toast("Pare o serviço antes de editar.")
            return
        editor = ServiceEditor(self, self._update_service, service=service)
        editor.present(self)

    def _update_service(self, service: Service, notes: str | None = None) -> None:
        other = self.store.find_by_path(service.path)
        if other is not None and other.id != service.id:
            self.toast("Já existe um serviço para essa pasta.")
            return
        self.store.update(service)
        if notes is not None:
            self._store_notes(service.id, notes)
        runner = self.runners.get(service.id)
        if runner is not None:
            runner.service = service
        card = self.cards.get(service.id)
        if card is not None:
            card.update_service(service)
        self._refresh_summary()
        self.toast("Serviço atualizado.")

    def _on_remove(self, action, parameter) -> None:
        service_id = parameter.get_string()
        service = self.store.get(service_id)
        if service is None:
            return
        alert = Adw.AlertDialog(
            heading=f"Remover “{service.name}”?",
            body="O serviço será parado e removido do painel. A pasta do projeto não é apagada.",
        )
        alert.add_response("cancel", "Cancelar")
        alert.add_response("remove", "Remover")
        alert.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        alert.set_default_response("cancel")
        alert.set_close_response("cancel")
        alert.connect(
            "response",
            lambda dialog, response: self._remove_service(service_id)
            if response == "remove"
            else None,
        )
        alert.present(self)

    def _remove_service(self, service_id: str) -> None:
        runner = self.runners.pop(service_id, None)
        if runner is not None:
            runner.shutdown()
        card = self.cards.pop(service_id, None)
        if card is not None:
            self.list_box.remove(card)
        self.vault.forget(service_id)
        self.store.remove(service_id)
        self._refresh_summary()
        self.toast("Serviço removido do painel.")

    def _open_detect_dialog(self) -> None:
        existing = [service.path for service in self.store.services]
        dialog = DetectDialog(self, existing, self._add_detected)
        dialog.present(self)

    def _add_detected(self, services: list[Service]) -> None:
        added = 0
        for service in services:
            if self.store.find_by_path(service.path):
                continue
            self.store.add(service)
            self._create_card(service)
            added += 1
        self._refresh_summary()
        if added:
            self.toast(f"{added} projeto(s) adicionado(s).")

    def _on_open_url(self, action, parameter) -> None:
        self.open_url(parameter.get_string())

    def _on_open_folder(self, action, parameter) -> None:
        service = self.store.get(parameter.get_string())
        if service is None:
            return
        uri = Gio.File.new_for_path(service.path).get_uri()
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as exc:
            self.toast(f"Não foi possível abrir a pasta: {exc.message}")

    def _on_copy_command(self, action, parameter) -> None:
        service = self.store.get(parameter.get_string())
        if service is None:
            return
        if (service.kind or "npm") == "command":
            command = f"cd {shell_quote(service.path)} && {service.command}"
        else:
            manager = npm.detect_manager(service.path) if os.path.isdir(service.path) else "npm"
            command = f"cd {shell_quote(service.path)} && {manager} run {service.script}"
            if service.args:
                command += f" -- {service.args}"
        Gdk.Display.get_default().get_clipboard().set(command)
        self.toast("Comando copiado.")

    # ------------------------------------------------- segundo plano / cofre
    def _store_notes(self, service_id: str, notes: str) -> None:
        try:
            self.vault.set_notes(service_id, notes)
        except RuntimeError:
            self.toast("Desbloqueie as notas antes de salvar credenciais.")

    def _restore_running(self) -> None:
        entries = load_running()
        if not entries:
            return
        restored = 0
        kept: list[dict] = []
        for entry in entries:
            service_id = str(entry.get("id") or "")
            service = self.store.get(service_id)
            runner = self.runners.get(service_id)
            pid = int(entry.get("pid") or 0)
            if service is None or runner is None or not pid_alive(pid):
                continue
            fingerprint = str(entry.get("cmdline") or "")
            if fingerprint and read_cmdline(pid) != fingerprint:
                continue
            if runner.adopt(
                pid,
                entry.get("pgid"),
                entry.get("url"),
                entry.get("started_at"),
            ):
                restored += 1
                kept.append(entry)
        save_running(kept)
        if restored:
            self.toast(f"{restored} serviço(s) reconectado(s) em segundo plano.")
            self._refresh_summary()

    def _running_snapshot(self) -> list[dict]:
        entries: list[dict] = []
        for service_id, runner in self.runners.items():
            if runner.status not in (STARTING, RUNNING, PAUSED):
                continue
            pid = runner.pid
            if not pid:
                continue
            entries.append(
                {
                    "id": service_id,
                    "pid": pid,
                    "pgid": runner.pgid or pid,
                    "port": npm.port_from_url(runner.url) or runner.service.port,
                    "url": runner.url,
                    "started_at": runner.started_at,
                    "cmdline": read_cmdline(pid),
                }
            )
        return entries

    # ----------------------------------------------------------------- sobre
    def _on_about(self, *_):
        about = Adw.AboutWindow(
            transient_for=self,
            modal=True,
            application_name="DevPanel",
            application_icon="vertica-devpanel",
            version="1.0.0",
            developer_name="Vértice 3D",
            comments=(
                "Painel enxuto para controlar serviços npm de projetos web: "
                "iniciar, pausar, reiniciar, parar e ver a saída em tempo real."
            ),
            developers=["Maruk", "maruk.xyz@gmail.com"],
        )
        about.present()

    # ----------------------------------------------------------------- fechar
    def _on_close_request(self, *_):
        if self._closing:
            return False
        active = [r for r in self.runners.values() if r.status in ACTIVE]
        if not active:
            clear_running()
            return False

        alert = Adw.AlertDialog(
            heading="Serviços em execução",
            body=(
                f"{len(active)} serviço(s) ainda estão rodando. "
                "Se você sair deixando-os rodando, eles continuam em segundo plano."
            ),
        )
        alert.add_response("cancel", "Cancelar")
        alert.add_response("leave", "Sair e deixar rodando")
        alert.add_response("stop", "Parar tudo e sair")
        alert.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)
        alert.set_default_response("cancel")
        alert.set_close_response("cancel")
        alert.connect("response", self._on_close_response)
        alert.present(self)
        return True

    def _on_close_response(self, dialog, response) -> None:
        if response == "cancel":
            return
        self._closing = True
        if response == "stop":
            for runner in list(self.runners.values()):
                if runner.status in ACTIVE:
                    runner.shutdown()
            clear_running()
        else:
            snapshot = self._running_snapshot()
            if snapshot:
                save_running(snapshot)
            else:
                clear_running()
        GLib.idle_add(self.destroy)


def shell_quote(path: str) -> str:
    if not path:
        return "''"
    if all(char.isalnum() or char in "/._-+@%:=" for char in path):
        return path
    return "'" + path.replace("'", "'\\''") + "'"

"""Diálogos: adicionar/editar serviço e detectar projetos existentes."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk

from core import npm
from core.discover import scan_projects
from core.scaffold import create_node_project
from core.store import Service


def toast(overlay: Adw.ToastOverlay, message: str) -> None:
    overlay.add_toast(Adw.Toast.new(message))


class ServiceEditor(Adw.Dialog):
    """Formulário para adicionar um projeto existente, criar um novo ou editar."""

    def __init__(self, window, on_save, service: Service | None = None, default_path: str = ""):
        super().__init__()
        self.window_ref = window
        self.on_save = on_save
        self.service = service

        self._path = service.path if service else default_path
        self._scripts: dict[str, str] = {}
        self._manager = "npm"
        self._create_parent = ""
        self._cmd_path = service.path if (service and service.kind == "command") else ""

        self.set_title("Editar serviço" if service else "Novo serviço")
        self.set_content_width(760)
        self.set_content_height(650)

        self.toast_overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)

        cancel = Gtk.Button(label="Cancelar", css_classes=["flat"])
        cancel.connect("clicked", lambda *_: self.close())
        self.save_button = Gtk.Button(
            label="Salvar" if service else "Adicionar",
            css_classes=["suggested-action"],
        )
        self.save_button.connect("clicked", self._on_save_clicked)
        header.pack_start(cancel)
        header.pack_end(self.save_button)

        self.stack = Adw.ViewStack()
        if service is not None and service.kind == "command":
            self.stack.add_titled_with_icon(
                self._build_command_page(),
                "command",
                "Comando",
                "utilities-terminal-symbolic",
            )
            self.stack.add_titled_with_icon(
                self._build_notes_page(),
                "notes",
                "Notas",
                "document-edit-symbolic",
            )
            header.set_title_widget(Adw.WindowTitle(title="Editar serviço"))
        else:
            self.stack.add_titled_with_icon(
                self._build_existing_page(),
                "existing",
                "Projeto existente",
                "folder-symbolic",
            )
            self.stack.add_titled_with_icon(
                self._build_notes_page(),
                "notes",
                "Notas",
                "document-edit-symbolic",
            )
            if service is None:
                self.stack.add_titled_with_icon(
                    self._build_create_page(),
                    "create",
                    "Criar do zero",
                    "list-add-symbolic",
                )
                self.stack.add_titled_with_icon(
                    self._build_command_page(),
                    "command",
                    "Comando",
                    "utilities-terminal-symbolic",
                )
                switcher = Adw.ViewSwitcher(
                    stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE
                )
                header.set_title_widget(switcher)
            else:
                header.set_title_widget(Adw.WindowTitle(title="Editar serviço"))

        toolbar.add_top_bar(header)
        toolbar.set_content(self.stack)
        self.toast_overlay.set_child(toolbar)
        self.set_child(self.toast_overlay)

        if service is not None and service.kind == "command":
            self.cmd_name_row.set_text(service.name)
            self.cmd_entry.set_text(service.command)
            self.cmd_port_row.set_value(service.port)
            self.cmd_path_row.set_subtitle(service.path or "Nenhuma pasta escolhida")
        else:
            if self._path:
                self._load_path(self._path, initial=True)
            if service:
                self.name_row.set_text(service.name)
                self.port_row.set_value(service.port)
                self.args_row.set_text(service.args)

    # --------------------------------------------------------------- existente
    def _build_existing_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        group = Adw.PreferencesGroup(
            title="Projeto",
            description="Escolha a pasta que contém o package.json do serviço.",
        )
        self.name_row = Adw.EntryRow(title="Nome do serviço")
        self.path_row = Adw.ActionRow(title="Pasta do projeto")
        self.path_row.set_subtitle(self._path or "Nenhuma pasta escolhida")
        choose = Gtk.Button(label="Escolher…", valign=Gtk.Align.CENTER, css_classes=["flat"])
        choose.connect("clicked", self._choose_project_folder)
        self.path_row.add_suffix(choose)
        group.add(self.name_row)
        group.add(self.path_row)

        run_group = Adw.PreferencesGroup(
            title="Execução",
            description="O comando será executado dentro da pasta do projeto.",
        )
        self.script_row = Adw.ComboRow(title="Script npm")
        self.script_row.set_subtitle("npm run dev")
        self.script_row.connect("notify::selected", lambda *_: self._update_preview())
        self.port_row = Adw.SpinRow.new_with_range(0, 65535, 1)
        self.port_row.set_title("Porta")
        self.port_row.set_subtitle("0 = automática (a porta definida pelo próprio projeto)")
        self.port_row.set_digits(0)
        self.port_row.connect("notify::value", lambda *_: self._update_preview())
        self.args_row = Adw.EntryRow(title="Argumentos extras (opcional)")
        self.args_row.set_tooltip_text("Ex.: --host 0.0.0.0")
        self.args_row.connect("notify::text", lambda *_: self._update_preview())

        run_group.add(self.script_row)
        run_group.add(self.port_row)
        run_group.add(self.args_row)

        self.preview_row = Adw.ActionRow(title="Comando")
        self.preview_row.set_subtitle("—")
        self.preview_row.set_activatable(False)

        preview_group = Adw.PreferencesGroup(title="Prévia")
        preview_group.add(self.preview_row)

        page.add(group)
        page.add(run_group)
        page.add(preview_group)
        return page

    def _choose_project_folder(self, *_):
        self._open_folder_dialog(self._apply_project_folder)

    def _apply_project_folder(self, path: str) -> None:
        self._load_path(path)

    def _load_path(self, path: str, initial: bool = False) -> None:
        self._path = path
        self.path_row.set_subtitle(path)
        self._scripts = npm.read_scripts(path) if os.path.isdir(path) else {}
        self._manager = npm.detect_manager(path) if os.path.isdir(path) else "npm"

        names = list(self._scripts.keys())
        if names:
            self.script_row.set_model(Gtk.StringList.new(names))
            self.script_row.set_sensitive(True)
            preferred = (
                self.service.script if (initial and self.service) else npm.default_script(path)
            )
            index = names.index(preferred) if preferred in names else 0
            self.script_row.set_selected(index)
            self.script_row.set_subtitle(f"{self._manager} run {names[index]}")
        else:
            self.script_row.set_model(Gtk.StringList.new(["(nenhum script encontrado)"]))
            self.script_row.set_selected(0)
            self.script_row.set_sensitive(False)
            self.script_row.set_subtitle("Nenhum script npm neste projeto")

        if not self.name_row.get_text().strip() and not (initial and self.service):
            name = npm.read_name(path) or os.path.basename(path.rstrip("/"))
            self.name_row.set_text(name if name else "")
        self._update_preview()

    def _current_script(self) -> str:
        if not self._scripts:
            return ""
        index = self.script_row.get_selected()
        names = list(self._scripts.keys())
        if 0 <= index < len(names):
            return names[index]
        return names[0]

    def _update_preview(self) -> None:
        script = self._current_script() or "dev"
        args = self.args_row.get_text().strip() if hasattr(self, "args_row") else ""
        command = f"{self._manager} run {script}"
        if args:
            command += f" -- {args}"
        port = int(self.port_row.get_value()) if hasattr(self, "port_row") else 0
        if port:
            command += f"   ·   porta {port}"
        self.preview_row.set_subtitle(command)

    # -------------------------------------------------------------- criar novo
    def _build_create_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        group = Adw.PreferencesGroup(
            title="Novo projeto",
            description="Cria uma pasta com um servidor Node.js mínimo, já pronto para iniciar.",
        )
        self.create_name_row = Adw.EntryRow(title="Nome do projeto")
        self.create_parent_row = Adw.ActionRow(title="Pasta pai")
        self.create_parent_row.set_subtitle("Nenhuma pasta escolhida")
        choose = Gtk.Button(label="Escolher…", valign=Gtk.Align.CENTER, css_classes=["flat"])
        choose.connect("clicked", self._choose_create_folder)
        self.create_parent_row.add_suffix(choose)

        self.template_row = Adw.ComboRow(title="Modelo")
        self.template_row.set_model(Gtk.StringList.new(["Node HTTP (básico)"]))
        self.template_row.set_selected(0)
        self.template_row.set_subtitle("page.html + server.js")

        self.create_port_row = Adw.SpinRow.new_with_range(1, 65535, 1)
        self.create_port_row.set_title("Porta")
        self.create_port_row.set_digits(0)
        self.create_port_row.set_value(3000)

        self.create_name_row.connect("notify::text", lambda *_: self._update_create_hint())
        self.create_port_row.connect("notify::value", lambda *_: self._update_create_hint())

        group.add(self.create_name_row)
        group.add(self.create_parent_row)
        group.add(self.template_row)
        group.add(self.create_port_row)

        self.create_hint = Adw.ActionRow(title="Onde ficará")
        self.create_hint.set_subtitle("Escolha um nome e a pasta pai para ver o caminho final.")
        self.create_hint.set_activatable(False)

        hint_group = Adw.PreferencesGroup()
        hint_group.add(self.create_hint)

        page.add(group)
        page.add(hint_group)
        self._update_create_hint()
        return page

    def _choose_create_folder(self, *_):
        self._open_folder_dialog(self._apply_create_folder)

    def _apply_create_folder(self, path: str) -> None:
        self._create_parent = path
        self.create_parent_row.set_subtitle(path)
        self._update_create_hint()

    def _update_create_hint(self) -> None:
        name = self.create_name_row.get_text().strip()
        slug = npm.slugify(name)
        if self._create_parent and name:
            target = os.path.join(self._create_parent, slug)
            text = f"Será criado em: {target}"
        else:
            text = "Escolha um nome e a pasta pai para ver o caminho final."
        self.create_hint.set_subtitle(text)

    # --------------------------------------------------------------- comando
    def _build_notes_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Notas e Credenciais")
        self.notes_row = Adw.EntryRow(title="Notas/Senhas")
        group.add(self.notes_row)
        page.add(group)
        return page

    def _build_command_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        group = Adw.PreferencesGroup(
            title="Comando personalizado",
            description=(
                "Roda qualquer processo na pasta escolhida — para CLIs e servidores "
                "que não são scripts npm."
            ),
        )
        self.cmd_name_row = Adw.EntryRow(title="Nome do serviço")
        self.cmd_path_row = Adw.ActionRow(title="Pasta de trabalho")
        self.cmd_path_row.set_subtitle(self._cmd_path or "Nenhuma pasta escolhida")
        choose = Gtk.Button(label="Escolher…", valign=Gtk.Align.CENTER, css_classes=["flat"])
        choose.connect("clicked", self._choose_cmd_folder)
        self.cmd_path_row.add_suffix(choose)

        self.cmd_entry = Adw.EntryRow(title="Comando")
        self.cmd_entry.set_tooltip_text("Ex.: dsh web --port 0 --no-open")

        self.cmd_port_row = Adw.SpinRow.new_with_range(0, 65535, 1)
        self.cmd_port_row.set_title("Porta (opcional)")
        self.cmd_port_row.set_subtitle("Vai como variável PORT; 0 = deixe o comando decidir")
        self.cmd_port_row.set_digits(0)

        group.add(self.cmd_name_row)
        group.add(self.cmd_path_row)
        group.add(self.cmd_entry)
        group.add(self.cmd_port_row)

        info = Adw.ActionRow(title="Como é executado")
        info.set_subtitle("via /bin/sh -c, com a pasta escolhida como diretório de trabalho")
        info.set_activatable(False)
        info_group = Adw.PreferencesGroup()
        info_group.add(info)

        page.add(group)
        page.add(info_group)
        return page

    def _choose_cmd_folder(self, *_):
        self._open_folder_dialog(self._apply_cmd_folder, self._cmd_path)

    def _apply_cmd_folder(self, path: str) -> None:
        self._cmd_path = path
        self.cmd_path_row.set_subtitle(path)
        if not self.cmd_name_row.get_text().strip():
            self.cmd_name_row.set_text(os.path.basename(path.rstrip("/")) or "Comando")

    def _save_command(self) -> None:
        path = self._cmd_path
        if not path or not os.path.isdir(path):
            toast(self.toast_overlay, "Escolha a pasta de trabalho.")
            return
        command = self.cmd_entry.get_text().strip()
        if not command:
            toast(self.toast_overlay, "Informe o comando a executar.")
            return
        name = self.cmd_name_row.get_text().strip() or os.path.basename(path.rstrip("/")) or "Comando"
        if self.service:
            service = Service(
                id=self.service.id,
                name=name,
                path=path,
                script="",
                port=int(self.cmd_port_row.get_value()),
                kind="command",
                command=command,
                created_at=self.service.created_at,
            )
        else:
            service = Service(
                name=name,
                path=path,
                script="",
                port=int(self.cmd_port_row.get_value()),
                kind="command",
                command=command,
            )
        self.on_save(service)
        self.close()

    # ---------------------------------------------------------------- pasta
    def _open_folder_dialog(self, callback, start: str = "") -> None:
        dialog = Gtk.FileDialog(title="Escolher pasta", modal=True)
        initial = start or self._path
        if initial and os.path.isdir(initial):
            dialog.set_initial_folder(Gio.File.new_for_path(initial))

        def done(file_dialog, result):
            try:
                folder = file_dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if folder is not None:
                callback(folder.get_path())

        dialog.select_folder(self.window_ref, None, done)

    # ---------------------------------------------------------------- salvar
    def _on_save_clicked(self, *_):
        mode = self.stack.get_visible_child_name()
        if mode == "create":
            self._save_new_project()
        elif mode == "command":
            self._save_command()
        else:
            self._save_existing()

    def _save_existing(self) -> None:
        path = self._path
        if not path or not os.path.isdir(path):
            toast(self.toast_overlay, "Escolha a pasta do projeto.")
            return
        if not os.path.isfile(os.path.join(path, "package.json")):
            toast(self.toast_overlay, "A pasta escolhida não tem um package.json.")
            return
        script = self._current_script()
        if not script:
            toast(self.toast_overlay, "Escolha um script npm para executar.")
            return

        name = self.name_row.get_text().strip() or os.path.basename(path.rstrip("/"))
        if self.service:
            service = Service(
                id=self.service.id,
                name=name,
                path=path,
                script=script,
                port=int(self.port_row.get_value()),
                args=self.args_row.get_text().strip(),
                notes=self.notes_row.get_text().strip(),
                created_at=self.service.created_at,
            )
        else:
            service = Service(
                name=name,
                path=path,
                script=script,
                port=int(self.port_row.get_value()),
                args=self.args_row.get_text().strip(),
            )
        self.on_save(service)
        self.close()

    def _save_new_project(self) -> None:
        name = self.create_name_row.get_text().strip()
        if not name:
            toast(self.toast_overlay, "Informe o nome do projeto.")
            return
        if not self._create_parent or not os.path.isdir(self._create_parent):
            toast(self.toast_overlay, "Escolha a pasta pai do projeto.")
            return

        slug = npm.slugify(name)
        folder = os.path.join(self._create_parent, slug)
        if os.path.isdir(folder) and os.listdir(folder):
            toast(self.toast_overlay, f"A pasta {slug} já existe e não está vazia.")
            return

        try:
            create_node_project(folder, slug, int(self.create_port_row.get_value()))
        except OSError as exc:
            toast(self.toast_overlay, f"Erro ao criar o projeto: {exc}")
            return

        service = Service(
            name=name,
            path=folder,
            script="dev",
            port=int(self.create_port_row.get_value()),
        )
        self.on_save(service)
        self.close()


class DetectDialog(Adw.Dialog):
    """Varre uma pasta em busca de projetos npm e permite adicioná-los em lote."""

    def __init__(self, window, existing_paths, on_add):
        super().__init__()
        self.window_ref = window
        self.on_add = on_add
        self._existing = {os.path.realpath(p) for p in existing_paths}
        self._rows: list[tuple] = []
        self._root = os.environ.get("DEVPANEL_SCAN_ROOT") or os.getcwd()
        self._scan_token = 0

        self.set_title("Adicionar projetos detectados")
        self.set_content_width(760)
        self.set_content_height(620)

        self.toast_overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        cancel = Gtk.Button(label="Cancelar", css_classes=["flat"])
        cancel.connect("clicked", lambda *_: self.close())
        self.add_button = Gtk.Button(label="Adicionar", css_classes=["suggested-action"])
        self.add_button.set_sensitive(False)
        self.add_button.connect("clicked", self._on_add_clicked)
        header.pack_start(cancel)
        header.pack_end(self.add_button)
        header.set_title_widget(Adw.WindowTitle(title="Adicionar detectados"))

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)

        self.spinner_page = Adw.StatusPage(
            title="Procurando projetos…", icon_name="system-search-symbolic"
        )
        spinner = Gtk.Spinner()
        spinner.set_size_request(32, 32)
        spinner.start()
        self.spinner_page.set_child(spinner)

        results = Adw.PreferencesPage()
        root_group = Adw.PreferencesGroup(
            title="Onde procurar",
            description="Varredura de até 3 níveis, ignorando node_modules e pastas ocultas.",
        )
        self.root_row = Adw.ActionRow(title="Pasta", subtitle=self._root)
        change = Gtk.Button(label="Trocar…", valign=Gtk.Align.CENTER, css_classes=["flat"])
        change.connect("clicked", self._choose_root)
        self.root_row.add_suffix(change)
        root_group.add(self.root_row)
        results.add(root_group)

        self.found_group = Adw.PreferencesGroup(title="Encontrados")
        self.empty_row = Adw.ActionRow(
            title="Nada novo por aqui",
            subtitle="Todos os projetos desta pasta já estão no painel.",
        )
        self.found_group.add(self.empty_row)
        results.add(self.found_group)

        self.stack.add_named(self.spinner_page, "scan")
        self.stack.add_named(results, "results")

        toolbar.add_top_bar(header)
        toolbar.set_content(self.stack)
        self.toast_overlay.set_child(toolbar)
        self.set_child(self.toast_overlay)

        self._start_scan()

    # ------------------------------------------------------------------ varredura
    def _choose_root(self, *_):
        dialog = Gtk.FileDialog(title="Pasta para procurar projetos", modal=True)
        if os.path.isdir(self._root):
            dialog.set_initial_folder(Gio.File.new_for_path(self._root))

        def done(file_dialog, result):
            try:
                folder = file_dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if folder is not None:
                self._root = folder.get_path()
                self.root_row.set_subtitle(self._root)
                self._start_scan()

        dialog.select_folder(self.window_ref, None, done)

    def _start_scan(self) -> None:
        self._scan_token += 1
        token = self._scan_token
        self.add_button.set_sensitive(False)
        self.stack.set_visible_child_name("scan")
        threading.Thread(
            target=self._scan_worker, args=(token, self._root), daemon=True
        ).start()

    def _scan_worker(self, token: int, root: str) -> None:
        candidates = scan_projects(root)
        GLib.idle_add(self._populate, token, candidates)

    def _populate(self, token: int, candidates: list[tuple]) -> bool:
        if token != self._scan_token:
            return False
        for row, *_ in self._rows:
            self.found_group.remove(row)
        self._rows = []
        self.found_group.remove(self.empty_row)

        for path, name, script in candidates:
            if os.path.realpath(path) in self._existing:
                continue
            row = Adw.SwitchRow(
                title=name,
                subtitle=f"{path}  ·  {script}",
                active=True,
            )
            self.found_group.add(row)
            self._rows.append((row, path, name, script))

        if not self._rows:
            self.found_group.add(self.empty_row)
            self.add_button.set_sensitive(False)
        else:
            self.add_button.set_sensitive(True)
            self.add_button.set_label(f"Adicionar {len(self._rows)}")
        self.stack.set_visible_child_name("results")
        return False

    def _on_add_clicked(self, *_):
        services = []
        for row, path, name, script in self._rows:
            if row.get_active():
                services.append(Service(name=name, path=path, script=script))
        if not services:
            toast(self.toast_overlay, "Selecione ao menos um projeto.")
            return
        self.on_add(services)
        self.close()

class PasswordDialog(Adw.Dialog):
    def __init__(self, parent, callback):
        super().__init__(transient_for=parent, modal=True)
        self.set_title("Confirmação de Senha")
        self.callback = callback
        
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        box.append(Gtk.Label(label="Digite a senha para continuar:"))
        
        self.entry = Adw.PasswordEntryRow(title="Senha")
        box.append(self.entry)
        
        btn = Gtk.Button(label="Confirmar", css_classes=["suggested-action"])
        btn.connect("clicked", self._on_confirm)
        box.append(btn)
        
        self.set_child(box)

    def _on_confirm(self, _):
        # Aqui você implementaria a validação real (ex: comparar com um hash)
        password = self.entry.get_text()
        if password == "1234": # Exemplo simples, deve ser melhorado
            self.callback(True)
            self.close()
        else:
            self.entry.add_css_class("error")

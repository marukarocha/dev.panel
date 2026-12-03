"""Testes do núcleo (sem interface gráfica)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import npm  # noqa: E402
from core.discover import scan_projects  # noqa: E402
from core.procs import find_running_for_services, listening_servers  # noqa: E402
from core.runner import FAILED, PAUSED, RUNNING, STOPPED, ServiceRunner  # noqa: E402
from core.scaffold import create_node_project  # noqa: E402
from core.state import (  # noqa: E402
    clear_running,
    load_running,
    pid_alive,
    read_cmdline,
    save_running,
)
from core.store import Service, Store  # noqa: E402
from core.vault import Vault  # noqa: E402


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-store-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip(self):
        path = os.path.join(self.tmp, "services.json")
        store = Store(path)
        service = Service(name="Site", path="/tmp/site", script="dev", port=5173)
        store.add(service)

        loaded = Store(path)
        loaded.load()
        self.assertEqual(len(loaded.services), 1)
        self.assertEqual(loaded.services[0].name, "Site")
        self.assertEqual(loaded.services[0].port, 5173)

        loaded.services[0].name = "Site novo"
        loaded.update(loaded.services[0])
        self.assertEqual(Store(path).load()[0].name, "Site novo")

        loaded.remove(service.id)
        self.assertEqual(Store(path).load(), [])

    def test_command_service_roundtrip(self):
        path = os.path.join(self.tmp, "services.json")
        store = Store(path)
        store.add(
            Service(
                name="DeepSeek Harness",
                path="/tmp/ws",
                kind="command",
                command="dsh web --port 0 --no-open",
            )
        )
        loaded = Store(path).load()[0]
        self.assertEqual(loaded.kind, "command")
        self.assertEqual(loaded.command, "dsh web --port 0 --no-open")
        self.assertEqual(loaded.script, "dev")

    def test_find_by_path(self):
        store = Store(os.path.join(self.tmp, "s.json"))
        store.add(Service(name="A", path=self.tmp))
        self.assertIsNotNone(store.find_by_path(self.tmp))
        self.assertIsNone(store.find_by_path(os.path.join(self.tmp, "outra")))

    def test_corrupt_file_is_ignored(self):
        path = os.path.join(self.tmp, "services.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{não é json")
        store = Store(path)
        self.assertEqual(store.load(), [])


class NpmHelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-npm-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_package(self, data, folder=None):
        folder = folder or self.tmp
        with open(os.path.join(folder, "package.json"), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_read_scripts_and_default(self):
        self._write_package(
            {"name": "app", "scripts": {"build": "vite build", "start": "node x.js"}}
        )
        self.assertEqual(npm.read_scripts(self.tmp), {"build": "vite build", "start": "node x.js"})
        self.assertEqual(npm.default_script(self.tmp), "start")
        self.assertEqual(npm.read_name(self.tmp), "app")

    def test_detect_manager(self):
        self._write_package({"name": "app"}, folder=self.tmp)
        self.assertEqual(npm.detect_manager(self.tmp), "npm")
        open(os.path.join(self.tmp, "pnpm-lock.yaml"), "w").close()
        self.assertEqual(npm.detect_manager(self.tmp), "pnpm")
        self._write_package({"name": "app", "packageManager": "yarn@4.2.0"})
        self.assertEqual(npm.detect_manager(self.tmp), "yarn")

    def test_extract_url(self):
        self.assertEqual(
            npm.extract_url("  Local:   http://localhost:5173/"),
            "http://localhost:5173/",
        )
        self.assertEqual(
            npm.extract_url("ready on http://0.0.0.0:3000"),
            "http://localhost:3000",
        )
        self.assertIsNone(npm.extract_url("compilando…"))
        self.assertEqual(npm.port_from_url("http://localhost:5173/"), 5173)
        self.assertIsNone(npm.port_from_url("http://localhost/"))

    def test_slug_and_port(self):
        self.assertEqual(npm.slugify("Meu Projeto Legal"), "meu-projeto-legal")
        self.assertEqual(npm.slugify("  ... "), "projeto")
        self.assertEqual(npm.validate_port("8080"), 8080)
        self.assertEqual(npm.validate_port("99999"), 0)
        self.assertEqual(npm.validate_port("abc"), 0)


class DiscoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-scan-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _project(self, relative, name="app", scripts=None):
        folder = os.path.join(self.tmp, relative)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "package.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": name, "scripts": scripts or {"dev": "vite"}}, fh)
        return folder

    def test_scan_finds_projects_and_skips_noise(self):
        self._project("site")
        self._project("loja/admin", name="admin")
        self._project("node_modules/lib", name="lib")
        self._project(".cache/oculto", name="oculto")

        found = scan_projects(self.tmp)
        paths = [item[0] for item in found]
        self.assertIn(os.path.join(self.tmp, "site"), paths)
        self.assertIn(os.path.join(self.tmp, "loja/admin"), paths)
        self.assertFalse(any("node_modules" in path for path in paths))
        self.assertFalse(any(".cache" in path for path in paths))

    def test_scan_missing_root(self):
        self.assertEqual(scan_projects(os.path.join(self.tmp, "nao-existe")), [])


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-scaffold-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_create_node_project(self):
        folder = os.path.join(self.tmp, "novo")
        create_node_project(folder, "novo", 4321)
        for name in ("package.json", "page.html", "server.js"):
            self.assertTrue(os.path.isfile(os.path.join(folder, name)), name)
        with open(os.path.join(folder, "package.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["scripts"]["dev"], "node server.js")
        with open(os.path.join(folder, "server.js"), encoding="utf-8") as fh:
            self.assertIn("4321", fh.read())


HAS_NODE = shutil.which("node") is not None and shutil.which("npm") is not None


@unittest.skipUnless(HAS_NODE, "Node.js/npm não disponíveis")
class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-run-")
        self.folder = os.path.join(self.tmp, "demo")
        os.makedirs(self.folder)
        self.port = 4789
        with open(os.path.join(self.folder, "package.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "demo", "private": True, "scripts": {"dev": "node server.js"}}, fh)
        with open(os.path.join(self.folder, "server.js"), "w", encoding="utf-8") as fh:
            fh.write(
                "const http = require('node:http');\n"
                f"http.createServer((q, r) => r.end('ok')).listen({self.port}, () => {{\n"
                f"  console.log('Local: http://localhost:{self.port}');\n"
                "});\n"
            )
        self.events = []
        self.runners = []

    def tearDown(self):
        for runner in self.runners:
            try:
                runner.stop(wait=True)
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _runner(self):
        service = Service(name="Demo", path=self.folder, script="dev", port=self.port)
        runner = ServiceRunner(
            service, lambda kind, payload: self.events.append((kind, payload))
        )
        self.runners.append(runner)
        return runner

    def _wait_for(self, condition, timeout=12.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if condition():
                return True
            time.sleep(0.1)
        return False

    def test_lifecycle(self):
        runner = self._runner()
        self.assertIsNone(runner.start())
        self.assertTrue(
            self._wait_for(lambda: runner.status == RUNNING), "não ficou no ar"
        )
        self.assertTrue(runner.url and runner.url.rstrip("/").endswith(f":{self.port}"))

        self.assertTrue(runner.pause())
        self.assertEqual(runner.status, PAUSED)
        self.assertTrue(runner.resume())
        self.assertEqual(runner.status, RUNNING)

        self.assertTrue(runner.stop(wait=True))
        self.assertEqual(runner.status, STOPPED)
        self.assertTrue(self._wait_for(lambda: not npm.port_in_use(self.port), 5))

    def test_restart_changes_pid(self):
        runner = self._runner()
        runner.start()
        self.assertTrue(self._wait_for(lambda: runner.status == RUNNING))
        first_pid = runner.pid
        self.assertIsNone(runner.restart())
        self.assertTrue(self._wait_for(lambda: runner.status == RUNNING and runner.pid != first_pid))
        runner.stop(wait=True)

    def test_command_service_lifecycle(self):
        service = Service(
            name="Cmd",
            path=self.folder,
            script="",
            kind="command",
            command="node server.js",
            port=self.port,
        )
        runner = ServiceRunner(
            service, lambda kind, payload: self.events.append((kind, payload))
        )
        self.runners.append(runner)
        self.assertIsNone(runner.start())
        self.assertTrue(self._wait_for(lambda: runner.status == RUNNING))
        self.assertTrue(runner.url and runner.url.rstrip("/").endswith(f":{self.port}"))
        self.assertTrue(runner.pause())
        self.assertEqual(runner.status, PAUSED)
        self.assertTrue(runner.resume())
        runner.stop(wait=True)
        self.assertEqual(runner.status, STOPPED)

    def test_command_service_without_command(self):
        service = Service(name="Cmd", path=self.folder, script="", kind="command")
        runner = ServiceRunner(service, lambda kind, payload: None)
        self.assertIn("Nenhum comando", runner.start())

    def test_start_missing_folder(self):
        service = Service(name="X", path=os.path.join(self.tmp, "nada"), script="dev")
        runner = ServiceRunner(service, lambda kind, payload: None)
        error = runner.start()
        self.assertIn("Pasta não encontrada", error)
        self.assertEqual(runner.status, STOPPED)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-vault-")
        self.path = os.path.join(self.tmp, "vault.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_create_unlock_and_notes(self):
        vault = Vault(self.path)
        self.assertFalse(vault.exists)
        vault.create("segredo1")
        self.assertTrue(vault.exists)
        self.assertTrue(vault.unlocked)
        vault.set_notes("svc1", "senha do banco: 123456")
        self.assertEqual(vault.get_notes("svc1"), "senha do banco: 123456")

        with open(self.path, encoding="utf-8") as fh:
            raw = fh.read()
        self.assertNotIn("senha do banco", raw)
        self.assertEqual(oct(os.stat(self.path).st_mode)[-3:], "600")

        vault.lock()
        with self.assertRaises(RuntimeError):
            vault.get_notes("svc1")

        reopened = Vault(self.path)
        self.assertFalse(reopened.unlock("errada"))
        self.assertTrue(reopened.unlock("segredo1"))
        self.assertEqual(reopened.get_notes("svc1"), "senha do banco: 123456")

    def test_min_password_and_forget(self):
        vault = Vault(self.path)
        with self.assertRaises(ValueError):
            vault.create("123")
        vault.create("segredo1")
        vault.set_notes("svc1", "x")
        self.assertTrue(vault.has_notes("svc1"))
        vault.forget("svc1")
        self.assertFalse(vault.has_notes("svc1"))
        self.assertEqual(vault.get_notes("svc1"), "")

    def test_notes_are_not_in_services_json(self):
        path = os.path.join(self.tmp, "services.json")
        store = Store(path)
        store.add(
            Service(
                name="Com senha",
                path=self.tmp,
                notes="postgres://user:pass@host/db",
            )
        )
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        self.assertNotIn("postgres://", raw)
        self.assertNotIn("notes", raw)
        self.assertEqual(Store(path).load()[0].notes, "")


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-state-")
        self.previous = os.environ.get("DEVPANEL_CONFIG_DIR")
        os.environ["DEVPANEL_CONFIG_DIR"] = self.tmp

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("DEVPANEL_CONFIG_DIR", None)
        else:
            os.environ["DEVPANEL_CONFIG_DIR"] = self.previous
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip(self):
        entries = [{"id": "a", "pid": 123, "pgid": 123, "url": "http://x"}]
        save_running(entries)
        self.assertEqual(load_running(), entries)
        clear_running()
        self.assertEqual(load_running(), [])

    def test_pid_helpers(self):
        self.assertTrue(pid_alive(os.getpid()))
        self.assertFalse(pid_alive(999_999_999))
        self.assertIn("python", read_cmdline(os.getpid()))


class ExternalRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-ext-")
        self.port = _free_port()
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(self.port), "--bind", "127.0.0.1"],
            cwd=self.tmp,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 8
        while time.time() < deadline and not npm.port_in_use(self.port):
            time.sleep(0.1)
        self.service = Service(name="Externo", path=self.tmp)
        self.runner = ServiceRunner(self.service, lambda kind, payload: None)

    def tearDown(self):
        try:
            os.killpg(self.proc.pid, 9)
        except ProcessLookupError:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_adopt_pause_resume_stop(self):
        self.assertTrue(
            self.runner.adopt(
                self.proc.pid,
                self.proc.pid,
                f"http://127.0.0.1:{self.port}",
                time.time(),
            )
        )
        self.assertTrue(self.runner.external)
        self.assertEqual(self.runner.status, RUNNING)
        self.assertTrue(self.runner.pause())
        self.assertEqual(self.runner.status, PAUSED)
        self.assertTrue(self.runner.resume())
        self.assertTrue(self.runner.stop(wait=True))
        self.assertEqual(self.runner.status, STOPPED)
        self.proc.wait(timeout=5)

    def test_adopt_dead_pid_fails(self):
        self.assertFalse(self.runner.adopt(999_999_999))


class ProcsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="devpanel-procs-")
        self.port = _free_port()
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(self.port), "--bind", "127.0.0.1"],
            cwd=self.tmp,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 8
        while time.time() < deadline and not npm.port_in_use(self.port):
            time.sleep(0.1)

    def tearDown(self):
        try:
            os.killpg(self.proc.pid, 9)
        except ProcessLookupError:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_finds_listener_by_project_folder(self):
        servers = listening_servers()
        self.assertTrue(any(item["pid"] == self.proc.pid for item in servers))
        service = Service(name="x", path=self.tmp)
        found = find_running_for_services([service])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["service_id"], service.id)
        self.assertEqual(found[0]["pid"], self.proc.pid)
        self.assertEqual(found[0]["port"], self.port)
        self.assertTrue(found[0]["url"].startswith("http://127.0.0.1:"))


def _free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

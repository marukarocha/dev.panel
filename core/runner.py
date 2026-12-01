"""Execução dos serviços npm: iniciar, pausar (SIGSTOP), retomar, reiniciar e parar."""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import threading
import time
from collections import deque
from typing import Callable

from . import npm

STOPPED = "stopped"
STARTING = "starting"
RUNNING = "running"
PAUSED = "paused"
STOPPING = "stopping"
FAILED = "failed"

ACTIVE = (STARTING, RUNNING, PAUSED, STOPPING)


class ServiceRunner:
    """Gerencia o processo de um serviço e avisa a interface por callbacks."""

    def __init__(self, service, emit: Callable[[str, object], None], max_lines: int = 4000):
        self.service = service
        self.emit = emit
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._status = STOPPED
        self._paused = False
        self._gen = 0
        self._url: str | None = None
        self._started_at: float | None = None
        self._exit_code: int | None = None
        self._log: deque[str] = deque(maxlen=max_lines)
        self._ready_timer: threading.Timer | None = None

    # ------------------------------------------------------------------ estado
    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    @property
    def url(self) -> str | None:
        with self._lock:
            return self._url

    @property
    def started_at(self) -> float | None:
        with self._lock:
            return self._started_at

    @property
    def exit_code(self) -> int | None:
        with self._lock:
            return self._exit_code

    @property
    def pid(self) -> int | None:
        with self._lock:
            return self._proc.pid if self._proc else None

    def log_text(self) -> str:
        with self._lock:
            return "\n".join(self._log)

    def _set_status(self, status: str) -> None:
        with self._lock:
            if self._status == status:
                return
            self._status = status
        self._safe_emit("status", status)

    def _safe_emit(self, kind: str, payload) -> None:
        try:
            self.emit(kind, payload)
        except Exception:
            pass

    def _append_log(self, line: str) -> None:
        with self._lock:
            self._log.append(line)
        self._safe_emit("log", line)

    # ---------------------------------------------------------------- comandos
    def start(self) -> str | None:
        """Inicia o serviço. Retorna mensagem de erro ou None."""
        with self._lock:
            if self._proc is not None:
                return "Este serviço já está em execução."
            service = self.service

        path = service.path
        if not os.path.isdir(path):
            return f"Pasta não encontrada: {path}"

        kind = (service.kind or "npm").lower()
        manager_bin = npm.find_manager("npm")

        if kind == "command":
            command = (service.command or "").strip()
            if not command:
                return "Nenhum comando definido para este serviço."
            cmd = ["/bin/sh", "-c", command]
            label = command
        else:
            manager = npm.detect_manager(path)
            manager_bin = npm.find_manager(manager) or manager_bin
            if not manager_bin:
                return "npm não encontrado. Instale o Node.js ou ajuste o PATH."
            manager_name = os.path.basename(manager_bin)

            if not service.script:
                return "Nenhum script npm definido para este serviço."

            cmd = [manager_bin, "run", service.script]
            extra_args = shlex.split(service.args or "")

            script_body = str(npm.read_scripts(path).get(service.script) or "")
            if (
                service.port
                and "vite" in script_body
                and "--port" not in extra_args
            ):
                extra_args += ["--port", str(service.port)]
            if extra_args:
                cmd += ["--"] + extra_args
            label = f"{manager_name} run {service.script}"

        env = os.environ.copy()
        if manager_bin:
            node_dir = os.path.dirname(manager_bin)
            env["PATH"] = node_dir + os.pathsep + env.get("PATH", "")
        env["BROWSER"] = "none"
        env["FORCE_COLOR"] = "0"
        env["NO_COLOR"] = "1"
        if service.port:
            env["PORT"] = str(service.port)

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=path,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            return f"Falha ao iniciar: {exc}"

        with self._lock:
            self._proc = proc
            self._gen += 1
            gen = self._gen
            self._url = None
            self._exit_code = None
            self._paused = False
            self._started_at = time.time()
            self._status = STARTING

        self._safe_emit("status", STARTING)
        self._append_log("")
        self._append_log(f"$ {label}")
        self._safe_emit("pid", proc.pid)

        threading.Thread(
            target=self._reader_loop, args=(proc, gen), daemon=True, name=f"log-{service.id}"
        ).start()
        threading.Thread(
            target=self._wait_loop, args=(proc, gen), daemon=True, name=f"wait-{service.id}"
        ).start()

        # Se o processo não imprimir URL, consideramos "no ar" após alguns segundos.
        timer = threading.Timer(10.0, self._mark_running_if_starting, args=(gen,))
        timer.daemon = True
        timer.start()
        with self._lock:
            self._ready_timer = timer
        return None

    def _mark_running_if_starting(self, gen: int) -> None:
        with self._lock:
            if gen != self._gen or self._proc is None or self._status != STARTING:
                return
        self._set_status(RUNNING)

    def _reader_loop(self, proc: subprocess.Popen, gen: int) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, ""):
                line = npm.clean_line(raw)
                self._append_log(line)
                with self._lock:
                    if gen != self._gen:
                        break
                    url = self._url
                    current = self._status
                if url is None:
                    found = npm.extract_url(line)
                    if found:
                        with self._lock:
                            if gen != self._gen or self._url is not None:
                                continue
                            self._url = found
                        self._safe_emit("url", found)
                        self._set_status(RUNNING)
        except (ValueError, OSError):
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def _wait_loop(self, proc: subprocess.Popen, gen: int) -> None:
        code = proc.wait()
        with self._lock:
            if gen != self._gen:
                return
            self._proc = None
            self._paused = False
            if self._ready_timer:
                self._ready_timer.cancel()
            self._exit_code = code
            failed = code not in (0, -signal.SIGTERM, -signal.SIGKILL)
            self._status = FAILED if failed else STOPPED
            if failed:
                self._log.append(f"Processo terminou com código {code}.")
        self._safe_emit("exit", code)
        self._set_status(FAILED if failed else STOPPED)

    def pause(self) -> bool:
        with self._lock:
            proc = self._proc
            if proc is None or self._paused or self._status not in (STARTING, RUNNING):
                return False
            self._paused = True
            self._status = PAUSED
        try:
            os.killpg(proc.pid, signal.SIGSTOP)
        except ProcessLookupError:
            with self._lock:
                self._paused = False
                self._status = STOPPED
            self._safe_emit("status", STOPPED)
            return False
        self._safe_emit("status", PAUSED)
        self._append_log("⏸  Serviço pausado (SIGSTOP).")
        return True

    def resume(self) -> bool:
        with self._lock:
            proc = self._proc
            if proc is None or not self._paused:
                return False
            self._paused = False
            self._status = RUNNING
        try:
            os.killpg(proc.pid, signal.SIGCONT)
        except ProcessLookupError:
            with self._lock:
                self._paused = False
                self._status = STOPPED
            self._safe_emit("status", STOPPED)
            return False
        self._safe_emit("status", RUNNING)
        self._append_log("▶  Serviço retomado.")
        return True

    def stop(self, wait: bool = False, timeout: float = 6.0) -> bool:
        with self._lock:
            proc = self._proc
            if proc is None:
                return False
            self._gen += 1
            was_paused = self._paused
            self._paused = False
            self._status = STOPPING
            if self._ready_timer:
                self._ready_timer.cancel()
                self._ready_timer = None
        self._safe_emit("status", STOPPING)
        self._append_log("■  Parando serviço…")

        def signal_process():
            try:
                if was_paused:
                    os.killpg(proc.pid, signal.SIGCONT)
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

        signal_process()
        reaper = threading.Thread(
            target=self._reap, args=(proc, timeout), daemon=True, name="reap"
        )
        reaper.start()
        if wait:
            reaper.join(timeout + 2)
        return True

    def _reap(self, proc: subprocess.Popen, timeout: float) -> None:
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        with self._lock:
            if self._proc is proc:
                self._proc = None
                self._paused = False
                self._exit_code = proc.returncode
                self._status = STOPPED
        self._append_log("■  Serviço parado.")
        self._safe_emit("status", STOPPED)

    def restart(self) -> str | None:
        self.stop(wait=True)
        return self.start()

    def shutdown(self) -> None:
        """Encerra sem esperar (usado ao fechar o app)."""
        with self._lock:
            proc = self._proc
        if proc is None:
            return
        try:
            if self._paused:
                os.killpg(proc.pid, signal.SIGCONT)
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

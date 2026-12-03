"""Descoberta de servidores locais já em execução (para reconectar ao painel)."""

from __future__ import annotations

import os
import re
import subprocess

LINE_RE = re.compile(
    r"^LISTEN\s+\d+\s+\d+\s+(\S+)\s+\S+\s+users:\(\(\"([^\"]+)\",pid=(\d+)"
)


def _split_address(address: str) -> tuple[str, int]:
    if address.startswith("["):
        host, _, port_text = address.rpartition("]:")
        host = host.lstrip("[")
    else:
        host, _, port_text = address.rpartition(":")
    try:
        return host, int(port_text)
    except ValueError:
        return address, 0


def _url_for(host: str, port: int) -> str:
    if host in ("0.0.0.0", "*", "::", "[::]", ""):
        host = "127.0.0.1"
    if ":" in host:
        return f"http://[{host}]:{port}"
    return f"http://{host}:{port}"


def listening_servers() -> list[dict]:
    """Lista sockets TCP em LISTEN com o PID dono (via ss)."""
    try:
        result = subprocess.run(
            ["ss", "-ltnpH"],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    servers = []
    for line in result.stdout.splitlines():
        match = LINE_RE.search(line)
        if not match:
            continue
        address, process, pid_text = match.groups()
        host, port = _split_address(address)
        if not port:
            continue
        servers.append(
            {
                "pid": int(pid_text),
                "process": process,
                "port": port,
                "host": host,
                "url": _url_for(host, port),
            }
        )
    return servers


def process_cwd(pid: int) -> str | None:
    try:
        return os.readlink(f"/proc/{int(pid)}/cwd")
    except (OSError, ValueError):
        return None


def process_pgid(pid: int) -> int:
    try:
        with open(f"/proc/{int(pid)}/stat", "r", encoding="utf-8") as fh:
            stat = fh.read()
        fields = stat.rsplit(")", 1)[1].split()
        return int(fields[2])  # estado, ppid, pgrp...
    except (OSError, ValueError, IndexError):
        return int(pid)


def process_start_time(pid: int) -> float | None:
    """Momento aproximado em que o processo começou (epoch)."""
    try:
        with open(f"/proc/{int(pid)}/stat", "r", encoding="utf-8") as fh:
            fields = fh.read().rsplit(")", 1)[1].split()
        start_ticks = int(fields[19])  # campo 22 do /proc/pid/stat
        with open("/proc/stat", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("btime "):
                    boot = int(line.split()[1])
                    break
            else:
                return None
        return boot + start_ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def find_running_for_services(services) -> list[dict]:
    """Casa processos que escutam portas com os serviços cadastrados."""
    by_pid: dict[int, dict] = {}
    for server in listening_servers():
        by_pid.setdefault(server["pid"], server)

    found: list[dict] = []
    seen: set[str] = set()
    for service in services:
        if not service.path or service.id in seen:
            continue
        target = os.path.realpath(service.path)
        for pid, server in by_pid.items():
            cwd = process_cwd(pid)
            if not cwd or os.path.realpath(cwd) != target:
                continue
            seen.add(service.id)
            found.append(
                {
                    "service_id": service.id,
                    "pid": pid,
                    "pgid": process_pgid(pid),
                    "port": server["port"],
                    "url": server["url"],
                    "started_at": process_start_time(pid),
                }
            )
            break
    return found

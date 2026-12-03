"""Estado dos serviços que continuam rodando depois que o painel fecha.

Guardamos PID, grupo de processos, URL e um "impressão digital" da linha de
comando para, ao reabrir, reconhecer os processos que ainda estão no ar.
"""

from __future__ import annotations

import json
import os
import tempfile

from .store import config_dir

STATE_FILENAME = "running.json"


def state_path() -> str:
    return os.path.join(config_dir(), STATE_FILENAME)


def save_running(entries: list[dict]) -> None:
    path = state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=os.path.dirname(path), prefix=".running-", suffix=".json"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "services": entries}, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_running() -> list[dict]:
    try:
        with open(state_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    entries = data.get("services") if isinstance(data, dict) else None
    return [item for item in (entries or []) if isinstance(item, dict)]


def clear_running() -> None:
    try:
        os.unlink(state_path())
    except FileNotFoundError:
        pass
    except OSError:
        pass


def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False
    # Um processo zumbi já terminou para todos os efeitos práticos.
    try:
        with open(f"/proc/{int(pid)}/stat", "r", encoding="utf-8") as fh:
            fields = fh.read().rsplit(")", 1)[1].split()
        return bool(fields) and fields[0] != "Z"
    except (OSError, ValueError, IndexError):
        return True


def read_cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as fh:
            raw = fh.read()
    except (OSError, ValueError):
        return ""
    return raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()

"""Persistência simples dos serviços (JSON em $XDG_CONFIG_HOME)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

APP_DIR_NAME = "vertica-devpanel"
CONFIG_FILENAME = "services.json"


def config_dir() -> str:
    """Diretório de configuração do app (respeita XDG e override de testes)."""
    override = os.environ.get("DEVPANEL_CONFIG_DIR")
    if override:
        return override
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return os.path.join(base, APP_DIR_NAME)


def config_path() -> str:
    return os.path.join(config_dir(), CONFIG_FILENAME)


@dataclass
class Service:
    """Um serviço npm registrado no painel."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str = ""
    path: str = ""
    script: str = "dev"
    port: int = 0
    args: str = ""
    kind: str = "npm"
    command: str = ""
    # Notas/credenciais NÃO são persistidas aqui: ficam cifradas no cofre
    # (core/vault.py). O campo serve só de transporte entre editor e janela.
    notes: str = ""
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("notes", None)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Service":
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:10]),
            name=str(data.get("name") or ""),
            path=str(data.get("path") or ""),
            script=str(data.get("script") or "dev"),
            port=int(data.get("port") or 0),
            args=str(data.get("args") or ""),
            kind=str(data.get("kind") or "npm"),
            command=str(data.get("command") or ""),
            created_at=float(data.get("created_at") or time.time()),
        )


class Store:
    """Carrega/salva a lista de serviços com escrita atômica."""

    def __init__(self, path: str | None = None):
        self.path = path or config_path()
        self._lock = threading.Lock()
        self.services: list[Service] = []

    def load(self) -> list[Service]:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            self.services = []
            return self.services
        except (OSError, ValueError):
            self.services = []
            return self.services

        items = raw.get("services") if isinstance(raw, dict) else raw
        services: list[Service] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            service = Service.from_dict(item)
            if service.path:
                services.append(service)

        self.services = services
        return services

    def save(self) -> None:
        with self._lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            payload = {
                "version": 1,
                "services": [s.to_dict() for s in self.services],
            }
            fd, tmp = tempfile.mkstemp(
                dir=os.path.dirname(self.path), prefix=".services-", suffix=".json"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)

    def add(self, service: Service) -> Service:
        self.services.append(service)
        self.save()
        return service

    def remove(self, service_id: str) -> None:
        self.services = [s for s in self.services if s.id != service_id]
        self.save()

    def update(self, service: Service) -> None:
        for i, existing in enumerate(self.services):
            if existing.id == service.id:
                self.services[i] = service
                break
        self.save()

    def get(self, service_id: str) -> Service | None:
        for service in self.services:
            if service.id == service_id:
                return service
        return None

    def find_by_path(self, path: str) -> Service | None:
        normalized = os.path.realpath(path)
        for service in self.services:
            if os.path.realpath(service.path or "") == normalized:
                return service
        return None

"""Utilidades em torno de projetos npm (detecção de binários, scripts etc.)."""

from __future__ import annotations

import glob
import json
import os
import re
import shutil

MANAGERS = ("npm", "pnpm", "yarn", "bun")
LOCKFILES = (
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("bun.lockb", "bun"),
    ("bun.lock", "bun"),
    ("package-lock.json", "npm"),
)

URL_RE = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]|\[::\])"
    r"(?::(\d{2,5}))?(?:/[^\s\"'<>]*)?"
)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")


def _version_key(name: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"[.\-]", name)]


def find_node_bin_dir() -> str | None:
    """Diretório onde está o npm (usado para montar o PATH ao iniciar serviços)."""
    path = find_npm()
    return os.path.dirname(path) if path else None


def find_npm() -> str | None:
    """Encontra o npm mesmo quando o app é aberto pelo menu (sem PATH do nvm)."""
    found = shutil.which("npm")
    if found:
        return found

    home = os.path.expanduser("~")
    candidates: list[str] = []

    nvm_dir = os.path.join(home, ".nvm", "versions", "node")
    if os.path.isdir(nvm_dir):
        for version in sorted(os.listdir(nvm_dir), key=_version_key, reverse=True):
            candidates.append(os.path.join(nvm_dir, version, "bin", "npm"))

    fnm_dir = os.path.join(home, ".local", "share", "fnm", "node-versions")
    if os.path.isdir(fnm_dir):
        candidates.extend(glob.glob(os.path.join(fnm_dir, "*", "installation", "bin", "npm")))

    candidates.extend(
        [
            "/usr/local/bin/npm",
            "/usr/bin/npm",
            "/opt/homebrew/bin/npm",
            os.path.join(home, ".volta", "bin", "npm"),
        ]
    )

    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_manager(name: str) -> str | None:
    """Caminho de um gerenciador (npm, pnpm...), com fallback para o PATH."""
    if not name:
        return None
    if name == "npm":
        return find_npm()
    found = shutil.which(name)
    if found:
        return found
    home = os.path.expanduser("~")
    for candidate in (
        os.path.join(home, ".local", "share", "pnpm", name),
        os.path.join(home, ".bun", "bin", name),
        os.path.join(home, ".volta", "bin", name),
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def read_package_json(path: str) -> dict:
    try:
        with open(os.path.join(path, "package.json"), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read_scripts(path: str) -> dict[str, str]:
    scripts = read_package_json(path).get("scripts") or {}
    if not isinstance(scripts, dict):
        return {}
    return {str(k): str(v) for k, v in scripts.items()}


def read_name(path: str) -> str:
    name = read_package_json(path).get("name")
    return str(name) if name else ""


def detect_manager(path: str) -> str:
    """Detecta o gerenciador pelo campo packageManager ou pelos lockfiles."""
    declared = str(read_package_json(path).get("packageManager") or "")
    if declared:
        manager = declared.split("@", 1)[0].strip().lower()
        if manager in MANAGERS:
            return manager
    for filename, manager in LOCKFILES:
        if os.path.isfile(os.path.join(path, filename)):
            return manager
    return "npm"


def default_script(path: str) -> str:
    scripts = read_scripts(path)
    for candidate in ("dev", "start", "serve", "preview", "dev:api"):
        if candidate in scripts:
            return candidate
    return next(iter(scripts), "")


def clean_line(line: str) -> str:
    return ANSI_RE.sub("", line).rstrip()


def extract_url(line: str) -> str | None:
    match = URL_RE.search(line or "")
    if not match:
        return None
    url = match.group(0)
    url = url.replace("0.0.0.0", "localhost").replace("[::]", "localhost")
    return url.rstrip(".,;)]}")


def port_from_url(url: str | None) -> int | None:
    if not url:
        return None
    try:
        from urllib.parse import urlsplit

        parsed = urlsplit(url)
        if parsed.port:
            return parsed.port
    except ValueError:
        return None
    return None


def port_in_use(port: int) -> bool:
    import socket

    if not port:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.15)
        return sock.connect_ex(("127.0.0.1", int(port))) == 0


def validate_port(value) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return 0
    return port if 1 <= port <= 65535 else 0


def slugify(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "projeto"

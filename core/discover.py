"""Descoberta de projetos npm em uma pasta."""

from __future__ import annotations

import os

from . import npm

SKIP_DIRS = {
    "node_modules",
    ".git",
    "dist",
    "build",
    ".next",
    ".nuxt",
    "coverage",
    ".cache",
    ".venv",
    "venv",
    "vendor",
    "tmp",
    ".turbo",
    ".parcel-cache",
}


def scan_projects(root: str, max_depth: int = 3) -> list[tuple[str, str, str]]:
    """Retorna (pasta, nome, script) para cada package.json com scripts."""
    root = os.path.abspath(root)
    base = root.rstrip(os.sep).count(os.sep)
    found: list[tuple[str, str, str]] = []
    if not os.path.isdir(root):
        return found

    for dirpath, dirnames, filenames in os.walk(root):
        depth = dirpath.rstrip(os.sep).count(os.sep) - base
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
        )
        if depth >= max_depth:
            dirnames[:] = []
        if "package.json" in filenames:
            scripts = npm.read_scripts(dirpath)
            if scripts:
                script = npm.default_script(dirpath)
                name = npm.read_name(dirpath) or os.path.basename(dirpath)
                found.append((dirpath, name, script))

    found.sort(key=lambda item: item[0].lower())
    return found

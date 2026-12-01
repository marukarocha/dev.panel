"""Geração de um projeto Node mínimo usado pelo diálogo 'Criar do zero'."""

from __future__ import annotations

import json
import os

PAGE_TEMPLATE = """<!doctype html>
<html lang="pt-BR">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{slug}</title>
    <style>
      :root {{ color-scheme: light dark; }}
      body {{
        margin: 0; min-height: 100vh; display: grid; place-items: center;
        font-family: system-ui, sans-serif;
        background: radial-gradient(circle at 30% 20%, #1f2a44, #0b0f19 70%);
        color: #eef2ff;
      }}
      main {{ text-align: center; padding: 32px; }}
      h1 {{ font-size: 2rem; margin: 0 0 8px; letter-spacing: -0.03em; }}
      p {{ opacity: .7; margin: 0; }}
    </style>
  </head>
  <body>
    <main>
      <h1>{slug}</h1>
      <p>Servidor no ar. Edite <code>page.html</code> e reinicie o serviço.</p>
    </main>
  </body>
</html>
"""

SERVER_TEMPLATE = """const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const port = Number(process.env.PORT || __PORT__);
const file = path.join(__dirname, 'page.html');

http
  .createServer((req, res) => {
    fs.readFile(file, (err, data) => {
      if (err) {
        res.writeHead(500, { 'Content-Type': 'text/plain; charset=utf-8' });
        res.end('Erro ao ler page.html');
        return;
      }
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(data);
    });
  })
  .listen(port, () => {
    console.log('Local: http://localhost:' + port);
  });
"""


def create_node_project(folder: str, slug: str, port: int) -> None:
    """Cria package.json, page.html e server.js (sem dependências npm)."""
    os.makedirs(folder, exist_ok=True)

    package = {
        "name": slug,
        "version": "0.1.0",
        "private": True,
        "description": "Criado com DevPanel",
        "scripts": {"dev": "node server.js"},
    }
    with open(os.path.join(folder, "package.json"), "w", encoding="utf-8") as fh:
        json.dump(package, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    with open(os.path.join(folder, "page.html"), "w", encoding="utf-8") as fh:
        fh.write(PAGE_TEMPLATE.format(slug=slug))

    with open(os.path.join(folder, "server.js"), "w", encoding="utf-8") as fh:
        fh.write(SERVER_TEMPLATE.replace("__PORT__", str(int(port))))

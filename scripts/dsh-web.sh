#!/usr/bin/env bash
# Inicia a interface web do DeepSeek Harness (DSH) para ser controlada pelo DevPanel.
# Procura o binário `dsh` no PATH e, se necessário, no cache do npx.
set -euo pipefail

if [ -z "${DSH_BIN:-}" ]; then
  DSH_BIN="$(command -v dsh 2>/dev/null || true)"
fi
if [ -z "${DSH_BIN:-}" ]; then
  DSH_BIN="$(ls -t "$HOME"/.npm/_npx/*/node_modules/.bin/dsh 2>/dev/null | head -n1 || true)"
fi
if [ -z "${DSH_BIN:-}" ] || [ ! -x "$DSH_BIN" ]; then
  echo "dsh não encontrado. Rode 'npx @deepseek-ai/dsh web' uma vez." >&2
  exit 1
fi

exec "$DSH_BIN" web --port "${DSH_PORT:-${PORT:-0}}" --no-open "$@"

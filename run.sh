#!/usr/bin/env bash
# Roda o DevPanel direto da pasta do projeto, sem instalar.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$HERE/devpanel.py" "$@"

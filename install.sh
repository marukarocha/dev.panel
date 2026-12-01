#!/usr/bin/env bash
# Instala (ou remove) o DevPanel no menu de aplicativos do usuário.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
LAUNCHER="$BIN_DIR/devpanel"
DESKTOP="$APPS_DIR/io.github.vertica.DevPanel.desktop"
ICON="$ICON_DIR/vertica-devpanel.svg"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$LAUNCHER" "$DESKTOP" "$ICON"
  update-desktop-database "$APPS_DIR" 2>/dev/null || true
  echo "DevPanel removido."
  exit 0
fi

echo "Verificando dependências…"
python3 - <<'PY'
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: F401
print(f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()} · libadwaita OK")
PY

if ! command -v npm >/dev/null 2>&1 && ! ls "$HOME"/.nvm/versions/node/*/bin/npm >/dev/null 2>&1; then
  echo "Aviso: npm não encontrado no PATH — o painel procura no nvm, mas confira o Node.js." >&2
fi

mkdir -p "$BIN_DIR" "$APPS_DIR" "$ICON_DIR"

cat > "$LAUNCHER" <<EOF
#!/usr/bin/env bash
exec python3 "$HERE/devpanel.py" "\$@"
EOF
chmod +x "$LAUNCHER"

install -m 644 "$HERE/icons/hicolor/scalable/apps/vertica-devpanel.svg" "$ICON"

cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=DevPanel
GenericName=Painel de serviços npm
Comment=Inicie, pause e acompanhe servidores npm dos seus projetos
Exec=$LAUNCHER
Icon=vertica-devpanel
Terminal=false
Categories=Development;
Keywords=node;npm;dev;servidor;servidor local;
StartupNotify=true
StartupWMClass=io.github.vertica.DevPanel
EOF

update-desktop-database "$APPS_DIR" 2>/dev/null || true
gtk4-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

echo
echo "DevPanel instalado:"
echo "  comando: $LAUNCHER"
echo "  menu:    DevPanel"
echo
echo "Se ~/.local/bin não estiver no PATH, rode: $LAUNCHER"

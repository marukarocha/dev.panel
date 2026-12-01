#!/usr/bin/env python3
"""DevPanel — painel de serviços npm para Linux (GTK4 + libadwaita)."""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from ui.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

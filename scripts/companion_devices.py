#!/usr/bin/env python3
"""Pair, list and revoke companion-surface devices. See src/companion_surface/cli.py."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.companion_surface.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

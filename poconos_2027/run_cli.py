#!/usr/bin/env python3
"""Direct CLI launcher (no PYTHONPATH needed) for scheduled automations."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

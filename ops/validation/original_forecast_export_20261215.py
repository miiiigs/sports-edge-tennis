"""CLI wrapper for the version-bound original-forecast neutral export adapter."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sports_edge_tennis.validation.original_forecast_export import main

if __name__ == "__main__":
    raise SystemExit(main())

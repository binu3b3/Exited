"""Test package bootstrap: exposes RoutePilot/src and RoutePilot/src/core."""
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parents[1]
for _p in (_ROOT / 'src' / 'core', _ROOT / 'src'):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

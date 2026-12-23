#!/usr/bin/env python3
"""Launcher for `python3 -I` (isolated mode ignores PYTHONPATH and the cwd)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ioneagle_mcp.server import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

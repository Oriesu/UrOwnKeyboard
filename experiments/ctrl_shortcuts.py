#!/usr/bin/env python3
"""Repository entry point for the isolated Ctrl shortcut experiment."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uok_backends.ctrl_shortcuts import *

if __name__ == "__main__":
    main()

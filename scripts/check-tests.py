#!/usr/bin/env python3
"""Run the test suite, optionally treating missing integration coverage as failure."""
import argparse
import sys
import unittest
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-all", action="store_true",
                        help="fail if any test is skipped")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.discover(str(root / "tests")))
    if result.skipped:
        print("Skipped tests:", file=sys.stderr)
        for test, reason in result.skipped:
            print(f"  {test.id()}: {reason}", file=sys.stderr)
    return 0 if result.wasSuccessful() and (not args.require_all or not result.skipped) else 1


if __name__ == "__main__":
    raise SystemExit(main())

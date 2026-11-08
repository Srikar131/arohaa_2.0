"""Write or verify the SHA-256 lock over the contract files.

Usage:
    python packages/shared-schemas/tools/lock.py --write  record the current contract files
    python packages/shared-schemas/tools/lock.py --check  fail if any contract differs from the lock
"""

from __future__ import annotations

import argparse
import sys

from schema_tools.lockfile import diff_against_lock, write_lock
from schema_tools.paths import LOCK_FILE


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="record the current contract files")
    mode.add_argument("--check", action="store_true", help="verify the contract files against the lock")
    arguments = parser.parse_args(argv)

    if arguments.write:
        hashes = write_lock()
        print(f"wrote {LOCK_FILE.name}: {len(hashes)} files locked")
        return 0

    if not LOCK_FILE.is_file():
        print(f"contract lock is missing: {LOCK_FILE}", file=sys.stderr)
        return 1
    differences = diff_against_lock()
    if differences:
        print("contract lock check FAILED:", file=sys.stderr)
        for difference in differences:
            print(f"  {difference.describe()}", file=sys.stderr)
        return 1
    print(f"contract lock check passed: every file matches {LOCK_FILE.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

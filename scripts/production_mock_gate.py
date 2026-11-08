#!/usr/bin/env python3
"""Hook for the production mock gate (SC-117, FR-09, FR-10).

Brief P0-B4 fills this in: it will fail if a production env file enables mocks, if a
production image contains a mock file, or if a class tagged MOCK_PROVIDER_NOT_FOR_PROD is
importable from production code paths. It will also list every mock in place.

Until that brief lands, this script does not check anything. It says so plainly and exits
with its own exit code, so CI reports this step as NOT ENFORCED and never as passed.
"""

from __future__ import annotations

import sys

NOT_ENFORCED_EXIT_CODE = 3


def main() -> int:
    print("PRODUCTION MOCK GATE: NOT ENFORCED")
    print("No production mock gate exists yet. It arrives with brief P0-B4.")
    print("Nothing has been checked, so no conclusion about mocks can be drawn from this step.")
    return NOT_ENFORCED_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main())

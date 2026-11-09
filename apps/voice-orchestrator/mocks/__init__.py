"""Stand-in voice providers tagged MOCK_PROVIDER_NOT_FOR_PROD. Never in a production image (ADR-009).

Importing this package with APP_ENV=production raises immediately, so a mock cannot be loaded in
production even if the code somehow reached a production filesystem.
"""

from __future__ import annotations

import os

if os.environ.get("APP_ENV") == "production":
    raise RuntimeError("MOCK_PROVIDER_NOT_FOR_PROD: mocks must not be imported with APP_ENV=production")

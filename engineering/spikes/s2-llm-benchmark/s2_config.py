"""Constants for the P0-S2 Gemini benchmark. Importing this module also makes `common` importable."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Final

S2_DIR: Final = Path(__file__).resolve().parent
SPIKES_ROOT: Final = S2_DIR.parent
REPO_ROOT: Final = SPIKES_ROOT.parent.parent

if str(SPIKES_ROOT) not in sys.path:
    sys.path.insert(0, str(SPIKES_ROOT))

# Re-exported so the rest of the spike has one import path that cannot run before the line above.
from common import spend_guard  # noqa: E402, F401


def use_utf8_console() -> None:
    """Make printing safe for Telugu and Hindi. A Windows console defaults to a legacy code page."""
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8", errors="replace")


RESULTS_DIR: Final = S2_DIR / "results"
SCHEMA_DIR: Final = REPO_ROOT / "packages" / "shared-schemas" / "json"

#: The only hostname inference traffic may use (FR-02, SC-133).
INFERENCE_HOST: Final = "asia-south1-aiplatform.googleapis.com"
LOCATION: Final = "asia-south1"

#: Probe order and benchmark models (brief P0-S2): the two India candidates and the control.
MODELS: Final = ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash")

SPIKE_NAME: Final = "S2"
SPIKE_LIMIT_INR: Final = Decimal("800")

#: The header plus a spoken clause or two is far below this. A cap bounds the worst-case cost.
MAX_OUTPUT_TOKENS: Final = 512
PROBE_MAX_OUTPUT_TOKENS: Final = 256

#: Per-request timeouts in seconds: bounded so a stuck stream cannot hang the run.
CONNECT_TIMEOUT_S: Final = 15.0
READ_TIMEOUT_S: Final = 60.0
WRITE_TIMEOUT_S: Final = 15.0
POOL_TIMEOUT_S: Final = 15.0

#: Creating an explicit cache is not on the speech path and Google documents no latency for it. The pre-flight
#: run timed out at the 60-second read timeout, so this call gets its own, longer limit.
CACHE_CREATE_READ_TIMEOUT_S: Final = 300.0

#: The benchmark stops a model and cache mode after this many consecutive failed turns.
MAX_CONSECUTIVE_FAILURES: Final = 5
#: 429s are counted separately and allowed for longer, so the rate is measured across the mode. They are
#: not billed and are never retried, and this cap stops a mode that is refused for a long stretch.
MAX_CONSECUTIVE_429S: Final = 30

#: Explicit cache lifetime in seconds. Long enough for a 200-turn run, short enough to expire if the
#: process dies before it can delete the cache.
EXPLICIT_CACHE_TTL_S: Final = 1800

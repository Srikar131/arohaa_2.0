"""Settings and shared imports for the P0-S5 barge-in spike.

Importing this module makes the S3 spike (pricing, spend guard wiring, chunker, audio helpers) and the
verifier's number normalizer importable, so this spike reuses them instead of carrying copies.
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Final

S5_DIR: Final = Path(__file__).resolve().parent
SPIKES_ROOT: Final = S5_DIR.parent
S3_DIR: Final = SPIKES_ROOT / "s3-turn-latency"

for _folder in (S5_DIR, S3_DIR):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import s3_config  # noqa: E402, F401 (puts the S2 spike and the verifier on sys.path)
from s3_config import TOKEN_WORD, normalize_word, spend_guard, tokenize  # noqa: E402, F401

RESULTS_DIR: Final = S5_DIR / "results"

SPIKE_NAME: Final = "S5"
SPIKE_LIMIT_INR: Final = Decimal("200")

SAMPLE_RATE: Final = 8000

#: Doc 02 §4, SC-053 and SC-163: duck to -12 dB within 120 ms of voice energy, decide within 280 ms.
DUCK_DB: Final = -12.0
DUCK_WITHIN_MS: Final = 120.0
DECIDE_WITHIN_MS: Final = 280.0

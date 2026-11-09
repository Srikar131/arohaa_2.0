"""Make the spike importable from its tests. Nothing in these tests uses the network or a vendor."""

import sys
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SPIKE_DIR))

import s5_config  # noqa: E402, F401 (puts the S3 spike and the verifier's normalizer on sys.path)

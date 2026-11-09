"""Make the spike importable from its tests. Nothing in these tests uses the network."""

import sys
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SPIKE_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _s3_bootstrap  # noqa: E402, F401 (puts the S2 spike and the verifier on sys.path)
import s3_config  # noqa: E402, F401

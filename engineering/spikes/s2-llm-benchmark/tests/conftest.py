"""Make the spike's modules importable from its tests. Nothing in these tests uses the network."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

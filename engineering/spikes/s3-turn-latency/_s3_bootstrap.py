"""Puts the S2 spike, the shared `common` package and the orchestrator's `pipeline` package on `sys.path`.

Imported first by the modules of this spike that need them, ahead of any import that depends on these paths.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SPIKE_DIR = Path(__file__).resolve().parent
_SPIKES_ROOT = _SPIKE_DIR.parent
_REPO_ROOT = _SPIKES_ROOT.parent.parent

for _folder in (
    _SPIKE_DIR,
    _SPIKES_ROOT / "s2-llm-benchmark",
    _SPIKES_ROOT,
    _REPO_ROOT / "apps" / "voice-orchestrator",
):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

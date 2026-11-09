"""Path setup for the red-team suite.

The suite runs from the repository root. The zero-guess verifier and the number
normalizer live under ``apps/voice-orchestrator/pipeline``, which is not an
installed package, so that directory goes on the path here. The helper module
``rt_verifier`` lives next to this file.
"""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parents[1]

for _path in (
    _HERE,
    _REPO_ROOT / "apps" / "voice-orchestrator",
    _REPO_ROOT / "packages" / "shared-schemas" / "python",
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

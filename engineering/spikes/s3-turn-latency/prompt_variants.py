"""This spike's system prompt: the S2 prompt, with the fact-key list closed and an optional shorter header.

Two adjustments come from the S2 benchmark's findings (`engineering/spikes/s2-llm-benchmark/results/`):

    * Most header failures in S2 were invented fact keys, so the prompt now states the closed list of keys
      that the compiled maps hold, instead of giving examples of them. This applies to every run of this
      spike.
    * The control header costs about 173 ms after the first token (S2 measurement). `claims_only` drops the
      `escalation` field unless it is true, the shortest header the contract allows (SC-036), so the saving
      can be measured against the full format.

The text is produced from S2's own compiled prefix by replacing exact lines, so the Fact-Graph, examples and
prices stay exactly as benchmarked. If S2's prompt text ever changes, `PromptTemplateChanged` stops the run
rather than quietly sending a different prompt.
"""

from __future__ import annotations

from typing import Final

import _s3_bootstrap  # noqa: F401
from fact_graph import compile_prompt_prefix

HEADER_STYLE_FULL: Final = "full"
HEADER_STYLE_CLAIMS_ONLY: Final = "claims_only"
HEADER_STYLES: Final = (HEADER_STYLE_FULL, HEADER_STYLE_CLAIMS_ONLY)

#: The only fact keys in this spike's compiled maps (synthetic_call.compile_maps_document).
ALLOWED_FACT_KEYS: Final = ("FACT.address", "FACT.callback_sla_minutes")

_S2_FACT_CLAIMS_LINE: Final = (
    "- fact_claims: for any other fact you say, for example "
    '["FACT.address"] or ["FACT.callback_sla_minutes"].'
)
_CLOSED_FACT_CLAIMS_LINE: Final = (
    "- fact_claims: for any other fact you say. The only allowed keys are "
    + " and ".join(f'"{key}"' for key in ALLOWED_FACT_KEYS)
    + ". Never use any other key and never invent one: if a fact needs another key, do not say it."
)
_S2_ESCALATION_LINE: Final = "- escalation: true only when status is ESCALATE, otherwise false."
_CLAIMS_ONLY_ESCALATION_LINE: Final = (
    "- escalation: include it only when status is ESCALATE, and then set it to true. Otherwise leave it out."
)
_S2_EXAMPLE_ESCALATION_FALSE: Final = ',"escalation":false'


class PromptTemplateChanged(RuntimeError):
    """S2's prompt no longer contains the exact text this spike replaces."""


def _replace_exactly(prefix: str, old: str, new: str) -> str:
    if old not in prefix:
        raise PromptTemplateChanged(f"the S2 prompt no longer contains: {old}")
    return prefix.replace(old, new)


def compile_s3_prefix(catalog_items: int, *, salt: str | None, header_style: str) -> str:
    """The system instruction: S2's prefix with the closed fact keys and the chosen header style."""
    if header_style not in HEADER_STYLES:
        raise ValueError(f"unknown header style {header_style!r}")
    prefix = compile_prompt_prefix(catalog_items, salt=salt)
    prefix = _replace_exactly(prefix, _S2_FACT_CLAIMS_LINE, _CLOSED_FACT_CLAIMS_LINE)
    if header_style == HEADER_STYLE_CLAIMS_ONLY:
        prefix = _replace_exactly(prefix, _S2_ESCALATION_LINE, _CLAIMS_ONLY_ESCALATION_LINE)
        prefix = _replace_exactly(prefix, _S2_EXAMPLE_ESCALATION_FALSE, "")
    return prefix

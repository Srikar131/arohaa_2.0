"""Times Gemini's first text on a few identical live-turn requests, to tell a slow vendor from a slow worker.

Run it where the worker runs, with the worker's environment:

    python probe_llm.py /path/to/tenants/arohha/facts.toml --count 8

It is not a pytest module. Each request costs a fraction of a rupee.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time
import uuid
from pathlib import Path

from pipeline.fact_list import read_fact_list
from providers.vertex_gemini import VertexGeminiLlm
from tenant_facts import tenant_facts

from arohha_contracts.providers import (
    LlmContent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    ProviderError,
    ThinkingLevel,
)


async def one(llm: VertexGeminiLlm, model: str, system: str, thinking: ThinkingLevel) -> str:
    request = LlmStreamRequest(
        model=model,
        contents=[LlmContent("user", "[language: te-IN] అసలు మీ దగ్గర ఏం services ఉన్నాయి?")],
        thinking_level=thinking,
        max_output_tokens=400,
        system_instruction=system,
    )
    started = time.perf_counter()
    first: float | None = None
    usage = ""
    try:
        async for event in llm.stream_generate_content(request):
            if isinstance(event, LlmTextDelta) and event.text and first is None:
                first = time.perf_counter() - started
            elif isinstance(event, LlmStreamFinished):
                counts = event.usage
                usage = (
                    f"prompt={counts.prompt_token_count} cached={counts.cached_content_token_count} "
                    f"thoughts={counts.thoughts_token_count} out={counts.candidates_token_count}"
                )
    except ProviderError as error:
        return f"FAILED after {time.perf_counter() - started:.1f} s: {type(error).__name__}: {error}"
    total = time.perf_counter() - started
    return f"first text {first * 1000 if first else -1:.0f} ms, done {total * 1000:.0f} ms, {usage}"


async def main(facts_path: Path, count: int, model: str, thinking: ThinkingLevel, gap: float) -> None:
    compiled = read_fact_list(facts_path)
    facts = tenant_facts(
        compiled.tenant.slug,
        None,
        compiled.maps_document(str(uuid.UUID(int=0)), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
    )
    llm = VertexGeminiLlm.from_environ(os.environ)
    try:
        await llm.warm_up()
        for index in range(count):
            print(
                f"{index + 1:>2} {model} {thinking}: {await one(llm, model, facts.system_instruction, thinking)}"
            )
            await asyncio.sleep(gap)
    finally:
        await llm.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Time Gemini's first text on live-turn requests.")
    parser.add_argument("facts", type=Path)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--model", default="gemini-3.5-flash")
    parser.add_argument("--thinking", default="MINIMAL")
    parser.add_argument("--gap", type=float, default=1.0, help="seconds between requests")
    arguments = parser.parse_args()
    asyncio.run(main(arguments.facts, arguments.count, arguments.model, arguments.thinking, arguments.gap))

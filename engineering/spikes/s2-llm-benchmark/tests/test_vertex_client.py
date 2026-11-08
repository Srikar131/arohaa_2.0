"""The client's region lock, configuration handling, redaction and stream parsing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from s2_config import CACHE_CREATE_READ_TIMEOUT_S, INFERENCE_HOST
from vertex_client import (
    ConfigError,
    Redactor,
    RegionViolation,
    assert_india_host,
    build_request_body,
    create_cached_content,
    delete_cached_content,
    event_text,
    find_env_file,
    generation_config_for,
    list_cached_contents,
    load_vertex_config,
    model_url,
    parse_env_file,
    stream_generate,
)

URL = f"https://{INFERENCE_HOST}/v1/projects/p/locations/asia-south1/publishers/google/models/m:streamGenerateContent?alt=sse"


# ---- region lock --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://aiplatform.googleapis.com/v1/x",  # the global endpoint
        "https://us-central1-aiplatform.googleapis.com/v1/x",
        "https://asia-south2-aiplatform.googleapis.com/v1/x",
        "https://asia-south1-aiplatform.googleapis.com.evil.example/v1/x",
        "https://generativelanguage.googleapis.com/v1/x",
    ],
)
def test_every_other_host_is_refused(url: str) -> None:
    with pytest.raises(RegionViolation):
        assert_india_host(url)


def test_the_india_host_is_allowed() -> None:
    assert_india_host(URL)
    assert model_url("p", "m").startswith(f"https://{INFERENCE_HOST}/")


def test_stream_generate_refuses_a_foreign_host_before_sending() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client, pytest.raises(RegionViolation):
        stream_generate(client, "https://aiplatform.googleapis.com/v1/x", "token", {})
    assert calls == []


# ---- request shape ------------------------------------------------------------------------------


@pytest.mark.parametrize("model", ["gemini-3.5-flash-lite", "gemini-3.5-flash"])
def test_gemini_3_models_set_minimal_thinking_explicitly(model: str) -> None:
    config = generation_config_for(model, 256)
    assert config == {"maxOutputTokens": 256, "thinkingConfig": {"thinkingLevel": "MINIMAL"}}


def test_gemini_2_5_uses_a_zero_thinking_budget_not_a_level() -> None:
    assert generation_config_for("gemini-2.5-flash", 256)["thinkingConfig"] == {"thinkingBudget": 0}


def test_no_generation_config_requests_thoughts_or_a_schema() -> None:
    config = generation_config_for("gemini-3.5-flash", 256)
    text = json.dumps(config)
    assert "includeThoughts" not in text
    assert "responseSchema" not in text
    assert "responseMimeType" not in text


def test_system_text_goes_in_system_instruction() -> None:
    body = build_request_body([{"role": "user"}], {"a": 1}, system_text="rules")
    assert body["systemInstruction"] == {"parts": [{"text": "rules"}]}
    assert "cachedContent" not in body


def test_explicit_cache_requests_omit_the_system_instruction() -> None:
    body = build_request_body([{"role": "user"}], {"a": 1}, cached_content="projects/p/cachedContents/1")
    assert body["cachedContent"] == "projects/p/cachedContents/1"
    assert "systemInstruction" not in body


@pytest.mark.parametrize(("system_text", "cache"), [(None, None), ("rules", "cache")])
def test_exactly_one_prefix_source_is_required(system_text: str | None, cache: str | None) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        build_request_body([], {}, system_text=system_text, cached_content=cache)


# ---- configuration ------------------------------------------------------------------------------


def write_env(folder: Path, body: str) -> Path:
    path = folder / ".env.local"
    path.write_text(body, encoding="utf-8")
    return path


def test_parse_env_file_handles_quotes_comments_and_export(tmp_path: Path) -> None:
    path = write_env(tmp_path, "# comment\nexport A=1\nB=\"two words\"\nC='three'\n\nnot a pair\n")
    assert parse_env_file(path) == {"A": "1", "B": "two words", "C": "three"}


def test_parse_env_file_handles_a_utf16_file(tmp_path: Path) -> None:
    path = tmp_path / ".env.local"
    path.write_bytes("A=1\nB=2\n".encode("utf-16"))
    assert parse_env_file(path) == {"A": "1", "B": "2"}


def test_relative_credentials_path_resolves_against_the_env_folder(tmp_path: Path) -> None:
    secrets = tmp_path / ".secrets"
    secrets.mkdir()
    (secrets / "sa.json").write_text("{}", encoding="utf-8")
    env = write_env(
        tmp_path,
        "GOOGLE_APPLICATION_CREDENTIALS=.secrets/sa.json\n"
        "GOOGLE_VERTEX_PROJECT_ID=synthetic-project\n"
        "GOOGLE_VERTEX_PRIMARY_LOCATION=asia-south1\n",
    )
    config = load_vertex_config(env)
    assert config.credentials_path == (secrets / "sa.json").resolve()
    assert config.project_id == "synthetic-project"


def test_a_location_other_than_mumbai_is_refused_without_echoing_it(tmp_path: Path) -> None:
    (tmp_path / "sa.json").write_text("{}", encoding="utf-8")
    env = write_env(
        tmp_path,
        "GOOGLE_APPLICATION_CREDENTIALS=sa.json\n"
        "GOOGLE_VERTEX_PROJECT_ID=synthetic-project\n"
        "GOOGLE_VERTEX_PRIMARY_LOCATION=us-central1\n",
    )
    with pytest.raises(ConfigError) as caught:
        load_vertex_config(env)
    assert "us-central1" not in str(caught.value)


def test_a_missing_key_is_named_but_no_values_appear(tmp_path: Path) -> None:
    env = write_env(tmp_path, "GOOGLE_VERTEX_PROJECT_ID=synthetic-secret-value\n")
    with pytest.raises(ConfigError) as caught:
        load_vertex_config(env)
    assert "GOOGLE_APPLICATION_CREDENTIALS" in str(caught.value)
    assert "synthetic-secret-value" not in str(caught.value)


def test_an_empty_project_id_is_treated_as_missing(tmp_path: Path) -> None:
    (tmp_path / "sa.json").write_text("{}", encoding="utf-8")
    env = write_env(
        tmp_path,
        "GOOGLE_APPLICATION_CREDENTIALS=sa.json\n"
        "GOOGLE_VERTEX_PROJECT_ID=\n"
        "GOOGLE_VERTEX_PRIMARY_LOCATION=asia-south1\n",
    )
    with pytest.raises(ConfigError, match="GOOGLE_VERTEX_PROJECT_ID"):
        load_vertex_config(env)


def test_find_env_file_walks_up_from_a_nested_folder(tmp_path: Path) -> None:
    env = write_env(tmp_path, "A=1\n")
    nested = tmp_path / "a" / "b" / "c"
    nested.mkdir(parents=True)
    assert find_env_file(nested) == env


# ---- redaction ----------------------------------------------------------------------------------


def test_redactor_removes_identifiers_tokens_and_project_numbers() -> None:
    redactor = Redactor("synthetic-project", "svc@synthetic-project.iam.gserviceaccount.com")
    cleaned = redactor.text(
        "Permission denied on projects/synthetic-project for svc@synthetic-project.iam.gserviceaccount.com "
        "with Bearer ya29.abc-DEF_123 on projects/123456789/x"
    )
    assert "synthetic-project" not in cleaned
    assert "ya29" not in cleaned
    assert "123456789" not in cleaned
    assert "<project-id>" in cleaned
    assert "<service-account-email>" in cleaned


def test_redactor_reaches_nested_structures_and_keys() -> None:
    redactor = Redactor("synthetic-project")
    cleaned = redactor.deep(
        {"synthetic-project": ["x synthetic-project", {"y": "synthetic-project"}], "n": 3}
    )
    assert "synthetic-project" not in json.dumps(cleaned)
    assert cleaned["<project-id>"][0] == "x <project-id>"
    assert cleaned["n"] == 3


# ---- streaming ----------------------------------------------------------------------------------


def sse(*events: dict[str, Any]) -> bytes:
    return "".join(f"data: {json.dumps(event)}\r\n\r\n" for event in events).encode("utf-8")


def text_event(text: str, **extra: Any) -> dict[str, Any]:
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, **extra}]}


USAGE = {
    "promptTokenCount": 8000,
    "candidatesTokenCount": 20,
    "thoughtsTokenCount": 5,
    "totalTokenCount": 8025,
    "trafficType": "ON_DEMAND",
}


def client_returning(status: int, body: bytes, headers: dict[str, str] | None = None) -> httpx.Client:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body, headers=headers)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_stream_is_captured_in_order_with_its_usage() -> None:
    stream = sse(
        {
            **text_event('{"status":"VERIFIED"}\n'),
            "modelVersion": "gemini-3.5-flash-lite-001",
            "responseId": "r1",
        },
        text_event("Hello."),
        {**text_event("", finishReason="STOP"), "usageMetadata": USAGE},
    )
    with client_returning(200, stream, {"x-goog-test": "1"}) as client:
        capture = stream_generate(client, URL, "token", {"contents": []})
    assert capture.status_code == 200
    assert capture.text == '{"status":"VERIFIED"}\nHello.'
    assert len(capture.chunks) == 2
    assert capture.usage_metadata == USAGE
    assert capture.finish_reason == "STOP"
    assert capture.model_version == "gemini-3.5-flash-lite-001"
    assert capture.response_id == "r1"
    assert capture.response_headers["x-goog-test"] == "1"
    assert capture.exception is None


def test_raw_events_are_kept_only_when_asked() -> None:
    stream = sse(text_event("Hi"))
    with client_returning(200, stream) as client:
        assert stream_generate(client, URL, "token", {}).raw_events == []
    with client_returning(200, stream) as client:
        assert len(stream_generate(client, URL, "token", {}, keep_raw_events=True).raw_events) == 1


def test_a_refusal_is_captured_not_raised() -> None:
    body = json.dumps({"error": {"code": 403, "message": "on-demand access is not enabled"}}).encode()
    with client_returning(403, body) as client:
        capture = stream_generate(client, URL, "token", {})
    assert capture.status_code == 403
    assert "on-demand access" in (capture.error_text or "")
    assert capture.chunks == []


def test_an_error_event_inside_the_stream_is_recorded() -> None:
    stream = sse(text_event("Par"), {"error": {"code": 500, "message": "stream failed"}})
    with client_returning(200, stream) as client:
        capture = stream_generate(client, URL, "token", {})
    assert capture.status_code == 200
    assert "stream failed" in (capture.error_text or "")
    assert capture.text == "Par"


def test_an_invalid_event_is_recorded() -> None:
    with client_returning(200, b"data: {not json\r\n\r\n") as client:
        capture = stream_generate(client, URL, "token", {})
    assert capture.exception is not None
    assert "InvalidStreamEvent" in capture.exception


def test_an_event_across_several_data_lines_is_reassembled() -> None:
    event = json.dumps(text_event("Hi"))
    split = len(event) // 2
    body = f"data: {event[:split]}\r\ndata: {event[split:]}\r\n\r\n".encode()
    with client_returning(200, body) as client:
        capture = stream_generate(client, URL, "token", {})
    assert capture.exception is None
    assert capture.text == "Hi"


def test_a_transport_failure_is_captured_and_not_retried() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("no route", request=request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        capture = stream_generate(client, URL, "token", {})
    assert attempts == 1
    assert capture.status_code is None
    assert capture.exception is not None
    assert "ConnectError" in capture.exception


def test_cookies_are_not_stored() -> None:
    with client_returning(200, sse(text_event("Hi")), {"set-cookie": "a=b"}) as client:
        capture = stream_generate(client, URL, "token", {})
    assert "set-cookie" not in capture.response_headers


def test_thought_parts_are_not_speech() -> None:
    event = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "secret reasoning", "thought": True},
                        {"text": "Said aloud"},
                        {"thoughtSignature": "abc"},
                    ]
                }
            }
        ]
    }
    assert event_text(event) == "Said aloud"


def test_empty_events_have_no_text() -> None:
    assert event_text({}) == ""
    assert event_text({"candidates": []}) == ""
    assert event_text({"candidates": [{}]}) == ""


# ---- explicit cache calls -----------------------------------------------------------------------


def test_cache_create_posts_to_the_india_host_with_a_ttl() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "name": "projects/p/locations/asia-south1/cachedContents/9",
                "usageMetadata": {"totalTokenCount": 8000},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = create_cached_content(client, "token", "p", "gemini-3.5-flash", "rules", 1800, "s2-test")
    assert result.elapsed_s >= 0
    assert result.name == "projects/p/locations/asia-south1/cachedContents/9"
    assert result.token_count == 8000
    assert seen[0].url.host == INFERENCE_HOST
    assert json.loads(seen[0].content) == {
        "model": "projects/p/locations/asia-south1/publishers/google/models/gemini-3.5-flash",
        "displayName": "s2-test",
        "systemInstruction": {"parts": [{"text": "rules"}]},
        "ttl": "1800s",
    }


def test_cache_create_gets_a_longer_read_timeout_than_a_turn() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(400, text="no")

    with httpx.Client(transport=httpx.MockTransport(handler), timeout=httpx.Timeout(5.0)) as client:
        create_cached_content(client, "token", "p", "m", "rules", 60, "s2-test")
    assert seen[0].extensions["timeout"]["read"] == CACHE_CREATE_READ_TIMEOUT_S


def test_listing_follows_pages_on_the_india_host() -> None:
    pages = iter(
        [
            {"cachedContents": [{"name": "a", "displayName": "x"}], "nextPageToken": "t"},
            {"cachedContents": [{"name": "b", "displayName": "y"}]},
        ]
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=next(pages))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        items = list_cached_contents(client, "token", "p")
    assert [item["name"] for item in items] == ["a", "b"]
    assert all(request.url.host == INFERENCE_HOST for request in seen)
    assert seen[1].url.params["pageToken"] == "t"


def test_cache_create_failure_returns_the_error() -> None:
    with client_returning(400, b"too small") as client:
        result = create_cached_content(client, "token", "p", "m", "rules", 60, "s2-test")
    assert result.status_code == 400
    assert result.name is None
    assert result.error_text == "too small"


def test_cache_delete_targets_the_india_host() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        status = delete_cached_content(client, "token", "projects/p/locations/asia-south1/cachedContents/9")
    assert status == 200
    assert seen[0].method == "DELETE"
    assert seen[0].url.host == INFERENCE_HOST

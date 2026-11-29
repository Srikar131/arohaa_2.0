"""SSRF-safe business website ingestor that drafts verified Arohha Fact-Graph entries."""

from __future__ import annotations

import asyncio
import http.client
import importlib.util
import ipaddress
import re
import socket
import ssl
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

_PRICE_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.IGNORECASE)
_HOURS_RE = re.compile(
    r"(?:mon|tue|wed|thu|fri|sat|sun|daily|open|hours|timings?)[^\n.]{0,60}"
    r"(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)\s*(?:-|to|\u2013)\s*\d{1,2}(?::\d{2})?\s*(?:am|pm))",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}")


class UnsafeIngestUrlError(ValueError):
    """Raised when an ingestion URL violates SSRF network safety rules."""


@dataclass(frozen=True, slots=True)
class ExtractedWebsiteDraft:
    source_url: str
    title: str
    rendered_with: str
    summary_text: str
    canonical_json: dict[str, Any]
    entity_price_map: dict[str, str]
    hours_map: dict[str, str]
    fact_map: dict[str, str]
    policy_claim_map: dict[str, str]
    item_lexicon: dict[str, list[str]]
    compiled_prompt_prefix: str


class _VisibleTextParser(HTMLParser):
    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg"})

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS:
            self._skip_depth += 1
        elif lower == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif lower == "title":
            self._in_title = False
        elif lower in {"p", "div", "li", "h1", "h2", "h3", "h4", "br", "tr"}:
            self.text_chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        else:
            self.text_chunks.append(cleaned + " ")


async def resolve_public_target(url: str) -> tuple[urllib.parse.SplitResult, str]:
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise UnsafeIngestUrlError("URL must be http:// or https:// with a valid hostname")
    host = parsed.hostname.lower()
    if host in {"localhost", "metadata.google.internal"} or host.endswith(".internal"):
        raise UnsafeIngestUrlError(f"blocked internal hostname: {host}")

    def _resolve() -> list[str]:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]

    try:
        ips = await asyncio.to_thread(_resolve)
    except OSError as err:
        raise UnsafeIngestUrlError(f"cannot resolve hostname {host!r}") from err
    if not ips:
        raise UnsafeIngestUrlError(f"no DNS addresses for {host!r}")
    for ip_str in ips:
        addr = ipaddress.ip_address(ip_str)
        if not addr.is_global or addr.is_multicast or addr.is_unspecified:
            raise UnsafeIngestUrlError(f"URL host {host!r} resolves to non-public IP {ip_str}")
    return parsed, ips[0]


async def validate_public_url(url: str) -> urllib.parse.SplitResult:
    parsed, _ = await resolve_public_target(url)
    return parsed


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection that dials a pre-validated IP while verifying TLS against the hostname."""

    def __init__(self, pinned_ip: str, original_host: str, port: int, timeout: float = 12.0) -> None:
        super().__init__(original_host, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip
        self._original_host = original_host

    def connect(self) -> None:
        sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        context = ssl.create_default_context()
        self.sock = context.wrap_socket(sock, server_hostname=self._original_host)


def _resolve_public_target_sync(url: str) -> tuple[urllib.parse.SplitResult, str]:
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise UnsafeIngestUrlError("URL must be http:// or https:// with a valid hostname")
    host = parsed.hostname.lower()
    if host in {"localhost", "metadata.google.internal"} or host.endswith(".internal"):
        raise UnsafeIngestUrlError(f"blocked internal hostname: {host}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        ips = [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    except OSError as err:
        raise UnsafeIngestUrlError(f"cannot resolve hostname {host!r}") from err
    if not ips:
        raise UnsafeIngestUrlError(f"no DNS addresses for {host!r}")
    for ip_str in ips:
        addr = ipaddress.ip_address(ip_str)
        if not addr.is_global or addr.is_multicast or addr.is_unspecified:
            raise UnsafeIngestUrlError(f"URL host {host!r} resolves to non-public IP {ip_str}")
    return parsed, ips[0]


def _fetch_html_stdlib(url: str, *, pinned_ip: str | None = None) -> str:
    current_url = url
    current_ip = pinned_ip
    for _ in range(4):
        if current_ip is None:
            parsed, current_ip = _resolve_public_target_sync(current_url)
        else:
            parsed = urllib.parse.urlsplit(current_url)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        host_header = f"{host}:{port}" if parsed.port else host

        conn: http.client.HTTPConnection
        if parsed.scheme == "https":
            conn = _PinnedHTTPSConnection(current_ip, host, port, timeout=12.0)
        else:
            conn = http.client.HTTPConnection(current_ip, port, timeout=12.0)
        try:
            conn.request(
                "GET",
                path,
                headers={"Host": host_header, "User-Agent": "ArohhaFactIngestor/1.0 (+https://arohha.in)"},
            )
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                location = resp.getheader("Location")
                if not location:
                    break
                current_url = urllib.parse.urljoin(current_url, location)
                current_ip = None
                continue
            raw = resp.read(512 * 1024)
            return raw.decode("utf-8", errors="replace")
        finally:
            conn.close()
    raise UnsafeIngestUrlError("too many redirects while fetching website")


async def _fetch_html_with_playwright(url: str) -> str | None:
    if importlib.util.find_spec("playwright") is None:
        return None
    try:
        from playwright.async_api import async_playwright  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page()

                async def _guard_route(route: Any) -> None:
                    req_url = str(route.request.url)
                    parsed = urllib.parse.urlsplit(req_url)
                    if parsed.scheme in {"data", "blob"} and not route.request.is_navigation_request():
                        await route.continue_()
                        return
                    try:
                        await validate_public_url(req_url)
                    except UnsafeIngestUrlError:
                        await route.abort("accessdenied")
                        return
                    await route.continue_()

                await page.route("**/*", _guard_route)
                response = await page.goto(url, wait_until="domcontentloaded", timeout=12000)
                if response is not None:
                    await validate_public_url(response.url)
                return str(await page.content())
            finally:
                await browser.close()
    except UnsafeIngestUrlError:
        raise
    except Exception:
        return None


def parse_html_to_fact_draft(
    *, source_url: str, html: str, business_name: str, rendered_with: str
) -> ExtractedWebsiteDraft:
    parser = _VisibleTextParser()
    parser.feed(html)
    title = " ".join(parser.title_parts).strip() or business_name
    raw_text = re.sub(r"\n{2,}", "\n", "".join(parser.text_chunks)).strip()
    lines = [line.strip() for line in raw_text.splitlines() if len(line.strip()) > 3][:80]
    summary = "\n".join(lines[:15])

    entity_price_map: dict[str, str] = {}
    for line in lines:
        match = _PRICE_RE.search(line)
        if match and len(entity_price_map) < 20:
            label = (
                re.sub(_PRICE_RE, "", line).strip(" :-\u2013|")[:64] or f"item_{len(entity_price_map) + 1}"
            )
            entity_price_map[label] = f"INR {match.group(1)}"

    hours_matches = _HOURS_RE.findall(raw_text)
    hours_map: dict[str, str] = {}
    if hours_matches:
        hours_map["business_hours"] = hours_matches[0].strip()

    phones = list(dict.fromkeys(m.strip() for m in _PHONE_RE.findall(raw_text)))
    fact_map: dict[str, str] = {
        "business_name": business_name,
        "website_title": title[:140],
        "source_url": source_url,
    }
    if phones:
        fact_map["public_phone"] = phones[0]
    for idx, line in enumerate(lines[:6], start=1):
        fact_map[f"highlight_{idx}"] = line[:220]

    item_lexicon: dict[str, list[str]] = {key: [key.lower()] for key in list(entity_price_map)[:15]}
    policy_claim_map: dict[str, str] = {
        "grounding": f"Answer strictly from verified facts on {source_url} for {business_name}.",
    }
    canonical_json: dict[str, Any] = {
        "source_url": source_url,
        "title": title,
        "highlights": lines[:12],
        "prices": entity_price_map,
        "hours": hours_map,
        "phones": phones[:3],
    }
    prefix = (
        f"Verified Business Profile: {business_name} ({source_url}).\n"
        + (f"Hours: {hours_map['business_hours']}.\n" if "business_hours" in hours_map else "")
        + (
            "Catalog/Pricing:\n" + "\n".join(f"- {k}: {v}" for k, v in entity_price_map.items()) + "\n"
            if entity_price_map
            else ""
        )
        + "Key Facts:\n"
        + "\n".join(f"- {line}" for line in lines[:8])
    )
    return ExtractedWebsiteDraft(
        source_url=source_url,
        title=title,
        rendered_with=rendered_with,
        summary_text=summary,
        canonical_json=canonical_json,
        entity_price_map=entity_price_map,
        hours_map=hours_map,
        fact_map=fact_map,
        policy_claim_map=policy_claim_map,
        item_lexicon=item_lexicon,
        compiled_prompt_prefix=prefix,
    )


async def ingest_website_url(
    url: str,
    *,
    business_name: str,
    fetcher: Callable[[str], Any] | None = None,
    prefer_browser: bool = True,
) -> ExtractedWebsiteDraft:
    """Validate, fetch (Playwright if installed, else stdlib HTTP), and draft Fact-Graph maps."""
    _, pinned_ip = await resolve_public_target(url)
    rendered_with = "http_html"
    if fetcher is not None:
        html = await fetcher(url)
        rendered_with = "custom_fetcher"
    else:
        browser_html = await _fetch_html_with_playwright(url) if prefer_browser else None
        if browser_html is not None:
            html = browser_html
            rendered_with = "chromium_playwright"
        else:
            html = await asyncio.to_thread(_fetch_html_stdlib, url, pinned_ip=pinned_ip)
    return parse_html_to_fact_draft(
        source_url=url, html=html, business_name=business_name, rendered_with=rendered_with
    )

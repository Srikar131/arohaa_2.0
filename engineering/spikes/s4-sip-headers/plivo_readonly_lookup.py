"""Read-only Plivo lookups for brief P0-S4 (closes the open item in SC-172).

What it does, and all it does:

* ``GET /v1/Account/{auth_id}/`` to see whether the account object exposes a data region or KYC.
* ``GET /v1/Account/{auth_id}/PhoneNumber/Compliance/`` to read KYC application statuses.
* ``GET /v1/Account/{auth_id}/PhoneNumber/`` to search available Indian numbers.

Vendor references, checked 2026-11-08:
* https://www.plivo.com/docs/account/api/account
* https://www.plivo.com/docs/account/api/overview
* https://www.plivo.com/docs/numbers/phone-numbers (the search endpoint, not the rent endpoint)
* https://www.plivo.com/docs/numbers/compliance

Safety properties, each enforced in code below and not only by convention:

* The only HTTP method this file can issue is GET. There is no code path for POST, PUT or DELETE.
* Every request path must match an explicit allow-list, so it cannot reach the number-rental
  endpoint (``POST .../PhoneNumber/{number}/``) or any trunk or call endpoint.
* Redirects are refused, so the Authorization header can never be replayed to another host.
* Credentials are read from the file named on the command line and never leave the process.
  All output passes through ``redact`` and a last check that refuses to write or print anything
  containing a credential.

Usage (Python 3.12, standard library only):

    uv run --python 3.12 python plivo_readonly_lookup.py "D:\\arohaa 2.0 ai\\.env.local" evidence/out.json
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

API_BASE = "https://api.plivo.com"
REQUEST_TIMEOUT_SECONDS = 20
PAUSE_BETWEEN_REQUESTS_SECONDS = 0.25
MAX_REQUESTS = 40

# Paths are relative to /v1/Account/{auth_id}/ and must match one of these exactly.
ALLOWED_RELATIVE_PATHS = (
    re.compile(r""),  # the account object
    re.compile(r"PhoneNumber/"),  # search of available numbers; a number in the path is refused
    re.compile(r"PhoneNumber/Compliance/"),  # list of compliance applications
)

# Query parameters per allowed path. Anything else is refused. `expand` is deliberately absent, so
# the compliance listing can never return the end user's name, address or uploaded documents.
ALLOWED_PARAMS: dict[str, frozenset[str]] = {
    "": frozenset(),
    "PhoneNumber/": frozenset({"country_iso", "type", "pattern", "city", "services", "limit", "offset"}),
    "PhoneNumber/Compliance/": frozenset({"country_iso", "limit", "offset", "status"}),
}

CITY_CODES: dict[str, str] = {
    "040": "Hyderabad",
    "080": "Bengaluru",
    "022": "Mumbai",
    "011": "Delhi",
    "044": "Chennai",
}

# Account fields safe to record. Name, postal address, city, state, balance, auth_id and
# resource_uri are never recorded.
ACCOUNT_FIELDS_TO_RECORD = ("account_type", "billing_mode", "timezone", "auto_recharge")

NUMBER_FIELDS_TO_RECORD = (
    "number",
    "prefix",
    "city",
    "region",
    "country",
    "type",
    "sub_type",
    "voice_enabled",
    "sms_enabled",
    "monthly_rental_rate",
    "setup_rate",
    "voice_rate",
    "restriction",
    "restriction_text",
)


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect could replay the Authorization header to another host, so none is followed."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


@dataclass
class Credentials:
    auth_id: str
    auth_token: str

    def __repr__(self) -> str:
        return "Credentials(<redacted>)"


@dataclass
class Client:
    credentials: Credentials
    requests_made: int = 0
    log: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._opener = urllib.request.build_opener(_RefuseRedirects)

    def redact(self, text: str) -> str:
        return text.replace(self.credentials.auth_id, "<AUTH_ID>").replace(
            self.credentials.auth_token, "<AUTH_TOKEN>"
        )

    def get(self, relative_path: str, params: dict[str, str] | None = None) -> tuple[int, Any]:
        """GET one allowed path. Returns the HTTP status and the parsed JSON body, or text if not JSON."""
        params = params or {}
        if not any(pattern.fullmatch(relative_path) for pattern in ALLOWED_RELATIVE_PATHS):
            raise ValueError(f"path not on the allow-list: {relative_path!r}")
        allowed_names = ALLOWED_PARAMS[relative_path]
        unexpected = set(params) - allowed_names
        if unexpected:
            raise ValueError(f"query parameters not on the allow-list: {sorted(unexpected)}")
        if self.requests_made >= MAX_REQUESTS:
            raise RuntimeError(f"request budget of {MAX_REQUESTS} used up")

        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        url = f"{API_BASE}/v1/Account/{self.credentials.auth_id}/{relative_path}{query}"
        request = urllib.request.Request(url=url, method="GET")  # noqa: S310 - fixed https host above
        basic = base64.b64encode(
            f"{self.credentials.auth_id}:{self.credentials.auth_token}".encode()
        ).decode()
        request.add_header("Authorization", f"Basic {basic}")
        request.add_header("Accept", "application/json")

        self.requests_made += 1
        time.sleep(PAUSE_BETWEEN_REQUESTS_SECONDS)
        started = time.perf_counter()
        try:
            with self._opener.open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                status = response.status
                body_text = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as error:
            status = error.code
            body_text = error.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as error:
            raise RuntimeError(f"network error: {type(error.reason).__name__}") from None
        elapsed_ms = round((time.perf_counter() - started) * 1000)

        redacted_body = self.redact(body_text)
        self.log.append(
            {
                "path": f"/v1/Account/<AUTH_ID>/{relative_path}",
                "params": params,
                "status": status,
                "elapsed_ms": elapsed_ms,
            }
        )
        try:
            return status, json.loads(redacted_body)
        except json.JSONDecodeError:
            return status, redacted_body[:500]


def load_credentials(env_path: Path) -> Credentials:
    wanted = {"PLIVO_AUTH_ID": "", "PLIVO_AUTH_TOKEN": ""}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.*?)\s*$", raw_line)
        if match and match.group(1) in wanted:
            wanted[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    if not wanted["PLIVO_AUTH_ID"] or not wanted["PLIVO_AUTH_TOKEN"]:
        raise SystemExit("PLIVO_AUTH_ID or PLIVO_AUTH_TOKEN is missing from the env file")
    return Credentials(auth_id=wanted["PLIVO_AUTH_ID"], auth_token=wanted["PLIVO_AUTH_TOKEN"])


def error_summary(body: Any) -> Any:
    if isinstance(body, dict):
        return {key: body[key] for key in ("error", "message", "api_id") if key in body}
    return body


def summarise_number(item: dict[str, Any]) -> dict[str, Any]:
    return {name: item.get(name) for name in NUMBER_FIELDS_TO_RECORD if name in item}


def account_lookup(client: Client) -> dict[str, Any]:
    status, body = client.get("")
    result: dict[str, Any] = {"http_status": status}
    if status != 200 or not isinstance(body, dict):
        result["error"] = error_summary(body)
        return result
    result["fields_returned"] = sorted(body.keys())
    result["recorded_values"] = {name: body.get(name) for name in ACCOUNT_FIELDS_TO_RECORD}
    # Anything that smells like a region or KYC indicator is recorded by name and value.
    result["region_or_kyc_fields"] = {
        name: value
        for name, value in body.items()
        if re.search(r"region|kyc|complian|residen|geo|locale|country", name, re.IGNORECASE)
    }
    return result


def compliance_lookup(client: Client) -> dict[str, Any]:
    status, body = client.get("PhoneNumber/Compliance/", {"country_iso": "IN", "limit": "100"})
    result: dict[str, Any] = {"http_status": status}
    if status != 200 or not isinstance(body, dict):
        result["error"] = error_summary(body)
        return result
    meta = body.get("meta", {}) if isinstance(body.get("meta"), dict) else {}
    objects = body.get("objects") or body.get("compliances") or body.get("applications") or []
    result["total_count"] = meta.get("total_count", len(objects) if isinstance(objects, list) else None)
    result["top_level_fields"] = sorted(body.keys())
    applications: list[dict[str, Any]] = []
    if isinstance(objects, list):
        for item in objects:
            if isinstance(item, dict):
                applications.append(
                    {
                        "status": item.get("status"),
                        "number_type": item.get("number_type"),
                        "user_type": item.get("user_type"),
                        "country_iso": item.get("country_iso"),
                        "created_at": item.get("created_at"),
                        "updated_at": item.get("updated_at"),
                        "has_rejection_reason": bool(item.get("rejection_reason")),
                    }
                )
    result["applications"] = applications
    return result


def number_search(client: Client, params: dict[str, str]) -> dict[str, Any]:
    status, body = client.get("PhoneNumber/", params)
    result: dict[str, Any] = {"params": params, "http_status": status}
    if status != 200 or not isinstance(body, dict):
        result["error"] = error_summary(body)
        return result
    meta = body.get("meta", {}) if isinstance(body.get("meta"), dict) else {}
    objects = body.get("objects") or []
    result["total_count"] = meta.get("total_count")
    result["returned"] = len(objects)
    result["sample"] = [summarise_number(item) for item in objects[:5] if isinstance(item, dict)]
    result["numbers_on_page"] = [
        str(item.get("number")) for item in objects if isinstance(item, dict) and item.get("number")
    ]
    return result


def city_results(client: Client) -> dict[str, Any]:
    """Search each STD code. The docs say pattern matches after the country code (415 -> 1415...)."""
    results: dict[str, Any] = {}
    for code, city in CITY_CODES.items():
        national = code.lstrip("0")
        expected_prefix = f"91{national}"
        entry: dict[str, Any] = {"city": city, "expected_prefix": expected_prefix}
        documented_pattern = number_search(
            client, {"country_iso": "IN", "type": "local", "pattern": national, "limit": "20"}
        )
        entry["search_type_local_pattern_national"] = documented_pattern
        numbers = documented_pattern.get("numbers_on_page") or []
        matching = [n for n in numbers if n.startswith(expected_prefix)]
        entry["matching_on_first_page"] = len(matching)
        entry["examples"] = matching[:3]
        if not matching:
            # The documented pattern found nothing, so check the same prefix with the country code
            # and by city name before saying the code has no stock.
            with_country = number_search(
                client,
                {"country_iso": "IN", "type": "local", "pattern": expected_prefix, "limit": "20"},
            )
            entry["search_type_local_pattern_with_country_code"] = with_country
            by_city = number_search(
                client, {"country_iso": "IN", "type": "local", "city": city, "limit": "20"}
            )
            entry["search_type_local_by_city"] = by_city
            other = {}
            for name, res in (("country_code_pattern", with_country), ("by_city", by_city)):
                nums = [n for n in (res.get("numbers_on_page") or []) if n.startswith(expected_prefix)]
                other[name] = {"matching": len(nums), "examples": nums[:3]}
            entry["fallback_search_matches"] = other
        for key in list(entry):
            if key.startswith("search_type") and isinstance(entry[key], dict):
                entry[key].pop("numbers_on_page", None)
        results[code] = entry
    return results


def inventory_overview(client: Client) -> dict[str, Any]:
    """Unfiltered India search, to see what the account is offered at all and how it is typed."""
    overview: dict[str, Any] = {}
    unfiltered = number_search(client, {"country_iso": "IN", "limit": "20"})
    prefixes: dict[str, int] = {}
    for number in unfiltered.get("numbers_on_page") or []:
        prefixes[number[:4]] = prefixes.get(number[:4], 0) + 1
    unfiltered["first_four_digit_prefixes_on_page"] = prefixes
    unfiltered.pop("numbers_on_page", None)
    overview["country_only"] = unfiltered
    for number_type in ("local", "tollfree", "mobile", "national", "fixed"):
        typed = number_search(client, {"country_iso": "IN", "type": number_type, "limit": "20"})
        typed.pop("numbers_on_page", None)
        overview[f"type_{number_type}"] = typed
    return overview


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("env_file", type=Path, help="absolute path of the env file holding the Plivo keys")
    parser.add_argument("output", type=Path, help="where to write the redacted JSON evidence")
    args = parser.parse_args()

    client = Client(credentials=load_credentials(args.env_file))
    report: dict[str, Any] = {
        "checked_on": "2026-11-08",
        "method": "HTTP GET only, allow-listed paths, redirects refused, credentials never recorded",
        "api_base": API_BASE,
    }
    try:
        report["account"] = account_lookup(client)
        report["kyc_compliance_applications_india"] = compliance_lookup(client)
        report["numbers_by_std_code"] = city_results(client)
        report["india_inventory_overview"] = inventory_overview(client)
    except (RuntimeError, ValueError) as error:
        report["aborted"] = str(error)
    report["requests_made"] = client.requests_made
    report["http_log"] = client.log

    text = client.redact(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=False))
    if client.credentials.auth_id in text or client.credentials.auth_token in text:
        raise SystemExit("refusing to write output: a credential value survived redaction")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

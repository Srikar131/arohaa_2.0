"""Native CRM webhook normalizers, signature verification, and <30s Speed-to-Lead dispatch."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

import asyncpg

from arohha_contracts.providers import KeyManagementProvider

CRM_PROVIDERS: frozenset[str] = frozenset(
    {
        "SHOPIFY",
        "WOOCOMMERCE",
        "ZOHO_CRM",
        "LEADSQUARED",
        "FRESHDESK",
        "PRACTO",
        "HEALTHPLIX",
        "GENERIC_WEBHOOK",
        "GOOGLE_SHEETS",
        "WEBSITE_WIDGET",
        "META_LEAD_ADS",
        "INDIAMART",
    }
)

_NON_DIGIT_RE = re.compile(r"[^\d+]")


@dataclass(frozen=True, slots=True)
class NormalizedCrmLead:
    provider: str
    phone_e164: str
    customer_name: str
    call_objective: str
    language_preference: str
    source_lead_id: str | None
    dynamic_session_facts: dict[str, object]


class CrmSignatureError(ValueError):
    """Raised when a CRM webhook fails HMAC verification."""


class CrmPayloadError(ValueError):
    """Raised when a CRM webhook cannot be normalized into a dialable phone number."""


def normalize_indian_phone(raw: str | None) -> str:
    """Normalize local/formatted Indian mobile numbers to E.164 (+91XXXXXXXXXX)."""
    if not raw or not isinstance(raw, str):
        raise CrmPayloadError("missing phone number in CRM payload")
    cleaned = _NON_DIGIT_RE.sub("", raw.strip())
    if cleaned.startswith("+") and len(cleaned) >= 11 and cleaned[1:].isdigit():
        return cleaned
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) == 10 and digits[0] in {"6", "7", "8", "9"}:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0") and digits[1] in {"6", "7", "8", "9"}:
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in {"6", "7", "8", "9"}:
        return f"+{digits}"
    if 10 <= len(digits) <= 15:
        return f"+{digits}"
    raise CrmPayloadError(f"invalid phone number in CRM payload: {raw!r}")


def _first_non_empty(*values: object) -> str | None:
    for v in values:
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _as_map(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _full_name(first: object, last: object, fallback: object = None) -> str:
    parts = [p.strip() for p in (first, last) if isinstance(p, str) and p.strip()]
    if parts:
        return " ".join(parts)
    if isinstance(fallback, str) and fallback.strip():
        return fallback.strip()
    return "Customer"


def verify_crm_hmac(raw_body: bytes, signature_header: str | None, secret: str, provider: str) -> bool:
    """Verify provider-specific HMAC-SHA256 webhook signature (base64 or hex)."""
    if not signature_header or not secret:
        return False
    sig = signature_header.strip()
    mac = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected_b64 = base64.b64encode(mac).decode("ascii")
    expected_hex = mac.hex()
    if provider in {"SHOPIFY", "WOOCOMMERCE"}:
        return hmac.compare_digest(expected_b64, sig) or hmac.compare_digest(expected_hex, sig)
    normalized_sig = sig[7:] if sig.lower().startswith("sha256=") else sig
    return hmac.compare_digest(expected_hex, normalized_sig.lower()) or hmac.compare_digest(expected_b64, sig)


def extract_crm_signature_header(headers: Mapping[str, str], provider: str) -> str | None:
    lowered = {k.lower(): v for k, v in headers.items()}
    if provider == "SHOPIFY":
        return lowered.get("x-shopify-hmac-sha256")
    if provider == "WOOCOMMERCE":
        return lowered.get("x-wc-webhook-signature")
    return (
        lowered.get("x-arohha-signature")
        or lowered.get("x-zoho-webhook-signature")
        or lowered.get("x-leadsquared-signature")
        or lowered.get("x-freshdesk-signature")
        or lowered.get("x-webhook-signature")
        or lowered.get("x-hub-signature-256")
    )


def normalize_crm_payload(
    provider: str, payload: Mapping[str, Any], *, default_language: str = "en-IN"
) -> NormalizedCrmLead:
    """Translate any of the 7 supported CRM webhook shapes into an Arohha lead."""
    upper = provider.upper()
    if upper not in CRM_PROVIDERS:
        raise CrmPayloadError(f"unsupported CRM provider: {provider!r}")

    if upper == "SHOPIFY":
        customer = _as_map(payload.get("customer"))
        shipping = _as_map(payload.get("shipping_address"))
        billing = _as_map(payload.get("billing_address"))
        phone = normalize_indian_phone(
            _first_non_empty(
                payload.get("phone"),
                customer.get("phone"),
                shipping.get("phone"),
                billing.get("phone"),
            )
        )
        name = _full_name(
            customer.get("first_name") or billing.get("first_name"),
            customer.get("last_name") or billing.get("last_name"),
            shipping.get("name"),
        )
        order_name = _first_non_empty(payload.get("name"), payload.get("order_number"))
        total = _first_non_empty(payload.get("total_price"), payload.get("current_total_price"))
        objective = (
            f"Confirm Shopify COD/order {order_name} ({total or 'order'}) and verify delivery address."
            if order_name
            else "Qualify new Shopify store inquiry and assist checkout."
        )
        facts: dict[str, object] = {
            "crm_provider": upper,
            "order_name": order_name or "",
            "total_price": total or "",
            "financial_status": str(payload.get("financial_status") or ""),
            "customer_name": name,
        }
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=objective,
            language_preference=default_language,
            source_lead_id=_first_non_empty(str(payload.get("id") or "")),
            dynamic_session_facts=facts,
        )

    if upper == "WOOCOMMERCE":
        billing = _as_map(payload.get("billing"))
        shipping = _as_map(payload.get("shipping"))
        phone = normalize_indian_phone(
            _first_non_empty(billing.get("phone"), shipping.get("phone"), payload.get("phone"))
        )
        name = _full_name(billing.get("first_name"), billing.get("last_name"))
        order_id = _first_non_empty(str(payload.get("number") or payload.get("id") or ""))
        total = _first_non_empty(str(payload.get("total") or ""))
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=f"Confirm WooCommerce order #{order_id} (INR {total or 'NA'}) and answer queries.",
            language_preference=default_language,
            source_lead_id=order_id,
            dynamic_session_facts={
                "crm_provider": upper,
                "order_id": order_id or "",
                "total": total or "",
                "payment_method": str(payload.get("payment_method_title") or ""),
                "customer_name": name,
            },
        )

    if upper == "ZOHO_CRM":
        data_list = payload.get("data")
        record = _as_map(data_list[0]) if isinstance(data_list, list) and data_list else payload
        phone = normalize_indian_phone(
            _first_non_empty(record.get("Phone"), record.get("Mobile"), record.get("phone"))
        )
        name = _full_name(
            record.get("First_Name"), record.get("Last_Name"), record.get("Full_Name") or record.get("name")
        )
        interest = _first_non_empty(
            record.get("Lead_Source"), record.get("Service_Interest"), record.get("Description")
        )
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=f"Speed-to-lead qualification for Zoho CRM lead ({interest or 'new inquiry'}).",
            language_preference=str(record.get("Preferred_Language") or default_language),
            source_lead_id=_first_non_empty(str(record.get("id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "lead_source": str(record.get("Lead_Source") or ""),
                "company": str(record.get("Company") or ""),
                "customer_name": name,
            },
        )

    if upper == "LEADSQUARED":
        lead = _as_map(payload.get("Current")) or payload
        phone = normalize_indian_phone(
            _first_non_empty(lead.get("Phone"), lead.get("Mobile"), lead.get("phone"))
        )
        name = _full_name(
            lead.get("FirstName") or lead.get("first_name"),
            lead.get("LastName") or lead.get("last_name"),
            lead.get("FullName"),
        )
        course = _first_non_empty(
            lead.get("mx_Course_Interested"), lead.get("mx_Program"), lead.get("Source")
        )
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=(
                f"Immediate counselling & qualification call for LeadSquared prospect "
                f"({course or 'inquiry'})."
            ),
            language_preference=str(lead.get("mx_Preferred_Language") or default_language),
            source_lead_id=_first_non_empty(lead.get("ProspectID"), str(lead.get("id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "program": course or "",
                "lead_stage": str(lead.get("ProspectStage") or ""),
                "customer_name": name,
            },
        )

    if upper == "FRESHDESK":
        ticket = _as_map(payload.get("freshdesk_webhook")) or _as_map(payload.get("ticket")) or payload
        requester = _as_map(payload.get("requester"))
        phone = normalize_indian_phone(
            _first_non_empty(
                ticket.get("ticket_requester_phone"),
                requester.get("phone"),
                ticket.get("phone"),
                payload.get("phone"),
            )
        )
        name = (
            _first_non_empty(ticket.get("ticket_requester_name"), requester.get("name"), ticket.get("name"))
            or "Customer"
        )
        subject = _first_non_empty(ticket.get("ticket_subject"), ticket.get("subject"))
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=f"Follow up on Freshdesk support ticket: {subject or 'customer request'}.",
            language_preference=default_language,
            source_lead_id=_first_non_empty(str(ticket.get("ticket_id") or ticket.get("id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "ticket_subject": subject or "",
                "priority": str(ticket.get("ticket_priority") or ""),
                "customer_name": name,
            },
        )

    if upper == "PRACTO":
        patient = _as_map(payload.get("patient")) or payload
        appt = _as_map(payload.get("appointment")) or payload
        phone = normalize_indian_phone(
            _first_non_empty(patient.get("mobile"), patient.get("phone"), payload.get("phone"))
        )
        name = _first_non_empty(patient.get("name"), payload.get("patient_name")) or "Patient"
        doctor = _first_non_empty(appt.get("doctor_name"), payload.get("doctor_name")) or "the specialist"
        slot = _first_non_empty(appt.get("slot_time"), payload.get("appointment_time")) or "upcoming slot"
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=f"Confirm clinic appointment with {doctor} at {slot}.",
            language_preference=str(patient.get("language") or default_language),
            source_lead_id=_first_non_empty(str(appt.get("id") or payload.get("appointment_id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "doctor_name": doctor,
                "slot_time": slot,
                "customer_name": name,
            },
        )

    if upper == "GENERIC_WEBHOOK":
        phone = normalize_indian_phone(
            _first_non_empty(
                payload.get("phone"),
                payload.get("mobile"),
                payload.get("phone_number"),
                payload.get("customer_phone"),
                payload.get("contact"),
            )
        )
        name = (
            _first_non_empty(
                payload.get("name"),
                payload.get("customer_name"),
                payload.get("full_name"),
                payload.get("lead_name"),
            )
            or "Customer"
        )
        interest = _first_non_empty(
            payload.get("service"),
            payload.get("service_interested"),
            payload.get("interest"),
            payload.get("course"),
            payload.get("product"),
            payload.get("topic"),
        )
        objective = _first_non_empty(
            payload.get("call_objective"),
            payload.get("objective"),
            payload.get("note"),
            payload.get("notes"),
            payload.get("message"),
        ) or (
            f"Follow up immediately on enquiry for {interest}."
            if interest
            else "Follow up on inbound lead webhook."
        )
        lang = _first_non_empty(
            payload.get("language_preference"), payload.get("language"), payload.get("lang")
        )
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=objective,
            language_preference=lang or default_language,
            source_lead_id=_first_non_empty(str(payload.get("lead_id") or payload.get("id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "customer_name": name,
                "interest": interest or "",
                "source_tag": _first_non_empty(payload.get("source"), payload.get("utm_source")) or "webhook",
            },
        )

    if upper == "GOOGLE_SHEETS":
        row = _as_map(payload.get("row")) or _as_map(payload.get("values")) or payload
        phone = normalize_indian_phone(
            _first_non_empty(
                row.get("phone"),
                row.get("Phone"),
                row.get("mobile"),
                row.get("Mobile"),
                row.get("phone_number"),
                payload.get("phone"),
            )
        )
        name = (
            _first_non_empty(
                row.get("name"),
                row.get("Name"),
                row.get("customer_name"),
                row.get("full_name"),
                payload.get("name"),
            )
            or "Customer"
        )
        interest = _first_non_empty(
            row.get("service"),
            row.get("Service"),
            row.get("interest"),
            row.get("note"),
            row.get("Note"),
            row.get("notes"),
            payload.get("note"),
        )
        sheet_name = (
            _first_non_empty(payload.get("sheet_name"), payload.get("spreadsheet_name")) or "Lead Sheet"
        )
        lang = _first_non_empty(
            row.get("language"), payload.get("language_preference"), payload.get("language")
        )
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=(
                f"Call new row from Google Sheet ({sheet_name}): {interest}."
                if interest
                else f"Reach out immediately to new lead added in {sheet_name}."
            ),
            language_preference=lang or default_language,
            source_lead_id=_first_non_empty(str(payload.get("row_id") or payload.get("row_number") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "sheet_name": sheet_name,
                "customer_name": name,
                "interest": interest or "",
            },
        )

    if upper == "WEBSITE_WIDGET":
        phone = normalize_indian_phone(
            _first_non_empty(payload.get("phone"), payload.get("mobile"), payload.get("phone_number"))
        )
        name = (
            _first_non_empty(
                payload.get("name"),
                payload.get("visitor_name"),
                payload.get("full_name"),
                payload.get("customer_name"),
            )
            or "Website Visitor"
        )
        topic = _first_non_empty(
            payload.get("service"), payload.get("product"), payload.get("interest"), payload.get("page_title")
        )
        message = _first_non_empty(payload.get("message"), payload.get("note"), payload.get("query"))
        page_url = _first_non_empty(payload.get("page_url"), payload.get("url")) or ""
        lang = _first_non_empty(payload.get("language"), payload.get("language_preference"))
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=(
                f"Instant website callback for {topic or 'visitor inquiry'}"
                + (f": {message}" if message else ".")
            ),
            language_preference=lang or default_language,
            source_lead_id=_first_non_empty(str(payload.get("session_id") or payload.get("id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "customer_name": name,
                "interest": topic or "",
                "page_url": page_url,
                "utm_source": _first_non_empty(payload.get("utm_source")) or "website",
            },
        )

    if upper == "META_LEAD_ADS":
        mapped_fields: dict[str, str] = {}
        raw_field_data = payload.get("field_data")
        if isinstance(raw_field_data, list):
            for entry in raw_field_data:
                if not isinstance(entry, Mapping):
                    continue
                fname = str(entry.get("name") or "").strip().lower()
                vals = entry.get("values")
                fval = ""
                if isinstance(vals, list) and vals:
                    fval = str(vals[0] or "").strip()
                elif isinstance(entry.get("value"), str):
                    fval = entry["value"].strip()
                if fname and fval:
                    mapped_fields[fname] = fval
        phone = normalize_indian_phone(
            _first_non_empty(
                mapped_fields.get("phone_number"),
                mapped_fields.get("phone"),
                mapped_fields.get("mobile"),
                payload.get("phone_number"),
                payload.get("phone"),
                payload.get("mobile"),
            )
        )
        name = _first_non_empty(
            mapped_fields.get("full_name"),
            mapped_fields.get("name"),
            payload.get("full_name"),
            payload.get("name"),
        ) or _full_name(mapped_fields.get("first_name"), mapped_fields.get("last_name"))
        campaign = _first_non_empty(
            payload.get("campaign_name"), payload.get("ad_name"), payload.get("form_name")
        )
        interest = _first_non_empty(
            mapped_fields.get("service"),
            mapped_fields.get("course"),
            mapped_fields.get("interest"),
            payload.get("note"),
        )
        lang = _first_non_empty(mapped_fields.get("language"), payload.get("language_preference"))
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=(
                "Call Meta Lead Ad respondent"
                + (f" ({campaign})" if campaign else "")
                + (f" interested in {interest}." if interest else " and qualify interest.")
            ),
            language_preference=lang or default_language,
            source_lead_id=_first_non_empty(str(payload.get("leadgen_id") or payload.get("id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "customer_name": name,
                "campaign_name": campaign or "",
                "interest": interest or "",
            },
        )

    if upper == "INDIAMART":
        resp = _as_map(payload.get("RESPONSE")) or payload
        phone = normalize_indian_phone(
            _first_non_empty(
                resp.get("SENDER_MOBILE"),
                resp.get("SENDER_MOBILE_ALT"),
                resp.get("phone"),
                payload.get("mobile"),
            )
        )
        name = (
            _first_non_empty(resp.get("SENDER_NAME"), resp.get("SENDER_COMPANY"), payload.get("name"))
            or "Buyer"
        )
        product = (
            _first_non_empty(resp.get("QUERY_PRODUCT_NAME"), resp.get("SUBJECT"), payload.get("product"))
            or "product enquiry"
        )
        msg = _first_non_empty(resp.get("QUERY_MESSAGE"), payload.get("message"))
        city = _first_non_empty(resp.get("SENDER_CITY"), resp.get("SENDER_STATE"))
        return NormalizedCrmLead(
            provider=upper,
            phone_e164=phone,
            customer_name=name,
            call_objective=(
                f"Respond immediately to IndiaMART buyer enquiry for {product}"
                + (f" from {city}" if city else "")
                + (f": {msg}" if msg else ".")
            ),
            language_preference=str(payload.get("language") or default_language),
            source_lead_id=_first_non_empty(str(resp.get("UNIQUE_QUERY_ID") or payload.get("id") or "")),
            dynamic_session_facts={
                "crm_provider": upper,
                "customer_name": name,
                "product": product,
                "city": city or "",
            },
        )

    # HEALTHPLIX
    patient = _as_map(payload.get("patient")) or payload
    phone = normalize_indian_phone(
        _first_non_empty(patient.get("mobile"), patient.get("phone"), payload.get("mobile"))
    )
    name = _first_non_empty(patient.get("name"), payload.get("patient_name")) or "Patient"
    clinic = _first_non_empty(payload.get("clinic_name"), patient.get("clinic")) or "the clinic"
    visit = _first_non_empty(payload.get("visit_time"), payload.get("followup_date")) or "scheduled visit"
    return NormalizedCrmLead(
        provider=upper,
        phone_e164=phone,
        customer_name=name,
        call_objective=f"Remind and confirm {clinic} consultation / follow-up ({visit}).",
        language_preference=str(patient.get("language") or default_language),
        source_lead_id=_first_non_empty(str(payload.get("visit_id") or payload.get("id") or "")),
        dynamic_session_facts={
            "crm_provider": upper,
            "clinic_name": clinic,
            "visit_time": visit,
            "customer_name": name,
        },
    )


class CrmWebhookService:
    """Loads integration secrets via platform pool, validates HMAC, and triggers <30s Speed-to-Lead."""

    def __init__(
        self,
        platform_database_url: str | None,
        *,
        kms: KeyManagementProvider | None = None,
        lead_dispatch_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self._platform_url = platform_database_url
        self._kms = kms
        self._lead_dispatch_fn = lead_dispatch_fn
        self._pool: asyncpg.Pool | None = None

    async def _get_pool(self) -> asyncpg.Pool | None:
        if self._platform_url is None:
            return None
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self._platform_url, min_size=1, max_size=4)
        return self._pool

    async def _decrypt_secret(
        self, tenant_id: uuid.UUID, provider: str, raw_blob: bytes | None
    ) -> str | None:
        if not raw_blob:
            return None
        if self._kms is not None:
            try:
                plain = await self._kms.decrypt(
                    bytes(raw_blob),
                    encryption_context={
                        "tenant_id": str(tenant_id),
                        "purpose": "crm_webhook_secret",
                        "provider": provider,
                    },
                )
                data = json.loads(plain.decode("utf-8"))
                if isinstance(data, Mapping) and data.get("webhook_secret"):
                    return str(data["webhook_secret"])
            except (ValueError, UnicodeDecodeError, OSError):
                # Fallback to unencrypted dev JSON envelope when KMS wasn't used.
                pass
        # Support UTF-8 JSON credential envelope in dev/staging when KMS wasn't used.
        try:
            parsed = json.loads(bytes(raw_blob).decode("utf-8"))
            if isinstance(parsed, Mapping) and parsed.get("webhook_secret"):
                return str(parsed["webhook_secret"])
        except (ValueError, UnicodeDecodeError):
            pass
        return None

    async def load_integration(
        self, tenant_id: uuid.UUID, provider: str
    ) -> tuple[str, Mapping[str, Any], str | None] | None:
        pool = await self._get_pool()
        if pool is None:
            return None
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT status, config, credentials_encrypted "
                "FROM integrations WHERE tenant_id = $1 AND provider = $2",
                tenant_id,
                provider.upper(),
            )
            if row is None:
                return None
            cfg = row["config"]
            config_map = json.loads(cfg) if isinstance(cfg, str) else dict(cfg or {})
            secret = await self._decrypt_secret(tenant_id, provider.upper(), row["credentials_encrypted"])
            return str(row["status"]), config_map, secret

    async def ingest_webhook(
        self,
        *,
        tenant_id: uuid.UUID,
        provider: str,
        raw_body: bytes,
        headers: Mapping[str, str],
        lead_store: Any,
        authenticated_via_api_key: bool = False,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        upper = provider.upper()
        if upper not in CRM_PROVIDERS:
            raise CrmPayloadError(f"unsupported CRM provider: {provider!r}")

        integration = await self.load_integration(tenant_id, upper)
        config: Mapping[str, Any] = {}
        if integration is not None:
            status, config, secret = integration
            if status != "CONNECTED":
                raise CrmPayloadError(f"integration {upper} is {status}, not CONNECTED")
            if secret:
                sig = extract_crm_signature_header(headers, upper)
                if not verify_crm_hmac(raw_body, sig, secret, upper):
                    raise CrmSignatureError(f"invalid {upper} webhook signature")
            elif not authenticated_via_api_key:
                raise CrmSignatureError(f"integration {upper} has no webhook secret; API key required")
        elif not authenticated_via_api_key:
            raise CrmSignatureError(f"no integration configured for {upper} and no API key supplied")

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as err:
            raise CrmPayloadError("webhook body must be valid JSON") from err
        if not isinstance(payload, Mapping):
            raise CrmPayloadError("webhook body must be a JSON object")

        default_lang = str(config.get("default_language") or "en-IN")
        normalized = normalize_crm_payload(upper, payload, default_language=default_lang)

        raw_agent_id = config.get("agent_id")
        note = normalized.call_objective
        if isinstance(raw_agent_id, str) and raw_agent_id:
            note = f"{note} [agent:{raw_agent_id}]"

        dispatch = self._lead_dispatch_fn or lead_store.add_lead
        lead_payload: dict[str, Any] = {
            "phone": normalized.phone_e164,
            "name": normalized.customer_name,
            "source": upper.lower(),
            "note": note[:500],
            "language_preference": normalized.language_preference,
            "dynamic_session_facts": normalized.dynamic_session_facts,
        }
        if isinstance(raw_agent_id, str) and raw_agent_id.strip():
            lead_payload["agent_id"] = raw_agent_id.strip()
        lead_info = await dispatch(tenant_id, lead_payload)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "accepted": True,
            "provider": upper,
            "lead_id": str(lead_info.get("lead_id") or lead_info.get("call_id") or ""),
            "phone_e164": normalized.phone_e164,
            "sla_target_seconds": 30,
            "speed_to_lead_latency_ms": latency_ms,
        }

    async def aclose(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()

"""Live Razorpay Orders & UPI Autopay adapter (PaymentsProvider)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, Self

from arohha_contracts.provider_gate import ProviderLoadError
from arohha_contracts.providers import (
    RAZORPAY_MAX_NOTE_CHARS,
    RAZORPAY_MAX_NOTES,
    RAZORPAY_MAX_RECEIPT_CHARS,
    RAZORPAY_MINIMUM_ORDER_PAISE,
    UPI_DEBIT_REQUIRES_PIN_ABOVE_PAISE,
    UPI_MANDATE_MAX_PAISE,
    UPI_MANDATE_MIN_PAISE,
    DataResidency,
    MandateDebitRequest,
    MandateDebitResult,
    MandateStatus,
    PaymentOrder,
    PaymentOrderRequest,
    PaymentOrderStatus,
    PaymentWebhookEvent,
    ProviderRejectedError,
    ProviderUnavailableError,
    UpiMandate,
    UpiMandateRequest,
)
from providers.gcp_auth import HttpJsonResponse, http_request

_BASE_URL = "https://api.razorpay.com/v1"


def _require_whole_paise(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ProviderRejectedError(f"{name} must be a non-negative integer number of paise", vendor_code=400)
    return value


class RazorpayPaymentsProvider:
    """Production Razorpay REST API adapter (INR whole paise, HMAC-SHA256 webhooks)."""

    adapter_name: ClassVar[str] = "razorpay"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        key_id: str,
        key_secret: str,
        webhook_secret: str,
        base_url: str = _BASE_URL,
        transport: Callable[..., Any] | None = None,
    ) -> None:
        if not key_id or not key_secret or not webhook_secret:
            raise ProviderLoadError(
                "RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET and RAZORPAY_WEBHOOK_SECRET are required"
            )
        self._key_id = key_id
        self._key_secret = key_secret
        self._webhook_secret = webhook_secret
        self._base_url = base_url.rstrip("/")
        self._transport = transport or http_request
        token = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode("ascii")
        self._auth_header = f"Basic {token}"

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        key_id = environ.get("RAZORPAY_KEY_ID", "").strip()
        key_secret = environ.get("RAZORPAY_KEY_SECRET", "").strip()
        webhook_secret = environ.get("RAZORPAY_WEBHOOK_SECRET", "").strip()
        if (
            not key_id
            or not key_secret
            or not webhook_secret
            or key_id.startswith("<")
            or key_secret.startswith("<")
            or webhook_secret.startswith("<")
        ):
            raise ProviderLoadError(
                "RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, and RAZORPAY_WEBHOOK_SECRET must be set"
            )
        return cls(key_id=key_id, key_secret=key_secret, webhook_secret=webhook_secret)

    async def _request(
        self, method: str, path: str, payload: Mapping[str, object] | None = None
    ) -> dict[str, Any]:
        headers = {"Authorization": self._auth_header, "Accept": "application/json"}
        body: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        resp: HttpJsonResponse = await self._transport(
            method, f"{self._base_url}{path}", headers=headers, body=body
        )
        if resp.status >= 500 or resp.status == 429:
            raise ProviderUnavailableError(
                f"Razorpay upstream error ({resp.status})", vendor_code=resp.status
            )
        if resp.status >= 400:
            raise ProviderRejectedError(f"Razorpay rejected request ({resp.status})", vendor_code=resp.status)
        try:
            data = resp.json()
        except ValueError as err:
            raise ProviderUnavailableError("Razorpay returned invalid JSON") from err
        if not isinstance(data, dict):
            raise ProviderUnavailableError("Razorpay returned non-object JSON")
        return data

    @staticmethod
    def _parse_order(data: Mapping[str, Any]) -> PaymentOrder:
        raw_notes = data.get("notes") or {}
        notes = {str(k): str(v) for k, v in raw_notes.items()} if isinstance(raw_notes, Mapping) else {}
        raw_status = str(data.get("status", "created"))
        typed_status: PaymentOrderStatus = (
            raw_status if raw_status in ("created", "attempted", "paid") else "created"  # type: ignore[assignment]
        )
        return PaymentOrder(
            order_id=str(data["id"]),
            amount_paise=int(data["amount"]),
            amount_paid_paise=int(data.get("amount_paid", 0)),
            amount_due_paise=int(data.get("amount_due", int(data["amount"]))),
            currency=str(data.get("currency", "INR")),
            receipt=str(data.get("receipt", "")),
            status=typed_status,
            attempts=int(data.get("attempts", 0)),
            created_at=int(data.get("created_at", 0)),
            notes=notes,
        )

    async def create_order(self, request: PaymentOrderRequest) -> PaymentOrder:
        amount = _require_whole_paise(request.amount_paise, "amount_paise")
        if amount < RAZORPAY_MINIMUM_ORDER_PAISE:
            raise ProviderRejectedError(
                f"amount must be at least {RAZORPAY_MINIMUM_ORDER_PAISE} paise", vendor_code=400
            )
        if request.currency != "INR":
            raise ProviderRejectedError("only INR is supported", vendor_code=400)
        if not request.receipt or len(request.receipt) > RAZORPAY_MAX_RECEIPT_CHARS:
            raise ProviderRejectedError("receipt must be 1 to 40 characters", vendor_code=400)
        if len(request.notes) > RAZORPAY_MAX_NOTES or any(
            len(k) > RAZORPAY_MAX_NOTE_CHARS or len(v) > RAZORPAY_MAX_NOTE_CHARS
            for k, v in request.notes.items()
        ):
            raise ProviderRejectedError("notes exceed Razorpay limits", vendor_code=400)
        data = await self._request(
            "POST",
            "/orders",
            {
                "amount": amount,
                "currency": "INR",
                "receipt": request.receipt,
                "notes": dict(request.notes),
            },
        )
        return self._parse_order(data)

    async def fetch_order(self, order_id: str) -> PaymentOrder:
        if not order_id:
            raise ProviderRejectedError("order_id is required", vendor_code=400)
        data = await self._request("GET", f"/orders/{order_id}")
        return self._parse_order(data)

    async def create_upi_mandate(self, request: UpiMandateRequest) -> UpiMandate:
        maximum = _require_whole_paise(request.max_amount_paise, "max_amount_paise")
        if not UPI_MANDATE_MIN_PAISE <= maximum <= UPI_MANDATE_MAX_PAISE:
            raise ProviderRejectedError("the mandate amount is outside INR 1 to INR 99,999", vendor_code=400)
        customer = await self._request(
            "POST",
            "/customers",
            {"name": request.customer_reference[:80], "fail_existing": "0"},
        )
        customer_id = str(customer["id"])
        order = await self._request(
            "POST",
            "/orders",
            {
                "amount": maximum,
                "currency": "INR",
                "receipt": request.receipt[:RAZORPAY_MAX_RECEIPT_CHARS],
                "customer_id": customer_id,
                "method": "upi",
                "token": {"max_amount": maximum, "frequency": "as_presented"},
            },
        )
        token_id = str(order.get("token_id") or order["id"])
        raw_status = str(order.get("status", "pending"))
        status: MandateStatus = (
            "confirmed" if raw_status == "paid" else ("cancelled" if raw_status == "cancelled" else "pending")
        )
        return UpiMandate(
            token_id=token_id,
            customer_id=customer_id,
            max_amount_paise=maximum,
            status=status,
        )

    async def charge_upi_mandate(self, request: MandateDebitRequest) -> MandateDebitResult:
        amount = _require_whole_paise(request.amount_paise, "amount_paise")
        if amount < RAZORPAY_MINIMUM_ORDER_PAISE:
            raise ProviderRejectedError(
                f"amount must be at least {RAZORPAY_MINIMUM_ORDER_PAISE} paise", vendor_code=400
            )
        order = await self.create_order(PaymentOrderRequest(amount_paise=amount, receipt=request.receipt))
        recurring = await self._request(
            "POST",
            "/payments/create/recurring",
            {
                "amount": amount,
                "currency": "INR",
                "order_id": order.order_id,
                "token": request.token_id,
                "recurring": "1",
            },
        )
        raw_status = str(recurring.get("status", "")).lower()
        needs_pin = amount > UPI_DEBIT_REQUIRES_PIN_ABOVE_PAISE or raw_status in {
            "created",
            "authorized",
            "pending_customer_approval",
        }
        if raw_status in {"failed"}:
            mapped_status: Any = "failed"
            needs_pin = False
        elif raw_status == "captured" and not needs_pin:
            mapped_status = "captured"
        elif needs_pin:
            mapped_status = "pending_customer_approval"
        else:
            mapped_status = "captured"
        return MandateDebitResult(
            payment_id=str(recurring.get("razorpay_payment_id") or recurring.get("id", "")),
            order_id=order.order_id,
            token_id=request.token_id,
            amount_paise=amount,
            status=mapped_status,
            requires_customer_approval=mapped_status == "pending_customer_approval",
        )

    async def cancel_upi_mandate(self, token_id: str) -> UpiMandate:
        if not token_id:
            raise ProviderRejectedError("token_id is required", vendor_code=400)
        data = await self._request("POST", f"/tokens/{token_id}/cancel", {})
        return UpiMandate(
            token_id=str(data.get("id", token_id)),
            customer_id=str(data.get("customer_id", "")),
            max_amount_paise=int(data.get("max_amount", 0)),
            status="cancelled",
        )

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str | None) -> bool:
        if not signature_header:
            return False
        digest = hmac.new(self._webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(digest, signature_header.strip())

    def parse_webhook(self, raw_body: bytes, event_id_header: str | None) -> PaymentWebhookEvent:
        if not event_id_header:
            raise ProviderRejectedError("missing x-razorpay-event-id", vendor_code=400)
        try:
            body = json.loads(raw_body.decode("utf-8"))
            return PaymentWebhookEvent(
                event_id=event_id_header,
                event=str(body["event"]),
                payload=body["payload"],
            )
        except (ValueError, KeyError, TypeError) as err:
            raise ProviderRejectedError(f"malformed webhook ({type(err).__name__})", vendor_code=400) from err

    async def aclose(self) -> None:
        return None

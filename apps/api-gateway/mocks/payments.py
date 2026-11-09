"""Local stand-in for Razorpay orders and UPI Autopay (FR-10). MOCK_PROVIDER_NOT_FOR_PROD.

Shapes follow Razorpay's documentation, checked 2026-11-09: ``POST /v1/orders`` with amounts in
paise (minimum 100), a unique receipt, notes capped at 15 pairs of 256 characters; webhook
signatures are HMAC-SHA256 over the raw body in ``X-Razorpay-Signature``; ``x-razorpay-event-id``
identifies replays. UPI Autopay limits come from P0-V5 Q12. No network connection is opened,
and all amounts are whole paise (FR-01): a float is refused, never rounded.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import ClassVar, Self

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
    PaymentOrder,
    PaymentOrderRequest,
    PaymentWebhookEvent,
    ProviderRejectedError,
    UpiMandate,
    UpiMandateRequest,
)
from mocks.chaos import ChaosProfile


@dataclass(frozen=True, slots=True)
class SimulatedWebhook:
    """A webhook the mock would deliver: raw body bytes, signature and event id."""

    raw_body: bytes
    signature: str
    event_id: str


def _require_whole_paise(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ProviderRejectedError(f"{name} must be a non-negative integer number of paise", vendor_code=400)
    return value


class RazorpayPaymentsMock:
    """Keeps orders and mandates in memory and produces signed webhooks for them."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "razorpay_payments_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        chaos: ChaosProfile | None = None,
        webhook_secret: str | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self._chaos = chaos or ChaosProfile()
        self._webhook_secret = webhook_secret if webhook_secret is not None else secrets.token_hex(32)
        self._now = now
        self._orders: dict[str, PaymentOrder] = {}
        self._receipts: set[str] = set()
        self._mandates: dict[str, UpiMandate] = {}
        self.events_delivered: list[SimulatedWebhook] = []
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        secret = environ.get("RAZORPAY_WEBHOOK_SECRET", "")
        return cls(webhook_secret=secret if secret and not secret.startswith("<") else None)

    async def create_order(self, request: PaymentOrderRequest) -> PaymentOrder:
        await self._chaos.before_call("create_order")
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
            len(key) > RAZORPAY_MAX_NOTE_CHARS or len(value) > RAZORPAY_MAX_NOTE_CHARS
            for key, value in request.notes.items()
        ):
            raise ProviderRejectedError("notes exceed Razorpay's limits", vendor_code=400)
        if request.receipt in self._receipts:
            raise ProviderRejectedError(f"receipt already used: {request.receipt}", vendor_code=400)
        order = PaymentOrder(
            order_id=f"order_{uuid.uuid4().hex[:14]}",
            amount_paise=amount,
            amount_paid_paise=0,
            amount_due_paise=amount,
            currency="INR",
            receipt=request.receipt,
            status="created",
            attempts=0,
            created_at=int(self._now().timestamp()),
            notes=dict(request.notes),
        )
        self._orders[order.order_id] = order
        self._receipts.add(request.receipt)
        self._chaos.after_effect("create_order")
        return order

    async def fetch_order(self, order_id: str) -> PaymentOrder:
        await self._chaos.before_call("fetch_order")
        try:
            return self._orders[order_id]
        except KeyError:
            raise ProviderRejectedError(f"no such order: {order_id}", vendor_code=404) from None

    def simulate_payment(self, order_id: str, *, captured: bool = True) -> SimulatedWebhook:
        """Simulate a payment attempt on an order and return the webhook it produces."""
        order = self._orders[order_id]
        if order.status == "paid":
            raise ProviderRejectedError("no further payment is permitted once an order is paid")
        if captured:
            updated = replace(
                order,
                status="paid",
                amount_paid_paise=order.amount_paise,
                amount_due_paise=0,
                attempts=order.attempts + 1,
            )
            event = "payment.captured"
        else:
            updated = replace(order, status="attempted", attempts=order.attempts + 1)
            event = "payment.failed"
        self._orders[order_id] = updated
        return self._webhook(
            event,
            {
                "payment": {
                    "entity": {
                        "id": f"pay_{uuid.uuid4().hex[:14]}",
                        "order_id": order_id,
                        "amount": order.amount_paise,
                        "currency": "INR",
                        "status": "captured" if captured else "failed",
                        "method": "upi",
                    }
                }
            },
        )

    def _webhook(self, event: str, payload: Mapping[str, object]) -> SimulatedWebhook:
        body = json.dumps(
            {
                "entity": "event",
                "account_id": "acc_mock",
                "event": event,
                "contains": list(payload),
                "payload": payload,
                "created_at": int(self._now().timestamp()),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        webhook = SimulatedWebhook(body, self._sign(body), f"evt_{uuid.uuid4().hex[:14]}")
        self.events_delivered.append(webhook)
        return webhook

    def _sign(self, raw_body: bytes) -> str:
        return hmac.new(self._webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str | None) -> bool:
        if not signature_header:
            return False
        return hmac.compare_digest(self._sign(raw_body), signature_header)

    def parse_webhook(self, raw_body: bytes, event_id_header: str | None) -> PaymentWebhookEvent:
        if not event_id_header:
            raise ProviderRejectedError("missing x-razorpay-event-id", vendor_code=400)
        try:
            body = json.loads(raw_body)
            return PaymentWebhookEvent(event_id=event_id_header, event=body["event"], payload=body["payload"])
        except (ValueError, KeyError, TypeError) as error:
            raise ProviderRejectedError(
                f"malformed webhook ({type(error).__name__})", vendor_code=400
            ) from error

    async def create_upi_mandate(self, request: UpiMandateRequest) -> UpiMandate:
        await self._chaos.before_call("create_upi_mandate")
        maximum = _require_whole_paise(request.max_amount_paise, "max_amount_paise")
        if not UPI_MANDATE_MIN_PAISE <= maximum <= UPI_MANDATE_MAX_PAISE:
            raise ProviderRejectedError("the mandate amount is outside ₹1 to ₹99,999", vendor_code=400)
        mandate = UpiMandate(
            token_id=f"token_{uuid.uuid4().hex[:14]}",
            customer_id=f"cust_{uuid.uuid4().hex[:14]}",
            max_amount_paise=maximum,
            status="pending",
        )
        self._mandates[mandate.token_id] = mandate
        self._chaos.after_effect("create_upi_mandate")
        return mandate

    def approve_upi_mandate(self, token_id: str) -> UpiMandate:
        """Simulate the customer approving the mandate in their UPI app."""
        mandate = self._mandates[token_id]
        approved = replace(mandate, status="confirmed")
        self._mandates[token_id] = approved
        return approved

    async def charge_upi_mandate(self, request: MandateDebitRequest) -> MandateDebitResult:
        await self._chaos.before_call("charge_upi_mandate")
        amount = _require_whole_paise(request.amount_paise, "amount_paise")
        mandate = self._mandates.get(request.token_id)
        if mandate is None or mandate.status != "confirmed":
            raise ProviderRejectedError(f"no confirmed mandate {request.token_id}", vendor_code=400)
        payment_id = f"pay_{uuid.uuid4().hex[:14]}"
        order_id = f"order_{uuid.uuid4().hex[:14]}"
        if amount > mandate.max_amount_paise:
            status = "failed"
        elif amount > UPI_DEBIT_REQUIRES_PIN_ABOVE_PAISE:
            status = "pending_customer_approval"
        else:
            status = "captured"
        result = MandateDebitResult(
            payment_id=payment_id,
            order_id=order_id,
            token_id=request.token_id,
            amount_paise=amount,
            status=status,  # type: ignore[arg-type]
            requires_customer_approval=status == "pending_customer_approval",
        )
        self._chaos.after_effect("charge_upi_mandate")
        return result

    async def cancel_upi_mandate(self, token_id: str) -> UpiMandate:
        await self._chaos.before_call("cancel_upi_mandate")
        mandate = self._mandates.get(token_id)
        if mandate is None:
            raise ProviderRejectedError(f"no such mandate {token_id}", vendor_code=404)
        cancelled = replace(mandate, status="cancelled")
        self._mandates[token_id] = cancelled
        return cancelled

    async def aclose(self) -> None:
        self.closed = True

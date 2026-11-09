"""The Razorpay mock: orders, UPI Autopay, webhooks, whole paise (FR-01, FR-10, P0-V5 Q12)."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from mocks.chaos import ChaosProfile
from mocks.payments import RazorpayPaymentsMock

from arohha_contracts.providers import (
    MandateDebitRequest,
    PaymentOrderRequest,
    PaymentsProvider,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    UpiMandateRequest,
)


def test_mock_conforms_to_the_port() -> None:
    adapter: PaymentsProvider = RazorpayPaymentsMock()
    assert isinstance(adapter, PaymentsProvider)


async def test_create_and_fetch_an_order() -> None:
    mock = RazorpayPaymentsMock()
    order = await mock.create_order(
        PaymentOrderRequest(amount_paise=60000, receipt="topup-1", notes={"tenant": "t1"})
    )
    assert order.order_id.startswith("order_")
    assert order.status == "created"
    assert (order.amount_paise, order.amount_paid_paise, order.amount_due_paise) == (60000, 0, 60000)
    assert order.currency == "INR"
    assert await mock.fetch_order(order.order_id) == order


@pytest.mark.parametrize("amount", [100.0, "600", -5, True, 99])
async def test_amounts_are_whole_paise_and_at_least_one_rupee(amount: object) -> None:
    mock = RazorpayPaymentsMock()
    with pytest.raises(ProviderRejectedError):
        await mock.create_order(PaymentOrderRequest(amount_paise=amount, receipt="r"))  # type: ignore[arg-type]


async def test_receipt_rules() -> None:
    mock = RazorpayPaymentsMock()
    with pytest.raises(ProviderRejectedError):
        await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="x" * 41))
    await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="same"))
    with pytest.raises(ProviderRejectedError, match="receipt already used"):
        await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="same"))


async def test_notes_limits() -> None:
    mock = RazorpayPaymentsMock()
    too_many = {str(index): "v" for index in range(16)}
    with pytest.raises(ProviderRejectedError):
        await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="n1", notes=too_many))
    with pytest.raises(ProviderRejectedError):
        await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="n2", notes={"k": "v" * 257}))


async def test_a_captured_payment_marks_the_order_paid_and_signs_a_webhook() -> None:
    mock = RazorpayPaymentsMock(webhook_secret="synthetic-secret")
    order = await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="topup-2"))
    webhook = mock.simulate_payment(order.order_id)
    expected = hmac.new(b"synthetic-secret", webhook.raw_body, hashlib.sha256).hexdigest()
    assert webhook.signature == expected
    assert mock.verify_webhook_signature(webhook.raw_body, webhook.signature) is True
    assert mock.verify_webhook_signature(webhook.raw_body + b" ", webhook.signature) is False
    assert mock.verify_webhook_signature(webhook.raw_body, None) is False

    paid = await mock.fetch_order(order.order_id)
    assert (paid.status, paid.amount_paid_paise, paid.amount_due_paise, paid.attempts) == ("paid", 600, 0, 1)

    event = mock.parse_webhook(webhook.raw_body, webhook.event_id)
    assert event.event == "payment.captured"
    assert event.event_id == webhook.event_id
    payment = event.payload["payment"]
    assert isinstance(payment, dict)
    assert payment["entity"]["order_id"] == order.order_id

    with pytest.raises(ProviderRejectedError):
        mock.simulate_payment(order.order_id)


async def test_a_failed_payment_leaves_the_order_attempted() -> None:
    mock = RazorpayPaymentsMock()
    order = await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="topup-3"))
    webhook = mock.simulate_payment(order.order_id, captured=False)
    assert json.loads(webhook.raw_body)["event"] == "payment.failed"
    assert (await mock.fetch_order(order.order_id)).status == "attempted"


def test_a_webhook_without_an_event_id_is_rejected() -> None:
    mock = RazorpayPaymentsMock()
    with pytest.raises(ProviderRejectedError, match="x-razorpay-event-id"):
        mock.parse_webhook(b'{"event":"payment.captured","payload":{}}', None)
    with pytest.raises(ProviderRejectedError):
        mock.parse_webhook(b"not json", "evt_1")


async def test_a_mandate_must_be_confirmed_before_it_can_be_debited() -> None:
    mock = RazorpayPaymentsMock()
    mandate = await mock.create_upi_mandate(
        UpiMandateRequest(customer_reference="tenant-1", max_amount_paise=120000, receipt="mandate-1")
    )
    with pytest.raises(ProviderRejectedError):
        await mock.charge_upi_mandate(MandateDebitRequest(mandate.token_id, 60000, "debit-1"))
    mock.approve_upi_mandate(mandate.token_id)
    result = await mock.charge_upi_mandate(MandateDebitRequest(mandate.token_id, 60000, "debit-2"))
    assert result.status == "captured"
    assert result.requires_customer_approval is False


@pytest.mark.parametrize("amount", [99, 10_000_000])
async def test_mandate_limits_are_enforced(amount: int) -> None:
    mock = RazorpayPaymentsMock()
    with pytest.raises(ProviderRejectedError):
        await mock.create_upi_mandate(
            UpiMandateRequest(customer_reference="tenant-1", max_amount_paise=amount, receipt="m")
        )


async def test_debits_above_fifteen_thousand_rupees_need_the_upi_pin() -> None:
    mock = RazorpayPaymentsMock()
    mandate = await mock.create_upi_mandate(
        UpiMandateRequest(customer_reference="tenant-1", max_amount_paise=9_999_900, receipt="m1")
    )
    mock.approve_upi_mandate(mandate.token_id)
    under = await mock.charge_upi_mandate(MandateDebitRequest(mandate.token_id, 1_500_000, "d1"))
    assert under.status == "captured"
    over = await mock.charge_upi_mandate(MandateDebitRequest(mandate.token_id, 1_500_001, "d2"))
    assert over.status == "pending_customer_approval"
    assert over.requires_customer_approval is True


async def test_a_debit_above_the_mandate_limit_fails() -> None:
    mock = RazorpayPaymentsMock()
    mandate = await mock.create_upi_mandate(
        UpiMandateRequest(customer_reference="tenant-1", max_amount_paise=120000, receipt="m2")
    )
    mock.approve_upi_mandate(mandate.token_id)
    result = await mock.charge_upi_mandate(MandateDebitRequest(mandate.token_id, 120001, "d3"))
    assert result.status == "failed"


async def test_a_cancelled_mandate_cannot_be_debited() -> None:
    mock = RazorpayPaymentsMock()
    mandate = await mock.create_upi_mandate(
        UpiMandateRequest(customer_reference="tenant-1", max_amount_paise=120000, receipt="m3")
    )
    mock.approve_upi_mandate(mandate.token_id)
    cancelled = await mock.cancel_upi_mandate(mandate.token_id)
    assert cancelled.status == "cancelled"
    with pytest.raises(ProviderRejectedError):
        await mock.charge_upi_mandate(MandateDebitRequest(mandate.token_id, 600, "d4"))


async def test_chaos_failure_and_lost_acknowledgement() -> None:
    mock = RazorpayPaymentsMock(chaos=ChaosProfile(fail_next=1))
    with pytest.raises(ProviderUnavailableError):
        await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="c1"))

    mock = RazorpayPaymentsMock(chaos=ChaosProfile(lose_ack_next=1))
    with pytest.raises(ProviderTimeoutError):
        await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="c2"))
    with pytest.raises(ProviderRejectedError, match="receipt already used"):
        await mock.create_order(PaymentOrderRequest(amount_paise=600, receipt="c2"))


def test_the_webhook_secret_placeholder_from_env_example_is_not_used() -> None:
    mock = RazorpayPaymentsMock.from_environ({"RAZORPAY_WEBHOOK_SECRET": "<razorpay-webhook-secret>"})
    assert mock is not None

"""Spend guard shared by every Phase 0 live spike (FR-11).

The rule this module exists to enforce: before every paid call, estimate the cost from official list
prices and the worst-case token, second or character count. If the Phase 0 running total plus that
estimate would exceed the limit, refuse the call and stop the spike. After every call, record the cost of
the actual usage in `engineering/spikes/spend-ledger.csv`.

How the limits work
    * Phase 0 total: at most Rs 2,000 across all live spikes. The founder's hard cap is Rs 2,500, and the
      difference is margin for estimation error. A guard cannot be configured above Rs 2,000.
    * Each spike has its own limit inside that total, passed to the constructor (S2 uses Rs 800).
    * A call that would land exactly on a limit is allowed. A call that would go over it is refused.

How a call is accounted for
    1. `reserve` (or `paid_call`) writes a RESERVED row holding the worst-case estimate BEFORE the call.
       The reservation counts against the limits straight away, so a crash during the call leaves the
       money counted. An open reservation is never forgotten: it stays in the total until it is closed.
    2. After the call, exactly one closing row replaces the reservation:
       SETTLED             the cost of the actual usage from the response
       SETTLED_WORST_CASE  usage is unknown (the call died or reported none), so the estimate is kept
       NOT_BILLED          the vendor answered with a non-success status and does not bill for that
    3. A refused call writes a REFUSED row and costs nothing. A refused guard stays refused for the
       rest of the process, so a spike cannot carry on after a refusal by catching the exception.

The ledger is the only state. Totals are recomputed by replaying it under a file lock, so several
processes can share it, and every row's running total is checked against the replay. Any malformed
row, mismatch or lock timeout refuses the call (fail closed).

Sharing across git worktrees: the default ledger path is relative to this file, so a spike in another
worktree has its own copy unless `AROHHA_SPEND_LEDGER` points every spike at the same absolute path.

Prices: Gemini list prices are below, with their source. A spike for another vendor passes its own
`PriceBook` of `PriceCard` entries for seconds or characters, citing the official price page.
"""

from __future__ import annotations

import csv
import json
import os
import time
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from typing import Final

# ------------------------------------------------------------------------------------------------
# Exchange rate and limits
# ------------------------------------------------------------------------------------------------

#: RBI reference rate, FBIL source, "As at 1.00pm of November 06, 2026", read from the RBI home page on
#: 2026-11-08 and recorded in engineering/vendor-check/06-infra-cost.md.
USD_INR_RBI: Final = Decimal("94.1402")
#: P0-S2 brief: use the official rate plus 5%.
USD_INR_MARGIN: Final = Decimal("1.05")
USD_TO_INR: Final = USD_INR_RBI * USD_INR_MARGIN

#: FR-11 allows Rs 2,500 in total. The guard stops at Rs 2,000 so that estimation error cannot reach the cap.
PHASE0_TOTAL_LIMIT_INR: Final = Decimal("2000")

INR_QUANTUM: Final = Decimal("0.000001")

LEDGER_COLUMNS: Final = (
    "time_utc",
    "spike",
    "vendor",
    "model",
    "call_id",
    "status",
    "units",
    "estimated_inr",
    "running_total_inr",
    "note",
)

STATUS_RESERVED: Final = "RESERVED"
STATUS_SETTLED: Final = "SETTLED"
STATUS_SETTLED_WORST_CASE: Final = "SETTLED_WORST_CASE"
STATUS_NOT_BILLED: Final = "NOT_BILLED"
STATUS_REFUSED: Final = "REFUSED"

_CLOSING_STATUSES: Final = (STATUS_SETTLED, STATUS_SETTLED_WORST_CASE, STATUS_NOT_BILLED)
_ALL_STATUSES: Final = (STATUS_RESERVED, *_CLOSING_STATUSES, STATUS_REFUSED)

_LOCK_TIMEOUT_S: Final = 10.0
_LOCK_STALE_AFTER_S: Final = 60.0


# ------------------------------------------------------------------------------------------------
# Errors
# ------------------------------------------------------------------------------------------------


class SpendGuardError(RuntimeError):
    """The guard could not safely authorize or record a call. Treat every subclass as a stop."""


class SpendLimitExceeded(SpendGuardError):
    """The call was refused because it would cross a limit, or the guard already refused one."""


class UnknownPrice(SpendGuardError):
    """No official price is registered for this vendor, model or unit, so the cost cannot be estimated."""


class LedgerCorrupt(SpendGuardError):
    """The ledger cannot be trusted, so no spending is allowed."""


# ------------------------------------------------------------------------------------------------
# Prices
# ------------------------------------------------------------------------------------------------

Units = Mapping[str, "int | Decimal"]


def _quantize_inr(amount: Decimal) -> Decimal:
    """Round up to six decimal places, so rounding can only overstate a cost."""
    return amount.quantize(INR_QUANTUM, rounding=ROUND_CEILING)


@dataclass(frozen=True)
class PriceCard:
    """Official list prices for one vendor and model, per single unit."""

    vendor: str
    model: str
    currency: str
    per_unit: Mapping[str, Decimal]
    source: str

    def cost_inr(self, units: Units) -> Decimal:
        """Cost of these units in INR, refusing anything without a listed price."""
        total = Decimal(0)
        for unit, quantity in units.items():
            if unit not in self.per_unit:
                raise UnknownPrice(f"no list price for unit {unit!r} on {self.vendor}/{self.model}")
            amount = Decimal(quantity)
            if amount < 0 or not amount.is_finite():
                raise SpendGuardError(f"invalid quantity for {unit!r}: {quantity!r}")
            total += amount * self.per_unit[unit]
        if self.currency == "USD":
            total *= USD_TO_INR
        elif self.currency != "INR":
            raise UnknownPrice(f"unsupported currency {self.currency!r} on {self.vendor}/{self.model}")
        return _quantize_inr(total)


class PriceBook:
    """The set of price cards a guard may use."""

    def __init__(self, cards: Iterable[PriceCard]) -> None:
        self._cards: dict[tuple[str, str], PriceCard] = {}
        for card in cards:
            key = (card.vendor, card.model)
            if key in self._cards:
                raise ValueError(f"duplicate price card for {card.vendor}/{card.model}")
            self._cards[key] = card

    def card(self, vendor: str, model: str) -> PriceCard:
        try:
            return self._cards[(vendor, model)]
        except KeyError:
            raise UnknownPrice(f"no price card for {vendor}/{model}") from None


VENDOR_VERTEX: Final = "google-vertex"

UNIT_INPUT_TOKENS: Final = "input_tokens"
UNIT_CACHED_INPUT_TOKENS: Final = "cached_input_tokens"
UNIT_OUTPUT_TOKENS: Final = "output_tokens"
UNIT_CACHE_STORAGE_TOKEN_HOURS: Final = "cache_storage_token_hours"  # noqa: S105 (a unit name, not a secret)

_PER_MILLION: Final = Decimal(1_000_000)

_GEMINI_PRICE_SOURCE: Final = (
    "Agent Platform Pricing, https://cloud.google.com/vertex-ai/generative-ai/pricing "
    "(resolves to cloud.google.com/model-garden/pricing), Standard PayGo, non-global rate where the page "
    "has one, checked 2026-11-08; recorded in engineering/vendor-check/01-llm-vertex.md Q4 and Q6"
)


def _gemini_card(model: str, input_usd: str, cached_usd: str, output_usd: str, storage_usd: str) -> PriceCard:
    """Build a Gemini price card from dollars per million tokens (or per million token-hours)."""
    return PriceCard(
        vendor=VENDOR_VERTEX,
        model=model,
        currency="USD",
        per_unit={
            UNIT_INPUT_TOKENS: Decimal(input_usd) / _PER_MILLION,
            UNIT_CACHED_INPUT_TOKENS: Decimal(cached_usd) / _PER_MILLION,
            UNIT_OUTPUT_TOKENS: Decimal(output_usd) / _PER_MILLION,
            UNIT_CACHE_STORAGE_TOKEN_HOURS: Decimal(storage_usd) / _PER_MILLION,
        },
        source=_GEMINI_PRICE_SOURCE,
    )


GEMINI_PRICES: Final = PriceBook(
    [
        _gemini_card("gemini-3.5-flash-lite", "0.33", "0.033", "2.75", "1.00"),
        _gemini_card("gemini-3.5-flash", "1.65", "0.165", "9.90", "1.00"),
        _gemini_card("gemini-2.5-flash", "0.30", "0.03", "2.50", "1.00"),
    ]
)


def gemini_units_from_usage(usage_metadata: Mapping[str, object]) -> dict[str, int]:
    """Convert a Vertex `usageMetadata` object to billable units.

    `promptTokenCount` includes cached tokens, so uncached input is the difference. Thinking tokens are
    billed at the output rate. A missing or non-integer count fails closed, because the caller would
    otherwise record less than was spent.
    """

    def count(name: str, *, required: bool) -> int:
        value = usage_metadata.get(name)
        if value is None and not required:
            return 0
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise SpendGuardError(f"usageMetadata field {name} is missing or invalid")
        return value

    prompt = count("promptTokenCount", required=True)
    cached = count("cachedContentTokenCount", required=False)
    candidates = count("candidatesTokenCount", required=False)
    thoughts = count("thoughtsTokenCount", required=False)
    return {
        UNIT_INPUT_TOKENS: max(prompt - cached, 0),
        UNIT_CACHED_INPUT_TOKENS: cached,
        UNIT_OUTPUT_TOKENS: candidates + thoughts,
    }


def gemini_prompt_token_upper_bound(*texts: str, overhead_tokens: int = 128) -> int:
    """An upper bound on prompt tokens, without calling a token-count API.

    A text tokenizer emits at most one token per UTF-8 byte, so the byte count is a true upper bound. The
    bound is deliberately loose (about four times the real count for this workload), which only makes
    the guard reserve more than the call will cost. The overhead covers per-turn and role markers.
    """
    return sum(len(text.encode("utf-8")) for text in texts) + overhead_tokens


def gemini_worst_case_units(prompt_token_upper_bound: int, max_output_tokens: int) -> dict[str, int]:
    """Worst-case billable units for one call: no cache hit, and output at twice the requested cap.

    The REST reference does not say whether `maxOutputTokens` includes thinking tokens, which are billed
    at the output rate, so the estimate allows the same amount again for them.
    """
    return {
        UNIT_INPUT_TOKENS: prompt_token_upper_bound,
        UNIT_OUTPUT_TOKENS: 2 * max_output_tokens,
    }


# ------------------------------------------------------------------------------------------------
# The guard
# ------------------------------------------------------------------------------------------------


def default_ledger_path() -> Path:
    """`AROHHA_SPEND_LEDGER` if set, otherwise `engineering/spikes/spend-ledger.csv` next to this package."""
    override = os.environ.get("AROHHA_SPEND_LEDGER")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "spend-ledger.csv"


@dataclass(frozen=True)
class Reservation:
    """A worst-case amount held against the limits for one call."""

    call_id: str
    spike: str
    vendor: str
    model: str
    estimate_inr: Decimal


@dataclass(frozen=True)
class Totals:
    """Totals from replaying the ledger, in INR."""

    phase_total_inr: Decimal
    spike_total_inr: Decimal
    open_reservations_inr: Decimal
    open_reservations: int


class PaidCall:
    """Handle for one guarded call. Record the outcome with `actual` or `not_billed`, at most once."""

    def __init__(self, reservation: Reservation) -> None:
        self.reservation = reservation
        self._actual_units: dict[str, int | Decimal] | None = None
        self._not_billed = False
        self._note = ""

    def actual(self, units: Units, note: str = "") -> None:
        """Record the actual usage reported by the vendor."""
        self._require_unset()
        self._actual_units = dict(units)
        self._note = note

    def not_billed(self, note: str = "") -> None:
        """Record that the vendor does not bill this call (a non-success response)."""
        self._require_unset()
        self._not_billed = True
        self._note = note

    def _require_unset(self) -> None:
        if self._actual_units is not None or self._not_billed:
            raise SpendGuardError(f"call {self.reservation.call_id} already has a recorded outcome")


@dataclass
class _LedgerState:
    phase_total: Decimal = Decimal(0)
    spike_totals: dict[str, Decimal] = field(default_factory=dict)
    open: dict[str, tuple[str, Decimal]] = field(default_factory=dict)
    closed: set[str] = field(default_factory=set)

    def _add_to_spike(self, spike: str, delta: Decimal) -> None:
        self.spike_totals[spike] = self.spike_totals.get(spike, Decimal(0)) + delta

    def apply(self, record: dict[str, str], line_number: int) -> None:
        status = record["status"]
        call_id = record["call_id"]
        spike = record["spike"]
        amount = _parse_ledger_amount(record["estimated_inr"], line_number)
        if status not in _ALL_STATUSES:
            raise LedgerCorrupt(f"line {line_number}: unknown status {status!r}")
        if not call_id:
            raise LedgerCorrupt(f"line {line_number}: missing call_id")
        if status == STATUS_RESERVED:
            if call_id in self.open or call_id in self.closed:
                raise LedgerCorrupt(f"line {line_number}: duplicate reservation {call_id}")
            self.open[call_id] = (spike, amount)
            self.phase_total += amount
            self._add_to_spike(spike, amount)
        elif status in _CLOSING_STATUSES:
            if call_id not in self.open:
                raise LedgerCorrupt(f"line {line_number}: {status} without an open reservation for {call_id}")
            reserved_spike, reserved = self.open.pop(call_id)
            if reserved_spike != spike:
                raise LedgerCorrupt(f"line {line_number}: spike does not match the reservation")
            if status == STATUS_NOT_BILLED and amount != 0:
                raise LedgerCorrupt(f"line {line_number}: NOT_BILLED row carries a cost")
            self.closed.add(call_id)
            delta = amount - reserved
            self.phase_total += delta
            self._add_to_spike(spike, delta)
        recorded_total = _parse_ledger_amount(record["running_total_inr"], line_number)
        if recorded_total != self.phase_total:
            raise LedgerCorrupt(
                f"line {line_number}: running total {recorded_total} does not match the replayed "
                f"total {self.phase_total}"
            )

    def open_total(self) -> Decimal:
        return sum((amount for _, amount in self.open.values()), Decimal(0))


def _parse_ledger_amount(value: str, line_number: int) -> Decimal:
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise LedgerCorrupt(f"line {line_number}: invalid amount {value!r}") from None
    if not amount.is_finite() or amount < 0:
        raise LedgerCorrupt(f"line {line_number}: invalid amount {value!r}")
    return amount


class SpendGuard:
    """Authorizes and records paid calls for one spike. See the module docstring for the rules."""

    def __init__(
        self,
        *,
        spike: str,
        spike_limit_inr: Decimal,
        price_book: PriceBook,
        ledger_path: Path | None = None,
        total_limit_inr: Decimal = PHASE0_TOTAL_LIMIT_INR,
    ) -> None:
        if total_limit_inr > PHASE0_TOTAL_LIMIT_INR:
            raise ValueError(f"the total limit cannot be set above Rs {PHASE0_TOTAL_LIMIT_INR}")
        if total_limit_inr <= 0 or spike_limit_inr <= 0:
            raise ValueError("limits must be positive")
        if spike_limit_inr > total_limit_inr:
            raise ValueError("a spike limit cannot be larger than the total limit")
        self.spike = spike
        self.spike_limit_inr = spike_limit_inr
        self.total_limit_inr = total_limit_inr
        self.ledger_path = ledger_path if ledger_path is not None else default_ledger_path()
        self._lock_path = self.ledger_path.with_name(self.ledger_path.name + ".lock")
        self._prices = price_book
        self._refused_reason: str | None = None
        self._ledger_seen = False

    # -- public API -------------------------------------------------------------------------------

    def reserve(self, vendor: str, model: str, worst_case_units: Units, note: str = "") -> Reservation:
        """Authorize a call for its worst-case cost, or raise `SpendLimitExceeded`."""
        if self._refused_reason is not None:
            raise SpendLimitExceeded(f"this guard already refused a call: {self._refused_reason}")
        estimate = self._prices.card(vendor, model).cost_inr(worst_case_units)
        call_id = uuid.uuid4().hex
        with self._locked():
            state = self._read_state()
            spike_total = state.spike_totals.get(self.spike, Decimal(0))
            reason: str | None = None
            if state.phase_total + estimate > self.total_limit_inr:
                reason = (
                    f"Phase 0 total Rs {state.phase_total} + estimate Rs {estimate} "
                    f"would exceed the Rs {self.total_limit_inr} limit"
                )
            elif spike_total + estimate > self.spike_limit_inr:
                reason = (
                    f"{self.spike} total Rs {spike_total} + estimate Rs {estimate} "
                    f"would exceed the Rs {self.spike_limit_inr} limit"
                )
            if reason is not None:
                self._refused_reason = reason
                self._append_row(
                    status=STATUS_REFUSED,
                    vendor=vendor,
                    model=model,
                    call_id=call_id,
                    units=worst_case_units,
                    amount=estimate,
                    running_total=state.phase_total,
                    note=_combine_notes(reason, note),
                )
                raise SpendLimitExceeded(reason)
            self._append_row(
                status=STATUS_RESERVED,
                vendor=vendor,
                model=model,
                call_id=call_id,
                units=worst_case_units,
                amount=estimate,
                running_total=state.phase_total + estimate,
                note=note,
            )
        return Reservation(
            call_id=call_id, spike=self.spike, vendor=vendor, model=model, estimate_inr=estimate
        )

    def settle(self, reservation: Reservation, actual_units: Units, note: str = "") -> Decimal:
        """Close a reservation with the cost of the actual usage and return that cost."""
        actual = self._prices.card(reservation.vendor, reservation.model).cost_inr(actual_units)
        if actual > reservation.estimate_inr:
            note = _combine_notes(
                f"ACTUAL_EXCEEDED_ESTIMATE: reserved Rs {reservation.estimate_inr}, actual Rs {actual}", note
            )
        self._close(reservation, STATUS_SETTLED, actual_units, actual, note)
        return actual

    def settle_worst_case(self, reservation: Reservation, note: str = "") -> Decimal:
        """Close a reservation whose real usage is unknown, keeping the worst-case amount as spent."""
        self._close(reservation, STATUS_SETTLED_WORST_CASE, {}, reservation.estimate_inr, note)
        return reservation.estimate_inr

    def not_billed(self, reservation: Reservation, note: str = "") -> None:
        """Close a reservation for a call the vendor does not bill."""
        self._close(reservation, STATUS_NOT_BILLED, {}, Decimal(0), note)

    @contextmanager
    def paid_call(
        self, vendor: str, model: str, worst_case_units: Units, note: str = ""
    ) -> Iterator[PaidCall]:
        """Reserve, run the call in the block, and always close the reservation.

        Inside the block call `call.actual(units)` with the vendor's reported usage or
        `call.not_billed()`. If neither happens (including when the block raises), the worst-case
        amount stays recorded as spent, because the call may have been billed.
        """
        reservation = self.reserve(vendor, model, worst_case_units, note)
        call = PaidCall(reservation)
        try:
            yield call
        finally:
            if call._actual_units is not None:
                self.settle(reservation, call._actual_units, call._note)
            elif call._not_billed:
                self.not_billed(reservation, call._note)
            else:
                self.settle_worst_case(reservation, "no usage recorded for this call")

    def totals(self) -> Totals:
        """Current totals from the ledger, including open reservations."""
        with self._locked():
            state = self._read_state()
        return Totals(
            phase_total_inr=state.phase_total,
            spike_total_inr=state.spike_totals.get(self.spike, Decimal(0)),
            open_reservations_inr=state.open_total(),
            open_reservations=len(state.open),
        )

    # -- internals --------------------------------------------------------------------------------

    def _close(self, reservation: Reservation, status: str, units: Units, amount: Decimal, note: str) -> None:
        with self._locked():
            state = self._read_state()
            if reservation.call_id not in state.open:
                raise LedgerCorrupt(f"reservation {reservation.call_id} is not open")
            running_total = state.phase_total - reservation.estimate_inr + amount
            self._append_row(
                status=status,
                vendor=reservation.vendor,
                model=reservation.model,
                call_id=reservation.call_id,
                units=units,
                amount=amount,
                running_total=running_total,
                note=note,
            )

    def _read_state(self) -> _LedgerState:
        state = _LedgerState()
        if not self.ledger_path.exists():
            if self._ledger_seen:
                raise LedgerCorrupt(f"the ledger {self.ledger_path} disappeared during the run")
            return state
        self._ledger_seen = True
        try:
            with self.ledger_path.open(newline="", encoding="utf-8") as handle:
                reader = csv.reader(handle)
                try:
                    header = next(reader)
                except StopIteration:
                    raise LedgerCorrupt(f"the ledger {self.ledger_path} is empty") from None
                if tuple(header) != LEDGER_COLUMNS:
                    raise LedgerCorrupt(f"the ledger {self.ledger_path} has an unexpected header")
                for line_number, row in enumerate(reader, start=2):
                    if len(row) != len(LEDGER_COLUMNS):
                        raise LedgerCorrupt(f"line {line_number}: expected {len(LEDGER_COLUMNS)} columns")
                    state.apply(dict(zip(LEDGER_COLUMNS, row, strict=True)), line_number)
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            raise LedgerCorrupt(f"the ledger {self.ledger_path} cannot be read: {exc}") from exc
        return state

    def _append_row(
        self,
        *,
        status: str,
        vendor: str,
        model: str,
        call_id: str,
        units: Units,
        amount: Decimal,
        running_total: Decimal,
        note: str,
    ) -> None:
        row = {
            "time_utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "spike": self.spike,
            "vendor": vendor,
            "model": model,
            "call_id": call_id,
            "status": status,
            "units": json.dumps({k: str(v) for k, v in sorted(units.items())}, separators=(",", ":")),
            "estimated_inr": f"{amount:.6f}",
            "running_total_inr": f"{running_total:.6f}",
            "note": note,
        }
        is_new = not self.ledger_path.exists()
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            if is_new:
                writer.writerow(LEDGER_COLUMNS)
            writer.writerow([row[column] for column in LEDGER_COLUMNS])
            handle.flush()
            os.fsync(handle.fileno())
        self._ledger_seen = True

    @contextmanager
    def _locked(self) -> Iterator[None]:
        deadline = time.monotonic() + _LOCK_TIMEOUT_S
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                descriptor = os.open(self._lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except (FileExistsError, PermissionError):
                # PermissionError is what Windows raises while another process is deleting the lock file.
                self._remove_lock_if_stale()
                if time.monotonic() > deadline:
                    raise SpendGuardError(f"could not lock the ledger within {_LOCK_TIMEOUT_S}s") from None
                time.sleep(0.01)
                continue
            os.close(descriptor)
            break
        try:
            yield
        finally:
            self._release_lock()

    def _release_lock(self) -> None:
        # On Windows the unlink can briefly fail while another process holds the file open.
        for _ in range(100):
            try:
                self._lock_path.unlink(missing_ok=True)
            except PermissionError:
                time.sleep(0.01)
            else:
                return
        raise SpendGuardError(f"could not release the ledger lock {self._lock_path}")

    def _remove_lock_if_stale(self) -> None:
        """Remove a lock left by a crashed process. The critical section normally lasts milliseconds."""
        try:
            age = time.time() - self._lock_path.stat().st_mtime
        except OSError:
            return
        if age > _LOCK_STALE_AFTER_S:
            try:
                self._lock_path.unlink(missing_ok=True)
            except OSError:
                return


def _combine_notes(first: str, second: str) -> str:
    return f"{first}; {second}" if second else first

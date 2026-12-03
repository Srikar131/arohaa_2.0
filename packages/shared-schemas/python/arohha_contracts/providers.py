"""Typed ports for every external vendor (ADR-009, FR-02, FR-09, FR-10).

Each ``Protocol`` below is one port. Real adapters (Sprint 1 and 2) and the local stand-ins in
``apps/*/mocks/`` implement these and nothing else, so the voice pipeline and the control plane never
see a vendor SDK directly. The shapes follow the vendors' real APIs:

* LLM streaming: Vertex AI ``streamGenerateContent`` in ``asia-south1``
  (engineering/vendor-check/01-llm-vertex.md, engineering/spikes/s2-llm-benchmark/vertex_client.py).
* Streaming ASR and TTS: Sarvam realtime speech-to-text and Bulbul (02-speech.md). Cartesia has its
  own adapter under the scoped FR-08 exception and is never a failover path (SC-145, SC-151).
* Noise suppression and turn detection: Krisp VIVA and Smart Turn v3.2 (03-realtime-media.md, Q8, Q9).
* SIP and telephony control: LiveKit SIP and Plivo Zentrunk (03-realtime-media.md, 04-telecom.md).
* WhatsApp: the Cloud API send, webhook-signing and status shapes. Checked 2026-11-09:
  https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-phone-number/message-api
  https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint
  https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status
  https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-reply-buttons-messages
* Payments: the Razorpay Orders API, webhook validation and UPI Autopay. Checked 2026-11-09:
  https://razorpay.com/docs/api/orders/create/
  https://razorpay.com/docs/webhooks/validate-test/
  https://razorpay.com/docs/payments/payment-gateway/s2s-integration/recurring-payments/upi/?preferred-country=IN
* DLT and DND lookup: scrubbing is done on the Access Provider's DLT platform, not by the sender
  (05-regulatory.md Q3), so this port models a preference check through an operator integration.
* Object storage and key management: S3 and KMS in ``ap-south-1``. Checked 2026-11-09:
  https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html
  https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-keys.html
  https://docs.aws.amazon.com/kms/latest/APIReference/API_GenerateDataKey.html
  https://docs.aws.amazon.com/kms/latest/APIReference/API_ScheduleKeyDeletion.html

Types here are plain dataclasses so the ports stay free of vendor SDK types. WhatsApp reuses the
generated ``whatsapp-cards.v1`` contract models because those cards are the frozen payloads.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Final, Literal, Protocol, Self, runtime_checkable

from arohha_contracts.generated.whatsapp_cards_v1 import (
    CustomerConfirmation,
    MissedCallCard,
    NeedsYouOwnerCard,
    OwnerReply,
    PostCallSummaryCard,
    WalletAlertCard,
)


class ProviderPort(StrEnum):
    """One vendor-facing capability. ``get_provider`` resolves exactly one adapter per port."""

    LLM_STREAMING = "llm_streaming"
    STREAMING_ASR = "streaming_asr"
    STREAMING_TTS = "streaming_tts"
    NOISE_AND_TURN = "noise_and_turn"
    TELEPHONY_CONTROL = "telephony_control"
    WHATSAPP = "whatsapp"
    PAYMENTS = "payments"
    DLT_DND_LOOKUP = "dlt_dnd_lookup"
    OBJECT_STORAGE = "object_storage"
    KEY_MANAGEMENT = "key_management"


class DataResidency(StrEnum):
    """Where an adapter's data physically goes (FR-02, SC-145)."""

    INDIA = "INDIA"
    # Cartesia's default endpoint routes to the closest region and does not guarantee India.
    UNVERIFIED_OUTSIDE_INDIA = "UNVERIFIED_OUTSIDE_INDIA"


class ProviderError(RuntimeError):
    """A vendor call failed. ``retryable`` tells the circuit breaker whether a retry can help."""

    retryable: ClassVar[bool] = False

    def __init__(self, message: str, *, vendor_code: str | int | None = None) -> None:
        super().__init__(message)
        self.vendor_code = vendor_code


class ProviderUnavailableError(ProviderError):
    """HTTP 5xx, a dropped WebSocket, connection refused. Counted by the circuit breaker."""

    retryable: ClassVar[bool] = True


class ProviderRateLimitedError(ProviderError):
    """HTTP 429 or a rejected connection (Sarvam close code 1003). Never answered with global routing."""

    retryable: ClassVar[bool] = True


class ProviderTimeoutError(ProviderError):
    """The vendor did not answer in time."""

    retryable: ClassVar[bool] = True


class ProviderRejectedError(ProviderError):
    """The request was refused for being wrong (HTTP 4xx, close code 4000). Retrying cannot help."""


class ProviderDataResidencyError(ProviderRejectedError):
    """The request would have left India (FR-02). Refused before anything is sent."""


class ProviderAdapter(Protocol):
    """What every adapter, real or mock, exposes to the gate and to the apps."""

    @property
    def adapter_name(self) -> str: ...

    @property
    def residency(self) -> DataResidency: ...

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        """Build the adapter from the process environment. A missing setting raises here, at start-up."""
        ...

    async def aclose(self) -> None:
        """Release connections when the application stops."""
        ...


# ---------------------------------------------------------------------------------------------------
# LLM streaming: Vertex AI streamGenerateContent (SC-133, SC-135, SC-162).
# ---------------------------------------------------------------------------------------------------

VERTEX_INDIA_LOCATION: Final = "asia-south1"

# Gemini models available in India (P0-V1): only these two are live in asia-south1 as of 2026-11-08.
VERTEX_INDIA_MODELS: Final = frozenset({"gemini-3.5-flash", "gemini-3.5-flash-lite"})

# A cache smaller than this is rejected (P0-V1 summary point 6, for both 3.5 Flash and Flash-Lite).
VERTEX_MINIMUM_CACHE_TOKENS: Final = 4096

LlmRole = Literal["user", "model"]
ThinkingLevel = Literal["MINIMAL", "LOW", "MEDIUM", "HIGH"]
LlmFinishReason = Literal[
    "STOP",
    "MAX_TOKENS",
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MALFORMED_FUNCTION_CALL",
    "OTHER",
]


@dataclass(frozen=True, slots=True)
class LlmContent:
    """One conversation turn (``contents[]``). ``thought_signature`` is returned to the model on replay."""

    role: LlmRole
    text: str
    thought_signature: str | None = None


@dataclass(frozen=True, slots=True)
class LlmToolDeclaration:
    """A function the model may call (``tools[].functionDeclarations[]``)."""

    name: str
    description: str
    parameters_json_schema: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class LlmStreamRequest:
    """One live-call turn in plain-text mode.

    ``responseSchema``, ``includeThoughts``, grounding and the global endpoint do not exist here on
    purpose (SC-133, SC-135). Exactly one of ``system_instruction`` and ``cached_content`` is set,
    because an explicit cache already holds the system instruction.
    """

    model: str
    contents: Sequence[LlmContent]
    thinking_level: ThinkingLevel
    max_output_tokens: int
    location: str = VERTEX_INDIA_LOCATION
    system_instruction: str | None = None
    cached_content: str | None = None
    tools: Sequence[LlmToolDeclaration] = ()

    def __post_init__(self) -> None:
        if self.location != VERTEX_INDIA_LOCATION:
            raise ProviderDataResidencyError(
                f"location must be {VERTEX_INDIA_LOCATION}, got {self.location!r} (SC-133, SC-162)"
            )
        if (self.system_instruction is None) == (self.cached_content is None):
            raise ValueError("exactly one of system_instruction and cached_content is required")
        if not self.contents:
            raise ValueError("contents must not be empty")
        if self.max_output_tokens <= 0:
            raise ValueError("max_output_tokens must be positive")


@dataclass(frozen=True, slots=True)
class LlmCacheRequest:
    """One explicit context cache in ``asia-south1`` holding a tenant's compiled prompt (SC-134)."""

    model: str
    system_instruction: str
    ttl_seconds: int
    display_name: str
    location: str = VERTEX_INDIA_LOCATION

    def __post_init__(self) -> None:
        if self.location != VERTEX_INDIA_LOCATION:
            raise ProviderDataResidencyError(
                f"location must be {VERTEX_INDIA_LOCATION}, got {self.location!r} (SC-133)"
            )
        if self.ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")


@dataclass(frozen=True, slots=True)
class LlmCachedContent:
    """The cache resource (``projects/.../locations/asia-south1/cachedContents/{id}``)."""

    name: str
    model: str
    display_name: str
    total_token_count: int
    expire_time: dt.datetime


@dataclass(frozen=True, slots=True)
class LlmTextDelta:
    """Text arriving from the stream. A signature can arrive in a part with empty text."""

    text: str
    thought_signature: str | None = None


@dataclass(frozen=True, slots=True)
class LlmFunctionCall:
    """A tool call from the model (``functionCall``). Its thought signature is mandatory to replay."""

    name: str
    args: Mapping[str, object]
    thought_signature: str | None = None


@dataclass(frozen=True, slots=True)
class LlmUsage:
    """``usageMetadata``: what the turn cost in tokens (Doc 05, SC-009)."""

    prompt_token_count: int
    cached_content_token_count: int
    candidates_token_count: int
    thoughts_token_count: int
    total_token_count: int


@dataclass(frozen=True, slots=True)
class LlmStreamFinished:
    """The final event of a stream: ``finishReason`` plus ``usageMetadata``."""

    finish_reason: LlmFinishReason
    usage: LlmUsage
    model_version: str
    response_id: str


type LlmStreamEvent = LlmTextDelta | LlmFunctionCall | LlmStreamFinished


@runtime_checkable
class LlmStreamingProvider(ProviderAdapter, Protocol):
    """Streaming LLM. Implemented over Vertex AI ``asia-south1`` in Sprint 1."""

    def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        """Stream one turn. Raises ProviderError subclasses; never returns a partial silent success."""
        ...

    async def create_cached_content(self, request: LlmCacheRequest) -> LlmCachedContent: ...

    async def delete_cached_content(self, name: str) -> None: ...


# ---------------------------------------------------------------------------------------------------
# Streaming ASR: Sarvam Realtime (PR-V2-02), wss://api.sarvam.ai/speech-to-text-realtime/ws
# ---------------------------------------------------------------------------------------------------

SARVAM_REALTIME_ASR_MODELS: Final = frozenset({"saaras:v3-realtime", "saaras:v4"})

AsrEncoding = Literal["linear16", "linear32", "mulaw", "alaw"]
AsrStreamType = Literal["fast", "balanced", "simulated"]
AsrEndpointing = Literal["vad", "manual"]
AsrMode = Literal["transcribe", "translate", "verbatim", "translit", "codemix"]


@dataclass(frozen=True, slots=True)
class AsrSessionConfig:
    """Query parameters of the realtime socket. Mono only, 8000 or 16000 Hz only (P0-V2 Q2).

    ``language_code`` is a BCP-47 code or ``auto``. ``keyterms`` applies to ``saaras:v4`` only.
    ``mode`` applies to the final transcript only.
    """

    model: str
    language_code: str
    encoding: AsrEncoding = "linear16"
    sample_rate_hz: int = 8000
    stream_type: AsrStreamType = "fast"
    endpointing: AsrEndpointing = "manual"
    silence_duration_ms: int = 500
    mode: AsrMode = "transcribe"
    prompt: str | None = None
    keyterms: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AsrConfigUpdate:
    """``config.update``: fields that change at the next utterance boundary. ``None`` leaves a field.

    ``silence_duration_ms`` is the exception: it applies at once, to the utterance under way, and
    only while the session ends turns on silence.
    """

    language_code: str | None = None
    prompt: str | None = None
    mode: AsrMode | None = None
    stream_type: AsrStreamType | None = None
    endpointing: AsrEndpointing | None = None
    silence_duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class AsrSpeechStarted:
    """``vad.speech_start``, the event Sarvam says to drive barge-in from."""

    utterance_id: str


@dataclass(frozen=True, slots=True)
class AsrPartialTranscript:
    """``transcript.partial``. Plain transcription; ``language`` is present only with ``auto``."""

    utterance_id: str
    text: str
    language: str | None = None


@dataclass(frozen=True, slots=True)
class AsrFinalTranscript:
    """``transcript.final``: one per utterance, with ``mode`` applied."""

    utterance_id: str
    text: str
    language: str | None = None


@dataclass(frozen=True, slots=True)
class AsrSessionClosed:
    """The socket closed: 1003 (rate limited), 1008 (inactivity), 4000 (rejected)."""

    close_code: int
    reason: str


type AsrEvent = AsrSpeechStarted | AsrPartialTranscript | AsrFinalTranscript | AsrSessionClosed


class StreamingAsrSession(Protocol):
    """One connected socket for one call direction."""

    async def send_audio(self, chunk: bytes) -> None: ...

    async def speech_start(self) -> None:
        """Manual endpointing: tell the server speech began, from our own VAD."""
        ...

    async def speech_end(self) -> None:
        """Manual endpointing: tell the server speech ended, so the final transcript follows."""
        ...

    async def flush(self) -> None:
        """Force the final transcript for the current utterance."""
        ...

    async def update_config(self, update: AsrConfigUpdate) -> None:
        """``config.update``, applied at the next utterance boundary."""
        ...

    async def ping(self) -> None:
        """Keepalive. Sarvam closes with 1008 after inactivity."""
        ...

    def events(self) -> AsyncIterator[AsrEvent]:
        """Transcripts and close events, in order, until the session ends."""
        ...

    async def aclose(self) -> None: ...


@runtime_checkable
class StreamingAsrProvider(ProviderAdapter, Protocol):
    """Streaming speech-to-text. Implemented over Sarvam Realtime in Sprint 1."""

    async def open_session(self, config: AsrSessionConfig) -> StreamingAsrSession: ...


# ---------------------------------------------------------------------------------------------------
# Streaming TTS: Sarvam Bulbul (PR-V2-04) and Cartesia Sonic (SC-145, FR-08 scope only).
# ---------------------------------------------------------------------------------------------------

SARVAM_TTS_MODEL: Final = "bulbul:v4-flash"
SARVAM_TTS_V3_MODEL: Final = "bulbul:v3"
SARVAM_TTS_MODELS: Final = frozenset({SARVAM_TTS_MODEL, SARVAM_TTS_V3_MODEL})
SARVAM_TTS_MAX_TEXT_CHARS: Final = 2500
SARVAM_TTS_SAMPLE_RATES: Final = frozenset({8000, 16000, 22050, 24000})

# FR-08 scope notes: pinned snapshot, opt-in Call Lab and Voice R&D only, never a failover path.
CARTESIA_TTS_MODEL: Final = "sonic-3.6-2026-08-27"
CARTESIA_TTS_SAMPLE_RATES: Final = frozenset({8000, 16000, 22050, 24000, 44100, 48000})

ELEVENLABS_TTS_MODEL: Final = "eleven_flash_v2_5"
ELEVENLABS_TTS_MODELS: Final = frozenset({ELEVENLABS_TTS_MODEL, "eleven_multilingual_v2"})

GEMINI_LIVE_DEFAULT_MODEL: Final = "gemini-live-2.5-flash-native-audio"
GEMINI_LIVE_MODELS: Final = frozenset({GEMINI_LIVE_DEFAULT_MODEL, "gemini-2.0-flash-live-preview-04-09"})
GEMINI_LIVE_VOICES: Final[tuple[str, ...]] = (
    "Aoede",
    "Kore",
    "Puck",
    "Charon",
    "Fenrir",
    "Leda",
    "Orus",
    "Zephyr",
)

TtsCodec = Literal["wav", "linear16", "mulaw", "alaw", "pcm_s16le", "pcm_mulaw", "pcm_alaw"]


@dataclass(frozen=True, slots=True)
class TtsSessionConfig:
    """Connection settings. Sarvam needs ``model`` sent explicitly (P0-V2 Q4); Cartesia needs a snapshot."""

    model: str
    language_code: str
    speaker: str
    sample_rate_hz: int = 8000
    codec: TtsCodec = "wav"
    pace: float = 1.0
    enable_preprocessing: bool = False
    pronunciation_dictionary_id: str | None = None
    # Sarvam has no word timestamps at all (P0-V3 summary 3). Cartesia offers them with model limits.
    word_timestamps: bool = False


@dataclass(frozen=True, slots=True)
class TtsAudioChunk:
    """One piece of synthesized audio for the output queue."""

    utterance_id: str
    sequence: int
    audio: bytes
    sample_rate_hz: int
    codec: TtsCodec


@dataclass(frozen=True, slots=True)
class TtsWordTimestamp:
    """Word timing. Only adapters whose ``supports_word_timestamps`` is true produce these."""

    utterance_id: str
    word: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class TtsUtteranceDone:
    """Every chunk for this utterance has been delivered."""

    utterance_id: str
    characters: int
    audio_ms: int


@dataclass(frozen=True, slots=True)
class TtsSessionClosed:
    """The socket closed, for example after one minute of inactivity."""

    close_code: int
    reason: str


type TtsEvent = TtsAudioChunk | TtsWordTimestamp | TtsUtteranceDone | TtsSessionClosed


class StreamingTtsSession(Protocol):
    """One connected socket. Frame order per utterance is config (at connect), text, flush."""

    async def send_text(self, text: str) -> None:
        """One text frame, 1 to 2,500 characters."""
        ...

    async def flush(self) -> None:
        """Synthesize what was sent so far. Without this, text waits in the vendor's buffer."""
        ...

    async def ping(self) -> None:
        """Keepalive: idle sockets close after one minute."""
        ...

    def events(self) -> AsyncIterator[TtsEvent]: ...

    async def aclose(self) -> None: ...


@runtime_checkable
class StreamingTtsProvider(ProviderAdapter, Protocol):
    """Streaming text-to-speech. Sarvam by default; Cartesia only by explicit opt-in (FR-08)."""

    @property
    def failover_eligible(self) -> bool:
        """Whether this adapter may ever be chosen by a circuit breaker. False for Cartesia (FR-08)."""
        ...

    @property
    def supports_word_timestamps(self) -> bool: ...

    async def open_session(self, config: TtsSessionConfig) -> StreamingTtsSession: ...


# ---------------------------------------------------------------------------------------------------
# Noise suppression and turn detection: Krisp VIVA and Smart Turn v3.2 (P0-V3 Q8, Q9; SC-164).
# ---------------------------------------------------------------------------------------------------

KRISP_SAMPLE_RATES: Final = frozenset({8000, 16000, 24000, 32000, 44100, 48000})


@dataclass(frozen=True, slots=True)
class AudioFrame:
    """Mono 16-bit little-endian PCM."""

    pcm_s16le: bytes
    sample_rate_hz: int

    @property
    def duration_ms(self) -> float:
        return len(self.pcm_s16le) / 2 / self.sample_rate_hz * 1000


@dataclass(frozen=True, slots=True)
class VadDecision:
    """Voice activity for one frame."""

    is_speech: bool
    confidence: float


@dataclass(frozen=True, slots=True)
class TurnPrediction:
    """End-of-turn prediction. Telugu is not in Smart Turn's published language list (P0-V3 Q9)."""

    turn_complete: bool
    probability: float
    inference_ms: float
    model: str
    language_supported: bool


@runtime_checkable
class NoiseAndTurnProvider(ProviderAdapter, Protocol):
    """Noise suppression plus turn detection. Audio stays on our servers (P0-V3 Q8)."""

    async def denoise(self, frame: AudioFrame) -> AudioFrame: ...

    async def classify_voice_activity(self, frame: AudioFrame) -> VadDecision: ...

    async def predict_end_of_turn(
        self, frames: Sequence[AudioFrame], language_code: str
    ) -> TurnPrediction: ...


# ---------------------------------------------------------------------------------------------------
# SIP and telephony control: LiveKit SIP over Plivo Zentrunk (P0-V3 Q1, Q2.4; P0-V4 Q4, Q5; SC-155).
# ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SipRemoteHeaders:
    """``lk.sip.GetRemoteHeaders``. LiveKit keeps one value per header name."""

    headers: Mapping[str, str]

    @property
    def diversion(self) -> str | None:
        return self.headers.get("diversion")

    @property
    def history_info(self) -> str | None:
        return self.headers.get("history-info")


@dataclass(frozen=True, slots=True)
class SipTransferRequest:
    """``TransferSIPParticipant`` (SIP REFER). ``transfer_to`` is ``sip:+E164@<trunk>.zt.plivo.com``."""

    room_name: str
    participant_identity: str
    transfer_to: str
    play_dialtone: bool = False
    ringing_timeout_seconds: int | None = None


@dataclass(frozen=True, slots=True)
class SipTransferResult:
    """The outcome of a transfer attempt."""

    room_name: str
    participant_identity: str
    transfer_to: str
    accepted: bool
    sip_status_code: int


@dataclass(frozen=True, slots=True)
class OutboundCallRequest:
    """``CreateSIPParticipant``: dial out through the SIP trunk."""

    room_name: str
    participant_identity: str
    sip_trunk_id: str
    to_e164: str
    from_cli_e164: str
    ringing_timeout_seconds: int = 30


@dataclass(frozen=True, slots=True)
class SipParticipant:
    """A participant on the SIP side of a room."""

    room_name: str
    participant_identity: str
    state: str
    attributes: Mapping[str, str] = field(default_factory=dict)


@runtime_checkable
class TelephonyControlProvider(ProviderAdapter, Protocol):
    """SIP and telephony control over LiveKit SIP. No 302: transfers use SIP REFER (P0-V3 Q2.4)."""

    async def get_remote_headers(self, room_name: str, participant_identity: str) -> SipRemoteHeaders: ...

    async def transfer_participant(self, request: SipTransferRequest) -> SipTransferResult: ...

    async def create_sip_participant(self, request: OutboundCallRequest) -> SipParticipant: ...

    async def remove_participant(self, room_name: str, participant_identity: str) -> None: ...


# ---------------------------------------------------------------------------------------------------
# WhatsApp: Cloud API shapes, kept on the local mock until the founder approves live traffic (FR-09).
# ---------------------------------------------------------------------------------------------------

WHATSAPP_MAX_REPLY_BUTTONS: Final = 3
WHATSAPP_MAX_BUTTON_TITLE_CHARS: Final = 20
WHATSAPP_MAX_BUTTON_ID_CHARS: Final = 256
WHATSAPP_MAX_BODY_CHARS: Final = 1024

type WhatsappCard = (
    NeedsYouOwnerCard | CustomerConfirmation | MissedCallCard | PostCallSummaryCard | WalletAlertCard
)

WhatsappDirection = Literal["OUTBOUND", "INBOUND"]
WhatsappStatus = Literal["QUEUED", "SENT", "DELIVERED", "READ", "FAILED", "RECEIVED"]


@dataclass(frozen=True, slots=True)
class WhatsappSendResult:
    """Our message row plus the Cloud API request that would have been sent, for the UI inspector."""

    message_id: uuid.UUID
    provider_message_id: str
    status: WhatsappStatus
    duplicate: bool
    api_request: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class WhatsappStatusUpdate:
    """A delivery status callback (``statuses[]``). Meta's lower-case values are mapped to ours."""

    provider_message_id: str
    status: WhatsappStatus
    error_title: str | None = None


@dataclass(frozen=True, slots=True)
class WhatsappMessageRecord:
    """One logged card, as stored in ``whatsapp_messages`` and shown in the inspector."""

    message_id: uuid.UUID
    tenant_id: uuid.UUID
    direction: WhatsappDirection
    card_type: str
    peer_e164: str | None
    template_name: str | None
    provider: str
    provider_message_id: str | None
    payload: Mapping[str, object]
    status: WhatsappStatus
    call_id: uuid.UUID | None
    escalation_id: uuid.UUID | None
    created_at: dt.datetime


@runtime_checkable
class WhatsappProvider(ProviderAdapter, Protocol):
    """Sends and logs WhatsApp cards. Live delivery stays disconnected behind the mock (FR-09)."""

    async def send_card(
        self, card: WhatsappCard, *, idempotency_key: str | None = None
    ) -> WhatsappSendResult:
        """Send one card. A repeated ``idempotency_key`` returns the first result (at-least-once outbox)."""
        ...

    async def record_owner_reply(
        self, reply: OwnerReply, *, from_e164: str, provider_message_id: str | None = None
    ) -> WhatsappMessageRecord:
        """Record the owner's answer as an inbound row, from WhatsApp or the web UI (FR-13, FR-16)."""
        ...

    async def apply_status_update(
        self, tenant_id: uuid.UUID, update: WhatsappStatusUpdate
    ) -> WhatsappMessageRecord | None:
        """Apply a delivery status to the matching outbound row. ``None`` if no row matches."""
        ...

    async def list_messages(
        self,
        tenant_id: uuid.UUID,
        *,
        direction: WhatsappDirection | None = None,
        limit: int = 50,
    ) -> list[WhatsappMessageRecord]:
        """Newest first, for the UI inspector."""
        ...

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str | None) -> bool:
        """``X-Hub-Signature-256: sha256=<hex>``, HMAC-SHA256 of the raw body with the app secret."""
        ...

    def verify_subscription_challenge(self, mode: str, verify_token: str, challenge: str) -> str | None:
        """The GET handshake. Returns ``hub.challenge`` when valid, otherwise ``None``."""
        ...


# ---------------------------------------------------------------------------------------------------
# Payments: Razorpay Orders and UPI Autopay (FR-10: behind a tagged mock in Phase 0).
# ---------------------------------------------------------------------------------------------------

RAZORPAY_MINIMUM_ORDER_PAISE: Final = 100
RAZORPAY_MAX_RECEIPT_CHARS: Final = 40
RAZORPAY_MAX_NOTES: Final = 15
RAZORPAY_MAX_NOTE_CHARS: Final = 256
# UPI Autopay, regular categories (P0-V5 Q12): maximum mandate ₹99,999, minimum ₹1,
# and any debit above ₹15,000 needs the customer's UPI PIN.
UPI_MANDATE_MAX_PAISE: Final = 9_999_900
UPI_MANDATE_MIN_PAISE: Final = 100
UPI_DEBIT_REQUIRES_PIN_ABOVE_PAISE: Final = 1_500_000

PaymentOrderStatus = Literal["created", "attempted", "paid"]
MandateStatus = Literal["pending", "confirmed", "cancelled"]


@dataclass(frozen=True, slots=True)
class PaymentOrderRequest:
    """``POST /v1/orders``. Whole paise only (FR-01). ``receipt`` is unique and 1 to 40 characters."""

    amount_paise: int
    receipt: str
    notes: Mapping[str, str] = field(default_factory=dict)
    currency: Literal["INR"] = "INR"


@dataclass(frozen=True, slots=True)
class PaymentOrder:
    """The order resource, amounts in whole paise."""

    order_id: str
    amount_paise: int
    amount_paid_paise: int
    amount_due_paise: int
    currency: str
    receipt: str
    status: PaymentOrderStatus
    attempts: int
    created_at: int
    notes: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class UpiMandateRequest:
    """Register a UPI Autopay mandate (customer, then an order with token details)."""

    customer_reference: str
    max_amount_paise: int
    receipt: str


@dataclass(frozen=True, slots=True)
class UpiMandate:
    """The token that represents an approved mandate."""

    token_id: str
    customer_id: str
    max_amount_paise: int
    status: MandateStatus


@dataclass(frozen=True, slots=True)
class MandateDebitRequest:
    """A debit on an approved mandate. Above ``UPI_DEBIT_REQUIRES_PIN_ABOVE_PAISE`` needs the UPI PIN."""

    token_id: str
    amount_paise: int
    receipt: str


@dataclass(frozen=True, slots=True)
class MandateDebitResult:
    """``requires_customer_approval`` means the debit waits for the customer's UPI PIN (P0-V5 Q12)."""

    payment_id: str
    order_id: str
    token_id: str
    amount_paise: int
    status: Literal["captured", "pending_customer_approval", "failed"]
    requires_customer_approval: bool


@dataclass(frozen=True, slots=True)
class PaymentWebhookEvent:
    """A verified webhook. ``event_id`` comes from ``x-razorpay-event-id`` for replay protection."""

    event_id: str
    event: str
    payload: Mapping[str, object]


@runtime_checkable
class PaymentsProvider(ProviderAdapter, Protocol):
    """Top-ups and UPI Autopay. Live in Sprint 3 behind a founder gate."""

    async def create_order(self, request: PaymentOrderRequest) -> PaymentOrder: ...

    async def fetch_order(self, order_id: str) -> PaymentOrder: ...

    async def create_upi_mandate(self, request: UpiMandateRequest) -> UpiMandate: ...

    async def charge_upi_mandate(self, request: MandateDebitRequest) -> MandateDebitResult: ...

    async def cancel_upi_mandate(self, token_id: str) -> UpiMandate: ...

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str | None) -> bool:
        """``X-Razorpay-Signature``: HMAC-SHA256 of the raw body, never a re-serialized one."""
        ...

    def parse_webhook(self, raw_body: bytes, event_id_header: str | None) -> PaymentWebhookEvent: ...


# ---------------------------------------------------------------------------------------------------
# DLT and DND lookup: operator-side registries (FR-10, P0-V5 Q3, Q13). There is no public DND API.
# ---------------------------------------------------------------------------------------------------

TcccprCategory = Literal[
    "BANKING_INSURANCE_FINANCIAL",
    "REAL_ESTATE",
    "EDUCATION",
    "HEALTH",
    "CONSUMER_GOODS_AUTOMOBILES",
    "COMMUNICATION_BROADCASTING_ENTERTAINMENT_IT",
    "TOURISM_LEISURE",
    "FOOD_BEVERAGES",
]
TcccprCallKind = Literal["PROMOTIONAL", "SERVICE", "TRANSACTIONAL"]
PreferenceOutcome = Literal["ALLOWED", "BLOCKED", "UNKNOWN"]
SenderRegistrationStatus = Literal["REGISTERED", "NOT_REGISTERED"]


@dataclass(frozen=True, slots=True)
class PreferenceQuery:
    """Who is being called, about what. Preference categories come from the TCCCPR Third Amendment."""

    recipient_e164: str
    category: TcccprCategory
    call_kind: TcccprCallKind
    at: dt.datetime


@dataclass(frozen=True, slots=True)
class PreferenceResult:
    """The answer. ``UNKNOWN`` means the registry could not answer: the compliance gate fails closed."""

    recipient_e164: str
    outcome: PreferenceOutcome
    blocked_categories: frozenset[TcccprCategory]
    block_all_promotional: bool
    checked_at: dt.datetime
    source: str


@dataclass(frozen=True, slots=True)
class SenderRegistration:
    """A principal entity's DLT registration. ``dl_template_id`` is optional, not per call (P0-V5 Q3)."""

    principal_entity_id: str
    status: SenderRegistrationStatus
    telemarketer_id: str | None
    header_clis: tuple[str, ...]
    consent_template_ids: tuple[str, ...]
    dl_template_id: str | None


@runtime_checkable
class DltDndLookupProvider(ProviderAdapter, Protocol):
    """Preference and registration lookups through an Access Provider integration."""

    async def check_recipient_preference(self, query: PreferenceQuery) -> PreferenceResult: ...

    async def lookup_sender_registration(self, principal_entity_id: str) -> SenderRegistration: ...


# ---------------------------------------------------------------------------------------------------
# Object storage: S3 in ap-south-1 (FR-02, SC-106, SC-112).
# ---------------------------------------------------------------------------------------------------

AWS_INDIA_REGION: Final = "ap-south-1"
S3_MAX_KEY_BYTES: Final = 1024
S3_MAX_PRESIGN_SECONDS: Final = 604_800


@dataclass(frozen=True, slots=True)
class PutObjectRequest:
    """``PutObject`` with SSE-KMS (``x-amz-server-side-encryption: aws:kms``, ``...-aws-kms-key-id``)."""

    bucket: str
    key: str
    body: bytes
    kms_key_id: str
    content_type: str = "application/octet-stream"
    encryption_context: Mapping[str, str] = field(default_factory=dict)
    metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PutObjectResult:
    """``PutObject`` response: ``ETag``, ``x-amz-version-id``, ``x-amz-server-side-encryption``."""

    bucket: str
    key: str
    etag: str
    version_id: str
    size_bytes: int
    kms_key_id: str


@dataclass(frozen=True, slots=True)
class ObjectInfo:
    """Object metadata without the body (``HeadObject`` or a listing entry)."""

    bucket: str
    key: str
    etag: str
    version_id: str
    size_bytes: int
    content_type: str
    last_modified: dt.datetime
    metadata: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class StoredObject:
    """``GetObject``: the object body and its metadata."""

    info: ObjectInfo
    body: bytes


@runtime_checkable
class ObjectStorageProvider(ProviderAdapter, Protocol):
    """Durable objects in ``ap-south-1``, encrypted with KMS (SC-112)."""

    async def put_object(self, request: PutObjectRequest) -> PutObjectResult: ...

    async def get_object(self, bucket: str, key: str) -> StoredObject: ...

    async def head_object(self, bucket: str, key: str) -> ObjectInfo: ...

    async def delete_object(self, bucket: str, key: str) -> None: ...

    async def list_objects(self, bucket: str, prefix: str = "", limit: int = 1000) -> list[ObjectInfo]: ...

    def presign_get_url(self, bucket: str, key: str, expires_in_seconds: int) -> str:
        """A time-limited GET URL. Valid up to 604,800 seconds (seven days, SigV4)."""
        ...


# ---------------------------------------------------------------------------------------------------
# Key management: KMS in ap-south-1 (ADR-007 section 3: K_wrap, per-principal keys; SC-013).
# ---------------------------------------------------------------------------------------------------

KmsKeySpec = Literal["AES_256", "AES_128"]
KmsKeyState = Literal["Enabled", "Disabled", "PendingDeletion", "Unavailable"]
KMS_MIN_PENDING_WINDOW_DAYS: Final = 7
KMS_MAX_PENDING_WINDOW_DAYS: Final = 30
KMS_DEFAULT_PENDING_WINDOW_DAYS: Final = 30


class KmsInvalidCiphertextError(ProviderRejectedError):
    """The ciphertext is damaged, or the encryption context differs (``InvalidCiphertextException``)."""


class KmsInvalidStateError(ProviderRejectedError):
    """The key's state forbids this operation (``KMSInvalidStateException``)."""


class KmsKeyNotFoundError(ProviderRejectedError):
    """No such key, or its waiting period has ended (``NotFoundException``)."""


@dataclass(frozen=True, slots=True)
class DataKey:
    """``GenerateDataKey``: the plaintext key and the same key encrypted under the KMS key."""

    key_id: str
    plaintext: bytes
    ciphertext_blob: bytes


@dataclass(frozen=True, slots=True)
class KeyDescription:
    """``DescribeKey`` essentials."""

    key_id: str
    state: KmsKeyState
    deletion_date: dt.datetime | None = None
    pending_window_days: int | None = None


@runtime_checkable
class KeyManagementProvider(ProviderAdapter, Protocol):
    """Envelope encryption and crypto-erasure support (ADR-007)."""

    async def generate_data_key(
        self,
        key_id: str,
        *,
        encryption_context: Mapping[str, str],
        key_spec: KmsKeySpec = "AES_256",
    ) -> DataKey: ...

    async def encrypt(
        self, key_id: str, plaintext: bytes, *, encryption_context: Mapping[str, str]
    ) -> bytes: ...

    async def decrypt(self, ciphertext_blob: bytes, *, encryption_context: Mapping[str, str]) -> bytes:
        """Raises ``KmsInvalidCiphertextError`` when the encryption context does not match exactly."""
        ...

    async def schedule_key_deletion(
        self, key_id: str, *, pending_window_days: int = KMS_DEFAULT_PENDING_WINDOW_DAYS
    ) -> KeyDescription:
        """Crypto-erasure. Valid range 7 to 30 days; the key is unusable from this moment."""
        ...

    async def describe_key(self, key_id: str) -> KeyDescription: ...


PORT_PROTOCOLS: Final[Mapping[ProviderPort, type[Any]]] = {
    ProviderPort.LLM_STREAMING: LlmStreamingProvider,
    ProviderPort.STREAMING_ASR: StreamingAsrProvider,
    ProviderPort.STREAMING_TTS: StreamingTtsProvider,
    ProviderPort.NOISE_AND_TURN: NoiseAndTurnProvider,
    ProviderPort.TELEPHONY_CONTROL: TelephonyControlProvider,
    ProviderPort.WHATSAPP: WhatsappProvider,
    ProviderPort.PAYMENTS: PaymentsProvider,
    ProviderPort.DLT_DND_LOOKUP: DltDndLookupProvider,
    ProviderPort.OBJECT_STORAGE: ObjectStorageProvider,
    ProviderPort.KEY_MANAGEMENT: KeyManagementProvider,
}

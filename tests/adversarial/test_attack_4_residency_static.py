"""Doc 13 mandatory attack 4, static part: the data residency egress audit.

Requirements: Doc 08:4 and 08:10, FR-02, FR-08 and its scope notes (Cartesia only under the
scoped exception, never a failover path), SC-131, SC-133, SC-145, SC-162.

Scope is what exists today. There is no Terraform yet (infra/terraform holds only a README,
written for Sprint 4), so no VPC or security-group rule can be inspected; that part of the
attack is deferred, and ``test_terraform_has_no_network_rules_yet`` keeps the claim honest.
The real-vendor spike code under ``engineering/spikes/`` is audited separately because it
runs outside the product.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from arohha_contracts.provider_gate import ADAPTER_CATALOG, adapters_for_port
from arohha_contracts.providers import (
    VERTEX_INDIA_LOCATION,
    DataResidency,
    LlmCacheRequest,
    LlmContent,
    LlmStreamRequest,
    ProviderDataResidencyError,
    ProviderPort,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
_LISTING = subprocess.run(
    ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True, encoding="utf-8"
)
TRACKED = [line for line in _LISTING.stdout.splitlines() if line]

PRODUCT_PREFIXES = ("apps/", "packages/", "scripts/", "infra/", ".github/", ".env.example")
TEST_PARTS = ("/tests/", "/ts-tests/", "/__tests__/", ".test.ts", ".test.tsx", "/fixtures/")
PRODUCT_FILES = [
    path
    for path in TRACKED
    if path.startswith(PRODUCT_PREFIXES)
    and not any(part in path for part in TEST_PARTS)
    and not path.endswith(("pnpm-lock.yaml", "uv.lock"))
]


def _product_text() -> list[tuple[str, int, str]]:
    lines: list[tuple[str, int, str]] = []
    for rel in PRODUCT_FILES:
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            lines.append((rel, number, line))
    return lines


PRODUCT_LINES = _product_text()

# Any cloud region outside India, written the way AWS or Google write region names.
FOREIGN_REGION = re.compile(
    r"\b(?:us-(?:central|east|west|south)\d?|europe-(?:west|north|central|southwest)\d|"
    r"asia-(?:southeast|northeast|east)\d|ap-(?:southeast|northeast|east)-\d|"
    r"eu-(?:west|central|north|south)-\d|me-(?:south|central)-\d|sa-east-\d|"
    r"ca-central-\d|af-south-\d|northamerica-[a-z]+\d|southamerica-[a-z]+\d|australia-[a-z]+\d)\b",
    re.IGNORECASE,
)


def test_no_foreign_region_appears_in_product_code() -> None:
    hits = [
        f"{rel}:{number}: {line.strip()}"
        for rel, number, line in PRODUCT_LINES
        if FOREIGN_REGION.search(line)
    ]
    assert not hits, "non-India regions in product code:\n" + "\n".join(hits)


GLOBAL_INFERENCE = re.compile(
    r"""(?:location|LOCATION)\s*[:=]\s*["']global["']|generativelanguage\.googleapis\.com|"""
    r"""(?<![-\w])aiplatform\.googleapis\.com"""
)


def test_no_global_vertex_endpoint_in_product_code() -> None:
    """SC-133, SC-162: inference only on the asia-south1 regional host."""
    hits = [
        f"{rel}:{number}: {line.strip()}"
        for rel, number, line in PRODUCT_LINES
        if GLOBAL_INFERENCE.search(line)
    ]
    assert not hits, "\n".join(hits)


def test_vendor_api_hosts_for_mocked_vendors_are_not_called_from_product_code() -> None:
    """FR-09 and FR-10: real Razorpay and Meta WhatsApp hosts are allowed only inside their adapters."""
    allowed_razorpay = {"apps/api-gateway/providers/razorpay.py"}
    allowed_meta = {"apps/api-gateway/providers/whatsapp_cloud.py"}
    banned_s3 = re.compile(r"s3\.amazonaws\.com|s3[.-]ap-south-1\.amazonaws\.com")
    hits = []
    for rel, number, line in PRODUCT_LINES:
        if (
            banned_s3.search(line)
            or ("api.razorpay.com" in line and rel not in allowed_razorpay)
            or ("graph.facebook.com" in line and rel not in allowed_meta)
        ):
            hits.append(f"{rel}:{number}: {line.strip()}")
    assert not hits, "\n".join(hits)


def test_no_real_vendor_http_client_in_product_code() -> None:
    """No vendor SDK or HTTP client is imported by product code outside mocks (FR-10, Phase 0)."""
    banned = re.compile(
        r"^\s*(?:import|from)\s+(httpx|requests|websockets|boto3|aiobotocore|openai|anthropic|cartesia|sarvamai|plivo)\b"
    )
    hits = [
        f"{rel}:{number}: {line.strip()}"
        for rel, number, line in PRODUCT_LINES
        if rel.endswith(".py") and "/mocks/" not in rel and banned.search(line)
    ]
    assert not hits, "\n".join(hits)


def test_cartesia_appears_only_inside_the_scoped_exception() -> None:
    """Cartesia TTS is opt-in (never a failover path) across lab, plans, portal preview, and live calls."""
    hits = {
        rel
        for rel, _number, line in PRODUCT_LINES
        if "cartesia" in line.lower()
        and rel.endswith((".py", ".ts", ".tsx", ".yml", ".yaml", ".toml", ".json", ".template"))
    }
    assert hits <= {
        "apps/voice-orchestrator/mocks/streaming_tts.py",
        "apps/voice-orchestrator/providers/cartesia.py",
        "apps/voice-orchestrator/engines.py",
        "apps/voice-orchestrator/call_cogs.py",
        "apps/voice-orchestrator/worker.py",
        "apps/api-gateway/routes/customer.py",
        "apps/superadmin-web/app/(console)/plans/page.tsx",
        "apps/superadmin-web/components/engine-form.tsx",
        "packages/shared-schemas/python/arohha_contracts/provider_gate.py",
        "packages/shared-schemas/python/arohha_contracts/providers.py",
    }, sorted(hits)


def test_cartesia_can_never_be_a_failover_and_is_not_the_default() -> None:
    from mocks.streaming_tts import (  # loads the voice-orchestrator mocks
        CartesiaSonicTtsMock,
        SarvamBulbulTtsMock,
    )

    assert CartesiaSonicTtsMock.failover_eligible is False
    assert CartesiaSonicTtsMock.residency is DataResidency.UNVERIFIED_OUTSIDE_INDIA
    assert SarvamBulbulTtsMock.failover_eligible is True
    assert SarvamBulbulTtsMock.residency is DataResidency.INDIA
    tts = {spec.name: spec.class_name for spec in adapters_for_port(ProviderPort.STREAMING_TTS)}
    assert tts["mock"] == "SarvamBulbulTtsMock"  # the default adapter is the India one
    assert tts["cartesia_mock"] == "CartesiaSonicTtsMock"


def test_only_one_foreign_residency_adapter_exists() -> None:
    import mocks.streaming_tts as tts_module
    from mocks.streaming_tts import CartesiaSonicTtsMock  # noqa: F401

    foreign = [
        name
        for name, value in vars(tts_module).items()
        if isinstance(value, type)
        and getattr(value, "residency", None) is DataResidency.UNVERIFIED_OUTSIDE_INDIA
    ]
    assert foreign == ["CartesiaSonicTtsMock"]
    # The real adapters are the voice loop's three and the three more a Control Room call may
    # choose (FR-46). Every one keeps its data in India except Cartesia, which says so itself and
    # can never be a failover.
    real = {spec.class_name for spec in ADAPTER_CATALOG if not spec.is_mock}
    assert real == {
        "VertexGeminiLlm",
        "SarvamRealtimeAsr",
        "SarvamBulbulTts",
        "SarvamChatLlm",
        "SarvamCloneTts",
        "CartesiaSonicTts",
        "ElevenLabsTts",
        "MetaWhatsappCloudProvider",
        "RazorpayPaymentsProvider",
        "IndiaDltDndLookupProvider",
        "GcsObjectStorageProvider",
        "GcpKmsProvider",
    }
    from providers.cartesia import CartesiaSonicTts
    from providers.elevenlabs import ElevenLabsTts
    from providers.sarvam import SarvamBulbulTts, SarvamCloneTts, SarvamRealtimeAsr
    from providers.sarvam_chat import SarvamChatLlm

    assert SarvamChatLlm("synthetic").residency is DataResidency.INDIA
    assert SarvamCloneTts("synthetic").residency is DataResidency.INDIA
    assert CartesiaSonicTts("synthetic").residency is DataResidency.UNVERIFIED_OUTSIDE_INDIA
    assert CartesiaSonicTts("synthetic").failover_eligible is False
    assert ElevenLabsTts("synthetic").residency is DataResidency.UNVERIFIED_OUTSIDE_INDIA
    assert ElevenLabsTts("synthetic").failover_eligible is False
    from providers.vertex_gemini import INFERENCE_HOST

    assert SarvamRealtimeAsr("synthetic").residency is DataResidency.INDIA
    assert SarvamBulbulTts("synthetic").residency is DataResidency.INDIA
    assert INFERENCE_HOST == "asia-south1-aiplatform.googleapis.com"


@pytest.mark.parametrize("region", ["us-central1", "global", "asia-south2", "europe-west4"])
def test_llm_request_cannot_leave_asia_south1(region: str) -> None:
    """SC-131 removes the Delhi fallback for the LLM, and SC-162 forbids Vertex's global default."""
    assert VERTEX_INDIA_LOCATION == "asia-south1"
    with pytest.raises(ProviderDataResidencyError):
        LlmStreamRequest(
            model="gemini-3.5-flash",
            contents=[LlmContent("user", "hi")],
            thinking_level="MINIMAL",
            max_output_tokens=10,
            location=region,
            system_instruction="x",
        )
    with pytest.raises(ProviderDataResidencyError):
        LlmCacheRequest(
            model="gemini-3.5-flash",
            system_instruction="x",
            ttl_seconds=3600,
            display_name="d",
            location=region,
        )


def test_env_example_pins_india_regions_and_has_no_llm_fallback_location() -> None:
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "AWS_REGION=ap-south-1" in text
    assert "GOOGLE_VERTEX_PRIMARY_LOCATION=asia-south1" in text
    assert "GOOGLE_VERTEX_FALLBACK_LOCATION" not in text  # SC-131
    assert "asia-south2" not in text  # no Delhi LLM endpoint exists (SC-131)


def test_production_env_template_region() -> None:
    text = (REPO_ROOT / "infra" / "docker" / "production.env.template").read_text(encoding="utf-8")
    assert "GCP_REGION=asia-south1" in text


def test_terraform_has_no_network_rules_yet() -> None:
    """Records that the VPC and security-group audit has nothing to inspect yet (deferred to Sprint 4)."""
    tf_files = [
        path
        for path in TRACKED
        if path.startswith("infra/terraform/") and path.endswith((".tf", ".tfvars", ".hcl"))
    ]
    assert tf_files == [], "Terraform now exists: mandatory attack 4 must inspect every rule in it"
    readme = (REPO_ROOT / "infra" / "terraform" / "aws-mumbai-ap-south-1" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "ap-south-1" in readme
    assert "Sprint 4" in readme


def test_spike_real_vendor_calls_are_pinned_and_guarded() -> None:
    """FR-02, SC-133: the only real Gemini traffic so far is from the spikes, on the regional host."""
    spikes = REPO_ROOT / "engineering" / "spikes"
    config = (spikes / "s2-llm-benchmark" / "s2_config.py").read_text(encoding="utf-8")
    assert 'INFERENCE_HOST: Final = "asia-south1-aiplatform.googleapis.com"' in config
    assert 'LOCATION: Final = "asia-south1"' in config
    client = (spikes / "s2-llm-benchmark" / "vertex_client.py").read_text(encoding="utf-8")
    assert "def assert_india_host" in client
    assert client.count("assert_india_host(url)") >= 3
    assert "assert_india_host" in (spikes / "s3-turn-latency" / "llm_stream.py").read_text(encoding="utf-8")


def test_livekit_config_is_local_only() -> None:
    text = (REPO_ROOT / "infra" / "docker" / "livekit" / "livekit.yaml").read_text(encoding="utf-8")
    assert "use_external_ip: false" in text
    assert "turn:" not in text  # no external TURN or STUN relay is configured

# DOCUMENT 07: API, Webhook & MCP Integration Specification (OpenAPI 3.1)
**Component:** Surface B & Surface C Developer Platform, REST Endpoints, Signed Post-Call Webhooks, Mid-Call Tool Calling & MCP Server Protocol  
**Base URL:** `https://api.arohha.ai/v1`  
**Authentication:** Bearer API Key (`arohha_live_xxxx`) + HMAC-SHA256 Webhook Signatures  

---

## 1. Core REST API Endpoints

### 1.1 Trigger Outbound Call (`POST /v1/calls`)
Initiates an immediate or scheduled outbound call, dynamically injecting customer-specific facts into the tenant's Canonical Fact-Graph for that session.

**Request Payload:**
```json
{
  "to_number": "+919848012345",
  "from_channel_type": "TRAI_1601_TRANSACTIONAL",
  "fact_graph_id": "fg_01J9X8A7B6C5",
  "language_preference": "auto",
  "regional_hint": "te-IN",
  "dynamic_session_facts": {
    "customer_name": "Kiran Kumar",
    "order_id": "ORD-99412",
    "cod_amount_inr": 1899,
    "items_ordered": ["Wireless Neckband Pro", "USB-C Fast Charger"],
    "delivery_address": "Flat 302, Green Valley Apts, Kondapur, Hyderabad - 500084",
    "expected_delivery_date": "2026-11-09"
  },
  "call_objective": "Confirm COD order intent and verify if landmark is needed for Kondapur address.",
  "structured_output_schema": {
    "cod_decision": {"type": "string", "enum": ["CONFIRMED", "CANCELLED", "RESCHEDULED"]},
    "updated_landmark": {"type": "string", "nullable": true},
    "preferred_time_slot": {"type": "string", "nullable": true}
  },
  "missed_call_whatsapp_bridge": {
    "enabled": true,
    "template_name": "arohha_missed_service_callback_v1"
  },
  "webhook_url": "https://erp.brand.in/webhooks/arohha-call-status",
  "idempotency_key": "ord_99412_cod_attempt_1"
}
```

**Response (`202 Accepted`):**
```json
{
  "call_id": "call_01J9Z4K8M2P9Q",
  "status": "QUEUED_COMPLIANCE_VERIFIED",
  "trai_route": "1601-SERIES",
  "estimated_dial_ms": 350,
  "reserved_pulse_paise": 300
}
```

---

## 2. Post-Call Webhook Payload (`call.completed`)

Every webhook dispatched by Arohha includes an `X-Arohha-Signature-256` header (`HMAC-SHA256(timestamp + "." + raw_body, webhook_secret)`) to prevent replay and spoofing attacks.

```json
{
  "event": "call.completed",
  "event_id": "evt_01J9Z5R9T0W2",
  "timestamp": "2026-11-07T21:14:32.410Z",
  "data": {
    "call_id": "call_01J9Z4K8M2P9Q",
    "direction": "OUTBOUND",
    "to_number": "+919848012345",
    "from_number": "+911601402910",
    "status": "COMPLETED_RESOLVED",
    "duration_seconds": 48,
    "billed_pulses": 2,
    "charged_amount_inr": 5.99,
    "detected_languages": ["te-IN", "en-IN"],
    "latency_metrics_ms": {
      "p50_turn_latency": 612,
      "p95_turn_latency": 740
    },
    "structured_extraction": {
      "cod_decision": "CONFIRMED",
      "updated_landmark": "Opposite RTA Office, beside Apollo Pharmacy",
      "preferred_time_slot": "After 6 PM"
    },
    "zero_guess_audit": {
      "hallucination_intercepts": 0,
      "needs_you_triggered": false
    },
    "recording_url_signed": "https://media-mum.arohha.ai/rec/call_01J9Z4K8M2P9Q.wav?sig=...",
    "transcript": [
      {
        "speaker": "AI",
        "lang": "te-IN",
        "text": "Namaskaram Kiran garu! Brand Store nundi Arohha AI assistant matladutondi. Me ₹1,899 Cash on Delivery order confirm cheyadaniki call chesanu.",
        "ts_ms": 420
      },
      {
        "speaker": "USER",
        "lang": "te-IN",
        "text": "Haan confirm cheyandi, kani delivery evening 6 taruvatha pampandi, landmark RTA office opposite.",
        "ts_ms": 6850
      }
    ]
  }
}
```

---

## 3. Mid-Call Deterministic Tool Calling & MCP Specification

For Surface C enterprises, Arohha agents can invoke live customer APIs or Model Context Protocol (MCP) servers mid-conversation while maintaining the sub-$655\text{ ms}$ experience.

### 3.1 Tool Registration Contract (`POST /v1/tools`)
```json
{
  "tool_name": "check_doctor_slot_availability",
  "description": "Queries live hospital HMS for available 15-minute slots for a specific doctor and date.",
  "endpoint_url": "https://hms.hospital.in/api/arohha/slots",
  "timeout_ms": 1500,
  "acoustic_filler_threshold_ms": 450,
  "parameters_schema": {
    "type": "object",
    "required": ["doctor_id", "date_iso"],
    "properties": {
      "doctor_id": {"type": "string"},
      "date_iso": {"type": "string", "format": "date"}
    }
  },
  "response_mapping": {
    "available_slots": "$.data.open_slots[*].time_24h",
    "consultation_fee_inr": "$.data.fee_inr"
  }
}
```

### 3.2 Runtime Tool Execution Rules
1. **Dynamic Whitelist Expansion:** Any numeric values returned by the enterprise API (`consultation_fee_inr: 750`, `open_slots: ["18:15", "18:45"]`) are automatically injected into the session's `allowed_numeric_values` whitelist so the Layer-2 Zero-Guess Verifier permits the AI to speak them.
2. **Graceful Timeout Handling:** If the enterprise API takes $> 1500\text{ ms}$ or returns `5xx`, the tool runner catches the error and instructs the LLM to trigger a graceful callback promise rather than stalling the phone call.
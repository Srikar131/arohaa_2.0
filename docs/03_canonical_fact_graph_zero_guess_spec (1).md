# DOCUMENT 03: Canonical Business Fact-Graph & "Zero-Guess" Guardrail Spec
**Component:** Knowledge Ingestion, Schema Enforcement, Prompt Prefix-Caching, Entity-Bound Output Verifier, "Needs You" Escalation Engine  
**Core Guarantee:** $0.00\%$ Unverified Item-Price Quotes, Unauthorized Discounts, or Unverified Boolean Policy Claims (Verifiable Attributes Strictly Bound to `item_id` & `policy_key`)  

---

## 1. Architectural Philosophy: Why Standard RAG & Naive Number Lists Fail
1. **Why Vector RAG Fails:** Embedding the user query + vector search adds $120\text{ ms} - 250\text{ ms}$ per turn and retrieves partial chunks, causing the AI to miss surcharges or exclusions.
2. **Why Naive Number Whitelists Fail:** A flat list of allowed numbers (`[500, 4500, 6500]`) allows an LLM to hallucinate quoting `₹500` (the Consultation fee) for a Root Canal (`₹4,500`) and still pass the regex filter. Furthermore, boolean policy claims (*"Yes, we have free car parking"* or *"Yes, cashless insurance is accepted"*) have no numbers at all.
3. **The Arohha Solution — Entity-Bound Fact-Graph + Tuple AST Verifier:**
   * Every price, range, duration, or discount is strictly bound to its canonical `item_id` (`SRV_001 -> 500`).
   * Every operational policy (`parking_available`, `home_visit_available`, `insurance_cashless`, `credit_udhaar_allowed`) is stored as an explicit **Boolean/Enum Policy Map**.
   * The LLM is required to emit a structured JSON control header tying every quoted number to its `item_id` and every policy claim to its `policy_key` before speaking a single word.

---

## 2. PostgreSQL Schema for the Entity-Bound Canonical Fact-Graph

```sql
CREATE TABLE tenant_fact_graphs (
    fact_graph_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    status VARCHAR(25) NOT NULL CHECK (status IN ('DRAFT', 'PREFLIGHT_VERIFIED', 'ACTIVE', 'ARCHIVED')),
    
    -- Structured Canonical JSON (Strictly validated against JSON Schema v2)
    canonical_json JSONB NOT NULL,
    
    -- Compiled & Minified System Prefix for Gemini Context Caching
    compiled_prompt_prefix TEXT NOT NULL,
    gemini_cache_name VARCHAR(255),
    cache_expires_at TIMESTAMPTZ,
    
    -- Deterministic Entity-Bound Verification Map (Extracted at compile time)
    -- Example: {"SRV_001": {"exact": 500, "extra": [300]}, "SRV_002": {"min": 4500, "max": 6500}}
    entity_price_map JSONB NOT NULL DEFAULT '{}',
    
    -- Deterministic Boolean/Enum Policy Map
    -- Example: {"parking_available": true, "credit_or_udhaar_allowed": false, "cashless_insurance": "UNSPECIFIED"}
    policy_claim_map JSONB NOT NULL DEFAULT '{}',
    
    strict_bargaining_policy VARCHAR(30) NOT NULL DEFAULT 'ZERO_DISCOUNT',
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(tenant_id, version_number)
);
```

---

## 3. Canonical Fact-Graph JSON Schema Structure (v2)

```json
{
  "$schema": "https://arohha.ai/schemas/fact-graph/v2.json",
  "business_identity": {
    "legal_name": "Sri Sai Super Speciality Dental Clinic",
    "spoken_brand_name": "Sri Sai Dental Clinic",
    "category": "HEALTHCARE_CLINIC",
    "primary_language": "te-IN",
    "supported_languages": ["te-IN", "en-IN", "hi-IN"],
    "ai_persona_name": "Meera",
    "honest_disclosure_enabled": true
  },
  "operating_hours": {
    "timezone": "Asia/Kolkata",
    "schedule": {
      "mon_to_sat": [{"open": "09:30", "close": "13:30"}, {"open": "17:00", "close": "21:00"}],
      "sunday": [{"open": "10:00", "close": "13:00"}]
    },
    "holiday_overrides": ["2026-11-08"]
  },
  "verified_policy_claims": {
    "parking_available": true,
    "parking_details": "Cellar parking available for two-wheelers and 2 cars",
    "wheelchair_accessible": true,
    "home_visit_available": false,
    "cashless_insurance_accepted": "UNSPECIFIED_ESCALATE",
    "credit_or_udhaar_allowed": false,
    "max_discount_pct": 0
  },
  "catalog_and_pricing": [
    {
      "item_id": "SRV_001",
      "name": "General Dental Consultation",
      "synonyms": ["consultation", "doctor checkup", "OP fee", "tapsana"],
      "exact_price_inr": 500,
      "addon_prices_inr": [300],
      "price_type": "FIXED",
      "duration_mins": 20,
      "inclusions": ["Digital X-ray checkup if advised by doctor costs extra ₹300"],
      "negotiable": false
    },
    {
      "item_id": "SRV_002",
      "name": "Root Canal Treatment (RCT)",
      "synonyms": ["root canal", "RCT", "panti noppi surgery"],
      "min_price_inr": 4500,
      "max_price_inr": 6500,
      "price_type": "RANGE_REQUIRES_INSPECTION",
      "price_condition": "Depends on tooth position; crown charges separate",
      "negotiable": false
    }
  ],
  "commercial_guardrails": {
    "bargaining_policy": "NEVER_DISCOUNT",
    "bargaining_refusal_script": "Sir, ma clinic lo fixed transparent pricing untundi. Doctor consultation taruvatha treatment plan batti exact estimate istaru.",
    "payment_methods_accepted": ["UPI", "Cash", "Credit/Debit Cards"]
  },
  "unverified_query_protocol": {
    "action": "LOG_NEEDS_YOU_AND_PROMISE_CALLBACK",
    "callback_sla_minutes": 30
  }
}
```

---

## 4. The Three-Layer Entity-Bound "Zero-Guess" Enforcement Pipeline

### Layer 1: Mandatory Entity-Tuple Control Header from the LLM
Gemini 2.5 Flash is constrained to emit a 1-line JSON control header on the first line of every turn before streaming the spoken utterance:

```
{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500,300]}],"policy_claims":{"parking_available":true},"escalation":false}
Namaskaram! Sri Sai Dental Clinic lo general consultation fee ₹500 matrame sir, X-ray avasaram aithe ₹300 extra untundi. Mariyu cellar lo car parking facility kuda undi.
```

### Layer 2: Deterministic Sub-Millisecond Entity-Tuple & Policy AST Verifier (`< 0.5ms`)
Before the spoken text clause reaches the TTS WebSocket, the deterministic Python/Rust verifier executes four strict checks:
1. **Cross-Item Price Contamination Check:**
   * Parses all numbers/currencies in the spoken text (`[500, 300]`) and verifies that **every single number in the spoken text appears in `header.item_price_claims`**, AND for each `{item_id, quoted_inr}` pair, `quoted_inr` matches `entity_price_map[item_id]` in Redis/PostgreSQL.
   * **Result:** If the AI mentions *"Root Canal"* (`SRV_002`) in the text or header but quotes `500` (which belongs only to `SRV_001`), the check fails (`500 not in SRV_002.[4500, 6500]`).
2. **Orphan Number Check:**
   * If the spoken text contains any currency amount, percentage, or time window that is **not** declared in the control header or active session context (`dynamic_session_facts`), it is immediately blocked.
3. **Boolean Policy Claim Check:**
   * Every key-value pair in `header.policy_claims` (plus keyword intent detection for restricted words like *"insurance"*, *"discount"*, *"parking"*, *"home visit"*, *"free"*) is checked against `policy_claim_map`. If a policy is `UNSPECIFIED_ESCALATE` or `false` and the AI attempts an affirmative claim, the verifier trips.
4. **Hard Circuit-Breaker Action:**
   * On any mismatch, the verifier aborts the TTS chunk in $< 0.5\text{ ms}$, increments `zero_guess_intercepts`, and plays the deterministic safe escalation script while queuing a `"Needs You"` alert for the owner.

### Layer 3: What Can & Cannot Be Guaranteed (Honest Engineering Scope)
* **Deterministically Guaranteed ($0.00\%$ Escape Rate):** No unverified currency figure, discount percentage, operating hour, or registered boolean policy claim can be spoken unless it matches the `item_id` tuple or `policy_claim_map` for that tenant.
* **Probabilistically Monitored via QA & Evals:** Open-ended conversational phrasing, tone empathy, and non-numeric paraphrasing are continuously audited via Admin Page A07 and LLM-as-a-Judge post-call evals.
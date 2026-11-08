# DOCUMENT 05: Double-Entry Billing, Pulse Metering & Cost-Control Architecture
**Component:** Real-Time Credit Reservation, Per-Pulse Metering, Double-Entry Ledger, COGS Reconciliation, Prepaid/Postpaid Hybrid Engine  
**Internal COGS Target:** ₹1.60 – ₹2.13 / minute (`160 – 213 paise/min`)  
**Retail Pricing:** **₹6.00 / minute (`600 paise/min` = Exact `300 paise` per $30\text{s}$ pulse)** (Prepaid SMB) | Custom Volume Tiers (Postpaid Enterprise)  

---

## 1. Whole-Paise Accounting Rule (Zero Fractional Paise Drift)
To guarantee that our double-entry PostgreSQL ledger and Redis atomic counters never suffer from floating-point or half-paisa rounding discrepancies:
* **Standard Retail Rate:** **₹6.00 / minute (`600 paise / min`)**.
* **Billing Pulse Unit:** **$30\text{ seconds}$ (`300 paise / pulse` = ₹3.00 per $30\text{s}$ pulse)**.
* Every wallet top-up, pulse reservation, usage deduction, and refund is an exact integer multiple of `1 paisa` (`BIGINT` in PostgreSQL, integer string in Redis).
* For Enterprise Postpaid accounts with custom volume pricing (e.g., ₹4.50/min = `225 paise` per $30\text{s}$ pulse, or ₹4.80/min = `240 paise` per $30\text{s}$ pulse), contracts are constrained to **even paise per minute** so that every $30\text{s}$ pulse is always a whole integer in paise.

---

## 2. Granular Internal COGS Model (Per 1-Minute Call Benchmark)

Every call record calculates its exact internal Cost of Goods Sold (COGS) using this real-time formula:

$$\text{COGS}_{\text{call}} = C_{\text{telco}} + C_{\text{asr}} + C_{\text{llm}} + C_{\text{tts}} + C_{\text{infra}} + C_{\text{whatsapp}}$$

| Cost Layer | Provider & Billing Unit | Usage per 1-Min Call | Exact Unit Cost (INR) | Effective Cost / Min |
| :--- | :--- | :--- | :--- | :--- |
| **1. Telephony Ingress/Egress** | Exotel / Tata Tele ($30\text{s}$ pulses) | $2\text{ pulses}$ ($60\text{s}$) | ₹0.20 / $30\text{s}$ pulse | **₹0.40 (`40 paise`)** |
| **2. Streaming Indic ASR** | Sarvam Saaras (VAD-gated speech seconds) | $\sim 24\text{ seconds}$ user speech | ₹0.0166 / second | **₹0.40 (`40 paise`)** |
| **3. LLM Reasoning** | Gemini 2.5 Flash (75% Prefix-Cached) | $8\text{k}$ cached in + $350$ out tokens | Cached + Output rate | **₹0.25 (`25 paise`)** |
| **4. Streaming Indic TTS** | Sarvam Bulbul v4 Flash (Per character) | $\sim 640\text{ characters}$ spoken | ₹0.0005 / character | **₹0.32 (`32 paise`)** |
| **5. Media & Compute Infra** | AWS `ap-south-1` LiveKit + Krisp + Redis | $60\text{ seconds}$ worker slot | ₹0.003 / second | **₹0.18 (`18 paise`)** |
| **6. Post-Call WhatsApp Card** | Meta Cloud API (Utility Template) | Amortized across call length | ₹0.125 / template | **₹0.05 (`5 paise`)** |
| **TOTAL INTERNAL COGS** | **Full Sovereign Stack** | **1 Resolved Minute** | — | **₹1.60 / min (`160 paise`)** |
| **RETAIL PREPAID PRICE** | **Arohha Standard Rate** | **$30\text{s}$ Customer Pulse** | **₹3.00 (`300 paise`) / $30\text{s}$ pulse** | **₹6.00 / min (`600 paise`)** |
| **GROSS CONTRIBUTION** | **Net Platform Margin** | — | — | **₹4.40 / min (`73.33%`)** |

---

## 3. Real-Time In-Call Pulse Reservation Engine (Redis Lua Script)

### 3.1 Atomic Redis Lua Script (`packages/database/redis_lua/reserve_pulse.lua`)
```lua
-- KEYS[1] = wallet:bal:{tenant_id}
-- KEYS[2] = call:lease:{call_id}
-- ARGV[1] = pulse_cost_paise (e.g., 300)
-- ARGV[2] = billing_mode ('PREPAID_WALLET' or 'POSTPAID_ENTERPRISE')
-- ARGV[3] = credit_limit_paise (0 for prepaid, e.g. 50000000 for enterprise)

local current_bal = tonumber(redis.call('GET', KEYS[1]) or '0')
local pulse_cost = tonumber(ARGV[1])
local mode = ARGV[2]
local credit_limit = tonumber(ARGV[3])

if mode == 'PREPAID_WALLET' and (current_bal < pulse_cost) then
    return {0, current_bal} -- 0 = INSUFFICIENT_FUNDS
end

if mode == 'POSTPAID_ENTERPRISE' and ((current_bal + credit_limit) < pulse_cost) then
    return {0, current_bal}
end

local new_bal = redis.call('DECRBY', KEYS[1], pulse_cost)
redis.call('HINCRBY', KEYS[2], 'reserved_paise', pulse_cost)
redis.call('HINCRBY', KEYS[2], 'reserved_pulses', 1)
redis.call('EXPIRE', KEYS[2], 60)

return {1, new_bal} -- 1 = PULSE_RESERVED_OK
```

---

## 4. PostgreSQL Double-Entry Ledger Schema (Strictly Whole Paise)

```sql
CREATE TABLE billing_accounts (
    account_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID UNIQUE NOT NULL REFERENCES tenants(tenant_id),
    billing_mode VARCHAR(25) NOT NULL CHECK (billing_mode IN ('PREPAID_WALLET', 'POSTPAID_ENTERPRISE')),
    
    -- Rate Card Configuration (Must be an even integer in paise so 30s pulse is whole paise)
    rate_per_minute_paise BIGINT NOT NULL DEFAULT 600 CHECK (rate_per_minute_paise % 2 = 0), -- ₹6.00 = 600 paise
    pulse_duration_seconds INTEGER NOT NULL DEFAULT 30,
    pulse_cost_paise BIGINT GENERATED ALWAYS AS (rate_per_minute_paise / 2) STORED, -- Exact 300 paise
    
    wallet_balance_paise BIGINT NOT NULL DEFAULT 0,
    credit_limit_paise BIGINT NOT NULL DEFAULT 0,
    auto_recharge_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    auto_recharge_threshold_paise BIGINT NOT NULL DEFAULT 12000, -- ₹120 (20 mins remaining)
    auto_recharge_amount_paise BIGINT NOT NULL DEFAULT 120000,   -- ₹1,200 (200 mins pack)
    razorpay_mandate_id VARCHAR(120),
    
    gstin VARCHAR(20),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```
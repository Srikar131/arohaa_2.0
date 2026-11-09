# Cost Model

Replaces Doc 05's ₹1.60 per minute. Sources are marked: **M** measured in Phase 0, **P** published or from the founder's account, **A** assumption.

Exchange rate: ₹94.1402 per USD (RBI, FBIL rate as at 1:00 pm on 6 November 2026). The spend ledger uses this plus 5% as a safety margin. The figures below use the plain rate.

All per-minute figures are net of GST. Wallet top-ups are exclusive of 18% GST (FR-24), so ₹600 of credit costs the customer ₹708.

## 1. Variable cost per billed minute

| Layer | Basis | ₹ per minute | Source |
| :--- | :--- | ---: | :--- |
| Telephony, inbound | Plivo local number, billed every 30 seconds | 0.376 | P, founder's account |
| ASR | Sarvam Realtime, billed on all streamed audio, silence included | 0.49 | P; billing of silence seen in the smoke test (n=5), unconfirmed against an invoice |
| TTS | Sarvam Bulbul v4 Flash at ₹2.00 per 1,000 characters, 640 characters per minute (Doc 05) | 1.28 | P price, A characters |
| WhatsApp | ₹0.115 per utility message, spread over a 2.5-minute call | 0.046 | P, mock today |
| Payment gateway | 2% of the ₹7.08 the customer pays, with the GST on the fee recovered as input credit (FR-24) | 0.142 | P |
| Voice workers | One `c7i.2xlarge` at 22 calls and 30% average use | 0.08 | P price, A use |
| **Subtotal before the LLM** | | **2.41** | |

The promotional ₹1.00 per 1,000 characters for TTS ends on 2026-11-12, so it is not used.

### LLM, at 4 turns per minute (assumption)

Per-turn cost is measured from 1,200 requests with an 8,000-token business prefix, converted to the plain exchange rate.

| Model and cache | ₹ per turn (M) | ₹ per minute at 4 turns |
| :--- | ---: | ---: |
| `gemini-3.5-flash`, implicit | 0.457 | 1.83 |
| `gemini-3.5-flash`, explicit | 0.187 | 0.75 |
| `gemini-3.5-flash-lite`, implicit | 0.152 | 0.61 |
| `gemini-3.5-flash-lite`, explicit | 0.043 | 0.17 |

Explicit caching also costs about ₹0.77 per hour of storage per tenant (about ₹555 per month if always warm), plus ₹0.25 to ₹1.27 per creation, so it suits only busy tenants. On Flash-Lite it saves about ₹0.44 per minute, so an always-warm cache pays for itself at about 1,300 billed minutes per month. On Flash it saves about ₹1.08 per minute, so it pays for itself at about 510. FR-35 sets the switch there, subject to Wave 1 confirming the explicit tier's P95, with Flash on implicit caching as the default below it. At the switch the all-in cost is still about ₹4.24 per minute, and it falls toward ₹3.16 as volume grows.

### Total and margin at ₹6.00 per minute

| Model and cache | COGS ₹ per minute | Margin ₹ | Margin % |
| :--- | ---: | ---: | ---: |
| `gemini-3.5-flash`, implicit | 4.24 | 1.76 | 29% |
| `gemini-3.5-flash`, explicit | 3.16 | 2.84 | 47% |
| `gemini-3.5-flash-lite`, implicit | 3.02 | 2.98 | 50% |
| `gemini-3.5-flash-lite`, explicit | 2.58 | 3.42 | 57% |

Doc 05's figures (₹1.60, 73.33%) do not hold. FR-36 replaces Doc 09:107's 65% margin flag with 22% on implicit-cache tenants and 40% on explicit-cache tenants.

₹6.00 is exclusive of GST (FR-24), so net revenue stays ₹6.00 per minute and the customer pays ₹7.08.

A call transferred to a human also pays an outbound leg, from ₹0.20 per minute (P).

Sensitivity: each extra turn per minute adds ₹0.46 on Flash implicit and ₹0.15 on Flash-Lite implicit.

## 2. Monthly fixed costs

On-demand Mumbai, 730 hours, at Doc 08's sizing. Sources and arithmetic are in `engineering/vendor-check/06-infra-cost.md`.

| Item | ₹ per month |
| :--- | ---: |
| Always-on platform (3 API nodes, EKS, RDS Multi-AZ, Redis, NAT, load balancers, KMS) | 1,10,215 |
| 2 always-on GPUs (`g6e.2xlarge`) | 3,70,092 |
| Each voice worker node | 24,534 |
| Each dedicated phone number | 200 |

Possible additions:

| Item | Cost | Why |
| :--- | :--- | :--- |
| Gemini Single Zone Provisioned Throughput, 1 unit | about ₹2,79,600 per month on a 1-month term (about ₹1,24,200 for 1 week) | The only documented India ML-processing commitment (SC-132) |
| Plivo Enterprise | from ₹1,00,000 per month | Needed above 50 concurrent calls (SC-179) |

Storage, data transfer and observability are usage-based and not included.

## 3. Break-even, billed minutes per month

| Model and cache | Platform only (₹1,10,215) | Platform plus 2 GPUs (₹4,80,307) |
| :--- | ---: | ---: |
| `gemini-3.5-flash`, implicit | 62,600 | 2,72,900 |
| `gemini-3.5-flash`, explicit | 38,800 | 1,69,100 |
| `gemini-3.5-flash-lite`, implicit | 37,000 | 1,61,200 |
| `gemini-3.5-flash-lite`, explicit | 32,200 | 1,40,400 |

## 4. Small tenants

A tenant using only the ₹600 starter pack (100 minutes) with a dedicated number at ₹200 per month:

| Model | Revenue | Cost | Result |
| :--- | ---: | ---: | ---: |
| `gemini-3.5-flash`, implicit | ₹600 | ₹624 | loses ₹24 |
| `gemini-3.5-flash-lite`, implicit | ₹600 | ₹502 | earns ₹98 |

FR-34 changes this. The shared pool is ₹0 on the starter pack, and a dedicated number carries a ₹199 monthly fee, waived at 300 billed minutes. On `gemini-3.5-flash` implicit at 100 minutes, a shared-pool tenant earns ₹176 and a dedicated-number tenant earns ₹175. Shared numbers depend on carrier headers that are unproven (SC-173).

## 5. Open inputs

- Real turns per minute and characters per minute, from pilots.
- Whether Sarvam bills silence, and how Telugu characters are counted, from a real invoice.
- Whether Zentrunk has its own rate at Plivo.
- Whether explicit-cache storage counts toward the A04 margin alert. It is read as not counted, because at 510 minutes it would cancel the whole saving (FR-36).
- Single Zone Provisioned Throughput (SC-132). Model tiers are set by FR-28 and ADR-002.

# Cost Model

Replaces Doc 05's ₹1.60 per minute. Sources are marked: **M** measured in Phase 0, **P** published or from the founder's account, **A** assumption.

Exchange rate: ₹94.1402 per USD (RBI, FBIL rate as at 1:00 pm on 6 November 2026). The spend ledger uses this plus 5% as a safety margin. The figures below use the plain rate.

All per-minute figures are before GST, which is an open founder decision (SC-075).

## 1. Variable cost per billed minute

| Layer | Basis | ₹ per minute | Source |
| :--- | :--- | ---: | :--- |
| Telephony, inbound | Plivo local number, billed every 30 seconds | 0.376 | P, founder's account |
| ASR | Sarvam Realtime, billed on all streamed audio, silence included | 0.49 | P; billing of silence seen in the smoke test (n=5), unconfirmed against an invoice |
| TTS | Sarvam Bulbul v4 Flash at ₹2.00 per 1,000 characters, 640 characters per minute (Doc 05) | 1.28 | P price, A characters |
| WhatsApp | ₹0.115 per utility message, spread over a 2.5-minute call | 0.046 | P, mock today |
| Payment gateway | 2% plus 18% GST on the fee, on ₹6.00 | 0.142 | P |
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

Explicit caching also costs about ₹0.77 per hour of storage per tenant (about ₹555 per month if always warm), plus ₹0.25 to ₹1.27 per creation, so it suits only busy tenants.

### Total and margin at ₹6.00 per minute

| Model and cache | COGS ₹ per minute | Margin ₹ | Margin % |
| :--- | ---: | ---: | ---: |
| `gemini-3.5-flash`, implicit | 4.24 | 1.76 | 29% |
| `gemini-3.5-flash`, explicit | 3.16 | 2.84 | 47% |
| `gemini-3.5-flash-lite`, implicit | 3.02 | 2.98 | 50% |
| `gemini-3.5-flash-lite`, explicit | 2.58 | 3.42 | 57% |

Doc 05's figures (₹1.60, 73.33%) do not hold. Doc 09:107's 65% margin flag would trip on every tenant.

If ₹6.00 includes 18% GST, revenue is ₹5.08 per minute and each margin above falls by ₹0.92.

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

Shared numbers would remove the ₹200, but they depend on carrier headers that are unproven (SC-173).

## 5. Open inputs

- Real turns per minute and characters per minute, from pilots.
- Whether Sarvam bills silence, and how Telugu characters are counted, from a real invoice.
- Whether Zentrunk has its own rate at Plivo.
- Whether ₹6.00 includes GST (SC-075).
- Model choice (ADR-002) and Single Zone Provisioned Throughput (SC-132).

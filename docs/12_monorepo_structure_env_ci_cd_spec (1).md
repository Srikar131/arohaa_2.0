# DOCUMENT 12: Monorepo Folder Architecture, Master Environment Variable Inventory & CI/CD Pipeline Spec
**Component:** Repository Layout, Service Boundaries, Master `.env` Template (100% India-Pinned + Explicit Mock Stand-Ins), Docker/Kubernetes Deployment Pipeline  
**Stack:** Turborepo (Next.js 15 / React 19 Frontend + FastAPI / Python 3.12 Pipecat Voice Workers + PostgreSQL 16 + Redis 7.2)  

---

## 1. Production Monorepo Directory Structure (`arohha-core/`)

```
arohha-core/
├── docs/                                      # All 13 Core Architecture, PRD & Team Playbook .md Files
│   ├── 01_master_prd_and_user_journeys.md
│   ├── ...
│   └── 13_agentic_team_charter_and_role_playbooks.md
│
├── apps/
│   ├── customer-web/                          # app.arohha.ai (Pages P01 - P07)
│   ├── superadmin-web/                        # admin.arohha.ai (Pages A01 - A07)
│   ├── api-gateway/                           # api.arohha.ai (FastAPI Control Plane)
│   └── voice-orchestrator/                    # Real-Time Sub-655ms Pipecat + LiveKit Worker
│       ├── pipeline/sip_diversion_router.py   # RFC 5806 + History-Info + Dedicated DID Fallback
│       ├── pipeline/krisp_smartturn_vad.py    # 8kHz Denoising & Two-Tier Barge-In
│       ├── pipeline/sarvam_asr_stream.py      # Streaming Indic ASR + Mumbai Chirp-2 Fallback
│       ├── pipeline/gemini_cached_agent.py    # Pinned Fact-Graph + Entity-Tuple Control Header
│       ├── pipeline/zero_guess_verifier.py    # Entity-Bound (item_id, price, policy_key) AST Verifier
│       ├── pipeline/prosody_phoneme_prep.py   # Track A Lexicon + Currency Normalizer
│       ├── pipeline/bulbul_orpheus_tts.py     # Streaming TTS + Self-Hosted Open-Weight LoRA Runner
│       └── mocks/                             # Explicit Stand-In Mocks (Blocked from Prod Release)
│
├── packages/
│   ├── database/
│   │   ├── migrations/001_init_arohha_schema.sql
│   │   └── redis_lua/reserve_pulse.lua        # Whole-Paise (300 paise / 30s) Atomic Pulse Script
│   └── shared-schemas/                        # OpenAPI 3.1 + JSON Schema v2 Contracts
│
├── infra/
│   ├── terraform/aws-mumbai-ap-south-1/       # EKS, RDS Multi-AZ, ElastiCache, g6e.2xlarge GPU Pool
│   └── docker/docker-compose.local.yml
└── .env.example
```

---

## 2. Master `.env.example` (100% India-Sovereign Endpoints + Mock Stand-In Flags)

```ini
# ============================================================================
# 0. BUILD & MOCK GUARDRAILS (BLOCKS PRODUCTION DEPLOY IF ANY MOCK IS TRUE)
# ============================================================================
NODE_ENV=development
ALLOW_MOCK_PROVIDERS=true # MUST be false in production CI/CD gate

# ============================================================================
# 1. CORE INFRASTRUCTURE & DATA LAYER (AWS MUMBAI ap-south-1 STRICTLY PINNED)
# ============================================================================
AWS_REGION=ap-south-1
DATABASE_URL=postgresql://arohha_app:STRONG_PASS@arohha-rds.ap-south-1.rds.amazonaws.com:5432/arohha_prod?sslmode=require
REDIS_CLUSTER_URL=rediss://arohha-redis.ap-south-1.cache.amazonaws.com:6379
AWS_S3_RECORDINGS_BUCKET=arohha-prod-mumbai-call-vault
AWS_KMS_DPDP_KEY_ARN=arn:aws:kms:ap-south-1:123456789012:key/dpdp-pii-encryption-key

# ============================================================================
# 2. REAL-TIME MEDIA, WEBRTC & SIP INGRESS (LIVEKIT + KRISP)
# ============================================================================
LIVEKIT_URL=wss://media-mum.arohha.ai
LIVEKIT_API_KEY=APImumLiveKitKeyXXXX
LIVEKIT_API_SECRET=SecretLiveKitMumXXXX
LIVEKIT_SIP_INGRESS_HOST=sip.arohha.ai
KRISP_VIVA_SDK_LICENSE_KEY=krisp_8khz_telco_license_xxxx

# ============================================================================
# 3. INDIAN TELEPHONY & SIP TRUNK PROVIDERS (MUMBAI / HYDERABAD SBCs)
# ============================================================================
EXOTEL_ACCOUNT_SID=arohha_exotel_mum_sid
EXOTEL_API_KEY=exo_key_xxxx
EXOTEL_API_TOKEN=exo_token_xxxx
EXOTEL_SHARED_INGRESS_DID=+914047362900

AIRTEL_IQ_SIP_TRUNK_URI=sip:trunk-mum.airteliq.in:5061;transport=tls
TATA_TELE_1601_SERIES_CLI=+911601402910
TATA_TELE_140_SERIES_CLI=+911408821900

# ============================================================================
# 4. 100% INDIA-SOVEREIGN ASR, LLM & TTS (PRIMARY + INDIA-ONLY FALLBACKS)
# ============================================================================
SARVAM_API_KEY=sk_sarvam_live_xxxx
SARVAM_ASR_WS_URL=wss://api.sarvam.ai/speech-to-text-translate/ws
SARVAM_TTS_WS_URL=wss://api.sarvam.ai/text-to-speech/ws

# Primary LLM: Google Vertex AI Mumbai (asia-south1) | Fallback 1: Delhi (asia-south2)
GOOGLE_VERTEX_PROJECT_ID=arohha-sovereign-prod
GOOGLE_VERTEX_PRIMARY_LOCATION=asia-south1
GOOGLE_VERTEX_FALLBACK_LOCATION=asia-south2
GEMINI_PRIMARY_MODEL=gemini-2.5-flash
GEMINI_INGESTION_MODEL=gemini-2.5-pro

# Fallback 2 (LLM) & Track B Open-Weight LoRA TTS: Self-Hosted on AWS Mumbai g6e.2xlarge
MUMBAI_SELF_HOSTED_VLLM_URL=http://vllm-qwen32b.arohha-gpu.internal:8000/v1
MUMBAI_OPEN_TTS_ORPHEUS_URL=ws://orpheus-indic-tts.arohha-gpu.internal:8080/ws
GOOGLE_CLOUD_SPEECH_MUMBAI_ENDPOINT=asia-south1-speech.googleapis.com

# ============================================================================
# 5. WHATSAPP UTILITY BRIDGE & RAZORPAY WHOLE-PAISE UPI BILLING (₹6.00/MIN)
# ============================================================================
META_WA_PHONE_NUMBER_ID=109283746512345
META_WA_SYSTEM_USER_TOKEN=EAAGm0PX4ZCpsBAXXXX
META_WA_WEBHOOK_VERIFY_TOKEN=arohha_wa_verify_secret

RAZORPAY_KEY_ID=rzp_live_XXXX
RAZORPAY_KEY_SECRET=rzp_secret_XXXX
RAZORPAY_WEBHOOK_SECRET=rzp_wh_secret_XXXX
DEFAULT_RATE_PAISE_PER_MIN=600
DEFAULT_PULSE_PAISE_30S=300
```
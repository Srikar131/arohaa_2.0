# ADR-003: Speech providers

**Status:** Accepted for Phase 0 (Chief Architect). Production is gated on SC-140.

**Decision.**
- Primary ASR is Sarvam Realtime, `saaras:v3-realtime` or `saaras:v4`, chosen by the latency spike.
- Primary TTS is Sarvam `bulbul:v4-flash` (SC-143).
- Cartesia `sonic-3.6` is used only under FR-08's scoped exception, and is never a failover path.
- Today there is no working India-based ASR or TTS fallback (SC-151). A Sarvam failure sends the call to a human.

**Rejected.** Google Chirp 2 and Cloud Text-to-Speech as fallbacks, because they are not available as the specs assumed (SC-146, SC-147). Naming `Orpheus-Indic-3B` or the other models that do not exist (SC-148).

**Next.** Fallback candidates are evaluated in Sprint 2 (S2-12): Amazon Transcribe in `ap-south-1`, self-hosted open-weight models, and Azure Speech in `centralindia` if the founder approves a new vendor.

**Consequences.** Sarvam is a single point of failure for the AI path, carried as a known risk. The human bypass keeps calls connected.

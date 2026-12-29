# Commercial Cost Model — Vāchaspati AI

All unit rates below are **configurable estimates** stored in `vachaspati_private.vachaspati_provider_costs` — verify against live provider invoices and actual hosting bills before setting commercial credit package prices.

## 1. Estimated Variable Cost per Voice Minute (Illustrative Assumptions)

| Component | Free-LLM Profile (USD/min) | Paid-LLM Profile (USD/min) | Basis |
|---|---|---|---|
| **ASR** (Faster-Whisper GPU / Sherpa CPU) | \$0.0025 – \$0.0030 | \$0.0025 – \$0.0030 | Amortized self-hosted compute |
| **LLM** (~6 turns/min, ~1.5k tokens/min) | \$0.0000* | \$0.0015 | *Free models have rate limits & zero SLA |
| **TTS** (~700 chars/min) | \$0.0011 | \$0.0011 | Kokoro ONNX amortized compute |
| **Media Transport** (LiveKit SFU + egress) | \$0.0040 | \$0.0040 | Bandwidth + SFU overhead |
| **Database & Redis** | \$0.0008 | \$0.0008 | Amortized managed tier |
| **Estimated Total Variable Cost** | **~\$0.0084 – \$0.0089 / min** | **~\$0.0099 – \$0.0104 / min** | Excludes fixed idle infra & retries |

## 2. Important Commercial Warnings
1. **Free OpenRouter models are NOT zero-risk commercial infrastructure:** they have rate limits, cold latency variance, and provider churn. Use paid primary models for SLA-backed plans.
2. **Failed upstream calls & idle GPU time:** account for 10–20% retry/waste margin and fixed monthly server floor (e.g., idle GPU VM or managed LiveKit base fee).
3. **Existing credit package prices are UNCHANGED:** no commercial pricing tables were altered during this migration.
4. **Gross Margin Formula:** `Gross Margin % = (Revenue per min - Variable Cost per min - Amortized Idle Infra per min) / Revenue per min`.

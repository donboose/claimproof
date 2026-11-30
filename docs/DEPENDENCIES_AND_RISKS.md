# ClaimProof — dependencies and risks

ClaimProof runs fully without any paid service: browser voice plus a built-in rule-based brain. Every external provider sits behind a provider-agnostic interface (`services/providers/stt.py`, `tts.py`, `llm.py` on the backend and `frontend/src/voice/engines.ts` on the frontend). Each is optional, has a timeout, and falls back to the next option. Prices below are cost *drivers*, not quotes: check each vendor's current pricing before planning a budget.

## Third-party services

| Service | Used for | Cost driver | If too expensive or down |
|---|---|---|---|
| **Sarvam AI** — `saaras:v4` STT, `bulbul:v3` TTS | Primary speech layer for Indian languages and code-mixed Hindi/English. STT runs in `codemix` mode so English medical terms stay in Latin script. | Per audio second (STT) and per character (TTS). Driven by the number of coordinator turns and doctor calls per case (roughly 1–3 minutes of audio per case). | Automatic fallback to browser Web Speech, with a UI toast. Typed input always works. Later: self-hosted AI4Bharat IndicConformer (STT) and Indic TTS models on one GPU. |
| **BHASHINI** (Government of India) | Alternative Indian-language STT/TTS/translation. Interface stub only. | Free or subsidised public APIs; requires registration and has rate limits. | Not wired yet. It's a drop-in candidate behind the same STT interface if Sarvam pricing or availability becomes a problem. |
| **Google Cloud Speech-to-Text** | Alternative STT. Interface stub only. | Per audio minute. | Not wired. Same interface. |
| **OpenAI / Anthropic / Gemini** | Optional LLM for intent parsing and value extraction from notes/reports when language goes beyond the rule-based vocabulary. | Per token. Small prompts (one utterance or one document) on small models (`gpt-4o-mini`, `claude-haiku-5-5`, `gemini-2.5-flash` by default), with a few calls per case. | One retry, then the rule-based brain. Outputs are schema-validated, unknown fields are dropped, snippets must be grounded in the source text, and a doctor's "yes" must also pass the deterministic detector. Later: a self-hosted open model (e.g. a small Llama/Qwen-class model) with the same guarded interface. |
| **Browser Web Speech API** (Chrome/Edge) | Keyless STT/TTS in demo mode. | Free. Chrome sends audio to Google's speech service, which matters for real patient data. | Firefox/Safari get a "Use Chrome/Edge for voice, or set SARVAM_API_KEY" banner and typed input. Hindi TTS depends on installed OS voices (falls back to on-screen text). |
| **Telephony** (Exotel / Twilio) | Calling the doctor. Out of scope; a stub exists at `GET /api/doctor/telephony`. | Per minute plus number rental. | The Doctor Console (browser or phone) is the channel today. |
| **PostgreSQL 16, FastAPI, React, reportlab, pypdf** | Core app (open source, bundled in Docker). | Hosting only. | — |

## Fallback chain

```mermaid
flowchart LR
    S1[Sarvam STT] -->|error / no key| S2[Browser Web Speech] -->|unsupported / mic denied| S3[Typed input]
    L1[Keyed LLM] -->|invalid JSON ×2 / HTTP error / timeout / no key| L2[Rule-based brain]
    T1[Sarvam TTS] -->|error / no key| T2[Browser speechSynthesis] -->|no voice for language| T3[On-screen text]
```

## Risks and mitigations

- **Clinical safety (hallucinated values).** Mitigations:
  - values are stored only with a grounded snippet;
  - clinical fields can be verified only by the doctor after a readback;
  - confirmed values are protected;
  - everything is audited.

  These rules live in the state machine, not in prompts, so they hold whichever provider is used.
- **Speech recognition errors** (accents, ward noise, Hinglish). Mitigations:
  - a readback before saving;
  - corrections by voice;
  - code-mixed STT mode;
  - the coordinator can always type or edit fields manually (doctor-confirmed fields excepted).
- **Patient data privacy.** The demo uses synthetic data only. Real use needs:
  - DPDP Act compliance;
  - India-region processing (Sarvam / BHASHINI or self-hosted models rather than browser speech);
  - authentication, encryption at rest and retention policies.
- **Insurer format drift.** Formats are JSON data files, so adding or changing an insurer is a data change, not a code change. Real formats must be validated with each TPA.
- **Vendor lock-in or price changes.** Provider-agnostic interfaces, the rule-based mode and the self-hosted open-model path (IndicConformer / IndicTrans / open LLMs) keep switching costs low.
- **Coverage-decision liability.** ClaimProof drafts documents only. It never predicts or decides coverage, and a human approves and submits through the existing TPA portal.

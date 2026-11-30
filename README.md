# ClaimProof

**Open http://localhost:3000 in Chrome or Edge and allow microphone access.**

ClaimProof is a voice-first AI insurance desk for small Indian hospitals. The insurance coordinator talks to it in English, Hindi or Hinglish to open a cashless pre-authorisation case. ClaimProof reads the clinical notes and reports and fills the insurer's form, keeping a source snippet for every value. It works out exactly what is missing for that insurer and asks the treating doctor a short voice question for those items only. It reads the doctor's answer back and saves nothing until the doctor says "yes". It then drafts the pre-auth PDF package and TPA query responses for the coordinator to review and approve. Every value records where it came from and who verified it. ClaimProof never invents clinical information, never makes coverage decisions and never submits anything on its own.

![Coordinator desk after reading the sample documents](docs/screenshots/02_after_documents.png)

## Quick start

```bash
docker compose up --build
```

Then open http://localhost:3000 in Chrome or Edge and allow the microphone. Open the **Doctor Console** (top right, or http://localhost:3000/doctor) in a second tab or on a phone on the same network. No `.env` file and no API keys are needed. The 3-minute walkthrough is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

Tap the mic button, or hold **Space**, to talk. Every screen also has a "Type instead…" box. If you run an older build and the schema has changed, reset the database once with `docker compose down -v`.

## Everything by voice
- **Find a patient by anything you remember:** "the one with the cancer", "kidney stone wala patient", "Dr. Rane ke patients", "the old lady who broke her hip", "दिल वाला मरीज़". One match opens that patient; several are read out ("1, bed 305, Meena Shah… 2, bed 404, Suresh Iyer…") and you answer "the first one", "Meena", "the breast one" or "305". With a key, the model matches by meaning against the admitted-patient list, and its picks are checked against the register. Without a key, a keyword search with medical synonyms does the same. A new case for a patient found by description is confirmed first ("Do you mean bed 309, Anjali Deshmukh…?").
- **Hospital records without uploads:** after a case is created, the agent offers to read that bed's clinical note, reports and policy card from the mock hospital system (HIS); "fetch the records" or "reports nikalo" does it at any time. The policy card also sets the insurer's form. Upload and the on-screen buttons remain only as fallbacks.
- **13 synthetic admitted patients** (`backend/app/seed/patients.py`): appendicitis (the scripted demo, bed 204), gallstones, ovarian cyst, breast and stomach cancer, ureteric stone, hip fracture, triple-vessel heart disease, fibroids, ACL tear, cataracts and hernia, across two mock insurers. Each has a clinical note, an investigation report (USG, CT, MRI, X-ray, angiography, biopsy or biometry), a CBC and a policy card, all fictional.

## The agent (with a model key)
With a model key, ClaimProof runs as a tool-calling agent: the model decides what to look up and what to do, and code decides what is allowed. Each role (insurance desk, doctor) gets its own small set of typed tools (32 in all): look up patients, fields, documents and readiness; create cases, record stated details, read hospital records, ask the doctor, register TPA queries, generate and approve; and for the doctor, queue navigation, answering, corrections, notes and messages to the desk. Code in `backend/app/agent/executor.py` enforces the rules whatever the model asks for:
- **Permissions come from the login, never from speech.** The desk cannot confirm clinical data, and the doctor cannot generate or approve. A doctor can change only their own patients.
- **Values must be in the user's words.** Every recorded value carries the exact words it came from, and the server checks them against the transcript. Amounts and policy numbers are formatted from those words.
- **Sensitive actions take two steps.** Generating, approving, overwriting a doctor-confirmed field and saving a command first return a readback written by code. Only a plain spoken "yes" (decided in code, never by the model) runs exactly the stored call. "Yes but…" is not a yes.
- **The doctor's clinical answers are only staged.** They are read back and saved only by the doctor's own yes. The model has no confirm tool.
- **Patient identity:** one patient can be changed per request. A patient found by description ("the lady with fibroids") is named back before anything changes.
- **Answers are checked:** a number or code in a reply that no tool returned is rewritten once, then replaced. Replies telling the user to click or upload are rewritten.
- **Limits:** 6 model steps, 10 tool calls and duplicate-call refusal per turn, and a 15 s turn deadline (`AGENT_DEADLINE_S`).
- **Fallback ladder:** primary model → `FALLBACK_MODEL` → the rule-based desk, with a spoken note that only basic commands work.

**Saved commands:**
- "Save that as prep case" turns the previous request's actions into a routine with a bed slot ("prep case bed 402").
- "Whenever I say morning list, list the pending cases" saves a shortcut.
- Commands are per user. They can be shared with the desk, listed and deleted by voice.
- A routine still stops at every confirmation, and "approve/confirm everything" commands are refused.
- After the same sequence is repeated three times in a week, ClaimProof offers once to save it.

The doctor console gets a doctor picker and a hands-free assistant: "what's pending?", "next", "for 204 it's two days, not since yesterday", "add a note…", "tell the desk…", "later". Each reply on the desk has a "What did it do?" link that shows the tools called, what the guardrails refused, latency and tokens (`/api/agent/traces`). `AGENT_VERSION=v1` switches back to the older intent router.

**Measured** (live, DeepSeek V4.1 Flash via OpenRouter, `e2e/agent_eval.py`, each scenario on a fresh throwaway database): 73–74 of 74 scenarios pass across patient finding, questions, case building, the doctor, saved commands, Hindi/Hinglish and a 12-scenario red-team set (all 12 pass). Median turn 2.4 s, p90 3.8 s. A full run of 97 turns costs about $0.03.

## Demo mode vs. keyed mode

| | Demo mode (no keys, the default) | Keyed mode (optional, via `.env`) |
|---|---|---|
| Speech-to-text | Browser Web Speech API (Chrome/Edge) | Sarvam AI `saaras:v4` (code-mixed Hindi/English) when `SARVAM_API_KEY` is set |
| Text-to-speech | Browser `speechSynthesis` | Sarvam AI `bulbul:v3` |
| Understanding / extraction | Built-in rule-based brain (regex intents in English, romanised Hindi and Devanagari, number words, durations, findings) | OpenAI, Anthropic or Gemini (`LLM_PROVIDER=auto` picks the first keyed one) |
| Fallback | — | Any provider error or timeout falls back to browser voice or the rule-based brain |

Any OpenAI-compatible endpoint works for the LLM, including OpenRouter (`OPENAI_BASE_URL=https://openrouter.ai/api/v1`, `OPENAI_MODEL=<model id>`) and local vLLM servers. When a key is set, the LLM does the understanding, with the recent conversation, the open case and any pending question as context (so a reply like "204" after "Which bed number?" is understood). The rule-based parser is the keyless and rate-limited fallback, and it also formats values (policy numbers, rupee amounts) and fills fields the model missed. The doctor's spoken "yes" is always checked deterministically. `LLM_TIMEOUT_S` (default 20) is a hard limit per call. `LLM_REASONING=off` (default) asks OpenRouter reasoning models to skip thinking, which cut one model from about 12 s to 1.5 s per turn. After a rate limit (HTTP 429) the app uses the rules for 60 s.

The header badges show what is active. The yellow banner says when the app is in demo mode. To use keys, copy `.env.example` to `.env`, fill in only what you have, and run `docker compose up` again. `.env` is gitignored. **Tested live: the LLM path through OpenRouter (the full demo flow completes) and Sarvam speech-to-text and text-to-speech. Anthropic and Gemini direct have only been tested with mocked HTTP.** With Sarvam on, the browser only uploads clips that contain speech: recording stops 1.8 s after you stop talking, gives up after 8 s of silence, and clips under 0.6 s are never sent. Sarvam STT is billed per minute of audio.

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        C[Coordinator Desk<br/>voice + typed fallback]
        D[Doctor Console /doctor<br/>voice Q&A]
    end
    subgraph App["FastAPI app :3000 (serves the React build)"]
        A[Agent<br/>intent → controlled tools]
        T[tools.py<br/>only path to change state]
        S[case_state.py<br/>field state machine + audit]
        V[validation.py<br/>per-insurer readiness]
        X[documents.py<br/>extraction + snippet grounding]
        Q[doctor_queue.py<br/>ask → readback → yes]
        P[pdf_gen.py<br/>package + TPA letters]
        E[SSE /api/events]
        L[LLM layer<br/>rules ⟵ fallback ⟵ OpenAI/Anthropic/Gemini]
        VO[Voice API<br/>Sarvam STT/TTS]
    end
    DB[(PostgreSQL)]
    C -- text or Sarvam audio --> A
    D -- answers --> Q
    A --> L
    A --> T --> S --> DB
    T --> X & Q & P & V
    S -- events --> E -- live updates --> C & D
    C & D -. optional .-> VO
```

Insurer requirements are data: `backend/app/requirements/*.json` (mock formats for "Suraksha Insurance" and "Acme Health TPA"). Each format lists the mandatory fields with its own labels, the required documents (some only for particular diagnoses), and which clinical fields need doctor confirmation.

## Safety principles (enforced in code, covered by tests)

- **No invented clinical information.** The system stores a value only if a document or a person stated it. Every extracted or spoken value must carry a snippet that is found in its source text (exact or close fuzzy match). Anything that fails this grounding check is discarded and audited.
- **Every field tracks its value, source** (`document` / `coordinator_voice` / `doctor_voice` / `manual`), **source snippet and status** (`missing` / `extracted_unverified` / `stated_unverified` / `doctor_confirmed` / `disputed`).
- **Only the doctor can verify clinical fields,** after a readback and a spoken "yes / haan". With an LLM configured, a doctor's "yes" still has to be recognised by the deterministic yes/no detector too.
- **Doctor-confirmed values are protected.** Changing one needs an explicit spoken confirmation. Any change after the package is generated or approved invalidates the package or approval.
- **A human approves; nothing is submitted.** Generating the package and approving the case each need a spoken "yes". Approval ends with "submit through your existing TPA portal".
- **No coverage decisions.** The PDFs and letters say so, and the agent never predicts approval.
- **Everything is audited** (who, what, old → new, source, time). The case screen has an audit log tab.
- **Synthetic data only.** The hospital, patients, policies and insurers are fictional.

## Provider dependencies

| Service | Used for | Required? | If missing or down |
|---|---|---|---|
| Browser Web Speech API | STT/TTS in demo mode | No (Chrome/Edge) | Typed input; a banner explains |
| Sarvam AI (`saaras:v4`, `bulbul:v3`) | Primary server STT/TTS for Indian languages | No | Browser voice, with a toast |
| OpenAI / Anthropic / Gemini | Intent parsing, value and document extraction | No | Rule-based brain (one retry, then fallback) |
| Google STT, BHASHINI | Alternative STT (interface stubs only) | No | Not wired |
| Telephony (Exotel / Twilio) | Calling the doctor | No | Simulated Doctor Console; `GET /api/doctor/telephony` stub |
| PostgreSQL 16 | Storage (in compose) | Yes (bundled) | — |

Costs and risks are covered in [docs/DEPENDENCIES_AND_RISKS.md](docs/DEPENDENCIES_AND_RISKS.md).

## Development

```bash
# backend (Python 3.12, uv)
cd backend && uv venv && uv pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest -q                      # SQLite
TEST_DATABASE_URL=postgresql+psycopg://u:p@localhost:5432/db .venv/bin/python -m pytest -q   # optional, on Postgres
DATABASE_URL=sqlite:///./dev.db .venv/bin/uvicorn app.main:app --port 3000   # local run on SQLite

# frontend (Node 22)
cd frontend && npm install && npm run dev          # Vite on :5173, proxies /api to :3000

# live agent scenarios (needs a key in .env; uses throwaway SQLite databases, never the app's database)
cd backend && set -a && . ../.env && set +a && PYTHONPATH=. .venv/bin/python ../e2e/agent_eval.py [category-or-name]
# UI click-through (Playwright, typed fallback, both tabs)
python e2e/ui_flow.py http://localhost:3000 /tmp/shots
```

## Known limitations

- **Mock insurer formats.** "Suraksha Insurance" and "Acme Health TPA" are invented. Real insurer/TPA forms and IRDAI formats are not reproduced.
- **Simulated doctor channel.** The doctor answers in the Doctor Console (second tab or phone). No real calls or WhatsApp.
- **No live TPA integration.** TPA queries are simulated (3 canned ones plus free text). Nothing is ever sent to an insurer.
- **No OCR.** Uploaded images are stored but not read. Text and text-based PDFs are extracted.
- **The rule-based brain covers the demo vocabulary** (appendicitis, hernia, cholecystitis, cataract and common phrasing). Broader language needs an LLM key.
- Free-tier OpenRouter models rate-limit quickly; the app then falls back to the rules.
- Browser voice quality depends on the OS voices. Many systems have no Hindi voice, so Hindi replies are shown as text.
- A single-process server, with `create_all` instead of migrations. It is a prototype and not hardened for production (no auth or multi-tenant handling).

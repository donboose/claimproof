# Build ClaimProof: Voice-First AI Insurance Desk (Hackathon Prototype)

You are building a working hackathon prototype called **ClaimProof** from an empty repo. Read this whole prompt before writing code, then follow the milestones in order. After each milestone, commit to git and make sure the app still starts with `docker compose up`.

The deadline is close, so a narrow flow that works reliably end to end is worth more than a wide feature set. If you have to choose, keep the demo flow (Section 9) working and cut extras.

---

## 1. What the product is

ClaimProof is a voice-first AI assistant for the insurance desk at small and mid-sized Indian private hospitals (20–100 beds). It helps the **insurance coordinator** prepare a **cashless pre-authorization request** for an insurer or TPA (Third Party Administrator). It does this by:

1. Creating a case from the coordinator's spoken instructions (Hindi, English, or Hinglish code-switching).
2. Extracting structured clinical/admin fields from uploaded documents (clinical notes, ultrasound report).
3. Comparing the case against a specific insurer/TPA's required fields and finding what is missing.
4. Asking the **doctor** short, contextual voice questions to fill the gaps, then reading the answer back and getting a "yes" before saving it.
5. Producing a pre-authorization form draft (PDF), a supporting-document checklist, and source/verification status for every field.
6. Handling a simulated TPA query by reusing existing case data or asking the doctor a follow-up, then drafting a response.

The core idea: the hard part isn't filling in forms. It's coordinating clinical information between doctors and the insurance desk, and voice is the main way users interact with the system.

### Non-negotiable safety rules (enforce these in code, not just in prompts)
- **Never invent clinical information.** A clinical field can only get a value from a document extraction, a coordinator statement, or a doctor statement. The LLM must never fill a field from "general knowledge".
- Every field tracks **value, source, and verification status**. Clinical fields that need doctor confirmation cannot be marked `verified` until the doctor has confirmed them.
- **Human review before submission:** ClaimProof never "submits" anything. It generates a draft that the coordinator approves. Show an explicit "Coordinator approved" step.
- Never make coverage or approval decisions and never promise approval. Show a disclaimer on generated documents.
- Keep an **audit log** of every field change, confirmation, and generated document (who, when, old value, new value, source).
- Use only synthetic sample patient data. No real PHI.

---

## 2. Hackathon hard requirements (the build fails without these)

1. **Public GitHub repo** with a `docker-compose.yml` at the root.
2. `docker compose up` (no other steps, **no `.env` file, no API keys**) must start the app, and `http://localhost:3000` must show the real ClaimProof main screen, not a default server page.
3. Any feature that needs a key must degrade gracefully: show a clear "key not set, using built-in demo mode" badge, never crash.
4. Add a `.env.example` that lists **every** environment variable with placeholder values. Never commit real keys. Add `.env` to `.gitignore`.
5. The app must be **voice-first**: end users give it input by voice. Text input is only a fallback.
6. Write original code (well over 300 lines). Don't just commit a lightly modified starter template.

**Key design consequence:** the full demo flow must work with **zero API keys**. To make that possible:
- **Speech-to-text / text-to-speech fallback:** use the browser **Web Speech API** (`SpeechRecognition` / `webkitSpeechRecognition` with `en-IN` and `hi-IN`, and `speechSynthesis`). This is free and keyless in Chrome/Edge.
- **LLM fallback:** a deterministic **rule-based "demo brain"** (intent parsing plus regex/keyword extraction, tuned to the demo scenario and common Hinglish phrasing) that runs the whole flow without an LLM.
- When keys are present, switch automatically to the better providers (Section 5).

---

## 3. Tech stack

- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.x, Pydantic v2, Alembic optional (`create_all` on startup is fine for the prototype).
- **Database:** PostgreSQL 16 via docker-compose, with a healthcheck. The backend waits for the DB to be healthy. Read `DATABASE_URL` from env, defaulting to the compose Postgres service. Also support `sqlite:///./claimproof.db` if `DATABASE_URL` is set that way, for local dev without Docker.
- **Frontend:** React + TypeScript + Vite + Tailwind CSS. Build it in a multi-stage Dockerfile and serve the static build **from FastAPI** so the whole app (UI and API) is on **one port: 3000**.
- **PDF generation:** `reportlab` (pure Python, no system dependencies).
- **Document text extraction:** `pypdf` for text PDFs and plain `.txt`. OCR is optional: if `pytesseract`/tesseract isn't installed, skip it and say "OCR unavailable" for image-only files. Don't let OCR break the Docker build.
- **Realtime updates:** server-sent events (SSE) or WebSocket so the coordinator dashboard updates live when the doctor answers in another tab.

### docker-compose.yml shape
```yaml
services:
  db:
    image: postgres:16-alpine
    environment: { POSTGRES_USER: claimproof, POSTGRES_PASSWORD: claimproof, POSTGRES_DB: claimproof }
    healthcheck: { test: ["CMD-SHELL", "pg_isready -U claimproof"], interval: 3s, retries: 20 }
    volumes: [pgdata:/var/lib/postgresql/data]
  app:
    build: .
    ports: ["3000:3000"]
    env_file: { path: .env, required: false }   # app must start without .env
    environment:
      DATABASE_URL: postgresql+psycopg://claimproof:claimproof@db:5432/claimproof
    depends_on: { db: { condition: service_healthy } }
volumes: { pgdata: {} }
```
(`env_file` with `required: false` needs Docker Compose v2.24+. If you're not sure the graders have it, leave `env_file` out and read only `environment:` entries with `${VAR:-}` defaults instead. Pick whichever approach is guaranteed to start with no `.env` file.)

The backend must listen on `0.0.0.0:3000`. Seed demo data automatically on first startup (idempotent).

---

## 4. Architecture

Build these as separate modules with clear interfaces so you can swap providers:

```
backend/app/
  main.py                # FastAPI app, static frontend mount, startup seeding
  config.py              # env settings; reports which providers are active
  db.py, models.py       # SQLAlchemy models
  schemas.py             # Pydantic models (also used as LLM structured-output schemas)
  requirements/          # insurer/TPA requirement JSON files + loader
  services/
    case_state.py        # field state machine, verification rules, audit logging
    validation.py        # required-field + document checklist + readiness check
    documents.py         # upload, text extraction, classification, field extraction
    agent.py             # conversational agent: intent -> tool calls -> reply
    tools.py             # controlled agent tools (the ONLY way agent mutates state)
    doctor_queue.py      # pending doctor questions, answers, confirmation loop
    tpa_queries.py       # simulated TPA query handling + response drafts
    pdf_gen.py           # pre-auth form draft PDF + checklist + package
    providers/
      llm.py             # LLM interface: RuleBasedLLM (default), OpenAI-compatible, Anthropic, Gemini
      stt.py             # STT interface: BrowserSTT (client-side), SarvamSTT (server-side)
      tts.py             # TTS interface: BrowserTTS (client-side), SarvamTTS (server-side)
  api/                   # routers: cases, agent, doctor, documents, tpa, system
  seed/                  # sample clinical note, ultrasound report, demo patient
  tests/
frontend/src/
  pages/CoordinatorDesk.tsx, DoctorConsole.tsx, CaseDetail.tsx
  components/VoiceButton.tsx, ConversationPanel.tsx, FieldTable.tsx, ...
  voice/                 # Web Speech wrapper + server STT/TTS wrapper with same interface
```

### 4.1 Data model
- **Case:** id, bed_number, patient_name, age, gender, policy_number, insurer_id (TPA format), status (`draft` | `collecting` | `ready_for_review` | `approved_by_coordinator` | `query_raised` | `query_response_ready`), created_at.
- **CaseField:** case_id, key (e.g. `symptom_duration`), label, category, value, **source_type** (`document` | `coordinator_voice` | `doctor_voice` | `manual`), source_ref (document id + snippet, or conversation turn id), **verification_status** (`missing` | `extracted_unverified` | `stated_unverified` | `doctor_confirmed` | `disputed`), requires_doctor_confirmation (bool, from requirements), mandatory (bool), updated_at.
- **Document:** case_id, filename, doc_type (`clinical_note` | `investigation_report` | `policy_card` | `other`), extracted_text, uploaded_at.
- **ConversationTurn:** case_id (nullable), channel (`coordinator` | `doctor`), speaker, language_detected, transcript, agent_reply, created_at.
- **DoctorQuestion:** case_id, field_keys[], question_text, status (`pending` | `answered_awaiting_confirmation` | `confirmed` | `skipped`), answer_transcript, proposed_values (JSON), asked_at, resolved_at.
- **TPAQuery:** case_id, query_text, status, required_field_keys[], response_draft, created_at.
- **AuditLog:** case_id, actor (`coordinator` | `doctor` | `system` | `agent`), action, field_key, old_value, new_value, source, timestamp.

### 4.2 Case fields (canonical keys)
Patient & policy: `patient_name`, `age`, `gender`, `bed_number`, `policy_number`, `insurer_name`, `admission_date`
Clinical: `provisional_diagnosis`, `icd10_code` (optional, **suggestion only, doctor must confirm**), `presenting_symptoms`, `symptom_duration`, `clinical_findings`, `past_history`, `investigations_done`, `investigation_findings`, `proposed_treatment`, `procedure_name`, `medical_justification`, `treating_doctor`
Admin: `expected_length_of_stay_days`, `room_category`, `estimated_cost_total`, `estimated_cost_breakdown`

Fields where `requires_doctor_confirmation = true`: every clinical field. Patient/policy/admin fields can be verified by the coordinator.

### 4.3 Mock insurer/TPA requirements
Create 2 JSON files in `requirements/`, e.g. `acme_health_tpa.json` and `suraksha_insurance.json`, each with:
- `required_fields` (keys + mandatory flag + label as it appears on that insurer's form + section)
- `required_documents` (e.g. "Ultrasound abdomen report", "Doctor's clinical notes", "Policy card copy", "ID proof")
- small differences between the two formats (one needs `past_history` and an ICD-10 code, the other doesn't) to show that requirements are format-specific.

Label them clearly in the UI as **"Mock insurer format (demo)"**. Don't claim live insurer integration.

### 4.4 Validation engine
`validation.check_readiness(case)` returns: complete fields, missing mandatory fields, unverified fields needing doctor confirmation, missing documents, and a one-line spoken summary. A case is `ready_for_review` only when all mandatory fields have values **and** all doctor-confirmation fields are `doctor_confirmed`.

Important behavior: **don't ask for information that already exists.** Before generating a doctor question, check whether the value can be found in uploaded documents or earlier conversation turns. If it was extracted from a document but isn't yet confirmed, phrase the question as a confirmation ("The clinical note says pain for 2 days. Can you confirm?") rather than asking from scratch.

---

## 5. AI providers (modular, with fallbacks)

Read everything from env. `GET /api/system/status` reports which providers are active, and the UI shows badges such as "STT: Browser (demo)", "LLM: Rule-based demo", or "LLM: <model>".

### 5.1 LLM (`LLM_PROVIDER` = `rules` | `openai` | `anthropic` | `gemini`; default: auto-pick first with a key set, else `rules`)
- **Structured outputs only.** For extraction, intent detection and answer parsing, ask for JSON matching a Pydantic schema and validate it. If validation fails, retry once, then fall back to the rule-based parser. Never write free-form LLM output straight into a field.
- **Extraction prompt rule:** "Extract only values explicitly stated in the source text. If a value is not stated, return null. Include the exact supporting snippet for each value." Then **check in code that the snippet actually appears in the source text** (normalized substring / fuzzy match). If it doesn't, discard the value.
- **Agent tool use:** the agent may only change state through the functions in `tools.py`: `create_case`, `set_field`, `attach_document`, `get_case_summary`, `list_missing`, `queue_doctor_question`, `record_doctor_answer`, `confirm_field`, `check_readiness`, `generate_preauth_package`, `register_tpa_query`, `draft_tpa_response`, `list_pending_cases`, `list_doctor_followups`. Each tool validates its inputs and writes to the audit log.
- **Sensitive actions need spoken confirmation:** changing a doctor-confirmed field, generating the final package, and marking a case approved all need an explicit "yes / haan / confirm" first.
- Read model names from env (`OPENAI_MODEL`, `ANTHROPIC_MODEL`, `GEMINI_MODEL`) with sensible defaults. Use the official SDKs, or plain `httpx` against their REST APIs.

### 5.2 Rule-based demo brain (default; must run the whole demo by itself)
- Intent detection by keywords/regex in English and Hinglish/Hindi (Devanagari and romanized): create case ("create/new/banao ... case ... bed 204"), status ("ready", "pending", "kya bacha hai", "incomplete kyun"), ask doctor ("contact/ask the doctor", "doctor se poochho"), generate ("generate/prepare form"), TPA query ("TPA is asking...", "query aayi hai"), corrections ("actually ... not X ... Y", "nahi, teen din").
- Value extraction: bed numbers, ages, durations ("since yesterday evening", "2 days", "do din", "kal shaam se", "teen din"), diagnoses from a small dictionary (appendicitis, cholecystitis, hernia, ...), yes/no including "haan / ha / ji / sahi hai / nahi".
- Document extraction: regex over the known sample note and ultrasound report formats.
- Fixed, natural reply templates (English, plus Hindi when the user spoke Hindi).

### 5.3 Speech-to-text

**Priority: Sarvam AI is the primary voice pipeline.** Use it whenever `SARVAM_API_KEY` is set. Browser Web Speech is **only** the keyless fallback, there so the app still works for graders who run it without keys. The UI badge must always show which pipeline is active (e.g. "Voice: Sarvam AI" vs. "Voice: Browser (demo mode)").

Don't use dictation-style providers that rewrite speech (removing filler words, auto-editing, making it more concise), such as Wispr Flow. ClaimProof needs the doctor's actual words, unedited, because the transcript is the source record for the audit trail.

- **Primary, when `SARVAM_API_KEY` is set:** record audio with `MediaRecorder` and send it to `POST /api/voice/transcribe`. The backend calls Sarvam AI speech-to-text (Saarika/Saaras models support Indian languages and code-mixed Hindi-English speech). **Build and test this path against the current Sarvam API docs; don't guess the endpoint, headers, or model names.** Return the transcript plus the detected language.
- **Fallback, when no key is set:** browser Web Speech API on the client (`en-IN`, with a language toggle for `hi-IN`). Show live interim transcripts.
- Optional providers behind the same interface: Google Speech-to-Text (`GOOGLE_STT_API_KEY`) and BHASHINI (`BHASHINI_USER_ID`, `BHASHINI_API_KEY`). Stubs that report "not configured" are fine.
- If the server STT fails, automatically fall back to browser STT and show a small toast.

### 5.4 Text-to-speech
- **Primary, when `SARVAM_API_KEY` is set:** `POST /api/voice/speak` uses Sarvam TTS (Bulbul; check the current docs) and returns audio. Fall back to the browser if it fails.
- **Fallback:** browser `speechSynthesis`, preferring an `en-IN` / `hi-IN` voice if one exists. Some machines have no Hindi voice installed; if none exists, show the reply as text and don't fail silently.

### 5.4a Browser voice support (graders' machines)
- On load, detect `SpeechRecognition` / `webkitSpeechRecognition` support (needed only for fallback mode) and microphone permission.
- If voice is unsupported (Firefox, Brave, unreliable Safari) or mic permission is denied, show a clear banner, "Voice needs Chrome or Edge, or type below", and keep the text fallback fully working, so the app never looks broken.
- The mic only works on a secure origin: `http://localhost` is fine, but a live deployment must use HTTPS.
- The README must say, near the top: **"Open http://localhost:3000 in Chrome or Edge and allow microphone access."**
- Support **barge-in**: if the user starts speaking (or presses the mic) while TTS is playing, stop playback immediately.

### 5.5 `.env.example`
```
# All optional. The app runs in demo mode without any of these.
LLM_PROVIDER=auto
OPENAI_API_KEY=your-openai-key
OPENAI_MODEL=
OPENAI_BASE_URL=
ANTHROPIC_API_KEY=your-anthropic-key
ANTHROPIC_MODEL=
GEMINI_API_KEY=your-gemini-key
GEMINI_MODEL=
SARVAM_API_KEY=your-sarvam-key
GOOGLE_STT_API_KEY=your-google-key
BHASHINI_USER_ID=your-bhashini-user-id
BHASHINI_API_KEY=your-bhashini-key
DATABASE_URL=postgresql+psycopg://claimproof:claimproof@db:5432/claimproof
```

---

## 6. Frontend UX

Make it clean, calm, and professional, like a hospital admin tool: lots of white space, one accent color, clear status chips. It must look good in a 1080p screen recording. Use `en-IN` formats (₹, DD/MM/YYYY).

### 6.1 Coordinator Desk (`/`, the main screen)
- **Large central mic button** (hold-to-talk or tap-to-toggle; spacebar shortcut), a live transcript, and the agent's spoken reply shown as text too. Language toggle: English / हिन्दी / Auto.
- **Conversation panel** with turn history.
- **Case list** sidebar: bed number, diagnosis, status chip, count of pending items.
- **Provider status badges** and a "Demo mode" banner when no keys are set.
- A small text box under the mic as a fallback ("type instead"). It isn't the main input.
- Example prompt chips the user can click (each also works by voice): "Create a cashless case for bed 204", "Is the case ready for pre-authorization?", "Which doctors do I need to follow up with?"

### 6.2 Case Detail (right-hand panel or `/cases/:id`)
- **Field table** grouped by category. Each row shows the value, a source chip (📄 Document / 🎙 Coordinator / 🩺 Doctor), a verification chip (Missing / Extracted–unverified / Doctor-confirmed / Disputed), and a hover tooltip with the **source snippet**.
- **Readiness meter**: X of Y required fields verified, plus the missing document checklist.
- Document upload (drag and drop) and a "Load sample documents" button for the demo.
- Pending doctor questions with status.
- Buttons: "Generate pre-auth draft" (enabled only when ready), "Coordinator approve", "Download PDF package".
- TPA query section: a "Simulate TPA query" button with 2–3 canned queries, plus voice input.
- Audit log tab.

### 6.3 Doctor Console (`/doctor`)
Simulates the doctor receiving a short voice interaction (opened on a phone or second tab during the demo). Real phone calls (Exotel/Twilio) are out of scope; leave an interface stub and a README note.
- Shows an incoming "ClaimProof request" card with the patient, bed, and diagnosis context.
- **Speaks the question aloud automatically** (with an "Answer" button because of browser autoplay rules), then listens.
- Confirmation loop: reads back the structured interpretation ("I'll record symptom duration as 'since yesterday evening, pain migrated to right lower abdomen'. Is that correct?"), and accepts yes/haan, a correction, or "skip / baad mein".
- Corrections like "Actually not two days, three days" update the proposed value and read it back again.
- The coordinator screen updates live through SSE/WebSocket when the doctor confirms.
- If the doctor skips, the question stays pending and the coordinator gets a reminder ("Bed 204 is waiting for one clinical confirmation. Would you like me to contact the doctor again?").

---

## 7. Seed / sample data (synthetic)

Create in `backend/app/seed/`:
- **Demo patient:** Ramesh Kumar (fictional), 34 M, bed 204, policy `SUR-HLT-2026-004512`, insurer "Suraksha Insurance (mock)", admitted today.
- **`clinical_note_bed204.txt`** (and a PDF version generated at build or seed time): a slightly messy doctor note, e.g. "c/o pain abdomen, periumbilical → RIF, nausea, 1 episode vomiting. O/E: tenderness RIF, temp 100.2F. Imp: ? Acute appendicitis. Adv: USG abdomen, CBC. Plan: lap appendicectomy." Deliberately **leave out** symptom duration and the specific justification (rebound tenderness / guarding), and mention a CBC report that is **not** attached. The missing-info detection then has real work to do.
- **`usg_abdomen_bed204.txt`/PDF:** "Non-compressible, blind-ending tubular structure in RIF, diameter 9 mm, periappendiceal fat stranding. Impression: features suggestive of acute appendicitis."
- **Estimated costs** in the coordinator script (₹ figures for room, surgeon, OT, anaesthesia, medicines, total about ₹85,000) and an expected stay of 3 days.
- **3 canned TPA queries:** "Please provide additional clinical justification for surgical intervention", "Please share CBC report and WBC count", "Clarify whether the condition is related to any pre-existing disease."
- 2–3 other pre-existing cases in different states, so "Which cases are still pending?" has a real answer.

---

## 8. Generated documents

`generate_preauth_package(case_id)` produces:
1. A **pre-authorization form draft PDF** laid out in sections like a typical Indian cashless request form (hospital details, patient/policy, treating doctor, clinical details, proposed treatment, stay and cost estimate, declarations). Use the selected mock insurer's field labels. Add a **"DRAFT – for coordinator review – not submitted"** watermark and a footer: "Generated by ClaimProof. Clinical fields confirmed by Dr. X at <time>. ClaimProof does not make coverage decisions."
2. A **supporting-document checklist** (attached ✔ / missing ✘).
3. A **source & verification appendix** (each field → source → status → timestamp).
4. A consolidated PDF that merges all of the above with the uploaded text/PDF documents (`pypdf` merge).

TPA query response draft: a short formal letter (PDF plus on-screen text) citing case facts and their sources. It is generated only from verified fields. If the query needs info that's missing, the agent queues a doctor question first.

---

## 9. The demo flow (must work end to end with zero keys; record this for the video)

1. Coordinator taps the mic: *"Create a cashless case for bed 204. Patient has acute appendicitis, doctor has recommended surgery."* → case created with diagnosis (`coordinator_voice`, unverified). Agent asks for policy details and documents.
2. Coordinator: *"Policy number SUR HLT 2026 004512, Suraksha Insurance. Expected stay three days, estimate around eighty-five thousand."* → fields filled.
3. Clicks **Load sample documents** (or uploads them) → extraction fills clinical findings, investigation findings, and proposed treatment, each with snippets.
4. Agent says what's missing: symptom duration, justification for surgery, CBC report not attached, and that clinical fields need doctor confirmation.
5. Coordinator: *"Ask the doctor."* → a question appears on the Doctor Console.
6. Doctor (in Hinglish): *"Kal shaam se pain hai, ab right lower side mein shift ho gaya hai. Rebound tenderness hai, guarding bhi hai."* → agent reads back the structured values and asks for confirmation → doctor: *"Haan, sahi hai."* → coordinator view updates live.
7. Doctor correction demo: *"Actually, two days, not since yesterday."* → value updated, read back, confirmed, audit log entry.
8. Coordinator: *"Is the case ready for pre-authorization?"* → spoken summary of what's complete and what's pending (e.g. the CBC report is still missing → coordinator uploads or marks it as attached).
9. Coordinator: *"Generate the pre-auth form."* → agent asks for confirmation → PDF package generated and downloadable.
10. Coordinator: *"The TPA is asking for additional clinical justification for surgery."* → agent replies: "I have the diagnosis and ultrasound report and doctor-confirmed findings of rebound tenderness and guarding…" → drafts the response (or asks the doctor if something is missing).
11. Coordinator approves → status `approved_by_coordinator` ("Submit through your existing TPA portal").

Also write this exact script to `docs/DEMO_SCRIPT.md` with timings that fit within **3 minutes**.

---

## 10. Quality bar

- **Tests (pytest):** requirement validation, field state transitions (a clinical field can't become verified without doctor confirmation), extraction snippet-grounding check, rule-based intent parsing (English plus Hinglish examples), duration correction, readiness check, PDF generation produces a non-empty file, and a full scripted flow test that runs steps 1–11 through the API in demo mode.
- **Resilience:** every external provider call has a timeout and falls back. The UI never shows a stack trace. Mic permission denied → clear message plus text fallback. A browser without Web Speech (e.g. Firefox) → banner "Use Chrome/Edge for voice, or set SARVAM_API_KEY".
- Type hints, small functions, no dead template code.
- **README.md:** pitch in one paragraph, a screenshot placeholder, quick start (`docker compose up` → open http://localhost:3000, use Chrome), demo mode vs. keyed mode, architecture diagram (Mermaid), the safety principles, the provider dependency table, and known limitations (mock insurer formats, simulated doctor channel, no live TPA integration).
- **`docs/DEPENDENCIES_AND_RISKS.md`** (I'll reuse it for the pitch deck): every third-party service (Sarvam, BHASHINI, Google STT, the LLM providers, browser Web Speech), what it's used for, rough cost drivers, and what happens if it becomes too expensive or goes down (fallback chain, provider-agnostic interfaces, rule-based mode, possible self-hosted open models such as IndicConformer / IndicTrans later).

---

### 10a. How to test (no keys needed)
- **Do all development and testing in demo mode with no API keys. Don't stop to ask me for keys.**
- Test the voice flow by sending transcript text (English **and** Hinglish, e.g. "kal shaam se pain hai, ab right lower side mein shift ho gaya hai", "haan sahi hai", "actually two days, not since yesterday") to the same endpoint the voice UI uses (`POST /api/agent/message` and the doctor-answer endpoint). Check the replies and the state changes.
- Use pytest plus a scripted end-to-end API test of demo steps 1–11.
- Use Playwright, if available, to click through the coordinator and doctor screens with the typed fallback.
- Run `docker compose up --build` yourself if Docker is available, and confirm http://localhost:3000 shows the main screen.
- You can't test the real microphone or spoken audio. I'll test those in Chrome myself and report issues back to you.
- The Sarvam path (milestone 9) is tested only if I put a real key in a local `.env` (never committed) and the environment can reach Sarvam's API. If it can't, implement the path against the docs, unit-test the request building and response parsing with mocked HTTP, and tell me it's untested live.

## 11. Milestones (commit after each one)

1. **Skeleton that passes the grader:** compose (db + app), FastAPI serving a placeholder React screen on :3000, `/api/system/status`, `.env.example`, `.gitignore`, README stub. Test with `docker compose down -v && docker compose up --build` with **no `.env` present**.
2. **Data model + requirements + validation engine + seed data + tests.**
3. **Rule-based agent + tools + coordinator text endpoint** (`POST /api/agent/message` → reply + state changes + speak text).
4. **Voice layer:** Web Speech STT/TTS in the coordinator UI, mic UX, barge-in, language toggle.
5. **Documents:** upload, extraction, snippet grounding, "Load sample documents".
6. **Doctor Console:** question queue, voice Q&A, confirmation and correction loop, live updates.
7. **PDF package + readiness + coordinator approval.**
8. **TPA query handling.**
9. **Sarvam voice pipeline (primary) + optional LLM providers** behind the existing interfaces. Build these only after steps 1–8 work in demo mode, since demo mode is what the graders will run.
10. **Polish:** UI styling, demo script, README, dependency doc, full flow test, then a final clean-clone check:
    `git clone <repo> /tmp/cp && cd /tmp/cp && docker compose up --build`, open :3000, run the demo with no keys.

Before you finish, report: how to run it, what works in demo mode vs. with keys, the test results, and anything you cut or stubbed.



Before you write any code: read this whole prompt, then ask me ALL your
questions now, in a single batch, because I'm awake for the next few minutes
and then I'm going to sleep. Only ask about things that would really change
what you build (tech choices, scope, anything unclear or contradictory).
Don't ask about things the prompt already answers.

Once I've answered, I'll be asleep and can't respond. From then on, work
autonomously through all milestones in order without stopping to ask me anything.
If something new comes up that's ambiguous, pick the simplest reasonable option,
note it in PROGRESS.md, and continue. Commit to git after each milestone. Keep
PROGRESS.md updated with: milestones done, what works, what's broken, decisions
made, and what I should test first when I wake up. If you're stuck on one problem
for more than ~20 minutes, write it down in PROGRESS.md, stub or simplify it, and
move on. Never delete or modify files outside this project folder. Don't push
to GitHub; I'll do that.

# ClaimProof — build progress

## Milestones
- [x] 1. Skeleton (compose + FastAPI + React on :3000, `/api/system/status`)
- [x] 2. Data model, mock insurer formats (Suraksha / Acme), state machine + audit, validation engine, seed data, tests
- [x] 3. Rule-based agent + controlled tools + `POST /api/agent/message`. Backend for docs/doctor/PDF/TPA (milestones 5–8) landed here too because the agent tools need them; the full demo flow 1–11 passes as an API test.
- [x] 4. Voice layer: Web Speech STT/TTS wrapper + server (Sarvam) wrapper behind one interface, mic UX (tap-to-toggle, hold Space), barge-in, EN/HI/Auto toggle, unsupported-browser + mic-denied banners, typed fallback.
- [x] 5. Documents UI: drag & drop upload, "Load sample documents", per-document "Attach sample" / "Mark attached" in the checklist, snippet tooltips.
- [x] 6. Doctor Console (`/doctor`): incoming request card, Answer button (speaks the question, then listens), readback, yes / correction / skip loop, live coordinator updates over SSE.
- [x] 7. PDF package (form with insurer labels, checklist, source appendix, merged documents, watermark), readiness gate, spoken-yes coordinator approval.
- [x] 8. TPA queries (3 canned + free text): reuse doctor-confirmed data, ask the doctor for what's missing, draft letter (text + PDF) from verified fields only.
- [x] 9. Sarvam STT (`saaras:v4`, codemix) and TTS (`bulbul:v3`) at `/api/voice/transcribe` and `/api/voice/speak`; OpenAI / Anthropic / Gemini via httpx behind `GuardedLLM` (JSON, Pydantic validation, one retry, rule fallback, unknown keys dropped, doctor "yes" must also be heard by the deterministic detector). Google STT / BHASHINI are interface stubs. **All keyed paths are tested with mocked HTTP only — untested live.**
- [x] 10. Polish: README (Mermaid, safety, providers, limitations), `docs/DEMO_SCRIPT.md` (≈2:50), `docs/DEPENDENCIES_AND_RISKS.md`, screenshots, Playwright click-through, Postgres test run, clean-clone `docker compose up --build` check.

## Test first when you wake up
1. `docker compose down -v && docker compose up --build`, open http://localhost:3000 in Chrome, allow the mic, and open http://localhost:3000/doctor in a second window.
2. Follow `docs/DEMO_SCRIPT.md` **by voice**. I could only test with typed text and Playwright, not a real mic or audio. Watch:
   - whether Chrome's transcript of "SUR HLT 2026 004512" and "eighty-five thousand" parses (it usually comes back as digits, which also parses);
   - the Hinglish doctor line in Auto/Hindi mode (Chrome may return Devanagari; the rules handle common Devanagari words but this is less tested);
   - barge-in (tap the mic while it speaks) and hold-Space push-to-talk.
3. If you have a Sarvam key, put it in `.env` and restart. The badges should switch to Sarvam. This path is **untested live**.
4. Download the PDF package and the TPA letter and check the layout.

## What works
- The whole demo flow 1–11 in demo mode, through the API (pytest) and the UI (Playwright typed-fallback run against Docker + Postgres, two tabs, live SSE updates).
- Skip → reminder → "contact the doctor again"; changing a confirmed field needs a spoken yes; the TPA pre-existing-disease query asks the doctor, then drafts the letter; generation is refused when not ready; pending cases and doctor follow-up lists; Hindi replies to Hindi input.
- Tests: **106 pytest pass** on SQLite, and on PostgreSQL via `TEST_DATABASE_URL` (59 before milestone 9). These cover requirements, state transitions, grounding, intents (EN/Hinglish/Devanagari), duration correction, readiness, PDF, the full flow, and mocked Sarvam/LLM providers.

## What's broken / cut / stubbed
- **Anthropic and Gemini direct are untested live** (mocked HTTP only). The OpenAI-compatible path (OpenRouter) and Sarvam are tested live (see below).
- Google STT and BHASHINI: interface stubs only. Telephony: a stub endpoint; the Doctor Console is the channel.
- No OCR: images are stored, but no text is extracted.
- The rule-based brain covers the demo vocabulary and common phrasing, not open-ended language.
- No auth, no migrations (`create_all`), single process (the SSE broadcaster is in-memory).
- Real mic/audio behaviour is not verified by me (see above).
- The Playwright UI run failed once (a truncated assertion on the very first run against a freshly built clean clone) and then passed on 3 consecutive fresh-database runs. I couldn't reproduce it; it was probably cold-start timing. `e2e/ui_flow.py` needs a fresh DB (`docker compose down -v`), because it creates bed 204.

## Decisions
- Compose reads optional keys via `environment: KEY: ${KEY:-}` (works on any Compose v2, starts with no `.env`).
- No live API keys during the build: Sarvam / LLM paths are tested with mocked HTTP only.
- Patient demographics come from a mock **admission register** (stands in for the hospital HIS), recorded with source `document` ("Admission register (mock HIS)").
- Suraksha (the demo insurer) does NOT need past history / ICD-10; Acme TPA does. The "pre-existing disease" TPA query therefore triggers a doctor follow-up in the demo.
- "Load sample documents" attaches clinical note + USG + policy card. The CBC report is held back on purpose (the note says the sample was sent) so the missing-document check has real work; it can be attached with one click or "marked attached".
- Readiness = all mandatory fields filled + every in-format clinical field with a value is doctor-confirmed + no disputed field + all mandatory documents attached.
- Any field change after package generation / approval invalidates them (audit entries `package_outdated` / `approval_invalidated`).
- Extra non-canonical clinical field `lab_findings` (CBC values) exists for TPA CBC queries; it is not part of either form so it never blocks readiness.
- Safety bug caught by tests: "BP 124/80" in the clinical note was read as "known hypertension". Past history is now only taken from explicit history lines in documents or explicit doctor statements.
- Spoken replies use plain field names ("symptom duration"); the field table and PDF use the insurer form's own labels.
- If the doctor speaks Hinglish/Hindi, the doctor console replies in Hindi (Devanagari) — medical values stay in English.
- Schema changes are applied with `create_all` only (no migrations). If you ran an older build, use `docker compose down -v` once.
- Postgres enforces VARCHAR lengths (SQLite doesn't): an audit row overflowed in Docker only. Long/user-influenced columns are now TEXT, and `TEST_DATABASE_URL=postgresql+psycopg://...` runs the whole pytest suite on Postgres (passes).
- In current Chromium `scrollIntoView()` returns a Promise; returning it from a React effect crashed the desk. Fixed, plus an ErrorBoundary so the UI never blanks or shows a stack trace.
- Doctor answers sent to an already-confirmed question are routed to the newest open question for that case (e.g. a pending correction).
- Clean-clone check: `git clone` → `docker compose up --build` with no `.env` → the UI loads on :3000 in demo mode on Postgres and the Playwright demo flow passes. (The sandboxed Docker CLI couldn't read `/tmp`, so the clone was made in a temporary git-ignored `.cleanclone/` folder in the project and deleted afterwards.)

## Live LLM test (OpenRouter)
- `nvidia/nemotron-3-ultra-550b-a55b:free`: 5–100 s per call, too slow for voice. It exposed a bug: httpx's timeout limits each wait for bytes, not the whole call, and OpenRouter keeps connections alive while the model thinks. Fixed with a streamed body plus a hard deadline (`LLM_TIMEOUT_S`, default 20 s).
- `nvidia/nemotron-3.5-lightning:free`: still 11–22 s, almost all of it reasoning tokens. `LLM_REASONING=off` (default; sent only to OpenRouter) brought it to about 1.5 s.
- The model on its own got demo-critical things wrong: "Generate the pre-auth form" was read as create_case; the diagnosis was also filed as presenting symptoms; "medical justification" was filled from the diagnosis line; the policy number came back unformatted. Design change: **rules first**. Confident rule intents skip the model; rule values win per key; the LLM only adds new keys and can't repeat a value under another key; judgment fields from documents or the coordinator (justification, duration, past history) must actually be stated in the snippet; the doctor's yes/no/skip never goes to the model. With that, the full 11-step flow completes live with the same values as demo mode, at 0–2 s per voice turn.
- Free tier: after many calls, OpenRouter returned 429 for several minutes. Rate limits, server errors and timeouts are no longer retried; a 429 makes the app use the rules for 60 s. Only malformed answers are retried once.
- Still open: loading the 3 sample documents took 44 s, because two document calls returned answers that failed validation (I couldn't inspect them: rate-limited). Rules already extract these documents fully, so this only costs time. A lower `LLM_TIMEOUT_S` caps it.

## Live Sarvam test
- Through the app's own endpoints: `/api/voice/speak` returned valid 22.05 kHz WAV for English and Hinglish in under 1 s. `/api/voice/transcribe` (`saaras:v4`, codemix) returned exact transcripts in under 0.5 s for a WAV clip and for a WebM/Opus clip (the format Chrome's MediaRecorder sends). Hinglish comes back code-mixed: "कल शाम से pain है, rebound tenderness है।". The rule parser handles that form for every demo line (checked locally).
- Cost (STT ₹0.49/min): the browser recorder now detects speech by level. It stops 1.8 s after speech ends, gives up after 8 s of silence, and never uploads a silent clip or one under 0.6 s. The server also skips uploads under 1.5 KB. Total test spend: 2 short STT clips + 2 short TTS sentences.
- Not tested with a real microphone (that needs you in Chrome). TTS is also paid (per character); every agent reply is spoken through Sarvam while the key is set.

## Messy speech and LLM-first (after the first live voice test)
- Live conversation that failed: "create a cashless case for beds 204" → "Which bed number?" → "204" → generic help. Causes:
  - the free OpenRouter model was rate-limited, so the pattern parser answered;
  - the pattern parser didn't accept "beds";
  - the agent forgot its own question;
  - the LLM only ever saw the single latest sentence.
- Sarvam rejected Chrome's `audio/webm;codecs=opus` content type (only bare types are accepted). The type is now stripped to `audio/webm`.
- **LLM-first** when a key is set: the model decides intent and values with context (last 4 turns, open case and what's missing, any pending question). Deterministic guard rails remain:
  - catalog keys only, grounded snippets, judgment-field checks, no duplicate values;
  - rule formatting for policy, amounts and insurer;
  - the doctor's plain "yes" is decided by the detector; a model "yes" never confirms.
- The keyless fallback handles: "beds", "bed no.", digits read one by one ("2 0 4", "two oh four"), "two hundred and four", Devanagari digits and number words ("दो सौ चार"), and "bad"/"bet" heard for "bed" (only before a number).
- The agent remembers "Which bed number?": a numeric answer completes the original request, keeping what was said in the first turn; any other instruction replaces it. A stray bare number gets "Did you mean bed 204?" with a yes/no.
- `app/tests/test_messy_input.py` covers all of this. 106 tests pass.
- Not verified live: the LLM-first path. The free model stayed rate-limited (HTTP 429) for the whole session after earlier tests. A paid model is recommended for demos.

## Model benchmark (OpenRouter, paid models, reasoning off, raw Hinglish/Devanagari input)
9 real inputs (4 doctor, 5 coordinator) sent exactly as Sarvam transcribes them; script in `e2e/model_bench.py`. After defining the doctor fields in the prompt:

| Model | Score | Median latency | Price per M tokens (in/out) |
|---|---|---|---|
| deepseek/deepseek-v4-flash | 9/9 | 1.4 s | $0.09 / $0.18 |
| anthropic/claude-haiku-5.5 | 9/9 | 1.5 s | $0.10 / $0.50 |
| google/gemini-2.5-flash-lite | 8/9 | 1.3 s | $0.10 / $0.40 |
| nvidia/nemotron-3.5-lightning | 7/9 | 1.1 s | $0.07 / $0.20 |

- Nemotron answered "yes" to "नहीं, कल शाम से नहीं, दो दिन से है।" ("no, not since yesterday, two days"); in its first run it also wrote "not explicitly stated" and "false" as clinical values. The deterministic yes-guard blocks that confirmation, but it's the least trustworthy option.
- Gemma 3 27B broke the JSON schema. GPT-5 nano returned HTTP 400 on every call (probably rejects `temperature: 0` or the reasoning switch), so it is untested rather than bad.
- Cost: about 1,500 tokens in and 150 out per turn, roughly half a US cent per full demo run.

DeepSeek variants (same benchmark): `deepseek-v4.1-flash` 9/9 at 1.2 s median (1.4 s max, the most consistent); `deepseek-v4-flash-0731` 9/9 at 1.5 s; `deepseek-v4.1-flash-1017` 9/9 at 1.6 s; `deepseek-v4-flash` 8/9 on this second run (it labelled the Hindi correction as an "answer"; the value was right). **Recommended: `deepseek/deepseek-v4.1-flash`.**

## Voice-only workflow and more patients
- Requests: "whats the point of speech if i have to click things?" and "I should be able to mention any details about the patient, like 'the one with the cancer'".
- 13 synthetic patients with full records in a mock hospital system (`seed/patients.py`, `services/hospital_records.py`). Seeding is additive, so existing databases gain the new beds on restart.
- No reply tells the coordinator to click or upload any more. After a case is created the agent offers to read that bed's records ("Shall I read them now?"), and "fetch the records" works at any time. Records are read in parallel (one model call's wait instead of one per document). A policy card read from the records now applies the insurer's form.
- Patients found by description (`services/patient_search.py`): the model gets the admitted-patient roster in its context and returns `patient_query` and `candidate_beds`, which are checked against the register. Several matches are listed and chosen by order, name, bed or detail. A bed with no case gets an offer to create one. A new case on a bed guessed from a description is confirmed first. Keyless fallback: keyword search with lay and Hinglish synonyms (cancer → carcinoma, pathri → calculus, dil → coronary, aankh → cataract), gender and age cues.
- The keyless extractor now reads CT, MRI, X-ray, angiography, biopsy and biometry reports, names the procedure from the plan ("Left modified radical mastectomy"), and no longer labels pelvis/KUB ultrasounds "USG abdomen".
- Tests: `app/tests/test_patients.py` (description search, choice by order, name and detail, offer to create, records by voice, no "click"/"upload" in replies). 113 pass.

## Questions about a patient
- Reported: "Does the patient in bed 112 have any diseases like hypertension?" got the readiness summary, because there was no intent for questions, so the model picked check_status.
- New `answer_question` intent (`services/patient_qa.py`). The model answers only from that patient's facts (case fields with verification status, attached documents, hospital records on file). Its evidence snippet must be found in those facts, and the source and verification status are added by code. If it claims an answer it can't quote, or says "not recorded" while the asked field has a value, the field is read out directly instead.
- Silence in the record is never answered "yes" or "no"; the reply names what isn't recorded. For a clinical gap on an open case it offers to ask the treating doctor, and mentions an earlier skipped question (bed 112's seeded state).
- Beds without a case are answered from the admission register and hospital records. Replies follow the conversation language. Keyless mode maps question words to fields (hypertension/diabetes → past history, "since when" → symptom duration, and so on).
- Live (DeepSeek): 9 questions in English, Hinglish and Hindi, 2–4 s each, all correct after two prompt/guard fixes. 116 tests pass.

## Agent v2: tool calling with code guardrails
Built per `docs/AGENT_V2_PLAN.md`, all phases, with the recommended decisions: keyless rules mode kept as the fallback, saved commands per user with explicit sharing, a doctor picker (no OTP).
- Code: `backend/app/agent/` (`llm.py` tool-calling adapters for OpenAI-compatible/Anthropic/Gemini, `core.py` registry, `tools_desk.py`, `tools_doctor.py`, `commands.py`, `executor.py` guardrails, `prompts.py` context, `runtime.py` turn loop). New tables: users, agent_sessions, agent_pending, agent_traces, saved_commands (created by `create_all`; existing tables untouched).
- API: `/api/agent/message` routes to v2 when a key is set; `/api/doctor/agent/message`, `/api/users`, `/api/commands`, `/api/agent/traces`, `/api/agent/info`; `/api/doctor/queue?doctor_id=`.
- UI: doctor picker and hands-free assistant on the doctor console, saved-commands panel on both screens, "What did it do?" trace per desk reply.
- Tests: 136 pytest (20 new guardrail tests with a scripted fake model, plus adapter format tests for all three providers). Live suite `e2e/agent_eval.py`: 74 scenarios, 73/74 on the final full run (the one miss was the model not doing both requested actions; fixed in the prompt and passed 3/3 after), red team 12/12, p50 2.4 s, about $0.03 per run.
- Problems the live suite found and fixed: the model asking "shall I?" before calling a sensitive tool (double confirmation), a Hindi estimate stored as the bed number, doctor answers by bed filed as corrections, "save that" saving nothing.
- Deviations from the plan: no Alembic (new tables only); document passages are searched on the fly instead of a passages table; no STT-confidence readback and no streaming TTS; prompt caching is left to the provider (the system prompt and tool list are fixed per role so it can apply). Anthropic and Gemini tool calling are tested with mocked HTTP only.

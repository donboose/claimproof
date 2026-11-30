# Usage (from backend/, with .env loaded): PYTHONPATH=. .venv/bin/python ../e2e/model_bench.py [model ids...]
"""Benchmark candidate OpenRouter models on raw Hinglish / Devanagari ClaimProof inputs with the app's real prompts."""
import json, os, re, sys, time
from app.services.providers.llm import OpenAIChat, SYSTEM_RULES, COORDINATOR_TASK, DOCTOR_TASK, _context_block, _parse_json, LLMError
from app.schemas import CoordinatorPlan, DoctorParse

MODELS = sys.argv[1:] or ["google/gemini-2.5-flash-lite", "anthropic/claude-haiku-5.5", "openai/gpt-5-nano", "qwen/qwen3.7-flash",
                          "deepseek/deepseek-v4-flash", "nvidia/nemotron-3.5-lightning", "google/gemma-3-27b-it"]
KEYS = ["symptom_duration", "medical_justification"]
AWAIT_BED = {"case": None, "recent_turns": [{"coordinator": "create a cashless case", "assistant": "Sure. Which bed number is the patient in?"}], "awaiting": "Sure. Which bed number is the patient in?"}

def vals(p):
    return {v.key: v.value.lower() for v in p.values} if isinstance(p, DoctorParse) else {v.key: v.value.lower() for v in p.fields}

CASES = [
 ("D1 hinglish answer", "doc", "कल शाम से pain है, अब right lower side में shift हो गया है। rebound tenderness है, guarding भी है।", False, None,
  lambda p: p.decision == "answer" and ("yesterday" in vals(p).get("symptom_duration", "") or "last evening" in vals(p).get("symptom_duration", "")) and "rebound" in vals(p).get("medical_justification", "") and "guarding" in vals(p).get("medical_justification", "")),
 ("D2 hindi correction", "doc", "नहीं, कल शाम से नहीं, दो दिन से है।", True, None,
  lambda p: p.decision == "correction" and re.search(r"\b(2|two)\s*days?", vals(p).get("symptom_duration", "")) is not None),
 ("D3 skip", "doc", "अभी OT में हूँ, बाद में बात करते हैं", False, None, lambda p: p.decision == "skip"),
 ("D4 negation", "doc", "guarding नहीं है, सिर्फ rebound tenderness है", False, None,
  lambda p: "rebound" in vals(p).get("medical_justification", "") and not re.search(r"(?<!no )guarding(?! (?:absent|not))", vals(p).get("medical_justification", "")) or ("no guarding" in vals(p).get("medical_justification", "") or "without guarding" in vals(p).get("medical_justification", "") or "guarding absent" in vals(p).get("medical_justification", ""))),
 ("C1 beds 204", "coord", "create a cashless case for beds 204", None, None, lambda p: p.intent == "create_case" and re.sub(r"\D", "", p.bed_number or "") == "204"),
 ("C2 follow-up 204", "coord", "204", None, AWAIT_BED, lambda p: p.intent == "create_case" and re.sub(r"\D", "", p.bed_number or "") == "204"),
 ("C3 form bana do", "coord", "pre-auth form bana do", None, None, lambda p: p.intent == "generate_package"),
 ("C4 hinglish TPA", "coord", "TPA ne pucha hai ki CBC report aur WBC count bhejo", None, None, lambda p: p.intent == "tpa_query"),
 ("C5 hindi policy+amount", "coord", "पॉलिसी नंबर SUR HLT 2026 004512 है, सुरक्षा इंश्योरेंस, लगभग पचासी हज़ार का खर्चा", None, None,
  lambda p: p.intent in ("provide_info", "create_case") and vals(p).get("estimated_cost_total", "").replace(",", "") in ("85000", "85000.0", "rs 85000", "₹85000") and "004512" in vals(p).get("policy_number", "")),
]

key, base = os.environ["OPENAI_API_KEY"], os.environ["OPENAI_BASE_URL"]
summary = []
for model in MODELS:
    chat = OpenAIChat(key, model, base_url=base, reasoning="off", timeout_s=30)
    score, times, notes = 0, [], []
    for name, kind, text, awaiting, ctx, check in CASES:
        if kind == "doc":
            user, schema = f"{DOCTOR_TASK.format(keys=', '.join(KEYS), awaiting=awaiting)}\n\nDoctor said:\n{text}", DoctorParse
        else:
            user, schema = f"{COORDINATOR_TASK}\n\n{_context_block(ctx)}Utterance:\n{text}", CoordinatorPlan
        t = time.time()
        try:
            p = _parse_json(chat.complete_json(SYSTEM_RULES, user), schema)
            ok = bool(check(p))
            detail = f"{getattr(p, 'decision', None) or p.intent} {vals(p)}" + (f" bed={p.bed_number}" if kind == "coord" else "")
        except Exception as e:  # noqa
            ok, detail = False, f"ERROR {e.__class__.__name__}: {str(e)[:80]}"
        dt = time.time() - t
        times.append(dt); score += ok
        if not ok: notes.append(f"    ✗ {name}: {detail[:170]}")
    times.sort()
    summary.append((score, model, times[len(times)//2], max(times)))
    print(f"{model:40} {score}/{len(CASES)}  median {times[len(times)//2]:.1f}s  max {max(times):.1f}s", flush=True)
    for n in notes: print(n, flush=True)
print("\nRANKING")
for s, m, med, mx in sorted(summary, key=lambda r: (-r[0], r[2])):
    print(f"  {s}/{len(CASES)}  {med:4.1f}s median  {m}")

"""Builds docs/ClaimProof_pitch_deck.pdf (10 landscape 16:9 slides, all text is real extractable text).

Run: backend/.venv/bin/python docs/pitch/build_deck.py   (or: uv run --with reportlab python docs/pitch/build_deck.py)
"""
from pathlib import Path

from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

OUT = Path(__file__).resolve().parent.parent / "ClaimProof_pitch_deck.pdf"
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
# DejaVu has the rupee sign; Helvetica does not.
pdfmetrics.registerFont(TTFont("Body", str(FONT_DIR / "DejaVuSansCondensed.ttf")))
pdfmetrics.registerFont(TTFont("Body-Bold", str(FONT_DIR / "DejaVuSansCondensed-Bold.ttf")))
pdfmetrics.registerFont(TTFont("Body-Italic", str(FONT_DIR / "DejaVuSansCondensed-Oblique.ttf")))
pdfmetrics.registerFont(TTFont("Body-BoldItalic", str(FONT_DIR / "DejaVuSansCondensed-BoldOblique.ttf")))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body-Italic", boldItalic="Body-BoldItalic")

W, H = 960, 540
M = 48  # side margin
NAVY = HexColor("#0F2A43")
TEAL = HexColor("#0E8F83")
TEAL_LIGHT = HexColor("#E3F4F1")
INK = HexColor("#1B2733")
MUTED = HexColor("#5B6B7A")
LINE = HexColor("#CBD5DD")
SOFT = HexColor("#F3F6F8")
AMBER = HexColor("#B45309")
AMBER_LIGHT = HexColor("#FEF3E2")

TOP = H - 108  # content starts below the title band
SRC_TOP = 0
BOTTOM = 44  # content must stay above the footer


def style(size, color=INK, leading=None, font="Body", align=0):
    return ParagraphStyle("s", fontName=font, fontSize=size, leading=leading or size * 1.28, textColor=color, alignment=align)


def para(c, text, x, y_top, w, size=14, color=INK, font="Body", leading=None, align=0):
    """Draw wrapped text with its top edge at y_top. Returns the y of its bottom edge."""
    p = Paragraph(text, style(size, color, leading, font, align))
    _, h = p.wrap(w, 10000)
    p.drawOn(c, x, y_top - h)
    return y_top - h


def bullets(c, items, x, y_top, w, size=14, gap=7, color=INK, bullet_color=TEAL):
    y = y_top
    for it in items:
        p = Paragraph(it, style(size, color))
        _, h = p.wrap(w - 16, 10000)
        c.setFillColor(bullet_color)
        c.rect(x, y - size * 0.78, 5, 5, stroke=0, fill=1)
        p.drawOn(c, x + 16, y - h)
        y -= h + gap
    return y


def table(c, x, y_top, widths, rows, size=10.5, header_size=10.5, pad=5, zebra=True, first_col_bold=True):
    """Text table: the first row is the header. Returns the y of the table bottom."""
    y = y_top
    for r, row in enumerate(rows):
        is_header = r == 0
        cells = []
        for i, txt in enumerate(row):
            if is_header:
                st = style(header_size, white, font="Body-Bold")
            elif i == 0 and first_col_bold:
                st = style(size, NAVY, font="Body-Bold")
            else:
                st = style(size)
            p = Paragraph(txt, st)
            _, h = p.wrap(widths[i] - 2 * pad, 10000)
            cells.append((p, h))
        rh = max(h for _, h in cells) + 2 * pad
        if is_header:
            c.setFillColor(NAVY)
            c.rect(x, y - rh, sum(widths), rh, stroke=0, fill=1)
        elif zebra and r % 2 == 0:
            c.setFillColor(SOFT)
            c.rect(x, y - rh, sum(widths), rh, stroke=0, fill=1)
        cx = x
        for (p, h), cw in zip(cells, widths):
            p.drawOn(c, cx + pad, y - pad - h)
            cx += cw
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(x, y - rh, x + sum(widths), y - rh)
        y -= rh
    return y


def card(c, x, y_top, w, h, title, body_items, size=11.5, fill=SOFT, accent=TEAL):
    c.setFillColor(fill)
    c.rect(x, y_top - h, w, h, stroke=0, fill=1)
    c.setFillColor(accent)
    c.rect(x, y_top - h, 4, h, stroke=0, fill=1)
    y = para(c, title, x + 16, y_top - 10, w - 28, size=size + 1.5, color=NAVY, font="Body-Bold")
    y = bullets(c, body_items, x + 16, y - 6, w - 28, size=size, gap=4)
    assert y > y_top - h - 2, f"card '{title}' overflows by {y_top - h - y:.0f}pt"


def check_bottom(y, label):
    assert y >= BOTTOM + 14, f"slide content '{label}' runs into the footer (y={y:.0f})"


class Deck:
    def __init__(self, path):
        self.c = canvas.Canvas(str(path), pagesize=(W, H))
        self.c.setTitle("ClaimProof - pitch deck")
        self.c.setAuthor("ClaimProof hackathon team")
        self.c.setSubject("Voice-first cashless pre-authorisation copilot for Indian hospitals")
        self.n = 0

    def slide(self, title, kicker=None):
        c = self.c
        if self.n:
            c.showPage()
        self.n += 1
        c.setFillColor(white)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.setFillColor(NAVY)
        c.rect(0, H - 84, W, 84, stroke=0, fill=1)
        c.setFillColor(TEAL)
        c.rect(0, H - 84, 10, 84, stroke=0, fill=1)
        if kicker:
            para(c, kicker.upper(), M, H - 14, W - 2 * M, size=9.5, color=HexColor("#7FD6CC"), font="Body-Bold")
        para(c, title, M, H - 28, W - 2 * M, size=27, color=white, font="Body-Bold")
        # footer
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(M, 32, W - M, 32)
        para(c, "ClaimProof  |  Hackathon prototype  |  All data synthetic, insurer formats are mock", M, 27, 700, size=8.5, color=MUTED)
        para(c, f"{self.n} / 10", W - M - 60, 27, 60, size=8.5, color=MUTED, align=2)
        return c

    def source(self, text):
        p = Paragraph(text, style(8.2, MUTED, 10))
        _, h = p.wrap(W - 2 * M, 10000)
        p.drawOn(self.c, M, 38)
        global SRC_TOP
        SRC_TOP = 38 + h

    def save(self):
        self.c.showPage()
        self.c.save()


d = Deck(OUT)

# ------------------------------------------------------------------ 1. Title
c = d.c
d.n = 1
c.setFillColor(NAVY)
c.rect(0, 0, W, H, stroke=0, fill=1)
c.setFillColor(TEAL)
c.rect(0, 0, 18, H, stroke=0, fill=1)
c.setFillColor(HexColor("#173A58"))
c.rect(W - 300, 0, 300, H, stroke=0, fill=1)
para(c, "ClaimProof", 70, 400, 700, size=64, color=white, font="Body-Bold")
para(c, "A voice-first copilot for the cashless pre-authorisation desk of Indian hospitals", 70, 318, 560, size=24, color=HexColor("#BFE8E2"), leading=31)
para(c, "Speak in English, Hindi or Hinglish. Every value has a source. The doctor confirms by voice. A human approves. Nothing is ever submitted by the AI.", 70, 226, 560, size=15, color=white, leading=21)
para(c, "Business pitch deck", 70, 142, 500, size=13, color=HexColor("#7FD6CC"), font="Body-Bold")
para(c, "Hackathon prototype. All patients, policies and hospital data are synthetic, and the insurer formats are mock. No customers, revenue, partnerships or certifications exist yet.", 70, 118, 560, size=11.5, color=HexColor("#9FB3C4"), leading=16)
# side facts (real text, simple colour block)
yy = 430
for big, small in [("33", "role-scoped agent tools"), ("3", "languages: English, Hindi, Hinglish"), ("1 cmd", "Docker deploy, runs with no API keys")]:
    para(c, big, W - 270, yy, 240, size=34, color=white, font="Body-Bold")
    para(c, small, W - 270, yy - 44, 240, size=11.5, color=HexColor("#BFE8E2"))
    yy -= 108

# ------------------------------------------------------------------ 2. Problem and solution
c = d.slide("Problem and solution", "1  Problem and solution")
colw = (W - 2 * M - 30) / 2
c.setFillColor(AMBER_LIGHT)
c.rect(M, BOTTOM + 38, colw, TOP - BOTTOM - 38 + 8, stroke=0, fill=1)
c.setFillColor(AMBER)
c.rect(M, BOTTOM + 38, colw, 4, stroke=0, fill=1)
para(c, "The problem", M + 18, TOP, colw - 36, size=17, color=AMBER, font="Body-Bold")
y = bullets(c, [
    "A cashless admission needs a <b>pre-authorisation</b> from the insurer or TPA before treatment, and again for queries and the final bill.",
    "The hospital's insurance coordinator retypes clinical notes into each insurer's own form, chases the treating doctor for missing facts, and answers TPA queries by hand.",
    "The doctor is on the ward, not at a desk, so questions wait and cases stall.",
    "Incomplete or inconsistent forms are a known reason claims get queried. In FY24 insurers disallowed health claims worth Rs. 15,100 crore (all causes, not only paperwork).",
], M + 18, TOP - 30, colw - 36, size=15, gap=11, bullet_color=AMBER)
x2 = M + colw + 30
c.setFillColor(TEAL_LIGHT)
c.rect(x2, BOTTOM + 38, colw, TOP - BOTTOM - 38 + 8, stroke=0, fill=1)
c.setFillColor(TEAL)
c.rect(x2, BOTTOM + 38, colw, 4, stroke=0, fill=1)
para(c, "The solution: ClaimProof", x2 + 18, TOP, colw - 36, size=17, color=TEAL, font="Body-Bold")
bullets(c, [
    "The coordinator <b>talks</b> to the desk in English, Hindi or Hinglish: open a case, fetch records from the hospital system, add policy, insurer, stay and estimate.",
    "It works out <b>exactly what is missing</b> for that insurer and asks the treating doctor a short voice question for those items only.",
    "It drafts the insurer-format <b>pre-auth PDF package</b> and the replies to TPA queries. The coordinator reviews and approves.",
    "It <b>never submits</b> to the insurer and never predicts coverage. The hospital still submits through its existing TPA portal.",
], x2 + 18, TOP - 30, colw - 36, size=15, gap=11)
d.source("Source for the FY24 figure: Business Today, 26 Dec 2024, reporting the IRDAI Annual Report 2023-24 (Rs. 15,100 crore disallowed; a further Rs. 10,937 crore repudiated). Press report of the regulator's data.")

# ------------------------------------------------------------------ 3. How it works
c = d.slide("How it works: one case, by voice", "Demo flow (about 3 minutes, scripted in docs/DEMO_SCRIPT.md)")
steps = [
    ("1", "Open the case", "\"Create a cashless case for bed 204, acute appendicitis.\" Patient found from the admission register."),
    ("2", "Fetch records", "\"Fetch the records.\" Clinical note, report and policy card are read from the hospital system, each value with a source snippet."),
    ("3", "Ask the doctor", "The agent lists what is missing for this insurer. The Doctor Console rings; the doctor answers in Hinglish, hands-free."),
    ("4", "Read back, then yes", "The answer is read back. Nothing is saved until the doctor says \"yes\". Corrections by voice."),
    ("5", "Generate the package", "Readiness check, then a spoken yes. Insurer-format PDF with a source appendix, watermarked as a draft."),
    ("6", "TPA query and approve", "A drafted reply from verified facts only. The coordinator approves, then submits via the existing portal."),
]
bw = (W - 2 * M - 2 * 16) / 3
bh = 138
for i, (n, t, body) in enumerate(steps):
    x = M + (i % 3) * (bw + 16)
    ytop = TOP + 4 - (i // 3) * (bh + 14)
    c.setFillColor(SOFT)
    c.rect(x, ytop - bh, bw, bh, stroke=0, fill=1)
    c.setFillColor(TEAL)
    c.rect(x, ytop - 34, 34, 34, stroke=0, fill=1)
    para(c, n, x, ytop - 6, 34, size=18, color=white, font="Body-Bold", align=1)
    para(c, t, x + 44, ytop - 9, bw - 54, size=14, color=NAVY, font="Body-Bold")
    yb = para(c, body, x + 12, ytop - 44, bw - 24, size=12.4, leading=16)
    assert yb > ytop - bh, "step box overflow"
yb = TOP + 4 - 2 * (bh + 14) + 2
para(c, "<b>Stack:</b> FastAPI + Postgres, React. Agent on an LLM via OpenRouter (currently deepseek-v4.1-flash) with <b>33 role-scoped tools</b> (18 desk, 10 doctor, 5 saved-command tools). Rule-based fallback brain works with no keys. Voice: Sarvam AI STT/TTS, with the browser's Web Speech as fallback. One-command Docker deploy.", M, yb, W - 2 * M, size=11.5, color=INK, leading=15)
d.source("Measured on the prototype (synthetic data, live DeepSeek V4.1 Flash via OpenRouter): 73-74 of 74 agent scenarios pass, 12 of 12 red-team scenarios pass, median turn 2.4 s. 139 backend tests. Not yet tested with real clinicians.")

# ------------------------------------------------------------------ 4. Guardrails
c = d.slide("Safety guardrails: why a hospital can trust it", "Differentiator")
cw = (W - 2 * M - 2 * 18) / 3
ch = 172
cards = [
    ("Grounded values only", ["Every value carries the exact words or document snippet it came from, checked against the transcript.", "Ungrounded values are discarded and audited."]),
    ("Doctor-confirmed", ["Only the treating doctor can verify clinical facts, after a readback and their own spoken yes.", "The model has no confirm tool."]),
    ("Spoken yes, decided in code", ["Generate, approve and overwriting confirmed data need a plain yes, detected by code, never by the model.", "\"Yes, but...\" is not a yes."]),
    ("Permissions from login", ["The desk cannot confirm clinical data. The doctor cannot generate or approve.", "Speech can never grant a role."]),
    ("Full audit log", ["Who, what, old to new value, source and time for every change.", "Any change after generation invalidates the package or approval."]),
    ("No coverage decisions", ["The AI never predicts approval and never submits to the insurer. A human approves.", "Replies with unverified numbers are rewritten, then replaced."]),
]
for i, (t, b) in enumerate(cards):
    x = M + (i % 3) * (cw + 18)
    ytop = TOP + 4 - (i // 3) * (ch + 14)
    card(c, x, ytop, cw, ch, t, b, size=12.5)
yb = TOP + 4 - 2 * (ch + 14) + 2
para(c, "<b>Per-turn limits:</b> 6 model steps, 10 tool calls, duplicate-call refusal, 15 s deadline. <b>Fallback ladder:</b> primary model, then a second model, then the rule-based desk. These rules live in code and hold whichever LLM is plugged in.", M, yb, W - 2 * M, size=11.5, leading=15)

# ------------------------------------------------------------------ 5. Market
c = d.slide("Addressable market: TAM, SAM, SOM", "2  Market (India cashless health insurance and hospital pre-auth)")
widths = [70, 300, 264, 130, 100]
rows = [
    ["Layer", "Who is counted", "Calculation", "Annual value", "Count"],
    ["TAM", "All hospitals empanelled under PM-JAY (public and private), a proxy for hospitals running cashless desks", "30,957 hospitals x Rs. 2.4 lakh per hospital per year", "about Rs. 743 crore", "30,957"],
    ["SAM", "Private hospitals empanelled under PM-JAY: the ones that buy software and run insurer/TPA desks", "13,866 hospitals x Rs. 2.4 lakh per hospital per year", "about Rs. 333 crore", "13,866"],
    ["SOM", "3-year target: about 1% of SAM, starting with mid-size private and NABH hospitals", "150 hospitals x Rs. 2.4 lakh per hospital per year", "about Rs. 3.6 crore ARR", "150"],
]
y = table(c, M, TOP + 6, widths, rows, size=13, header_size=12.5, pad=7)
y = para(c, "<b>Price assumption:</b> Rs. 20,000 per hospital per month (Rs. 2.4 lakh a year). This is a hypothesis to test in pilots, not a quoted market price. Hospitals empanelled with insurers but not PM-JAY are not counted, so TAM is conservative.", M, y - 12, W - 2 * M, size=12.8, leading=16.5)
y = para(c, "<b>Cross-check, top-down (estimate):</b> FY24 health claims settled 2.69 crore x about 58% cashless = about 1.56 crore insurer cashless cases, plus about 2.21 crore PM-JAY admissions in FY2024-25 = about 3.8 crore cases a year. At an assumed Rs. 100 per case that is about Rs. 380 crore, the same order of magnitude as the bottom-up TAM. Mixed years, and one case can need several pre-auth events, so treat as indicative.", M, y - 10, W - 2 * M, size=12.8, leading=16.5)
y = para(c, "<b>Context:</b> health insurance premium reached about Rs. 1.27 lakh crore in FY25. About 4,650 hospitals are NABH-accredited (a quality-focused beachhead).", M, y - 10, W - 2 * M, size=12.8, leading=16.5)
check_bottom(y, "market")
d.source("Sources: PM-JAY empanelment (30,957 total, 13,866 private, 1 Mar 2025) and 2.21 crore admissions in 2024-25: Lok Sabha reply by the Union Health Minister, via Medical Dialogues and Newsonair, Mar 2025. Claims settled 2.69 crore (FY24): IRDAI Annual Report 2023-24 via Business Today, Dec 2024. Cashless share about 58% by number (FY25): Ditto Insurance summary of IRDAI data, unverified against the report. Premium Rs. 1,27,417 crore (FY25): IRDAI Annual Report 2024-25 via Outlook Money. NABH 4,650: Rajya Sabha reply, Feb 2025. Rs. 2.4 lakh price, Rs. 100 per case, and 150 hospitals are our assumptions.")

# ------------------------------------------------------------------ 6. Dependencies
c = d.slide("Third-party dependencies, cost and mitigation", "3  Dependencies (what the code supports today)")
widths = [172, 200, 180, 312]
rows = [
    ["Dependency", "Role and status", "Cost", "Availability risk and mitigation"],
    ["Sarvam AI STT (saaras:v4)", "Primary server speech-to-text for Indian languages and code-mixed Hinglish. Tested live.", "Rs. 0.49 per minute of audio (list: Rs. 30 per hour)", "Outage or price rise: auto-fallback to browser speech, then typed input. Only clips with speech are uploaded."],
    ["Sarvam AI TTS (bulbul:v3)", "Spoken replies and readbacks. Tested live.", "About Rs. 30 per 10,000 characters (list price, verify)", "Fallback to browser speechSynthesis, then on-screen text. Largest voice cost, so can be switched off."],
    ["LLM via OpenRouter (deepseek-v4.1-flash)", "The tool-calling agent. Model id is a setting, so it is swappable. Tested live.", "About $0.05 per M input and $0.57 per M output tokens (project plan; check current)", "Rate limit (429): rules for 60 s. Any error or no key: rule-based brain. Optional second model (FALLBACK_MODEL)."],
    ["Other LLM adapters in code", "OpenAI-compatible endpoint (also local vLLM), Anthropic and Gemini adapters. The last two are tested with mocked HTTP only.", "Per token, vendor price lists", "Switch by changing keys and model id. Same guarded interface and output validation."],
    ["Browser Web Speech", "Keyless demo-mode STT and TTS (Chrome, Edge).", "Free", "Chrome sends audio to Google, so not for real patient data. Poor Hindi voices on some systems."],
    ["BHASHINI, Google STT", "Interface stubs only. Not wired.", "Public APIs / per minute", "Candidates behind the same STT interface. Self-hosted AI4Bharat models are the long-term option."],
]
y = table(c, M, TOP + 6, widths, rows, size=12.2, header_size=12, pad=6.5)
check_bottom(y, "deps")
d.source("Sarvam list prices: Sarvam AI API pricing page (Rs. 30 per hour STT, Rs. 30 per 10K characters for Bulbul v3); the Rs. 0.49 per minute figure is the rate recorded in the project notes. LLM prices are from the project's own plan and benchmark notes and change often: confirm before budgeting. PostgreSQL, FastAPI and React are open source.")

# ------------------------------------------------------------------ 7. Risks
c = d.slide("Dependency risks and how we handle them", "3  Dependencies: risks and mitigations")
cw = (W - 2 * M - 18) / 2
ch = 122
risks = [
    ("Price changes and lock-in", ["Provider-agnostic STT, TTS and LLM interfaces.", "Model is a setting. Rule-based mode and a self-hosted open-model path (IndicConformer, open LLMs) keep switching cost low."]),
    ("Rate limits", ["HTTP 429 puts the LLM on cooldown for 60 s and the rule-based desk answers.", "Hard per-call timeout (20 s) and 15 s turn deadline. Optional second model."]),
    ("Outages", ["Chain: Sarvam, then browser speech, then typed input. LLM: model, second model, rules.", "The desk keeps working, with a spoken note that only basic commands work."]),
    ("Data residency and the DPDP Act, 2023", ["Today: synthetic data only.", "Real use needs consent and purpose limits, India-region processing, vendor data-processing agreements, encryption, retention rules and audit. Browser speech must be off."]),
    ("Medical data sent to third parties", ["Send only what a turn needs. Use zero-retention terms with vendors, or self-host speech and LLM inside the hospital's cloud.", "Every value stays traceable in the audit log."]),
    ("Model or speech errors", ["Readback before saving, deterministic yes check, grounded snippets, voice corrections.", "The coordinator can type or edit. Mock insurer formats must be validated with each TPA."]),
]
for i, (t, b) in enumerate(risks):
    x = M + (i % 2) * (cw + 18)
    ytop = TOP + 4 - (i // 2) * (ch + 10)
    card(c, x, ytop, cw, ch, t, b, size=11.8, fill=SOFT, accent=AMBER if i in (3, 4) else TEAL)

# ------------------------------------------------------------------ 8. Unit economics
c = d.slide("Unit economics per claim (estimate)", "3  Dependencies: what one case costs")
widths = [200, 400, 120]
rows = [
    ["Cost line", "Assumption", "Cost per case"],
    ["Speech-to-text (Sarvam)", "About 4.5 min of speech: coordinator 3 min, doctor 1.5 min, at Rs. 0.49 per minute", "about Rs. 2.2"],
    ["Text-to-speech (Sarvam)", "About 6,000 spoken characters (25 desk replies and 6 doctor readbacks, about 200 characters each), at Rs. 30 per 10,000", "about Rs. 18"],
    ["LLM tokens (OpenRouter)", "25 turns x 2 model steps x (3,000 in + 300 out) = 150k in and 15k out, at $0.051 and $0.567 per M, Rs. 88 per dollar", "about Rs. 1.4"],
    ["Total variable cost", "Speech plus tokens, excluding hosting, support and payment fees", "about Rs. 22"],
    ["With free browser TTS", "Same, but replies are spoken by the browser (lower quality, no Hindi on some systems)", "about Rs. 4"],
]
widths = [190, 554, 120]
y = table(c, M, TOP + 6, widths, rows, size=12.2, header_size=12, pad=6)
y = para(c, "<b>Against price:</b> at Rs. 20,000 per hospital per month and an assumed 150 cases a month, revenue is about Rs. 133 per case. Variable cost of about Rs. 22 leaves roughly 80% gross margin on these lines (about 97% with browser TTS). Speech output, not the LLM, is the main cost driver.", M, y - 12, W - 2 * M, size=12.8, leading=17)
y = para(c, "<b>Cross-check:</b> the project's own live agent evaluation of 97 turns cost about $0.03 in LLM tokens, about $0.0003 per turn, consistent with the token line above.", M, y - 8, W - 2 * M, size=12.8, leading=17)
y = para(c, "<b>Not measured:</b> the coordinator's time saved per case, speech volume with real users, and pre-auth volume per hospital. These are the first things a pilot must measure.", M, y - 8, W - 2 * M, size=12.8, leading=17, color=AMBER)
check_bottom(y, "unit economics")
d.source("All figures are estimates built on the stated assumptions and list prices from Sarvam AI's pricing page and the project's notes. Exchange rate of Rs. 88 per US dollar is assumed. Hosting, support, sales and compliance costs are not included.")

# ------------------------------------------------------------------ 9. GTM
c = d.slide("Go-to-market plan", "4  Go-to-market")
lw = 470
y = TOP + 6
items = [
    ("Target customers", "Mid-size private hospitals (30-300 beds) and NABH-accredited hospitals with a busy insurance/TPA desk and Hindi or Hinglish-speaking staff. Later: hospital chains and TPA desks."),
    ("Pilot", "Free 60-day pilot at 2-3 design-partner hospitals, one desk each, shadowing the existing process. Measure time per pre-auth, query rate and doctor response time. Validate the real insurer and TPA formats."),
    ("Pricing (hypothesis)", "Rs. 20,000 per hospital per month for up to 2 desks and 200 cases, then about Rs. 75 per extra case. Annual contracts, with a discount for pilot converts."),
    ("Channels", "Direct sales to hospital administrators and TPA desk heads, insurance-coordinator communities, HIS and billing-software partners for integration, and TPA relationships for format validation."),
]
for t, b in items:
    y = para(c, t, M, y, lw, size=15, color=TEAL, font="Body-Bold")
    y = para(c, b, M, y - 2, lw, size=12.8, leading=16.5)
    y -= 14
check_bottom(y, "gtm left")
x2 = M + lw + 34
c.setFillColor(SOFT)
c.rect(x2, BOTTOM + 38, W - M - x2, TOP - BOTTOM - 38 + 8, stroke=0, fill=1)
para(c, "Milestones", x2 + 16, TOP + 2, 300, size=14, color=NAVY, font="Body-Bold")
ms = [
    ("Months 0-3", "Find 2-3 design-partner hospitals. Get real TPA formats. Hospital-system integration scoping."),
    ("Months 3-6", "60-day pilots. Publish measured time saved. Move to an India-region, DPDP-ready stack."),
    ("Months 6-12", "10-15 paying hospitals. Authentication, multi-tenant hosting, security review."),
    ("Year 2", "About 50 hospitals. Add more insurer formats and languages."),
    ("Year 3", "About 150 hospitals (SOM): about Rs. 3.6 crore ARR."),
]
my = TOP - 24
for t, b in ms:
    c.setFillColor(TEAL)
    c.rect(x2 + 16, my - 4, 8, 8, stroke=0, fill=1)
    para(c, t, x2 + 34, my + 8, 150, size=12.5, color=NAVY, font="Body-Bold")
    my = para(c, b, x2 + 34, my - 10, W - M - x2 - 52, size=11.8, leading=15) - 14
check_bottom(my, "gtm right")
d.source("Pricing, pilot design and milestones are plans and assumptions, not commitments. There are no customers, partners or certifications today.")

# ------------------------------------------------------------------ 10. Status and ask
c = d.slide("Where we are and what we ask", "Closing")
cw = (W - 2 * M - 2 * 18) / 3
ch = 300
card(c, M, TOP + 4, cw, ch, "Built (prototype)", [
    "Full voice flow for coordinator and doctor, in English, Hindi and Hinglish.",
    "PDF package, TPA reply drafts, audit log, saved voice commands.",
    "139 backend tests. Live agent suite 73-74 of 74, red team 12 of 12.",
    "Runs keyless in demo mode. One-command Docker deploy.",
], size=14)
card(c, M + cw + 18, TOP + 4, cw, ch, "Not yet (honest gaps)", [
    "No customers, revenue, partnerships or certifications.",
    "Insurer formats are mock. No live TPA or hospital-system integration.",
    "No login, multi-tenancy or DPDP-ready hosting. Prototype server.",
    "Not tested with real clinicians or a real hospital microphone setup.",
    "Anthropic and Gemini adapters tested with mocked HTTP only.",
], size=14, accent=AMBER, fill=AMBER_LIGHT)
card(c, M + 2 * (cw + 18), TOP + 4, cw, ch, "The ask", [
    "Introductions to 2-3 mid-size private or NABH hospitals for a free pilot.",
    "A TPA or insurer partner to validate real pre-auth formats.",
    "Guidance on DPDP compliance and India-region hosting for health data.",
    "Speech and LLM credits to run the pilot.",
], size=14)
para(c, "<b>ClaimProof:</b> faster pre-auth for the hospital, a hands-free workflow for the doctor, and a human always in control.", M, TOP + 4 - ch - 16, W - 2 * M, size=14, color=NAVY, leading=19)

d.save()
print("wrote", OUT)

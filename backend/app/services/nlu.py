"""Deterministic language helpers for the rule-based demo brain (English, Hinglish, Devanagari Hindi).

Everything here is pure: text in, structured values out. Every extracted value carries the exact
snippet of the user's words it came from, so callers can ground it against the transcript.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------- language


_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_HINGLISH_TOKENS = {
    "hai", "hain", "kya", "karo", "kar", "se", "mein", "ka", "ki", "ke", "nahi", "nahin", "haan", "han", "banao",
    "bana", "poochho", "pucho", "poocho", "puchho", "bhi", "ab", "kal", "shaam", "abhi", "aur", "wala", "wali", "kitna",
    "baaki", "bacha", "aayi", "aaya", "gaya", "ho", "tha", "thi", "din", "sahi", "ji", "theek", "batao", "dard", "kab",
    "chahiye", "raha", "rahi", "lagao", "bhejo", "liye", "par", "pe", "ko",
}


def detect_language(text: str) -> str:
    """Return 'hi' for Devanagari or clearly Hinglish input, else 'en'."""
    if _DEVANAGARI.search(text):
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(1 for w in words if w in _HINGLISH_TOKENS)
    return "hi" if hits >= 2 and hits / max(len(words), 1) >= 0.15 else "en"


def normalize(text: str) -> str:
    """Lowercase, unify punctuation/whitespace; used for grounding checks and matching."""
    t = text.lower()
    t = t.replace("→", "->").replace("’", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"[^\wऀ-ॿ%/.\-:>+]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------- numbers

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "a": 1, "an": 1,
}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000, "lac": 100000, "crore": 10000000, "k": 1000}
# Romanized Hindi numerals commonly used in speech.
_HI_NUMS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "chhah": 6, "saat": 7,
    "aath": 8, "nau": 9, "das": 10, "bees": 20, "tees": 30, "chalis": 40, "pachaas": 50, "pachas": 50, "saath": 60,
    "sattar": 70, "assi": 80, "pachasi": 85, "pachaasi": 85, "nabbe": 90, "sau": 100, "hazaar": 1000, "hazar": 1000,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "पचासी": 85, "सौ": 100, "हज़ार": 1000, "हजार": 1000, "लाख": 100000,
}
_HI_SCALE_WORDS = {"sau", "hazaar", "hazar", "सौ", "हज़ार", "हजार", "लाख"}
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def parse_number_words(phrase: str) -> int | None:
    """'eighty-five thousand' -> 85000, 'one lakh twenty thousand' -> 120000, 'two zero four' -> 204."""
    tokens = [t for t in re.split(r"[\s\-]+", phrase.lower().strip()) if t and t != "and"]
    if not tokens:
        return None
    if len(tokens) >= 2 and all(t in _UNITS and _UNITS[t] < 10 and t not in ("a", "an") for t in tokens):
        return int("".join(str(_UNITS[t]) for t in tokens))
    total, current, seen = 0, 0, False
    for t in tokens:
        if t in _UNITS:
            current += _UNITS[t]
        elif t in _TENS:
            current += _TENS[t]
        elif t in _HI_NUMS and t not in _HI_SCALE_WORDS:
            current += _HI_NUMS[t]
        elif t in _SCALES or t in _HI_SCALE_WORDS:
            scale = _SCALES.get(t) or _HI_NUMS[t]
            current = max(current, 1) * scale
            if scale >= 1000:
                total += current
                current = 0
        else:
            return None
        seen = True
    return total + current if seen else None


def words_to_digits(text: str) -> str:
    """Replace spans of number words with digits so regexes only need to handle digits."""
    text = text.translate(_DEVANAGARI_DIGITS)
    text = re.sub(r"\b(hundred|thousand|lakhs?)\s+and\s+", r"\1 ", text, flags=re.I)  # "two hundred and four"
    _digit = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|\d)"
    text = re.sub(rf"\b({_digit})\s+oh\s+(?={_digit}\b)", r"\1 zero ", text, flags=re.I)  # "two oh four": spoken zero
    text = re.sub(r"(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|लाख)\b", lambda m: str(int(float(m.group(1)) * 100000)), text, flags=re.I)
    pattern = re.compile(
        r"\b(?:(?:" + "|".join(sorted(list(_UNITS) + list(_TENS) + list(_SCALES), key=len, reverse=True)) + r")(?:[\s\-]+|(?=[^\w\s\-])|$))+",
        re.I,
    )

    def repl(m: re.Match[str]) -> str:
        span = m.group(0)
        stripped = span.strip(" -")
        if stripped.lower() in ("a", "an", "k"):
            return span
        n = parse_number_words(stripped)
        trailing = span[len(span.rstrip()):]
        return f"{n}{trailing}" if n is not None else span

    out = pattern.sub(repl, text)
    # Romanized Hindi numerals only before a unit/scale word (avoid English "do", "ek" etc. elsewhere).
    hi_pattern = re.compile(
        r"\b(" + "|".join(sorted((k for k in _HI_NUMS if k.isascii() and k not in _HI_SCALE_WORDS), key=len, reverse=True))
        + r")\s+(din|dino|hafte|hafta|mahine|mahina|saal|ghante|ghanta|hazaar|hazar|lakh|sau|days?|weeks?|months?|years?|hours?)\b",
        re.I,
    )
    out = hi_pattern.sub(lambda m: f"{_HI_NUMS[m.group(1).lower()]} {m.group(2)}", out)
    out = re.sub(r"\b(\d+)\s+(hazaar|hazar|हज़ार|हजार)\b", lambda m: str(int(m.group(1)) * 1000), out, flags=re.I)
    out = re.sub(r"(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|लाख)\b", lambda m: str(int(float(m.group(1)) * 100000)), out, flags=re.I)
    out = re.sub(r"\b(\d+)\s*k\b", lambda m: str(int(m.group(1)) * 1000), out, flags=re.I)
    # Devanagari number phrases ("दो सौ चार") as one span, then any single words left over.
    dev = sorted((k for k in _HI_NUMS if not k.isascii()), key=len, reverse=True)
    dev_span = re.compile(r"(?:" + "|".join(dev) + r")(?:\s+(?:" + "|".join(dev) + r"))*")
    out = dev_span.sub(lambda m: str(parse_number_words(m.group(0)) or m.group(0)), out)
    for word, n in _HI_NUMS.items():
        if not word.isascii():
            out = out.replace(word, str(n))
    return out


def parse_amount(text: str) -> int | None:
    t = words_to_digits(text)
    m = re.search(r"(?:₹|rs\.?|inr|rupees?)?\s*(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)", t, re.I)
    if not m:
        return None
    return int(float(m.group(1).replace(",", "")))


def format_inr(amount: int | str) -> str:
    """Indian digit grouping: 120000 -> ₹1,20,000."""
    n = int(str(amount).replace(",", "").replace("₹", "").strip() or 0)
    s = str(n)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        s = f"{head},{tail}"
    return f"₹{s}"


# ---------------------------------------------------------------- yes / no / skip

_YES = re.compile(
    r"^(?:yes|yeah|yep|yup|ya|haan|haa|han|ha|ji|ji haan|ji ha|ok|okay|sure|correct|confirm|confirmed|right|bilkul|theek hai|"
    r"thik hai|sahi hai|sahi|go ahead|please do|do it|haan ji|हाँ|हां|जी|सही|ठीक)\b",
    re.I,
)
_YES_ANY = re.compile(r"\b(?:sahi hai|that'?s (?:right|correct)|is correct|yes|haan|confirm(?:ed)?|bilkul|सही है)\b", re.I)
_NO = re.compile(r"^(?:no|nope|nah|nahi|nahin|na|galat|wrong|incorrect|cancel|don'?t|mat|नहीं|ना|गलत)\b", re.I)
_SKIP = re.compile(r"\b(?:skip|later|baad mein|baad me|abhi nahi|abhi nahin|not now|busy|call back|बाद में)\b", re.I)


def yes_no(text: str) -> str | None:
    """Classify a short reply as 'yes', 'no', 'skip' or None."""
    t = text.strip().lower().strip(".!?,। ")
    if _SKIP.search(t) or "बाद में" in t:
        return "skip"
    if t.startswith(("नहीं", "ना ", "गलत")):
        return "no"
    if t.startswith(("हाँ", "हां", "जी", "सही", "ठीक")):
        return "yes"
    if _NO.search(t):
        return "no"
    if _YES.search(t) or (len(t.split()) <= 6 and _YES_ANY.search(t)):
        return "yes"
    return None


# ---------------------------------------------------------------- extracted values


@dataclass
class Stated:
    key: str
    value: str
    snippet: str


def _snip(text: str, m: re.Match[str], group: int = 0) -> str:
    return text[m.start(group): m.end(group)].strip()


# ---------------------------------------------------------------- durations

_NEGATION = re.compile(r"\b(?:not|nahi|nahin|na|no)\b|नहीं", re.I)

_RELATIVE_DURATIONS: list[tuple[str, str]] = [
    (r"since (?:yesterday|last) evening|kal shaam se|kal sham se|कल शाम से", "Since yesterday evening"),
    (r"since last night|since yesterday night|kal raat se|कल रात से", "Since last night"),
    (r"since yesterday morning|kal subah se|कल सुबह से", "Since yesterday morning"),
    (r"since this morning|aaj subah se|आज सुबह से", "Since this morning"),
    (r"since (?:the )?day before yesterday|parso se|परसों से", "Since the day before yesterday"),
    (r"since yesterday|kal se|कल से", "Since yesterday"),
]
_UNIT_NAMES = {
    "day": "day", "days": "day", "din": "day", "dino": "day", "दिन": "day",
    "hour": "hour", "hours": "hour", "ghante": "hour", "ghanta": "hour", "hrs": "hour", "hr": "hour",
    "week": "week", "weeks": "week", "hafte": "week", "hafta": "week",
    "month": "month", "months": "month", "mahine": "month", "mahina": "month",
    "year": "year", "years": "year", "saal": "year",
}


_STAY_CONTEXT = re.compile(r"\bstay\b|admission|admit|in hospital|hospitali[sz]|rukna|rahenge|discharge|\bnights?\b", re.I)
SYMPTOM_CONTEXT = re.compile(r"pain|symptom|complain|c/o|dard|takleef|fever|bukhar|vomit|ulti|since|\bse\b|से", re.I)


def _clauses(text: str) -> list[str]:
    return [c for c in re.split(r"[,.;]|\bbut\b|\bbalki\b|\bbelki\b|\blekin\b", text, flags=re.I) if c.strip()]


def extract_duration(text: str) -> Stated | None:
    """Find a symptom duration, ignoring negated clauses ("not since yesterday", "do din nahi")."""
    for clause in _clauses(text):
        if _NEGATION.search(clause) or _STAY_CONTEXT.search(clause):
            continue
        low = clause.lower()
        for pattern, value in _RELATIVE_DURATIONS:
            m = re.search(pattern, low)
            if m:
                return Stated("symptom_duration", value, _snip(clause, m))
        digits = words_to_digits(clause)
        m = re.search(r"(\d+(?:\.\d+)?)\s*(days?|din|dino|दिन|hours?|hrs?|ghante|ghanta|weeks?|hafte|hafta|months?|mahine|mahina|years?|saal)\b", digits, re.I)
        if m:
            n = m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1)
            unit = _UNIT_NAMES[m.group(2).lower()]
            value = f"{n} {unit}{'' if n == '1' else 's'}"
            return Stated("symptom_duration", value, clause.strip())
    return None


# Chrome in hi-IN often writes English loanwords in Devanagari ("राइट लोअर साइड", "शिफ्ट"), so both scripts are matched.
_SHIFT = r"shift|migrat|moved|move ho|chala gaya|aa gaya|radiat|शिफ्ट|चला गया|आ गया"
_RIGHT_LOWER = r"right lower|rif|right iliac|lower right|right side|राइट लोअर|लोअर राइट|राइट साइड|दाईं|दाहिने"
_MIGRATION = re.compile(rf"(?:{_SHIFT})[^.।]*?(?:{_RIGHT_LOWER})|(?:{_RIGHT_LOWER})[^.।]*?(?:{_SHIFT})", re.I)


def extract_migration(text: str) -> str | None:
    m = _MIGRATION.search(text)
    return _snip(text, m) if m else None


# ---------------------------------------------------------------- clinical findings / history

_FINDINGS = [
    (r"rebound tenderness|rebound|रिबाउंड", "rebound tenderness"),
    (r"guarding|गार्डिंग", "guarding"),
    (r"rigidity|rigid abdomen|रिजिडिटी", "rigidity"),
    (r"mc ?burney'?s?(?: point)?(?: tenderness)?", "McBurney's point tenderness"),
    (r"rovsing'?s?(?: sign)?", "Rovsing's sign positive"),
    (r"psoas sign", "psoas sign positive"),
    (r"murphy'?s?(?: sign)?", "Murphy's sign positive"),
    (r"perforation|perforated", "risk of perforation"),
]


def extract_justification(text: str) -> Stated | None:
    """Clinical findings that justify surgery, with per-finding negation ("guarding nahi hai")."""
    found: list[str] = []
    spans: list[tuple[int, int]] = []
    for clause in re.split(r"[,.;।]|\baur\b|\band\b|और", text, flags=re.I):
        for pattern, label in _FINDINGS:
            m = re.search(pattern, clause, re.I)
            if not m:
                continue
            negated = bool(re.search(r"\b(?:no|not|nahi|nahin|absent|without)\b|नहीं", clause, re.I))
            entry = f"no {label}" if negated else f"{label} present"
            if label == "risk of perforation" and not negated:
                entry = "risk of perforation"
            if entry not in found:
                found.append(entry)
            idx = text.find(clause)
            if idx >= 0:
                spans.append((idx, idx + len(clause)))
    if not found or all(f.startswith("no ") for f in found):
        return None
    value = ", ".join(found)
    value = value[0].upper() + value[1:]
    start, end = min(s for s, _ in spans), max(e for _, e in spans)
    return Stated("medical_justification", value, text[start:end].strip(" ,.") if spans else text)


_CONDITIONS = {
    "diabetes": "diabetes mellitus", "diabetic": "diabetes mellitus", "sugar ki bimari": "diabetes mellitus", "sugar hai": "diabetes mellitus",
    "hypertension": "hypertension", "hypertensive": "hypertension", "high bp": "hypertension", "bp ki bimari": "hypertension", "high blood pressure": "hypertension",
    "asthma": "asthma", "thyroid": "thyroid disorder", "hypothyroid": "hypothyroidism", "tb": "tuberculosis",
    "heart disease": "heart disease", "cardiac": "heart disease", "kidney disease": "kidney disease",
}


def extract_past_history(text: str) -> Stated | None:
    low = text.lower()
    neg = re.search(
        r"(?:no|koi bhi|koi)\s+(?:known\s+)?(?:significant\s+)?(?:pre-?existing|past|old|purani|purana|medical|comorbid\w*)?\s*"
        r"(?:disease|illness|history|bimari|bimaari|comorbidit\w*|problem)s?(?:\s+(?:nahi|nahin|hai nahi))?"
        r"|(?:koi|kuch)\s+(?:purani\s+)?(?:bimari|bimaari|history)\s+(?:nahi|nahin)"
        r"|not (?:a )?known case of [a-z ]+|no k/?c/?o|nothing significant|unrelated to any pre-?existing",
        low,
    )
    neg_aliases = {**_CONDITIONS, "dm": "diabetes mellitus", "htn": "hypertension", "bp": "hypertension", "sugar": "diabetes mellitus"}
    conds_neg = list(dict.fromkeys(v for k, v in neg_aliases.items() if re.search(rf"\b(?:no|not|nahi|non)[ -]?{re.escape(k)}\b|\b{re.escape(k)}\s+(?:nahi|nahin|nahi hai|not)\b", low)))
    conds_pos = [
        v for k, v in _CONDITIONS.items()
        if re.search(rf"\b{re.escape(k)}\b", low) and v not in conds_neg and not neg
    ]
    if conds_pos:
        dur = re.search(r"(\d+)\s*(years?|saal|months?)", words_to_digits(low))
        detail = f" for {dur.group(1)} {'years' if dur.group(2).startswith(('y', 's')) else 'months'}" if dur else ""
        value = "Known case of " + ", ".join(dict.fromkeys(conds_pos)) + detail
        return Stated("past_history", value, text.strip())
    if neg or conds_neg:
        extra = f" (no {', no '.join(dict.fromkeys(conds_neg))})" if conds_neg else ""
        snippet = _snip(text, neg) if neg else text.strip()
        return Stated("past_history", f"No known pre-existing disease{extra}; condition is not related to any pre-existing disease", snippet)
    return None


def extract_wbc(text: str) -> Stated | None:
    t = words_to_digits(text)
    m = re.search(r"\b(?:wbc|tlc|white (?:blood )?(?:cell )?count|total count)\b[^\d]{0,20}(\d{1,2}(?:,\d{3})|\d{4,6}|\d{1,2}(?:\.\d)?\s*(?:k|thousand))", t, re.I)
    if not m:
        return None
    raw = m.group(1)
    n = parse_amount(raw) if "k" in raw.lower() or "thousand" in raw.lower() else int(raw.replace(",", ""))
    if n is None:
        return None
    return Stated("lab_findings", f"Total WBC count {format_inr(n)[1:]} /cumm", text.strip())


_ICD = re.compile(r"\b([A-TV-Z]\d{2}(?:\.\d{1,2})?)\b", re.I)


def extract_icd(text: str) -> Stated | None:
    m = _ICD.search(text.upper())
    return Stated("icd10_code", m.group(1).upper(), _snip(text, m)) if m else None


# ---------------------------------------------------------------- diagnoses

DIAGNOSES: list[tuple[str, str, str | None]] = [
    # pattern, canonical name, ICD-10 suggestion (suggestion only; doctor must confirm)
    (r"(?:acute\s+)?appendicitis|appendix", "Acute appendicitis", "K35.80"),
    (r"(?:acute\s+)?(?:calculous\s+)?cholecystitis|gall ?stones?|gall ?bladder stones?", "Acute cholecystitis", "K81.0"),
    (r"(?:right |left )?inguinal hernia|hernia", "Inguinal hernia", "K40.90"),
    (r"(?:senile |mature )?cataract", "Cataract", "H25.9"),
    (r"kidney stones?|renal (?:calculus|calculi|stone)|ureteric (?:calculus|stone)", "Renal calculus", "N20.0"),
    (r"dengue(?: fever)?", "Dengue fever", "A90"),
    (r"pneumonia", "Pneumonia", "J18.9"),
    (r"fracture", "Fracture", None),
]


def extract_diagnosis(text: str) -> tuple[Stated, str | None] | None:
    for pattern, name, icd in DIAGNOSES:
        m = re.search(pattern, text, re.I)
        if m:
            snippet = _snip(text, m)
            value = snippet[0].upper() + snippet[1:] if re.search(r"[a-z]", snippet[1:]) else name
            if name.lower() in snippet.lower() or len(snippet) > 4:
                value = snippet.strip()
                value = value[0].upper() + value[1:]
            if value.lower() in ("appendix", "hernia", "gallstones", "gall stones"):
                value = name
            return Stated("provisional_diagnosis", value, snippet), icd
    return None


def icd_suggestion(diagnosis: str | None) -> str | None:
    if not diagnosis:
        return None
    for pattern, _, icd in DIAGNOSES:
        if icd and re.search(pattern, diagnosis, re.I):
            return icd
    return None


# ---------------------------------------------------------------- coordinator statements

_ROOMS = [
    (r"general ward|general|ward bed", "General ward"),
    (r"semi[- ]?private|twin sharing|sharing", "Semi-private (twin sharing)"),
    (r"private room|single room|private", "Private room"),
    (r"deluxe", "Deluxe room"),
    (r"\bicu\b|intensive care", "ICU"),
    (r"day care|daycare", "Day care"),
]
_COST_ITEMS = [
    (r"room(?: rent| charges?)?", "Room"),
    (r"surgeon(?:'?s)?(?: fees?| charges?)?|surgery charges?", "Surgeon"),
    (r"\bot\b(?: charges?)?|operation theatre(?: charges?)?", "OT"),
    (r"ana?esthe(?:sia|tist)(?: charges?)?", "Anaesthesia"),
    (r"medicines?|pharmacy|consumables", "Medicines & consumables"),
    (r"investigations?|tests?|lab", "Investigations"),
    (r"nursing", "Nursing"),
]


_BED_DIGITS = r"(\d{2,4}(?!\d)|\d(?:[\s\-]\d){1,3}(?![\s\-]?\d))"  # "204" or digits read out one by one: "2 0 4"


def extract_bed(text: str) -> str | None:
    """Bed number after "bed", "beds", "bed no.", "बेड"/"बैड" (speech recognition produces all of these)."""
    t = words_to_digits(text)
    # "bad"/"bet"/"bedd" are common mishearings of "bed"; only accepted right before a number.
    m = re.search(r"(?:\bbeds?\b|\bbed(?=\d)|\b(?:bad|bet|bedd)(?=\s*(?:no\.?|number)?\s*\d)|बेड|बैड)\s*(?:no\.?|number|num|#|नंबर)?\s*[:\-]?\s*" + _BED_DIGITS, t, re.I)
    return re.sub(r"\D", "", m.group(1)) if m else None


def bare_number(text: str) -> str | None:
    """A short reply that is just a number ("204", "two zero four", "दो सौ चार", "it's 204"), for answering "which bed?"."""
    t = words_to_digits(text).strip()
    if len(t.split()) > 6:
        return None
    m = re.fullmatch(r"[^\d]{0,20}?" + _BED_DIGITS + r"[^\d]{0,20}", t)
    return re.sub(r"\D", "", m.group(1)) if m else None


def extract_policy_number(text: str) -> Stated | None:
    m = re.search(
        r"policy\s*(?:number|no\.?|num|#)?\s*(?:is\s*|hai\s*|:\s*)?((?:[a-z]{1,5}[\s\-/]*)+(?:\d[\d\s\-/]*\d|\d))",
        text,
        re.I,
    )
    if not m:
        return None
    raw = m.group(1).strip()
    groups = [g for g in re.split(r"[\s\-/]+", raw) if g]
    merged: list[str] = []
    run = ""
    for g in groups + [""]:
        if len(g) == 1 and g.isalpha():
            run += g  # spelled-out letters: "s u r h l t"
            continue
        if run:
            merged.extend(run[i: i + 3] for i in range(0, len(run), 3)) if len(run) > 4 else merged.append(run)
            run = ""
        if g:
            merged.append(g)
    # "2026004512" spoken as one run after the letters: split a leading year from the member number.
    merged = [p for g in merged for p in ((g[:4], g[4:]) if len(g) >= 9 and g.isdigit() and g[:2] in ("19", "20") else (g,))]
    value = "-".join(merged).upper()
    return Stated("policy_number", value, raw)


def extract_coordinator_fields(text: str) -> tuple[list[Stated], str | None]:
    """Values a coordinator states in one utterance. Returns (values, icd10_suggestion)."""
    from ..requirements import match_insurer

    out: list[Stated] = []
    icd: str | None = None
    digits = words_to_digits(text)

    pol = extract_policy_number(text)
    if pol:
        out.append(pol)
    fmt = match_insurer(text)
    if fmt:
        alias = next(a for a in sorted(fmt.aliases, key=len, reverse=True) if a in text.lower())
        start = text.lower().find(alias)
        out.append(Stated("insurer_name", fmt.name, text[start: start + len(alias)]))

    dx = extract_diagnosis(text)
    if dx and not re.search(r"\bnot\b[^.,]*" + re.escape(dx[0].snippet), text, re.I):
        out.append(dx[0])
        icd = dx[1]

    m = re.search(r"(?:recommended|advised|planned|suggested|bola|kaha)\s+(?:an?\s+)?(surgery|operation|laparoscopic \w+|\w+ectomy)", text, re.I) or re.search(
        r"(surgery|operation)\s+(?:recommended|advised|planned|karni hai|hogi)", text, re.I
    )
    if m:
        out.append(Stated("proposed_treatment", "Surgery advised by treating doctor (as reported by coordinator)", _snip(text, m)))

    m = re.search(r"(?:stay|admission|admitted|hospitali[sz]ation|rukna|rahenge|in hospital)\D{0,25}?(\d+)\s*(?:days?|din|nights?)", digits, re.I) or re.search(
        r"(\d+)\s*(?:days?|din|nights?)\s*(?:of\s+)?(?:stay|admission|in hospital|ka stay|rukna)", digits, re.I
    )
    if m:
        out.append(Stated("expected_length_of_stay_days", m.group(1), _orig_clause(text, digits, m.start(1))))

    m = re.search(
        r"(?:estimate[ds]?|estimated cost|total cost|cost|amount|kharcha|kharch|budget|package|total)\D{0,25}?((?:₹|rs\.?|inr)?\s*\d[\d,\.]*\s*(?:rupees?)?)",
        digits,
        re.I,
    )
    if m:
        amount = parse_amount(m.group(1))
        if amount and amount >= 1000:
            out.append(Stated("estimated_cost_total", str(amount), _orig_clause(text, digits, m.start(1))))

    items: list[str] = []
    item_spans: list[str] = []
    for pattern, label in _COST_ITEMS:
        im = re.search(rf"\b(?:{pattern})\b\s*(?:is|of|:|-|=)?\s*(?:₹|rs\.?)?\s*(\d[\d,]*)", digits, re.I)
        if im:
            amount = int(im.group(1).replace(",", ""))
            if amount >= 100:
                items.append(f"{label}: {format_inr(amount)}")
                clause = _orig_clause(text, digits, im.start(1))
                if clause not in item_spans:
                    item_spans.append(clause)
    if len(items) >= 2:
        out.append(Stated("estimated_cost_breakdown", "; ".join(items), "; ".join(item_spans)))

    for pattern, value in _ROOMS:
        rm = re.search(rf"(?:room|ward|category)?\s*\b({pattern})\b\s*(?:room|ward|category)?", text, re.I)
        if rm and re.search(r"room|ward|category|icu|day ?care|sharing", text, re.I):
            out.append(Stated("room_category", value, _snip(text, rm, 1)))
            break

    am = re.search(r"\b(\d{1,3})\s*(?:years?|yrs?|saal|sal)\b(?:\s*old)?", digits, re.I)
    if am and 0 < int(am.group(1)) < 120 and not re.search(r"history|since|for \d+ years", digits[max(0, am.start() - 15): am.start()], re.I):
        out.append(Stated("age", am.group(1), _orig_clause(text, digits, am.start(1))))
    gm = re.search(r"\b(male|female|man|woman|purush|mahila)\b", text, re.I)
    if gm:
        out.append(Stated("gender", "Female" if gm.group(1).lower() in ("female", "woman", "mahila") else "Male", gm.group(1)))

    nm = re.search(r"(?:patient(?:'s)? name is|patient is|patient name|naam)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})", text)
    if nm:
        out.append(Stated("patient_name", nm.group(1), nm.group(1)))
    dm = re.search(r"(?:treating doctor|consultant|surgeon|under)\s+(?:is\s+)?(dr\.?\s+[a-z]+(?:\s+[a-z]+)?)", text, re.I)
    if dm:
        name = re.sub(r"^dr\.?\s*", "Dr. ", dm.group(1), flags=re.I).title().replace("Dr. ", "Dr. ")
        out.append(Stated("treating_doctor", name, dm.group(1)))

    if re.search(r"pain|symptom|complain|dard|takleef", text, re.I):
        dur = extract_duration(text)
        if dur:
            out.append(dur)
    return out, icd


_CLAUSE_DELIM = re.compile(r"[,;]\s+|\.\s+|[;!?]|\.$")


def _clause_bounds(text: str) -> list[tuple[int, int]]:
    bounds, pos = [], 0
    for m in _CLAUSE_DELIM.finditer(text):
        bounds.append((pos, m.start()))
        pos = m.end()
    bounds.append((pos, len(text)))
    return bounds


def _orig_clause(text: str, digits: str, pos: int) -> str:
    """Original-words clause matching the clause at `pos` in the digit-normalized text."""
    d_bounds, o_bounds = _clause_bounds(digits), _clause_bounds(text)
    idx = next((i for i, (a, b) in enumerate(d_bounds) if a <= pos <= b), 0)
    if len(d_bounds) == len(o_bounds) and idx < len(o_bounds):
        a, b = o_bounds[idx]
        return text[a:b].strip()
    return text.strip()


def ground(snippet: str, source: str, threshold: float = 0.85) -> bool:
    """True when the snippet really appears in the source (normalized substring, else fuzzy window match)."""
    from difflib import SequenceMatcher

    s, src = normalize(snippet), normalize(source)
    if not s:
        return False
    if s in src:
        return True
    n = len(s)
    if n > len(src) + 5:
        return False
    step = max(1, n // 10)
    best = 0.0
    for i in range(0, max(1, len(src) - n + 1), step):
        best = max(best, SequenceMatcher(None, s, src[i: i + n]).ratio())
        if best >= threshold:
            return True
    return False

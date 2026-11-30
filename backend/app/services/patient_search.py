"""Find admitted patients by whatever the coordinator remembers about them: "the one with the cancer", "Mehta's hernia patient", "the old lady in 2nd floor".

The LLM resolves descriptions against the roster it is given; this module builds that roster, checks the model's picks, and is the keyless fallback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Admission, Case
from ..seed.patients import BY_BED

ACTIVE = ("draft", "missing_information", "awaiting_doctor", "ready_for_review", "query_raised", "query_response_ready")


@dataclass
class Entry:
    bed: str
    name: str
    age: int
    gender: str
    diagnosis: str
    ward: str
    doctor: str
    complaints: str
    history: str
    case_id: int | None
    case_status: str | None

    def line(self) -> str:
        case = f"case open ({self.case_status})" if self.case_id and self.case_status in ACTIVE else ("case approved" if self.case_id else "no case yet")
        return f"bed {self.bed}: {self.name}, {self.age} {self.gender[0]}, {self.diagnosis or 'diagnosis not recorded'}, {self.ward} ward, {self.doctor or 'doctor not recorded'}; {case}"

    def spoken(self) -> str:
        dx = (self.diagnosis or "no diagnosis recorded").replace(" (provisional)", "")
        return f"bed {self.bed}, {self.name}, {self.age}, {dx[0].lower() + dx[1:] if dx[:2] != dx[:2].upper() else dx}"


def roster(db: Session) -> list[Entry]:
    """Every admitted patient with what the hospital system and any open case know about them."""
    out = []
    for adm in db.scalars(select(Admission).where(Admission.active.is_(True)).order_by(Admission.bed_number)).all():
        his = BY_BED.get(adm.bed_number)
        case = db.scalars(select(Case).where(Case.bed_number == adm.bed_number).order_by(Case.id.desc())).first()
        dx_field = case.field("provisional_diagnosis") if case else None
        doc_field = case.field("treating_doctor") if case else None
        out.append(
            Entry(
                bed=adm.bed_number,
                name=adm.patient_name,
                age=adm.age,
                gender=adm.gender,
                diagnosis=(dx_field.value if dx_field and dx_field.value else (his.diagnosis if his else "")),
                ward=his.ward if his else "",
                doctor=((doc_field.value if doc_field and doc_field.value else (his.doctor if his else "")) or "").split(",")[0],
                complaints=his.complaints if his else "",
                history=his.history if his else "",
                case_id=case.id if case else None,
                case_status=case.status if case else None,
            )
        )
    return out


# Lay words and Hinglish the coordinator may use -> words that appear in diagnoses, wards and complaints.
_SYNONYMS: dict[str, list[str]] = {
    "cancer": ["carcinoma", "malignan", "oncology", "tumou?r", "cancer"],
    "tumour": ["carcinoma", "tumou?r", "cyst", "fibroid", "oncology"],
    "tumor": ["carcinoma", "tumou?r", "cyst", "fibroid", "oncology"],
    "stone": ["calcul", "stone"],
    "pathri": ["calcul", "stone"],
    "kidney": ["kidney", "renal", "ureter", "urology", "kub"],
    "heart": ["coronary", "cardiac", "cabg", "heart"],
    "dil": ["coronary", "cardiac", "cabg", "heart"],
    "cardiac": ["coronary", "cardiac", "cabg"],
    "bypass": ["cabg", "coronary"],
    "eye": ["cataract", "ophthalm", "eye"],
    "aankh": ["cataract", "ophthalm", "eye"],
    "bone": ["fracture", "orthopaed", "femur", "acl"],
    "haddi": ["fracture", "orthopaed", "femur"],
    "broken": ["fracture"],
    "hip": ["hip", "femur"],
    "knee": ["knee", "acl"],
    "ghutna": ["knee", "acl"],
    "sports": ["acl", "football"],
    "breast": ["breast"],
    "stomach": ["stomach", "gastr"],
    "pet": ["abdom", "stomach", "append", "gastr"],
    "gallbladder": ["cholecyst", "gall"],
    "gall": ["cholecyst", "gall"],
    "appendix": ["append"],
    "hernia": ["hernia"],
    "uterus": ["uter", "fibroid", "myomectomy"],
    "womb": ["uter", "fibroid"],
    "ovary": ["ovar"],
    "gynae": ["gynaec", "obg", "ovar", "uter"],
    "diabetic": ["diabet"],
    "sugar": ["diabet"],
    "bp": ["hypertension"],
    "fall": ["fall", "fracture"],
}
_FEMALE = re.compile(r"\b(?:lady|ladies|woman|female|aunty|auntie|mrs|madam|mahila|aurat|she|her|girl|ladki)\b|महिला|औरत", re.I)
_MALE = re.compile(r"\b(?:man|gentleman|male|uncle|mr|aadmi|he|him|his|boy|ladka)\b|आदमी", re.I)
_OLD = re.compile(r"\b(?:old|elderly|senior|aged|buzurg|budhi|budha|dadi|nani|dada|nana)\b|बुज़ुर्ग", re.I)
_YOUNG = re.compile(r"\b(?:young|youngest|boy|girl|kid|teen|ladka|ladki)\b", re.I)
_STOP = set(
    "the a an one with who has have having had patient patients case cases for of in on at is was that this which wala wali vala vali waala waali "
    "ka ki ke se mein me hai the and or bed find show open select get me my our please choose pick about status what whats ready create new cashless "
    "lady ladies woman man gentleman old young elderly guy person mr mrs dr doctor sir madam ji wale she her he him his girl boy".split()
)


def _haystack(e: Entry) -> str:
    return " ".join([e.name, e.diagnosis, e.ward, e.doctor, e.complaints, e.history]).lower()


def _patterns(word: str) -> list[str]:
    return _SYNONYMS.get(word, [re.escape(word)])


def _hits(e: Entry, word: str) -> bool:
    hay = _haystack(e)
    return any(re.search(rf"\b{p}", hay) for p in _patterns(word))


def search(entries: list[Entry], query: str) -> list[Entry]:
    """Patients matching every meaningful word of the description (words that match nobody are ignored as filler)."""
    q = query.lower()
    pool = entries
    female, male = bool(_FEMALE.search(q)), bool(_MALE.search(q))
    if female and not male:
        pool = [e for e in pool if e.gender.lower().startswith("f")]
    elif male and not female:
        pool = [e for e in pool if e.gender.lower().startswith("m")]
    if _OLD.search(q):
        pool = [e for e in pool if e.age >= 60]
    elif _YOUNG.search(q):
        pool = [e for e in pool if e.age < 35]
    words = [w for w in re.findall(r"[a-z]+", q) if (len(w) >= 4 or w in _SYNONYMS) and w not in _STOP]
    meaningful = [w for w in words if any(_hits(e, w) for e in entries)]
    if not meaningful:
        return pool if pool is not entries else []
    return [e for e in pool if all(_hits(e, w) for w in meaningful)]


_ORDINALS = [
    (re.compile(r"\b(?:first|1st|pehl[aie]|pahl[aie]|पहल[ाीे])\b", re.I), 0),
    (re.compile(r"\b(?:second|2nd|dusr[aie]|doosr[aie]|दूसर[ाीे])\b", re.I), 1),
    (re.compile(r"\b(?:third|3rd|teesr[aie]|tisr[aie]|तीसर[ाीे])\b", re.I), 2),
    (re.compile(r"\b(?:fourth|4th)\b", re.I), 3),
    (re.compile(r"\b(?:last|aakhri|akhri|आख़िरी)\b", re.I), -1),
]


def choose(text: str, candidates: list[Entry]) -> Entry | None:
    """Which of the listed patients the coordinator picked: by order, bed, name, or a detail only one of them has."""
    from .nlu import bare_number, extract_bed

    bed = extract_bed(text) or bare_number(text)
    if bed:
        hit = [e for e in candidates if e.bed == bed]
        if hit:
            return hit[0]
        if bed.isdigit() and 1 <= int(bed) <= len(candidates):
            return candidates[int(bed) - 1]
    for pattern, idx in _ORDINALS:
        if pattern.search(text):
            return candidates[idx] if -len(candidates) <= idx < len(candidates) else None
    words = set(re.findall(r"[a-z]+", text.lower()))
    by_name = [e for e in candidates if words & {t.lower() for t in e.name.split()}]
    if len(by_name) == 1:
        return by_name[0]
    narrowed = search(candidates, text)
    return narrowed[0] if len(narrowed) == 1 else None

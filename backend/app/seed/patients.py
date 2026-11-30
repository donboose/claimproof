"""Synthetic admitted patients and their hospital records (mock HIS). All names, numbers and documents are fictional.

Records are rendered in the same layout as the bed-204 sample documents, so the keyless rule-based extractor reads them too.
"""

from __future__ import annotations

from dataclasses import dataclass, field

HOSPITAL = "SHANTI SURGICAL & MULTISPECIALITY HOSPITAL"


@dataclass(frozen=True)
class Report:
    title: str  # e.g. "CT ABDOMEN (CONTRAST) REPORT"; the extractor uses it for "investigations done"
    department: str
    findings: str
    impression: str
    reporter: str


@dataclass(frozen=True)
class Patient:
    bed: str
    name: str
    age: int
    gender: str
    ip_number: str
    days_ago: int
    ward: str
    diagnosis: str  # admitting diagnosis on the admission register
    doctor: str  # with qualification, as on the clinical note
    insurer: str | None = None  # "suraksha" | "acme"; None = no records in the mock HIS
    policy_number: str = ""
    member_id: str = ""
    complaints: str = ""
    examination: str = ""
    impression: str = ""
    advised: str = ""
    plan: str = ""
    history: str = ""
    report: Report | None = None
    cbc: tuple[str, str, str, str] = ("13.2", "8,400", "64", "2.4")  # Hb g/dL, WBC /cumm, neutrophils %, platelets lakh
    held_back: tuple[str, ...] = field(default_factory=tuple)  # records not in the system yet (arrive "later")


PATIENTS: list[Patient] = [
    # Bed 204 is the scripted demo patient; its records are the hand-written files in this folder.
    Patient("204", "Ramesh Kumar", 34, "Male", "SSH/IP/2026/1187", 0, "Surgical-2", "Acute appendicitis", "Dr. Anil Mehta, MS (Gen Surgery)", insurer="suraksha"),
    Patient(
        "112", "Sunita Devi", 52, "Female", "SSH/IP/2026/1162", 1, "Surgical-1", "Acute calculous cholecystitis", "Dr. Kavita Rao, MS (Gen Surgery)",
        insurer="acme", policy_number="ACM-TPA-88213-02", member_id="ACM-M-40981-02",
        complaints="pain right upper abdomen radiating to right shoulder, fever, vomiting",
        examination="febrile, temp 101F, PR 104/min, BP 130/84 mmHg. Tenderness right hypochondrium, Murphy's sign positive.",
        impression="Acute calculous cholecystitis", advised="USG abdomen, CBC, LFT", plan="Lap cholecystectomy under GA. IV antibiotics, analgesics.",
        report=Report("ULTRASOUND ABDOMEN REPORT", "DEPARTMENT OF RADIOLOGY", "Distended gall bladder with multiple calculi, largest 14 mm, wall thickening 5 mm, pericholecystic fluid.", "Acute calculous cholecystitis.", "Dr. S. Kulkarni, MD (Radiodiagnosis)"),
        cbc=("12.1", "13,900 (H)", "80 (H)", "2.9"),
    ),
    Patient("307", "Mohammed Irfan", 41, "Male", "SSH/IP/2026/1170", 1, "Surgical-3", "Right inguinal hernia (reducible)", "Dr. Anil Mehta, MS (Gen Surgery)"),
    Patient("118", "Lakshmi Iyer", 63, "Female", "SSH/IP/2026/1141", 3, "Ophthalmology", "Senile mature cataract, left eye", "Dr. Meera Pillai, MS (Ophthalmology)"),
    Patient(
        "210", "Priya Nair", 28, "Female", "SSH/IP/2026/1190", 0, "Gynaecology", "Right ovarian cyst", "Dr. Sunanda Patil, MS (OBG)",
        insurer="suraksha", policy_number="SUR-HLT-2026-007731", member_id="SUR-M-88102-03",
        complaints="pain lower abdomen right side, heaviness, irregular cycles",
        examination="vitals stable. P/A soft, tender mass felt in right iliac region. P/V: right adnexal mass ~6 cm.",
        impression="Right ovarian cyst (? dermoid)", advised="USG pelvis, CBC, CA-125", plan="Laparoscopic right ovarian cystectomy under GA.",
        report=Report("ULTRASOUND PELVIS REPORT", "DEPARTMENT OF RADIOLOGY", "Well-defined 6.1 x 5.4 cm cystic lesion in right ovary with echogenic component; no free fluid.", "Right ovarian cyst, likely dermoid.", "Dr. S. Kulkarni, MD (Radiodiagnosis)"),
    ),
    Patient(
        "305", "Meena Shah", 58, "Female", "SSH/IP/2026/1193", 0, "Oncology", "Carcinoma left breast", "Dr. Neha Kapoor, MCh (Surgical Oncology)",
        insurer="acme", policy_number="ACM-TPA-90417-01", member_id="ACM-M-51230-01",
        complaints="painless lump left breast, noticed 2 months back",
        examination="vitals stable. 3 x 3 cm hard lump upper outer quadrant left breast, mobile; 1 palpable left axillary node.",
        impression="Carcinoma left breast (cT2N1M0)", advised="Core biopsy, mammography, CBC, CT chest", plan="Left modified radical mastectomy under GA.",
        history="k/c/o hypothyroidism, on thyroxine 50 mcg",
        report=Report("HISTOPATHOLOGY REPORT (CORE BIOPSY, LEFT BREAST)", "DEPARTMENT OF PATHOLOGY", "Invasive ductal carcinoma, grade 2. ER positive, PR positive, HER2 negative.", "Invasive ductal carcinoma, left breast.", "Dr. R. Joshi, MD (Pathology)"),
    ),
    Patient(
        "404", "Suresh Iyer", 60, "Male", "SSH/IP/2026/1194", 0, "Oncology", "Carcinoma stomach", "Dr. Neha Kapoor, MCh (Surgical Oncology)",
        insurer="suraksha", policy_number="SUR-HLT-2026-009204", member_id="SUR-M-90213-01",
        complaints="loss of appetite, weight loss 6 kg, upper abdominal discomfort, 2 episodes of vomiting",
        examination="pallor present, vitals stable. P/A soft, vague epigastric fullness.",
        impression="Carcinoma stomach (antrum)", advised="UGI endoscopy with biopsy, CT abdomen, CBC", plan="D2 subtotal gastrectomy under GA.",
        history="k/c/o type 2 diabetes mellitus, on metformin",
        report=Report("CT ABDOMEN (CONTRAST) REPORT", "DEPARTMENT OF RADIOLOGY", "Circumferential wall thickening of gastric antrum, 18 mm, with enlarged perigastric nodes. No liver lesions.", "Features suggestive of carcinoma stomach (antrum).", "Dr. S. Kulkarni, MD (Radiodiagnosis)"),
        cbc=("9.8 (L)", "7,900", "61", "3.1"),
    ),
    Patient(
        "402", "Arjun Reddy", 45, "Male", "SSH/IP/2026/1195", 0, "Urology", "Left ureteric calculus", "Dr. Sameer Joshi, MCh (Urology)",
        insurer="suraksha", policy_number="SUR-HLT-2026-010458", member_id="SUR-M-91844-01",
        complaints="colicky pain left flank radiating to groin, burning micturition, vomiting",
        examination="vitals stable. Left renal angle tenderness.",
        impression="Left lower ureteric calculus with hydroureteronephrosis", advised="USG KUB, urine routine, CBC, serum creatinine",
        plan="Left ureteroscopic lithotripsy with DJ stenting under spinal anaesthesia.",
        report=Report("ULTRASOUND KUB REPORT", "DEPARTMENT OF RADIOLOGY", "8 mm calculus in left lower ureter with moderate left hydroureteronephrosis. Right kidney normal.", "Left lower ureteric calculus with moderate hydroureteronephrosis.", "Dr. S. Kulkarni, MD (Radiodiagnosis)"),
    ),
    Patient(
        "115", "Fatima Begum", 67, "Female", "SSH/IP/2026/1196", 0, "Orthopaedics", "Fracture neck of right femur", "Dr. Prakash Rane, MS (Orthopaedics)",
        insurer="suraksha", policy_number="SUR-HLT-2026-011920", member_id="SUR-M-93355-02",
        complaints="fall at home, pain right hip, unable to bear weight",
        examination="vitals stable. Right lower limb shortened and externally rotated, tenderness right hip.",
        impression="Displaced fracture neck of right femur", advised="X-ray pelvis with both hips, CBC, ECG", plan="Right hip hemiarthroplasty under spinal anaesthesia.",
        history="k/c/o hypertension, on amlodipine 5 mg",
        report=Report("X-RAY PELVIS WITH BOTH HIPS REPORT", "DEPARTMENT OF RADIOLOGY", "Displaced subcapital fracture of neck of right femur (Garden IV). Left hip normal.", "Displaced fracture neck of right femur.", "Dr. S. Kulkarni, MD (Radiodiagnosis)"),
        cbc=("11.4 (L)", "9,100", "70", "2.2"),
    ),
    Patient(
        "221", "Vikram Singh", 52, "Male", "SSH/IP/2026/1197", 0, "Cardiac", "Triple vessel coronary artery disease", "Dr. Farhan Siddiqui, MCh (CTVS)",
        insurer="acme", policy_number="ACM-TPA-91562-01", member_id="ACM-M-52611-01",
        complaints="chest pain on exertion, breathlessness on climbing stairs",
        examination="PR 82/min, BP 138/86 mmHg. Heart sounds normal, no murmur. Chest clear.",
        impression="Triple vessel coronary artery disease", advised="Coronary angiography, 2D echo, CBC", plan="CABG (off-pump, 3 grafts) under GA.",
        history="k/c/o hypertension and dyslipidaemia",
        report=Report("CORONARY ANGIOGRAPHY REPORT", "DEPARTMENT OF CARDIOLOGY", "LAD 90% proximal stenosis, LCx 80% stenosis, RCA 85% stenosis. LVEF 45%.", "Triple vessel coronary artery disease.", "Dr. A. Deshpande, DM (Cardiology)"),
    ),
    Patient(
        "309", "Anjali Deshmukh", 31, "Female", "SSH/IP/2026/1198", 0, "Gynaecology", "Multiple uterine fibroids", "Dr. Sunanda Patil, MS (OBG)",
        insurer="suraksha", policy_number="SUR-HLT-2026-012377", member_id="SUR-M-94021-01",
        complaints="heavy menstrual bleeding, lower abdominal heaviness",
        examination="pallor present, vitals stable. P/A: uterus enlarged to 16 weeks size, firm.",
        impression="Multiple intramural uterine fibroids with anaemia", advised="USG pelvis, CBC", plan="Laparoscopic myomectomy under GA.",
        report=Report("ULTRASOUND PELVIS REPORT", "DEPARTMENT OF RADIOLOGY", "Bulky uterus with three intramural fibroids, largest 6.2 cm in fundus. Ovaries normal.", "Multiple intramural uterine fibroids.", "Dr. S. Kulkarni, MD (Radiodiagnosis)"),
        cbc=("8.9 (L)", "7,200", "58", "2.7"),
    ),
    Patient(
        "410", "Ravi Patel", 19, "Male", "SSH/IP/2026/1199", 0, "Orthopaedics", "Complete ACL tear, right knee", "Dr. Prakash Rane, MS (Orthopaedics)",
        insurer="acme", policy_number="ACM-TPA-92088-03", member_id="ACM-M-53017-03",
        complaints="twisting injury right knee while playing football, swelling, knee giving way",
        examination="vitals stable. Right knee effusion, anterior drawer and Lachman test positive.",
        impression="Complete ACL tear, right knee", advised="MRI right knee, CBC", plan="Arthroscopic ACL reconstruction (hamstring graft) under spinal anaesthesia.",
        report=Report("MRI RIGHT KNEE REPORT", "DEPARTMENT OF RADIOLOGY", "Complete tear of anterior cruciate ligament with bone bruise of lateral femoral condyle. Menisci intact.", "Complete ACL tear, right knee.", "Dr. S. Kulkarni, MD (Radiodiagnosis)"),
    ),
    Patient(
        "212", "Geeta Kulkarni", 71, "Female", "SSH/IP/2026/1200", 0, "Ophthalmology", "Senile cataract, right eye", "Dr. Meera Pillai, MS (Ophthalmology)",
        insurer="suraksha", policy_number="SUR-HLT-2026-013640", member_id="SUR-M-95110-02",
        complaints="gradual painless diminution of vision right eye",
        examination="visual acuity right eye 6/60, left eye 6/12. Nuclear cataract right eye.",
        impression="Senile cataract, right eye", advised="A-scan biometry, CBC, blood sugar", plan="Right eye phacoemulsification with foldable IOL under local anaesthesia.",
        history="k/c/o type 2 diabetes mellitus",
        report=Report("A-SCAN BIOMETRY REPORT", "DEPARTMENT OF OPHTHALMOLOGY", "Nuclear sclerosis grade 3, right eye. Axial length 23.1 mm, IOL power +21.5 D.", "Senile cataract, right eye.", "Dr. Meera Pillai, MS (Ophthalmology)"),
    ),
]

BY_BED = {p.bed: p for p in PATIENTS}


def _header(dept: str, title: str, date: str) -> list[str]:
    return [f"{HOSPITAL} - {dept}  (fictional - demo data)", f"{title}                  Date: {date}"]


def render_records(p: Patient, date: str) -> dict[str, tuple[str, str]]:
    """Record key -> (filename, text) for a generated patient."""
    if not p.insurer or p.bed == "204":
        return {}
    sex = p.gender[0]
    tag = f"bed{p.bed}"
    out: dict[str, tuple[str, str]] = {}
    note = [
        f"{HOSPITAL}, PUNE  (fictional - demo data)",
        f"IPD CLINICAL NOTE                                   Date: {date}",
        f"Bed: {p.bed}   Ward: {p.ward}   IP No: {p.ip_number}",
        f"Pt: {p.name}   {p.age}/{sex}",
        f"Treating: {p.doctor}",
        "",
        f"c/o {p.complaints}",
        f"O/E: {p.examination}",
    ]
    if p.history:
        note.append(f"History: {p.history}")
    note += [f"Imp: {p.impression}", f"Adv: {p.advised}", f"Plan: {p.plan}", "", f"Sd/- {p.doctor.split(',')[0]}"]
    out["clinical_note"] = (f"clinical_note_{tag}.txt", "\n".join(note) + "\n")
    if p.report:
        r = p.report
        lines = _header(r.department, r.title, date) + [
            f"Patient: {p.name}   Age/Sex: {p.age}/{sex}   Bed: {p.bed}   Ref: {p.doctor.split(',')[0]}",
            "",
            f"Findings: {r.findings}",
            f"Impression: {r.impression}",
            "",
            r.reporter,
        ]
        key = "usg_report" if "ULTRASOUND" in r.title else "investigation_report"
        out[key] = (f"{key}_{tag}.txt", "\n".join(lines) + "\n")
    hb, wbc, neut, plt = p.cbc
    cbc = _header("PATHOLOGY LAB", "COMPLETE BLOOD COUNT (CBC) REPORT", date) + [
        f"Patient: {p.name}   Age/Sex: {p.age}/{sex}   Bed: {p.bed}   Ref: {p.doctor.split(',')[0]}",
        "",
        f"Haemoglobin: {hb} g/dL",
        f"Total WBC count: {wbc} /cumm (4,000-11,000)",
        f"Neutrophils: {neut} % (40-75)",
        f"Platelet count: {plt} lakh /cumm (1.5-4.1)",
        "",
        "Verified by: Dr. R. Joshi, MD (Pathology)",
    ]
    out["cbc_report"] = (f"cbc_report_{tag}.txt", "\n".join(cbc) + "\n")
    if p.insurer == "suraksha":
        card = ["SURAKSHA INSURANCE (MOCK) - HEALTH E-CARD          (fictional - demo data)", f"Member name: {p.name}", f"Policy number: {p.policy_number}", f"Member ID: {p.member_id}", "Plan: Family Floater Silver   Valid till: 31/03/2027", "Cashless helpline: 1800-000-0000 (demo)"]
    else:
        card = ["ACME HEALTH TPA (MOCK) - TPA CARD                  (fictional - demo data)", f"Member name: {p.name}", f"Policy number: {p.policy_number}", f"Member ID: {p.member_id}", "Corporate group policy   Valid till: 31/12/2026", "TPA helpline: 1800-000-1111 (demo)"]
        last4 = p.ip_number[-4:]
        out["id_proof"] = (f"id_proof_{tag}.txt", f"AADHAAR (MASKED COPY)          (fictional - demo data)\nName: {p.name}\nYear of birth: {2026 - p.age}\nAadhaar: XXXX XXXX {last4}\n")
    out["policy_card"] = (f"policy_card_{tag}.txt", "\n".join(card) + "\n")
    return out

"""Professional codes by date of service: E/M and emergency levels from the documented elements of medical decision
making, and maternity care under CPT 2026 (global packages) against CPT 2027 (labor once per calendar date, delivery,
visits as E/M).

    mdm(note_text, setting)                 -> {problems, data, risk, level, ...} with the words behind each element
    level_code(level, family)               -> the CPT code for a level (99284 for moderate emergency care)
    labor_days(ev, shift_days=0)            -> calendar dates of labor with the 2027 code and why
    maternity_lines(ev, year, shift_days)   -> professional lines for the delivering group under that year's codes

The levels follow the CPT E/M guidelines' table of medical decision making (two of three elements decide), which CMS
adopts; the wording here is ours. CPT codes carry their real numbers and our own short labels. CPT © American Medical
Association. All rights reserved.
"""
from __future__ import annotations

import datetime as dt
import re

LEVELS = ["straightforward", "low", "moderate", "high"]
FAMILIES = {
    "emergency": {"straightforward": "99282", "low": "99283", "moderate": "99284", "high": "99285"},
    "office_new": {"straightforward": "99202", "low": "99203", "moderate": "99204", "high": "99205"},
    "office_established": {"straightforward": "99212", "low": "99213", "moderate": "99214", "high": "99215"},
    # Hospital inpatient or observation care: one code covers straightforward and low decision making.
    "hospital_initial": {"straightforward": "99221", "low": "99221", "moderate": "99222", "high": "99223"},
    "hospital_subsequent": {"straightforward": "99231", "low": "99231", "moderate": "99232", "high": "99233"},
}
HOSPITAL_FAMILIES = {"hospital_initial", "hospital_subsequent"}
DISCHARGE_CODES = {"99238": "30 minutes or less", "99239": "more than 30 minutes"}
CODE_FAMILY = {c: fam for fam, m in FAMILIES.items() for c in m.values()}
CODE_FAMILY.update({c: "discharge" for c in DISCHARGE_CODES})
CODE_LEVEL = {c: lvl for fam, m in FAMILIES.items() for lvl, c in m.items()}
WORDS = {"99281": "Emergency visit, minimal", "99282": "Emergency visit, straightforward", "99283": "Emergency visit, low",
         "99284": "Emergency visit, moderate", "99285": "Emergency visit, high",
         "99291": "Critical care, first 30 to 74 minutes", "99292": "Critical care, each further 30 minutes",
         "99202": "New office visit, straightforward", "99203": "New office visit, low",
         "99204": "New office visit, moderate", "99205": "New office visit, high",
         "99212": "Office visit, straightforward", "99213": "Office visit, low", "99214": "Office visit, moderate",
         "99215": "Office visit, high", "99221": "First hospital day, low", "99222": "First hospital day, moderate",
         "99223": "First hospital day, high", "99231": "Later hospital day, low", "99232": "Later hospital day, moderate",
         "99233": "Later hospital day, high", "99238": "Discharge day, up to 30 minutes",
         "99239": "Discharge day, over 30 minutes", "99460": "Newborn first day, hospital", "99462": "Newborn later day",
         "29881": "Knee arthroscopy, partial meniscectomy", "29877": "Knee arthroscopy, chondroplasty",
         "29870": "Knee arthroscopy, diagnostic", "59510": "Cesarean, global package", "59502": "Primary cesarean delivery",
         "59515": "Cesarean with postpartum care", "59426": "Prenatal care, 7 or more visits",
         "59080": "Labor day, first, straightforward", "59081": "Labor day, first, complex",
         "59082": "Labor day, later, straightforward", "59083": "Labor day, later, complex", "G2211": "Visit complexity add-on",
         "01967": "Anesthesia, labor epidural", "01968": "Anesthesia, cesarean after labor epidural",
         "01382": "Anesthesia, knee arthroscopy", "01400": "Anesthesia, knee joint surgery",
         "0500F": "First prenatal visit (quality code)", "0503F": "Postpartum visit (quality code)",
         "85025": "Blood count with differential", "80048": "Basic metabolic panel", "83605": "Lactate",
         "84484": "Troponin", "83880": "BNP", "87040": "Blood culture", "71046": "Chest x-ray, 2 views",
         "96365": "IV infusion, first hour", "96367": "IV infusion, another drug after the first",
         "J0696": "Ceftriaxone, per 250 mg", "J0456": "Azithromycin, per 500 mg", "G0378": "Observation, per hour"}
CPT_NOTICE = "CPT © American Medical Association. All rights reserved."

TESTS = [("cbc", r"\bCBC\b|complete blood count|\bWBC\b"), ("bmp", r"\bBMP\b|basic metabolic|\bCMP\b|creatinine"),
         ("lactate", r"\blactate\b"), ("troponin", r"\btroponin\b"), ("bnp", r"\bBNP\b"),
         ("blood_cultures", r"blood cultures?"), ("chest_xray", r"chest x-?ray|\bCXR\b"), ("ua", r"urinalysis|\bUA\b"),
         ("a1c", r"\bA1c\b|hemoglobin a1c"), ("ct", r"\bCT\b"), ("echo", r"echocardiogram|\becho\b"),
         ("ultrasound", r"ultrasound"), ("ecg", r"\bECG\b|\bEKG\b"), ("inr", r"\bINR\b|PT/INR"),
         ("culture_sputum", r"sputum culture"), ("uacr", r"albumin[- ]creatinine|\bUACR\b"), ("potassium", r"\bpotassium\b"),
         ("egfr", r"\beGFR\b")]
THREAT = r"septic shock|\bsepsis\b|respiratory failure|life[- ]threatening|threat to life|\bSTEMI\b|" \
         r"(?<!prior )(?<!history of )(?<!old )(?<!previous )\bstroke\b(?! in (?:19|20)\d\d)|" \
         r"organ dysfunction|critical(?:ly)? ill"
SYSTEMIC = r"\bfever\b|febrile|hypox|tachycard|rigors|systemic"
THREAT_FUNCTION = r"\bexertional hypoxemia\b|\bhypox(?:emia|ia)\b[^.\n]{0,60}\b(?:oxygen|O2|nasal cannula)\b|" \
                  r"\b(?:supplemental )?oxygen at \d+ ?L\b|\bSpO2 (?:[78]\d)%|\bhypotension\b"
# The words that show the threat, most telling first: a measured desaturation, then the clinician's own term
THREAT_EVIDENCE = (r"[^.\n]*\b(?:dropped|fell|decreased|desaturated) to [78]\d ?%[^.\n]*", r"\bexertional hypoxemia\b",
                   THREAT_FUNCTION)
# An acute complicated injury (CPT E/M: an injury whose treatment needs evaluation of body systems beyond the injured
# part or several treatment options, e.g. a tear with mechanical symptoms despite therapy)
INJURY = r"\b(?:tear|fracture|dislocation|sprain|injury)\b[^\n]{0,200}\b(?:mechanical symptoms|despite (?:physical )?" \
         r"therapy|catching|locking|gave way|instability)"
ELECTIVE_SURGERY = r"\b(?:plan|chose|scheduled|decision (?:for|about|regarding))\b[^.\n]{0,80}\b(?:arthroscopy|surgery|" \
                   r"meniscectomy|arthroplasty|repair|resection|ectomy)\b"
PROGRESSION = r"above (?:the )?goal|not at goal|uncontrolled|worsening|exacerbation|progress(?:ion|ing)|poorly controlled"
HOSPITALIZATION = r"\badmit\b|\badmission\b|\bobservation\b|\bhospitali[sz]|inpatient"
RX_MGMT = r"\b(?:continue|start|started|increase|decrease|reduce|hold|stop|refill|change)\b[^.\n]{0,60}" \
          r"\b(?:mg|daily|twice|tablet|lisinopril|metformin|insulin|amlodipine|losartan|chlorthalidone|empagliflozin|" \
          r"ceftriaxone|azithromycin|antibiotic)"


def _section(text: str, *names: str) -> str:
    for n in names:
        m = re.search(rf"(?:^|\n)\s*{n}\s*:?\s*\n(.*?)(?=\n\s*[A-Z][A-Z /&-]{{3,}}\s*:?\s*\n|\Z)", text, re.S)
        if m:
            return m.group(1)
    return ""


TEST_LABELS = {"cbc": "CBC", "bmp": "BMP", "lactate": "lactate", "troponin": "troponin", "bnp": "BNP",
               "blood_cultures": "blood cultures", "chest_xray": "chest X-ray", "ua": "urinalysis", "a1c": "A1c",
               "ct": "CT", "echo": "echocardiogram", "ultrasound": "ultrasound", "ecg": "ECG", "inr": "INR",
               "culture_sputum": "sputum culture", "uacr": "urine albumin-creatinine ratio", "potassium": "potassium",
               "egfr": "eGFR"}
# A panel is one unique test (CPT E/M guidelines: a unique test is defined by its CPT code): potassium, creatinine
# and the calculated eGFR inside a basic metabolic panel don't count again.
PANEL_PARTS = {"bmp": [("potassium", r"\bpotassium\b"), ("creatinine", r"\bcreatinine\b"), ("eGFR", r"\beGFR\b")]}
CHRONIC_NAMES = [("hypertension", r"hypertension"), ("type 2 diabetes", r"type 2 diabetes|diabetes"),
                 ("hyperlipidemia", r"hyperlipidemia"), ("chronic kidney disease", r"kidney disease"),
                 ("asthma", r"asthma"), ("COPD", r"COPD"), ("heart failure", r"heart failure"),
                 ("arthritis", r"arthritis")]
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def mdm(text: str, setting: str = "emergency", new_patient: bool = False, orders: list[dict] | None = None) -> dict:
    """The three elements of medical decision making read from a note (and the tests ordered at the visit), each with
    the words that set it."""
    assess = _section(text, "IMPRESSION", "ASSESSMENT AND PLAN", "ASSESSMENT", "ASSESSMENT/PLAN") or text
    course = _section(text, "ED COURSE AND MEDICAL DECISION MAKING", "MEDICAL DECISION MAKING", "RESULTS REVIEWED",
                      "DATA") + "\n" + assess
    # Problems
    items = [ln.strip() for ln in re.split(r"\n\s*\d+[.)]\s*|\n\s*\n", assess) if ln.strip()]
    chronic = [i for i in items if re.search(r"hypertension|diabetes|hyperlipidemia|kidney disease|asthma|COPD|"
                                              r"heart failure|arthritis", i, re.I)]
    if re.search(THREAT, assess, re.I) and not re.search(r"not septic|no sepsis", assess, re.I):
        problems, pb = "high", re.search(THREAT, assess, re.I).group(0)
    elif re.search(SYSTEMIC, assess, re.I) and re.search(r"acute|suspected|pneumonia|infection|bronchitis|cough", assess, re.I):
        problems, pb = "moderate", "one acute illness with systemic symptoms"
    elif re.search(INJURY, assess, re.I):
        problems, pb = "moderate", "one acute complicated injury"
    elif any(re.search(PROGRESSION, i, re.I) for i in chronic):
        problems, pb = "moderate", _chronic_basis(chronic) or "a chronic illness not at goal or progressing"
    elif len(chronic) >= 2:
        problems, pb = "moderate", _chronic_basis(chronic) or "two or more stable chronic illnesses"
    elif chronic or items:
        problems, pb = "low", "one stable chronic illness or one acute uncomplicated problem"
    else:
        problems, pb = "straightforward", "one self-limited problem"
    # Data: unique tests reviewed in the note or ordered at the visit, a panel counted once
    reviewed = {k for k, pat in TESTS if re.search(pat, course, re.I)}
    ordered = {k for o in orders or [] if o.get("kind") in ("lab", "imaging", "procedure")
               for k, pat in TESTS if re.search(pat, o.get("detail") or "", re.I)}
    parts_in = {}
    for panel, parts in PANEL_PARTS.items():
        if panel in reviewed | ordered:
            parts_in[panel] = [name for name, pat in parts if re.search(pat, course, re.I)]
            reviewed -= {"potassium", "egfr"}
            ordered -= {"potassium", "egfr"}
    found = sorted(reviewed | ordered)
    independent = bool(re.search(r"\bimages reviewed by me\b|\bmy own review of the images\b|"
                                 r"\b(?:I|my) (?:personally )?(?:reviewed|interpreted|read) the (?:images|film|tracing)|"
                                 r"independent(?:ly)? interpret", text, re.I))
    discussed = bool(re.search(r"\bdiscussed (?:with|the case with|management with) (?:the )?(?:hospitalist|Dr\.|"
                               r"cardiolog|nephrolog|surgeon|consult)", text, re.I))
    historian = bool(re.search(r"history (?:is )?(?:limited|obtained|mostly) .{0,40}(?:wife|husband|daughter|son|family)|"
                               r"from his wife|from her (?:husband|daughter)|independent historian|"
                               r"history from the patient and (?:his|her) (?:wife|husband|daughter|son)", text, re.I))
    cat1 = len(found) + (1 if historian else 0)
    cats = (1 if cat1 >= 3 else 0) + (1 if independent else 0) + (1 if discussed else 0)
    if cats >= 2:
        data = "high"
    elif cats == 1:
        data = "moderate"
    elif cat1 >= 2 or historian:
        data = "low"
    else:
        data = "straightforward"
    if setting == "emergency":
        db_ = (f"{len(found)} unique tests ordered or reviewed ({', '.join(TEST_LABELS.get(k, k) for k in found)})" +
               ("; history from an independent historian" if historian else "") +
               ("; independent interpretation documented" if independent else "; no independent interpretation documented") +
               ("; management discussed with another physician" if discussed else
                "; no discussion of management with another physician documented"))
    else:
        bits = []
        rev_only = [k for k in sorted(reviewed) if k not in ordered and k not in PANEL_PARTS]
        if rev_only:
            bits.append(_and([TEST_LABELS.get(k, k) for k in rev_only]) + " reviewed")
        for panel in sorted(parts_in):
            inside = parts_in[panel]
            bits.append(f"the {TEST_LABELS[panel]} reviewed once" +
                        (f", with its {_and(inside)} inside the one panel" if inside else ""))
        new_orders = [k for k in sorted(ordered) if k not in PANEL_PARTS]
        if new_orders:
            bits.append(_and([TEST_LABELS.get(k, k) for k in new_orders]) + " ordered")
        db_ = f"{len(found)} unique tests ({'; '.join(bits)})" if bits else "no tests reviewed or ordered"
        if historian:
            db_ += "; history from an independent historian"
        if independent:
            db_ += "; independent interpretation documented"
        if discussed:
            db_ += "; management discussed with another physician"
    # Risk
    if re.search(HOSPITALIZATION, text, re.I) and setting in ("emergency", "observation", "hospital_initial"):
        risk, rb = "high", "decision about hospitalization"
    elif re.search(r"emergency (?:major )?surgery|\bDNR\b|intensive monitoring for toxicity", text, re.I):
        risk, rb = "high", "high-risk management"
    elif re.search(ELECTIVE_SURGERY, assess, re.I):
        risk, rb = "moderate", "decision about elective major surgery"
    elif re.search(RX_MGMT, assess, re.I) or re.search(r"\bIV\b[^.\n]{0,40}(?:antibiotic|ceftriaxone)", text):
        risk, rb = "moderate", "prescription drug management"
    elif items:
        risk, rb = "low", "low-risk management"
    else:
        risk, rb = "straightforward", "minimal risk"
    ranks = sorted([LEVELS.index(problems), LEVELS.index(data), LEVELS.index(risk)], reverse=True)
    level = LEVELS[ranks[1]]  # the level two of the three elements reach
    # An acute illness that may pose a threat to bodily function (high) rather than one with systemic symptoms
    # (moderate): hypoxemia needing oxygen, hypotension. A coder's call, so it's kept as the alternative reading.
    alt = None
    if problems == "moderate" and re.search(THREAT_FUNCTION, text, re.I):
        r2 = sorted([LEVELS.index("high"), LEVELS.index(data), LEVELS.index(risk)], reverse=True)
        if LEVELS[r2[1]] != level:
            hit = next(m_ for p_ in THREAT_EVIDENCE if (m_ := re.search(p_, text, re.I)))
            basis = re.sub(r"\s+", " ", hit.group(0)).strip()
            o2 = re.search(r"\b(?:supplemental )?oxygen at \d+ ?L\b", text, re.I)
            if o2 and o2.group(0).lower() not in basis.lower():
                basis += f", and {o2.group(0)[:1].lower()}{o2.group(0)[1:]} was started"
            alt = {"problems": "high", "basis": f"an acute illness that may threaten bodily function ({basis})",
                   "result": LEVELS[r2[1]]}
    short = {"problems": (f"{NUMBER_WORDS.get(len(chronic), len(chronic))} chronic illnesses" +
                          (", one above goal" if any(re.search(PROGRESSION, i, re.I) for i in chronic) else "")
                          if len(chronic) >= 2 else pb),
             "data": ("results reviewed and tests ordered" if reviewed and ordered else
                      "results reviewed" if reviewed else "tests ordered" if ordered else "no tests"),
             "risk": rb}
    return {"problems": {"level": problems, "basis": pb}, "data": {"level": data, "basis": db_, "tests": found,
                                                                    "ordered": sorted(ordered)},
            "risk": {"level": risk, "basis": rb}, "result": level, "short": short, "alternative": alt,
            "rule": "Two of the three elements must meet or exceed a level."}


def _chronic_basis(chronic: list[str]) -> str | None:
    """'hypertension above goal and type 2 diabetes': each chronic illness by name, with its status when the note says
    it isn't at goal."""
    out = []
    for item in chronic:
        name = next((n for n, pat in CHRONIC_NAMES if re.search(pat, item, re.I)), None)
        if not name or any(o.startswith(name) for o in out):
            continue
        m = re.search(PROGRESSION, item, re.I)
        status = ("above goal" if m and re.search(r"goal", m.group(0), re.I) else m.group(0).lower() if m else "")
        out.append(f"{name} {status}".strip())
    return _and(out) if out else None


def level_code(level: str, family: str) -> str | None:
    return FAMILIES.get(family, {}).get(level)


def discharge_time(text: str) -> dict:
    """Discharge day management is chosen by time: 99239 needs more than 30 minutes documented."""
    m = re.search(r"[^.\n]*\b(?:more than|over|greater than|>)\s*30 minutes[^.\n]*", text, re.I)
    if m:
        return {"code": "99239", "minutes": ">30", "quote": m.group(0).strip(), "start": m.start(), "end": m.end()}
    for m in re.finditer(r"[^.\n]*\b(\d{2,3})\s*minutes[^.\n]*", text, re.I):
        if re.search(r"discharg|spent|time", m.group(0), re.I):
            n = int(m.group(1))
            return {"code": "99239" if n > 30 else "99238", "minutes": n, "quote": m.group(0).strip(),
                    "start": m.start(), "end": m.end()}
    return {"code": "99238", "minutes": None, "quote": None}


def critical_care(text: str) -> dict | None:
    """Critical care is reported by the time the physician states (CPT 2026 critical care services): 99291 for the
    first 30 to 74 minutes, 99292 for each further 30 minutes; under 30 minutes, an E/M level instead. None when the
    note states no critical care time, or under 30 minutes."""
    m = re.search(r"[^\n]*\bCritical care time:\s*(\d{1,3})\s*minutes\b[^\n]*", text or "", re.I)
    if not m:
        return None
    minutes = int(m.group(1))
    if minutes < 30:
        return None
    extra = max(0, -(-(minutes - 74) // 30)) if minutes > 74 else 0
    quote = m.group(0).strip()
    start = m.start() + (len(m.group(0)) - len(m.group(0).lstrip()))
    return {"code": "99291", "add_on": {"code": "99292", "units": extra} if extra else None, "minutes": minutes,
            "quote": quote, "start": start, "end": start + len(quote)}


def family_for(code: str) -> str | None:
    return CODE_FAMILY.get(code)


# --- maternity ----------------------------------------------------------------------------------------------------------
# CPT 2027 maternity care (AMA FAQs on labor management, 5 Nov 2026, and postpartum care, 17 Sep 2026):
#   - Labor management is reported once per calendar date from the first date labor management or an induction
#     begins (59080/59081 that date, 59082/59083 later dates). A continuous visit that spans two calendar dates is one
#     service, reported on one of the two dates.
#   - Straightforward only when every criterion holds that date: singleton vertex presentation, routine maternal and
#     fetal monitoring, fetal monitoring needing no physician intervention, normal progression or routine induction
#     or augmentation, stable medical conditions needing no added management, and no prior cesarean.
#   - The delivery is its own code: 59431 vaginal, 59432 vaginal after a prior cesarean, 59502 primary cesarean,
#     59503 repeat cesarean (59410 and the other packages are deleted).
#   - Postpartum care on the delivery date is part of the delivery; later inpatient days are subsequent hospital care
#     and the discharge day is 99238/99239; outpatient visits are E/M.
COMPLEX_CUES = [
    ("magnesium", r"magnesium"), ("iv_antihypertensive", r"labetalol|hydralazine"),
    ("insulin", r"insulin"), ("arrest", r"arrest|cesarean"), ("hemorrhage", r"hemorrhage|carboprost|tranexamic"),
]
FETAL_INTERVENTION = re.compile(r"intrauterine resuscitation|amnioinfusion|terbutaline|category III", re.I)
ABNORMAL_PROGRESS = re.compile(r"arrest of (?:dilation|descent)|protracted|prolonged second stage", re.I)
DELIVERY_2027 = {"vaginal": "59431", "vbac": "59432", "primary_cesarean": "59502", "repeat_cesarean": "59503"}
WORDS.update({"59431": "Vaginal birth", "59432": "Vaginal birth after a prior cesarean", "59503": "Repeat cesarean birth",
              "59400": "Vaginal birth, global package", "59610": "Vaginal birth after cesarean, global package",
              "59618": "Cesarean after a trial of labor, global package", "59425": "Prenatal care, 4 to 6 visits",
              "99211": "Office visit, minimal"})
TIME_THRESHOLDS = {"office_new": [(60, "99205"), (45, "99204"), (30, "99203"), (15, "99202")],
                   "office_established": [(40, "99215"), (30, "99214"), (20, "99213"), (10, "99212")]}


def labor_start(ev: dict) -> dt.datetime | None:
    """Labor management begins at labor onset or at the start of an induction, whichever is earlier."""
    d = ev.get("ob_delivery") or {}
    times = [t for t in (d.get("labor_start_ts"), d.get("induction_start_ts")) if t]
    return min(times) if times else None


def _ts(x):
    if x is None or isinstance(x, dt.datetime):
        return x
    return dt.datetime.fromisoformat(str(x)[:19])


def continuous_attendance(ev: dict) -> list[tuple[dt.datetime, dt.datetime]]:
    """Periods of continuous bedside or on-unit attendance focused on this patient, from the delivery record."""
    d = ev.get("ob_delivery") or {}
    return [(_ts(x.get("from")), _ts(x.get("to"))) for x in d.get("continuous_attendance") or []
            if x.get("from") and x.get("to")]


def _standing_cues(ev: dict) -> list[str]:
    d = ev.get("ob_delivery") or {}
    ep = ev.get("ob_episode") or {}
    out = []
    if int(d.get("plurality") or 1) > 1:
        out.append("multiple_gestation")
    pres = (d.get("presentation") or "").lower()
    if pres and pres not in ("vertex", "cephalic"):
        out.append("non_vertex")
    if (ep.get("prior_cesareans") or 0) > 0 or d.get("method") in ("vbac", "repeat_cesarean"):
        out.append("prior_cesarean")
    return out


def labor_days(ev: dict, shift_days: int = 0) -> list[dict]:
    """Each calendar date of labor management, the 2027 code it takes (59080/59081 the first date, 59082/59083 later
    dates) and why it is complex or straightforward. Dates move by shift_days for a what-if."""
    d = ev.get("ob_delivery") or {}
    start, birth = labor_start(ev), d.get("delivery_ts")
    if not start or not birth:
        return []
    shift = dt.timedelta(days=shift_days)
    standing = _standing_cues(ev)
    raw = []
    day = start.date()
    while day <= birth.date():
        lo = dt.datetime.combine(day, dt.time())
        hi = min(lo + dt.timedelta(days=1), birth)
        meds = [r for r in ev["mar"] if lo <= r["ts"] < hi] + _running(ev, lo)
        cues = list(standing) + sorted({k for k, pat in COMPLEX_CUES for r in meds
                                        if re.search(pat, (r.get("drug") or "") + " " + (r.get("order_reason") or ""),
                                                     re.I)})
        severe = [r for r in ev["flowsheet"] if lo <= r["ts"] < hi and ((r["measure"] == "sbp" and (r.get("value") or 0) >= 160)
                                                                         or (r["measure"] == "dbp" and (r.get("value") or 0) >= 110))]
        confirmed = any(abs((a["ts"] - b["ts"]).total_seconds()) <= 900 and a is not b for a in severe for b in severe)
        if confirmed:
            cues.append("severe_range_pressure")
        notes = " ".join(n["text"] for n in ev["notes"] if n.get("service_from") and lo <= n["service_from"] < hi
                         and n.get("provider_documentation"))
        if ABNORMAL_PROGRESS.search(notes):
            cues.append("arrest_disorder")
        if FETAL_INTERVENTION.search(notes):
            cues.append("fetal_intervention")
        raw.append({"day": day, "cues": sorted(set(cues))})
        day += dt.timedelta(days=1)
    # A continuous visit across midnight is one service on the first of its two dates, at the higher level
    merged: list[dict] = []
    spans = continuous_attendance(ev)
    for r in raw:
        prev = merged[-1] if merged else None
        joined = prev and any(a.date() == prev["day"] and b.date() == r["day"] for a, b in spans)
        if joined:
            prev["cues"] = sorted(set(prev["cues"]) | set(r["cues"]))
            prev["spans_midnight"] = True
            prev.setdefault("covers", [prev["day"]]).append(r["day"])
            continue
        merged.append(dict(r))
    out = []
    for i, r in enumerate(merged):
        first = i == 0
        complex_ = bool(r["cues"])
        code = ("59081" if complex_ else "59080") if first else ("59083" if complex_ else "59082")
        row = {"date": (r["day"] + shift).isoformat(), "level": "complex" if complex_ else "straightforward",
               "code_2027": code, "reason": _day_reason(r["cues"], first), "cues": r["cues"], "first": first}
        if r.get("spans_midnight"):
            row["covers"] = [(x + shift).isoformat() for x in r["covers"]]
            row["reason"] += " One continuous visit across midnight, reported once."
        out.append(row)
    return out


def _running(ev: dict, at: dt.datetime) -> list[dict]:
    """Continuous infusions started before `at` and not yet stopped (a stop order names the drug)."""
    out = []
    for r in ev["mar"]:
        if r["ts"] >= at or not re.search(r"continuous|infusion", r.get("route") or "", re.I):
            continue
        name = (r.get("drug") or "").split()[0].lower()
        stop = next((o for o in ev["orders"] if o["ts"] > r["ts"] and re.search(rf"discontinue {re.escape(name)}",
                                                                              o.get("detail") or "", re.I)), None)
        if stop is None or stop["ts"] > at:
            out.append(r)
    return out


def _day_reason(cues: list[str], first: bool) -> str:
    words = {"magnesium": "magnesium infusion", "iv_antihypertensive": "IV blood pressure treatment",
             "insulin": "insulin", "arrest": "the decision for cesarean",
             "hemorrhage": "hemorrhage treatment", "severe_range_pressure": "severe-range pressures",
             "arrest_disorder": "an arrest disorder", "multiple_gestation": "more than one fetus",
             "non_vertex": "a presentation other than vertex", "prior_cesarean": "a prior cesarean",
             "fetal_intervention": "fetal heart rate findings needing intervention"}
    if not cues:
        return ("Initial" if first else "Later") + " labor day that meets every straightforward criterion."
    parts = [words.get(c, c) for c in sorted(set(cues))]
    return (("Initial" if first else "Later") + " labor day needing added management for " + _and(parts) + ".")


def delivery_code_2027(ev: dict) -> str:
    d = ev.get("ob_delivery") or {}
    method = d.get("method") or ""
    prior = "prior_cesarean" in _standing_cues(ev)
    if "cesarean" in method:
        return DELIVERY_2027["repeat_cesarean" if prior or method == "repeat_cesarean" else "primary_cesarean"]
    return DELIVERY_2027["vbac" if prior else "vaginal"]


def global_code_2026(ev: dict) -> str:
    d = ev.get("ob_delivery") or {}
    prior = "prior_cesarean" in _standing_cues(ev)
    if "cesarean" in (d.get("method") or ""):
        return "59618" if prior and d.get("trial_of_labor") else "59510"
    return "59610" if prior else "59400"


def visit_time(text: str) -> int | None:
    m = re.search(r"(?:total time|spent)\D{0,30}(\d{2,3})\s*min", text or "", re.I)
    return int(m.group(1)) if m else None


def visit_level(visit: dict, ev: dict) -> dict:
    """An office visit's E/M code from its own documentation: medical decision making or total time, whichever is
    higher (CPT E/M guidelines). New patient only when the record marks the visit new, meaning no professional service
    from the group's same specialty in the prior three years; an unmarked visit is established."""
    new = visit.get("new_patient") is True
    fam = "office_new" if new else "office_established"
    texts = [n.get("text") or "" for n in (ev.get("other_notes") or []) + (ev.get("notes") or [])
             if n.get("csn") == visit.get("csn") and n.get("provider_documentation", True)]
    best = {"level": "low", "code": FAMILIES[fam]["low"], "by": "default",
            "basis": "no visit note in the record; a routine prenatal visit is low complexity"}
    if visit.get("em_code"):
        return {"code": visit["em_code"], "by": "record", "basis": "level recorded with the visit", "new_patient": new}
    for t in texts:
        m = mdm(t, "office", new_patient=new)
        code = FAMILIES[fam].get(m["result"]) or FAMILIES[fam]["low"]
        cand = {"level": m["result"], "code": code, "by": "mdm", "basis": f"medical decision making {m['result']}"}
        minutes = visit.get("minutes") or visit_time(t)
        if minutes:
            tcode = next((c for floor, c in TIME_THRESHOLDS[fam] if minutes >= floor), None)
            if tcode and tcode > cand["code"]:
                cand = {"level": CODE_LEVEL.get(tcode), "code": tcode, "by": "time",
                        "basis": f"{minutes} minutes of total time"}
        if best["by"] == "default" or cand["code"] > best["code"]:
            best = cand
    if best["by"] == "default" and visit.get("minutes"):
        tcode = next((c for floor, c in TIME_THRESHOLDS[fam] if visit["minutes"] >= floor), None)
        if tcode:
            best = {"level": CODE_LEVEL.get(tcode), "code": tcode, "by": "time",
                    "basis": f"{visit['minutes']} minutes of total time"}
    return {**best, "new_patient": new}


def gestational_age(ev: dict, on: dt.date) -> str | None:
    ep = ev.get("ob_episode") or {}
    edd = ep.get("edd")
    if not edd:
        return None
    edd = edd if isinstance(edd, dt.date) else dt.date.fromisoformat(str(edd)[:10])
    days = 280 - (edd - on).days
    return f"{days // 7}w{days % 7}d" if days > 0 else None


def maternity_lines(ev: dict, year: int, shift_days: int = 0, prenatal: list[dict] | None = None,
                    em_from: dt.date | None = None) -> list[dict]:
    """The delivering group's professional lines for this delivery under CPT `year` rules.

    2026: the global package on the delivery date. 2027: prenatal visits from `em_from` (the payer's date for E/M with
    TH; 1 January 2027 otherwise) as E/M visits on their own dates, earlier visits as one 2026 antepartum package (4 to
    6 visits 59425, 7 or more 59426), each labor calendar date, the delivery, later postpartum hospital days and the
    discharge day, and the planned outpatient postpartum visits (forecast). Visit dates move by shift_days with the
    rest of the pregnancy."""
    d = ev.get("ob_delivery") or {}
    birth = d.get("delivery_ts")
    if not birth:
        return []
    shift = dt.timedelta(days=shift_days)
    if year < 2027:
        code = global_code_2026(ev)
        return [{"date": (birth + shift).date().isoformat(), "code": code, "modifiers": [], "units": 1,
                 "label": WORDS.get(code, ""), "what": "Global package with prenatal care, delivery and postpartum care"}]
    em_from = em_from or dt.date(2027, 1, 1)
    lines = []
    visits = []
    for v in prenatal or []:
        day = (v["date"] if isinstance(v["date"], dt.date) else dt.date.fromisoformat(str(v["date"])[:10])) + shift
        visits.append({**v, "day": day})
    visits.sort(key=lambda v: v["day"])
    before = [v for v in visits if v["day"] < em_from]
    if len(before) >= 4:
        code = "59426" if len(before) >= 7 else "59425"
        lines.append({"date": before[-1]["day"].isoformat(), "code": code, "modifiers": [], "units": 1,
                      "setting": "nonfacility", "label": WORDS[code], "what": f"Prenatal care, {len(before)} visits before "
                                                    f"{em_from.day} {em_from:%B %Y}, under the 2026 codes",
                      "visits": [v["day"].isoformat() for v in before]})
        rest = [v for v in visits if v["day"] >= em_from]
    else:
        rest = visits
    for v in rest:
        lvl = visit_level(v, ev)
        ga = gestational_age(ev, v["day"] - shift)
        lines.append({"date": v["day"].isoformat(), "code": lvl["code"], "modifiers": ["TH"], "units": 1,
                      "setting": "nonfacility", "label": WORDS.get(lvl["code"], ""), "csn": v.get("csn"),
                      "what": (f"Prenatal visit{' at ' + ga if ga else ''} as an E/M visit with TH, "
                               f"{'new' if lvl['new_patient'] else 'established'} patient, {lvl['basis']}"),
                      "level_by": lvl["by"]})
    for day in labor_days(ev, shift_days):
        lines.append({"date": day["date"], "code": day["code_2027"], "modifiers": [], "units": 1,
                      "label": WORDS[day["code_2027"]], "what": day["reason"], "level": day["level"]})
    deliv = delivery_code_2027(ev)
    lines.append({"date": (birth + shift).date().isoformat(), "code": deliv, "modifiers": [], "units": 1,
                  "label": WORDS.get(deliv, "Delivery"),
                  "what": "The delivery itself, with postpartum care on the delivery date"})
    disch = ev["times"].get("discharge")
    if disch:
        day = birth.date() + dt.timedelta(days=1)
        while day < disch.date():
            lines.append({"date": (day + shift).isoformat(), "code": "99232", "modifiers": [], "units": 1,
                          "label": WORDS["99232"], "what": "Postpartum hospital day"})
            day += dt.timedelta(days=1)
        if disch.date() > birth.date():
            lines.append({"date": (disch + shift).date().isoformat(), "code": "99238", "modifiers": [], "units": 1,
                          "label": WORDS["99238"], "what": "Hospital discharge day"})
        lines.append({"date": (disch + shift + dt.timedelta(days=3)).date().isoformat(), "code": "99213",
                      "modifiers": ["TH"], "units": 1, "setting": "nonfacility", "label": WORDS["99213"], "forecast": True,
                      "what": "Blood pressure check within 72 hours of discharge"})
        lines.append({"date": (birth + shift + dt.timedelta(days=42)).date().isoformat(), "code": "99214",
                      "modifiers": ["TH"], "units": 1, "setting": "nonfacility", "label": WORDS["99214"], "forecast": True,
                      "what": "Comprehensive postpartum visit"})
    return lines

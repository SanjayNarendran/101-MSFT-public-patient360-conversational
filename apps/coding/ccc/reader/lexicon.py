"""Terms the deterministic fallback reader looks for: conditions, symptoms and procedures, each with the words that
name it, its ICD-10-CM Alphabetic Index path (checked against the FY2027 index by tests/test_reader.py) and a family
key shared with the accuracy lab (ccc.evaluate.families).

Patterns are case-insensitive regular expressions; `(?-i:...)` keeps an abbreviation case-sensitive. When two terms
match overlapping words, the longer match wins.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Term:
    concept: str
    kind: str
    family: str
    index: tuple[str, ...]
    patterns: tuple[str, ...]


def _t(concept: str, kind: str, family: str, index: list[str] | tuple, *patterns: str) -> Term:
    return Term(concept, kind, family, tuple(index), tuple(patterns))


C, S, F, P = "condition", "symptom", "finding", "procedure"

TERMS: list[Term] = [
    # sepsis
    _t("septic shock", C, "sepsis", ["Shock", "septic"], r"septic shock"),
    _t("severe sepsis", C, "sepsis", ["Sepsis", "severe"], r"severe sepsis"),
    _t("sepsis", C, "sepsis", ["Sepsis"], r"\bsepsis\b", r"\bsepticemia\b"),
    _t("neonatal sepsis", C, "newborn", ["Sepsis", "newborn"], r"(?:neonatal|newborn|early[- ]onset) sepsis"),
    # respiratory failure and hypoxemia
    _t("acute hypoxic respiratory failure", C, "respiratory_failure", ["Failure", "respiratory", "acute", "with", "hypoxia"],
       r"acute hypox(?:ic|emic) respiratory failure", r"acute respiratory failure with hypox(?:ia|emia)"),
    _t("acute hypercapnic respiratory failure", C, "respiratory_failure",
       ["Failure", "respiratory", "acute", "with", "hypercapnia"],
       r"acute hypercapnic respiratory failure", r"acute respiratory failure with hypercapnia"),
    _t("acute respiratory failure", C, "respiratory_failure", ["Failure", "respiratory", "acute"],
       r"acute respiratory failure"),
    _t("chronic respiratory failure", C, "respiratory_failure", ["Failure", "respiratory", "chronic"],
       r"chronic (?:hypoxic |hypercapnic )?respiratory failure"),
    _t("respiratory failure", C, "respiratory_failure", ["Failure", "respiratory"], r"respiratory failure"),
    _t("hypoxemia", S, "respiratory_failure", ["Hypoxemia"], r"\bhypoxemia\b", r"\bhypoxia\b"),
    # pneumonia
    _t("aspiration pneumonia", C, "pneumonia", ["Pneumonia", "aspiration"], r"aspiration pneumonia"),
    _t("lobar pneumonia", C, "pneumonia", ["Pneumonia", "lobar"], r"lobar pneumonia"),
    _t("pneumonia", C, "pneumonia", ["Pneumonia"],
       r"(?:community[- ]acquired |hospital[- ]acquired |multifocal |bacterial )?pneumonia\b", r"(?-i:\bCAP\b)"),
    # encephalopathy and mental status
    _t("toxic metabolic encephalopathy", C, "encephalopathy", ["Encephalopathy", "toxic", "metabolic"],
       r"(?:acute )?toxic[- ]metabolic encephalopathy"),
    _t("metabolic encephalopathy", C, "encephalopathy", ["Encephalopathy", "metabolic"],
       r"(?:acute )?metabolic encephalopathy"),
    _t("septic encephalopathy", C, "encephalopathy", ["Encephalopathy", "septic"], r"(?:acute )?septic encephalopathy"),
    _t("toxic encephalopathy", C, "encephalopathy", ["Encephalopathy", "toxic"], r"(?:acute )?toxic encephalopathy"),
    _t("hepatic encephalopathy", C, "encephalopathy", ["Encephalopathy", "hepatic"], r"hepatic encephalopathy"),
    _t("encephalopathy", C, "encephalopathy", ["Encephalopathy"], r"(?:acute )?encephalopathy"),
    _t("delirium", C, "encephalopathy", ["Delirium"], r"\bdelirium\b"),
    _t("altered mental status", S, "encephalopathy", ["Alteration", "mental status"],
       r"altered mental status", r"(?-i:\bAMS\b)"),
    _t("confusion", S, "encephalopathy", ["Confusion"], r"\bconfusion\b", r"\bdisoriented\b"),
    _t("dementia", C, "other", ["Dementia"], r"\bdementia\b"),
    # kidney
    _t("acute kidney injury", C, "kidney", ["Injury", "kidney", "acute"],
       r"acute kidney injury", r"(?-i:\bAKI\b)", r"acute renal injury"),
    _t("acute renal failure", C, "kidney", ["Failure", "renal", "acute"], r"acute renal failure"),
    _t("chronic kidney disease stage 3a", C, "kidney", ["Disease", "kidney", "chronic", "stage 3a"],
       r"(?:chronic kidney disease|(?-i:CKD)),?\s+(?:stage\s+)?(?:3a|IIIa|3A)\b"),
    _t("chronic kidney disease stage 3b", C, "kidney", ["Disease", "kidney", "chronic", "stage 3b"],
       r"(?:chronic kidney disease|(?-i:CKD)),?\s+(?:stage\s+)?(?:3b|IIIb|3B)\b"),
    _t("chronic kidney disease stage 4", C, "kidney", ["Disease", "kidney", "chronic", "stage 4"],
       r"(?:chronic kidney disease|(?-i:CKD)),?\s+(?:stage\s+)?(?:4|IV)\b"),
    _t("end stage renal disease", C, "kidney", ["Disease", "renal", "end stage"],
       r"end[- ]stage (?:renal|kidney) disease", r"(?-i:\bESRD\b)"),
    _t("chronic kidney disease", C, "kidney", ["Disease", "kidney", "chronic"],
       r"chronic kidney disease", r"(?-i:\bCKD\b)"),
    # malnutrition
    _t("severe malnutrition", C, "malnutrition", ["Malnutrition", "severe"],
       r"severe (?:protein[- ]calorie )?malnutrition"),
    _t("moderate malnutrition", C, "malnutrition", ["Malnutrition", "degree", "moderate"],
       r"moderate (?:protein[- ]calorie )?malnutrition"),
    _t("mild malnutrition", C, "malnutrition", ["Malnutrition", "degree", "mild"],
       r"mild (?:protein[- ]calorie )?malnutrition"),
    _t("malnutrition", C, "malnutrition", ["Malnutrition"], r"(?:protein[- ]calorie )?malnutrition"),
    _t("cachexia", C, "malnutrition", ["Cachexia"], r"\bcachexia\b"),
    # heart failure
    _t("chronic diastolic heart failure", C, "heart_failure", ["Failure", "heart", "diastolic", "chronic"],
       r"chronic diastolic (?:\(congestive\) )?heart failure", r"chronic (?-i:HFpEF)"),
    _t("congestive heart failure", C, "heart_failure", ["Failure", "heart", "congestive"],
       r"congestive heart failure", r"(?-i:\bCHF\b)"),
    _t("heart failure", C, "heart_failure", ["Failure", "heart"],
       r"(?:acute on chronic |acute |chronic )?(?:diastolic |systolic )?heart failure", r"(?-i:\bHF[pr]EF\b)"),
    _t("cardiomyopathy", C, "heart_failure", ["Cardiomyopathy"], r"\bcardiomyopathy\b"),
    # anemia and blood
    _t("acute blood loss anemia", C, "anemia", ["Anemia", "blood loss", "acute"],
       r"acute (?:post[- ]?hemorrhagic|blood[- ]loss) anemia", r"(?-i:\bABLA\b)"),
    _t("postpartum anemia", C, "anemia", ["Anemia", "postpartum"], r"postpartum anemia"),
    _t("iron deficiency anemia", C, "anemia", ["Anemia", "iron deficiency"], r"iron[- ]deficiency anemia"),
    _t("anemia", C, "anemia", ["Anemia"], r"\banemia\b"),
    _t("thrombocytopenia", C, "coagulation", ["Thrombocytopenia"], r"thrombocytopenia"),
    # fluids and electrolytes
    _t("hyponatremia", C, "electrolytes", ["Hyponatremia"], r"hyponatremia"),
    _t("hypernatremia", C, "electrolytes", ["Hypernatremia"], r"hypernatremia"),
    _t("hypokalemia", C, "electrolytes", ["Hypokalemia"], r"hypokalemia"),
    _t("hyperkalemia", C, "electrolytes", ["Hyperkalemia"], r"hyperkalemia"),
    _t("hypomagnesemia", C, "electrolytes", ["Hypomagnesemia"], r"hypomagnesemia"),
    _t("dehydration", C, "electrolytes", ["Dehydration"], r"\bdehydration\b"),
    _t("hypovolemia", C, "electrolytes", ["Hypovolemia"], r"\bhypovolemia\b"),
    _t("lactic acidosis", C, "electrolytes", ["Acidosis", "lactic"], r"lactic acidosis"),
    # skin
    _t("pressure injury", C, "pressure_injury", ["Ulcer", "pressure"],
       r"pressure (?:injury|ulcer)", r"decubitus ulcer"),
    _t("cellulitis", C, "infection", ["Cellulitis"], r"\bcellulitis\b"),
    # diabetes and glucose
    _t("type 2 diabetes mellitus with hyperglycemia", C, "diabetes", ["Diabetes", "type 2", "with", "hyperglycemia"],
       r"type (?:2|II) diabetes(?: mellitus)? with hyperglycemia"),
    _t("type 2 diabetes mellitus", C, "diabetes", ["Diabetes", "type 2"],
       r"type (?:2|II) diabetes(?: mellitus)?", r"(?-i:\bT2DM\b)", r"(?-i:\bDM2\b)", r"diabetes mellitus,? type (?:2|II)"),
    _t("type 1 diabetes mellitus", C, "diabetes", ["Diabetes", "type 1"],
       r"type (?:1|I) diabetes(?: mellitus)?", r"(?-i:\bT1DM\b)"),
    _t("gestational diabetes", C, "diabetes", ["Diabetes", "gestational"],
       r"gestational diabetes(?: mellitus)?", r"(?-i:\bA[12]GDM\b)", r"(?-i:\bGDM(?:A[12])?\b)"),
    _t("prediabetes", C, "diabetes", ["Prediabetes"], r"\bprediabetes\b"),
    _t("hyperglycemia", F, "diabetes", ["Hyperglycemia"], r"\bhyperglycemia\b"),
    _t("hypoglycemia", C, "diabetes", ["Hypoglycemia"], r"\bhypoglycemia\b"),
    _t("neonatal hypoglycemia", C, "newborn", ["Hypoglycemia", "neonatal"], r"neonatal hypoglycemia"),
    # hypertension and pregnancy hypertension
    _t("preeclampsia with severe features", C, "hypertensive_pregnancy", ["Pre-eclampsia", "severe"],
       r"pre-?eclampsia with severe features", r"severe pre-?eclampsia"),
    _t("HELLP syndrome", C, "hypertensive_pregnancy", ["Syndrome", "HELLP"], r"(?-i:\bHELLP\b)(?: syndrome)?"),
    _t("eclampsia", C, "hypertensive_pregnancy", ["Eclampsia"], r"(?<!pre-)(?<!pre)\beclampsia\b"),
    _t("preeclampsia", C, "hypertensive_pregnancy", ["Pre-eclampsia"], r"pre-?eclampsia"),
    _t("gestational hypertension", C, "hypertensive_pregnancy", ["Hypertension", "gestational"],
       r"gestational hypertension", r"pregnancy[- ]induced hypertension"),
    _t("hypertensive urgency", C, "hypertension", ["Hypertension", "urgency"], r"hypertensive urgency"),
    _t("hypertensive emergency", C, "hypertension", ["Hypertension", "emergency"], r"hypertensive emergency"),
    _t("hypertension", C, "hypertension", ["Hypertension"], r"\bhypertension\b", r"(?-i:\bHTN\b)"),
    _t("hypotension", F, "other", ["Hypotension"], r"\bhypotension\b"),
    # obstetric
    _t("postpartum hemorrhage", C, "obstetric_hemorrhage", ["Hemorrhage", "postpartum"],
       r"postpartum hemorrhage", r"(?-i:\bPPH\b)"),
    _t("uterine atony", C, "obstetric_hemorrhage", ["Atonia", "uterus"], r"uterine atony", r"\batony\b"),
    _t("placental abruption", C, "obstetric_hemorrhage", ["Abruptio placentae"],
       r"placental abruption", r"abruptio placentae"),
    _t("placenta previa", C, "obstetric_hemorrhage", ["Previa", "placenta"], r"placenta previa"),
    _t("chorioamnionitis", C, "obstetric", ["Chorioamnionitis"],
       r"chorioamnionitis", r"intra-?amniotic infection", r"(?-i:\bTriple I\b)"),
    _t("intrapartum fever", C, "obstetric", ["Pyrexia", "during labor"],
       r"intrapartum fever", r"maternal fever", r"fever (?:during|in) labor"),
    _t("arrest of dilation", C, "obstetric", ["Inertia", "uterus", "secondary"],
       r"arrest of (?:active[- ]phase )?(?:dilation|dilatation)", r"arrest of labor", r"failure to progress"),
    _t("preterm labor", C, "obstetric", ["Labor", "preterm"], r"preterm labor"),
    _t("breech presentation", C, "obstetric", ["Breech presentation"], r"breech presentation", r"\bbreech\b"),
    _t("oligohydramnios", C, "obstetric", ["Oligohydramnios"], r"oligohydramnios"),
    _t("polyhydramnios", C, "obstetric", ["Polyhydramnios"], r"polyhydramnios"),
    _t("post-term pregnancy", C, "obstetric", ["Pregnancy", "post-term"], r"post-?term pregnancy"),
    _t("second degree perineal laceration", C, "obstetric",
       ["Delivery", "complicated by", "laceration", "perineum", "second degree"],
       r"second[- ]degree (?:perineal )?laceration"),
    _t("fetal distress", C, "obstetric", ["Distress", "fetal"], r"fetal distress"),
    _t("endometritis", C, "obstetric", ["Endometritis"], r"\bendometritis\b"),
    # newborn
    _t("neonatal jaundice", C, "newborn", ["Jaundice", "newborn"],
       r"neonatal jaundice", r"(?:neonatal )?hyperbilirubinemia"),
    _t("transient tachypnea of the newborn", C, "newborn", ["Tachypnea", "transitory, of newborn"],
       r"transient tachypnea of (?:the )?newborn", r"(?-i:\bTTN\b)"),
    # heart rhythm and vessels
    _t("paroxysmal atrial fibrillation", C, "arrhythmia", ["Fibrillation", "atrial", "paroxysmal"],
       r"paroxysmal atrial fibrillation"),
    _t("atrial fibrillation", C, "arrhythmia", ["Fibrillation", "atrial"],
       r"atrial fibrillation", r"(?-i:\bA-?fib\b)", r"(?-i:\bAF\b)"),
    _t("atrial flutter", C, "arrhythmia", ["Flutter", "atrial"], r"atrial flutter"),
    _t("tachycardia", F, "arrhythmia", ["Tachycardia"], r"\btachycardia\b"),
    _t("bradycardia", F, "arrhythmia", ["Bradycardia"], r"\bbradycardia\b"),
    _t("coronary artery disease", C, "coronary", ["Arteriosclerosis", "coronary"],
       r"coronary artery disease", r"(?-i:\bCAD\b)"),
    _t("non-ST elevation myocardial infarction", C, "coronary", ["Infarct", "myocardium", "non-ST elevation"],
       r"non-ST[- ]elevation myocardial infarction", r"(?-i:\bNSTEMI\b)"),
    _t("type 2 myocardial infarction", C, "coronary", ["Infarct", "myocardium", "type 2"],
       r"type 2 (?:myocardial infarction|(?-i:MI))"),
    _t("pulmonary embolism", C, "other", ["Embolism", "pulmonary"], r"pulmonary embol(?:ism|us)", r"(?-i:\bPE\b)"),
    _t("deep vein thrombosis", C, "other", ["Thrombosis", "vein", "deep"], r"deep vein thrombosis", r"(?-i:\bDVT\b)"),
    # lungs
    _t("chronic obstructive pulmonary disease", C, "lung_chronic", ["Disease", "lung", "obstructive"],
       r"chronic obstructive pulmonary disease", r"(?-i:\bCOPD\b)"),
    _t("asthma", C, "lung_chronic", ["Asthma"], r"\basthma\b"),
    _t("obstructive sleep apnea", C, "other", ["Apnea", "sleep", "obstructive"],
       r"obstructive sleep apnea", r"(?-i:\bOSA\b)"),
    # infections
    _t("urinary tract infection", C, "infection", ["Infection", "urinary"],
       r"urinary tract infection", r"(?-i:\bUTI\b)"),
    _t("acute pyelonephritis", C, "infection", ["Pyelonephritis", "acute"], r"(?:acute )?pyelonephritis"),
    _t("bacteremia", F, "infection", ["Bacteremia"], r"\bbacteremia\b"),
    # weight and substances
    _t("morbid obesity", C, "obesity", ["Obesity", "morbid"],
       r"morbid obesity", r"severe obesity", r"class (?:3|III) obesity"),
    _t("obesity", C, "obesity", ["Obesity"], r"\bobesity\b"),
    _t("nicotine dependence, cigarettes", C, "substance", ["Dependence", "drug", "nicotine", "cigarettes"],
       r"nicotine dependence", r"(?:active|current) smoker", r"smokes? (?:a |one |two |\d+ )?(?:pack|cigarette)"),
    _t("tobacco use", C, "substance", ["Tobacco", "use"], r"tobacco use"),
    _t("alcohol dependence", C, "substance", ["Dependence", "alcohol"],
       r"alcohol (?:use disorder|dependence)"),
    _t("alcohol abuse", C, "substance", ["Abuse", "alcohol"], r"alcohol abuse"),
    _t("opioid use disorder", C, "substance", ["Dependence", "drug", "opioid"], r"opioid (?:use disorder|dependence)"),
    # other common conditions
    _t("hypothyroidism", C, "other", ["Hypothyroidism"], r"hypothyroidism"),
    _t("gastroesophageal reflux disease", C, "other", ["Reflux", "gastroesophageal"],
       r"gastroesophageal reflux(?: disease)?", r"(?-i:\bGERD\b)"),
    _t("depression", C, "other", ["Depression"], r"\bdepression\b"),
    _t("anxiety", C, "other", ["Anxiety"], r"\banxiety\b"),
    _t("osteoarthritis of knee", C, "other", ["Osteoarthritis", "knee"], r"osteoarthritis of the (?:right |left )?knee"),
    _t("meniscus tear", C, "injury", ["Tear", "meniscus"], r"(?:medial |lateral )?menisc(?:al|us) tear", r"tear of the (?:medial |lateral )?meniscus"),
    _t("acute appendicitis", C, "other", ["Appendicitis", "acute"], r"(?:acute )?appendicitis"),
    _t("acute cholecystitis", C, "other", ["Cholecystitis", "acute"], r"(?:acute )?cholecystitis"),
    _t("acute pancreatitis", C, "other", ["Pancreatitis", "acute"], r"(?:acute )?pancreatitis"),
    _t("gastrointestinal hemorrhage", C, "other", ["Hemorrhage", "gastrointestinal"],
       r"(?:gastrointestinal|(?-i:GI)) (?:hemorrhage|bleed(?:ing)?)"),
    # symptoms
    _t("cough", S, "symptom", ["Cough"], r"\bcough\b"),
    _t("fever", S, "symptom", ["Fever"], r"\bfevers?\b", r"\bfebrile\b"),
    _t("dyspnea", S, "symptom", ["Dyspnea"], r"\bdyspnea\b", r"shortness of breath", r"(?-i:\bSOB\b)",
       r"\bbreathless(?:ness)?\b"),
    _t("chest pain", S, "symptom", ["Pain", "chest"], r"chest pain"),
    _t("abdominal pain", S, "symptom", ["Pain", "abdominal"], r"abdominal pain"),
    _t("nausea", S, "symptom", ["Nausea"], r"\bnausea\b"),
    _t("vomiting", S, "symptom", ["Vomiting"], r"\bvomiting\b"),
    _t("syncope", S, "symptom", ["Syncope"], r"\bsyncope\b"),
    _t("edema", S, "symptom", ["Edema"], r"\bedema\b", r"leg swelling", r"swelling (?:in|of) (?:her|his|the) (?:legs|ankles)"),
    _t("headache", S, "symptom", ["Headache"], r"\bheadaches?\b"),
    _t("fatigue", S, "symptom", ["Fatigue"], r"\bfatigue\b"),
    _t("dizziness", S, "symptom", ["Dizziness"], r"\bdizziness\b"),
    _t("dysuria", S, "symptom", ["Dysuria"], r"\bdysuria\b"),
    # procedures (ICD-10-PCS and CPT are built from facts, so no index path)
    _t("cesarean delivery", P, "procedure", (), r"(?:primary |repeat |low transverse )*cesarean (?:section|delivery)",
       r"(?-i:\bC-section\b)"),
    _t("vaginal delivery", P, "procedure", (), r"(?:spontaneous |operative )?vaginal delivery", r"(?-i:\bNSVD\b)",
       r"(?-i:\bSVD\b)"),
    _t("vacuum-assisted delivery", P, "procedure", (), r"vacuum[- ]assisted (?:vaginal )?delivery"),
    _t("episiotomy", P, "procedure", (), r"\bepisiotomy\b"),
    _t("transfusion of red blood cells", P, "procedure", (),
       r"transfus(?:ion|ed) (?:of )?(?:\d+|one|two|1|2) (?:units? )?(?:of )?(?:packed )?red (?:blood )?cells",
       r"(?:packed )?red (?:blood )?cell transfusion", r"(?-i:\bPRBC\b)s?", r"blood transfusion"),
    _t("mechanical ventilation", P, "procedure", (), r"mechanical ventilation", r"\bintubat(?:ed|ion)\b"),
    _t("knee arthroscopy", P, "procedure", (), r"(?:knee )?arthroscopy", r"arthroscopic"),
    _t("partial meniscectomy", P, "procedure", (), r"(?:partial )?(?:medial |lateral )?meniscectomy"),
    _t("chondroplasty", P, "procedure", (), r"\bchondroplasty\b"),
    _t("uterine balloon tamponade", P, "procedure", (), r"(?:Bakri|intrauterine) balloon"),
    _t("bilateral tubal ligation", P, "procedure", (), r"(?:bilateral )?tubal ligation", r"bilateral salpingectomy"),
]

_COMPILED: list[tuple[Term, re.Pattern]] | None = None


def _flex(pattern: str) -> str:
    """A space in a pattern matches any whitespace run, so terms match across the line breaks notes wrap at."""
    out, in_class, i = [], False, 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            out.append(pattern[i:i + 2])
            i += 2
            continue
        if ch == "[" and not in_class:
            in_class = True
        elif ch == "]" and in_class:
            in_class = False
        out.append(("\\s" if in_class else "\\s+") if ch == " " else ch)
        i += 1
    return "".join(out)


def compiled() -> list[tuple[Term, re.Pattern]]:
    global _COMPILED
    if _COMPILED is None:
        _COMPILED = [(t, re.compile("|".join(f"(?:{_flex(p)})" for p in t.patterns), re.I)) for t in TERMS]
    return _COMPILED


def find_terms(text: str) -> list[tuple[int, int, Term]]:
    """Non-overlapping term matches in the text, longest first, then in text order."""
    hits = []
    for term, rx in compiled():
        for m in rx.finditer(text):
            if m.end() > m.start():
                hits.append((m.start(), m.end(), term))
    hits.sort(key=lambda h: (-(h[1] - h[0]), h[0]))
    taken: list[tuple[int, int]] = []
    out = []
    for s, e, term in hits:
        if any(s < te and ts < e for ts, te in taken):
            continue
        taken.append((s, e))
        out.append((s, e, term))
    return sorted(out, key=lambda h: h[0])


def family_of_concept(words: str) -> str | None:
    """The family of the first term found in some words (a concept, a query's condition), or None."""
    hits = find_terms(words or "")
    return hits[0][2].family if hits else None

"""Code families for the accuracy lab: every ICD-10-CM and ICD-10-PCS code belongs to one family by its prefix, so
precision and recall can be reported where the money and the audit risk sit. Queries are matched to families by the
words of their condition. The family keys are shared with the reader's lexicon (ccc.reader.lexicon)."""
from __future__ import annotations

import re

# (family, label, ICD-10-CM prefixes), checked in order; the first prefix that matches wins.
FAMILIES: list[tuple[str, str, tuple[str, ...]]] = [
    ("sepsis", "Sepsis and septic shock", ("A40", "A41", "R652", "A021", "A207", "A227", "A267", "A327", "A427",
                                            "A5486", "B377", "O85", "O8604", "T8144", "P36")),
    ("respiratory_failure", "Respiratory failure and hypoxemia", ("J96", "J80", "R0902", "P285")),
    ("pneumonia", "Pneumonia", ("J12", "J13", "J14", "J15", "J16", "J17", "J18", "J69")),
    ("encephalopathy", "Encephalopathy and delirium", ("G92", "G934", "F05", "R410", "R4182", "K7682")),
    ("kidney", "Kidney injury and kidney disease", ("N17", "N18", "N19", "I12", "R944")),
    ("malnutrition", "Malnutrition", ("E40", "E41", "E42", "E43", "E44", "E45", "E46", "R64", "R634", "R636")),
    ("heart_failure", "Heart failure and cardiomyopathy", ("I50", "I110", "I130", "I132", "I42", "I43", "O903")),
    ("anemia", "Anemia", ("D50", "D51", "D52", "D53", "D55", "D56", "D57", "D58", "D59", "D60", "D61", "D62", "D63",
                          "D64", "O9081", "O9901", "O9902", "O9903")),
    ("coagulation", "Coagulation and platelets", ("D65", "D66", "D67", "D68", "D69", "O9911", "O9912", "O9913")),
    ("electrolytes", "Fluids, electrolytes and acid-base", ("E86", "E87", "E8342", "E8339", "E8351")),
    ("pressure_injury", "Pressure injury", ("L89",)),
    ("hypertensive_pregnancy", "Hypertension in pregnancy", ("O10", "O11", "O12", "O13", "O14", "O15", "O16")),
    ("diabetes", "Diabetes and glucose", ("E08", "E09", "E10", "E11", "E13", "O24", "R73", "E16", "Z794", "Z7984",
                                          "Z7985")),
    ("hypertension", "Hypertension", ("I10", "I11", "I13", "I15", "I16")),
    ("obstetric_hemorrhage", "Obstetric hemorrhage", ("O72", "O43", "O44", "O45", "O46", "O67", "O20")),
    ("delivery", "Delivery outcome and weeks of gestation", ("Z37", "Z3A", "O80", "O82")),
    ("obstetric", "Other obstetric conditions", ("O",)),
    ("newborn", "Newborn conditions", ("P", "Z38")),
    ("arrhythmia", "Heart rhythm", ("I47", "I48", "I49", "R000", "R001", "R002")),
    ("coronary", "Coronary disease and infarction", ("I20", "I21", "I22", "I23", "I24", "I25")),
    ("lung_chronic", "COPD and asthma", ("J43", "J44", "J45")),
    ("infection", "Other infections", ("A", "B", "N10", "N11", "N12", "N390", "L03", "L02", "K35", "R7881")),
    ("obesity", "Obesity and BMI", ("E66", "Z68")),
    ("substance", "Tobacco, alcohol and drugs", ("F10", "F11", "F12", "F13", "F14", "F15", "F16", "F17", "F18", "F19",
                                                 "Z720", "Z87891")),
    ("injury", "Injuries", ("S", "T")),
    ("symptom", "Symptoms and abnormal findings", ("R",)),
    ("other", "Other diagnoses", ("",)),
]
PROCEDURE_FAMILY = ("procedure", "Procedures (ICD-10-PCS)")
LABELS = {k: label for k, label, _ in FAMILIES} | {PROCEDURE_FAMILY[0]: PROCEDURE_FAMILY[1]}

# Words that put a query's condition in a family, checked in order.
KEYWORDS: list[tuple[str, str]] = [
    ("septic|sepsis", "sepsis"),
    ("respiratory failure|hypox|hypercap", "respiratory_failure"),
    ("pneumonia|organism", "pneumonia"),
    ("encephalopathy|delirium|mental status", "encephalopathy"),
    ("kidney|renal|\\bAKI\\b|\\bCKD\\b|creatinine", "kidney"),
    ("malnutrition|cachexia", "malnutrition"),
    ("heart failure|cardiomyopathy|ejection", "heart_failure"),
    ("anemia|hemoglobin", "anemia"),
    ("thrombocytopenia|coagul|platelet", "coagulation"),
    ("natremia|kalemia|sodium|potassium|acidosis|dehydration", "electrolytes"),
    ("pressure (?:injury|ulcer)|decubitus", "pressure_injury"),
    ("eclampsia|gestational hypertension|hellp|hypertensive disorder", "hypertensive_pregnancy"),
    ("diabet|glucose|hyperglycemia|hypoglycemia", "diabetes"),
    ("hypertension", "hypertension"),
    ("hemorrhage|blood loss|atony|bleeding|abruption|previa", "obstetric_hemorrhage"),
    ("chorioamnionitis|labor|pregnan|perineal|laceration|cesarean|fetal", "obstetric"),
    ("newborn|neonat|jaundice|bilirubin", "newborn"),
    ("fibrillation|flutter|arrhythmia|tachycardia|bradycardia", "arrhythmia"),
    ("coronary|infarction|troponin|nstemi", "coronary"),
    ("copd|asthma|obstructive pulmonary", "lung_chronic"),
    ("infection|cellulitis|pyelonephritis|uti\\b", "infection"),
    ("obesity|bmi", "obesity"),
    ("smok|tobacco|nicotine|alcohol|opioid", "substance"),
    ("swelling|edema|breathless|dyspnea|cough|fever|pain", "symptom"),
]
_KW = [(re.compile(rx, re.I), fam) for rx, fam in KEYWORDS]


def is_pcs(code: str) -> bool:
    """ICD-10-PCS codes are seven characters with a digit or letter first and no dot; ICD-10-CM codes start with a
    letter and have a digit second."""
    c = (code or "").replace(".", "").upper()
    return len(c) == 7 and not (c[0].isalpha() and c[1].isdigit())


def is_cpt(code: str) -> bool:
    c = (code or "").upper()
    return bool(re.fullmatch(r"[0-9]{4}[0-9FTU]", c))


def family_of(code: str) -> str:
    c = (code or "").replace(".", "").upper()
    if is_pcs(c):
        return PROCEDURE_FAMILY[0]
    for fam, _, prefixes in FAMILIES:
        if any(c.startswith(p) for p in prefixes):
            return fam
    return "other"


def family_of_text(words: str | None) -> str | None:
    """The family a query's or a concept's words name, or None."""
    for rx, fam in _KW:
        if rx.search(words or ""):
            return fam
    return None


def families_of_text(words: str | None) -> list[str]:
    """Every family the words name, in KEYWORDS order (a query about 'the organism of the pneumonia and sepsis'
    names two)."""
    return [fam for rx, fam in _KW if rx.search(words or "")]

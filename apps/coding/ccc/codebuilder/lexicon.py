"""Concepts the deterministic note rules recognize, with the qualifiers that pick the code and where they count.

Each concept names the Alphabetic Index main term it walks (ccc.refdata.index_lookup) and the qualifiers read from the
same sentence. The code builder (icd.py) turns a fact into codes; this module only finds words. Labels and comments are
our own words.

kind: condition, symptom, finding, status (history, long-term drug use) or procedure.
chronic: a chronic condition documented in the history sections is current unless the text says otherwise.
diagnostic_only: counts only in diagnostic sections (assessment, impression, diagnoses, course), as symptoms do.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

ORGANISMS = [
    ("streptococcus_pneumoniae", r"streptococcus pneumoniae|s\. ?pneumoniae|pneumococc(?:us|al)"),
    ("e_coli", r"escherichia coli|e\. ?coli"),
    ("mrsa", r"\bmrsa\b|methicillin[- ]resistant staphylococcus aureus"),
    ("mssa", r"\bmssa\b|methicillin[- ]susceptible staphylococcus aureus|staphylococcus aureus|s\. ?aureus"),
    ("klebsiella", r"klebsiella"), ("pseudomonas", r"pseudomonas"), ("haemophilus", r"h(?:a)?emophilus influenzae"),
    ("group_b_strep", r"group b strep(?:tococcus)?|\bgbs\b"), ("enterococcus", r"enterococc(?:us|al)"),
]
ORGANISM_TERMS = {  # Alphabetic Index subterms under Sepsis and Pneumonia
    "streptococcus_pneumoniae": {"sepsis": ["Sepsis", "Streptococcus, streptococcal", "pneumoniae"],
                                 "pneumonia": ["Pneumonia", "pneumococcal"]},
    "e_coli": {"sepsis": ["Sepsis", "Escherichia coli (E. coli)"], "pneumonia": ["Pneumonia", "Escherichia coli (E. coli)"]},
    "mrsa": {"sepsis": ["Sepsis", "Staphylococcus, staphylococcal", "aureus", "methicillin", "resistant (MRSA)"],
             "pneumonia": ["Pneumonia", "Staphylococcus, staphylococcal", "aureus", "methicillin", "resistant (MRSA)"]},
    "mssa": {"sepsis": ["Sepsis", "Staphylococcus, staphylococcal", "aureus"],
             "pneumonia": ["Pneumonia", "Staphylococcus, staphylococcal", "aureus"]},
    "klebsiella": {"sepsis": ["Sepsis", "Gram-negative (organism)"], "pneumonia": ["Pneumonia", "Klebsiella (pneumoniae)"]},
    "pseudomonas": {"sepsis": ["Sepsis", "Pseudomonas"], "pneumonia": ["Pneumonia", "Pseudomonas NEC"]},
    "haemophilus": {"sepsis": ["Sepsis", "Hemophilus influenzae"], "pneumonia": ["Pneumonia", "Hemophilus influenzae"]},
    "group_b_strep": {"sepsis": ["Sepsis", "Streptococcus, streptococcal", "group", "B"],
                      "pneumonia": ["Pneumonia", "Streptococcus, streptococcal", "group", "B"]},
    "enterococcus": {"sepsis": ["Sepsis", "enterococcal"], "pneumonia": ["Pneumonia", "bacterial"]},
}

LATERALITY = re.compile(r"\b(right|left|bilateral|both)\b", re.I)


@dataclass
class Concept:
    cid: str
    pattern: str
    kind: str = "condition"
    chronic: bool = False
    diagnostic_only: bool = False
    exclude: str | None = None          # words that cancel a match in the same sentence (before or after it)
    exclude_after: str | None = None    # words right after the match that cancel it
    label: str = ""
    regex: re.Pattern = field(init=False)

    def __post_init__(self):
        self.regex = re.compile(self.pattern, re.I)


CONCEPTS: list[Concept] = [
    # infections and sepsis
    Concept("septic_shock", r"\bseptic shock\b", label="Septic shock"),
    Concept("severe_sepsis", r"\bsevere sepsis\b", label="Severe sepsis"),
    Concept("sepsis", r"\bsepsis\b|\bsepticemia\b|\bseptic\b(?! shock| arthritis| emboli| joint)",
            exclude=r"\bsepsis (?:alert|criteria|bundle|protocol|screen(?:ing)?|order set|work-?up|fluids?|"
                    r"precautions)\b|\bmet sepsis criteria\b|\bfor sepsis\b(?!,)",
            label="Sepsis"),
    Concept("pneumonia", r"\bpneumonia\b", exclude=r"\bpneumonia vaccine\b|\bpneumococcal vaccine\b", label="Pneumonia"),
    Concept("uti", r"\burinary tract infection\b|\bUTI\b", label="Urinary tract infection"),
    Concept("pyelonephritis", r"\bpyelonephritis\b", label="Pyelonephritis"),
    # neurologic and renal
    Concept("encephalopathy", r"\bencephalopathy\b", label="Encephalopathy"),
    Concept("aki", r"\bacute kidney injury\b|\bAKI\b|\bacute renal (?:failure|injury)\b|"
                   r"\bacute kidney failure\b|\bacute tubular necrosis\b|\bATN\b", label="Acute kidney injury"),
    # Index: Insufficiency, renal (acute) N28.9; it isn't acute kidney injury (N17)
    Concept("renal_insufficiency", r"\b(?:acute )?(?:renal|kidney) insufficiency\b",
            exclude=r"\bchronic (?:renal|kidney) insufficiency\b", label="Renal insufficiency"),
    Concept("ckd", r"\bchronic kidney disease\b|\bCKD\b|\bchronic renal (?:failure|insufficiency|disease)\b|"
                   r"\bend[- ]stage renal disease\b|\bESRD\b|\b(?:diabetic|hypertensive) kidney disease\b",
            chronic=True, label="Chronic kidney disease"),
    # respiratory
    Concept("respiratory_failure", r"\b(?:acute (?:on chronic )?|chronic )?(?:hypoxic |hypoxemic |hypercapnic |"
                                   r"hypercarbic )*respiratory failure\b", label="Respiratory failure"),
    Concept("hypoxemia", r"\bhypox(?:emia|emic|ia)\b(?! respiratory failure)", exclude=r"\bhypoxi?c respiratory failure\b",
            label="Hypoxemia"),
    Concept("asthma", r"\basthma\b", chronic=True, label="Asthma"),
    # endocrine and metabolic
    Concept("diabetes_t2", r"\btype (?:2|ii) diabetes(?: mellitus)?\b|\bdiabetes mellitus,? type (?:2|ii)\b|\bT2DM\b|"
                           r"\bDM2\b|\btype 2 DM\b|\bnon-insulin[- ]dependent diabetes\b|\bdiabetic\b(?= (?:and|kidney|"
                           r"nephropathy|neuropathy))",
            chronic=True, exclude=r"\bgestational\b|\bprediabetes\b|\bno diabetes\b", label="Type 2 diabetes"),
    Concept("diabetes_t1", r"\btype (?:1|i) diabetes(?: mellitus)?\b|\bT1DM\b", chronic=True, label="Type 1 diabetes"),
    Concept("gdm", r"\bgestational diabetes(?: mellitus)?\b|\bGDM\b|\bA[12] ?GDM\b|\bGDMA[12]\b", label="Gestational diabetes"),
    Concept("hyperlipidemia", r"\bhyperlipidemia\b|\bdyslipidemia\b|\bhypercholesterolemia\b|\bhyperlipemia\b|"
                              r"\bhigh cholesterol\b", chronic=True, label="Hyperlipidemia"),
    Concept("hyponatremia", r"\bhyponatremia\b", label="Hyponatremia"),
    Concept("malnutrition", r"\b(?:(?:severe|moderate|mild) )?(?:protein[- ]calorie )?malnutrition\b", label="Malnutrition"),
    Concept("obesity", r"\b(?:morbid(?:ly)? |severe )?obes(?:ity|e)\b|\bclass (?:1|2|3|i{1,3}) obesity\b", chronic=True,
            label="Obesity"),
    # cardiovascular
    Concept("hypertension", r"\b(?:essential |primary |benign )?hypertension\b|\bHTN\b",
            chronic=True, exclude=r"\b(?:gestational|pulmonary|intracranial|portal|pregnancy[- ]induced|ocular)\s+hypertension\b|"
                                  r"\bhypertensive disorders? of pregnancy\b",
            label="Hypertension"),
    Concept("heart_failure", r"\b(?:acute on chronic |acute |chronic )?(?:systolic |diastolic |combined systolic and diastolic )?"
                             r"(?:congestive )?heart failure\b|\bCHF\b|\bHFrEF\b|\bHFpEF\b|\bHFmrEF\b",
            chronic=True, label="Heart failure"),
    # habits and status
    Concept("tobacco_current", r"\b(?:active|current|daily|everyday) smoker\b|\bsmokes\b|\bnicotine dependence\b|"
                               r"\btobacco (?:use|dependence)\b(?! disorder in remission)|\bcigarette smoker\b",
            kind="status", exclude=r"\b(?:former|ex-|quit|never)\b", label="Nicotine dependence"),
    Concept("tobacco_former", r"\bformer smoker\b|\bex-?smoker\b|\bquit smoking\b|\bhistory of (?:smoking|tobacco use)\b|"
                              r"\bformer tobacco use\b", kind="status", label="History of nicotine dependence"),
    # A cancer treated and gone (no active disease, no current treatment) is personal history, Z85 (I.C.2.d), and
    # chemotherapy received before is Z92.21.
    Concept("lung_cancer_history", r"\bhistory of (?:(?:non-)?small[- ]cell )?lung (?:cancer|carcinoma|adenocarcinoma)\b",
            kind="status", label="History of lung cancer"),
    Concept("chemo_history", r"\b(?:treated with|received|completed|history of|prior) (?:adjuvant |further )?"
                             r"chemotherapy\b|\btreated with (?:cisplatin|carboplatin|paclitaxel|docetaxel|pemetrexed|"
                             r"gemcitabine)\b", kind="status", label="History of chemotherapy"),
    # musculoskeletal
    Concept("meniscus_tear", r"\b(?:(?:complex|bucket[- ]handle|radial|horizontal|flap|longitudinal|peripheral|degenerative)\s+)*"
                             r"(?:tear of the (?:(?:posterior|anterior) horn of the )?(?:(?:right|left) )?(?:medial|lateral) "
                             r"meniscus|"
                             r"(?:medial|lateral) menisc(?:us|al) tear)\b",
            label="Meniscus tear"),
    Concept("chondromalacia", r"\bchondromalacia\b|\bchondral (?:lesion|defect|damage|flap)s?\b", label="Chondromalacia"),
    # pregnancy, labor and delivery
    Concept("preeclampsia", r"\bpre-?eclampsia\b(?:\s+with severe features)?", label="Preeclampsia"),
    Concept("hellp", r"\bHELLP\b(?: syndrome)?", label="HELLP syndrome"),
    Concept("gestational_htn", r"\bgestational hypertension\b|\bpregnancy[- ]induced hypertension\b",
            label="Gestational hypertension"),
    Concept("arrest_dilation", r"\barrest of (?:cervical )?dilation\b|\barrest(?:ed)? (?:of )?(?:the )?active phase\b|"
                               r"\bactive[- ]phase arrest\b|\bfailure to progress\b|\bsecondary arrest\b",
            label="Arrest of dilation"),
    Concept("arrest_descent", r"\barrest of descent\b|\bsecond[- ]stage arrest\b|\bprolonged second stage\b",
            label="Arrest of descent"),
    Concept("prolonged_first_stage", r"\bprolonged (?:first stage|latent phase|labor)\b", label="Prolonged labor"),
    Concept("pph", r"\bpost-?partum hemorrhage\b|\bPPH\b|\bpost-?partum haemorrhage\b", label="Postpartum hemorrhage"),
    Concept("chorioamnionitis", r"\bchorioamnionitis\b|\bintra-?amniotic infection\b|\btriple i\b",
            label="Intraamniotic infection"),
    Concept("intrapartum_fever", r"\b(?:isolated )?(?:maternal |intrapartum )fever\b", label="Intrapartum fever"),
    Concept("laceration", r"\b(?:first|second|third|fourth|1st|2nd|3rd|4th)[- ]degree (?:perineal )?(?:laceration|tear)\b"
                          r"|\bperineal laceration\b", label="Perineal laceration"),
    Concept("anemia", r"\b(?:acute )?(?:post-?hemorrhagic |blood loss |iron deficiency )?anemia\b",
            exclude=r"\bsickle\b", label="Anemia"),
    # symptoms and findings
    Concept("fever", r"\bfevers?\b|\bfebrile\b|\bpyrexia\b", kind="symptom", diagnostic_only=True,
            exclude=r"\b(?:intrapartum|maternal) fever\b|\bafebrile\b", label="Fever"),
    Concept("cough", r"\bcough\b", kind="symptom", diagnostic_only=True, label="Cough"),
    Concept("lung_opacity", r"\b(?:patchy |focal |airspace )?(?:opacity|opacities|infiltrates?)\b(?=[^.]*\b(?:lung|base|lobe|"
                            r"chest|x-?ray)\b)|\b(?:chest x-?ray|imaging)[^.]{0,40}\b(?:opacity|infiltrate)\b",
            kind="finding", diagnostic_only=True, label="Abnormal chest imaging"),
    Concept("dyspnea", r"\bdyspnea\b|\bshortness of breath\b|\bbreathlessness\b", kind="symptom", diagnostic_only=True,
            label="Shortness of breath"),
    Concept("headache", r"\bheadache\b", kind="symptom", diagnostic_only=True, label="Headache"),
    Concept("edema", r"\b(?:leg |ankle |lower extremity |pedal |pitting )?(?:edema|swelling)\b", kind="symptom",
            diagnostic_only=True, label="Edema"),
    Concept("pressure_injury", r"\bpressure (?:ulcer|injury|injuries|sore)\b|\bdecubitus(?: ulcer)?\b",
            label="Pressure injury"),
]
BY_ID = {c.cid: c for c in CONCEPTS}

# Medications on a home list that mean a long-term drug therapy status code.
LONG_TERM_DRUGS = [
    ("oral_hypoglycemic", r"\b(?:metformin|glipizide|glyburide|glimepiride|pioglitazone|sitagliptin|linagliptin|"
                          r"saxagliptin|empagliflozin|dapagliflozin|canagliflozin|ertugliflozin)\b"),
    ("insulin", r"\binsulin (?:glargine|detemir|degludec|aspart|lispro|nph|70/30|75/25|50/50|regular)\b"
                r"(?![^.\n]*sliding scale)"),
    ("anticoagulant", r"\b(?:apixaban|rivaroxaban|warfarin|dabigatran|edoxaban)\b"),
    ("antiplatelet", r"\b(?:clopidogrel|prasugrel|ticagrelor)\b"),
]

SEVERITY_WORDS = re.compile(r"\b(mild|moderate|severe)\b", re.I)
ACUITY_WORDS = re.compile(r"\b(acute on chronic|acute|chronic|subacute)\b", re.I)
STAGE_WORDS = re.compile(r"\bstage\s*(1|2|3a|3b|3|4|5|i{1,3}|iv|v)\b|\bG(3a|3b|1|2|4|5)\b", re.I)


def organism_in(text: str) -> str | None:
    for key, pat in ORGANISMS:
        if re.search(pat, text, re.I):
            return key
    return None


def laterality_in(text: str) -> str | None:
    m = LATERALITY.search(text)
    if not m:
        return None
    w = m.group(1).lower()
    return "bilateral" if w in ("bilateral", "both") else w


def stage_in(text: str) -> str | None:
    m = STAGE_WORDS.search(text)
    if not m:
        return None
    s = (m.group(1) or m.group(2) or "").lower()
    return {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}.get(s, s)

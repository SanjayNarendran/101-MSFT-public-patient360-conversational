"""Small helpers shared by the reconciler: code families, concepts behind billed codes, rule versions and wording."""
from __future__ import annotations

import datetime as dt
import hashlib
import re

from ccc import rules

# The concept a billed code stands for, by category (enough for support checks; the builder knows its own codes).
CATEGORY_CONCEPT = {
    "A40": "sepsis", "A41": "sepsis", "R65": "severe_sepsis", "J12": "pneumonia", "J13": "pneumonia",
    "J14": "pneumonia", "J15": "pneumonia", "J16": "pneumonia", "J18": "pneumonia", "J69": "pneumonia",
    "G93": "encephalopathy", "G92": "encephalopathy", "N17": "aki", "N18": "ckd", "R09": "hypoxemia",
    "J96": "respiratory_failure", "J45": "asthma", "E11": "diabetes_t2", "E10": "diabetes_t1", "E78": "hyperlipidemia",
    "I10": "hypertension", "I11": "hypertension", "I12": "hypertension", "I13": "hypertension", "I50": "heart_failure",
    "F17": "tobacco_current", "S83": "meniscus_tear", "M23": "meniscus_tear", "M94": "chondromalacia",
    "M22": "chondromalacia", "O14": "preeclampsia", "O11": "preeclampsia", "O13": "gestational_htn",
    "O62": "arrest_dilation", "O63": "prolonged_first_stage", "O66": "arrest_descent", "O72": "pph",
    "O41": "chorioamnionitis", "O75": "intrapartum_fever", "O70": "laceration", "O24": "gdm", "O90": "anemia",
    "D62": "anemia", "D64": "anemia", "R50": "fever", "R05": "cough", "R91": "lung_opacity", "R06": "dyspnea",
    "R51": "headache", "R60": "edema", "E87": "hyponatremia", "E66": "obesity", "E43": "malnutrition",
    "E44": "malnutrition", "E46": "malnutrition", "L89": "pressure_injury", "N39": "uti", "N10": "pyelonephritis",
}
STRUCTURED_PREFIX = {"Z37": "outcome_of_delivery", "Z3A": "weeks_of_gestation", "Z38": "newborn_birth",
                     "Z23": "immunization", "Z79": "long_term", "Z68": "bmi", "Z87891": "tobacco_former"}


def concept_of(code: str) -> str | None:
    for k, v in STRUCTURED_PREFIX.items():
        if code.startswith(k):
            return v
    return CATEGORY_CONCEPT.get(code[:3])


def dotted(code: str | None, family: str = "icd10cm") -> str:
    """ICD-10-CM codes take a dot after the category; CPT, HCPCS and ICD-10-PCS codes don't."""
    if not code:
        return ""
    if family != "icd10cm" or code[:1].isdigit():
        return code
    return code[:3] + "." + code[3:] if len(code) > 3 else code


# A first word that keeps its capital inside a sentence: an eponym or possessive name ("Alzheimer's disease"), an
# organism, or a payer. Acronyms (ED, H&P, CKD, AKI, COVID-19) keep theirs because they have capitals after the first
# letter.
NAMED = re.compile(r"^(?:[A-Z][a-z]+'s?|Hodgkin|Down|Lyme|Guillain-Barre|Kaposi|Wernicke|Korsakoff|Kawasaki|"
                   r"Escherichia|Streptococcus|Staphylococcus|Klebsiella|Pseudomonas|Haemophilus|Enterococcus|"
                   r"Clostridioides|Clostridium|Candida|Pneumocystis|Mycobacterium|Salmonella|Shigella|Listeria|"
                   r"Legionella|Medicare|Medicaid)$")


def mid_sentence(text: str | None) -> str:
    """A title as it reads inside a sentence: 'Acute kidney failure, unspecified' -> 'acute kidney failure,
    unspecified', while 'ED provider note', 'H&P' and 'CKD stage 3a' keep their capitals. Only the first letter
    changes, so acronyms and names later in the title stay as written."""
    if not text:
        return text or ""
    first = re.split(r"[\s,;:()/]", text, maxsplit=1)[0]
    if any(ch.isupper() for ch in first[1:]) or NAMED.match(first):
        return text
    return text[:1].lower() + text[1:]


def fid(csn: str, *parts) -> str:
    slug = "-".join(str(p).lower() for p in parts if p)
    slug = re.sub(r"[^a-z0-9.-]+", "-", slug).strip("-")
    if len(slug) > 48:
        slug = slug[:36] + "-" + hashlib.sha256(slug.encode()).hexdigest()[:8]
    return f"f-{csn}-{slug}"


class RuleVersions:
    """The version of each rule in force for the encounter's date under the run's clock, cached per run."""

    def __init__(self, on_date, mode: str = "reproduce", as_of=None, con=None):
        self.on_date, self.mode, self.as_of, self.con = on_date, mode, as_of, con
        self._all: dict[str, dict] | None = None

    def _load(self) -> dict[str, dict]:
        if self._all is None:
            out = {}
            for r in rules.rules_for("all", self.on_date, as_of=self.as_of, mode=self.mode, con=self.con,
                                     include_drafts=False):
                out[r["rule_id"]] = r
            if self.mode == "reproduce":
                # A rule recorded after as_of has no reproduction; repricing still shows what applies.
                for r in rules.rules_for("all", self.on_date, mode="reprice", con=self.con):
                    out.setdefault(r["rule_id"], {**r, "not_in_use_at_as_of": True})
            self._all = out
        return self._all

    def get(self, rule_id: str) -> dict | None:
        r = self._load().get(rule_id)
        if not r:
            return None
        cit = r.get("citation") or ""
        body = r.get("body") or {}
        if isinstance(body.get("citation"), dict):
            cit = body["citation"].get("text") or cit
        elif isinstance(body.get("citation"), str):
            cit = body["citation"]
        return {"rule_id": rule_id, "version": r.get("version"), "version_id": r.get("version_id"), "citation": cit,
                "title": r.get("title"), "kind": r.get("kind")}

    def many(self, *rule_ids: str) -> list[dict]:
        out = []
        for rid in rule_ids:
            v = self.get(rid)
            if v and v not in out:
                out.append(v)
        return out


def money(x: float | None) -> str:
    if x is None:
        return "$0"
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x):,.2f}"


def short_date(t) -> str:
    if isinstance(t, str):
        t = dt.datetime.fromisoformat(t[:19])
    return f"{t.month}/{t.day}" if t else ""

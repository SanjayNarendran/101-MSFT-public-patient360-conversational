"""Who a change affects (F, P, Q, V, Y, C) and which modules it touches, from its title, summary and URL.

Deterministic keyword rules; the LLM reader may refine them for pages and bulletins.
"""
from __future__ import annotations

import re

from .config import AFFECTS, MODULES

_RULES: list[tuple[str, str, str]] = [
    # pattern, affects letters, modules
    (r"inpatient prospective payment|\bipps\b|ms-?drgs?\b|\bdrgs?\b|long-term care hospital", "FYQ", "inpatient quality"),
    (r"outpatient prospective payment|\bopps\b|ambulatory surgical|outpatient code editor|\bi/?oce\b|"
     r"inpatient[- ]only", "FPY", "outpatient emergency status"),
    (r"physician fee schedule|\bpfs\b|\be/m\b|evaluation and management|conversion factor", "PY", "profee"),
    (r"medicare advantage|\bpart c\b|contract year \d{4}|risk adjustment|\bhcc\b|\bradv\b|rate announcement|"
     r"advance notice|chart review", "YPF", "hcc denials"),
    (r"conditions? of participation|\b482\.\d+|\bqapi\b|hospital condition", "Q", "quality"),
    (r"obstetric|maternity|maternal|pregnan|labor and delivery|\blabor\b|birth|newborn|neonat|prenatal|"
     r"antepartum|postpartum|cesarean|midwi|perinatal|\bpc-0[1-7]\b", "", "births"),
    (r"icd-?10|diagnosis codes?|procedure codes?|code sets?|coding guidelines|\bcoding\b", "FP", "inpatient outpatient profee"),
    (r"\bcpt\b|hcpcs|category iii|\bpla\b|modifier", "PF", "profee outpatient"),
    (r"\bncci\b|procedure[- ]to[- ]procedure|\bptp\b|medically unlikely|\bmues?\b|claim edits?|bundl", "PF", "profee outpatient"),
    (r"quality|\becqms?\b|\bpsi\b|hacrp|hospital-acquired|readmission|mortality|value-based|star rating|"
     r"\bsep-1\b|measure|qrda|care compare|severe maternal morbidity|\bsmm\b|birthing-friendly", "Q", "quality"),
    (r"sepsis", "FC", "inpatient denials"),
    (r"denial|appeal|prior auth|pre-?payment review|itemized bill|\baudit|program integrity|recovery audit|"
     r"clinical validation|reconsideration|dispute|referral requirement", "FYC", "denials"),
    (r"observation|two-midnight|patient status", "F", "status"),
    (r"emergency department|\bed visits?\b|emergency services", "FP", "emergency"),
    (r"birth certificate|vital records|fetal death|death certificate|\bbfdr\b|ncdave|\bebrs\b|\bedrs\b|nvss", "V",
     "births crossrecord"),
    (r"documentation|\bquer(y|ies)\b|\bcdi\b", "C", "inpatient"),
    (r"discharge data|state file|hospital discharge", "Q", "crossrecord"),
    (r"reimbursement policy|payment policy|fee schedule|rate (increase|reduction|notice|update)|base rate|"
     r"reimbursement", "Y", "denials"),
]
_COMPILED = [(re.compile(p, re.I), a, m.split()) for p, a, m in _RULES]


def classify(*texts: str | None, default_affects: str = "", default_modules: tuple[str, ...] = ()) -> tuple[list[str], list[str]]:
    blob = " ".join(t for t in texts if t)
    letters, modules = set(default_affects), set(default_modules)
    for rx, a, m in _COMPILED:
        if rx.search(blob):
            letters.update(a)
            modules.update(m)
    return ([x for x in AFFECTS if x in letters], [x for x in MODULES if x in modules])


FAMILY_DEFAULTS = {"payers": ("Y", ()), "state": ("", ()), "quality": ("Q", ("quality",)),
                   "clinical": ("C", ()), "code_sets": ("", ()), "federal": ("", ())}


def classify_for(family: str, *texts: str | None) -> tuple[list[str], list[str]]:
    letters, modules = FAMILY_DEFAULTS.get(family, ("", ()))
    return classify(*texts, default_affects=letters, default_modules=modules)

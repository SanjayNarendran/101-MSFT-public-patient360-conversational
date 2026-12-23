"""Which payer, and which of its plans, a payer's bulletin is about, so its impact counts only their patients.

SCOPES maps a bulletin's source to the payer that publishes it and the plans its bulletins can name. The first plan
whose words appear in the item's title narrows the payer to that plan. The ids are checked against the profile's
payer list (the payer table): a plan the system doesn't contract with is counted as nothing, with a note, never as
the whole system.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import duckdb


@dataclass(frozen=True)
class Plan:
    pattern: str           # words in the item's title that name the plan
    label: str
    ids: tuple[str, ...]   # payer ids in the profile; an id the profile doesn't have counts as no payer


@dataclass(frozen=True)
class Scope:
    label: str
    ids: tuple[str, ...]
    slug: str              # how the registry's payer rules name this payer (payer-<slug>-..., policy-<slug>-...)
    plans: tuple[Plan, ...] = ()


NC_MEDICAID = ("nc-medicaid-direct", "nc-amerihealth", "nc-cch", "nc-healthy-blue", "nc-uhc-community", "nc-wellcare")
_NCM = Scope("NC Medicaid (Medicaid Direct and the health plans)", NC_MEDICAID, "ncmedicaid", (
    Plan(r"medicaid direct|fee[- ]for[- ]service|nctracks", "NC Medicaid Direct", ("nc-medicaid-direct",)),))

SCOPES: dict[str, Scope] = {
    "bcbsnc-index": Scope("Blue Cross NC", ("bcbsnc",), "bcbsnc", (
        Plan(r"experience health", "Experience Health, a Blue Cross NC Medicare Advantage plan",
             ("bcbsnc-experience-health",)),
        Plan(r"medicare advantage|blue medicare|\bmedicare\b", "Blue Cross NC Medicare Advantage",
             ("bcbsnc-medicare-advantage",)),
        Plan(r"healthy blue|medicaid", "Healthy Blue NC", ("nc-healthy-blue",)),
        Plan(r"commercial", "Blue Cross NC commercial plans", ("bcbsnc",)))),
    "uhc-sitemap": Scope("UnitedHealthcare", ("uhc", "ma-uhc", "nc-uhc-community"), "uhc", (
        Plan(r"community plan|medicaid", "UnitedHealthcare Community Plan of North Carolina", ("nc-uhc-community",)),
        Plan(r"medicare", "UnitedHealthcare Medicare Advantage", ("ma-uhc",)),
        Plan(r"commercial", "UnitedHealthcare commercial plans", ("uhc",)))),
    "aetna-olu": Scope("Aetna", ("aetna", "ma-aetna"), "aetna", (
        Plan(r"medicare", "Aetna Medicare Advantage", ("ma-aetna",)),
        Plan(r"commercial", "Aetna commercial plans", ("aetna",)))),
    "cigna-wp": Scope("Cigna", ("cigna",), "cigna", (
        Plan(r"medicare", "Cigna Medicare Advantage", ("cigna-medicare-advantage",)),)),
    "cch-newsroom": Scope("Carolina Complete Health", ("nc-cch",), "cch"),
    "cch-sepsis-policy": Scope("Carolina Complete Health", ("nc-cch",), "cch"),
    "amerihealth-nc": Scope("AmeriHealth Caritas North Carolina", ("nc-amerihealth",), "amerihealth"),
    "healthy-blue-nc": Scope("Healthy Blue NC", ("nc-healthy-blue",), "healthyblue"),
    "alliance-updates": Scope("Alliance Health (a Tailored Plan)", ("alliance-health",), "alliance"),
    "trillium-updates": Scope("Trillium Health Resources (a Tailored Plan)", ("trillium",), "trillium"),
    "ncm-rss-hospital": _NCM, "ncm-rss-all": _NCM, "ncm-rss-physicians": _NCM, "ncm-rss-nurse-midwives": _NCM,
    "ncm-blog": _NCM, "ncm-proposed-policies": _NCM, "nc-fee-schedules": _NCM,
    "nctracks": Scope("NC Medicaid Direct", ("nc-medicaid-direct",), "ncmedicaid"),
}

# Sources that speak for Medicare itself; the registry names its rules payer-medicare-...
MEDICARE_SLUG_SOURCES = {"cms-enforcement-letter", "fr-documents", "cms-newsroom", "cms-mln-connects"}


def scope_for(source_id: str | None) -> Scope | None:
    return SCOPES.get(source_id or "")


def slug_for(source_id: str | None) -> str | None:
    s = scope_for(source_id)
    if s is not None:
        return s.slug
    return "medicare" if source_id in MEDICARE_SLUG_SOURCES else None


def resolve(con, source_id: str | None, title: str | None) -> dict | None:
    """The payers an item from this source counts: {label, ids, missing, plan}; None when the source isn't a payer's."""
    scope = scope_for(source_id)
    if scope is None:
        return None
    plan = next((p for p in scope.plans if re.search(p.pattern, title or "", re.I)), None)
    label, wanted = (plan.label, plan.ids) if plan else (scope.label, scope.ids)
    try:
        known = {r[0] for r in con.execute("SELECT payer_id FROM payer").fetchall()}
    except duckdb.Error:   # no payer table yet: nothing is known
        known = set()
    return {"label": label, "plan": plan.label if plan else None, "ids": [i for i in wanted if i in known],
            "missing": [i for i in wanted if i not in known]}

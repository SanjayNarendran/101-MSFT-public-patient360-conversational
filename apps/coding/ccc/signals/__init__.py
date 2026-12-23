"""Signals: versioned clinical criteria as data (rules of kind 'signal'), evaluated over structured data. They produce
indicators only: a signal can start a query, never a code.

    from ccc import signals
    signals.evaluate(evidence)        -> met signals (plus HELLP-style rule-outs and treatment timeliness)
    signals.evaluate_all(evidence)    -> every criterion that applied, met or not
    signals.sofa(evidence_bundle)     -> SOFA by system with the baseline and the rise
    signals.seed(con)                 -> write the criteria into the rules registry (idempotent)

`evidence` is a bundle from ccc.evidence.load or SPEC 3.4-shaped rows ({"encounter", "flowsheet", "lab", "mar",
"orders", "notes"}), as the accuracy lab passes for the challenge cases.
"""
from __future__ import annotations

from ccc import db

from .criteria import BY_RULE, CRITERIA, SOURCES
from .engine import evaluate, evaluate_all, sofa

OWNER = "CDI"
APPROVER = "Clinical documentation committee (Simulated)"

__all__ = ["BY_RULE", "CRITERIA", "SOURCES", "evaluate", "evaluate_all", "seed", "sofa"]


def seed(con=None) -> dict:
    """Write every criterion as a rule (kind 'signal') with a live version linked to its source's version row."""
    from ccc import rules  # noqa: PLC0415

    counts = {"versions": 0, "rules": 0}
    with db.use(con, write=True) as c:
        for vid, s in SOURCES.items():
            cur = rules.get_version(vid, c)
            fields = {"family": "signal_criteria", "label": s["label"], "valid_from": s["published_on"],
                      "published_on": s["published_on"]}
            if not (cur and cur.get("source_url")):
                fields["source_url"] = s["url"]
            if not (cur and cur.get("notes")):
                fields["notes"] = s["citation"]
            rules.add_version(vid, con=c, **fields)
            counts["versions"] += 1
        for crit in CRITERIA:
            src = SOURCES[crit["source"]]
            rules.add_rule(crit["rule_id"], "signal", crit["module"], crit["title"], OWNER, src["citation"], con=c)
            body = {**crit["body"], "concept": crit.get("concept"), "produces": "indicators only",
                    "citation": {"text": src["citation"], "url": src["url"]}}
            rules.add_rule_version(crit["rule_id"], crit["version"], crit["source"], body, status="live",
                                   change_note="First version in the registry.", approved_by=APPROVER, con=c)
            counts["rules"] += 1
    return counts

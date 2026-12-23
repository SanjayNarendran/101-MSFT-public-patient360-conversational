"""Bring the finding text an action copied when it was drafted up to date with the finding rows, without redrafting.

An action keeps what its findings said at drafting time in a few places: the receipt's inputs (the evidence labels),
its rule entries and its "decided" line, an appeal's support lines and the letter that lists them, and the summaries
of the three drafts that quote a finding (a quality fix for a measure the drafter has no words for, a birth certificate
amendment for an item the worksheet map doesn't know, a hold for a status review). When the engines reword findings
in place (same ids, dollars and statuses), refresh() rewrites those copies from the current rows. A quality fix that
hasn't gone to CMS also takes its measure's name from the current rule entry.

It also names each action's payer as its claims do (Clarity's PAYOR_NAME, the payer's name in the coding DB) where a
drafter wrote the payer's short name into a sentence of its own (the recovery, the wait for adjudication, an appeal's
summary and portal) or its id into an unsent 837's NM1*PR. A finding's or a rule's wording is left as written. An
unsent professional replacement or void also takes the place of service its lines were performed in (the engines'
code lines) into its payload and its 837's CLM05-1 and SV105, the way the drafter writes them now.

Ids, states, tiers, events, timestamps, attempts, dollars and whatever already went to another system stay as they
are. Text a model drafted can only change with a redraft, so it is counted and left alone; so is an action whose
finding rows are gone (its payer's name is still brought up to date).
"""
from __future__ import annotations

import collections
import json
import re
from typing import Any

from ccc import db, rules
from ccc.actions import context, drafters, formats, policy, store
from ccc.actions import findings as F

# Rule entries a drafter adds to the ones its findings cite, with their titles.
EXTRA_TITLES = {"X12-837I": drafters.X12_TITLE, "X12-837P": drafters.X12_TITLE,
                rules.QUERY_RULE_ID: drafters.QUERY_TITLE, policy.RISK_RULE["rule_id"]: policy.RISK_RULE["title"]}
# Kinds whose "decided" line is the drafter's own sentence rather than a finding's.
OWN_DECIDED = {"claim_hold", "cdi_query", "birth_certificate_correction", "appeal"}
# States in which nothing has gone to the target system yet.
UNSENT = {"drafted", "approved", "withdrawn"}
FIELDS = ("inputs", "rule_versions", "decided", "summary", "support", "letter", "measure", "payer", "place_of_service")
# Where the drafters put the payer's name in their own sentences: (before, after), around the name.
PAYER_SPOTS = (("; ", " recovers "), ("; ", " pays "), (", once ", " adjudicates claim "), ("^", " hasn't adjudicated "),
               ("^", r" paid \d+% of the "), (r"\. ", r" paid \d+% of the "), (", and ", r" paid \d+% of the "),
               ("in case ", " denies the claim"), ("^Appeal ", "'s payment of "), (" to ", ": the chart"),
               (" to ", " with "), ("^", r" provider portal \(simulated\)$"))


def rule_entries(a: dict, fs: list[dict]) -> list[dict]:
    """The rule entries of the action's findings as they are now, then the ones its drafter added."""
    stored = (a.get("receipt") or {}).get("rule_versions") or []
    pol = ((a.get("payload") or {}).get("policy") or {}) if a.get("kind") == "appeal" else {}
    extras, risk = [], []
    for r in stored:
        rid = r.get("rule_id")
        if rid == policy.RISK_RULE["rule_id"]:
            risk = [dict(policy.RISK_RULE)]
        elif rid in EXTRA_TITLES:
            extras.append({**r, "title": r.get("title") or EXTRA_TITLES[rid]})
        elif pol and rid == pol.get("rule_id"):
            extras.append({**r, "title": r.get("title") or pol.get("title")})
    return [*drafters._rule_versions(fs, extras), *risk]


def _letter(letter: str, old: list[str], new: list[str]) -> str:
    """The letter with its support lines (`- <summary>` under the support heading) rewritten."""
    lines = letter.split("\n")
    try:
        at = lines.index(drafters.SUPPORT_HEAD) + 1
    except ValueError:
        return letter
    n = 0
    while at + n < len(lines) and lines[at + n].startswith("- ") and n < len(old):
        n += 1
    return "\n".join([*lines[:at], *[f"- {s}" for s in new], *lines[at + n:]])


def summary_of(a: dict, fs: list[dict]) -> str | None:
    """The summary again, for the drafts whose summary quotes a finding; None when it quotes none."""
    s, p, kind = a.get("summary") or "", a.get("payload") or {}, a.get("kind")
    if not fs:
        return None
    if kind == "quality_fix" and s.startswith(drafters.quality_generic_summary(p.get("measure") or "", None)[:-1]):
        return drafters.quality_generic_summary(p.get("measure") or "", fs[0])
    if kind == "birth_certificate_correction" and not p.get("field") and drafters.AMEND_FILED in s:
        head = s.split(drafters.AMEND_FILED)[0] + drafters.AMEND_FILED
        return head + drafters.amend_what(fs[0])
    if kind == "claim_hold" and p.get("hold_reason") == "status review" and drafters.STATUS_UNTIL in s:
        why = (fs[0].get("summary") or "").strip()
        head = s.split(drafters.STATUS_UNTIL)[0] + drafters.STATUS_UNTIL
        return f"{head} {why}" if why else head
    return None


def refreshed(a: dict, fs: list[dict], ctx: context.Context | None) -> dict[str, Any]:
    """The fields of one action whose copied finding text is out of date: {field: new value}."""
    out: dict[str, Any] = {}
    rec, p = a.get("receipt") or {}, a.get("payload") or {}
    rv = rule_entries(a, fs)
    if rv != (rec.get("rule_versions") or []):
        out["rule_versions"] = rv
    if a.get("origin") == "build":
        if ctx is not None:
            inputs = drafters._inputs(fs, ctx)
            if inputs != rec.get("inputs"):
                out["inputs"] = inputs
        if a.get("kind") not in OWN_DECIDED and rec.get("decided"):
            decided = drafters._decided(fs, rec["decided"])
            if decided != rec["decided"]:
                out["decided"] = decided
        s = summary_of(a, fs)
        if s is not None and s != a.get("summary"):
            out["summary"] = s
        if a.get("kind") == "quality_fix" and p.get("measure") == "eCQM" and a.get("state") in UNSENT:
            # Drafted when the finding cited its measure by a key the drafter didn't read; the rule entry names it now.
            names = drafters.measures_of(fs[0])
            if names:
                qrda = dict(p["qrda"]) if isinstance(p.get("qrda"), dict) else {}
                if qrda:
                    qrda["measures"] = names
                out["measure"] = {"measure": names[0], "measure_effect": drafters.measure_effect(fs[0], names[0]),
                                  "qrda": qrda or p.get("qrda")}
                if s is not None:
                    out["summary"] = drafters.quality_generic_summary(names[0], fs[0])
        if a.get("kind") == "appeal" and p.get("support") and a.get("state") in UNSENT:
            by = {f["finding_id"]: f for f in fs}
            support = [{**x, "summary": (by.get(x.get("finding_id")) or {}).get("summary") or x.get("summary")}
                       for x in p["support"]]
            if support != p["support"]:
                out["support"] = support
                letter = _letter(p.get("letter") or "", [x.get("summary") for x in p["support"][:4]],
                                 [x["summary"] for x in support[:4]])
                if letter != p.get("letter"):
                    out["letter"] = letter
    return out


def _named(text: Any, short: str, full: str) -> Any:
    if not isinstance(text, str) or short not in text:
        return text
    for before, after in PAYER_SPOTS:
        text = re.sub(f"({before}){re.escape(short)}(?={after})", lambda m: m.group(1) + full, text)
    return text


def payer_named(a: dict, payer: dict | None) -> dict[str, Any]:
    """{field: new value} for the action's own sentences that name its payer by the short name, and an unsent 837
    whose NM1*PR names it by its id."""
    full, short, pid = (payer or {}).get("name"), (payer or {}).get("short"), a.get("payer_id")
    if not full or not pid:
        return {}
    out: dict[str, Any] = {}
    p, rec = a.get("payload") or {}, a.get("receipt") or {}
    if short and short != full:
        s = _named(a.get("summary"), short, full)
        if s != a.get("summary"):
            out["summary"] = s
        for k in ("recovery", "waits_for_payer_number", "portal"):
            v = _named(p.get(k), short, full)
            if v != p.get(k):
                out.setdefault("payload", {})[k] = v
        checks = [{**c, "label": _named(c.get("label"), short, full)} if isinstance(c, dict) else c
                  for c in rec.get("checks") or []]
        if checks != (rec.get("checks") or []):
            out["checks"] = checks
    if a.get("kind") in ("replacement_claim", "void_claim"):
        if a.get("state") in UNSENT and isinstance(p.get("x12"), str):
            ident = re.escape(str(pid).upper())
            x12 = re.sub(f"NM1\\*PR\\*2\\*{ident}(?=\\*{{5}}PI\\*{ident}~)", f"NM1*PR*2*{full.upper()}", p["x12"])
            if x12 != p["x12"]:
                out.setdefault("payload", {})["x12"] = x12
        if p.get("payer") != full:
            # What a reversal's own 837 names the payer by.
            out.setdefault("payload", {})["payer"] = full
    return out


def placed(a: dict, fs: list[dict], ctx: context.Context | None) -> dict[str, Any]:
    """{payload field: value} for an unsent professional replacement or void whose 837 doesn't say where its lines were
    performed: the claim's and each line's place of service, and the 837 with CLM05-1 and SV105 set from them. Only
    when the drafter, given the findings as they are now, writes the same lines as the stored ones."""
    p = a.get("payload") or {}
    if ctx is None or a.get("kind") not in ("replacement_claim", "void_claim") or a.get("state") not in UNSENT \
            or (p.get("claim_kind") or "837P") != "837P" or not isinstance(p.get("x12"), str):
        return {}
    claim = next((c for c in ctx.claims if c.get("claim_id") == p.get("original_claim_id")), None)
    if claim is None:
        return {}
    lines, removed, _ = drafters._corrected_lines(ctx, claim, fs)
    stored = p.get("lines") or []
    if [ln["code"] for ln in lines] != [ln.get("code") for ln in stored]:
        return {}
    pos = drafters.claim_place_of_service(ctx, lines, removed)
    new_lines = [{**old, "place_of_service": ln["place_of_service"]} for old, ln in zip(stored, lines, strict=True)]
    out: dict[str, Any] = {}
    if p.get("place_of_service") != pos:
        out["place_of_service"] = pos
    if new_lines != stored:
        out["lines"] = new_lines
    x12 = formats.place_x12(p["x12"], pos, new_lines)
    if x12 != p["x12"]:
        out["x12"] = x12
    return out


def refresh(con, dry_run: bool = False) -> dict:
    """Rewrite every action's copied finding text from the finding rows as they are now. Returns what changed."""
    acts = [store._parse(r) for r in db.rows(
        "SELECT action_id, kind, origin, state, csn, payer_id, finding_ids, summary, payload, receipt FROM action "
        "ORDER BY action_id", con=con)]
    payers = {r["payer_id"]: r for r in db.rows("SELECT payer_id, name, short FROM payer", con=con)} \
        if "payer" in db.tables(con) else {}
    byid = F.load_by_ids(con, [fid for a in acts for fid in a.get("finding_ids") or []])
    csns = sorted({str(a["csn"]) for a in acts if a.get("csn") is not None and a.get("origin") == "build"})
    ctxs: dict[str, context.Context] = {}
    for i in range(0, len(csns), 2000):
        ctxs.update(context.load_many(csns[i:i + 2000], con))
    fields: collections.Counter = collections.Counter()
    rows, missing, model_text = [], [], []
    for a in acts:
        ids = a.get("finding_ids") or []
        fs = [byid[i] for i in ids if i in byid]
        new: dict[str, Any] = {}
        if len(fs) < len(ids):
            missing.append(a["action_id"])
        else:
            if (a.get("receipt") or {}).get("model"):
                model_text.append(a["action_id"])
            new = refreshed(a, fs, ctxs.get(str(a.get("csn"))))
        named = payer_named({**a, "summary": new.get("summary", a.get("summary"))}, payers.get(a.get("payer_id")))
        place = {} if len(fs) < len(ids) else placed(
            {**a, "payload": {**(a.get("payload") or {}), **(named.get("payload") or {})}}, fs,
            ctxs.get(str(a.get("csn"))))
        if not new and not named and not place:
            continue
        fields.update(list(new) + (["payer"] if named else []) + (["place_of_service"] if place else []))
        rec, p = dict(a.get("receipt") or {}), dict(a.get("payload") or {})
        for k in ("inputs", "rule_versions", "decided"):
            if k in new:
                rec[k] = new[k]
        for k in ("support", "letter"):
            if k in new:
                p[k] = new[k]
        p.update(new.get("measure") or {})
        p.update(named.get("payload") or {})
        p.update(place)
        if "checks" in named:
            rec["checks"] = named["checks"]
        rows.append({"action_id": a["action_id"], "summary": named.get("summary", new.get("summary", a.get("summary"))),
                     "payload": json.dumps(db.jsonable(p)), "receipt": json.dumps(db.jsonable(rec))})
    if rows and not dry_run:
        db.upsert("action", rows, key="action_id", con=con)
    return {"actions": len(acts), "changed": len(rows), "fields": {k: fields[k] for k in FIELDS if fields[k]},
            "missing_findings": missing, "model_text": model_text, "dry_run": dry_run}

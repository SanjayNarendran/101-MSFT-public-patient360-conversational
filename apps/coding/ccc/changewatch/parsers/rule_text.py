"""Facts read from the full text of a final rule: the sentences that state them, verbatim, found by fixed patterns.

    opps_rule_text   CMS's hospital outpatient (OPPS/ASC) final rules for this year and later, from the Federal
                     Register API. Each new rule's full text (its raw_text_url, or the same file the reference build
                     already downloaded) gives the rule's item the sentence that sets the conversion factor, and the
                     340B remedy offset an item of its own.

The rule's own item keeps the metadata the Federal Register documents parser gives it, so the two sources never undo
each other; this source only brings the quote (and the figures, kept in the item's history).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import urlencode

from ccc import paths

from ..dates import parse_date
from ..normalize import canonical_json, sha256
from . import Candidate, Ctx, ParseResult, parser
from .federal import CMS, kind_for, lifecycle_for, short_title

FIELDS = ["document_number", "title", "type", "action", "publication_date", "effective_on", "html_url",
          "raw_text_url", "docket_ids", "regulation_id_numbers"]
_OPPS = re.compile(r"Hospital Outpatient Prospective Payment and Ambulatory Surgical Center Payment Systems", re.I)

_CF = re.compile(r"For CY (\d{4}), we are using a conversion factor of \$([\d.]+) in the calculation of the national "
                 r"unadjusted payment rates.{0,1500}?conversion factor for CY \1 of \$\2\.")
_PRIOR_CF = re.compile(r"final conversion factor for CY (\d{4}) of \$([\d.]+) and a CY (\d{4}) conversion factor of "
                       r"\$([\d.]+)")
_FEE = re.compile(r"OPD fee schedule increase factor for the CY (\d{4}) OPPS is ([\d.]+) percent")
_BN_340B = re.compile(r"budget neutrality adjustment of ([\d.]+) for the final 340B-drug payment adjustment")
_REMEDY = re.compile(r"Under the final 340B remedy offset, payments for services at hospitals subject to the 340B "
                     r"remedy offset will be reduced by ([\d.]+) percentage points?\.")
_REMEDY_COST = re.compile(r"the 340B remedy offset is estimated to reduce payments by \$([\d.]+) billion in CY (\d{4})")


def flat(text: str) -> str:
    """The rule as one line of text: the HTML wrapper and page markers dropped, whitespace collapsed."""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[\[Page \d+\]\]", " ", text)
    return " ".join(text.split())


def opps_facts(text: str) -> dict:
    """What an OPPS final rule states about its conversion factor and the 340B remedy offset, with the sentences."""
    t = flat(text)
    out: dict = {}
    if m := _CF.search(t):
        out["cf"] = {"year": int(m[1]), "value": float(m[2]), "quote": m[0]}
    if (m := _PRIOR_CF.search(t)) and out.get("cf") and int(m[3]) == out["cf"]["year"]:
        out["prior_cf"] = {"year": int(m[1]), "value": float(m[2])}
    if m := _FEE.search(t):
        out["fee_schedule_increase_percent"] = float(m[2])
    if m := _BN_340B.search(t):
        out["budget_neutrality_340b"] = float(m[1])
    if m := _REMEDY.search(t):
        out["remedy"] = {"points": float(m[1]), "quote": m[0]}
        if c := _REMEDY_COST.search(t):
            out["remedy"]["billions"] = float(c[1])
    if out.get("cf") and out.get("prior_cf"):
        out["cf_change_percent"] = round((out["cf"]["value"] / out["prior_cf"]["value"] - 1) * 100, 1)
    return out


def reference_copy(url: str | None) -> str | None:
    """The text the reference build already downloaded from this URL, when its file is still the one it recorded."""
    try:
        manifest = json.loads((paths.REF / "MANIFEST.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entries = manifest if isinstance(manifest, list) else manifest.get("files") or manifest.get("entries") or []
    for e in entries:
        if isinstance(e, dict) and url and e.get("url") == url and e.get("path"):
            p = paths.REF / e["path"]
            try:
                raw = p.read_bytes()
            except OSError:
                return None
            if e.get("sha256") and sha256(raw) != e["sha256"]:
                return None
            return raw.decode("utf-8", errors="replace")
    return None


def is_opps_final(doc: dict, today: dt.date) -> bool:
    eff = parse_date(doc.get("effective_on"))
    return bool(_OPPS.search(doc.get("title") or "")) and kind_for(doc) == "final" and bool(eff) and \
        eff.year >= today.year


@parser("opps_rule_text")
def opps_rule_text(ctx: Ctx) -> ParseResult:
    since = ctx.today - dt.timedelta(days=int(ctx.source.config.get("lookback_days", 400)))
    params = [("conditions[agencies][]", CMS), ("conditions[type][]", "RULE"),
              ("conditions[term]", '"Hospital Outpatient Prospective Payment"'),
              ("conditions[publication_date][gte]", since.isoformat()), ("per_page", "20"), ("order", "newest")] + \
        [("fields[]", f) for f in FIELDS]
    r = ctx.get(f"{ctx.source.url}?{urlencode(params)}")
    docs = [d for d in r.json().get("results") or [] if is_opps_final(d, ctx.today)]
    read = dict(ctx.prev.get("read") or {})
    texts: dict[str, str] = {}
    for d in docs:
        num = str(d["document_number"])
        if num not in read and d.get("raw_text_url"):
            texts[num] = reference_copy(d["raw_text_url"]) or ctx.get(d["raw_text_url"], conditional=False,
                                                                      timeout=120).text
    return parse_rules(docs, texts, read, r.content)


def parse_rules(docs: list[dict], texts: dict[str, str], read: dict, raw: bytes = b"") -> ParseResult:
    read = dict(read)
    for num, text in texts.items():
        read[num] = {"sha256": sha256(text), "facts": opps_facts(text)}
    items: list[Candidate] = []
    notes: list[str] = []
    for d in docs:
        num = str(d["document_number"])
        facts = (read.get(num) or {}).get("facts") or {}
        if num in read and not facts.get("cf"):
            notes.append(f"FR {num}: no conversion factor sentence in the rule text.")
        items += opps_candidates(d, facts)
    normalized = canonical_json({"documents": [{k: d.get(k) for k in FIELDS} for d in docs],
                                 "facts": {n: v.get("facts") for n, v in sorted(read.items())}})
    return ParseResult(raw=raw, normalized=normalized, items=items, state={"read": read}, notes=notes,
                       content_type="application/json")


def opps_candidates(doc: dict, facts: dict) -> list[Candidate]:
    num = str(doc["document_number"])
    published, effective = parse_date(doc.get("publication_date")), parse_date(doc.get("effective_on"))
    life, url = lifecycle_for(doc), doc.get("html_url")
    out: list[Candidate] = []
    if cf := facts.get("cf"):
        figures = {"conversion_factor": cf["value"], "year": cf["year"]}
        for k in ("cf_change_percent", "fee_schedule_increase_percent", "budget_neutrality_340b"):
            if k in facts:
                figures[k] = facts[k]
        if facts.get("prior_cf"):
            figures["prior_conversion_factor"] = facts["prior_cf"]["value"]
        out.append(Candidate(item_id=f"fr-{num.lower()}", title=short_title(doc), kind=kind_for(doc),
                             published_on=published, effective_on=effective, url=url, quote=cf["quote"],
                             lifecycle_id=life, fields={"document_number": num, "figures": figures}))
    if rem := facts.get("remedy"):
        year = (cf or {}).get("year") or (effective.year if effective else None)
        if year:
            pts = f"{rem['points']:g}"
            summary = (f"Hospitals subject to the 340B remedy offset (the rule's Addendum R) are paid {pts} "
                       f"percentage points less under the CY{year} OPPS.")
            if rem.get("billions"):
                summary += f" CMS estimates the offset at ${rem['billions']:g} billion for CY{year}."
            out.append(Candidate(
                item_id=f"opps-340b-remedy-cy{year}", title=f"CY{year} 340B remedy offset of {pts} points at "
                f"hospitals on Addendum R", kind="final", published_on=published, effective_on=dt.date(year, 1, 1),
                url=url, affects=["F"], modules=["outpatient", "emergency"], summary=summary, quote=rem["quote"],
                lifecycle_id=life, impact={"calc": "opps_remedy", "params": {"year": year}},
                fields={"document_number": num, "points": rem["points"], "billions": rem.get("billions")}))
    return out

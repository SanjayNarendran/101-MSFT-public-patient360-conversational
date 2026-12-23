"""Why each finding was raised, what it rests on, how it was found and whether it is critical (DEMO.md).

annotate(res) adds to every finding the engines made:
- critical (bool), critical_reasons (tokens: payment, unsupported, quality, deadline, missed_hcc) and
  critical_reasons_text (one plain sentence per token, in the same order);
- why: two or three plain sentences a clinician or an IT analyst can follow;
- citations: the rules it rests on (coding guideline, payer policy, CMS rule, clinical criteria, each with its rule id,
  version, registry title, source URL and the command center's library link) and the evidence (note quotes with the
  note id and character span, transcript turns, lab results, vitals, medications, orders and claim lines);
- found_by: {path, model, prompt_version, rules, checks, text}. path is "rules" (structured data, edits, grouping or a
  payer policy, or the deterministic sentence rules over the notes), "ai_reader+rules" (the AI reader quoted the
  provider's words and the rules engine coded them), "indicator" (labs, vitals or statements that only start a query)
  or "transcript" (the recording check: the visit's recording states a codable fact its signed notes leave out or
  record differently; ai_reader then says whether the AI reader's reading of the recording corroborates it).
"""
from __future__ import annotations

import datetime as dt
import os
import re

from ccc import refdata
from ccc.evidence import LAB_LABELS, VITAL_LABELS

from .util import dotted, mid_sentence, money

CCC_BASE = os.environ.get("CCC_BASE_URL", "http://127.0.0.1:8774").rstrip("/")
TOKENS = ("payment", "unsupported", "quality", "deadline", "missed_hcc")
URL = re.compile(r"https?://\S+[^\s.,;)]")
SECTION = re.compile(r"Section [IVX]+(?:\.[A-Z](?:\.\d+(?:\.[a-z](?:\.\d+)?)?)?)?|Appendix [A-Z]|Chapter [IVX\d]+")
MEASURES = {"pc02": "PC-02 cesarean birth", "pc07": "PC-07 severe obstetric complications",
            "pc08": "PC-08 timely treatment of severe hypertension", "psi": "PSI 90 patient safety", "hac": "HAC"}
NO_EFFECT = re.compile(r"^\s*(?:no (?:effect|change)|none\b|unchanged)", re.I)
CLAIM_REFS = ("account_dx", "account_px", "charge", "claim", "remit", "hsp_account", "pro_charge")
RECORD_REFS = ("ob_delivery", "ob_episode", "birth_certificate", "problem_list", "cdi_query", "code_set")


def library_url(rule_id: str | None) -> str | None:
    return f"{CCC_BASE}/#/library?rule={rule_id}" if rule_id else None


def annotate(res: dict, today: dt.date | None = None) -> None:
    now = res.get("now") or dt.datetime.now()
    today = today or (now.date() if isinstance(now, dt.datetime) else now)
    for f in res["findings"]:
        if f.get("source") == "population":
            continue
        reasons = critical_reasons(f, res, today)
        cites = citations(f, res, reasons)
        u = urgency(f, res)
        if u:
            f["urgency"] = u
            f.setdefault("detail", {})["urgency"] = u
        f["critical"] = bool(reasons)
        f["critical_reasons"] = [k for k, _ in reasons]
        f["critical_reasons_text"] = [t for _, t in reasons]
        f["citations"] = cites
        f["found_by"] = found_by(f, res, cites)
        f["why"] = why(f, res)
        f.setdefault("detail", {}).update({k: f[k] for k in ("critical", "critical_reasons", "critical_reasons_text",
                                                             "citations", "found_by", "why")})


# --- critical --------------------------------------------------------------------------------------------------------
def critical_reasons(f: dict, res: dict, today: dt.date) -> list[tuple[str, str]]:
    ev = res["ev"]
    d = f.get("detail") or {}
    out: list[tuple[str, str]] = []
    delta, risk = f.get("dollars_delta"), f.get("dollars_at_risk")
    if delta and abs(delta) >= 0.005 and f.get("record") == "pro_claim":
        out.append(("payment", f"The allowed amount {'rises' if delta > 0 else 'drops'} by {money(abs(delta))}."))
    elif delta and abs(delta) >= 0.005:
        out.append(("payment", f"The corrected claim pays {money(abs(delta))} {'more' if delta > 0 else 'less'}."))
    elif risk and abs(risk) >= 0.005:
        policy = _policy(f)
        payer = (ev.get("payer") or {}).get("name") or "the payer"
        out.append(("payment", f"Protects {money(abs(risk))} if {payer} reviews the claim"
                               + (f" under {policy}." if policy else ".")))
    t, cf, ct = f.get("type"), f.get("code_from"), f.get("code_to")
    unsupported = None
    if t == "level" and f.get("direction") == "down" and cf:
        unsupported = f"The claim bills visit level {cf}; the note supports {ct}."
    elif t == "sequencing" and cf:
        unsupported = f"The claim lists {dotted(cf)} as the principal diagnosis; the record supports {dotted(ct)}."
    elif t == "poa" and cf and f.get("poa_from") != f.get("poa_to"):
        unsupported = (f"The claim marks {dotted(cf)} present on admission ({f.get('poa_from')}); the record supports "
                       f"{f.get('poa_to')}.")
    elif t in ("coded_unsupported", "invalid_for_setting", "invalid_for_date") and cf:
        unsupported = (f"The claim carries {dotted(cf)}; the record supports {dotted(ct)}." if ct and ct != cf else
                       f"The claim carries {dotted(cf)}, which the record doesn't support.")
    elif t == "record_mismatch" and f.get("record") in ("facility_claim", "pro_claim") and cf and ct and cf != ct:
        unsupported = f"The claim carries {dotted(cf)}; the record supports {dotted(ct)}."
    if unsupported:
        out.append(("unsupported", unsupported))
    q = _quality_moves(f) or _elixhauser(f)
    if q:
        out.append(("quality", q))
    due = _date(d.get("due"))
    if due:
        d.setdefault("due_label", "Birth certificate worksheet due" if f.get("record") == "birth_certificate" else
                     "Correction due")
    if due and today <= due <= today + dt.timedelta(days=7):
        days = (due - today).days
        out.append(("deadline", f"Due {due.day} {due:%B} ({'today' if days == 0 else f'in {days} day' + ('s' if days != 1 else '')})."))

    hcc = _missed_hcc(f, res)
    if hcc:
        out.append(("missed_hcc", hcc))
    return out


def urgency(f: dict, res: dict) -> dict | None:
    """When the claim a finding sits on is about to go out: an internal release target, shown apart from critical
    (it isn't a filing deadline)."""
    ev = res["ev"]
    if f.get("record") != "facility_claim" or f.get("csn") != ev["csn"]:
        return None
    cl = next((c for c in ev.get("claims") or [] if c.get("kind") == "837I" and not c.get("submitted_ts")
               and str(c.get("status") or "").lower() in ("drafted", "pending", "held", "ready")
               and re.search(r"\btonight\b|\btoday\b", str(c.get("note") or ""), re.I)), None)
    if not cl:
        return None
    now = res.get("now") or dt.datetime.now()
    day = now.date() if isinstance(now, dt.datetime) else now
    return {"text": f"Claim {cl['claim_id']} is set to go out tonight; hold it or correct it first.",
            "label": "Goes out tonight", "date": day.isoformat(), "claim_id": cl["claim_id"]}


def _elixhauser(f: dict) -> str | None:
    """A comorbidity flag the correction adds: AHRQ's quality indicator software risk-adjusts with them."""
    q = (f.get("quality") or {}).get("elixhauser")
    if not q or f.get("type") != "documented_not_coded":
        return None
    label = re.sub(r"^adds the |\s*comorbidity flag$", "", str(q))
    return (f"Adds the Elixhauser comorbidity \u201c{label}\u201d, which AHRQ's quality indicator software uses to "
            f"risk-adjust inpatient quality measures.")


def _policy(f: dict) -> str | None:
    for r in f.get("rule_versions") or []:
        if r.get("kind") == "payer_policy" or str(r.get("rule_id") or "").startswith(("CC.PP", "PAYER-", "POLICY-")):
            m = re.search(r"\b[A-Z]{2}\.[A-Z]{2}\.\d+\b", r.get("citation") or r.get("title") or "")
            return f"its policy {m.group(0)}" if m else "its policy"
    return None


def _quality_moves(f: dict) -> str | None:
    if f.get("record") == "birth_certificate":
        return "Corrects the birth certificate, a public vital record."
    q = f.get("quality") or {}
    for key, label in MEASURES.items():
        v = q.get(key)
        if v is None:
            continue
        effect = v.get("effect") or v.get("text") if isinstance(v, dict) else v
        if effect and not NO_EFFECT.match(str(effect)):
            return f"Changes the {label} result."
    return None


def _date(x) -> dt.date | None:
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x)[:10]) if x else None
    except ValueError:
        return None


def _missed_hcc(f: dict, res: dict) -> str | None:
    """A diagnosis that maps to a CMS-HCC (V28) the claims don't already carry, for a risk-adjusted (Medicare
    Advantage) patient."""
    ev = res["ev"]
    if f.get("type") == "hcc_gap":
        return "Leaves out a risk-adjusting (HCC) diagnosis."
    if (ev.get("payer") or {}).get("kind") != "medicare_advantage":
        return None
    if f.get("type") not in ("documented_not_coded", "missing_documentation"):
        return None
    d = f.get("detail") or {}
    cand = [f.get("code_to")] + [a.get("code") for a in (d.get("if_answered") or {}).get("add") or []
                                 if isinstance(a, dict)]
    cand = [c for c in cand if c]
    if not cand:
        return None
    on = res["vctx"].service_date
    billed = {r["code"] for r in ev.get("account_dx") or []}
    for ch in ev.get("pro_charges") or []:
        billed |= {c for c in (ch.get("dx") or []) if isinstance(c, str)}
    have = set()
    for c in billed:
        have |= {h["hcc"] for h in ((_hcc(c, on) or {}).get("hccs") or []) if h.get("in_payment_model", True)}
    for c in cand:
        for h in (_hcc(c, on) or {}).get("hccs") or []:
            if h.get("in_payment_model", True) and h["hcc"] not in have:
                return (f"{dotted(c)} maps to HCC {h['hcc']} ({h.get('label') or 'a payment HCC'}), which this year's "
                        f"claims don't carry yet.")
    return None


def _hcc(code: str, on) -> dict | None:
    try:
        return refdata.hcc_for(code, on)
    except Exception:  # noqa: BLE001 - the HCC tables may not be loaded in a small test database
        return None


# --- citations -------------------------------------------------------------------------------------------------------
ELIXHAUSER_URL = "https://hcup-us.ahrq.gov/toolssoftware/comorbidityicd10/comorbidity_icd10.jsp"


def citations(f: dict, res: dict, reasons: list | None = None) -> list[dict]:
    """The provider's own statement first, then the rules, then the rest of the evidence; recorded conversations come
    last and only as context (codes never come from a recording)."""
    ev = res["ev"]
    notes = {n["note_id"]: n for n in (ev.get("notes") or []) + (ev.get("other_notes") or [])}
    trans = {t["transcript_id"]: t for t in ev.get("transcripts") or []}
    rules_out: list[dict] = []
    seen: set = set()
    out = rules_out
    for r in f.get("rule_versions") or []:
        key = ("rule", r.get("rule_id"), r.get("version"))
        if key in seen or not r.get("rule_id"):
            continue
        seen.add(key)
        m = URL.search(r.get("citation") or "")
        out.append({"kind": _rule_kind(r), "label": r.get("title") or r["rule_id"], "quote": None, "value": None,
                    "detail": re.sub(r"\s*https?://\S+", "", r.get("citation") or "").strip() or None,
                    "rule_id": r["rule_id"], "rule_version": r.get("version"), "rule_title": r.get("title"),
                    "section": r.get("section"), "url": m.group(0) if m else None, "href": library_url(r["rule_id"])})
    if any(k == "quality" and "Elixhauser" in t for k, t in reasons or []):
        from .rulecite import version_on  # noqa: PLC0415

        ex = version_on("AHRQ-ELIXHAUSER", res["vctx"].service_date, res["vctx"].con) or {}
        rules_out.append({"kind": "quality_measure", "label": "AHRQ Elixhauser Comorbidity Software Refined",
                          "quote": None, "value": str((f.get("quality") or {}).get("elixhauser") or ""),
                          "detail": ex.get("citation") or "Comorbidity flags AHRQ's quality indicator software uses "
                                                          "for risk adjustment",
                          "rule_id": ex.get("rule_id"), "rule_version": ex.get("version"), "rule_title": ex.get("title"),
                          "section": None, "url": ex.get("url") or ELIXHAUSER_URL,
                          "href": library_url(ex.get("rule_id"))})
    evid: list[dict] = []
    for e in f.get("evidence") or []:
        c = _evidence_citation(e, notes, trans, ev)
        if not c:
            continue
        key = (c["kind"], c.get("ref"), c.get("span_start"), c.get("quote"))
        if key in seen or _inside(c, evid):
            continue
        seen.add(key)
        if c["kind"] == "transcript":
            c["detail"] = ("The question the next turn answers; codes never come from the recording."
                           if c.get("says") == "question" else
                           "Clinical indicator; codes never come from the recording." if f.get("type") ==
                           "missing_documentation" else "Context only; codes never come from the recording.")
        evid.append(c)
    lead = [c for c in evid if c["kind"] == "note" and e_lead(c)]
    rest = [c for c in evid if c not in lead and c["kind"] != "transcript"]
    talk = [c for c in evid if c["kind"] == "transcript"]
    return lead + rules_out + rest + talk


def _inside(c: dict, kept: list[dict]) -> bool:
    """A note citation whose span lies within one already cited from the same note says nothing new."""
    a, b = c.get("span_start"), c.get("span_end")
    if c["kind"] != "note" or not isinstance(a, int) or not isinstance(b, int):
        return False
    return any(k["kind"] == "note" and k.get("note_id") == c.get("note_id") and isinstance(k.get("span_start"), int)
               and isinstance(k.get("span_end"), int) and k["span_start"] <= a and b <= k["span_end"] for k in kept)


WORD_CUT_STOP = re.compile(r"(?<!\d)\.(?=\s|$)|\n\s*\n")


def _whole_words(text: str, start, end, quote):
    """A quote cut mid-word runs on to the end of its sentence (or word), so it reads as the note wrote it."""
    if not (isinstance(start, int) and isinstance(end, int)) or not 0 < end < len(text):
        return start, end, quote
    mid_word = text[end - 1].isalnum() and text[end].isalnum()
    mid_line = re.match(r"[ \t]+[a-z(]", text[end:end + 3]) is not None and not text[start:end].rstrip().endswith(".")
    if not (mid_word or mid_line):
        return start, end, quote
    stop = WORD_CUT_STOP.search(text, end)
    if stop and stop.start() - end <= 160:
        end = stop.start() + (1 if text[stop.start()] == "." else 0)
    else:
        w = re.compile(r"\W").search(text, end)
        end = w.start() if w else len(text)
    return start, end, text[start:end]


def e_lead(c: dict) -> bool:
    """A provider's statement that supports the code (not an indicator, an unsigned draft or a nursing note)."""
    return c.get("lead", True) and c.get("detail") != "unsigned draft"


def _rule_kind(r: dict) -> str:
    rid, kind = str(r.get("rule_id") or ""), r.get("kind")
    if kind == "payer_policy":
        return "payer_policy"
    if rid.startswith("VITAL"):
        return "vital_records"
    if rid.startswith(("NCCI", "MCE", "MSDRG", "MS-DRG", "ECQM", "STATUS", "HCC", "CODESET", "EM-", "OPPS",
                       "IPPS", "PFS", "CMS")) or kind in ("edit", "status_rule", "pricing_rule", "quality"):
        return "cms_rule"
    return "guideline"


def _evidence_citation(e: dict, notes: dict, trans: dict, ev: dict) -> dict | None:
    ref = str(e.get("ref") or "")
    base = {"ref": ref or None, "quote": None, "value": None, "detail": None}
    if e.get("note_id") or ref.startswith("note:"):
        nid = e.get("note_id") or ref.split(":", 1)[1].split("#")[0]
        n = notes.get(nid) or {}
        quote = e.get("quote")
        start, end = snap(n.get("text") or "", e.get("start"), e.get("end"), quote)
        start, end, quote = _whole_words(n.get("text") or "", start, end, quote)
        lead = e.get("lead", True) and e.get("kind") in ("provider_statement", "lead_statement", None) and bool(
            n.get("provider_documentation"))
        return {**base, "kind": "note", "label": _note_label(n), "quote": quote, "note_id": nid,
                "span_start": start, "span_end": end, "lead": lead,
                "detail": "unsigned draft" if e.get("kind") == "unsigned_draft" else (e.get("label") if not lead else None),
                "time": _iso(n.get("signed_ts") or n.get("service_from"))}
    if ref.startswith("transcript:") or e.get("transcript_id"):
        tid = e.get("transcript_id") or ref.split(":", 1)[1].split("#")[0]
        turn = e.get("turn")
        if turn is None and "#turn:" in ref:
            try:
                turn = int(ref.split("#turn:")[1])
            except ValueError:
                turn = None
        t = trans.get(tid) or {}
        tu = next((x for x in t.get("turns") or [] if x.get("turn") == turn), {})
        who = tu.get("speaker") or e.get("label")
        return {**base, "kind": "transcript", "label": f"{t.get('title') or 'Recorded conversation'}, turn {turn}"
                + (f" ({who})" if who else ""), "quote": e.get("quote") or tu.get("text"), "transcript_id": tid,
                "turn": turn, "time": _iso(tu.get("ts")), "speaker": tu.get("speaker") or e.get("speaker"),
                "role": tu.get("role") or e.get("role"), "says": e.get("says")}
    m = re.match(r"^(lab|flowsheet|mar|orders):([^@]+)@(.+)$", ref)
    if m:
        table, what, when = m.groups()
        kind = {"lab": "lab", "flowsheet": "vital", "mar": "med", "orders": "order"}[table]
        if table == "lab":
            label = LAB_LABELS.get(what, what.replace("_", " ").capitalize())
        elif table == "flowsheet":
            label = VITAL_LABELS.get(what, (what.replace("_", " ").capitalize(),))[0]
        elif table == "mar":
            label = what[:1].upper() + what[1:]
        elif table == "orders" and what == "medication":
            kind, label = "med", e.get("label") or "Medication order"
        else:
            label = f"{what.replace('_', ' ').capitalize()} order"
        value = e.get("value") if e.get("value") is not None else e.get("text")
        out = {**base, "kind": kind, "label": label, "value": None if value is None else str(value),
               "result_ref": f"{table}:{what}@{when}", "time": when, "detail": e.get("text")}
        if e.get("order_id"):
            out["order_id"] = str(e["order_id"])
        return out
    head = ref.split(":", 1)[0]
    if head in CLAIM_REFS:
        return {**base, "kind": "claim", "label": e.get("label") or _claim_label(ref), "value": e.get("value"),
                "detail": e.get("text")}
    if head in RECORD_REFS or e.get("kind") in ("indicator", "record"):
        return {**base, "kind": "record", "label": e.get("label") or head.replace("_", " ").capitalize(),
                "value": None if e.get("value") is None else str(e.get("value")), "quote": e.get("quote"),
                "detail": e.get("text"), **({"url": e["url"]} if e.get("url") else {})}
    if e.get("quote") or e.get("value") is not None:
        return {**base, "kind": "other", "label": e.get("label") or "Record", "quote": e.get("quote"),
                "value": None if e.get("value") is None else str(e.get("value"))}
    return None


def snap(text: str, start, end, quote: str | None) -> tuple:
    """The span exactly over the quote in the note's text: [start, end) such that text[start:end] is the quote. A span a
    character early or short is moved onto the quote nearby; a quote without a span is looked up in the note."""
    if not quote or not text:
        return start, end
    q = quote.strip()
    if isinstance(start, int) and isinstance(end, int) and text[start:end] == q:
        return start, end
    pat = re.compile(r"\s+".join(re.escape(w) for w in q.split()), re.I)
    near = start if isinstance(start, int) else 0
    hits = list(pat.finditer(text))
    if not hits:
        return start, end
    best = min(hits, key=lambda m: abs(m.start() - near))
    return best.start(), best.end()


def _claim_label(ref: str) -> str:
    head, _, rest = ref.partition(":")
    return {"account_dx": "Diagnosis on the hospital claim", "account_px": "Procedure on the hospital claim",
            "charge": "Professional charge", "pro_charge": "Professional charge", "claim": "Claim",
            "remit": "Payment advice", "hsp_account": "Hospital account"}.get(head, "Claim") + (
        (f", account {rest.split('#')[0]}, line {rest.split('#')[1]}" if "#" in rest else f" {rest}") if rest else "")


def _note_label(n: dict) -> str:
    title = n.get("title") or "Note"
    who = _who(n.get("author") or {})
    when = n.get("signed_ts") or n.get("service_from")
    signed = "signed" if n.get("signed_ts") and not n.get("pending_signature") else "not yet signed"
    w = f", {signed} {when.month}/{when.day}" if isinstance(when, dt.datetime) and signed == "signed" else \
        (", not yet signed" if signed != "signed" else "")
    return f"{title}{', ' + who if who else ''}{w}"


def _who(author: dict) -> str | None:
    name = str(author.get("name") or "").strip()
    if not name:
        return None
    cred = str(author.get("credential") or "").upper()
    base = name.split(",")[0].strip()
    last = base.split()[-1] if base else ""
    return f"Dr. {last}" if cred in ("MD", "DO") or re.search(r",\s*(MD|DO)\b", name) else base


def _iso(x) -> str | None:
    return x.isoformat(timespec="seconds") if isinstance(x, dt.datetime) else (str(x) if x else None)


# --- how it was found ------------------------------------------------------------------------------------------------
def found_by(f: dict, res: dict, cites: list[dict]) -> dict:
    pa = res.get("path_a") or {}
    ai = bool(pa.get("available")) and (any(e.get("path") == "A" for e in f.get("evidence") or [])
                                        or (f.get("paths") or {}).get("A") is True and f.get("type") == "documented_not_coded")
    reader = None
    if (f.get("detail") or {}).get("topic") == "transcript":
        path, reader = "transcript", reader_check(f, res)
    elif f.get("type") == "missing_documentation":
        path = "indicator"
    elif ai:
        path = "ai_reader+rules"
    else:
        path = "rules"
    rules = [{"rule_id": c["rule_id"], "version": c.get("rule_version"), "title": c.get("rule_title"),
              "url": c.get("url"), "library_url": c.get("href")} for c in cites if c.get("rule_id")]
    model = prompt = None
    if path == "ai_reader+rules" or (reader or {}).get("status") == "corroborated":
        model = pa.get("model") or (reader or {}).get("model")
        try:
            from ccc.reader import PROMPT_VERSION  # noqa: PLC0415

            prompt = PROMPT_VERSION
        except Exception:  # noqa: BLE001
            prompt = None
    out = {"path": path, "model": model, "prompt_version": prompt, "rules": rules, "checks": checks(f, res, cites),
           "text": _found_text(f, res, path, cites, reader)}
    if reader is not None:
        out["ai_reader"] = reader
    return out


READER_WORDS = {"tobacco_use": re.compile(r"\bsmok|\bcigarette|\btobacco|\bnicotine|\ba day\b", re.I),
                "dementia": re.compile(r"\bdementia\b|\bdonepezil\b|\bneurocognitive\b", re.I)}


def reader_check(f: dict, res: dict) -> dict:
    """Whether the AI reader (path A, ccc.reader) read the recorded turns a transcript query rests on and found the same
    fact there: corroborated, read without it, a copy of the recording older than the turns, or not read at all."""
    q = (f.get("detail") or {}).get("query") or {}
    rx = READER_WORDS.get(q.get("concept") or "")
    stmts = [e for e in f.get("evidence") or [] if e.get("kind") == "transcript" and e.get("says") == "statement"]
    if (res.get("path_a") or {}).get("off"):
        return {"status": "off", "model": None, "text": "This run left the AI reader out, so nothing corroborates it."}
    try:
        from ccc import reader as rd  # noqa: PLC0415

        out = rd.load_output(res["ev"]["csn"])
    except Exception:  # noqa: BLE001 - path A not installed
        out = None
    docs = {d.get("transcript_id"): d for d in (out or {}).get("documents") or [] if d.get("transcript_id")}
    turns = {(t["transcript_id"], tu["turn"]): tu for t in res["ev"].get("transcripts") or [] for tu in t["turns"]}
    if not out or not stmts or not any(e["transcript_id"] in docs for e in stmts):
        return {"status": "not_read", "model": None,
                "text": "The AI reader hasn't read this visit's recording, so nothing corroborates it yet."}
    for e in stmts:
        tu = turns.get((e["transcript_id"], e["turn"])) or {}
        hits = [sp for sp in out.get("spans") or [] if sp.get("transcript_id") == e["transcript_id"]
                and sp.get("turn") == e["turn"] and rx and rx.search(f"{sp.get('text')} {sp.get('concept')}")
                and (tu.get("text") or "")[sp.get("start", 0):sp.get("end", 0)] == sp.get("text")]
        if hits:
            return {"status": "corroborated", "model": out.get("model"), "spans": [
                {"text": h.get("text"), "concept": h.get("concept"), "assertion": h.get("assertion")} for h in hits],
                "text": f"The AI reader ({out.get('model')}) read the same turn and found it too."}
    doc = docs.get(stmts[0]["transcript_id"]) or {}
    end, at = doc.get("ts_end"), stmts[0].get("ts")
    at = at if isinstance(at, dt.datetime) else (dt.datetime.fromisoformat(str(at)[:19]) if at else None)
    if end and at and dt.datetime.fromisoformat(str(end)[:19]) < at:
        e_ = dt.datetime.fromisoformat(str(end)[:19])
        return {"status": "stale", "model": out.get("model"),
                "text": f"The AI reader's copy of this recording ends at {e_:%H:%M}, before the statement at {at:%H:%M}, "
                        f"so it hasn't corroborated it yet."}
    return {"status": "not_found", "model": out.get("model"),
            "text": "The AI reader read this recording and didn't flag it."}


def checks(f: dict, res: dict, cites: list[dict]) -> list[str]:
    ev = res["ev"]
    out: list[str] = []
    notes = {n["note_id"]: n for n in (ev.get("notes") or []) + (ev.get("other_notes") or [])}
    quoted = [c for c in cites if c["kind"] == "note" and c.get("quote")]
    if quoted:
        exact, signed = True, True
        for c in quoted:
            n = notes.get(c["note_id"]) or {}
            text = n.get("text") or ""
            s, e = c.get("span_start"), c.get("span_end")
            span = text[s:e] if isinstance(s, int) and isinstance(e, int) else ""
            if _norm(span) != _norm(c["quote"]) and _norm(c["quote"]) not in _norm(text):
                exact = False
            if not n.get("signed_ts") or n.get("pending_signature"):
                signed = False
        if exact:
            out.append("quote matches the signed note word for word" if signed else
                       "quote matches the note word for word (the note isn't signed yet)")
    turns = [c for c in cites if c["kind"] == "transcript" and c.get("quote")]
    if turns:
        tr = {t["transcript_id"]: t for t in ev.get("transcripts") or []}
        if all(_norm(c["quote"]) in _norm(next((x.get("text") or "" for x in (tr.get(c["transcript_id"]) or {}).get(
                "turns") or [] if x.get("turn") == c.get("turn")), "")) for c in turns):
            out.append("quote matches the recorded turn word for word")
    labs = [c for c in cites if c["kind"] in ("lab", "vital") and c.get("result_ref")]
    if labs and all(_result_exists(c, ev) for c in labs):
        out.append("results and times match the chart")
    rx = [c for c in cites if c["kind"] == "med" and str(c.get("result_ref") or "").startswith("orders:")]
    if rx and all(_result_exists(c, ev) for c in rx):
        out.append("the prescription and its date match the chart")
    on = res["vctx"].service_date
    for code in [f.get("code_to"), f.get("code_from")]:
        if not code:
            continue
        fam = family_of(code, f)
        try:
            ok = refdata.is_valid(fam, code, on)
        except Exception:  # noqa: BLE001
            ok = None
        if ok:
            out.append(f"{dotted(code) if fam == 'icd10cm' else code} valid on the date of service")
        break
    q = (f.get("detail") or {}).get("query") or {}
    if (f.get("detail") or {}).get("topic") == "transcript":
        for code in (q.get("codes") or {}).get("add") or []:
            try:
                ok = refdata.is_valid("icd10cm", code, on)
            except Exception:  # noqa: BLE001
                ok = None
            if ok:
                out.append(f"{dotted(code)}, which the answer could support, valid on the date of service")
        h = (f.get("detail") or {}).get("hcc")
        if h:
            out.append(f"{dotted(h['code'])} maps to HCC {h['hcc']} in CMS-HCC V28 ({h.get('version_label')})")
    if f.get("rule_versions"):
        out.append("rule versions in force on the date of service")
    if (res.get("grouping") or {}).get("recomputed") and f.get("record") == "facility_claim" and \
            f.get("dollars_delta") is not None:
        g = res["grouping"]["recomputed"]
        ver = str(g.get("version") or "")
        out.append(f"regrouped with CMS's MS-DRG grouper{(' (' + ver + ')') if ver else ''}")
    if f.get("dollars_delta") not in (None, 0, 0.0):
        out.append("repriced once with every change on the encounter")
    return out


def _result_exists(c: dict, ev: dict) -> bool:
    m = re.match(r"^(lab|flowsheet|mar|orders):([^@]+)@(.+)$", c.get("result_ref") or "")
    if not m:
        return False
    table, what, when = m.groups()
    rows = {"lab": (ev.get("lab") or []) + (ev.get("prior_lab") or []), "flowsheet": ev.get("flowsheet") or [],
            "mar": ev.get("mar") or [], "orders": (ev.get("orders") or []) + (ev.get("prior_orders") or [])}[table]
    key = {"lab": "test", "flowsheet": "measure", "mar": "drug", "orders": "kind"}[table]
    return any(str(r.get(key)) == what and _iso(r.get("ts"))[:16] == when[:16] for r in rows if r.get("ts"))


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _rule_phrase(c: dict) -> str:
    rid, ver = c["rule_id"], c.get("rule_version")
    if rid.startswith("GL-"):
        sec = c.get("section") or (SECTION.search(c.get("detail") or "") or [None])[0]
        fy = re.search(r"FY\d{4}", c.get("detail") or "")
        return (f"ICD-10-CM guideline {sec.replace('Section ', '')}" if sec else "the ICD-10-CM guidelines") + \
            (f" ({fy.group(0)})" if fy else (f" ({ver})" if ver else ""))
    title = (c.get("rule_title") or rid).split(":")[0].rstrip(".")
    return f"the rule \u201c{title}\u201d ({rid}{', ' + str(ver) if ver else ''})"


def _found_text(f: dict, res: dict, path: str, cites: list[dict], reader: dict | None = None) -> str:
    rules = [c for c in cites if c.get("rule_id") and c["rule_id"] != "QUERY-TEMPLATE"]
    main = next((c for c in rules if c["rule_id"].startswith("GL-")), None) or (rules[0] if rules else None)
    rule = _rule_phrase(main) if main else "the coding rules"
    note = next((c for c in cites if c["kind"] == "note"), None)
    source = None
    if note:
        n = next((x for x in (res["ev"].get("notes") or []) + (res["ev"].get("other_notes") or [])
                  if x["note_id"] == note["note_id"]), {})
        who = _who(n.get("author") or {})
        title = mid_sentence((n.get("title") or "note").split(",")[0])
        source = f"{who}'s {title}" if who else f"the {title}"
    if path == "ai_reader+rules":
        return f"The AI reader quoted {source or 'the provider'}; the rules engine coded it under {rule}."
    if path == "transcript":
        q = (f.get("detail") or {}).get("query") or {}
        visit = "ED visit" if res["ev"].get("setting") in ("observation", "emergency") else "visit"
        meds = any(c["kind"] == "med" for c in cites)
        said = f"the recording has {q.get('who') or 'the patient'} saying {q.get('said_words') or q.get('said')}"
        notes = ("no signed note names a dementia diagnosis; they record a memory deficit only"
                 if q.get("concept") == "dementia" else
                 f"the signed note says {mid_sentence(q.get('note_says') or 'nothing about it')}")
        return (f"The rules engine's recording check compared the recorded {visit} with its signed notes"
                f"{' and the medication orders' if meds else ''}: {said}, and {notes}. "
                f"{(reader or {}).get('text') or ''} It drafted a compliant query (QUERY-TEMPLATE); no code changes "
                f"until the physician answers.").replace("  ", " ")
    if path == "indicator":
        kinds = sorted({c["kind"] for c in cites if c["kind"] in ("lab", "vital", "med", "transcript", "note")})
        what = _and([{"lab": "lab results", "vital": "vital signs", "med": "medications", "transcript":
                      "the recorded conversation", "note": "the notes"}[k] for k in kinds]) or "the record"
        where = ("for a diagnosis absent from today's draft note" if res["ev"].get("setting") == "clinic" else
                 "for a diagnosis the stay's provider notes don't name")
        return (f"The rules engine found indicators in {what} {where}, so it drafted a compliant query "
                f"(QUERY-TEMPLATE); no code changes until the physician answers.")
    if source and f.get("type") in ("documented_not_coded", "invalid_for_setting", "poa", "sequencing"):
        return f"The rules engine's sentence rules read {source}; it coded the statement under {rule}."
    return f"The rules engine checked the {_record_words(f)} under {rule}."


def _record_words(f: dict) -> str:
    return {"facility_claim": "hospital claim", "pro_claim": "professional claim", "problem_list": "problem list",
            "birth_certificate": "birth certificate worksheet", "ecqm": "quality measure record",
            "psi_hac": "patient safety record", "risk_model": "risk model", "state_file": "state discharge record"
            }.get(f.get("record") or "", "record")


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


# --- why -------------------------------------------------------------------------------------------------------------
def family_of(code: str, f: dict | None = None) -> str:
    """icd10cm, icd10pcs, cpt or hcpcs, from the code's shape and the finding."""
    if f and f.get("type") in ("level", "edit_failure"):
        return "cpt"
    if re.fullmatch(r"\d{4}[0-9FTU]", code):
        return "cpt"
    if len(code) == 7 and code[0].isdigit():
        return "icd10pcs"
    if re.fullmatch(r"[A-V]\d{4}", code) and f and f.get("record") == "pro_claim" and not f.get("type", "").startswith(
            ("documented", "invalid", "record")):
        return "hcpcs"
    return "icd10cm"


def code_name(code: str | None, on, f: dict | None = None) -> str:
    """The code's name in plain words: ICD-10 titles are public; CPT gets our own words, never the AMA descriptor."""
    if not code:
        return ""
    fam = family_of(code, f)
    if fam in ("cpt", "hcpcs"):
        from ccc.codebuilder import profee  # noqa: PLC0415

        return profee.WORDS.get(code) or ""
    try:
        hit = refdata.lookup(fam, code, on)
    except Exception:  # noqa: BLE001
        hit = None
    return (hit or {}).get("label") or ""


def _code_words(code: str | None, on, f: dict) -> str:
    if not code:
        return ""
    name = code_name(code, on, f)
    shown = dotted(code) if family_of(code, f) == "icd10cm" else code
    return f"{shown} ({mid_sentence(name)})" if name else shown


def why(f: dict, res: dict) -> str:
    """Two or three plain sentences: what the record says, the rule that decides, and what changes."""
    d = f.get("detail") or {}
    t = f.get("type")
    on = res["vctx"].service_date
    cites = f.get("citations") or []
    quote = next((c for c in cites if c["kind"] in ("note", "transcript") and c.get("quote")), None)
    rule = next((c for c in cites if c.get("rule_id") and c["rule_id"] != "QUERY-TEMPLATE"), None)
    title = (rule or {}).get("rule_title") or ""
    title = title[:1].upper() + title[1:] if title else ""
    effect = _effect(f, res)
    if t == "missing_documentation" and d.get("topic") == "transcript":
        q = d.get("query") or {}
        to = q.get("to") or {}
        doc = _who({"name": to.get("name"), "credential": to.get("credential")}) or "the physician"
        pron = "his" if res["ev"].get("sex") == "M" else "her"
        about = {"tobacco_use": f"{pron} tobacco use at the visit", "dementia": f"{pron} cognitive status"}.get(
            q.get("concept") or "", q.get("condition") or "the documentation")
        return ("Codes come only from the provider's signed documentation (ICD-10-CM I.A.19), so what was said in the "
                "recorded visit is a clinical indicator that starts a query, never a code. "
                f"The query asks {doc}, without leading, about {about}, with other and clinically undetermined among "
                f"the answers, and no code changes until the physician answers.")
    if t == "missing_documentation":
        return (f"{_short_summary(f)} A compliant query asks the physician, without leading, which diagnosis the "
                f"evidence supports, if any. No code changes until the physician answers.")
    if quote:
        q = re.sub(r"^\d+\.\s+", "", re.sub(r"\s+", " ", quote["quote"]).strip()).rstrip(".")
        cut = len(q) > 240
        if cut:
            q = q[:237].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"
        s1 = f"The {mid_sentence(quote['label'].split(',')[0])} says \u201c{q}{'' if cut else '.'}\u201d"
    else:
        s1 = _short_summary(f)
    cf, ct = f.get("code_from"), f.get("code_to")
    if t == "documented_not_coded" and ct:
        change = f"{_code_words(ct, on, f)} belongs on the claim"
    elif t == "sequencing" and cf and ct:
        change = f"{_code_words(ct, on, f)} is the principal diagnosis, not {dotted(cf)}"
    elif t == "poa" and cf:
        change = (f"{dotted(cf)} takes present-on-admission (POA) indicator {f.get('poa_to')}, not "
                  f"{f.get('poa_from')}")
    elif t == "level" and cf and ct:
        change = f"the visit supports {ct}, not {cf}"
    elif t == "level_review" and cf:
        rv_, m = d.get("review") or {}, d.get("mdm") or {}
        alt = m.get("alternative") or {}
        if m.get("risk") and m.get("data") and alt:
            # The three elements, each with what set it; the problem's level is the coder's call
            return (f"Risk is {m['risk']['level']} ({m['risk']['basis']}) and data {m['data']['level']} "
                    f"({_data_words(m['data'])}), so the problem decides the level: {m['problems']['basis']} is "
                    f"{m['problems']['level']} ({rv_.get('if_moderate')}), while {_lower_in(alt['basis'])} is high "
                    f"({cf}). "
                    f"A coder reviews it; no correction or recovery is asserted until the coder decides.")
        change = (f"{cf} holds if the problem counts as high, and {rv_.get('if_moderate')} if it counts as moderate, so "
                  f"a coder reviews it")
    elif t == "edit_failure" and cf:
        change = f"the {cf} line comes off the claim"
    elif cf and ct and cf != ct:
        change = f"{_code_words(ct, on, f)} replaces {dotted(cf) if family_of(cf, f) == 'icd10cm' else cf}"
    else:
        change = ""
    clause = title.split(":")[0].rstrip(".") if title else ""
    sentence_like = bool(re.search(r"\b(?:is|isn't|are|aren't|takes?|codes?|carr(?:y|ies)|belongs?|reports?|matches|"
                                   r"match|needs?|counts?|goes|follows?|leaves?|uses?|appl(?:y|ies)|requires?|pays?|"
                                   r"includes?|lists?|comes?|gets?)\b", clause))
    ref = f"{rule['rule_id']}" if rule else ""
    if change and clause and sentence_like:
        s2 = f"{clause}, so {change}."
    elif change and clause:
        s2 = f"Under \u201c{clause}\u201d ({ref}), {change}."
    elif change:
        s2 = f"So {change}."
    elif quote:
        s2 = _short_summary(f)
    elif clause and sentence_like:
        s2 = f"{clause}."
    else:
        s2 = ""
    if not quote and t == "record_mismatch":
        s1 = _short_summary(f)
    if s1 == s2:
        s2 = ""
    return " ".join(p for p in (s1, s2, effect) if p)


def _lower_in(s: str) -> str:
    """'an acute illness ... (Ambulatory pulse oximetry ...)' with the parenthesis read mid-sentence."""
    return re.sub(r"\((\w[^)]*)\)", lambda m: f"({mid_sentence(m.group(1))})", s)


def _data_words(data: dict) -> str:
    n = len(data.get("tests") or [])
    basis = data.get("basis") or ""
    bits = [f"{n} tests ordered or reviewed" if n else "no tests"]
    if "independent historian" in basis:
        bits.append("an independent historian")
    if "independent interpretation documented" in basis and "no independent interpretation" not in basis:
        bits.append("an independent interpretation")
    return _and_words(bits)


def _and_words(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _short_summary(f: dict) -> str:
    s = f.get("summary") or ""
    first = re.split(r"(?<=[.;])\s", s, maxsplit=1)[0].rstrip(";")
    return first if first.endswith(".") else first + "."


def _effect(f: dict, res: dict) -> str:
    """The one sentence that says what changes: the payment, the payment at risk, the quality record or the date."""
    d = f.get("detail") or {}
    delta, risk = f.get("dollars_delta"), f.get("dollars_at_risk")
    if delta and abs(delta) >= 0.005 and d.get("recovery"):
        return f"Removing it lowers the allowed amount by {money(abs(delta))}. {d['recovery']['text']}"
    if delta and abs(delta) >= 0.005:
        return f"Corrected, the claim pays {money(abs(delta))} {'more' if delta > 0 else 'less'}."
    if f.get("type") == "level_review":
        return "No correction or recovery is asserted until a coder decides."
    if risk and abs(risk) >= 0.005:
        payer = (res["ev"].get("payer") or {}).get("name") or "the payer"
        return (f"It doesn't change the DRG today, but it protects {money(abs(risk))} if {payer} reviews the "
                f"claim.")
    q = _quality_moves(f)
    if q:
        return q
    if any("tonight's batch" in t for t in f.get("critical_reasons_text") or []):
        return "The hospital claim goes out with tonight's batch, so the correction is due today."
    due = _date(d.get("due"))
    if due:
        return f"It is due {due.day} {due:%B %Y}."
    if d.get("dollars_note"):
        return d["dollars_note"]
    return ""

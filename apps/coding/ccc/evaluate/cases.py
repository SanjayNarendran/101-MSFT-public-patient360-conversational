"""The cases the accuracy lab scores, with their answers kept apart from their evidence.

- The frozen challenge set (data/challenge): 87 cases, checked against the SHA-256 manifest in FROZEN.md before any
  run. Split into development templates and held-out templates (the `held_out` flag on each case).
- The five reference encounters (data/cases): the engines were built against them, so they are reported on their own
  and never mixed into the challenge set's numbers.

`LabCase.encounter` is what every method gets (ccc.reader's Encounter: notes, transcripts, structured rows). `billed`
is the codes on the claim (the current final codes). `truth` holds the answers and is read only by ccc.evaluate.score.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ccc import paths
from ccc.reader.documents import Encounter, from_challenge, from_reference

from .families import is_cpt, is_pcs

INPATIENT_SETTINGS = ("inpatient", "obstetric_inpatient", "newborn")


@dataclass
class LabCase:
    case_id: str
    csn: str
    set: str                          # challenge, reference
    split: str                        # development, held_out, reference
    title: str
    template_id: str | None
    module: str | None
    setting: str
    features: list[str]
    clean: bool
    held_out: bool
    hospital_id: str | None
    payer_id: str | None
    discharge_date: str | None
    encounter: Encounter
    billed: dict = field(default_factory=dict)   # {"dx": [{line, code, poa}], "px": [{code}], "drg": str | None}
    truth: dict = field(default_factory=dict)    # see _challenge_truth()

    @property
    def inpatient(self) -> bool:
        return self.setting in INPATIENT_SETTINGS


# --- the frozen manifest ----------------------------------------------------------------------------------------------
def frozen_manifest(root: Path | None = None) -> dict[str, str]:
    text = ((root or paths.CHALLENGE) / "FROZEN.md").read_text(encoding="utf-8")
    return dict(re.findall(r"^\| (\S+) \| ([0-9a-f]{64}) \|$", text, re.M))


def verify_frozen(root: Path | None = None) -> list[str]:
    """Files that differ from FROZEN.md (changed, missing, or not listed). Empty when the set is intact."""
    root = root or paths.CHALLENGE
    manifest = frozen_manifest(root)
    files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.name != "FROZEN.md"}
    out = []
    for rel in sorted(files | set(manifest)):
        p = root / rel
        if rel not in manifest:
            out.append(f"{rel} (not in manifest)")
        elif not p.exists():
            out.append(f"{rel} (missing)")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != manifest[rel]:
            out.append(f"{rel} (changed)")
    return out


# --- truth ------------------------------------------------------------------------------------------------------------
def _mention(ev: dict, condition: str | None = None, assertion: str | None = None) -> dict | None:
    """A truth annotation that points at words in a note or a transcript turn."""
    if ev.get("start") is None or ev.get("end") is None:
        return None
    if ev.get("note_id"):
        doc_id = f"note:{ev['note_id']}"
    elif ev.get("transcript_id"):
        doc_id = f"transcript:{ev['transcript_id']}"
    else:
        ref = str(ev.get("ref") or "")
        if ref.startswith("note:"):
            doc_id = ref.split("#")[0]
        elif ref.startswith("transcript:"):
            doc_id = ref.split("#")[0]
        else:
            return None
    turn = ev.get("turn")
    if turn is None and "#turn:" in str(ev.get("ref") or ""):
        turn = int(str(ev["ref"]).split("#turn:")[1])
    return {"doc_id": doc_id, "turn": turn, "start": int(ev["start"]), "end": int(ev["end"]),
            "quote": ev.get("quote"), "condition": condition or ev.get("condition"),
            "assertion": assertion or ev.get("assertion")}


def _dedupe_mentions(items: list[dict | None]) -> list[dict]:
    seen, out = set(), []
    for m in items:
        if not m:
            continue
        k = (m["doc_id"], m["turn"], m["start"], m["end"])
        if k in seen:
            # keep the first, but fill an assertion the first one lacked
            prev = next(x for x in out if (x["doc_id"], x["turn"], x["start"], x["end"]) == k)
            prev["assertion"] = prev["assertion"] or m["assertion"]
            continue
        seen.add(k)
        out.append(m)
    return out


def _codes(items: list, *, pcs: bool = False) -> list[dict]:
    out = []
    for i, x in enumerate(items or [], start=1):
        code = (x.get("code") if isinstance(x, dict) else x) or ""
        code = str(code).replace(".", "").upper()
        if not code or is_cpt(code) or is_pcs(code) != pcs:
            continue
        out.append({"line": x.get("line", i) if isinstance(x, dict) else i, "code": code,
                    "poa": x.get("poa") if isinstance(x, dict) else None})
    return out


def _challenge_truth(case: dict) -> dict:
    exp = case.get("expected") or {}
    mentions = [_mention(m) for m in exp.get("mentions") or []]
    for d in case.get("documentation_supports") or []:
        for ev in d.get("evidence") or []:
            mentions.append(_mention(ev, condition=d.get("condition"),
                                     assertion=ev.get("assertion") or ("present" if d.get("expected_status") in (
                                         "coded_correctly", "documented_not_coded", "coded_incorrectly") else None)))
    for f in exp.get("findings") or []:
        for ev in f.get("evidence") or []:
            if ev.get("kind") in ("note", "transcript", "provider_statement"):
                mentions.append(_mention(ev, condition=f.get("summary")))
    drg = exp.get("drg") or {}
    return {
        "final_dx": _codes(exp.get("final_codes")), "final_px": _codes(exp.get("px"), pcs=True),
        "queries": [{"condition": q.get("condition"), "kind": q.get("kind"), "query_id": q.get("query_id"),
                     "indicators": q.get("indicators") or []} for q in exp.get("queries") or []],
        "documentation_supports": case.get("documentation_supports") or [],
        "clinical_truth": case.get("truth") or [],
        "findings": [{k: f.get(k) for k in ("finding_id", "type", "record", "code_from", "code_to", "poa_from", "poa_to",
                                             "direction", "dollars_delta", "summary")} for f in exp.get("findings") or []],
        "mentions": _dedupe_mentions(mentions),
        "drg": {"as_billed": drg.get("as_billed"), "recomputed": drg.get("recomputed")} if drg else None,
    }


def challenge(root: Path | None = None, case_id: str | None = None) -> list[LabCase]:
    root = root or paths.CHALLENGE
    out = []
    for p in sorted((root / "cases").glob(f"{case_id}.json" if case_id else "ch-*.json")):
        case = json.loads(p.read_text(encoding="utf-8"))
        billed = case.get("billed") or {}
        out.append(LabCase(
            case_id=case["case_id"], csn=case["csn"], set="challenge",
            split="held_out" if case.get("held_out") else "development", title=case.get("title") or "",
            template_id=case.get("template_id"), module=case.get("module"), setting=case["setting"],
            features=list(case.get("features") or []), clean=bool(case.get("clean")),
            held_out=bool(case.get("held_out")), hospital_id=case.get("hospital_id"), payer_id=case.get("payer_id"),
            discharge_date=case.get("discharge_date"), encounter=from_challenge(case),
            billed={"dx": _codes(billed.get("dx")), "px": _codes(billed.get("px"), pcs=True), "drg": billed.get("drg")},
            truth=_challenge_truth(case)))
    return out


# --- the five reference encounters --------------------------------------------------------------------------------------
def _reference_truth(case_id: str, csn: str, expected: dict, truth: dict, case: dict) -> tuple[dict, dict] | None:
    codes = (expected.get("codes") or {}).get(csn)
    if not codes:
        return None
    t_enc = next((e for e in truth.get("encounters", []) if e["csn"] == csn), {})
    dx = codes.get("dx_expected") or codes.get("expected") or []
    enc = next((e for e in case.get("encounters", []) if e["csn"] == csn), {})
    billed_dx = _codes(codes.get("as_billed"))
    if not billed_dx:
        rows = [r for r in case.get("account_dx", []) if r.get("hsp_account_id") == enc.get("hsp_account_id")]
        if not rows:
            seen = []
            for ch in case.get("pro_charges", []):
                if ch.get("csn") == csn:
                    seen += [c for c in (ch.get("dx") or []) if c not in seen]
            rows = [{"line": i, "code": c, "poa": None} for i, c in enumerate(seen, start=1)]
        billed_dx = _codes(sorted(rows, key=lambda r: r.get("line") or 0))
    billed_px = _codes([r for r in case.get("account_px", []) if enc.get("hsp_account_id")
                        and r.get("hsp_account_id") == enc.get("hsp_account_id")], pcs=True)
    mentions = []
    for f in expected.get("findings") or []:
        if f.get("csn") != csn:
            continue
        for ev in f.get("evidence") or []:
            if ev.get("kind") in ("provider_statement", "transcript", "indicator", "note"):
                mentions.append(_mention(ev, condition=f.get("summary")))
    drg = (expected.get("drg") or {}).get(csn)
    t = {
        "final_dx": _codes(dx), "final_px": _codes(codes.get("px"), pcs=True),
        "queries": [{"condition": q.get("condition"), "kind": q.get("format"), "query_id": q.get("query_id"),
                     "indicators": q.get("indicators") or []}
                    for q in expected.get("queries") or [] if q.get("csn") == csn],
        "documentation_supports": t_enc.get("documentation_supports") or [],
        "clinical_truth": t_enc.get("clinical_truth") or [],
        "findings": [{k: f.get(k) for k in ("finding_id", "type", "record", "code_from", "code_to", "poa_from", "poa_to",
                                             "direction", "dollars_delta", "summary")}
                     for f in expected.get("findings") or [] if f.get("csn") == csn],
        "mentions": _dedupe_mentions(mentions),
        "drg": {"as_billed": drg.get("as_billed"), "recomputed": drg.get("recomputed")} if drg else None,
    }
    b = {"dx": billed_dx, "px": billed_px, "drg": ((drg or {}).get("as_billed") or {}).get("drg")}
    return t, b


def reference(root: Path | None = None) -> list[LabCase]:
    root = root or paths.CASES
    out = []
    for d in sorted(p for p in root.glob("c*-*") if (p / "case.json").exists()):
        case = json.loads((d / "case.json").read_text(encoding="utf-8"))
        expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        truth = json.loads((d / "truth.json").read_text(encoding="utf-8"))
        for enc in from_reference(d.name, root):
            got = _reference_truth(d.name, enc.csn, expected, truth, case)
            if got is None:
                continue
            t, b = got
            out.append(LabCase(
                case_id=f"{d.name}:{enc.csn}" if sum(1 for _ in expected.get("codes") or {}) > 1 else d.name,
                csn=enc.csn, set="reference", split="reference", title=case.get("title") or d.name,
                template_id=None, module=None, setting=enc.setting, features=[], clean=False, held_out=False,
                hospital_id=enc.hospital_id, payer_id=enc.payer_id, discharge_date=enc.discharge_date,
                encounter=enc, billed=b, truth=t))
    return out


def load(include_reference: bool = True) -> list[LabCase]:
    return challenge() + (reference() if include_reference else [])

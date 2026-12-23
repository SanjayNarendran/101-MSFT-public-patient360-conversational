"""Helpers for authoring the reference encounters (Simulated data).

The case modules (c1.py to c5.py) describe each stay as keyframes, events and hand-written notes; this kit turns
them into the rows of case.json, checks quotes against the note text and writes the files. Everything is
deterministic: the same source gives byte-identical output.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Iterable

APP = Path(__file__).resolve().parents[1]
CASES = APP / "data" / "cases"
AUTHORING = CASES / "_authoring"
SCHEMA_VERSION = "1.0"
TAG = "Simulated"


# --- time -------------------------------------------------------------------------------------------------------------
def T(s: str) -> dt.datetime:
    """'2026-11-23 14:06' or ISO -> naive datetime (local time, America/New_York)."""
    return dt.datetime.fromisoformat(s.replace(" ", "T"))


def iso(d: dt.datetime | dt.date | None) -> str | None:
    if d is None:
        return None
    if isinstance(d, dt.datetime):
        return d.strftime("%Y-%m-%dT%H:%M:%S")
    return d.isoformat()


def steps(start: str | dt.datetime, end: str | dt.datetime, minutes: float) -> list[dt.datetime]:
    """Times from start up to end (inclusive when it falls on a step) every `minutes`."""
    a = T(start) if isinstance(start, str) else start
    b = T(end) if isinstance(end, str) else end
    out, t = [], a
    while t <= b:
        out.append(t)
        t += dt.timedelta(minutes=minutes)
    return out


def cadence(*segments: tuple[str, str, float]) -> list[dt.datetime]:
    """Union of step series, sorted, without duplicates."""
    seen: set[dt.datetime] = set()
    for a, b, m in segments:
        seen.update(steps(a, b, m))
    return sorted(seen)


def jitter_times(times: list[dt.datetime], seed: int, max_minutes: int = 4) -> list[dt.datetime]:
    """Nurses chart a few minutes off the hour; keep order and never move the first point."""
    rnd = random.Random(seed)
    out: list[dt.datetime] = []
    for i, t in enumerate(times):
        if i == 0:
            out.append(t)
            continue
        shifted = t + dt.timedelta(minutes=rnd.randint(0, max_minutes))
        if out and shifted <= out[-1]:
            shifted = out[-1] + dt.timedelta(minutes=1)
        out.append(shifted)
    return out


def interp(keyframes: list[tuple[str, float]], t: dt.datetime) -> float:
    """Linear interpolation between keyframes (held flat beyond the ends)."""
    ks = [(T(a), v) for a, v in keyframes]
    if t <= ks[0][0]:
        return ks[0][1]
    for (t0, v0), (t1, v1) in zip(ks, ks[1:]):
        if t0 <= t <= t1:
            span_s = (t1 - t0).total_seconds()
            return v0 if span_s == 0 else v0 + (v1 - v0) * (t - t0).total_seconds() / span_s
    return ks[-1][1]


def series(times: Iterable[dt.datetime], keyframes: list[tuple[str, float]], noise: float, seed: int,
           decimals: int = 0, lo: float | None = None, hi: float | None = None) -> list[tuple[dt.datetime, float]]:
    """Values at each time: the keyframe line plus seeded noise, rounded and clamped."""
    rnd = random.Random(seed)
    out = []
    for t in times:
        v = interp(keyframes, t) + rnd.gauss(0, noise)
        if lo is not None:
            v = max(lo, v)
        if hi is not None:
            v = min(hi, v)
        v = round(v, decimals) if decimals else float(round(v))
        out.append((t, v))
    return out


# --- rows ---------------------------------------------------------------------------------------------------------------
UNITS = {"sbp": "mmHg", "dbp": "mmHg", "map": "mmHg", "hr": "/min", "temp_c": "Cel", "rr": "/min", "spo2": "%",
         "fio2": "%", "o2_device": None, "o2_lpm": "L/min", "gcs": "{score}", "cam_icu": None, "rass": "{score}",
         "weight_kg": "kg", "bmi": "kg/m2", "urine_ml": "mL", "qbl_ml": "mL", "cervix_cm": "cm",
         "station": "{station}", "fhr_category": "{category}", "pain": "{score}", "mvu": "{MVU}"}


class Chart:
    """Collects the clinical evidence rows of one encounter (SPEC 3.4)."""

    def __init__(self, csn: str):
        self.csn = csn
        self.flowsheet: list[dict] = []
        self.lab: list[dict] = []
        self.mar: list[dict] = []
        self.orders: list[dict] = []

    def fs(self, ts: str | dt.datetime, measure: str, value: float | None, text: str | None = None,
           unit: str | None = None) -> None:
        t = T(ts) if isinstance(ts, str) else ts
        self.flowsheet.append({"csn": self.csn, "ts": iso(t), "measure": measure, "value": value, "text": text,
                               "unit": unit if unit is not None else UNITS.get(measure)})

    def vitals(self, times: list[dt.datetime], sbp, dbp, hr, rr, spo2, seed: int,
               temp=None, temp_times: list[dt.datetime] | None = None, pins: dict | None = None) -> None:
        """A vital-sign set at each time. sbp/dbp/hr/rr/spo2/temp are (keyframes, noise) pairs; temperature is taken
        at temp_times only. pins: {ts: {measure: value}} fixes the readings the notes quote."""
        pins = {T(k): v for k, v in (pins or {}).items()}
        for k in pins:
            if k not in times:
                raise ValueError(f"pinned time {k} is not a charting time")
        cols = {}
        for i, (name, spec) in enumerate((("sbp", sbp), ("dbp", dbp), ("hr", hr), ("rr", rr), ("spo2", spo2))):
            kf, noise = spec
            cols[name] = dict(series(times, kf, noise, seed + i * 101, lo={"spo2": 80.0}.get(name),
                                     hi={"spo2": 100.0}.get(name)))
        temps: dict = {}
        if temp:
            kf, noise = temp
            temps = dict(series(temp_times or [], kf, noise, seed + 999, decimals=1))
        for t in times:
            p = pins.get(t, {})
            sbp_v = p.get("sbp", cols["sbp"][t])
            dbp_v = p.get("dbp", cols["dbp"][t])
            self.fs(t, "sbp", sbp_v)
            self.fs(t, "dbp", dbp_v)
            self.fs(t, "map", float(round((sbp_v + 2 * dbp_v) / 3)))
            self.fs(t, "hr", p.get("hr", cols["hr"][t]))
            self.fs(t, "rr", p.get("rr", cols["rr"][t]))
            self.fs(t, "spo2", p.get("spo2", cols["spo2"][t]))
            if "temp_c" in p:
                self.fs(t, "temp_c", p["temp_c"])
            elif t in temps:
                self.fs(t, "temp_c", temps[t])

    def lb(self, ts: str, test: str, value: float | None, unit: str, flag: str | None = None,
           text: str | None = None) -> None:
        self.lab.append({"csn": self.csn, "ts": iso(T(ts)), "test": test, "value": value, "text": text,
                         "unit": unit, "flag": flag})

    def med(self, ts: str, drug: str, dose: str, unit: str, route: str, reason: str | None = None) -> None:
        self.mar.append({"csn": self.csn, "ts": iso(T(ts)), "drug": drug, "dose": dose, "unit": unit, "route": route,
                         "order_reason": reason})

    def order(self, ts: str, kind: str, detail: str) -> None:
        self.orders.append({"csn": self.csn, "ts": iso(T(ts)), "kind": kind, "detail": detail})

    def rows(self) -> dict[str, list[dict]]:
        def key(r: dict) -> tuple:
            return (r["ts"], r.get("measure") or r.get("test") or r.get("drug") or r.get("kind") or "")
        return {"flowsheet": sorted(self.flowsheet, key=key), "lab": sorted(self.lab, key=key),
                "mar": sorted(self.mar, key=key), "orders": sorted(self.orders, key=key)}


# --- notes and transcripts -----------------------------------------------------------------------------------------------
def note_text(case_dir: Path, file: str) -> str:
    return (case_dir / "notes" / file).read_text(encoding="utf-8")


def span(text: str, quote: str, note_id: str) -> dict:
    """Offsets of a verbatim quote in a note; raises when the quote isn't there."""
    i = text.find(quote)
    if i < 0:
        raise ValueError(f"quote not found verbatim in {note_id}: {quote!r}")
    return {"start": i, "end": i + len(quote)}


def parse_turns(block: str, date: str) -> list[dict]:
    """Lines 'HH:MM:SS speaker | text' (continuation lines start with whitespace) -> turns."""
    turns: list[dict] = []
    for raw in block.strip("\n").splitlines():
        if not raw.strip():
            continue
        if raw.startswith((" ", "\t")) and turns:
            turns[-1]["text"] += " " + raw.strip()
            continue
        m = re.match(r"^(\d\d:\d\d:\d\d) (\w+) \| (.*)$", raw)
        if not m:
            raise ValueError(f"bad transcript line: {raw!r}")
        turns.append({"ts": f"{date}T{m.group(1)}", "speaker": m.group(2), "text": m.group(3).strip()})
    for i, t in enumerate(turns, 1):
        t["turn"] = i
    return turns


def transcript_doc(transcript_id: str, csn: str, title: str, speakers: list[dict], turns: list[dict],
                   setting: str, consent: str) -> dict:
    """A DAX-like ambient transcript (dialogue style modeled on ACI-Bench; the text is our own)."""
    ts = [t["ts"] for t in turns]
    for a, b in zip(ts, ts[1:]):
        if b < a:
            raise ValueError(f"{transcript_id}: turn times go backwards at {b}")
    roles = {s["id"]: s["role"] for s in speakers}
    for t in turns:
        if t["speaker"] not in roles:
            raise ValueError(f"{transcript_id}: unknown speaker {t['speaker']}")
    return {
        "format": "ambient_transcript/1",
        "transcript_id": transcript_id,
        "encounter_id": csn,
        "title": title,
        "setting": setting,
        "start": ts[0],
        "end": ts[-1],
        "language": "en-US",
        "source": "ambient_synthetic",
        "attribution": None,
        "simulated": True,
        "consent": consent,
        "speakers": speakers,
        "turns": [{"turn": t["turn"], "ts": t["ts"], "speaker": t["speaker"], "role": roles[t["speaker"]],
                   "text": t["text"]} for t in turns],
    }


def find_turn(doc: dict, quote: str) -> dict:
    for t in doc["turns"]:
        if quote in t["text"]:
            i = t["text"].index(quote)
            return {"ref": f"transcript:{doc['transcript_id']}#turn:{t['turn']}", "kind": "transcript",
                    "transcript_id": doc["transcript_id"], "turn": t["turn"], "ts": t["ts"], "role": t["role"],
                    "quote": quote, "start": i, "end": i + len(quote)}
    raise ValueError(f"quote not in transcript {doc['transcript_id']}: {quote!r}")


# --- money ----------------------------------------------------------------------------------------------------------------
def money(x: float) -> float:
    """Round half up to cents (Python's round() rounds half to even)."""
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def pfs_amount(rvu: dict, gpci: dict, cf: float, setting: str = "facility") -> float:
    """Medicare physician fee schedule amount: (work x GPCI + PE x GPCI + MP x GPCI) x conversion factor."""
    pe = rvu["pe_fac"] if setting == "facility" else rvu["pe_nonfac"]
    total = rvu["work"] * gpci["work"] + pe * gpci["pe"] + rvu["mp"] * gpci["mp"]
    return money(total * cf)


# --- output ---------------------------------------------------------------------------------------------------------------
def dump(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def itemized(case_id: str, case: dict) -> list[dict]:
    """Derive the itemized bill from this version of the simulated chart."""
    from ccc.reconcile.charges import ACCOUNTS, check, itemize

    lines = [line for har, key in ACCOUNTS.items() if key == case_id for line in itemize(har, case)]
    problems = check(lines, case)
    if problems:
        raise ValueError(f"{case_id}: {problems}")
    return lines

"""Itemized facility charges built from the record, for the stays whose case files carry only a total (simulated).

Each account line comes from the record rows behind it, listed in its `basis`:
- the room for each midnight, by the unit the ADT history has the patient in (a newborn: the nursery, from the
  admission order to the discharge);
- the ED visit, when the stay began in the emergency department;
- pharmacy from the MAR: 0636 with the drug's HCPCS code and the units of the amount given, where a code exists;
  0250 by dose otherwise; red cells as blood (0390, P9016) with the transfusion (0391, 36430);
- laboratory from the results: a panel where its order names it or the draw holds the panel's core tests, single
  tests otherwise;
- imaging from the orders, oxygen by day from the flowsheet, and supplies from the orders and procedures;
- the obstetric suites: labor care, the operating room, anesthesia and recovery, from the transfers, the procedures
  and the anesthesia record.

Prices come from a small simulated chargemaster for each hospital. One line per account (its balancing line) takes
what is left of the account's total charges, so the lines add up to the total to the cent. Every HCPCS and CPT code
is checked against CMS's HCPCS file and the CY2026 OPPS Addendum B in data/reference.

    .venv/bin/python -m ccc.reconcile.charges            # writes data/generated/itemized_charges.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import zipfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from ccc import paths

# The accounts to itemize, by case
ACCOUNTS = {"7300000001": "c1-medicine", "7300000005": "c5-births", "7300000006": "c5-births"}
# The line that takes the rest of the account's total charges
BALANCE = {"7300000001": "99285", "7300000005": "or_cesarean", "7300000006": "hearing_screen"}
ADDENDUM_B = paths.REF / "pricing" / "opps" / "october-2026-opps-addendum-b.zip"
HCPCS_FILE = paths.REF / "hcpcs" / "2026-10" / "october-2026-alpha-numeric-hcpcs-file.zip"

# --- the simulated chargemasters ------------------------------------------------------------------------------------
# Lakeshore's prices for the items on Karly's bill are hers (c2's account lines); the rest are ours. Pinecrest is a
# tertiary center with its own chargemaster.
PRICES = {
    "lakeshore": {
        "85025": 96.00, "80048": 155.00, "83605": 120.00, "84484": 210.00, "83880": 260.00, "87040": 190.00,
        "71046": 480.00, "J0696": 14.00, "J0456": 78.00, "pharmacy_dose": 12.00, "iv_supplies": 85.00,
        "85027": 82.00, "85048": 38.00, "85018": 34.00, "85014": 30.00, "85049": 36.00, "85610": 64.00,
        "85384": 88.00, "80053": 210.00, "84520": 42.00, "82565": 44.00, "82947": 32.00, "82962": 24.00,
        "84460": 46.00, "84450": 46.00, "84550": 48.00, "84156": 40.00, "82570": 40.00, "81001": 62.00,
        "87070": 160.00, "87205": 58.00, "87077": 95.00, "87186": 120.00, "86900": 45.00, "86901": 45.00,
        "86850": 95.00, "86920": 110.00, "86880": 60.00, "88720": 28.00, "S3620": 165.00,
        "J7120": 68.00, "J1644": 3.00, "J3475": 2.50, "J2590": 16.00, "J0690": 9.00, "J1650": 11.00,
        "J3430": 22.00, "J0675": 45.00, "J1920": 6.00, "90744": 95.00, "90471": 45.00, "P9016": 650.00,
        "36430": 480.00, "99285": 3650.00, "oxygen_day": 95.00,
        "room_0122": 4100.00, "room_0171": 1095.00, "labor_care": 3400.00, "anesthesia_labor": 1450.00,
        "anesthesia_cesarean": 1850.00, "recovery": 1150.00, "foley": 95.00, "cervical_balloon": 240.00,
        "iupc": 210.00, "epidural_tray": 185.00,
        "dose:bupivacaine.*fentanyl": 145.00, "dose:lidocaine": 22.00, "dose:bupivacaine": 26.00,
        "dose:tranexamic": 64.00, "dose:misoprostol": 28.00, "dose:insulin": 18.00, "dose:erythromycin": 14.00,
    },
    "pinecrest": {
        "99285": 0.0, "85025": 186.00, "85027": 148.00, "85048": 64.00, "85018": 58.00, "85610": 118.00,
        "80053": 342.00, "80048": 268.00, "84520": 72.00, "82565": 74.00, "82947": 56.00, "82962": 38.00,
        "83605": 214.00, "81001": 104.00, "87040": 312.00, "87070": 246.00, "87205": 96.00, "87077": 152.00,
        "87186": 188.00, "71046": 860.00, "J0696": 26.00, "J0456": 132.00, "J7120": 118.00, "J1644": 6.00,
        "pharmacy_dose": 18.00, "dose:insulin": 28.00, "oxygen_day": 165.00, "iv_supplies": 145.00,
        "room_0206": 10250.00, "room_0120": 6850.00,
    },
}
# Revenue codes for the laboratory, by hospital and section (Lakeshore bills chemistry and hematology under 0300,
# as Karly's account does).
LAB_REV = {"lakeshore": {"chem": "0300", "heme": "0300", "micro": "0306", "bank": "0302", "general": "0300"},
           "pinecrest": {"chem": "0301", "heme": "0305", "micro": "0306", "bank": "0302", "general": "0300"}}
ROOM_OF_UNIT = {"Progressive Care Unit": "room_0206", "Medical Unit 4 North": "room_0120",
                "Labor and Delivery": "room_0122", "L&D triage": "room_0122", "Mother-Baby Unit": "room_0122",
                "Obstetric OR": "room_0122", "Obstetric PACU": "room_0122"}
ITEMS = {  # item -> (revenue code, HCPCS or None, our short description)
    "room_0206": ("0206", None, "Progressive care room"), "room_0120": ("0120", None, "Medical unit room"),
    "room_0122": ("0122", None, "Obstetric room"), "room_0171": ("0171", None, "Newborn nursery, level I"),
    "99285": ("0450", "99285", "Emergency department visit, level 5"),
    "oxygen_day": ("0410", None, "Oxygen therapy, per day"), "iv_supplies": ("0270", None, "IV start supplies"),
    "foley": ("0272", None, "Urinary catheter"), "cervical_balloon": ("0272", None, "Cervical ripening balloon"),
    "iupc": ("0272", None, "Intrauterine pressure catheter"), "epidural_tray": ("0272", None, "Epidural tray"),
    "labor_care": ("0720", None, "Labor and delivery care"), "or_cesarean": ("0360", None, "Operating room, cesarean"),
    "anesthesia_labor": ("0370", None, "Anesthesia, labor epidural"),
    "anesthesia_cesarean": ("0370", None, "Anesthesia, cesarean"), "recovery": ("0710", None, "Recovery room"),
    "hearing_screen": ("0470", None, "Newborn hearing screen"), "pharmacy_dose": ("0250", None, "Pharmacy"),
    "P9016": ("0390", "P9016", "Red cells, leukocytes reduced, per unit"),
    "36430": ("0391", "36430", "Blood transfusion"),
    "90744": ("0636", "90744", "Hepatitis B vaccine, pediatric"), "90471": ("0771", "90471", "Vaccine given"),
    "71046": ("0324", "71046", "Chest x-ray, 2 views"),
}
# Drugs with their own HCPCS code: (MAR drug pattern, code, amount per billing unit, the unit's measure, IV only)
DRUG_CODES = [
    (r"^ceftriaxone", "J0696", 250.0, "mg", False), (r"^azithromycin", "J0456", 500.0, "mg", True),
    (r"^cefazolin", "J0690", 500.0, "mg", False), (r"^heparin", "J1644", 1000.0, "units", False),
    (r"^enoxaparin", "J1650", 10.0, "mg", False), (r"^magnesium sulfate", "J3475", 500.0, "mg", False),
    (r"^oxytocin", "J2590", 10.0, "units", False), (r"^carboprost", "J0675", 100.0, "mcg", False),
    (r"^labetalol", "J1920", 5.0, "mg", True), (r"^phytonadione", "J3430", 1.0, "mg", False),
    (r"^lactated Ringer", "J7120", 1000.0, "mL", False),
]
DRUG_WORDS = {"J0696": "Ceftriaxone, per 250 mg", "J0456": "Azithromycin, 500 mg", "J0690": "Cefazolin, 500 mg",
              "J1644": "Heparin, per 1,000 units", "J1650": "Enoxaparin, 10 mg",
              "J3475": "Magnesium sulfate, per 500 mg", "J2590": "Oxytocin, up to 10 units",
              "J0675": "Carboprost, 0.1 mg", "J1920": "Labetalol, 5 mg", "J3430": "Vitamin K, per 1 mg",
              "J7120": "Lactated Ringer's, up to 1,000 mL"}
# Laboratory: panels (code, section, our words, the tests the record holds for it, the tests a draw must hold to be
# the panel without an order naming it, and the order words that name it)
PANELS = [
    ("80053", "chem", "Comprehensive metabolic panel",
     {"albumin", "alt", "ast", "bilirubin", "bun", "creatinine", "glucose", "potassium", "sodium"},
     {"albumin", "alt", "ast", "bilirubin", "creatinine", "glucose", "potassium", "sodium"},
     r"\bCMP\b|comprehensive metabolic"),
    ("80048", "chem", "Basic metabolic panel", {"bun", "creatinine", "glucose", "potassium", "sodium"},
     {"bun", "creatinine", "glucose", "potassium", "sodium"}, r"\bBMP\b|basic metabolic"),
    ("85025", "heme", "Blood count with differential", {"wbc", "hgb", "hct", "platelets", "bands"},
     {"wbc", "hgb", "hct", "platelets", "bands"}, r"\bCBC with diff"),
    ("85027", "heme", "Blood count", {"wbc", "hgb", "hct", "platelets"}, {"wbc", "hgb", "hct", "platelets"},
     r"\bCBC\b(?! with diff)"),
]
SINGLE_TESTS = {"lactate": ("83605", "chem", "Lactate"), "inr": ("85610", "heme", "Prothrombin time and INR"),
                "fibrinogen": ("85384", "heme", "Fibrinogen"), "uric_acid": ("84550", "chem", "Uric acid"),
                "troponin": ("84484", "chem", "Troponin"), "bnp": ("83880", "chem", "BNP"),
                "alt": ("84460", "chem", "ALT"), "ast": ("84450", "chem", "AST"),
                "creatinine": ("82565", "chem", "Creatinine"), "bun": ("84520", "chem", "BUN"),
                "glucose": ("82947", "chem", "Glucose"), "hgb": ("85018", "heme", "Hemoglobin"),
                "hct": ("85014", "heme", "Hematocrit"), "platelets": ("85049", "heme", "Platelet count"),
                "wbc": ("85048", "heme", "White cell count")}
LAB_WORDS = {"82962": "Glucose, point of care", "84156": "Urine protein", "82570": "Urine creatinine",
             "81001": "Urinalysis with microscopy", "87040": "Blood culture", "87070": "Sputum culture",
             "87205": "Gram stain", "87077": "Culture identification", "87186": "Antibiotic susceptibility",
             "86900": "ABO blood type", "86901": "Rh type", "86850": "Antibody screen",
             "86920": "Crossmatch, per unit", "86880": "Direct antiglobulin test",
             "88720": "Bilirubin, transcutaneous", "S3620": "Newborn metabolic screen"}


# --- small helpers ------------------------------------------------------------------------------------------------------
def _t(x) -> dt.datetime | None:
    if isinstance(x, dt.datetime):
        return x
    try:
        return dt.datetime.fromisoformat(str(x)) if x else None
    except ValueError:
        return None


def _iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S")


def _money(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def _amount(r: dict, measure: str) -> float | None:
    """A MAR dose in the billing unit's measure (g to mg, mg to mcg); None when the dose is a rate."""
    try:
        v = float(str(r.get("dose")).replace(",", ""))
    except (TypeError, ValueError):
        return None
    u = str(r.get("unit") or "").strip().lower()
    if "/" in u and not u.startswith("units/"):
        return None
    factor = {("g", "mg"): 1000.0, ("mg", "mg"): 1.0, ("mg", "mcg"): 1000.0, ("mcg", "mcg"): 1.0,
              ("units", "units"): 1.0, ("unit", "units"): 1.0, ("ml", "ml"): 1.0}.get((u.split("/")[0], measure.lower()))
    return v * factor if factor else None


def _rate(r: dict) -> tuple[float, str] | None:
    """A continuous infusion's rate per hour: (amount, measure)."""
    m = re.fullmatch(r"(g|mg|ml|mu)/(hr|min)", str(r.get("unit") or "").strip().lower())
    if not m:
        return None
    v = float(str(r.get("dose")).replace(",", ""))
    per_hour = v * (60.0 if m.group(2) == "min" else 1.0)
    unit = m.group(1)
    if unit == "g":
        return per_hour * 1000.0, "mg"
    if unit == "mu":
        return per_hour / 1000.0, "units"
    return per_hour, "mg" if unit == "mg" else "mL"


def _days(a: dt.date, b: dt.date) -> list[dt.date]:
    return [a + dt.timedelta(days=i) for i in range((b - a).days)]


def _ref(table: str, r: dict) -> dict:
    """A basis entry: the record row's table and the keys that find it."""
    if table == "mar":
        return {"table": "mar", "ts": r["ts"], "drug": r["drug"]}
    if table == "lab":
        return {"table": "lab", "ts": r["ts"], "test": r["test"]}
    if table == "orders":
        return {"table": "orders", "ts": r["ts"], "kind": r["kind"], "detail": r["detail"]}
    if table == "flowsheet":
        return {"table": "flowsheet", "ts": r["ts"], "measure": r["measure"]}
    if table == "adt":
        return {"table": "adt", "ts": r["ts"], "event": r["event"], "unit": r.get("unit")}
    raise ValueError(table)


# --- the code check ---------------------------------------------------------------------------------------------------
_ADD_B: set[str] | None = None


def addendum_b_codes() -> set[str]:
    """Every HCPCS and CPT code in CMS's CY2026 OPPS Addendum B (October 2026 release)."""
    global _ADD_B
    if _ADD_B is None:
        with zipfile.ZipFile(ADDENDUM_B) as z:
            name = next(n for n in z.namelist() if n.endswith(".txt"))
            text = z.read(name).decode("latin-1")
        _ADD_B = {m.group(1) for m in re.finditer(r"^([0-9A-Z]\d{3}[0-9A-Z])\t", text, re.M)}
    return _ADD_B


_HCPCS: dict[str, dict] | None = None


def hcpcs_codes() -> dict[str, dict]:
    """CMS's HCPCS Level II file (October 2026 quarter), by code."""
    global _HCPCS
    if _HCPCS is None:
        from ccc.refdata.hcpcs import read_alpha_numeric  # noqa: PLC0415

        _HCPCS = {r["code"]: r for r in read_alpha_numeric(HCPCS_FILE) if not r["modifier"]}
    return _HCPCS


def check_code(code: str, on: dt.date) -> str:
    """Where the code is found for its date: CMS's HCPCS file for Level II codes, Addendum B for CPT codes."""
    if code[:1].isalpha():
        r = hcpcs_codes().get(code)
        added = dt.date.fromisoformat(r["added"]) if r and r.get("added") else None
        ended = dt.date.fromisoformat(r["terminated"]) if r and r.get("terminated") else None
        if not r or (added and added > on) or (ended and ended <= on):
            raise ValueError(f"HCPCS {code} isn't valid on {on}")
        return "hcpcs-2026-10"
    if code not in addendum_b_codes():
        raise ValueError(f"CPT {code} isn't in the CY2026 OPPS Addendum B")
    return "opps-addendum-b-2026-10"


# --- the itemizer ---------------------------------------------------------------------------------------------------------
class Itemizer:
    def __init__(self, case: dict, har: str, case_dir: Path | None = None):
        self.case, self.har = case, har
        self.acct = next(a for a in case["hsp_accounts"] if a["hsp_account_id"] == har)
        self.enc = next(e for e in case["encounters"] if e.get("hsp_account_id") == har)
        self.csn = self.enc["csn"]
        self.hospital = self.enc["hospital_id"]
        self.prices = PRICES[self.hospital]
        self.admit, self.disch = _t(self.enc["admit_ts"]), _t(self.enc["discharge_ts"])
        mine = lambda k: [r for r in case.get(k) or [] if str(r.get("csn")) == self.csn and r.get("ts")]  # noqa: E731
        self.mar, self.lab, self.orders, self.flowsheet = mine("mar"), mine("lab"), mine("orders"), mine("flowsheet")
        self.adt = sorted(self.enc.get("adt") or [], key=lambda a: a["ts"])
        self.notes = [dict(n) for n in case.get("notes") or [] if str(n.get("csn")) == self.csn]
        for n in self.notes:
            if not n.get("text") and n.get("path") and case_dir:
                n["text"] = (case_dir / n["path"]).read_text()
        self.px = [p for p in case.get("account_px") or [] if p.get("hsp_account_id") == har]
        self.lines: list[dict] = []
        self._resulted: set[tuple[str, str]] = set()

    def price(self, item: str) -> float:
        p = self.prices.get(item)
        if p is None:
            p = PRICES["lakeshore"].get(item)
        if p is None:
            raise KeyError(f"no price for {item} at {self.hospital}")
        return p

    def add(self, item: str, on: dt.date, units: float, basis: list[dict], description: str | None = None,
            hcpcs: str | None = None, revenue: str | None = None, price: float | None = None, note: str | None = None):
        rev, code, words = ITEMS.get(item, (None, None, None))
        units = int(units)
        if units <= 0:
            return
        if BALANCE.get(self.har) in (item, hcpcs):
            each = 0.0
        else:
            each = self.price(item) if price is None else price
        self.lines.append({"item": item, "revenue_code": revenue or rev, "hcpcs": hcpcs or code, "modifiers": [],
                           "units": units, "charge": _money(each * units), "service_date": on.isoformat(),
                           "description": description or words, "basis": basis, "basis_note": note})

    # rooms: the unit at each midnight; a newborn's nursery from the admission order
    def rooms(self):
        if not self.adt:
            adm = next((o for o in self.orders if o["kind"] == "admission"), None)
            for d in _days(self.admit.date(), self.disch.date()):
                self.add("room_0171", d, 1, [_ref("orders", adm)] if adm else [],
                         note=f"In the nursery at midnight on {d:%m/%d}")
            return
        for d in _days(self.admit.date(), self.disch.date()):
            midnight = dt.datetime.combine(d, dt.time(23, 59, 59))
            at = [a for a in self.adt if _t(a["ts"]) <= midnight]
            if not at:
                continue
            a = at[-1]
            item = ROOM_OF_UNIT.get(a.get("unit") or "")
            if not item:
                raise ValueError(f"no room for unit {a.get('unit')} on {d}")
            self.add(item, d, 1, [_ref("adt", a)], note=f"{a.get('unit')} at midnight on {d:%m/%d}")

    def ed_visit(self):
        first = self.adt[0] if self.adt else None
        if not first or first.get("unit") != "Emergency Department":
            return
        inpt = next((a for a in self.adt if a["event"] == "inpatient_order"), None)
        until = _t(inpt["ts"]) if inpt else self.disch
        ed_orders = [o for o in self.orders if _t(o["ts"]) <= until]
        self.add("99285", _t(first["ts"]).date(), 1, [_ref("adt", first)] + [_ref("orders", o) for o in ed_orders],
                 note="Seen in the emergency department, then admitted from it")

    # pharmacy
    def pharmacy(self):
        coded: dict[tuple[str, dt.date], dict] = {}
        doses: dict[dt.date, list[dict]] = {}
        for r in sorted(self.mar, key=lambda r: r["ts"]):
            drug = r.get("drug") or ""
            if re.search(r"red blood cells", drug, re.I):
                self.blood(r)
                continue
            if re.search(r"hepatitis b vaccine", drug, re.I):
                on = _t(r["ts"]).date()
                self.add("90744", on, 1, [_ref("mar", r)], note="The hepatitis B vaccine dose")
                self.add("90471", on, 1, [_ref("mar", r)], note="Giving the hepatitis B vaccine")
                continue
            spec = next((s for s in DRUG_CODES if re.search(s[0], drug, re.I)
                         and (not s[4] or re.search(r"\bIV\b", r.get("route") or ""))), None)
            if not spec:
                doses.setdefault(_t(r["ts"]).date(), []).append(r)
                continue
            amounts, stop = self._given(r, spec)
            for on, amount in amounts.items():
                k = (spec[1], on)
                c = coded.setdefault(k, {"amount": 0.0, "rows": [], "stops": [], "spec": spec})
                c["amount"] += amount
                if r not in c["rows"]:
                    c["rows"].append(r)
                if stop and stop not in c["stops"]:
                    c["stops"].append(stop)
        for (code, on), c in sorted(coded.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            per, measure = c["spec"][2], c["spec"][3]
            units = math.ceil(round(c["amount"] / per, 6))
            basis = [_ref("mar", r) for r in c["rows"]] + [_ref(t, x) for t, x in c["stops"]]
            self.add("drug", on, units, basis, description=DRUG_WORDS[code],
                     hcpcs=code, revenue="0636" if code != "J7120" else "0258", price=self.price(code),
                     note=f"{_fmt(c['amount'])} {measure} given" if code != "J7120" else None)
        for on, rows in sorted(doses.items()):
            total = sum(self._dose_price(r) for r in rows)
            n = len(rows)
            self.add("pharmacy_dose", on, n, [_ref("mar", r) for r in rows], price=total / n,
                     description=f"Pharmacy, {n} dose{'s' if n > 1 else ''}",
                     note=", ".join(dict.fromkeys(r["drug"] for r in rows)))

    def _dose_price(self, r: dict) -> float:
        drug = r.get("drug") or ""
        for k, v in sorted(((k, v) for k, v in {**PRICES["lakeshore"], **self.prices}.items()
                            if k.startswith("dose:")), key=lambda kv: -len(kv[0])):
            if re.search(k[5:], drug, re.I):
                return self.prices.get(k, v)
        return self.price("pharmacy_dose")

    def _given(self, r: dict, spec: tuple) -> tuple[dict[dt.date, float], tuple | None]:
        """The amount given, by date: a dose as charted, or a continuous infusion's rate over its running time; and
        the record row that ends the infusion (an order that stops it, or a transfer), when that isn't the next rate."""
        start = _t(r["ts"])
        rate = _rate(r)
        if spec[1] == "J7120":
            return self._bags(r, rate)
        if not rate:
            return {start.date(): _amount(r, spec[3]) or 0.0}, None
        stop, why = self._stop(r)
        out: dict[dt.date, float] = {}
        t = start
        while t < stop:
            nxt = min(stop, dt.datetime.combine(t.date() + dt.timedelta(days=1), dt.time(0)))
            out[t.date()] = out.get(t.date(), 0.0) + rate[0] * (nxt - t).total_seconds() / 3600.0
            t = nxt
        return out, why

    def _stop(self, r: dict) -> tuple[dt.datetime, tuple | None]:
        """When a continuous infusion stops: the next rate for the same drug, the order that stops it, or the next
        transfer (to the operating room) for the labor oxytocin; with the row that stops it, when it isn't a rate."""
        start, drug = _t(r["ts"]), r["drug"]
        cands = [(_t(x["ts"]), None) for x in self.mar if x["drug"] == drug and _t(x["ts"]) > start]
        cands += [(_t(o["ts"]), ("orders", o)) for o in self.orders if _t(o["ts"]) > start and re.search(
            rf"\bDiscontinue {re.escape(drug.split()[0])}", o.get("detail") or "", re.I)]
        if re.match(r"oxytocin", drug, re.I):
            cands += [(_t(a["ts"]), ("adt", a)) for a in self.adt if a["event"] == "transfer" and _t(a["ts"]) > start]
        return min(cands, key=lambda c: c[0]) if cands else (self.disch, None)

    def _bags(self, r: dict, rate) -> dict[dt.date, float]:
        """Bags of lactated Ringer's (up to 1,000 mL each): a bolus by its volume; an infusion by the bags hung over
        its running time (one bag when no stop is charted)."""
        start = _t(r["ts"])
        if not rate:
            return {start.date(): float(math.ceil(float(r["dose"]) / 1000.0)) * 1000.0}, None
        order = next((o for o in self.orders if _t(o["ts"]) > start and re.search(
            r"\bDiscontinue lactated Ringer", o.get("detail") or "", re.I)), None)
        if not order:
            return {start.date(): 1000.0}, None
        out: dict[dt.date, float] = {}
        hours_per_bag = 1000.0 / rate[0]
        t = start
        while t < _t(order["ts"]):
            out[t.date()] = out.get(t.date(), 0.0) + 1000.0
            t += dt.timedelta(hours=hours_per_bag)
        return out, ("orders", order)

    def blood(self, r: dict):
        on = _t(r["ts"]).date()
        units = int(float(r.get("dose") or 1))
        order = [o for o in self.orders if o["kind"] == "transfusion"]
        xm = [x for x in self.lab if x["test"] == "type_screen" and re.search(r"crossmatch", x.get("text") or "", re.I)]
        basis = [_ref("mar", r)] + [_ref("orders", o) for o in order] + [_ref("lab", x) for x in xm]
        self.add("P9016", on, units, basis, note="The red cell unit issued and given")
        self.add("36430", on, 1, [_ref("mar", r)] + [_ref("orders", o) for o in order], note="The transfusion")

    # laboratory
    def laboratory(self):
        rev = LAB_REV[self.hospital]
        by_ts: dict[str, list[dict]] = {}
        for r in self.lab:
            by_ts.setdefault(r["ts"], []).append(r)
        for ts in sorted(by_ts):
            rows = by_ts[ts]
            t = _t(ts)
            on = t.date()
            tests = {r["test"] for r in rows}
            order = self._lab_order(t)
            used: set[str] = set()
            for code, section, words, held, core, named in PANELS:
                have = (tests & held) - used
                by_order = bool(order and re.search(named, order["detail"]) and len(have) >= 2
                                and (order["ts"], code) not in self._resulted)
                if (by_order or core <= tests - used) and have:
                    if by_order:
                        self._resulted.add((order["ts"], code))
                    basis = ([_ref("orders", order)] if by_order else []) + [_ref("lab", r) for r in rows
                                                                              if r["test"] in have]
                    self.add("lab", on, 1, basis, description=words, hcpcs=code, revenue=rev[section],
                             price=self.price(code))
                    used |= have
            for r in rows:
                if r["test"] in used:
                    continue
                self._single(r, order, rev)
        ua = [o for o in self.orders if o["kind"] == "lab_result" and o["detail"].startswith("Urinalysis")]
        for o in ua:
            code = "81001" if re.search(r"per high-power field|microscop", o["detail"], re.I) else "81003"
            self.add("lab", _t(o["ts"]).date(), 1, [_ref("orders", o)], description=LAB_WORDS.get(code),
                     hcpcs=code, revenue=rev["general"], price=self.price(code))
        for o in self.orders:
            if re.search(r"newborn metabolic screen", o.get("detail") or "", re.I):
                self.add("lab", _t(o["ts"]).date(), 1, [_ref("orders", o)], description=LAB_WORDS["S3620"],
                         hcpcs="S3620", revenue=rev["general"], price=self.price("S3620"))

    def _lab_order(self, t: dt.datetime) -> dict | None:
        """The lab order behind a draw: the latest one placed within three hours before it (or minutes after, when the
        draw came first)."""
        cands = [o for o in self.orders if o["kind"] == "lab"
                 and t - dt.timedelta(hours=3) <= _t(o["ts"]) <= t + dt.timedelta(minutes=15)]
        return max(cands, key=lambda o: o["ts"]) if cands else None

    def _single(self, r: dict, order: dict | None, rev: dict):
        on, test, text = _t(r["ts"]).date(), r["test"], r.get("text") or ""
        t = _t(r["ts"])
        named = order if order and _names(order["detail"], test) else next(
            (o for o in sorted(self.orders, key=lambda o: o["ts"], reverse=True) if o["kind"] == "lab"
             and _t(o["ts"]).date() == on and _t(o["ts"]) <= t and _names(o["detail"], test)), None)
        basis = ([_ref("orders", named)] if named else []) + [_ref("lab", r)]
        if test == "glucose" and re.search(r"point of care", text, re.I):
            return self.add("lab", on, 1, [_ref("lab", r)], description=LAB_WORDS["82962"], hcpcs="82962",
                            revenue=rev["general"], price=self.price("82962"))
        if test in SINGLE_TESTS:
            code, section, words = SINGLE_TESTS[test]
            return self.add("lab", on, 1, basis, description=words, hcpcs=code, revenue=rev[section],
                            price=self.price(code))
        if test == "protein_creatinine_ratio":
            for code in ("84156", "82570"):
                self.add("lab", on, 1, basis, description=LAB_WORDS[code], hcpcs=code, revenue=rev["chem"],
                         price=self.price(code))
            return None
        if test == "blood_culture" and re.search(r"collected", text, re.I):
            return self.add("lab", on, 1, basis, description=LAB_WORDS["87040"], hcpcs="87040", revenue=rev["micro"],
                            price=self.price("87040"))
        if test == "sputum_culture":
            if re.search(r"collected", text, re.I):
                return self.add("lab", on, 1, basis, description=LAB_WORDS["87070"], hcpcs="87070",
                                revenue=rev["micro"], price=self.price("87070"))
            if re.search(r"gram stain", text, re.I):
                return self.add("lab", on, 1, [_ref("lab", r)], description=LAB_WORDS["87205"], hcpcs="87205",
                                revenue=rev["micro"], price=self.price("87205"))
            if re.search(r"^Final:", text):
                self.add("lab", on, 1, [_ref("lab", r)], description=LAB_WORDS["87077"], hcpcs="87077",
                         revenue=rev["micro"], price=self.price("87077"))
                if re.search(r"susceptib", text, re.I):
                    self.add("lab", on, 1, [_ref("lab", r)], description=LAB_WORDS["87186"], hcpcs="87186",
                             revenue=rev["micro"], price=self.price("87186"))
            return None
        if test == "type_screen":
            if re.search(r"crossmatch", text, re.I):
                n = int((re.search(r"(\d+) units? issued", text) or [None, 1])[1])
                xo = [o for o in self.orders if o["kind"] == "lab" and re.search(r"crossmatch", o["detail"], re.I)]
                return self.add("lab", on, n, [_ref("orders", o) for o in xo] + [_ref("lab", r)],
                                description=LAB_WORDS["86920"], hcpcs="86920", revenue=rev["bank"],
                                price=self.price("86920"))
            codes = ["86900", "86901"] + (["86880"] if re.search(r"\bDAT\b", text) else []) + \
                (["86850"] if re.search(r"antibody screen", text, re.I) else [])
            for code in codes:
                self.add("lab", on, 1, basis, description=LAB_WORDS[code], hcpcs=code, revenue=rev["bank"],
                         price=self.price(code))
            return None
        if test == "bilirubin" and re.search(r"transcutaneous", text, re.I):
            return self.add("lab", on, 1, [_ref("lab", r)], description=LAB_WORDS["88720"], hcpcs="88720",
                            revenue=rev["general"], price=self.price("88720"))
        return None

    # imaging, oxygen, supplies
    def imaging(self):
        for o in self.orders:
            if o["kind"] == "imaging" and re.search(r"XR chest 2 views", o["detail"]):
                res = next((x for x in self.orders if x["kind"] == "imaging_result"
                            and x["detail"].startswith(o["detail"])), None)
                self.add("71046", _t((res or o)["ts"]).date(), 1, [_ref("orders", o)] + (
                    [_ref("orders", res)] if res else []))

    def oxygen(self):
        dev = sorted((r for r in self.flowsheet if r["measure"] == "o2_device"), key=lambda r: r["ts"])
        on_o2: dict[dt.date, list[dict]] = {}
        for i, r in enumerate(dev):
            if re.search(r"room air", r.get("text") or "", re.I):
                continue
            start = _t(r["ts"])
            stop = _t(dev[i + 1]["ts"]) if i + 1 < len(dev) else self.disch
            for d in sorted({start.date() + dt.timedelta(days=k) for k in range((stop.date() - start.date()).days + 1)}):
                on_o2.setdefault(d, [r] + ([dev[i + 1]] if i + 1 < len(dev) else []))
        flows = [r for r in self.flowsheet if r["measure"] == "o2_lpm"]
        for d, rows in sorted(on_o2.items()):
            basis = [_ref("flowsheet", r) for r in rows] + [_ref("flowsheet", f) for f in flows
                                                             if _t(f["ts"]).date() == d]
            self.add("oxygen_day", d, 1, basis, note=f"On oxygen on {d:%m/%d}")

    def supplies(self):
        iv = next((r for r in sorted(self.mar, key=lambda r: r["ts"]) if re.search(r"\bIV\b", r.get("route") or "")),
                  None)
        if iv:
            self.add("iv_supplies", _t(iv["ts"]).date(), 1, [_ref("mar", iv)], note="Peripheral IV started")
        for pat, item in ((r"\bFoley catheter\b", "foley"), (r"Transcervical balloon placed", "cervical_balloon"),
                          (r"^Labor epidural$", "epidural_tray"), (r"Intrauterine pressure catheter placed", "iupc")):
            for o in self.orders:
                if re.search(pat, o.get("detail") or ""):
                    self.add(item, _t(o["ts"]).date(), 1, [_ref("orders", o)])
                    break

    # the obstetric suites
    def obstetrics(self):
        units = [a.get("unit") for a in self.adt]
        if not any(u in ("L&D triage", "Labor and Delivery") for u in units):
            return
        adm = [o for o in self.orders if o["kind"] in ("admission",) or re.search(r"^Induction of labor", o["detail"])]
        self.add("labor_care", self.admit.date(), 1, [_ref("adt", self.adt[0])] + [_ref("orders", o) for o in adm],
                 note="Triage, then labor from the inpatient order to the move to the operating room")
        ces = next((p for p in self.px if p["code"].startswith("10D00Z")), None)
        if ces:
            surg = [o for o in self.orders if o["kind"] == "surgery"]
            t_or = next((a for a in self.adt if a.get("unit") == "Obstetric OR"), None)
            t_pacu = next((a for a in self.adt if a.get("unit") == "Obstetric PACU"), None)
            self.add("or_cesarean", dt.date.fromisoformat(ces["px_date"]), 1,
                     [_ref("orders", o) for o in surg] + [_ref("adt", a) for a in (t_or, t_pacu) if a],
                     note="In the operating room from the transfer to the move to recovery")
        for n in self.notes:
            if n.get("kind") != "anesthesia":
                continue
            for m in re.finditer(r"Total (labor analgesia time|anesthesia time for the cesarean): (\d+) minutes",
                                 n.get("text") or ""):
                item = "anesthesia_labor" if m.group(1).startswith("labor") else "anesthesia_cesarean"
                self.add(item, _t(n["service_from"]).date(), 1,
                         [{"table": "notes", "note_id": n["note_id"], "quote": m.group(0)}],
                         note=f"{m.group(2)} minutes")
        pacu = next((i for i, a in enumerate(self.adt) if a.get("unit") == "Obstetric PACU"), None)
        if pacu is not None:
            rows = self.adt[pacu:pacu + 2]
            self.add("recovery", _t(rows[0]["ts"]).date(), 1, [_ref("adt", a) for a in rows],
                     note="From the operating room to the mother-baby unit")

    def newborn_screens(self):
        for o in self.orders:
            if re.search(r"Newborn hearing screen", o.get("detail") or ""):
                self.add("hearing_screen", _t(o["ts"]).date(), 1, [_ref("orders", o)], price=0.0)

    def build(self) -> list[dict]:
        self.rooms()
        self.ed_visit()
        self.obstetrics()
        self.pharmacy()
        self.laboratory()
        self.imaging()
        self.oxygen()
        self.supplies()
        self.newborn_screens()
        self.merge()
        self.balance()
        lines = sorted(self.lines, key=lambda x: (x["revenue_code"], x["service_date"], x["hcpcs"] or "",
                                                  x["description"] or ""))
        out = []
        for i, ln in enumerate(lines, 1):
            out.append({"hsp_account_id": self.har, "line": i, "revenue_code": ln["revenue_code"],
                        "hcpcs": ln["hcpcs"], "modifiers": ln["modifiers"], "units": ln["units"],
                        "charge": ln["charge"], "service_date": ln["service_date"], "description": ln["description"],
                        "basis": ln["basis"], "basis_note": ln["basis_note"], "simulated": True})
        return out

    def merge(self):
        """One line per item, code and date: units add up, and the basis keeps every row."""
        out: dict[tuple, dict] = {}
        for ln in self.lines:
            k = (ln["revenue_code"], ln["hcpcs"], ln["service_date"], ln["description"], ln["item"])
            if k in out and ln["item"] not in ("pharmacy_dose",) and not ln["item"].startswith("room_"):
                m = out[k]
                m["units"] += ln["units"]
                m["charge"] = _money(m["charge"] + ln["charge"])
                m["basis"] += [b for b in ln["basis"] if b not in m["basis"]]
            else:
                out[k] = ln
        self.lines = list(out.values())

    def balance(self):
        item = BALANCE[self.har]
        ln = next(x for x in self.lines if x["item"] == item or x["hcpcs"] == item)
        others = sum(Decimal(str(x["charge"])) for x in self.lines if x is not ln)
        rest = Decimal(str(self.acct["total_charges"])) - others
        if rest <= 0:
            raise ValueError(f"account {self.har}: the other lines already exceed the total by {-rest}")
        ln["charge"] = float(rest)


def _names(detail: str, test: str) -> bool:
    words = {"lactate": r"lactate", "inr": r"PT/INR|\bINR\b", "fibrinogen": r"fibrinogen", "uric_acid": r"uric acid",
             "troponin": r"troponin", "bnp": r"\bBNP\b", "blood_culture": r"blood cultures?",
             "sputum_culture": r"sputum culture", "protein_creatinine_ratio": r"protein-creatinine",
             "type_screen": r"type and screen|crossmatch", "hgb": r"\bhemoglobin\b"}.get(test)
    return bool(words and re.search(words, detail, re.I))


def _fmt(v: float) -> str:
    return f"{v:,.0f}" if abs(v - round(v)) < 1e-6 else f"{v:,.2f}"


def itemize(har: str, case: dict | None = None) -> list[dict]:
    case_dir = paths.CASES / ACCOUNTS[har]
    case = case or json.loads((case_dir / "case.json").read_text())
    return Itemizer(case, har, case_dir).build()


def check(lines: list[dict], case: dict) -> list[str]:
    """Totals, dates and codes: the problems, none when the lines are sound."""
    problems = []
    for har in sorted({ln["hsp_account_id"] for ln in lines}):
        mine = [ln for ln in lines if ln["hsp_account_id"] == har]
        acct = next(a for a in case["hsp_accounts"] if a["hsp_account_id"] == har)
        total = sum(Decimal(str(ln["charge"])) for ln in mine)
        if total != Decimal(str(acct["total_charges"])):
            problems.append(f"{har}: lines add up to {total}, the account's total is {acct['total_charges']}")
        a, b = dt.date.fromisoformat(acct["admit_date"]), dt.date.fromisoformat(acct["discharge_date"])
        for ln in mine:
            on = dt.date.fromisoformat(ln["service_date"])
            if not a <= on <= b:
                problems.append(f"{har} line {ln['line']}: {on} is outside {a} to {b}")
            if ln["hcpcs"]:
                try:
                    check_code(ln["hcpcs"], on)
                except ValueError as e:
                    problems.append(f"{har} line {ln['line']}: {e}")
            if ln["charge"] <= 0 or ln["units"] <= 0:
                problems.append(f"{har} line {ln['line']}: no charge or units")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=paths.GENERATED / "itemized_charges.json")
    args = ap.parse_args(argv)
    out, problems = {}, []
    for har, case_id in ACCOUNTS.items():
        case = json.loads((paths.CASES / case_id / "case.json").read_text())
        lines = itemize(har, case)
        problems += check(lines, case)
        out.setdefault(case_id, []).extend(lines)
    if problems:
        for p in problems:
            print("PROBLEM", p)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"about": "Simulated itemized facility charges built from the record "
                                             "(ccc/reconcile/charges.py). Add each case's lines to its account_lines.",
                                    "cases": out}, indent=1) + "\n")
    for case_id, lines in out.items():
        for har in sorted({ln["hsp_account_id"] for ln in lines}):
            mine = [ln for ln in lines if ln["hsp_account_id"] == har]
            print(f"{case_id} {har}: {len(mine)} lines, {sum(ln['charge'] for ln in mine):,.2f}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

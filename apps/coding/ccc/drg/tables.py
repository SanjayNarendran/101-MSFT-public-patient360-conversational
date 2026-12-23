"""Parsers for CMS's IPPS tables (5, 6I, 6J, 6K, 1A-1E, 2) and NC Medicaid's DRG files."""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from pathlib import Path


def _text(path: Path) -> str:
    return Path(path).read_bytes().decode("cp1252")


def _num(s) -> float | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip().replace("$", "").replace(",", "").replace('"', "")
    if s in ("", ".", "-", "Not Applicable"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _code(s: str) -> str:
    return s.replace(".", "").strip().upper()


# --------------------------------------------------------------------------------------------- Table 5

def parse_table5(path: Path) -> list[dict]:
    """MS-DRG rows: drg, post_acute, special_pay, mdc, type, title, both weights, GMLOS, AMLOS."""
    rows = []
    for r in csv.reader(io.StringIO(_text(path)), delimiter="\t"):
        if not r or not re.fullmatch(r"\d{3}", r[0].strip()):
            continue
        r = [c.strip() for c in r] + [""] * 10
        mdc = r[3] or None
        rows.append({
            "drg": r[0], "post_acute": r[1].lower() == "yes", "special_pay": r[2].lower() == "yes",
            "mdc": None if mdc in (None, "", " ") else mdc, "type": r[4] if r[4] not in ("**", "") else None,
            "title": r[5], "weight": _num(r[6]), "weight_capped": _num(r[7]), "gmlos": _num(r[8]),
            "amlos": _num(r[9]),
        })
    return rows


# --------------------------------------------------------------------------------------------- Tables 6I, 6J, 6K

def parse_cc_list(path: Path) -> list[tuple[str, str]]:
    """Table 6I or 6J: (code, description)."""
    out = []
    for line in _text(path).splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and re.fullmatch(r"[A-Z][0-9A-Z][0-9A-Z](\.[0-9A-Z]{1,4})?", parts[0].strip()):
            out.append((_code(parts[0]), parts[1].strip().strip('"')))
    return out


_P1 = re.compile(r"^ ([A-Z][0-9A-Z]{2,6})\s+(CC|MCC)\s+(?:(\d{2})\s+)?(?:(\d{4}):([\d,]+) codes?|No Excl)\s+(.*)$")
_MEMBER = re.compile(r"^  ([A-Z][0-9A-Z]{2,6})\s+(.*)$")


def parse_table6k(path: Path) -> dict:
    """Table 6K: part 1 (CC/MCC with HAC and PDX collection), the collections, part 2 (alive only), part 3."""
    part1, collections, alive, drg_excl = [], {}, [], []
    section, current, p3 = "head", None, None
    for line in _text(path).splitlines():
        head = re.match(r"^(?:Appendix )?K Part ([123])\b", line)
        if head:
            section, current = {"1": "p1", "2": "p2", "3": "p3"}[head.group(1)], None
            continue
        if section in ("p1", "collections"):
            m = _P1.match(line)
            if m and section == "p1":
                part1.append({"code": m.group(1), "level": m.group(2), "hac": m.group(3),
                              "collection": m.group(4), "pdx_count": int(m.group(5).replace(",", "")) if m.group(5) else 0,
                              "label": m.group(6).strip()})
                continue
            if line.startswith("PDX collection "):
                section = "collections"
                current = line.split()[-1]
                collections[current] = []
                continue
            if section == "collections" and current:
                mm = _MEMBER.match(line)
                if mm:
                    collections[current].append(mm.group(1))
            continue
        if section == "p2":
            mm = _MEMBER.match(line)
            if mm:
                alive.append(mm.group(1))
            continue
        if section == "p3":
            h = re.match(r"^MDC (\d{2}) DRGs? ([\d-]+) (.*)$", line)
            if h:
                p3 = {"mdc": h.group(1), "drgs": h.group(2), "title": h.group(3).strip()}
                continue
            mm = _MEMBER.match(line)
            if mm and p3:
                drg_excl.append({**p3, "code": mm.group(1)})
    return {"part1": part1, "collections": collections, "alive": alive, "drg_exclusions": drg_excl}


# --------------------------------------------------------------------------------------------- IPPS rates

_UPDATE_CASES = ["full", "no_ehr", "no_quality", "neither"]


def parse_ipps_table1(path: Path) -> list[dict]:
    """Tables 1A (wage index above 1) and 1B (at or below 1) operating amounts, and 1D, the capital rate."""
    text = _text(path)
    rows = list(csv.reader(io.StringIO(text), delimiter="\t"))
    out = []
    band = None
    for i, r in enumerate(rows):
        joined = " ".join(r)
        if "TABLE 1A" in joined:
            band = "gt1"
        elif "TABLE 1B" in joined:
            band = "le1"
        elif "TABLE 1C" in joined or "TABLE 1E" in joined:
            band = None
        if band and r and r[0].strip().startswith("$"):
            vals = [_num(x) for x in r if _num(x) is not None]
            share = re.search(r"\((\d+(?:\.\d+)?) PERCENT LABOR SHARE", " ".join(" ".join(x) for x in rows[i - 4:i]))
            share_v = float(share.group(1)) / 100 if share else (0.66 if band == "gt1" else 0.62)
            for k, case in enumerate(_UPDATE_CASES):
                if 2 * k + 1 < len(vals):
                    lab, non = vals[2 * k], vals[2 * k + 1]
                    out.append({"component": "operating", "wage_band": band, "update_case": case, "labor": lab,
                                "nonlabor": non, "labor_share": share_v, "rate": round(lab + non, 2)})
            band = None
        if "TABLE 1D" in joined:
            for r2 in rows[i + 1:i + 5]:
                if r2 and r2[0].strip() == "National":
                    v = _num(r2[1])
                    out.append({"component": "capital", "wage_band": "all", "update_case": "full", "labor": None,
                                "nonlabor": None, "labor_share": None, "rate": v})
                    break
    return out


def parse_ipps_table2(path: Path) -> list[dict]:
    rows = list(csv.reader(io.StringIO(_text(path)), delimiter="\t"))
    header = rows[1]
    cmi_year = re.search(r"Fiscal Year (\d{4})", header[1])
    out = []
    for r in rows[2:]:
        if not r or not re.fullmatch(r"\d{2}[0-9A-Z]\d{3}", r[0].strip()):
            continue
        r = r + [""] * 25
        wi = _num(r[6]) if _num(r[6]) is not None else _num(r[5])
        out.append({"ccn": r[0].strip(), "cmi": _num(r[1]), "cmi_year": f"FY{cmi_year.group(1)}" if cmi_year else None,
                    "wage_index": wi, "out_migration": _num(r[16]), "geo_cbsa": r[11].strip() or None,
                    "payment_cbsa": r[12].strip() or None, "county": r[17].strip() or None})
    return out


def parse_impact(zip_path: Path, which: str = "correction") -> dict[str, dict]:
    """IPPS impact file: per CCN wage index (with every adjustment, out-migration included), beds, bills, CMI."""
    import zipfile

    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".txt") and "description" not in n.lower()]
        want = [n for n in names if which in n.lower()]
        pick = want[0] if want else (names[0] if len(names) == 1 else
                                     next(n for n in names if "final" in n.lower()))
        text = zf.read(pick).decode("cp1252")
    rows = list(csv.reader(io.StringIO(text), delimiter="\t"))
    hdr_i = next(i for i, r in enumerate(rows) if r and r[0].strip() == "Provider Number")
    hdr = [h.strip() for h in rows[hdr_i]]
    col = {h: i for i, h in enumerate(hdr)}
    wage = next((i for i, h in enumerate(hdr) if re.fullmatch(r"FY ?\d{4} Wage Index", h)), None)
    cmi_cols = [i for i, h in enumerate(hdr) if re.fullmatch(r"CMIV\d+", h)]
    cmi = cmi_cols[-1] if cmi_cols else None
    out = {}
    for r in rows[hdr_i + 1:]:
        if not r or not re.fullmatch(r"\d{2}[0-9A-Z]\d{3}", r[0].strip()):
            continue

        def g(name):
            j = col.get(name)
            return _num(r[j]) if j is not None and j < len(r) else None

        out[r[0].strip()] = {"name": r[col["Name"]].strip() if "Name" in col else None,
                             "wage_index": _num(r[wage]) if wage is not None else None,
                             "out_migration": g("Section 505 Adjustment"), "beds": g("Beds"), "bills": g("Bills"),
                             "adc": g("Average Daily Census"), "medicare_pct": g("Medicare Percentage"),
                             "medicaid_pct": g("Medicaid Percentage"), "resident_to_bed": g("Resident to Bed Ratio"),
                             "cmi": _num(r[cmi]) if cmi is not None else None,
                             "cmi_label": hdr[cmi] if cmi is not None else None, "file": pick}
    return out


# --------------------------------------------------------------------------------------------- NC Medicaid

def _xlsx_rows(path: Path, sheet: str | None = None) -> list[tuple]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    return list(ws.iter_rows(values_only=True))


def _header_meta(rows: list[tuple]) -> dict:
    meta = {}
    for r in rows[:20]:
        cell = r[0] if r else None
        if isinstance(cell, str):
            m = re.search(r"Last updated? (\d{1,2}/\d{1,2}/\d{4})", cell)
            if m:
                meta["updated"] = dt.datetime.strptime(m.group(1), "%m/%d/%Y").date()
            m = re.search(r"Effective (\w+ \d{1,2}, \d{4}) through (\w+ \d{1,2}, \d{4})", cell)
            if m:
                meta["effective"] = dt.datetime.strptime(m.group(1), "%B %d, %Y").date()
                meta["through"] = dt.datetime.strptime(m.group(2), "%B %d, %Y").date()
            if "Grouper V" in cell or "Version" in cell:
                meta.setdefault("notes", []).append(cell.strip())
    return meta


def parse_nc_weights(path: Path) -> tuple[dict, list[dict]]:
    rows = _xlsx_rows(path)
    meta = _header_meta(rows)
    hdr = next(i for i, r in enumerate(rows) if r and r[0] == "Grouper Version")
    out = []
    for r in rows[hdr + 1:]:
        if not r or r[1] is None or _num(r[4]) is None:
            continue
        eff = r[3].date() if isinstance(r[3], dt.datetime) else None
        out.append({"grouper": int(r[0]) if r[0] else None, "drg": f"{int(r[1]):03d}", "title": str(r[2]).strip(),
                    "weight": _num(r[4]), "alos": _num(r[5]), "cost_outlier": _num(r[6]), "day_outlier": _num(r[7]),
                    "effective_on": eff})
    return meta, out


def medicaid_id_to_ccn(mid) -> str:
    """NC Medicaid IDs put a 0 after the state code: 3400014 -> CCN 340014."""
    s = str(mid).strip()
    if len(s) == 7 and s[2] == "0":
        return s[:2] + s[3:]
    return s


def parse_nc_base_rates(path: Path) -> tuple[dict, list[dict]]:
    rows = _xlsx_rows(path)
    meta = _header_meta(rows)
    hdr = next(i for i, r in enumerate(rows) if r and r[0] == "Medicaid ID")
    out = []
    for r in rows[hdr + 1:]:
        if not r or r[0] is None or r[4] is None:
            continue
        out.append({"medicaid_id": str(r[0]).strip(), "ccn": medicaid_id_to_ccn(r[0]), "npi": str(r[1]).strip(),
                    "org_name": str(r[2] or "").strip(), "dba_name": str(r[3] or "").strip(),
                    "base_rate": float(r[4]), "prior_rate": _num(r[5]),
                    "effective_on": r[7].date() if isinstance(r[7], dt.datetime) else None,
                    "end_on": r[8].date() if isinstance(r[8], dt.datetime) else None,
                    "note": str(r[9]).strip() if r[9] else None})
    return meta, out


# --------------------------------------------------------------------------------------------- OPPS addenda

def _addendum_text(zip_path: Path, letter: str) -> tuple[str, str]:
    """The CSV (or tab-separated text) of Addendum A or B inside a CMS OPPS addenda zip: (member name, text)."""
    import zipfile

    pat = re.compile(rf"addendum[ _]{letter}\b", re.I)
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if pat.search(n.replace("_", " ")) and n.lower().endswith((".csv", ".txt"))]
        if not names:
            raise FileNotFoundError(f"no Addendum {letter} CSV in {zip_path.name}")
        name = sorted(names, key=lambda n: (not n.lower().endswith(".csv"), len(n)))[0]
        return name, zf.read(name).decode("latin-1")


def _addendum_rows(text: str, name: str, first: str) -> list[dict]:
    rows = list(csv.reader(io.StringIO(text), delimiter="\t" if name.lower().endswith(".txt") else ","))
    hi = next(i for i, r in enumerate(rows) if r and r[0].strip().lower() == first)
    cols = [h.strip().lower() for h in rows[hi]]
    out = []
    for r in rows[hi + 1:]:
        if r and r[0].strip():
            out.append({c: (r[j].strip() if j < len(r) else "") for j, c in enumerate(cols) if c})
    return out


def parse_opps_addendum_a(zip_path: Path) -> list[dict]:
    """Every APC: {apc, title, si, weight, rate, copay, min_copay}."""
    name, text = _addendum_text(zip_path, "A")
    return [{"apc": r["apc"], "title": r.get("group title"), "si": r.get("si"),
             "weight": _num(r.get("relative weight")), "rate": _num(r.get("payment rate")),
             "copay": _num(r.get("national unadjusted copayment")),
             "min_copay": _num(r.get("minimum unadjusted copayment"))}
            for r in _addendum_rows(text, name, "apc")]


def parse_opps_addendum_b(zip_path: Path, codes: set[str] | None = None) -> list[dict]:
    """Status indicator and APC per HCPCS code: {code, si, apc, weight, rate, copay}. The short descriptor (CPT
    descriptors are the AMA's) is dropped; `codes` keeps only the codes the app uses."""
    name, text = _addendum_text(zip_path, "B")
    out = []
    for r in _addendum_rows(text, name, "hcpcs code"):
        code = r["hcpcs code"].upper()
        if codes is not None and code not in codes:
            continue
        out.append({"code": code, "si": r.get("si") or None, "apc": r.get("apc") or None,
                    "weight": _num(r.get("relative weight")), "rate": _num(r.get("payment rate")),
                    "copay": _num(r.get("national unadjusted copayment"))})
    return out


def parse_opps_addendum_r(zip_path: Path) -> list[dict]:
    """Addendum R: the hospitals subject to the 340B remedy offset, [{ccn, name, state}]."""
    name, text = _addendum_text(zip_path, "R")
    return [{"ccn": r["provider ccn"].zfill(6), "name": r.get("provider name"), "state": r.get("state")}
            for r in _addendum_rows(text, name, "provider ccn")]


def parse_opps_remedy_ratio(zip_path: Path) -> tuple[float | None, list[str]]:
    """The 340B remedy offset ratio and status indicators printed in Addendum B's header, or (None, [])."""
    _, text = _addendum_text(zip_path, "B")
    m = re.search(r"applying the ratio (0\.\d+) to payments and copayments associated with status indicators "
                  r"([A-Z0-9, ]+)", text[:5000])
    if not m:
        return None, []
    return float(m.group(1)), [s.strip() for s in m.group(2).split(",") if s.strip()]


def parse_opps_rule_cf(text: str) -> dict:
    """The conversion factor an OPPS final rule states: {cf, reduced_cf, quote}."""
    flat = re.sub(r"\s+", " ", re.sub(r"\[\[Page \d+\]\]", " ", text))
    m = re.search(r"(For CY (\d{4}), we are using a conversion factor of \$([\d.]+) in the calculation of the "
                  r"national unadjusted payment rates.*?that results in a conversion factor for CY \d{4} of "
                  r"\$[\d.]+\.)", flat)
    if not m:
        raise ValueError("no final conversion factor statement in the rule text")
    reduced = re.search(r"reduced conversion factor of \$([\d.]+) in the calculation of payments for hospitals "
                        r"that fail to meet the Hospital OQR", flat[m.end():m.end() + 600])
    return {"cf": float(m.group(3)), "year": m.group(2), "quote": m.group(1),
            "reduced_cf": float(reduced.group(1)) if reduced else None}

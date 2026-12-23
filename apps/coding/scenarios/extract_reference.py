"""Pull the official figures the reference encounters use into the local reference_values.json.

Every weight, rate, relative value and conversion factor in the cases' expected.json comes from this file, and this
file comes from the public downloads, never from memory. Run it after the downloads change:

    .venv/bin/python apps/coding/scenarios/extract_reference.py

Inputs: apps/coding/data/reference/ (the app's downloads). Each source is recorded with its SHA-256.
"""
from __future__ import annotations

import csv
import io
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from casekit import APP, AUTHORING, dump, sha256  # noqa: E402
sys.path.insert(0, str(APP))
from ccc.drg.load import gpci_rows  # noqa: E402

REF = APP / "data" / "reference"

# The DRGs, codes and hospitals the five cases and the challenge set price.
DRGS = ["070", "071", "072", "177", "178", "179", "189", "190", "191", "192", "193", "194", "195", "291", "292", "293",
        "637", "638", "639", "640", "641", "682", "683", "684", "689", "690", "783", "784", "785", "786", "787", "788",
        "789", "790", "791", "792", "793", "794", "795", "796", "797", "798", "805", "806", "807", "811", "812", "831",
        "832", "833", "871", "872", "947", "948"]
CCNS = {"340014": "pinecrest", "340053": "lakeshore", "340171": "oakfield"}
PFS_CODES = ["99202", "99203", "99204", "99212", "99213", "99214", "99215", "99221", "99222", "99223", "99231",
             "99232", "99233", "99238", "99239", "99281", "99282", "99283", "99284", "99285", "99291", "99460",
             "99462", "99463", "G2211", "29870", "29877", "29881", "G0289", "59400", "59410", "59425", "59426",
             "59430", "59510", "59515", "59080", "59081", "59082", "59083", "59431", "59432", "59433", "59434",
             "59502", "59503", "59504", "59623", "01967", "01968", "G0378", "90471"]

# The APCs and HCPCS codes on the outpatient facility claims (c2's observation claim, c3's surgery claim).
OPPS_APCS = ["5024", "5025", "5113", "8011"]
OPPS_CODES = ["99284", "99285", "G0378", "G0379", "85025", "80048", "83605", "84484", "83880", "87040", "71046",
              "J0696", "J0456", "96365", "96367", "29877", "29881"]

# The challenge set adds the DRGs and CPT codes it prices (written by author_challenge.py).
_EXTRA = AUTHORING / "extra_refs.json"
if _EXTRA.exists():
    import json as _json  # noqa: E402
    _x = _json.loads(_EXTRA.read_text())
    DRGS = sorted(set(DRGS) | set(_x.get("drgs", [])))
    PFS_CODES = sorted(set(PFS_CODES) | set(_x.get("pfs_codes", [])))

# NC Medicaid MS-DRG v44 weights (Grouper DRG Weight Table V44, effective 1 October 2026) as read by the research
# pass on 14 December 2026. Used only until F1c's download of the table is present; the source field says which.
NC_V44_RESEARCH = {"783": 1.3016, "784": 1.0170, "785": 0.9453, "786": 1.3601, "787": 1.0666, "788": 0.9692,
                   "789": 1.9484, "790": 8.5891, "791": 2.6708, "792": 0.8718, "793": 1.1344, "794": 0.2726,
                   "795": 0.2148, "796": 1.2376, "797": 1.0148, "798": 0.9448, "805": 0.9077, "806": 0.7902,
                   "807": 0.7119}
NC_MEDIAN_BASE = 10900.00


def find(*names: str) -> Path | None:
    for n in names:
        for p in sorted(REF.glob(n)):
            return p
    return None


def read_member(zpath: Path, pattern: str) -> tuple[str, bytes]:
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            if re.search(pattern, info.filename):
                return info.filename, z.read(info)
            if info.filename.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(z.read(info))) as inner:
                    for i2 in inner.infolist():
                        if re.search(pattern, i2.filename):
                            return f"{info.filename}/{i2.filename}", inner.read(i2)
    raise FileNotFoundError(f"{pattern} not in {zpath}")


def source(p: Path, member: str | None = None, url: str | None = None) -> dict:
    out = {"file": p.name + (f"!{member}" if member else ""), "sha256": sha256(p)}
    if url:
        out["url"] = url
    return out


def table5(which: str) -> tuple[dict, dict]:
    if which in ("CMS-1849-CN", "CMS-1849-FR"):
        z = find("drg/fy2027-ipps-fr-table-5.zip", "fy2027-t5.zip")
        pat = rf"{which} Table 5\.txt$"
        url = "https://www.cms.gov/files/zip/fy2027-ipps-fr-table-5.zip"
    else:
        z = find("drg/fy2026-ipps-fr-table-5.zip")
        pat = r"CMS-1833-F Table 5\.txt$"
        url = "https://www.cms.gov/files/zip/fy2026-ipps-fr-table-5.zip"
    member, raw = read_member(z, pat)
    out = {}
    for line in raw.decode("latin-1").splitlines():
        parts = line.split("\t")
        if parts and re.fullmatch(r"\d{3}", parts[0].strip()) and parts[0].strip() in DRGS:
            out[parts[0].strip()] = {"title": parts[5].strip().strip('"'), "mdc": parts[3].strip(),
                                     "type": parts[4].strip(), "weight": float(parts[7]), "gmlos": float(parts[8]),
                                     "amlos": float(parts[9]), "post_acute": parts[1].strip() == "Yes"}
    return out, source(z, member, url)


def impact_wage_index(rel: str, pattern: str) -> tuple[dict, dict]:
    """Each hospital's wage index from an IPPS impact file, which carries every adjustment (reclassification, floors,
    out-migration, the cap). CMS reposted Table 2 unchanged with the FY2027 correction notice; the correction
    notice's impact file has the corrected values, as F1c's loader uses them."""
    z = find(f"pricing/{rel}")
    member, raw = read_member(z, pattern)
    rows = list(csv.reader(io.StringIO(raw.decode("cp1252")), delimiter="\t"))
    hi = next(i for i, r in enumerate(rows) if r and r[0].strip() == "Provider Number")
    hdr = [h.strip() for h in rows[hi]]
    col = next(i for i, h in enumerate(hdr) if re.fullmatch(r"FY ?\d{4} Wage Index", h))
    out = {r[0].strip(): float(r[col]) for r in rows[hi + 1:] if r and r[0].strip() in CCNS}
    return out, source(z, member, f"https://www.cms.gov/files/zip/{rel}")


def ipps_rates() -> dict:
    """Operating standardized amounts (Tables 1A and 1B, full update) and wage indexes, keyed by the registry's
    pricing_ipps version ids."""
    out = {}
    for vid, label, fy, t1, t1m, imp, impm in (
            ("ipps-fy2027-cn", "CMS-1849-CN rates", "FY2027", "fy2027-ipps-fr-table-1a-1e.zip",
             r"CMS-1849-CN Tables 1A - 1E\.txt$", "fy2027-ipps-fr-impact-file.zip",
             r"Impact File - Correction Notice\.txt$"),
            ("ipps-fy2027-fr", "CMS-1849-F rates", "FY2027", "fy2027-ipps-fr-table-1a-1e.zip",
             r"CMS-1849-F Tables 1A - 1E\.txt$", "fy2027-ipps-fr-impact-file.zip", r"Impact File - Final Rule\.txt$"),
            ("ipps-fy2026", "CMS-1833-F rates", "FY2026", "fy2026-ipps-fr-table-1a-1e.zip",
             r"CMS-1833-F Tables 1A - 1E\.txt$", "fy2026-ipps-fr-impact-file.zip", r"Final Rule Impact File\.txt$")):
        z = find(f"pricing/{t1}")
        if not z:
            continue
        member, raw = read_member(z, t1m)
        amounts = [float(x.replace(",", "")) for x in re.findall(r"\$([\d,]+\.\d\d)", raw.decode("latin-1"))]
        # Table 1A (wage index above 1) then 1B (at or below 1); the first pair of each is "submitted quality data and
        # meaningful EHR user", the full update.
        wi, wsrc = impact_wage_index(imp, impm)
        out[vid] = {"version_id": vid, "label": label, "fiscal_year": fy,
                    "table_1a_full_update": {"labor": amounts[0], "nonlabor": amounts[1]},
                    "table_1b_full_update": {"labor": amounts[8], "nonlabor": amounts[9]},
                    "labor_share_note": "Table 1A applies when the wage index is above 1, Table 1B at or below 1.",
                    "wage_index": wi, "wage_index_source": "IPPS impact file", "hospital_ids": CCNS,
                    "sources": [source(z, member, f"https://www.cms.gov/files/zip/{t1}"), wsrc]}
    return out


def opps() -> dict:
    """CY2026 OPPS, keyed by the registry's pricing_opps version id: APC rates (January 2026 Addendum A), each code's
    status indicator and APC (Addendum B), the 340B remedy offset ratio and the status indicators it applies to
    (Addendum B's header), and which hospitals it applies to (the final rule's Addendum R)."""
    za = find("pricing/opps/january-2026-opps-addendum.zip")
    zb = find("pricing/opps/january-2026-opps-addendum-b.zip")
    zr = find("pricing/opps/2026-nfrm-opps-addenda.zip")
    if not (za and zb and zr):
        return {}
    dollars = lambda s: float(s.replace("$", "").replace(",", "")) if s.strip() else None  # noqa: E731
    ma, ra = read_member(za, r"Addendum A[^/]*\.csv$")
    mb, rb = read_member(zb, r"Addendum B[^/]*\.csv$")
    mr, rr = read_member(zr, r"Addendum R[^/]*\.csv$")
    apcs = {r[0].strip(): {"title": r[1].strip(), "si": r[2].strip(), "weight": float(r[3]), "rate": dollars(r[4])}
            for r in csv.reader(io.StringIO(ra.decode("cp1252"))) if r and r[0].strip() in OPPS_APCS}
    text_b = rb.decode("cp1252")
    codes = {r[0].strip(): {"si": r[2].strip(), "apc": r[3].strip() or None, "rate": dollars(r[5])}
             for r in csv.reader(io.StringIO(text_b)) if r and r[0].strip() in OPPS_CODES}
    m = re.search(r"applying the ratio (0\.\d+) to payments and copayments associated with status indicators "
                  r"([A-Z0-9, ]+)", text_b)
    on_r = sorted({r[0].strip() for r in csv.reader(io.StringIO(rr.decode("cp1252"))) if r and r[0].strip() in CCNS})
    url = "https://www.cms.gov/files/zip/"
    return {"opps-cy2026": {
        "version_id": "opps-cy2026", "label": "CY2026 OPPS (January 2026 addenda)", "labor_share": 0.6,
        "wage_index_version": "ipps-fy2026", "apcs": apcs, "codes": codes,
        "remedy_340b": {"ratio": float(m.group(1)), "status_indicators": [s.strip() for s in m.group(2).split(",")],
                        "ccns": on_r},
        "sources": [source(za, ma, url + za.name), source(zb, mb, url + zb.name), source(zr, mr, url + zr.name)]}}


def pfs_file(year: str) -> tuple[Path, str, bytes, Path | None, str, bytes]:
    tag = {"2026": "rvu26a", "2027": "rvu27a"}[year]
    z = find(f"pricing/{tag}*.zip", f"{tag}-updated-*.zip")
    if z:
        m, raw = read_member(z, r"PPRRVU20\d\d_[A-Za-z]+(_nonQPP)?\.csv$")
        gm, graw = read_member(z, r"GPCI20\d\d\.csv$")
        return z, m, raw, z, gm, graw
    raise FileNotFoundError(f"PFS relative value file for {year} not found")


def pfs(year: str) -> dict:
    z, m, raw, _, gm, graw = pfs_file(year)
    rows = list(csv.reader(io.StringIO(raw.decode("latin-1"))))
    hdr_i = next(i for i, r in enumerate(rows) if r and r[0] == "HCPCS")
    top = rows[hdr_i - 1]
    endo_col = next(i for i, (a, b) in enumerate(zip(top, rows[hdr_i])) if a.strip() == "ENDO" and b.strip() == "BASE")
    cf_col = next(i for i, (a, b) in enumerate(zip(top, rows[hdr_i])) if a.strip() == "CONV" and b.strip() == "FACTOR")
    rvu, cf = {}, None
    for r in rows[hdr_i + 1:]:
        if not r or r[0] not in PFS_CODES or r[1].strip():
            continue
        num = lambda v: float(v) if v.strip() not in ("", "NA") else None  # noqa: E731
        rvu[r[0]] = {"status": r[3], "work": num(r[5]), "pe_nonfac": num(r[6]), "pe_fac": num(r[8]), "mp": num(r[10]),
                     "global": r[14], "mult_proc": r[18], "endo_base": r[endo_col].strip() or None}
        cf = float(r[cf_col])
    # Some releases have two work-index columns. Use the same locality and floor as the claims engine.
    locality = next(r for r in gpci_rows(graw) if r["mac"] == "11502" and r["locality"] == "00")
    g = {kind: locality[f"{kind}_gpci"] for kind in ("work", "pe", "mp")}
    url = {"2026": "https://www.cms.gov/files/zip/rvu26a-updated-12-29-2025.zip",
           "2027": "https://www.cms.gov/files/zip/rvu27a-updated-12-08-2026.zip"}[year]
    return {"version_id": {"2026": "pfs-cy2026", "2027": "pfs-cy2027"}[year],
            "file": {"2026": "RVU26A", "2027": "RVU27A"}[year],
            "conversion_factor": cf, "conversion_factor_note": "Non-qualifying APM participants.",
            "locality": {"mac": "11502", "locality": "00", "name": "North Carolina (statewide)"},
            "gpci": g, "rvu": dict(sorted(rvu.items())), "sources": [source(z, m, url), source(z, gm, url)]}


def nc_medicaid() -> dict:
    """NC Medicaid MS-DRG v44 weights and hospital base rates from the files F1c downloaded (data/reference/pricing)."""
    import openpyxl  # noqa: PLC0415
    weights, base_rates, sources = dict(NC_V44_RESEARCH), {}, []
    wsrc = {"file": None, "note": "Values recorded by the research pass on 14 December 2026; F1c's download of the "
                                  "NC Medicaid Grouper DRG Weight Table V44 replaces them when present."}
    p = find("pricing/nc-medicaid-grouper-drg-weight-table-v44.xlsx")
    if p:
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        ws = wb["Grouper DRG Weight v44"]
        found = {}
        for row in ws.iter_rows(values_only=True):
            if row and row[0] == 44 and isinstance(row[1], (int, float)) and isinstance(row[4], (int, float)):
                drg = f"{int(row[1]):03d}"
                if drg in DRGS:
                    found[drg] = float(row[4])
        if found:
            weights = found
            wsrc = source(p, url="https://ncdhhs.servicenowservices.com/api/g_ncd2/pubatt/dl/"
                                 "bc5206e7cf274f104528fa742f851cc6")
            wsrc["sheet"] = "Grouper DRG Weight v44 (effective 2026-10-01 through 2027-03-30)"
    sources.append(wsrc)
    b = find("pricing/nc-medicaid-hospital-drg-base-rate.xlsx")
    if b:
        wb = openpyxl.load_workbook(b, read_only=True, data_only=True)
        for row in wb.worksheets[0].iter_rows(values_only=True):
            if row and isinstance(row[0], int) and isinstance(row[4], (int, float)) and not row[9]:
                mid = str(row[0])
                ccn = mid[:2] + mid[3:] if len(mid) == 7 else None
                if ccn in CCNS and ccn not in base_rates:
                    base_rates[ccn] = {"amount": float(row[4]), "medicaid_id": mid, "name": str(row[3]).strip(),
                                       "effective": "2026-07-01", "end": "2027-06-30",
                                       "version_id": "nc-medicaid-base-2026-07"}
        bsrc = source(b, url="https://ncdhhs.servicenowservices.com/api/g_ncd2/pubatt/dl/1972a77d3b430b10b287bc0864e45af5")
        bsrc["column"] = "DRG Base Rate (Per Discharge Base Rate) Effective 07/01/2026"
        sources.append(bsrc)
    return {"version_id": "nc-medicaid-drg-v44", "base_version_id": "nc-medicaid-base-2026-07",
            "effective": "2026-10-01", "grouper": "msdrg_v44",
            "weights": dict(sorted(weights.items())), "missing": sorted(set(DRGS) - set(weights)),
            "hospital_base_rates": base_rates,
            "base_rate": {"amount": NC_MEDIAN_BASE, "basis": "illustrative",
                          "note": "NC Medicaid median hospital base rate, used only where a hospital's own rate isn't "
                                  "loaded (SPEC 4.3). Labeled illustrative."},
            "sources": sources}


def drg_titles() -> tuple[dict, dict | None]:
    """Mixed-case MS-DRG titles from the v44 definitions manual, Appendix A."""
    p = find("drg/defs-v44/appendix_A.txt")
    if p:
        text, src = p.read_text(encoding="latin-1"), source(p)
    else:
        z = find("drg/fy2027-fr-icd10-ms-drg-definitions-manual-files-v44.zip")
        if not z:
            return {}, None
        member, raw = read_member(z, r"appendix_A\.txt$")
        text, src = raw.decode("latin-1"), source(z, member)
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s?(\d{3}) \d\d\s+[MP]\s+(.+?)\s*$", line)
        if m and m.group(1) in DRGS:
            out[m.group(1)] = m.group(2)
    return out, src


def main() -> None:
    titles, titles_src = drg_titles()
    cn, cn_src = table5("CMS-1849-CN")
    fr, fr_src = table5("CMS-1849-FR")
    f26, f26_src = table5("CMS-1833-FR")
    out = {
        "note": "Official figures used by the reference encounters. Generated by extract_reference.py; do not edit.",
        "msdrg_weights": {"CMS-1849-CN": {"valid": ["2026-10-01", "2027-10-01"], "drgs": cn, "source": cn_src},
                          "CMS-1849-FR": {"valid": ["2026-10-01", "2027-10-01"], "drgs": fr, "source": fr_src},
                          "CMS-1833-FR": {"valid": ["2025-10-01", "2026-10-01"], "drgs": f26, "source": f26_src}},
        "drg_titles": titles, "drg_titles_source": titles_src,
        "ipps": ipps_rates(),
        "opps": opps(),
        "nc_medicaid": nc_medicaid(),
        "pfs": {"CY2026": pfs("2026"), "CY2027": pfs("2027")},
    }
    dump(AUTHORING / "reference_values.json", out)
    print("wrote", AUTHORING / "reference_values.json")


if __name__ == "__main__":
    main()

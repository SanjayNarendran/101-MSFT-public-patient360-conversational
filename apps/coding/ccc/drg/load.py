"""Loads the DRG, CC/MCC and pricing reference files into DuckDB and records their versions."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path

from . import fetch, sources, tables, versions as V

REF = fetch.REF


def _insert(con, table: str, columns: list[str], rows: list[list]) -> None:
    """Bulk insert through a registered DataFrame, fast for the 180,000-row CC exclusion table."""
    if not rows:
        return
    import pandas as pd

    frame = pd.DataFrame(rows, columns=columns)
    con.register("_f1c_rows", frame)
    try:
        con.execute(f"INSERT INTO {table} ({', '.join(columns)}) SELECT {', '.join(columns)} FROM _f1c_rows")
    finally:
        con.unregister("_f1c_rows")


def _unzip_nested(z: Path) -> Path:
    out = fetch.unzip(z)
    for inner in list(out.rglob("*.zip")):
        dest = inner.with_suffix("")
        if not dest.exists():
            with zipfile.ZipFile(inner) as zf:
                zf.extractall(dest)
    return out


def _find(folder: Path, name_part: str) -> Path:
    hits = [p for p in folder.rglob("*") if p.is_file() and name_part.lower() in p.name.lower()
            and p.suffix.lower() == ".txt"]
    if not hits:
        raise FileNotFoundError(f"no {name_part!r} under {folder}")
    return sorted(hits, key=lambda p: len(p.name))[0]


def download_all(offline: bool = False) -> dict[str, Path]:
    """Every file F1c's DRG and pricing build reads; returns their local paths."""
    got = {}
    for fy, (rel, url) in sources.TABLE5.items():
        got[f"t5-{fy}"] = fetch.fetch(url, rel, version=f"{fy} Table 5", offline=offline)
    for fy, (rel, url) in sources.TABLES6.items():
        got[f"t6-{fy}"] = fetch.fetch(url, rel, version=f"{fy} Tables 6A-6K", offline=offline)
    for v, (rel, url) in sources.DEFINITIONS.items():
        got[f"defs-{v}"] = fetch.fetch(url, rel, version=f"MS-DRG {v} definitions manual", offline=offline)
    for v, (rel, url) in sources.MCE_DEFINITIONS.items():
        got[f"mce-{v}"] = fetch.fetch(url, rel, version=f"MCE {v} definitions", offline=offline)
    for v, (rel, url) in sources.JAVA.items():
        got[f"java-{v}"] = fetch.fetch(url, rel, version=f"MS-DRG and MCE {v} Java", offline=offline)
    got["v44.1"] = fetch.fetch(sources.V44_1[1], sources.V44_1[0], version="MS-DRG v44.1 code lists", offline=offline)
    for fy, (rel, url) in sources.TABLE1.items():
        got[f"t1-{fy}"] = fetch.fetch(url, rel, version=f"{fy} Tables 1A-1E", offline=offline)
    for fy, (rel, url) in sources.TABLE2.items():
        got[f"t2-{fy}"] = fetch.fetch(url, rel, version=f"{fy} Tables 2-4B", offline=offline)
    for fy, (rel, url) in sources.IMPACT.items():
        got[f"impact-{fy}"] = fetch.fetch(url, rel, version=f"{fy} IPPS impact file", offline=offline)
    rel, url = sources.NC_MEDICAID["weights_v44"]
    got["nc-weights"] = fetch.fetch(url, rel, version="NC Medicaid MS-DRG v44 weights", offline=offline,
                                    expect_zip=True)
    rel, url = sources.NC_MEDICAID["base_rates"]
    got["nc-base"] = fetch.fetch(url, rel, version="NC Medicaid hospital DRG base rates", offline=offline,
                                 expect_zip=True)
    for p in V.PFS:
        got[f"pfs-{p['year']}"] = fetch.fetch(p["url"], f"pricing/{p['zip']}.zip", version=p["label"], offline=offline)
    for key, (rel, url) in sources.OPPS.items():
        got[f"opps-{key}"] = fetch.fetch(url, rel, version=f"OPPS addenda {key}", offline=offline)
    for key, (rel, url) in sources.OPPS_RULE_TEXT.items():
        got[f"opps-rule-{key}"] = fetch.fetch(url, rel, version=f"{key.upper()} OPPS/ASC final rule text",
                                              offline=offline, expect_zip=False)
    return got


FEDERAL_REGISTER = "https://www.federalregister.gov/api/v1/documents.json"


def correction_check(offline: bool = False) -> dict:
    """Which IPPS final rules have a correction notice in the Federal Register (FY2026 and FY2027)."""
    out = {}
    for fy, term in (("FY2026", "CMS-1833"), ("FY2027", "CMS-1849")):
        params = {"conditions[agencies][]": "centers-for-medicare-medicaid-services", "conditions[term]": term,
                  "fields[]": ["title", "publication_date", "document_number", "type", "effective_on", "docket_ids",
                               "html_url"], "per_page": 50}
        data = fetch.get_json(FEDERAL_REGISTER, f"drg/federal-register-{term.lower()}.json", params=params,
                              offline=offline, version=f"Federal Register documents for {term}")
        docs = data.get("results", [])
        finals = [d for d in docs if d.get("type") == "Rule"]
        corrections = [d for d in finals if any("CN" in x for x in (d.get("docket_ids") or []))]
        out[fy] = {"final": [(d["publication_date"], d["docket_ids"]) for d in finals if d not in corrections],
                   "corrections": [(d["publication_date"], d["document_number"], d["docket_ids"]) for d in corrections]}
    return out


# --------------------------------------------------------------------------------------------- DRG tables

def load_drg(con, files: dict[str, Path]) -> dict:
    counts = {}
    for w in V.WEIGHTS:
        folder = _unzip_nested(files[f"t5-{w['zip']}"])
        rows = tables.parse_table5(folder / w["file"] if (folder / w["file"]).exists() else _find(folder, w["file"][:-4]))
        con.execute("DELETE FROM ref_drg WHERE version_id = ?", [w["version_id"]])
        _insert(con, "ref_drg", ["version_id", "drg", "mdc", "type", "title", "weight", "weight_capped", "gmlos",
                                 "amlos", "post_acute", "special_pay", "grouper_version", "fiscal_year"],
            [[w["version_id"], r["drg"], r["mdc"], r["type"], r["title"], r["weight"], r["weight_capped"],
              r["gmlos"], r["amlos"], r["post_acute"], r["special_pay"], w["grouper"], w["fiscal_year"]] for r in rows])
        counts[w["version_id"]] = len(rows)

    for c in V.CCMCC:
        folder = _unzip_nested(files[f"t6-{c['zip']}"])
        vid = c["version_id"]
        mcc = tables.parse_cc_list(_find(folder, "Table 6I - Complete MCC List"))
        cc = tables.parse_cc_list(_find(folder, "Table 6J - Complete CC List"))
        k = tables.parse_table6k(_find(folder, "Table 6K"))
        p1 = {p["code"]: p for p in k["part1"]}
        alive = set(k["alive"])
        for t in ("ref_ccmcc", "ref_cc_exclusion", "ref_cc_exclusion_pdx", "ref_cc_drg_exclusion"):
            con.execute(f"DELETE FROM {t} WHERE version_id = ?", [vid])
        rows = []
        for level, lst in (("MCC", mcc), ("CC", cc)):
            for code, label in lst:
                p = p1.get(code, {})
                rows.append([vid, code, level, label, code in alive, p.get("hac")])
        listed = {r[1] for r in rows}
        for code, p in p1.items():  # 6K lists a few codes the 6I/6J text files leave out
            if code not in listed:
                rows.append([vid, code, p["level"], p["label"], code in alive, p.get("hac")])
        _insert(con, "ref_ccmcc", ["version_id", "code", "level", "label", "alive_only", "hac"], rows)
        _insert(con, "ref_cc_exclusion", ["version_id", "code", "collection", "pdx_count"],
                        [[vid, p["code"], p["collection"], p["pdx_count"]] for p in k["part1"]])
        _insert(con, "ref_cc_exclusion_pdx", ["version_id", "collection", "pdx"],
                        [[vid, coll, pdx] for coll, members in k["collections"].items() for pdx in members])
        _insert(con, "ref_cc_drg_exclusion", ["version_id", "mdc", "drgs", "title", "code"],
                        [[vid, e["mdc"], e["drgs"], e["title"], e["code"]] for e in k["drg_exclusions"]])
        counts[vid] = {"mcc": len(mcc), "cc": len(cc), "ccmcc_rows": len(rows), "collections": len(k["collections"]),
                       "alive_only": len(alive), "drg_exclusions": len(k["drg_exclusions"]),
                       "only_in_6k": sorted(set(p1) - {c for c, _ in mcc} - {c for c, _ in cc})}
    return counts


# --------------------------------------------------------------------------------------------- pricing tables

def _curated_codes() -> list[str]:
    from ccc.refdata.cpt import load_curated

    codes = [c["code"] for c in load_curated()["codes"] if len(c["code"]) == 5]
    # Codes the professional pricing and the five cases need even if the curated list changes.
    codes += ["59400", "59409", "59410", "59510", "59514", "59515", "59425", "59426", "59430", "59610", "59618",
              "59080", "59081", "59082", "59083", "59431", "59432", "59433", "59434", "59502", "59503", "59504",
              "59623", "99202", "99203", "99204", "99205", "99211", "99212", "99213", "99214", "99215", "99221",
              "99222", "99223", "99231", "99232", "99233", "99238", "99239", "99281", "99282", "99283", "99284",
              "99285", "99291", "99292", "99460", "99462", "99463", "29870", "29877", "29880", "29881", "G2211",
              # outpatient surgery and screening colonoscopy (the population's outpatient procedures)
              "66984", "49505", "47562", "45378", "45380", "43239", "G0105", "G0121"]
    return sorted(set(codes))


# Facility-only codes outpatient claims carry: clinic visit, observation hours and direct referral, ECG tracing.
OPPS_FACILITY_CODES = ["G0463", "G0378", "G0379", "93005"]


def _opps_codes() -> set[str]:
    return set(_curated_codes()) | set(OPPS_FACILITY_CODES)


def _pfs_rows(path: Path) -> tuple[list[dict], float | None, float | None]:
    """Numbers only from a PPRRVU file (the AMA descriptor column is dropped)."""
    raw = list(csv.reader(io.StringIO(path.read_text(encoding="latin-1"))))
    hdr_i = next(i for i, r in enumerate(raw) if r and r[0].strip() == "HCPCS")
    stack = raw[hdr_i - 4:hdr_i + 1]
    names = [" ".join(x[j].strip() for x in stack if j < len(x) and x[j].strip()).upper()
             for j in range(len(raw[hdr_i]))]

    def col(*words, start=0):
        for j, n in enumerate(names):
            if j >= start and all(w in n for w in words):
                return j
        return None

    ci = {"code": 0, "mod": 1, "status": col("STATUS"), "work": col("WORK", "RVU"),
          "pe_nf": col("NON-FAC", "PE RVU"), "pe_f": col("FACILITY", "PE RVU", start=8), "mp": col("MP", "RVU"),
          "glob": col("GLOB"), "cf": col("CONV", "FACTOR")}
    qp = [j for j, n in enumerate(names) if "CONV" in n and "FACTOR" in n and "QPP" in n]
    out, cf, cf_qp = [], None, None
    for r in raw[hdr_i + 1:]:
        if not r or not r[0].strip():
            continue

        def g(k):
            j = ci[k]
            return r[j].strip() if j is not None and j < len(r) else ""

        row = {"code": r[0].strip(), "modifier": r[1].strip(), "status": g("status"),
               "work_rvu": tables._num(g("work")), "pe_nonfac": tables._num(g("pe_nf")),
               "pe_fac": tables._num(g("pe_f")), "mp_rvu": tables._num(g("mp")), "global_days": g("glob"),
               "conv_factor": tables._num(g("cf"))}
        out.append(row)
        if cf is None and row["conv_factor"]:
            cf = row["conv_factor"]
        if cf_qp is None and qp and qp[0] < len(r):
            cf_qp = tables._num(r[qp[0]])
    return out, cf, cf_qp


def gpci_rows(data: bytes) -> list[dict]:
    raw = list(csv.reader(io.StringIO(data.decode("latin-1"))))
    hdr_i = next(i for i, r in enumerate(raw) if r and "Medicare Administrative Contractor" in r[0])
    names = [h.upper() for h in raw[hdr_i]]
    pw_floor = next((j for j, n in enumerate(names) if "PW GPCI" in n and "WITH 1.0" in n), None)
    pw = next(j for j, n in enumerate(names) if "PW GPCI" in n)
    pe = next(j for j, n in enumerate(names) if "PE GPCI" in n)
    mp = next(j for j, n in enumerate(names) if "MP GPCI" in n)
    out = []
    for r in raw[hdr_i + 1:]:
        if len(r) > mp and r[1].strip() in ("NC", "SC"):
            work = tables._num(r[pw_floor]) if pw_floor is not None else tables._num(r[pw])
            out.append({"mac": r[0].strip(), "state": r[1].strip(), "locality": r[2].strip(), "name": r[3].strip(),
                        "work_gpci": work, "pe_gpci": tables._num(r[pe]), "mp_gpci": tables._num(r[mp])})
    return out


def _anes_cf(path: Path) -> dict[str, dict[str, float]]:
    raw = list(csv.reader(io.StringIO(path.read_text(encoding="latin-1"))))
    names = [h.lower() for h in raw[0]]
    nonq = next((j for j, n in enumerate(names) if "non-qualifying" in n), None)
    q = next((j for j, n in enumerate(names) if "qualifying" in n and "non-qualifying" not in n), None)
    if nonq is None:  # one anesthesia factor (2025 and before)
        nonq = q = len(names) - 1
    out = {}
    for r in raw[1:]:
        if len(r) > max(nonq, q) and r[2].strip().upper() in ("NORTH CAROLINA", "SOUTH CAROLINA"):
            out[r[2].strip().upper()] = {"anesthesia": tables._num(r[nonq]), "anesthesia_apm": tables._num(r[q])}
    return out


def load_pricing(con, files: dict[str, Path]) -> dict:
    counts = {}
    for v in V.IPPS:
        t1 = _unzip_nested(files[f"t1-{v['zip']}"])
        t2 = _unzip_nested(files[f"t2-{v['zip']}"])
        rates = tables.parse_ipps_table1(t1 / v["table1"])
        wi = tables.parse_ipps_table2(t2 / v["table2"])
        impact = tables.parse_impact(files[f"impact-{v['impact'][0]}"], v["impact"][1])
        for w in wi:
            imp = impact.get(w["ccn"])
            if imp and imp["wage_index"] is not None:
                # The impact file's wage index carries every adjustment, out-migration included.
                w["wage_index"] = imp["wage_index"]
                w["out_migration"] = None
                w["source"] = "impact"
        seen = {w["ccn"] for w in wi}
        for ccn, imp in impact.items():
            if ccn not in seen and imp["wage_index"] is not None:
                wi.append({"ccn": ccn, "cmi": None, "cmi_year": None, "wage_index": imp["wage_index"],
                           "out_migration": None, "geo_cbsa": None, "payment_cbsa": None, "county": None})
        con.execute("DELETE FROM ref_ipps_rate WHERE version_id = ?", [v["version_id"]])
        con.execute("DELETE FROM ref_wage_index WHERE version_id = ?", [v["version_id"]])
        _insert(con, "ref_ipps_rate", ["version_id", "fiscal_year", "component", "wage_band", "update_case", "labor",
                                       "nonlabor", "labor_share", "rate"],
                        [[v["version_id"], v["fiscal_year"], r["component"], r["wage_band"], r["update_case"],
                          r["labor"], r["nonlabor"], r["labor_share"], r["rate"]] for r in rates])
        _insert(con, "ref_wage_index", ["version_id", "fiscal_year", "ccn", "wage_index", "out_migration", "cmi",
                                        "cmi_year", "geo_cbsa", "payment_cbsa", "county"],
                        [[v["version_id"], v["fiscal_year"], w["ccn"], w["wage_index"], w["out_migration"], w["cmi"],
                          w["cmi_year"], w["geo_cbsa"], w["payment_cbsa"], w["county"]] for w in wi])
        counts[v["version_id"]] = {"rates": len(rates), "wage_index": len(wi)}

    meta, weights = tables.parse_nc_weights(files["nc-weights"])
    vid = V.NC_WEIGHTS["version_id"]
    con.execute("DELETE FROM ref_nc_drg_weight WHERE version_id = ?", [vid])
    _insert(con, "ref_nc_drg_weight", ["version_id", "drg", "title", "weight", "alos", "cost_outlier", "day_outlier",
                                       "effective_on"],
                    [[vid, w["drg"], w["title"], w["weight"], w["alos"], w["cost_outlier"], w["day_outlier"],
                      w["effective_on"]] for w in weights])
    counts[vid] = {"weights": len(weights), "file": {k: str(x) for k, x in meta.items()}}

    meta, base = tables.parse_nc_base_rates(files["nc-base"])
    cur_vid, prior_vid = "nc-medicaid-base-2026-07", "nc-medicaid-base-2025-07"
    con.execute("DELETE FROM ref_nc_base_rate WHERE version_id IN (?, ?)", [cur_vid, prior_vid])
    cur_rows, prior_rows = [], []
    for b in base:
        if b["effective_on"] and str(b["effective_on"]) == "2026-07-01":
            cur_rows.append([cur_vid, b["medicaid_id"], b["ccn"], b["npi"], b["org_name"], b["dba_name"],
                             b["base_rate"], b["prior_rate"], b["effective_on"], b["end_on"], b["note"]])
            if b["prior_rate"]:
                prior_rows.append([prior_vid, b["medicaid_id"], b["ccn"], b["npi"], b["org_name"], b["dba_name"],
                                   b["prior_rate"], None, "2025-07-01", "2026-06-30", "prior-rate column"])
    _insert(con, "ref_nc_base_rate", ["version_id", "medicaid_id", "ccn", "npi", "org_name", "dba_name", "base_rate",
                                      "prior_rate", "effective_on", "end_on", "note"], cur_rows + prior_rows)
    counts["nc-medicaid-base"] = {"current_rows": len(cur_rows), "prior_rows": len(prior_rows),
                                  "file": {k: str(x) for k, x in meta.items()}}

    codes = set(_curated_codes())
    for p in V.PFS:
        folder = _unzip_nested(files[f"pfs-{p['year']}"])
        rows, cf, cf_qp = _pfs_rows(folder / p["rvu"])
        keep = [r for r in rows if r["code"] in codes]
        gp = gpci_rows((folder / p["gpci"]).read_bytes())
        anes = _anes_cf(folder / p["anes"])
        vid = p["version_id"]
        for t in ("ref_pfs_rvu", "ref_pfs_gpci", "ref_pfs_cf"):
            con.execute(f"DELETE FROM {t} WHERE version_id = ?", [vid])
        _insert(con, "ref_pfs_rvu", ["version_id", "code", "modifier", "status", "work_rvu", "pe_nonfac", "pe_fac",
                                     "mp_rvu", "global_days", "conv_factor"],
                        [[vid, r["code"], r["modifier"], r["status"], r["work_rvu"], r["pe_nonfac"], r["pe_fac"],
                          r["mp_rvu"], r["global_days"], r["conv_factor"]] for r in keep])
        _insert(con, "ref_pfs_gpci", ["version_id", "mac", "state", "locality", "name", "work_gpci", "pe_gpci",
                                      "mp_gpci"],
                        [[vid, g["mac"], g["state"], g["locality"], g["name"], g["work_gpci"], g["pe_gpci"],
                          g["mp_gpci"]] for g in gp])
        cf_rows = [[vid, "physician", cf, p["url"], "Non-qualifying APM conversion factor, from the RVU file."]]
        if cf_qp:
            cf_rows.append([vid, "physician_apm", cf_qp, p["url"], "Qualifying APM participant conversion factor."])
        elif p["year"] == "2026":
            # RVU26A prints the QP factor in its separate QPP file; read it from there.
            qpp = folder / p["rvu"].replace("nonQPP", "QPP")
            if qpp.exists():
                _, cfq, _ = _pfs_rows(qpp)
                if cfq:
                    cf_rows.append([vid, "physician_apm", cfq, p["url"], "Qualifying APM participant conversion "
                                                                          "factor, from the QPP file."])
        for state, a in anes.items():
            cf_rows.append([vid, f"anesthesia_{state[:5].lower().replace(' ', '')}", a["anesthesia"], p["url"],
                            f"Anesthesia conversion factor for {state.title()}."])
        _insert(con, "ref_pfs_cf", ["version_id", "kind", "cf", "source_url", "note"], cf_rows)
        counts[vid] = {"codes": len(keep), "missing": sorted(codes - {r["code"] for r in keep}), "cf": cf,
                       "cf_apm": next((r[2] for r in cf_rows if r[1] == "physician_apm"), None), "gpci": len(gp)}
    counts.update(load_opps(con, files))
    return counts


def load_opps(con, files: dict[str, Path]) -> dict:
    """Addendum A (every APC) and Addendum B (the codes the app uses) for each OPPS year."""
    import statistics

    codes = _opps_codes()
    counts = {}
    for o in V.OPPS:
        vid = o["version_id"]
        apcs = tables.parse_opps_addendum_a(files[f"opps-{o['a']}"])
        hcpcs = tables.parse_opps_addendum_b(files[f"opps-{o['b']}"], codes)
        ratios = [a["rate"] / a["weight"] for a in apcs if a["weight"] and a["rate"]]
        readback = round(statistics.median(ratios), 3) if ratios else None
        rule = tables.parse_opps_rule_cf(files[f"opps-rule-{o['rule_text']}"].read_text(encoding="latin-1"))
        if readback is None or abs(rule["cf"] - readback) > 0.01:
            raise ValueError(f"{vid}: the rule states a conversion factor of ${rule['cf']} but Addendum A's rates "
                             f"over weights give ${readback}")
        ratio, sis = tables.parse_opps_remedy_ratio(files[f"opps-{o['b']}"])
        remedy = tables.parse_opps_addendum_r(files[f"opps-{o['r']}"]) if o.get("r") and ratio else []
        for t in ("ref_opps_apc", "ref_opps_hcpcs", "ref_opps_cf", "ref_opps_remedy"):
            con.execute(f"DELETE FROM {t} WHERE version_id = ?", [vid])
        _insert(con, "ref_opps_apc", ["version_id", "apc", "title", "si", "weight", "rate", "copay", "min_copay"],
                [[vid, a["apc"], a["title"], a["si"], a["weight"], a["rate"], a["copay"], a["min_copay"]]
                 for a in apcs])
        _insert(con, "ref_opps_hcpcs", ["version_id", "code", "si", "apc", "weight", "rate", "copay"],
                [[vid, h["code"], h["si"], h["apc"], h["weight"], h["rate"], h["copay"]] for h in hcpcs])
        _insert(con, "ref_opps_cf", ["version_id", "cf", "labor_share", "wage_fy", "source_url", "note"],
                [[vid, rule["cf"], 0.60, o["wage_fy"], sources.OPPS_RULE_TEXT[o["rule_text"]][1],
                  f"The final rule states ${rule['cf']:.3f} (hospitals that miss outpatient quality reporting: "
                  f"${rule['reduced_cf']:.3f}); Addendum A's rates over relative weights give ${readback:.3f}. "
                  f"Rule text: \"{rule['quote']}\" 60 percent of each APC payment is wage-adjusted with the "
                  f"{o['wage_fy']} IPPS wage index."]])
        _insert(con, "ref_opps_remedy", ["version_id", "ccn", "name", "state", "ratio", "si_list"],
                [[vid, r["ccn"], r["name"], r["state"], ratio, ",".join(sis)] for r in remedy])
        counts[vid] = {"apcs": len(apcs), "codes": len(hcpcs), "cf_rule": rule["cf"], "cf_addendum": readback,
                       "remedy_ratio": ratio, "remedy_hospitals": len(remedy),
                       "missing": sorted(codes - {h["code"] for h in hcpcs})}
    # The October 2026 Addendum B against January's, for the codes the app uses.
    jan = {h["code"]: (h["si"], h["apc"], h["rate"]) for h in
           tables.parse_opps_addendum_b(files["opps-cy2026-b"], codes)}
    octo = {h["code"]: (h["si"], h["apc"], h["rate"]) for h in
            tables.parse_opps_addendum_b(files["opps-cy2026-b-oct"], codes)}
    counts["opps-cy2026-october-check"] = {c: (jan.get(c), octo.get(c)) for c in sorted(set(jan) | set(octo))
                                           if jan.get(c) != octo.get(c)}
    return counts


# --------------------------------------------------------------------------------------------- versions

def register_versions(con, files: dict[str, Path]) -> int:
    from ccc import rules

    def sha(key):
        return fetch.sha256_file(files[key]) if key in files else None

    def url(key_map, key):
        return key_map[key][1]

    n = 0
    for w in V.WEIGHTS:
        rules.add_version(w["version_id"], "msdrg_weights", w["label"], w["valid_from"], w["valid_to"],
                          w["published_on"], recorded_at=w["published_on"], source_url=url(sources.TABLE5, w["zip"]),
                          source_sha256=sha(f"t5-{w['zip']}"), notes=w["notes"], con=con)
        n += 1
    for g in V.GROUPER:
        key = f"java-{g['java']}" if g["java"] else "v44.1"
        src = url(sources.JAVA, g["java"]) if g["java"] else sources.V44_1[1]
        rules.add_version(g["version_id"], "msdrg", g["label"], g["valid_from"], g["valid_to"], g["published_on"],
                          recorded_at=g["published_on"], source_url=src, source_sha256=sha(key), notes=g["notes"],
                          con=con)
        n += 1
    for m in V.MCE:
        v = m["version_id"].split("-", 1)[1]
        rules.add_version(m["version_id"], "mce", m["label"], m["valid_from"], m["valid_to"], m["published_on"],
                          recorded_at=m["published_on"], source_url=url(sources.MCE_DEFINITIONS, v),
                          source_sha256=sha(f"mce-{v}"), notes=m["notes"], con=con)
        n += 1
    for c in V.CCMCC:
        rules.add_version(c["version_id"], "ccmcc", c["label"], c["valid_from"], c["valid_to"], c["published_on"],
                          recorded_at=c["published_on"], source_url=url(sources.TABLES6, c["zip"]),
                          source_sha256=sha(f"t6-{c['zip']}"), notes=c["notes"], con=con)
        n += 1
    for v in V.IPPS:
        rules.add_version(v["version_id"], "pricing_ipps", v["label"], v["valid_from"], v["valid_to"],
                          v["published_on"], recorded_at=v["published_on"], source_url=url(sources.TABLE1, v["zip"]),
                          source_sha256=sha(f"t1-{v['zip']}"), notes=v["notes"], con=con)
        n += 1
    w = V.NC_WEIGHTS
    rules.add_version(w["version_id"], "pricing_nc_medicaid_weights", w["label"], w["valid_from"], w["valid_to"],
                      w["published_on"], recorded_at=w["published_on"], source_url=sources.NC_MEDICAID["weights_v44"][1],
                      source_sha256=sha("nc-weights"), notes=w["notes"], con=con)
    n += 1
    for b in V.NC_BASE:
        rules.add_version(b["version_id"], "pricing_nc_medicaid_base", b["label"], b["valid_from"], b["valid_to"],
                          b["published_on"], recorded_at=b["published_on"] or b["valid_from"],
                          source_url=sources.NC_MEDICAID["base_rates"][1], source_sha256=sha("nc-base"),
                          notes=b["notes"], con=con)
        n += 1
    for p in V.PFS:
        rules.add_version(p["version_id"], "pricing_pfs", p["label"], p["valid_from"], p["valid_to"],
                          p["published_on"], recorded_at=p["published_on"], source_url=p["url"],
                          source_sha256=sha(f"pfs-{p['year']}"), notes=p["notes"], con=con)
        n += 1
    for o in V.OPPS:
        rules.add_version(o["version_id"], "pricing_opps", o["label"], o["valid_from"], o["valid_to"],
                          o["published_on"], recorded_at=o["published_on"], source_url=sources.OPPS[o["b"]][1],
                          source_sha256=sha(f"opps-{o['b']}"), notes=o["notes"], con=con)
        n += 1
    for group in (V.WEIGHTS, V.IPPS):
        for v in group:
            if v.get("superseded_by"):
                rules.supersede(v["version_id"], v["superseded_by"], v["superseded_at"], con=con)
    return n

"""Load the downloaded code-set files into DuckDB.

    from ccc.refdata import load
    with db.connect() as con:
        counts = load.load_all(con)              # data/reference

Idempotent: each release's rows are deleted and written again. Version rows go through ccc.rules.add_version (an
upsert by version_id) with both clocks: valid_from/valid_to from the publisher's statement, published_on from the
file's own date, recorded_at from the publication date (see version notes for the two exceptions).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from pathlib import Path

import pandas as pd

from . import cpt, download, elixhauser, hcc, hcpcs, icd10cm, icd10pcs, smm, sources
from .common import PKG, REF, norm_code, zip_member

VERSION_DDL = """
CREATE TABLE IF NOT EXISTS version (
    version_id VARCHAR PRIMARY KEY, family VARCHAR NOT NULL, label VARCHAR, valid_from DATE, valid_to DATE,
    published_on DATE, recorded_at TIMESTAMP, superseded_at TIMESTAMP, approved_on DATE, deployed_on DATE,
    source_url VARCHAR, source_sha256 VARCHAR, notes VARCHAR
);
"""


# --- database helpers -----------------------------------------------------------------------------------------

def ensure_schema(con, log=print) -> None:
    """Every schema (through ccc.db when it exists), then this module's own, then `version` if nothing made it."""
    try:
        from ccc import db

        try:
            db.apply_schemas(con)
        except db.SchemaError as e:  # another module's schema is broken; ours and the registry's still ran
            log(f"  note: {e}")
    except ImportError:  # pragma: no cover - before the platform module exists
        pass
    import duckdb

    for st in duckdb.extract_statements((PKG / "schema.sql").read_text()):
        con.execute(st)
    con.execute(VERSION_DDL)


def _insert(con, table: str, rows: list[dict] | pd.DataFrame) -> int:
    frame = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    if frame.empty:
        return 0
    for col in frame.columns:
        if frame[col].dtype == object:
            frame[col] = frame[col].map(lambda v: json.dumps(v, default=str) if isinstance(v, (dict, list)) else v)
    name = f"_refdata_{table}"
    con.register(name, frame)
    try:
        con.execute(f'INSERT INTO "{table}" BY NAME SELECT * FROM {name}')
    finally:
        con.unregister(name)
    return len(frame)


def _delete_version(con, version_id: str, tables: tuple[str, ...]) -> None:
    for t in tables:
        con.execute(f'DELETE FROM "{t}" WHERE version_id = ?', [version_id])


def _to_date(s) -> dt.date | None:
    if s in (None, ""):
        return None
    return s if isinstance(s, dt.date) else dt.date.fromisoformat(str(s)[:10])


def write_version(con, row: dict) -> dict:
    """Record a version through the registry when it's there (an upsert by version_id), else directly."""
    row = dict(row)
    for k in ("valid_from", "valid_to", "published_on"):
        row[k] = _to_date(row.get(k))
    if row.get("recorded_at") is None and (row.get("published_on") or row.get("valid_from")):
        d = row.get("published_on") or row.get("valid_from")
        row["recorded_at"] = dt.datetime(d.year, d.month, d.day)
    try:
        from ccc.rules import registry

        registry.add_version(con=con, **row)
        return row
    except ImportError:  # pragma: no cover
        pass
    con.execute("DELETE FROM version WHERE version_id = ?", [row["version_id"]])
    _insert(con, "version", [row])
    return row


# --- per family -----------------------------------------------------------------------------------------------

def _file_facts(ref: Path, rel: str) -> dict:
    """sha256, fetch time and Last-Modified date of a downloaded file (manifest first, the file itself second)."""
    e = download.manifest_entry(rel, ref) or {}
    path = ref / rel
    sha = e.get("sha256") or (download.sha256_file(path) if path.exists() else None)
    return {"sha256": sha, "fetched_at": e.get("fetched_at"), "file_date": download._http_date(e.get("last_modified")),
            "url": e.get("url")}


def _release_version(release: sources.Release, ref: Path, extra_note: str = "") -> dict:
    main = next(f for f in release.files if f.main)
    facts = _file_facts(ref, download.rel_path(release, main))
    published = release.published_on or facts["file_date"]
    recorded = None
    note = release.notes
    if release.family == "hcpcs" and published and published > release.valid_from:
        # The quarterly file was posted before it took effect and re-posted later with corrections.
        recorded = dt.datetime.fromisoformat(release.valid_from)
        note += f" The copy here was re-posted on {published}; recorded_at is the effective date."
    if facts["fetched_at"]:
        note += f" Downloaded {facts['fetched_at'][:10]}."
    return {"version_id": release.version_id, "family": release.family, "label": release.label,
            "valid_from": release.valid_from, "valid_to": release.valid_to, "published_on": published,
            "recorded_at": recorded, "source_url": main.url, "source_sha256": facts["sha256"],
            "notes": (note + (" " + extra_note if extra_note else "")).strip()}


CM_TABLES = ("ref_code", "ref_code_change", "ref_icd10cm_tabular", "ref_icd10cm_note", "ref_icd10cm_index",
             "ref_icd10cm_conversion", "ref_icd10cm_poa_exempt")


def load_icd10cm(con, ref: Path = REF, log=print) -> dict:
    counts = {}
    poa_by_fy: dict[str, list[dict]] = {}
    for release in sources.ICD10CM:
        folder = ref / "icd10cm" / release.folder
        files = icd10cm.release_files(folder) if folder.is_dir() else {}
        if "order" not in files:
            log(f"  skip {release.version_id}: no order file in {folder}")
            continue
        t0 = time.time()
        vid = release.version_id
        fy = release.folder.split("-")[0]
        con.begin()
        try:
            _delete_version(con, vid, CM_TABLES)
            order = icd10cm.read_order(files["order"])
            nodes, notes, index = [], [], []
            if "tables" in files:
                nodes, notes = icd10cm.read_tabular(files["tables"])
                index = icd10cm.read_index(files["tables"])
            poa = icd10cm.read_poa_exempt(files["poa_exempt"]) if "poa_exempt" in files else []
            if poa:
                poa_by_fy[fy] = poa
            poa_note = ""
            if not poa and fy in poa_by_fy:
                poa = poa_by_fy[fy]
                poa_note = f"POA-exempt list carried from the {fy} file."
            poa_set = {p["code"] for p in poa}
            cat = {n["node"]: (n["chapter"], n["section"]) for n in nodes if n["kind"] == "category"}
            code_rows = []
            for r in order:
                ch, sec = cat.get(r["code"][:3], (None, None))
                extra = {"order": r["order"], "section": sec}
                if r["code"] in poa_set:
                    extra["poa_exempt"] = True
                code_rows.append({"family": "icd10cm", "code": r["code"], "version_id": vid,
                                  "short_label": r["short_label"], "long_label": r["long_label"],
                                  "billable": r["billable"], "chapter": ch, "extra": extra})
            counts[vid] = {
                "codes": _insert(con, "ref_code", code_rows),
                "billable": sum(1 for r in order if r["billable"]),
                "changes": _insert(con, "ref_code_change", [
                    {"family": "icd10cm", "version_id": vid, "seq": i, **{k: c[k] for k in (
                        "action", "billable", "short_label", "long_label")}, "code": norm_code(c["code"])}
                    for i, c in enumerate(icd10cm.read_order_addenda(files["order"]))]),
                "tabular": _insert(con, "ref_icd10cm_tabular", [{**n, "version_id": vid} for n in nodes]),
                "notes": _insert(con, "ref_icd10cm_note", [{**n, "version_id": vid} for n in notes]),
                "index": _insert(con, "ref_icd10cm_index", [{**r, "version_id": vid} for r in index]),
                "conversion": _insert(con, "ref_icd10cm_conversion", [
                    {**c, "version_id": vid} for c in icd10cm.read_conversion(files["conversion"])])
                if "conversion" in files else 0,
                "poa_exempt": _insert(con, "ref_icd10cm_poa_exempt", [{**p, "version_id": vid} for p in poa]),
            }
            write_version(con, _release_version(release, ref, poa_note))
            con.commit()
        except Exception:
            con.rollback()
            raise
        log(f"  {vid}: {counts[vid]['codes']:,} codes ({counts[vid]['billable']:,} billable), "
            f"{counts[vid]['notes']:,} notes, {counts[vid]['index']:,} index terms ({time.time() - t0:.1f}s)")
    return counts


def load_icd10pcs(con, ref: Path = REF, log=print) -> dict:
    counts = {}
    for release in sources.ICD10PCS:
        folder = ref / "icd10pcs" / release.folder
        files = icd10pcs.release_files(folder) if folder.is_dir() else {}
        if "order" not in files:
            log(f"  skip {release.version_id}: no order file in {folder}")
            continue
        vid = release.version_id
        con.begin()
        try:
            _delete_version(con, vid, ("ref_code", "ref_code_change"))
            order = icd10pcs.read_order(files["order"])
            n = _insert(con, "ref_code", [
                {"family": "icd10pcs", "code": r["code"], "version_id": vid, "short_label": r["short_label"],
                 "long_label": r["long_label"], "billable": r["billable"], "chapter": r["code"][0],
                 "extra": {"order": r["order"]}} for r in order])
            changes = icd10pcs.read_order_addenda(files["addenda"]) if "addenda" in files else []
            if not changes:
                changes = icd10pcs.read_order_addenda(files["order"])
            nc = _insert(con, "ref_code_change", [
                {"family": "icd10pcs", "version_id": vid, "seq": i, "action": c["action"], "code": c["code"],
                 "billable": True, "short_label": c["short_label"], "long_label": c["long_label"]}
                for i, c in enumerate(changes)])
            write_version(con, _release_version(release, ref))
            con.commit()
        except Exception:
            con.rollback()
            raise
        counts[vid] = {"codes": n, "billable": sum(1 for r in order if r["billable"]), "changes": nc}
        log(f"  {vid}: {n:,} codes ({counts[vid]['billable']:,} valid for submission), {nc:,} addenda lines")
    return counts


def load_hcpcs(con, ref: Path = REF, log=print) -> dict:
    counts = {}
    labels = cpt.hcpcs_app_labels(cpt.load_curated())
    for release in sources.HCPCS:
        main = release.files[0]
        path = ref / download.rel_path(release, main)
        if not path.exists():
            log(f"  skip {release.version_id}: {path.name} isn't downloaded")
            continue
        vid = release.version_id
        rows = hcpcs.read_alpha_numeric(path)
        con.begin()
        try:
            _delete_version(con, vid, ("ref_code",))
            n = _insert(con, "ref_code", [{
                "family": "hcpcs", "code": r["code"], "version_id": vid, "short_label": r["short_label"],
                "long_label": r["long_label"], "billable": not r["modifier"],
                "chapter": "modifier" if r["modifier"] else r["code"][0],
                "extra": {"kind": "modifier" if r["modifier"] else "code",
                          **{k: r[k] for k in ("added", "action_effective", "terminated", "action", "coverage",
                                               "betos", "tos", "pricing") if r[k]},
                          **({"action_label": hcpcs.ACTION_CODES.get(r["action"])} if r["action"] else {}),
                          **labels.get(r["code"], {})}} for r in rows])
            write_version(con, _release_version(release, ref))
            con.commit()
        except Exception:
            con.rollback()
            raise
        counts[vid] = {"codes": n, "modifiers": sum(r["modifier"] for r in rows),
                       "discontinued": sum(1 for r in rows if r["action"] == "D")}
        log(f"  {vid}: {n:,} codes and modifiers ({counts[vid]['discontinued']} discontinued this quarter)")
    return counts


def load_cpt(con, log=print) -> dict:
    data = cpt.load_curated()
    counts = {}
    rows = cpt.code_rows(data)
    con.begin()
    try:
        for v in cpt.versions(data):
            _delete_version(con, v["version_id"], ("ref_code",))
            counts[v["version_id"]] = {"codes": _insert(con, "ref_code", [
                r for r in rows if r["version_id"] == v["version_id"]])}
            write_version(con, v)
        con.commit()
    except Exception:
        con.rollback()
        raise
    for vid, c in counts.items():
        log(f"  {vid}: {c['codes']} curated CPT codes")
    return counts


def load_smm(con, ref: Path = REF, log=print) -> dict:
    folder = download.smm_folder(ref)
    if folder is None:
        log("  skip smm: the CDC page isn't downloaded")
        return {}
    rel = f"smm/{folder}/icd.html"
    page = (ref / rel).read_text(encoding="utf-8", errors="replace")
    parsed = smm.parse_page(page)
    vid = f"smm-cdc-{folder}"
    release = sources.SMM[0]
    facts = _file_facts(ref, rel)
    con.begin()
    try:
        _delete_version(con, vid, ("ref_smm_indicator", "ref_smm_pattern", "ref_smm_code"))
        ni = _insert(con, "ref_smm_indicator", [{**i, "version_id": vid} for i in parsed["indicators"]])
        npat = _insert(con, "ref_smm_pattern", [{**p, "version_id": vid} for p in parsed["patterns"]])
        # Expand the patterns against every ICD-10-CM and ICD-10-PCS code loaded so far (billable only).
        pats = pd.DataFrame(parsed["patterns"])
        con.register("_smm_pat", pats)
        try:
            con.execute("""
                INSERT INTO ref_smm_code BY NAME
                SELECT DISTINCT ? AS version_id, p.indicator_id, c.family, c.code
                FROM (SELECT DISTINCT family, code FROM ref_code
                      WHERE family IN ('icd10cm', 'icd10pcs') AND billable) c
                JOIN _smm_pat p ON p.family = c.family
                 AND ((p.code_to IS NULL AND starts_with(c.code, p.code_from))
                   OR (p.code_to IS NOT NULL AND c.code >= p.code_from
                       AND (c.code <= p.code_to OR starts_with(c.code, p.code_to))))
            """, [vid])
        finally:
            con.unregister("_smm_pat")
        ncodes = con.execute("SELECT count(*) FROM ref_smm_code WHERE version_id = ?", [vid]).fetchone()[0]
        write_version(con, {
            "version_id": vid, "family": "smm", "label": f"CDC {folder}", "valid_from": release.valid_from,
            "valid_to": None, "published_on": parsed["date"] or folder, "source_url": release.page,
            "source_sha256": facts["sha256"],
            "notes": release.notes + " " + " ".join(parsed["footnotes"]) +
                     (f" Downloaded {facts['fetched_at'][:10]}." if facts["fetched_at"] else "")})
        con.commit()
    except Exception:
        con.rollback()
        raise
    log(f"  {vid}: {ni} indicators, {npat} code patterns, {ncodes:,} codes after expansion")
    return {vid: {"indicators": ni, "patterns": npat, "codes": ncodes}}


def load_hcc(con, ref: Path = REF, log=print) -> dict:
    counts = {}
    seen: dict[str, str] = {}   # sha256 of each mapping CSV -> the version that had it first
    for release in sources.HCC:
        mfile = release.file("mapping")
        mpath = ref / download.rel_path(release, mfile)
        if not mpath.exists():
            log(f"  skip {release.version_id}: mapping not downloaded")
            continue
        vid = release.version_id
        rows, info = hcc.read_mapping(mpath)
        sfile = release.file("software")
        spath = ref / download.rel_path(release, sfile) if sfile else None
        sw = hcc.read_software_v28(spath) if spath and spath.exists() else {"labels": [], "hierarchies": []}
        note = f"The mapping file says: {'; '.join(info['title'])}."
        if info.get("flag_year") and info["flag_year"] != release.folder[2:]:
            note += f" Its payment-year columns are headed {info['flag_year']}."
        csv_sha = hashlib.sha256(zip_member(mpath, r"mappings\.csv$")).hexdigest()
        if csv_sha in seen:
            note += f" CMS's mapping CSV is byte-identical to the one in {seen[csv_sha]}."
        seen.setdefault(csv_sha, vid)
        if sw.get("package"):
            note += f" Labels, factors and hierarchies from {sw['package']}."
        con.begin()
        try:
            _delete_version(con, vid, ("ref_hcc_map", "ref_hcc_label", "ref_hcc_hierarchy"))
            n = _insert(con, "ref_hcc_map", [{**r, "version_id": vid} for r in rows])
            nl = _insert(con, "ref_hcc_label", [{**r, "version_id": vid} for r in sw["labels"]])
            nh = _insert(con, "ref_hcc_hierarchy", [{**r, "version_id": vid} for r in sw["hierarchies"]])
            write_version(con, _release_version(release, ref, note))
            con.commit()
        except Exception:
            con.rollback()
            raise
        v28 = len({r["code"] for r in rows if r["model"] == "V28"})
        counts[vid] = {"mappings": n, "v28_codes": v28, "labels": nl, "hierarchies": nh}
        log(f"  {vid}: {n:,} mappings ({v28:,} codes map to V28), {nl} V28 labels with factors")
    return counts


def load_elixhauser(con, ref: Path = REF, log=print) -> dict:
    counts = {}
    for release in sources.ELIXHAUSER:
        main = next(f for f in release.files if f.main)
        path = ref / download.rel_path(release, main)
        if not path.exists():
            log(f"  skip {release.version_id}: not downloaded")
            continue
        vid = release.version_id
        data = elixhauser.read_reference(path)
        con.begin()
        try:
            _delete_version(con, vid, ("ref_elixhauser_measure", "ref_elixhauser_map"))
            nm = _insert(con, "ref_elixhauser_measure", [{**m, "version_id": vid} for m in data["measures"]])
            nmap = _insert(con, "ref_elixhauser_map", [{**m, "version_id": vid} for m in data["map"]])
            write_version(con, _release_version(release, ref))
            con.commit()
        except Exception:
            con.rollback()
            raise
        counts[vid] = {"measures": nm, "mappings": nmap, "codes": len({m["code"] for m in data["map"]})}
        log(f"  {vid}: {nm} comorbidities, {counts[vid]['codes']:,} codes")
    return counts


LOADERS = ("icd10cm", "icd10pcs", "hcpcs", "cpt", "smm", "hcc", "elixhauser")


def load_all(con, ref: Path = REF, families: list[str] | None = None, log=print) -> dict:
    """Load every family whose files are present under `ref`. SMM runs after ICD-10 so its patterns can expand."""
    ensure_schema(con, log=log)
    out: dict[str, dict] = {}
    for fam in LOADERS:
        if families and fam not in families:
            continue
        log(f"{fam}:")
        if fam == "icd10cm":
            out[fam] = load_icd10cm(con, ref, log)
        elif fam == "icd10pcs":
            out[fam] = load_icd10pcs(con, ref, log)
        elif fam == "hcpcs":
            out[fam] = load_hcpcs(con, ref, log)
        elif fam == "cpt":
            out[fam] = load_cpt(con, log)
        elif fam == "smm":
            out[fam] = load_smm(con, ref, log)
        elif fam == "hcc":
            out[fam] = load_hcc(con, ref, log)
        elif fam == "elixhauser":
            out[fam] = load_elixhauser(con, ref, log)
    from . import api

    api.clear_cache()
    return out

"""Impact calculators backed by the engines.

register() plugs them into the rules registry (GET /api/rules/impact: what a version or rule version would change) and
adds engine figures to the change watch's calculators (ccc.changewatch.impact). Both answer only once the engines have
run on the database (build/build_findings.py writes engine_result); before that the registry says so and the change
watch's counts stay as they are.

- msdrg_weights: release_correction(), the one figure for a weights correction (rules view, change watch through
  correction_impact(), the river through fy2027_correction()).
- icd10cm / icd10pcs: diagnoses or procedures on accounts after the date that the release deletes.
- cpt, em_guideline, pricing_pfs: delivering groups' claims under CPT 2026 against CPT 2027 (the engines' pro_claim).
- signal_criteria and rule kinds: encounters whose engine results cite the rule.
Every amount is the sum of its receipts (tools/reconcile_check.py), and every figure is about Simulated data.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from ccc import db, rules
from ccc.drg import pricing

KINDS = ("signal", "coding", "setting", "edit", "payer_policy", "quality", "status_rule", "pricing_rule")
_done = False


def _ran(con) -> bool:
    return "engine_result" in db.tables(con) and bool(db.scalar("SELECT count(*) FROM engine_result", con=con))


def _not_yet() -> dict:
    return {"available": False, "count": 0, "receipts": [],
            "message": "No encounters have been checked yet, so there's nothing to count."}


def _d(x) -> dt.date | None:
    if x is None:
        return None
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    return dt.date.fromisoformat(str(x)[:10])


def _payloads(con) -> list[dict]:
    out = []
    for r in db.rows("SELECT csn, payload FROM engine_result WHERE mode = 'reproduce'", con=con):
        body = r["payload"]
        out.append(json.loads(body) if isinstance(body, str) else body)
    return out


# --- DRG weights: one figure for a correction, on every screen -----------------------------------------------------------
IPPS_METHODS = ("medicare_ipps", "pct_medicare")
_CORR: dict[tuple, dict] = {}


def eligible_accounts(con, lo: dt.date, hi: dt.date, deployed: dt.date | None) -> list[dict]:
    """Inpatient accounts priced off Medicare IPPS (Medicare and every plan paying a percentage of it; not self-pay,
    not NC or SC Medicaid's own weights), discharged from lo to hi and priced before the new release was deployed."""
    rows = db.rows("SELECT a.hsp_account_id, a.hospital_id, a.payer_id, a.discharge_date, g.drg, g.computed_ts, "
                   "e.csn FROM hsp_account a JOIN account_drg g USING (hsp_account_id) "
                   "LEFT JOIN encounter e ON e.hsp_account_id = a.hsp_account_id "
                   "WHERE g.kind = 'billed' AND a.discharge_date BETWEEN ? AND ? ORDER BY a.hsp_account_id",
                   [lo, hi], con=con)
    methods: dict[str, tuple] = {}
    out = []
    for r in rows:
        pid = r["payer_id"]
        if pid not in methods:
            try:
                p = pricing._payer(pid, con)
                methods[pid] = (((p.get("pricing") or {}).get("inpatient") or {}).get("method") or "medicare_ipps",
                                p.get("kind"))
            except Exception:  # noqa: BLE001
                methods[pid] = (None, None)
        method, kind = methods[pid]
        if method not in IPPS_METHODS or kind == "self_pay":
            continue
        if not r.get("drg") or str(r["drg"]) in ("998", "999"):
            continue
        priced = r.get("computed_ts")
        if deployed and priced and _d(priced) >= deployed:
            continue  # priced after the deployment: it already used the new release
        out.append(r)
    return out


def release_correction(old_version: str = "CMS-1849-FR", new_version: str = "CMS-1849-CN", con=None) -> dict:
    """The money a weights correction moves, the one figure the rules view, the change watch and the river all show.

    Each eligible account (eligible_accounts) is priced twice with ccc.drg.pricing: with the old release (weights,
    standardized amounts and wage index together, pricing.RELEASES) and with the new. Per account: csn,
    hsp_account_id, hospital_id, drg, payer_id, discharge_date, priced_on, reproduce (old release), reprice (new
    release) and delta (new minus old); receipts by account sum to `amount`."""
    with db.use(con) as c:
        old_rel, new_rel = pricing.release_of(old_version), pricing.release_of(new_version)
        if not old_rel or not new_rel:
            raise LookupError(f"{old_version} or {new_version} isn't an IPPS release")
        nv = rules.get_version(new_version, c) or {}
        lo = _d(nv.get("valid_from"))
        deployed = _d(nv.get("deployed_on"))
        hi = (deployed - dt.timedelta(days=1)) if deployed else (_d(nv.get("valid_to")) or db.now().date())
        sig = (str(db.current_path()), old_rel, new_rel,
               db.scalar("SELECT count(*) FROM account_drg WHERE kind = 'billed'", con=c),
               str(db.scalar("SELECT max(computed_ts) FROM account_drg WHERE kind = 'billed'", con=c)))
        if sig in _CORR:
            return _CORR[sig]
        memo: dict[tuple, float | None] = {}

        def amount(a: dict, rel: str) -> float | None:
            key = (a["hospital_id"], a["payer_id"], a["drg"], a["discharge_date"], rel)
            if key not in memo:
                try:
                    memo[key] = pricing.price({"hospital_id": a["hospital_id"], "discharge_date": a["discharge_date"],
                                               "drg": a["drg"]}, a["payer_id"],
                                              {"mode": "reprice", "release": rel, "con": c}).get("amount")
                except (LookupError, ValueError, TypeError):
                    memo[key] = None
            return memo[key]

        elig = eligible_accounts(c, lo, hi, deployed)
        stored = _stored_prices(c, [a["hsp_account_id"] for a in elig], old_version, new_version)
        accounts, unpriced = [], []
        for a in elig:
            # Stored repricing first (P0 priced 'as_billed' on the old release and 'version:<new>' on the new one with
            # the same ccc.drg.pricing); anything missing is priced here, release set by release set.
            st = stored.get(a["hsp_account_id"]) or {}
            old = st.get("old") if st.get("old") is not None else amount(a, old_rel)
            new = st.get("new") if st.get("new") is not None else amount(a, new_rel)
            if old is None or new is None:
                unpriced.append(a["hsp_account_id"])  # critical access hospitals: paid on cost, not under the IPPS
                continue
            accounts.append({"csn": a.get("csn"), "hsp_account_id": a["hsp_account_id"],
                             "hospital_id": a["hospital_id"], "drg": a["drg"], "payer_id": a["payer_id"],
                             "discharge_date": _d(a["discharge_date"]), "priced_on": _d(a.get("computed_ts")),
                             "reproduce": old, "reprice": new, "delta": round(new - old, 2),
                             "source": "stored" if st.get("old") is not None and st.get("new") is not None else "priced"})
        rel = pricing.RELEASES
        out = {"versions": {"from": {"release": old_rel, **{k: rel[old_rel][k] for k in ("msdrg_weights", "pricing_ipps")}},
                            "to": {"release": new_rel, **{k: rel[new_rel][k] for k in ("msdrg_weights", "pricing_ipps")}}},
               "window": {"from": lo, "to": hi, "deployed_on": deployed},
               "eligibility": "Inpatient accounts priced off Medicare IPPS (Medicare and plans paying a percentage of "
                              "it; not self-pay, not Medicaid's own weights), discharged in the window and priced "
                              "before the new release was deployed. Critical access hospitals are paid on cost, not "
                              "under the IPPS, so their accounts are left out.",
               "left_out": {"no_ipps_price": len(unpriced)},
               "accounts": accounts, "count": len(accounts),
               "amount": round(sum(a["delta"] for a in accounts), 2),
               "receipts": [{"id": a["hsp_account_id"], "amount": a["delta"]} for a in accounts],
               "label": "Simulated",
               "basis": (f"Accounts discharged from {lo.day} {lo:%B %Y} to {hi.day} {hi:%B %Y}, each priced under the "
                         f"{rel[old_rel]['label']} and again under the {rel[new_rel]['label']}, with each release's "
                         f"weights, standardized amounts and wage index together. Each account's figure is the "
                         f"{_document(new_rel)} price minus the {_document(old_rel)} price.") if lo and hi else ""}
        _CORR.clear()
        _CORR[sig] = out
        return out


def _document(release: str) -> str:
    """The Federal Register document a release came from, as its label names it ('CMS-1849-CN')."""
    label = pricing.RELEASES.get(release, {}).get("label") or ""
    m = re.search(r"\(([^)]+)\)", label)
    return m.group(1) if m else (pricing.RELEASES.get(release, {}).get("msdrg_weights") or release)


def _stored_prices(con, accounts: list[str], old_version: str, new_version: str) -> dict[str, dict]:
    """Stored prices per account, used only when the row names the whole release set: the billed price when it used
    the old weights and the old rates, and the 'version:<new>' scenario when it used the new weights and rates."""
    if not accounts or "reprice" not in db.tables(con):
        return {}
    rel = pricing.RELEASES
    old_rates = rel.get(pricing.release_of(old_version) or "", {}).get("pricing_ipps")
    new_rates = rel.get(pricing.release_of(new_version) or "", {}).get("pricing_ipps")
    out: dict[str, dict] = {}
    rows = db.rows("SELECT hsp_account_id, scenario, price, versions FROM reprice WHERE list_contains(?, hsp_account_id) "
                   "AND scenario IN ('as_billed', ?)", [accounts, f"version:{new_version}"], con=con)

    def vid(v: dict, family: str):
        x = (v or {}).get(family)
        return x.get("version_id") if isinstance(x, dict) else x

    for r in rows:
        v = r.get("versions")
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                v = {}
        slot = out.setdefault(r["hsp_account_id"], {})
        if r["scenario"] == "as_billed" and vid(v, "msdrg_weights") == old_version and vid(v, "pricing_ipps") == old_rates:
            slot["old"] = r.get("price")
        elif (r["scenario"] == f"version:{new_version}" and vid(v, "msdrg_weights") == new_version
              and vid(v, "pricing_ipps") == new_rates):
            slot["new"] = r.get("price")
    return out


def correction_impact(con, params: dict) -> dict:
    """The change watch's figures for a weights correction item ({from_version, to_version}): the same accounts and
    dollars as release_correction, with counts of accounts and claims."""
    from ccc.changewatch import impact as cwi  # noqa: PLC0415

    out = release_correction(params.get("from_version") or "CMS-1849-FR", params.get("to_version") or "CMS-1849-CN",
                             con)
    accounts = [a["hsp_account_id"] for a in out["accounts"]]
    return {"counts": {"accounts": out["count"], "claims": cwi.claims_for(con, accounts, [])},
            "dollars": out["amount"], "receipts": out["receipts"], "basis": out["basis"],
            "eligibility": out["eligibility"], "versions": out["versions"], "window": out["window"],
            "label": "Simulated"}


def fy2027_correction(con=None) -> dict:
    """The FY2027 IPPS correction notice (CMS-1849-CN) against the final rule (CMS-1849-FR)."""
    return release_correction("CMS-1849-FR", "CMS-1849-CN", con)


def _billed_accounts(con, lo: dt.date, hi: dt.date) -> list[dict]:
    return eligible_accounts(con, lo, hi - dt.timedelta(days=1), None)


def msdrg_weights(spec: dict) -> dict:
    with db.reader() as con:
        if not _ran(con):
            return _not_yet()
        prev = spec.get("previous") or {}
        if not prev:
            return {"count": 0, "amount": 0.0, "receipts": [],
                    "basis": f"{spec['version_id']} replaces no earlier weights, so nothing was priced with others."}
        try:
            out = release_correction(prev["version_id"], spec["version_id"], con)
        except LookupError as e:
            return {"available": False, "count": 0, "receipts": [], "message": str(e)}
    return {k: out[k] for k in ("count", "amount", "receipts", "label", "basis", "versions", "window", "eligibility")}


# --- code sets -------------------------------------------------------------------------------------------------------------
def code_release(spec: dict) -> dict:
    fam = spec.get("family") or "icd10cm"
    with db.reader() as con:
        if not _ran(con):
            return _not_yet()
        v = rules.get_version(spec["version_id"], con) or {}
        day = _d(v.get("valid_from"))
        deleted = [r["code"] for r in db.rows(
            "SELECT DISTINCT code FROM ref_code_change WHERE family = ? AND version_id = ? AND action = 'delete'",
            [fam, spec["version_id"]], con=con)] if "ref_code_change" in db.tables(con) else []
        table = "account_dx" if fam == "icd10cm" else "account_px"
        rows = db.rows(f"SELECT d.hsp_account_id, count(*) AS n FROM {table} d JOIN hsp_account a USING (hsp_account_id) "
                       f"WHERE (a.discharge_date >= ? OR a.discharge_date IS NULL) AND list_contains(?, d.code) "
                       f"GROUP BY 1 ORDER BY 1", [day, deleted or ["-"]], con=con) if day else []
        fnd = db.scalar("SELECT count(*) FROM finding WHERE type = 'invalid_for_date' AND coalesce(source, 'engines') = "
                        "'engines'", con=con) if "finding" in db.tables(con) else 0
    rec = [{"id": r["hsp_account_id"], "count": int(r["n"])} for r in rows]
    return {"count": sum(r["count"] for r in rec), "receipts": rec, "deleted_codes": len(deleted),
            "engine_findings": fnd, "label": "Simulated",
            "basis": (f"Codes on accounts discharged on or after {day.day} {day:%B %Y} that the {v.get('label') or ''} "
                      f"{CODE_SETS.get(fam, fam)} release deletes.").replace("the  ", "the ") if day
            else "The release has no start date."}


CODE_SETS = {"icd10cm": "ICD-10-CM", "icd10pcs": "ICD-10-PCS"}


# --- maternity CPT 2027 ------------------------------------------------------------------------------------------------------
def maternity(spec: dict) -> dict:
    with db.reader() as con:
        if not _ran(con):
            return _not_yet()
        bodies = _payloads(con)
    rec = []
    for b in bodies:
        pc = b.get("pro_claim")
        if not pc or pc.get("difference") is None:
            continue
        rec.append({"id": b["csn"], "amount": round(float(pc["difference"]), 2),
                    "label": f"{pc['year']} {pc['total']:,.2f} against {pc['compare']['year']} "
                             f"{pc['compare']['total']:,.2f}"})
    total = round(sum(r["amount"] for r in rec), 2)
    return {"count": len(rec), "amount": total, "receipts": rec, "label": "Simulated",
            "basis": "Each delivery's obstetric claim priced under CPT 2026 (global package) and again under CPT 2027 "
                     "(labor days, delivery and visits), with the CPT 2027 total minus the CPT 2026 total."}


# --- rules cited by engine results --------------------------------------------------------------------------------------------
def cited(spec: dict) -> dict:
    rid = spec.get("rule_id")
    vid = spec.get("version_id")
    with db.reader() as con:
        if not _ran(con):
            return _not_yet()
        bodies = _payloads(con)
        named = f"rule {rid}" if rid else f"\"{(rules.get_version(vid, con) or {}).get('label') or vid}\""
    rec = []
    for b in bodies:
        n = 0
        for f in b.get("findings") or []:
            n += any((r.get("rule_id") == rid) or (not rid and r.get("version_id") == vid)
                     for r in f.get("rule_versions") or [])
        for c in b.get("checks") or []:
            n += any((r.get("rule_id") == rid) or (not rid and r.get("version_id") == vid)
                     for r in c.get("rule_versions") or [])
        for s in (b.get("lanes") or {}).get("signals") or []:
            n += (s.get("rule_id") == rid) or (not rid and s.get("version_id") == vid)
        if n:
            rec.append({"id": b["csn"], "count": n})
    return {"count": sum(r["count"] for r in rec), "receipts": rec, "label": "Simulated",
            "basis": f"Findings, checks and signals that cite {named}, counted for each encounter."}


# --- the change watch's calculators: engine figures beside their counts ----------------------------------------------------
def _wrap_changewatch() -> None:
    from ccc.changewatch import impact as cwi  # noqa: PLC0415

    def wrap(name: str, extra, needs_engines: bool = True):
        c = cwi.CALCULATORS.get(name)
        if c is None or getattr(c.fn, "_engines", False):
            return

        def fn(con, item, params, _orig=c.fn):
            out = _orig(con, item, params)
            try:
                if (not needs_engines or _ran(con)) and out.get("status", "computed") == "computed":
                    out.update(extra(con, item, params) or {})
            except Exception as e:  # noqa: BLE001 - engine figures are an extra, never the reason a count fails
                out["engines_note"] = f"The encounter-level figures failed ({type(e).__name__})."
            return out

        fn._engines = True
        cwi.CALCULATORS[name] = cwi.Calculator(name, fn, c.needs)

    def icd(con, item, params):
        n = db.scalar("SELECT count(*) FROM finding WHERE type = 'invalid_for_date' AND coalesce(source, 'engines') = "
                      "'engines'", con=con) if "finding" in db.tables(con) else 0
        return {"engine_findings": n}

    # The change watch's maternity_cpt_2027 keeps its own population figure (posted and forecast apart), and the
    # weights correction comes from correction_impact, which it calls itself.
    wrap("icd10_code_changes", icd)


def register() -> list[str]:
    """Plug the calculators in (safe to call again). Returns the registry keys."""
    global _done
    keys = {"msdrg_weights": msdrg_weights, "icd10cm": code_release, "icd10pcs": code_release, "cpt": maternity,
            "em_guideline": maternity, "pricing_pfs": maternity, "signal_criteria": cited, "payer_policy": cited}
    for k in KINDS:
        keys.setdefault(k, cited)
    for k, fn in keys.items():
        rules.register_impact(k, fn)
    if not _done:
        _wrap_changewatch()
        _done = True
    return sorted(keys)

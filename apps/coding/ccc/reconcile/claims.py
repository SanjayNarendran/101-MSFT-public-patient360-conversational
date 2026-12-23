"""Version context, grouping and pricing for one claim under the chosen clocks.

    vctx = VersionContext(service_date, mode, as_of, pins)
    vctx.pick(family) -> the version row in force (reproduce) or chosen (reprice)
    group(dx, px, ev, vctx) -> CMS's grouper (JVM) result, the Python grouper when Java isn't built
    price(ev, grouping, vctx) -> the payer's facility price through ccc.drg.pricing
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from ccc import db, rules
from ccc.drg import grouper, pricing, pygrouper

FACILITY_FAMILIES = ["icd10cm", "icd10pcs", "msdrg", "msdrg_weights", "ccmcc", "mce", "pricing_ipps",
                     "pricing_nc_medicaid_weights", "pricing_nc_medicaid_base", "coding_guideline", "smm",
                     "elixhauser", "hcc"]
PRO_FAMILIES = ["icd10cm", "cpt", "hcpcs", "pricing_pfs", "ncci", "em_guideline", "coding_guideline"]


@dataclass
class VersionContext:
    service_date: dt.date
    mode: str = "reproduce"
    as_of: object = None
    pins: dict = field(default_factory=dict)
    con: object = None
    _cache: dict = field(default_factory=dict)

    def pick(self, family: str, on_date=None) -> dict | None:
        d = on_date or self.service_date
        key = (family, d)
        if key not in self._cache:
            v = None
            try:
                v = rules.select_version(family, d, as_of=self.as_of, mode=self.mode, version_id=self.pins.get(family),
                                         con=self.con)
            except (KeyError, ValueError):
                v = None
            if v is None and self.mode == "reproduce":
                # Nothing was in use at as_of for this date: say so and fall back to what is known now.
                try:
                    v = rules.select_version(family, d, mode="reprice", con=self.con)
                    if v:
                        v["selection"] = {**(v.get("selection") or {}), "reason": "not_in_use_at_as_of"}
                except (KeyError, ValueError):
                    v = None
            self._cache[key] = v
        return self._cache[key]

    def pricing_ctx(self) -> dict:
        ctx = {"mode": self.mode, "con": self.con, "versions": dict(self.pins)}
        if self.as_of is not None:
            ctx["as_of"] = self.as_of
        elif self.mode == "reproduce":
            ctx["as_of"] = dt.datetime.combine(self.service_date, dt.time.max)
        return ctx

    def refdata_kw(self) -> dict:
        kw = {"con": self.con}
        if self.mode == "reproduce" and self.as_of is not None:
            kw.update(as_of=self.as_of, mode="reproduce")
        if self.pins.get("icd10cm"):
            kw["version_id"] = self.pins["icd10cm"]
        return kw

    def selected(self, families: list[str]) -> list[dict]:
        out = []
        for f in families:
            v = self.pick(f)
            if not v:
                continue
            out.append({"family": f, "version_id": v["version_id"], "label": v.get("label"),
                        "valid_from": v.get("valid_from"), "valid_to": v.get("valid_to"),
                        "recorded_at": v.get("recorded_at"), "superseded_at": v.get("superseded_at"),
                        "deployed_on": (v.get("local") or {}).get("deployed_on") or v.get("deployed_on"),
                        "reason": (v.get("selection") or {}).get("reason")})
        return out


def claim_for(ev: dict, dx: list[dict], px: list[dict]) -> dict:
    t = ev["times"]
    los = max(((t["discharge"] or t["admit"]).date() - t["admit"].date()).days, 1) if t.get("admit") else 1
    age = ev.get("age") or 0
    claim = {"age": age, "sex": (ev.get("sex") or "U")[:1], "discharge_status": 1,
             "discharge_date": str(t["service_date"]), "los": los,
             "pdx": {"code": dx[0]["code"], "poa": dx[0].get("poa") or ""} if dx else {"code": "", "poa": ""},
             "sdx": [{"code": c["code"], "poa": c.get("poa") or ""} for c in dx[1:]],
             "px": [p["code"] for p in px]}
    if ev.get("setting") == "newborn":
        claim["age_days_admit"] = 0
        claim["age_days_discharge"] = max((t["discharge"].date() - t["admit"].date()).days, 0) if t.get("discharge") else 0
    return claim


def group(ev: dict, dx: list[dict], px: list[dict], vctx: VersionContext) -> dict | None:
    if not dx:
        return None
    v = vctx.pick("msdrg")
    label = (v or {}).get("label") or grouper.version_for_discharge(vctx.service_date)
    claim = claim_for(ev, dx, px)
    if grouper.available():
        try:
            out = grouper.group(claim, label)
            out["grouper_run"] = "cms_java"
            return out
        except Exception:  # noqa: BLE001 - fall back to the Python path that matches it
            pass
    out = pygrouper.group_py(claim, label)
    out["grouper_run"] = "python"
    return out


def price(ev: dict, grouping: dict | None, vctx: VersionContext) -> dict | None:
    if not grouping or not grouping.get("drg") or grouping["drg"] == "999":
        return None
    acct = {"hospital_id": ev["encounter"].get("hospital_id"), "discharge_date": vctx.service_date,
            "drg": grouping["drg"]}
    payer = ev.get("payer") or ev["encounter"].get("payer_id")
    try:
        return pricing.price(acct, payer if isinstance(payer, dict) and payer.get("pricing") else
                             ev["encounter"].get("payer_id"), vctx.pricing_ctx())
    except Exception as e:  # noqa: BLE001 - a price we can't compute is reported, never invented
        return {"error": f"{type(e).__name__}: {e}", "amount": None, "drg": grouping["drg"]}


def weight_version_id(p: dict | None) -> str | None:
    if not p:
        return None
    vs = p.get("versions") or {}
    v = vs.get("msdrg_weights") or vs.get("pricing_nc_medicaid_weights") or {}
    return v.get("version_id")


KEEP_CAPS = {"cc", "mcc", "cc/mcc", "mv", "ecmo", "o.r.", "or.", "ami", "copd", "gi", "hiv", "ent", "tia", "uti",
             "ptca", "cabg", "aicd", "icd", "ecg", "cns", "ivc", "pdx", "mdc", "drg", "dvt", "ards", "ccu", "icu"}


def sentence_case(title: str | None) -> str:
    """'SIMPLE PNEUMONIA AND PLEURISY WITHOUT CC/MCC' or 'Without Cc/Mcc' -> 'Simple pneumonia and pleurisy without
    CC/MCC': lower case with abbreviations kept."""
    if not title:
        return ""
    words = []
    for i, w in enumerate(title.split()):
        low = w.lower()
        bare = low.strip(",;()")
        if bare in KEEP_CAPS:
            words.append(w.upper().replace("O.R.", "O.R."))
        else:
            words.append(low.capitalize() if i == 0 else low)
    return " ".join(words)


def drg_title(drg: str, vctx: VersionContext) -> str:
    wv = vctx.pick("msdrg_weights")
    if not wv:
        return ""
    return db.scalar("SELECT title FROM ref_drg WHERE version_id = ? AND drg = ?", [wv["version_id"], drg],
                     con=vctx.con) or ""

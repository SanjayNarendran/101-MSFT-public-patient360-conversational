"""Prices the population's accounts and charges with ccc.drg.pricing, vectorized.

pricing.price() and price_professional() look versions and rates up per call (a few milliseconds each), too slow for a
few hundred thousand accounts and a couple of million charges. This module calls the same functions once per distinct
input instead (pricing.pick and pick_or_latest per date and clock, medicare_base and nc_base per hospital and rate
version, the weight tables per version, medicare_pfs per code, year and state) and applies price()'s arithmetic and
rounding to each row, so every amount equals what price() returns for that account (tests/test_population.py checks
a sample against price() itself).

Accounts a method can't price (no weight for the DRG in that table, no Medicare wage index for a critical access
hospital) get no price and a note, the way price() raises for them.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd

from ccc.drg import pricing

NC_WEIGHTS_FROM = dt.date(2026, 10, 1)


class Pricer:
    def __init__(self, con):
        self.con = con
        self.payers = {}
        for r in con.execute("SELECT payer_id, kind, pricing FROM payer").fetchall():
            pr = r[2] if isinstance(r[2], dict) else json.loads(r[2] or "{}")
            self.payers[r[0]] = {"kind": r[1], "pricing": pr}
        self.hospitals = {r[0]: {"ccn": r[1], "state": r[2]}
                          for r in con.execute("SELECT hospital_id, ccn, state FROM hospital").fetchall()}
        self._pick: dict = {}
        self._mbase: dict = {}
        self._ncbase: dict = {}
        self._weights: dict = {}
        self._ncweights: dict = {}
        self._pfs: dict = {}
        self._pfs_version: dict = {}
        self._endo: dict = {}
        self._opps: dict = {}
        self._opps_version: dict = {}

    # --- version selection, exactly as pricing.price() does it -----------------------------------------------------
    def pick(self, family: str, d: dt.date, mode: str, latest: bool = False) -> str | None:
        key = (family, d, mode, latest)
        if key not in self._pick:
            ctx = {"mode": mode}
            if latest:
                v, _ = pricing.pick_or_latest(family, d, ctx, self.con)
            else:
                v = pricing.pick(family, d, ctx, self.con)
            self._pick[key] = v["version_id"] if v else None
        return self._pick[key]

    def versions(self, d: dt.date, mode: str) -> dict:
        return {"msdrg_weights": self.pick("msdrg_weights", d, mode), "pricing_ipps": self.pick("pricing_ipps", d, mode),
                "pricing_nc_medicaid_weights": self.pick("pricing_nc_medicaid_weights", max(d, NC_WEIGHTS_FROM), mode,
                                                         latest=True),
                "pricing_nc_medicaid_base": self.pick("pricing_nc_medicaid_base", d, mode, latest=True)}

    # --- components ------------------------------------------------------------------------------------------------
    def medicare_base(self, ccn: str, vid: str | None) -> float | None:
        key = (ccn, vid)
        if key not in self._mbase:
            try:
                self._mbase[key] = pricing.medicare_base(ccn, vid, self.con)["base"] if vid else None
            except (KeyError, IndexError):
                self._mbase[key] = None
        return self._mbase[key]

    def nc_base(self, ccn: str, vid: str | None) -> float | None:
        key = (ccn, vid)
        if key not in self._ncbase:
            self._ncbase[key] = pricing.nc_base(ccn, vid, self.con)["base"] if vid else None
        return self._ncbase[key]

    def weights(self, vid: str | None) -> dict:
        if vid not in self._weights:
            self._weights[vid] = {r[0]: r[1] for r in self.con.execute(
                "SELECT drg, weight_capped FROM ref_drg WHERE version_id = ?", [vid]).fetchall()} if vid else {}
        return self._weights[vid]

    def nc_weights(self, vid: str | None) -> dict:
        if vid not in self._ncweights:
            self._ncweights[vid] = {r[0]: r[1] for r in self.con.execute(
                "SELECT drg, weight FROM ref_nc_drg_weight WHERE version_id = ?", [vid]).fetchall()} if vid else {}
        return self._ncweights[vid]

    # --- facility ------------------------------------------------------------------------------------------------
    def price_accounts(self, frame: pd.DataFrame, mode: str) -> pd.DataFrame:
        """frame: hospital_id, payer_id, discharge_date (date), drg. Returns weight, price, method, versions (JSON)."""
        out = pd.DataFrame(index=frame.index)
        if frame.empty:
            for c in ("weight", "price", "method", "versions"):
                out[c] = pd.Series(dtype="object")
            return out
        keys = frame[["hospital_id", "payer_id", "discharge_date", "drg"]].astype(object)
        uniq = keys.drop_duplicates()
        results = {}
        for hid, pid, d, drg in uniq.itertuples(index=False, name=None):
            results[(hid, pid, d, drg)] = self._one(hid, pid, d, drg, mode)
        rows = [results[k] for k in keys.itertuples(index=False, name=None)]
        # object columns keep None for "no price" (a float column would turn it into NaN)
        out["weight"] = pd.Series([r[0] for r in rows], index=frame.index, dtype=object)
        out["price"] = pd.Series([r[1] for r in rows], index=frame.index, dtype=object)
        out["method"] = [r[2] for r in rows]
        out["versions"] = [r[3] for r in rows]
        return out

    def _one(self, hid: str, pid: str, d: dt.date, drg: str | None, mode: str):
        if drg is None or (isinstance(drg, float) and np.isnan(drg)):
            return (None, None, None, None)
        drg = str(drg).zfill(3)
        h = self.hospitals[hid]
        rule = (self.payers[pid]["pricing"] or {}).get("inpatient") or {}
        method = rule.get("method") or "medicare_ipps"
        v = self.versions(d, mode)
        if method == "nc_medicaid_drg":
            w = self.nc_weights(v["pricing_nc_medicaid_weights"]).get(drg)
            b = self.nc_base(h["ccn"], v["pricing_nc_medicaid_base"])
            ver = {"pricing_nc_medicaid_weights": v["pricing_nc_medicaid_weights"],
                   "pricing_nc_medicaid_base": v["pricing_nc_medicaid_base"], "method": method}
            if w is None or b is None:
                return (w, None, method, json.dumps({**ver, "note": "no NC Medicaid weight for this DRG"}))
            pct = float(rule.get("pct_of_ffs", 1.0))
            return (w, round(b * w * pct, 2), method, json.dumps(ver))
        w = self.weights(v["msdrg_weights"]).get(drg)
        b = self.medicare_base(h["ccn"], v["pricing_ipps"])
        ver = {"msdrg_weights": v["msdrg_weights"], "pricing_ipps": v["pricing_ipps"], "method": method}
        if w is None or b is None:
            why = "no Medicare wage index (critical access hospital, paid on cost)" if b is None else "no weight"
            return (w, None, method, json.dumps({**ver, "note": why}))
        amount = round(b * w, 2)
        if method == "pct_medicare":
            amount = round(amount * float(rule.get("pct", 1.0)), 2)
        elif method == "aprdrg_placeholder":
            amount = round(amount * float(rule.get("pct", 0.85)), 2)
        return (w, amount, method, json.dumps(ver))

    # --- professional ---------------------------------------------------------------------------------------------
    def pfs_version(self, dos: dt.date) -> str | None:
        """The fee schedule version price_professional() uses for a date of service (CY2025 to CY2027 are loaded)."""
        if dos not in self._pfs_version:
            v = pricing.pick("pricing_pfs", dos, {}, self.con)
            self._pfs_version[dos] = v["version_id"] if v else None
        return self._pfs_version[dos]

    def pfs(self, code: str, dos: dt.date, state: str, facility: bool = True) -> float | None:
        """Medicare fee schedule amount for one unit, facility (hospital settings) or non-facility (office visits)."""
        key = (code, self.pfs_version(dos), state, facility)
        if key not in self._pfs:
            try:
                m = pricing.medicare_pfs(code, "", dos, state, facility, {}, self.con)
                self._pfs[key] = m["amount"]
            except (KeyError, LookupError, IndexError, TypeError):
                self._pfs[key] = None
        return self._pfs[key]

    def endoscopy_lines(self, codes: list[str], pid: str, dos: dt.date, state: str, facility: bool = True) -> list:
        """The payer's allowed amount for each line of one claim's endoscopies, from ccc.edits.price_pro_lines (the
        engines' claim-level pricing: fees from ccc.drg.pricing, the multiple endoscopy rule, then the payer's
        percentage), cached per payer, fee schedule, state and setting."""
        key = (tuple(codes), pid, self.pfs_version(dos), state, facility)
        if key not in self._endo:
            from ccc import edits

            r = edits.price_pro_lines([{"code": c} for c in codes], pid, dos, "facility" if facility else "nonfacility",
                                      state, self.con)
            self._endo[key] = ([ln["allowed"] for ln in r["lines"]], r["allowed"])
        return self._endo[key][0]

    def claim_allowed(self, codes: list[str], pid: str, dos: dt.date, state: str, facility: bool = True) -> float:
        """The claim's allowed amount as price_pro_lines totals it (the payer's percentage on the Medicare total)."""
        self.endoscopy_lines(codes, pid, dos, state, facility)
        return self._endo[(tuple(codes), pid, self.pfs_version(dos), state, facility)][1]

    def removal(self, codes: list[str], remove: str, pid: str, dos: dt.date, state: str, facility: bool = True) -> float:
        """What a claim's allowed amount changes by when one endoscopy line comes off: the claim without it, less the
        claim with it (negative). Whichever line is the highest-valued, that's the line's fee less the base's."""
        rest = [c for c in codes if c != remove]
        return round(self.claim_allowed(rest, pid, dos, state, facility)
                     - self.claim_allowed(codes, pid, dos, state, facility), 2)

    # --- outpatient facility ---------------------------------------------------------------------------------------
    def opps_amounts(self, frame: pd.DataFrame) -> pd.Series:
        """frame: hospital_id, payer_id, dos (date), lines (a tuple of (code, units)). The payer's facility payment from
        pricing.price_outpatient(), called once per distinct claim (hospital, OPPS version, lines). None where it
        can't price (no OPPS wage adjustment for a critical access hospital, a code not loaded)."""
        out = []
        for hid, pid, dos, lines in frame[["hospital_id", "payer_id", "dos", "lines"]].itertuples(index=False, name=None):
            if dos not in self._opps_version:
                v = pricing.pick("pricing_opps", dos, {}, self.con)
                self._opps_version[dos] = v["version_id"] if v else None
            key = (hid, self._opps_version[dos], tuple(lines or ()))
            if key not in self._opps:
                try:
                    claim = {"hospital_id": hid, "dos": dos, "lines": [{"code": c, "units": u} for c, u in key[2]]}
                    self._opps[key] = pricing.price_outpatient(claim, "medicare", {"con": self.con})["amount"]
                except (KeyError, LookupError, ValueError, TypeError):
                    self._opps[key] = None
            amount = self._opps[key]
            rule = (self.payers[pid]["pricing"] or {}).get("outpatient") or {"method": "medicare_opps"}
            if amount is None or rule.get("method") not in ("medicare_opps", "pct_medicare"):
                out.append(None)
            elif rule.get("method") == "pct_medicare":
                out.append(round(amount * float(rule.get("pct", 1.0)), 2))
            else:
                out.append(amount)
        return pd.Series(out, index=frame.index, dtype="object")

    def price_charges(self, frame: pd.DataFrame) -> pd.Series:
        """frame: code, dos (date), state, payer_id, units and setting. The payer's professional amount, like
        price_professional(): clinic visits are office visits, priced non-facility; every other setting is a hospital
        setting, priced facility."""
        keys = frame[["code", "dos", "state", "payer_id", "units"]].astype(object)
        office = (frame["setting"] == "clinic").to_numpy() if "setting" in frame else np.zeros(len(frame), dtype=bool)
        cache = {}
        out = []
        for (code, dos, state, pid, units), off in zip(keys.itertuples(index=False, name=None), office):
            k = (code, self.pfs_version(dos), state, pid, units, not off)
            if k not in cache:
                base = self.pfs(code, dos, state, not off)
                if base is None:
                    cache[k] = None
                else:
                    amount = round(base * int(units or 1), 2)
                    rule = (self.payers[pid]["pricing"] or {}).get("professional") or {"method": "medicare_pfs"}
                    if rule.get("method") == "pct_medicare":
                        amount = round(amount * float(rule.get("pct", 1.0)), 2)
                    cache[k] = amount
            out.append(cache[k])
        return pd.Series(out, index=frame.index, dtype="float64")

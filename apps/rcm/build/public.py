"""Public reference data (US government works, public domain), downloaded once into data/raw/rcm/:

- CMS FY2026 IPPS Final Rule Table 5: MS-DRG relative weights and mean lengths of stay
- CMS Medicare Inpatient Hospitals by Provider and Service (data year 2024), Massachusetts rows: discharges, average
  covered charges and payments by DRG
- CMS Hospital Provider Cost Report (2024), Massachusetts rows: net patient revenue, receivables, contractual
  allowances, bad debt and charity care, used as peer benchmarks
- CMS Transparency in Coverage public use file (PY2027, 2025 data): marketplace issuers' claims received and denied
- Synthea Coherent Data Set payers.csv (MITRE, CC BY 4.0) into data/raw/coherent/, beside the files stage 1 downloads:
  the payer name of each Epic visit

Every file is optional: when a download fails the build falls back to the approximate values in reference.py and says so.
"""
from __future__ import annotations

import io
import json
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "data" / "raw" / "rcm"

SOURCES = {
    "table5": "https://www.cms.gov/files/zip/fy2026-ipps-fr-table-5.zip",
    "mup_inp_ma": "https://data.cms.gov/data-api/v1/dataset/ca9b5ef0-1386-4759-b2b6-5f9b35116786/data?filter%5BRndrng_Prvdr_State_Abrvtn%5D=MA&size=5000",
    "cost_report_ma": "https://data.cms.gov/data-api/v1/dataset/bcddce31-68ff-4475-9024-77f6eb3a1e96/data?filter%5BState%20Code%5D=MA&size=5000",
    "tic_puf": "https://data.healthcare.gov/datafile/py2027/transparency_in_coverage_PUF.xlsx",
}
FILES = {"table5": "fy2026-ipps-fr-table-5.zip", "mup_inp_ma": "mup_inp_ma.json", "cost_report_ma": "cost_report_ma.json",
         "tic_puf": "tic_puf_py2027.xlsx"}


def fetch(key: str, offline: bool) -> Path | None:
    path = RAW / FILES[key]
    if path.exists() and path.stat().st_size > 1000:
        return path
    if offline:
        return None
    try:
        RAW.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(SOURCES[key], headers={"User-Agent": "Mozilla/5.0 (revenue-cycle-demo)"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        if data.lstrip().startswith(b"<"):
            raise ValueError("Expected data, received HTML or XML")
        path.write_bytes(data)
        return path
    except Exception as e:  # noqa: BLE001
        print(f"  could not download {key}: {type(e).__name__}: {e}")
        return None


def drg_table5(path: Path) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".txt"))
        text = z.read(name).decode("latin1")
    lines = text.splitlines()
    head = next(i for i, ln in enumerate(lines) if ln.startswith("MS-DRG"))
    df = pd.read_csv(io.StringIO("\n".join(lines[head:])), sep="\t", dtype=str)
    df.columns = [c.strip() for c in df.columns]
    out = pd.DataFrame({
        "drg": df["MS-DRG"].str.strip().str.zfill(3),
        "title": df["MS-DRG Title"].str.strip(),
        "mdc": df["MDC"].str.strip(),
        "type": df["TYPE"].str.strip(),
        "weight": pd.to_numeric(df["Weights - 10% Cap Applied"], errors="coerce"),
        "gmlos": pd.to_numeric(df["Geometric mean LOS"], errors="coerce"),
        "amlos": pd.to_numeric(df["Arithmetic mean LOS"], errors="coerce"),
    }).dropna(subset=["weight"])
    return out


def mup_inpatient_ma(path: Path) -> pd.DataFrame:
    d = pd.DataFrame(json.loads(path.read_text()))
    for c in ["Tot_Dschrgs", "Avg_Submtd_Cvrd_Chrg", "Avg_Tot_Pymt_Amt", "Avg_Mdcr_Pymt_Amt"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d["drg"] = d.DRG_Cd.astype(str).str.zfill(3)
    return d


def cost_report_ma(path: Path) -> pd.DataFrame:
    d = pd.DataFrame(json.loads(path.read_text()))
    d = d[(d["CCN Facility Type"] == "STH")].copy()
    num = ["Accounts Receivable", "Less: Allowances for Uncollectible Notes and Accounts Receivable", "Net Patient Revenue",
           "Total Patient Revenue", "Less Contractual Allowance and Discounts on Patients' Accounts", "Total Bad Debt Expense",
           "Cost of Charity Care", "Number of Beds", "Total Discharges (V + XVIII + XIX + Unknown)", "Cost To Charge Ratio",
           "Number of Interns and Residents (FTE)", "Total Days (V + XVIII + XIX + Unknown)", "Total Days Title XVIII", "Total Days Title XIX"]
    for c in num:
        d[c] = pd.to_numeric(d.get(c), errors="coerce")
    d = d[(d["Net Patient Revenue"] > 20e6) & (d["Accounts Receivable"] > 0)]
    ar_net = d["Accounts Receivable"] + d["Less: Allowances for Uncollectible Notes and Accounts Receivable"].fillna(0).clip(upper=0)
    out = pd.DataFrame({
        "hospital": d["Hospital Name"].str.title(),
        "fiscal_year_end": d["Fiscal Year End Date"],
        "beds": d["Number of Beds"],
        "teaching": d["Number of Interns and Residents (FTE)"].fillna(0) > 10,
        "net_patient_revenue": d["Net Patient Revenue"],
        "gross_patient_revenue": d["Total Patient Revenue"],
        "contractual_pct": d["Less Contractual Allowance and Discounts on Patients' Accounts"] / d["Total Patient Revenue"],
        "net_days_in_ar": ar_net / (d["Net Patient Revenue"] / 365),
        "bad_debt_pct_npr": d["Total Bad Debt Expense"] / d["Net Patient Revenue"],
        "charity_cost_pct_npr": d["Cost of Charity Care"] / d["Net Patient Revenue"],
        "cost_to_charge": d["Cost To Charge Ratio"],
        "medicare_day_share": d["Total Days Title XVIII"] / d["Total Days (V + XVIII + XIX + Unknown)"],
        "medicaid_day_share": d["Total Days Title XIX"] / d["Total Days (V + XVIII + XIX + Unknown)"],
    })
    out = out[(out.net_days_in_ar > 5) & (out.net_days_in_ar < 200)]
    return out.reset_index(drop=True)


def tic_denials(path: Path) -> dict:
    x = pd.read_excel(path, sheet_name=None, header=2)
    q = x[[k for k in x if "Ind QHP" in k][0]].drop_duplicates("Issuer_ID")
    for c in ["Issuer_Claims_Received_In_Network", "Issuer_Claims_Denied_In_Network", "Issuer_Claims_Received_Out_Of_Network",
              "Issuer_Claims_Denied_Out_Of_Network"]:
        q[c] = pd.to_numeric(q[c], errors="coerce")
    rec, den = q.Issuer_Claims_Received_In_Network.sum(), q.Issuer_Claims_Denied_In_Network.sum()
    rates = (q.Issuer_Claims_Denied_In_Network / q.Issuer_Claims_Received_In_Network).dropna()
    rates = rates[q.Issuer_Claims_Received_In_Network > 100000]
    return {
        "issuers": int(q.Issuer_ID.nunique()),
        "claims_received_in_network": int(rec),
        "claims_denied_in_network": int(den),
        "in_network_denial_rate": round(float(den / rec), 4),
        "issuer_rate_p10": round(float(rates.quantile(0.1)), 4),
        "issuer_rate_p50": round(float(rates.quantile(0.5)), 4),
        "issuer_rate_p90": round(float(rates.quantile(0.9)), 4),
        "data_year": 2025,
        "source": "CMS Transparency in Coverage PUF, plan year 2027 file (2025 claims), HealthCare.gov issuers",
    }


def coherent_payers(offline: bool) -> bool:
    path = ROOT / "data" / "raw" / "coherent" / "payers.csv"
    if path.is_file():
        return True
    if offline:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen("https://synthea-open-data.s3.amazonaws.com/coherent/unzipped/csv/payers.csv", timeout=120) as r:
            data = r.read()
        pd.read_csv(io.BytesIO(data), usecols=["Id", "NAME"], nrows=1)
        path.write_bytes(data)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  could not download the Synthea payers: {type(e).__name__}: {e}")
        return False


def load_all(*, offline=False) -> dict:
    def optional(key, reader):
        path = fetch(key, offline)
        if path:
            try:
                return reader(path)
            except (OSError, ValueError, KeyError, IndexError, AttributeError, StopIteration, zipfile.BadZipFile) as e:
                print(f"  could not read {key}; using fallback ({e})")
        return None

    payers = coherent_payers(offline)
    t5 = optional("table5", drg_table5)
    mup = optional("mup_inp_ma", mup_inpatient_ma)
    cr = optional("cost_report_ma", cost_report_ma)
    tic = optional("tic_puf", tic_denials)
    status = {"synthea_payers": payers, "table5": t5 is not None, "mup_inpatient_ma": mup is not None, "cost_report_ma": cr is not None, "tic_puf": tic is not None}
    return {"table5": t5, "mup": mup, "cost_report": cr, "tic": tic, "status": status}

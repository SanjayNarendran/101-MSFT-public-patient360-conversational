"""Chart evidence for the chart-linked accounts (the Epic patients): diagnoses, notes and reports around the service,
labs during the stay, and the documentation-integrity and charge-capture findings that cite them.

The notes and reports are the repository's synthetic clinical documents. Where an inpatient CDI opportunity has no
supporting lab in the Epic data, the build writes a short clinical-indicator note and labels it an RCM supplement
note, so the evidence a reviewer sees is always marked with where it came from.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from .simulate import CLARITY, DOCS

ROOT = Path(__file__).resolve().parents[3]
INDICATOR_TEXT = {
    "Acute kidney injury": ("CREATININE", "Creatinine rose to {v} mg/dL on hospital day 2 from a baseline of {b} mg/dL; urine output 0.4 mL/kg/h overnight.", "N17.9 Acute kidney failure, unspecified (CC)"),
    "Acute on chronic systolic heart failure": ("LV EJECTION FRACTION", "Echo shows LVEF {v}%; BNP 1,240 pg/mL; IV furosemide started for volume overload.", "I50.23 Acute on chronic systolic heart failure (MCC)"),
    "Severe malnutrition": ("ALBUMIN", "Dietitian: 9% weight loss over 3 months, intake under 50% for 7 days, albumin {v} g/dL; meets ASPEN criteria for severe malnutrition.", "E43 Unspecified severe protein-calorie malnutrition (MCC)"),
    "Acute respiratory failure": ("SPO2", "SpO2 {v}% on room air, respiratory rate 28; placed on 4 L nasal cannula then high-flow oxygen.", "J96.01 Acute respiratory failure with hypoxia (MCC)"),
    "Sepsis with organ dysfunction": ("LACTATE", "Lactate {v} mmol/L, temperature 38.9 C, heart rate 118, WBC 17.2; blood cultures drawn and antibiotics started within one hour.", "R65.20 Severe sepsis without septic shock (MCC)"),
    "Hyponatremia": ("SODIUM", "Sodium {v} mmol/L on admission; fluid restriction and serial sodium checks ordered.", "E87.1 Hypo-osmolality and hyponatremia (CC)"),
    "Acute blood loss anemia": ("HEMOGLOBIN", "Hemoglobin fell from {b} to {v} g/dL after surgery; one unit of packed red cells transfused.", "D62 Acute posthemorrhagic anemia (CC)"),
    "Morbid obesity (BMI 40+)": ("BMI", "BMI {v} recorded at admission; weight-based dosing and bariatric bed ordered.", "E66.01 Morbid obesity, with Z68.41 BMI 40.0-44.9 (CC)"),
}
INDICATOR_VALUES = {"Acute kidney injury": (2.4, 0.9), "Acute on chronic systolic heart failure": (25, None), "Severe malnutrition": (2.4, None),
                    "Acute respiratory failure": (86, None), "Sepsis with organ dysfunction": (3.6, None), "Hyponatremia": (124, None),
                    "Acute blood loss anemia": (7.1, 10.8), "Morbid obesity (BMI 40+)": (42.6, None)}


def _snippet(path: Path, limit=420) -> str:
    try:
        txt = path.read_text(errors="replace")
    except OSError:
        return ""
    for head in ("IMPRESSION:", "ASSESSMENT AND PLAN", "FINAL DIAGNOSIS", "DIAGNOSIS:"):
        i = txt.find(head)
        if i >= 0:
            s = re.sub(r"\s+", " ", txt[i:i + limit * 2]).strip()
            return s[:limit]
    return re.sub(r"\s+", " ", txt)[:limit]


def load_docs() -> pd.DataFrame:
    di = pd.read_csv(DOCS / "document_index.csv", parse_dates=["ServiceDateTime", "DocumentDateTime"],
                     usecols=["DocumentId", "DocumentType", "Title", "IsScanned", "PAT_ID", "PAT_ENC_CSN_ID", "ORDER_PROC_ID", "AccessionNumber",
                              "ServiceDateTime", "DocumentDateTime", "AuthorName", "Department", "Campus", "OneLakePath", "GroundTruthTextPath"])
    return di


def account_evidence(a: pd.DataFrame, ids, docs: pd.DataFrame) -> dict:
    """Evidence per chart-linked account id: diagnoses, documents with snippets, key labs."""
    sub = a[a.account_id.isin(ids) & a.chart_linked]
    if not len(sub):
        return {}
    dx = pd.read_csv(CLARITY / "PAT_ENC_DX.csv.gz", usecols=["PAT_ENC_CSN_ID", "DX_ID", "PRIMARY_DX_YN", "LINE"])
    edg = pd.read_csv(CLARITY / "CLARITY_EDG.csv.gz", usecols=["DX_ID", "DX_NAME", "CURRENT_ICD10_LIST"])
    dx = dx[dx.PAT_ENC_CSN_ID.isin(sub.PAT_ENC_CSN_ID.dropna().astype("int64"))].merge(edg, on="DX_ID")
    res = pd.read_csv(CLARITY / "ORDER_RESULTS.csv.gz", usecols=["PAT_ENC_CSN_ID", "COMPONENT_ID", "RESULT_TIME", "ORD_NUM_VALUE", "REFERENCE_UNIT"],
                      parse_dates=["RESULT_TIME"])
    res = res[res.PAT_ENC_CSN_ID.isin(sub.PAT_ENC_CSN_ID.dropna().astype("int64"))]
    comp = pd.read_csv(CLARITY / "CLARITY_COMPONENT.csv.gz", usecols=["COMPONENT_ID", "NAME"])
    res = res.merge(comp, on="COMPONENT_ID")
    docs = docs[docs.PAT_ID.isin(sub.PAT_ID)]
    out = {}
    for r in sub.itertuples():
        e = {"diagnoses": [], "documents": [], "labs": [], "supplement": None}
        if pd.notna(r.PAT_ENC_CSN_ID):
            d = dx[dx.PAT_ENC_CSN_ID == int(r.PAT_ENC_CSN_ID)].sort_values("LINE")
            e["diagnoses"] = [{"code": c, "name": n, "primary": p == "Y"} for c, n, p in zip(d.CURRENT_ICD10_LIST, d.DX_NAME, d.PRIMARY_DX_YN)][:8]
            lab = res[res.PAT_ENC_CSN_ID == int(r.PAT_ENC_CSN_ID)]
            lab = lab[lab.NAME.isin(["CREATININE", "SODIUM", "HEMOGLOBIN", "WBC", "ALBUMIN", "GLUCOSE", "POTASSIUM", "HEMOGLOBIN A1C"])]
            e["labs"] = [{"name": n.title(), "value": v, "unit": u, "time": t.isoformat(sep=" ", timespec="minutes")}
                         for n, v, u, t in zip(lab.NAME, lab.ORD_NUM_VALUE, lab.REFERENCE_UNIT, lab.RESULT_TIME)][:8]
        lo, hi = r.admit_dt - pd.Timedelta(days=10), r.disch_dt + pd.Timedelta(days=3)
        dd = docs[(docs.PAT_ID == r.PAT_ID) & (docs.ServiceDateTime >= lo) & (docs.ServiceDateTime <= hi)]
        if isinstance(r.report_doc_id, str):
            dd = pd.concat([docs[docs.DocumentId == r.report_doc_id], dd]).drop_duplicates("DocumentId")
        for x in dd.head(5).itertuples():
            rel = str(x.OneLakePath).replace("Files/", "")
            e["documents"].append({"id": x.DocumentId, "type": x.DocumentType, "title": x.Title, "date": x.ServiceDateTime.isoformat(sep=" ", timespec="minutes"),
                                   "author": x.AuthorName, "scanned": bool(x.IsScanned), "snippet": "" if x.IsScanned else _snippet(DOCS / rel)})
        if r.cdi_missed and r.cdi_indicator:
            lab_name, tmpl, code = INDICATOR_TEXT[r.cdi_indicator]
            v, b = INDICATOR_VALUES[r.cdi_indicator]
            e["supplement"] = {"source": "RCM supplement note (synthetic clinical indicators)", "indicator": r.cdi_indicator,
                               "text": tmpl.format(v=v, b=b), "suggested_code": code}
        out[int(r.account_id)] = e
    return out


def charge_gaps(a: pd.DataFrame, docs: pd.DataFrame) -> pd.DataFrame:
    """Signed imaging reports with no technical charge (chart-linked studies)."""
    g = a[a.charge_missing & a.chart_linked & a.report_doc_id.notna()]
    if not len(g):
        return pd.DataFrame()
    d = docs.set_index("DocumentId")
    return pd.DataFrame({"account_id": g.account_id.values, "facility_code": g.facility_code.values, "service_date": g.disch_dt.values,
                         "proc_code": g.proc_code.values, "proc_desc": g.proc_desc.values, "study": g.study_desc.values,
                         "accession": g.accession.values, "report_id": g.report_doc_id.values,
                         "report_signed": g.report_doc_id.map(d.DocumentDateTime).values, "expected": g.expected_allowed.values})

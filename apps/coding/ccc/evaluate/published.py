"""Published results from real charts and real coders, shown beside the synthetic scores. Figures and wording come
from the evidence table in docs/coding-command-center.md, section 6 (checked 14 December 2026); links are the ones
that document lists under Sources, and studies it names without a link carry their citation only."""
from __future__ import annotations

CHECKED = "2026-12-14"

PUBLISHED: list[dict] = [
    {"source_id": "soroush-2024", "study": "Soroush et al., NEJM AI 2024",
     "url": "https://doi.org/10.1056/AIdbp2300040",
     "task": "GPT-4 names the code for a code description, without a chart",
     "result": "ICD-10-CM exact match 33.9%, CPT 49.8%; invented codes common",
     "values": {"icd10cm_exact": 0.339, "cpt_exact": 0.498}, "data": "code descriptions",
     "comparable_to": "invalid_codes", "method_kind": "llm_only"},
    {"source_id": "kwan-hou", "study": "Kwan 2024; Hou et al., npj Digital Medicine 2025", "url": None,
     "task": "The same lookup with the code table retrieved, or after fine-tuning",
     "result": "100% with retrieval (100 terms); 69.2% on real notes after fine-tuning",
     "values": {"retrieval_exact": 1.0, "finetuned_real_notes": 0.692}, "data": "code descriptions and real notes",
     "comparable_to": "code_precision", "method_kind": "hybrid"},
    {"source_id": "edin-2023", "study": "Edin et al., SIGIR 2023", "url": "https://arxiv.org/abs/2304.10909",
     "task": "Best trained classifier (PLM-ICD) on MIMIC-IV discharge summaries",
     "result": "Micro-F1 58.5; whole-encounter exact match 0.4%",
     "values": {"micro_f1": 0.585, "encounter_exact": 0.004}, "data": "real charts (MIMIC-IV)",
     "comparable_to": "code_f1", "method_kind": "trained_classifier"},
    {"source_id": "motzfeldt-2025", "study": "Motzfeldt et al., \"Code Like Humans\", 2025",
     "url": "https://arxiv.org/abs/2509.05378",
     "task": "LLM agents follow the Index, the Tabular List and the guidelines on MDACE (302 coder-annotated charts)",
     "result": "Micro-F1 0.43 against PLM-ICD 0.48; chart exact match 2% or lower for every system",
     "values": {"micro_f1": 0.43, "plm_icd_micro_f1": 0.48, "encounter_exact_max": 0.02},
     "data": "real charts (MDACE)", "comparable_to": "code_f1", "method_kind": "hybrid"},
    {"source_id": "wang-2024", "study": "Wang et al., DRG-LLaMA 2024", "url": None,
     "task": "MS-DRG predicted straight from the discharge summary", "result": "Top-1 accuracy 52% to 55%",
     "values": {"drg_top1_low": 0.52, "drg_top1_high": 0.55}, "data": "real charts (MIMIC-IV)",
     "comparable_to": "drg_match", "method_kind": "llm_only"},
    {"source_id": "dai-2026", "study": "Dai et al., npj Digital Medicine 2026",
     "url": "https://www.nature.com/articles/s41746-026-02541-5",
     "task": "13-week trial, 10 certified coders working with LLM help", "result": "F-score 0.754, faster, accuracy held",
     "values": {"f1": 0.754}, "data": "real charts, coders with LLM help", "comparable_to": "code_f1",
     "method_kind": "hybrid"},
    {"source_id": "chen-2026", "study": "Chen et al., Scientific Reports 2026",
     "url": "https://www.nature.com/articles/s41598-026-57682-0",
     "task": "Revenue-weighted review of coded charts",
     "result": "Reviewing the riskiest 20% cut error 43%; a random 20% cut it 20%",
     "values": {"riskiest_20pct": 0.43, "random_20pct": 0.20}, "data": "real charts",
     "comparable_to": "dollars_absolute", "method_kind": "review"},
    {"source_id": "stausberg-2008", "study": "Stausberg et al., 2008", "url": "https://pubmed.ncbi.nlm.nih.gov/17185030/",
     "task": "Human coders assign the principal diagnosis", "result": "Agreement 46.8% (kappa 0.42)",
     "values": {"principal_agreement": 0.468, "kappa": 0.42}, "data": "human coders",
     "comparable_to": "principal_match", "method_kind": "human"},
    {"source_id": "burns-2012", "study": "Burns et al., 2012", "url": "https://pubmed.ncbi.nlm.nih.gov/21795302/",
     "task": "Accuracy of discharge coding across reviews", "result": "Median accuracy 83.2%",
     "values": {"median_accuracy": 0.832}, "data": "human coders (systematic review)",
     "comparable_to": "code_precision", "method_kind": "human"},
    {"source_id": "delivery-studies", "study": "Delivery coding studies (Epidemiology 2021; SMFM, AJOG 2020)",
     "url": None, "task": "Human-coded deliveries checked against the chart",
     "result": "Gestational diabetes sensitivity 95%; about 1 in 4 postpartum hemorrhages not coded",
     "values": {"gdm_sensitivity": 0.95, "pph_missed": 0.25}, "data": "real delivery charts",
     "comparable_to": "code_recall", "method_kind": "human"},
    {"source_id": "klas-2025", "study": "KLAS, Autonomous Coding 2025",
     "url": "https://klasresearch.com/report/autonomous-coding-2025-a-promising-start-for-an-early-market/3166",
     "task": "Customer experience scores for autonomous coding vendors (not accuracy)",
     "result": "Fathom 95.5, Nym 89.6, CodaMetrix 88.8; mostly professional radiology and emergency; no inpatient",
     "values": {}, "data": "customer survey", "comparable_to": None, "method_kind": "vendor"},
]

NOTE = ("No study tests LLM coding on labor and delivery, and none measures whole-chart performance in this health "
        "system's own documentation. The synthetic numbers measure detection of planted errors in charts written for "
        "this lab; the real numbers for this system come from its own blinded coder study.")


def rows() -> list[dict]:
    return [{**p, "checked": CHECKED, "source": "docs/coding-command-center.md, section 6"} for p in PUBLISHED]

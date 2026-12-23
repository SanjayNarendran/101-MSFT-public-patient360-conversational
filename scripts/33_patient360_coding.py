"""Patient 360: the coding demo's episodes, billing and findings (Simulated), from the coding command center's export.

The coding command center (apps/coding) exports its five demo patients to apps/coding/data/export/p360/
(apps/coding/build/export_p360.py): Clarity-shaped tables (UPPER_CASE, the columns of the Bronze copy where the table
already exists), its own derived tables (p360_coding_*, lowercase) and manifest.json. This script writes them into
Patient 360's local data:

  bronze/clarity/<TABLE>.parquet      the export's rows added to the Clarity tables 24 copied (the two new patients,
                                      the episodes' encounters, diagnoses, problems, orders, results, flowsheets,
                                      medicines), and the tables only the coding demo has (HNO_INFO and HNO_NOTE_TEXT,
                                      MAR_ADMIN_INFO, EPISODE and EPISODE_LINK, HSP_ACCOUNT, HSP_ACCT_DX_LIST,
                                      HSP_ACCT_PX_LIST, HSP_ACCT_CPT_CODES, HSP_TRANSACTIONS, ARPB_TRANSACTIONS,
                                      HSP_CLAIM_PRINT, CLARITY_EPM, CLARITY_DRG, CL_ICD_PX, DOC_INFORMATION, ZC_*).
                                      Note text is kept in LINEs of at most 4,000 characters, which join back to the
                                      exact text the citations' character spans index.
  bronze/documents/document_index     the notes and the ambient transcripts as documents with their encounter's CSN;
                                      their text under data/generated/documents/coding/
  bronze/documents/ambient_transcript one row per turn of each ambient transcript (DAX Copilot style)
  p360_coding_<table>.parquet         the command center's episodes, encounters, accounts, codes, findings,
                                      citations and actions (not Epic; Simulated)
  p360_patient, p360_demo             the two new patients in the index, the coding patients' counts refreshed, and
                                      the five coding patients first among the demo patients, each with its story

Run it after 24, which rewrites the Bronze copy and the index from scratch (as 29 runs after 26); 24 needn't run
again for it. Every run first removes what the last one wrote (the ledger in data/generated/p360/local/, encounters
9100000001-9100000099, patients Z1009001 and Z1009002, and every row whose key the export carries), so it can run
again at any time, for example after the command center exports again.

`--fabric` then writes the same rows to the workspace and checks them through the Patient360 SQL endpoint (the section
"Fabric" below says where each part goes); `--dry-run` prints what it would write and writes nothing.

Run:  .venv/bin/python scripts/33_patient360_coding.py [--export DIR] [--fabric [--dry-run] [--no-check]]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import time
from pathlib import Path

import duckdb
import pandas as pd

from common import GEN_DIR, ROOT

EXPORT = ROOT / "apps" / "coding" / "data" / "export" / "p360"
SCRIPTS = Path(__file__).resolve().parent

CSN_FIRST, CSN_LAST = 9100000001, 9100000099
NEW_PATIENTS = ("Z1009001", "Z1009002")
CODING_PATIENTS = ("Z1001644", "Z1002941", "Z1003261", "Z1009001", "Z1009002")

# The demo list's line for each coding patient; the episode's own summary and its counts are added to the why.
STORIES = {
    "Z1001644": ("Coding: a sepsis stay and its clinic follow-up",
                 "Admitted with sepsis from pneumonia on 23 November 2026 and seen in clinic on 14 December, with "
                 "ambient recordings; lung cancer in 2021, diabetes with kidney disease. The notes document diagnoses "
                 "the hospital account leaves out, and the clinic visit raises kidney and heart questions for the "
                 "doctor before the note is signed."),
    "Z1002941": ("Coding: an emergency visit kept for observation",
                 "Came to the emergency department on 2 December 2026 and stayed for observation; stroke with "
                 "cognitive decline. The visit is billed at a higher level than the note supports, and a suspected "
                 "pneumonia is coded as if it were confirmed."),
    "Z1003261": ("Coding: outpatient knee surgery",
                 "A pre-op visit on 29 October 2026 and knee arthroscopy as an outpatient on 12 November. The "
                 "surgeon's claim bills a knee procedure that the main procedure already includes."),
    "Z1009001": ("Coding: pregnancy, cesarean delivery and hemorrhage",
                 "Eleven prenatal visits from May 2026, then a delivery stay from 8 December with preeclampsia and "
                 "bleeding after the birth. Her preeclampsia carries the code for pregnancy rather than childbirth, "
                 "which changes payment; the bleeding and anemia need coding or a question to the doctor."),
    "Z1009002": ("Coding: a newborn's birth stay",
                 "Born on 9 December 2026; the stay is linked to the mother's pregnancy. The newborn's claim says "
                 "she was born vaginally, and the birth certificate worksheet misses her mother's transfusion."),
}

# Keys of the Clarity tables 24 copies: an exported row replaces the row with the same key. ZC tables are keyed by
# their first column. Tables 24 doesn't copy are the coding demo's alone and are written whole.
KEYS = {
    "PATIENT": ["PAT_ID"], "PATIENT_RACE": ["PAT_ID", "LINE"], "PAT_ENC": ["PAT_ENC_CSN_ID"],
    "PAT_ENC_HSP": ["PAT_ENC_CSN_ID"], "PAT_ENC_DX": ["PAT_ENC_CSN_ID", "LINE"], "PROBLEM_LIST": ["PROBLEM_LIST_ID"],
    "ORDER_PROC": ["ORDER_PROC_ID"], "ORDER_DX_PROC": ["ORDER_PROC_ID", "LINE"], "ORDER_RAD_ACC_NUM": ["ORDER_PROC_ID", "LINE"],
    "ORDER_RESULTS": ["ORDER_PROC_ID", "LINE"], "ORDER_MED": ["ORDER_MED_ID"], "ORDER_DX_MED": ["ORDER_MED_ID", "LINE"],
    "IP_FLWSHT_REC": ["FSD_ID"], "IP_FLWSHT_MEAS": ["FSD_ID", "LINE", "FLO_MEAS_ID"], "CLARITY_DEP": ["DEPARTMENT_ID"],
    "CLARITY_SER": ["PROV_ID"], "CLARITY_EDG": ["DX_ID"], "CLARITY_EAP": ["PROC_ID"], "CLARITY_COMPONENT": ["COMPONENT_ID"],
    "CLARITY_MEDICATION": ["MEDICATION_ID"], "IP_FLO_GP_DATA": ["FLO_MEAS_ID"],
}
CSN_COLUMNS = ("PAT_ENC_CSN_ID", "DIAG_ENC_CSN_ID", "PRIM_ENC_CSN_ID")
PATIENT_COLUMNS = ("PAT_ID", "PATIENT_ID", "PAT_LINK_ID")

# Every column Patient 360's queries read from the coding demo's tables (record.ts codingQueries), with its type, so
# the record still reads when an export leaves one out.
REQUIRED: dict[str, dict[str, str]] = {
    "EPISODE": {"EPISODE_ID": "BIGINT", "PAT_LINK_ID": "VARCHAR", "NAME": "VARCHAR", "SUM_BLK_TYPE_ID": "VARCHAR",
                "STATUS_C": "INTEGER", "START_DATE": "DATE", "END_DATE": "DATE"},
    "EPISODE_LINK": {"EPISODE_ID": "BIGINT", "LINE": "INTEGER", "PAT_ENC_CSN_ID": "BIGINT", "PAT_ID": "VARCHAR"},
    "HNO_INFO": {"NOTE_ID": "VARCHAR", "PAT_ID": "VARCHAR", "PAT_ENC_CSN_ID": "BIGINT", "IP_NOTE_TYPE_C": "VARCHAR",
                 "NOTE_TYPE": "VARCHAR", "NOTE_TITLE": "VARCHAR", "CURRENT_AUTHOR_ID": "VARCHAR",
                 "DATE_OF_SERVIC_DTTM": "TIMESTAMP", "NOTE_STATUS": "VARCHAR", "SIGNED_DTTM": "TIMESTAMP"},
    "HNO_NOTE_TEXT": {"NOTE_ID": "VARCHAR", "LINE": "INTEGER", "NOTE_TEXT": "VARCHAR"},
    "MAR_ADMIN_INFO": {"ORDER_MED_ID": "BIGINT", "LINE": "INTEGER", "TAKEN_TIME": "TIMESTAMP", "MAR_ACTION_C": "INTEGER",
                       "SIG": "VARCHAR", "DOSE_UNIT": "VARCHAR", "ROUTE": "VARCHAR"},
    "ZC_MAR_RSLT": {"RESULT_C": "INTEGER", "NAME": "VARCHAR"},
    "HSP_ACCOUNT": {"HSP_ACCOUNT_ID": "BIGINT", "PAT_ID": "VARCHAR", "PRIM_ENC_CSN_ID": "BIGINT", "ACCT_BASECLS_HA_C": "INTEGER",
                    "ADM_DATE_TIME": "TIMESTAMP", "DISCH_DATE_TIME": "TIMESTAMP", "PRIMARY_PAYOR_ID": "VARCHAR",
                    "TOT_CHGS": "DOUBLE", "FINAL_DRG_ID": "VARCHAR", "BILL_DRG_WEIGHT": "DOUBLE", "BILL_DRG_MDC_VAL": "VARCHAR",
                    "ACCT_BILLSTS_HA_C": "INTEGER"},
    "ZC_ACCT_BASECLS_HA": {"ACCT_BASECLS_HA_C": "INTEGER", "NAME": "VARCHAR"},
    "ZC_ACCT_BILLSTS_HA": {"ACCT_BILLSTS_HA_C": "INTEGER", "NAME": "VARCHAR"},
    "CLARITY_DRG": {"DRG_ID": "VARCHAR", "DRG_NUMBER": "VARCHAR", "DRG_NAME": "VARCHAR"},
    "CLARITY_EPM": {"PAYOR_ID": "VARCHAR", "PAYOR_NAME": "VARCHAR", "FINANCIAL_CLASS_NAME": "VARCHAR"},
    "HSP_ACCT_DX_LIST": {"HSP_ACCOUNT_ID": "BIGINT", "LINE": "INTEGER", "DX_ID": "BIGINT", "FINAL_DX_POA_C": "VARCHAR"},
    "ZC_DX_POA": {"DX_POA_C": "VARCHAR", "NAME": "VARCHAR", "ABBR": "VARCHAR"},
    "HSP_ACCT_PX_LIST": {"HSP_ACCOUNT_ID": "BIGINT", "LINE": "INTEGER", "FINAL_ICD_PX_ID": "VARCHAR", "PROC_DATE": "DATE"},
    "CL_ICD_PX": {"ICD_PX_ID": "VARCHAR", "ICD_PX_NAME": "VARCHAR", "REF_BILL_CODE": "VARCHAR"},
    "HSP_ACCT_CPT_CODES": {"HSP_ACCOUNT_ID": "BIGINT", "LINE": "INTEGER", "CPT_CODE": "VARCHAR", "CPT_CODE_DATE": "DATE",
                           "CPT_MODIFIERS": "VARCHAR", "CPT_QUANTITY": "DOUBLE"},
    "ARPB_TRANSACTIONS": {"TX_ID": "VARCHAR", "PATIENT_ID": "VARCHAR", "PAT_ENC_CSN_ID": "BIGINT", "TX_TYPE_C": "INTEGER",
                          "SERVICE_DATE": "DATE", "CPT_CODE": "VARCHAR", "MODIFIER_ONE": "VARCHAR", "MODIFIER_TWO": "VARCHAR",
                          "MODIFIER_THREE": "VARCHAR", "MODIFIER_FOUR": "VARCHAR", "PROCEDURE_QUANTITY": "DOUBLE",
                          "AMOUNT": "DOUBLE", "PRIMARY_DX_ID": "BIGINT", "DX_TWO_ID": "BIGINT", "DX_THREE_ID": "BIGINT",
                          "DX_FOUR_ID": "BIGINT", "DX_FIVE_ID": "BIGINT", "DX_SIX_ID": "BIGINT", "SERV_PROVIDER_ID": "VARCHAR",
                          "BILLING_PROV_ID": "VARCHAR", "CLAIM_PRINT_ID": "VARCHAR", "CHARGE_STATUS": "VARCHAR"},
    "HSP_CLAIM_PRINT": {"CLAIM_PRINT_ID": "VARCHAR", "CLAIM_FORM": "VARCHAR", "HSP_ACCOUNT_ID": "BIGINT", "PAT_ID": "VARCHAR",
                        "PAT_ENC_CSN_ID": "BIGINT", "CLM_FREQ_CODE": "VARCHAR", "ORIGINAL_CLAIM_PRINT_ID": "VARCHAR",
                        "TOT_CHGS": "DOUBLE", "CLAIM_STATUS": "VARCHAR", "SUBMIT_DATE": "DATE", "PAYOR_ID": "VARCHAR",
                        "TYPE_OF_BILL": "VARCHAR", "FROM_DATE": "DATE", "TO_DATE": "DATE", "BILLING_PROV_ID": "VARCHAR",
                        "NOTE": "VARCHAR", "PAYER_CLAIM_NUMBER": "VARCHAR", "ACCEPTED_DATE": "DATE", "PAID_DATE": "DATE",
                        "PAID_AMT": "DOUBLE", "EXPECTED_PAYMENT": "DOUBLE", "DENIAL_REASON": "VARCHAR", "SCOPE": "VARCHAR",
                        "SCOPE_NOTE": "VARCHAR", "SCOPE_RULE_ID": "VARCHAR", "SCOPE_RULE_TITLE": "VARCHAR"},
    # 835 remittances, one row per claim payment (Clarity's remittance claim table; CLAIM_PRINT_ID is our link)
    "CL_RMT_CLM_INFO": {"IMAGE_ID": "VARCHAR", "CLAIM_PRINT_ID": "VARCHAR", "ICN": "VARCHAR", "PAYMENT_DATE": "DATE",
                        "CLAIM_CHRG_AMT": "DOUBLE", "ALLOWED_AMT": "DOUBLE", "CLAIM_PAID_AMT": "DOUBLE", "PAT_RESP_AMT": "DOUBLE",
                        "CARC_TEXT": "VARCHAR", "RARC_TEXT": "VARCHAR", "DENIAL_CATEGORY": "VARCHAR", "NOTE": "VARCHAR"},
    "DOC_INFORMATION": {"DOC_INFO_ID": "VARCHAR", "PAT_ID": "VARCHAR", "PAT_ENC_CSN_ID": "BIGINT", "DOC_DESCR": "VARCHAR",
                        "DOC_RECV_TIME": "TIMESTAMP"},
}
DERIVED: dict[str, dict[str, str]] = {
    "p360_coding_episode": {"episode_id": "BIGINT", "pat_id": "VARCHAR", "name": "VARCHAR", "kind": "VARCHAR",
                            "parent_episode_id": "BIGINT",
                            "start_date": "DATE", "end_date": "DATE", "status": "VARCHAR", "csns": "VARCHAR",
                            "hsp_account_ids": "VARCHAR", "open_findings": "INTEGER", "critical_findings": "INTEGER",
                            "payment_effect": "DOUBLE", "summary": "VARCHAR", "as_of": "TIMESTAMP", "next_visit": "VARCHAR",
                            "next_visit_date": "DATE", "next_visit_csn": "BIGINT"},
    "p360_coding_encounter": {"pat_enc_csn_id": "BIGINT", "pat_id": "VARCHAR", "episode_id": "BIGINT",
                              "hsp_account_id": "BIGINT", "kind": "VARCHAR", "label": "VARCHAR", "seq": "INTEGER",
                              "account_label": "VARCHAR", "setting": "VARCHAR", "status": "VARCHAR"},
    "p360_coding_account": {"hsp_account_id": "BIGINT", "claim_id": "VARCHAR", "pat_id": "VARCHAR", "episode_id": "BIGINT",
                            "account_kind": "VARCHAR", "label": "VARCHAR", "payer_name": "VARCHAR", "payer_kind": "VARCHAR",
                            "drg_billed": "VARCHAR", "drg_billed_title": "VARCHAR", "drg_billed_weight": "DOUBLE",
                            "drg_billed_severity": "VARCHAR", "drg_supported": "VARCHAR", "drg_supported_title": "VARCHAR",
                            "drg_supported_weight": "DOUBLE", "drg_supported_severity": "VARCHAR", "price_billed": "DOUBLE",
                            "price_supported": "DOUBLE", "payment_effect": "DOUBLE", "payment_note": "VARCHAR",
                            "drg_provisional": "BOOLEAN", "drg_note": "VARCHAR", "what_if": "VARCHAR", "recovery": "DOUBLE",
                            "recovery_note": "VARCHAR", "scope": "VARCHAR", "scope_note": "VARCHAR", "scope_rule_id": "VARCHAR",
                            "scope_rule_title": "VARCHAR"},
    "p360_coding_code": {"pat_id": "VARCHAR", "episode_id": "BIGINT", "pat_enc_csn_id": "BIGINT", "hsp_account_id": "BIGINT",
                         "claim_id": "VARCHAR", "record": "VARCHAR", "family": "VARCHAR", "code": "VARCHAR", "label": "VARCHAR",
                         "role": "VARCHAR", "line": "INTEGER", "poa": "VARCHAR", "poa_supported": "VARCHAR",
                         "cc_mcc": "VARCHAR", "hcc": "VARCHAR", "assigned": "BOOLEAN", "supported": "BOOLEAN",
                         "finding_id": "VARCHAR", "drg_role": "VARCHAR", "drg_role_note": "VARCHAR", "service_date": "DATE",
                         "modifiers": "VARCHAR", "units": "INTEGER", "tx_id": "VARCHAR", "dx_pointers": "VARCHAR",
                         "line_status": "VARCHAR", "line_note": "VARCHAR", "code_row_id": "VARCHAR", "on_claim": "BOOLEAN",
                         "claim_ref": "VARCHAR", "support_summary": "VARCHAR", "support_found_by": "VARCHAR",
                         "can_add": "BOOLEAN", "can_add_reason": "VARCHAR", "change_kind": "VARCHAR", "kind": "VARCHAR",
                         "source_ref": "VARCHAR", "finding_ids": "VARCHAR", "blocked_by": "VARCHAR", "claim_ids": "VARCHAR",
                         "seq_supported": "INTEGER", "anesthesia_minutes": "INTEGER", "place_of_service": "VARCHAR",
                         "revenue_code": "VARCHAR", "dx_row_ids": "VARCHAR", "service_row_ids": "VARCHAR"},
    # What each code line rests on: finding citations' columns, keyed by the line (code_row_id)
    "p360_coding_code_citation": {"code_row_id": "VARCHAR", "seq": "INTEGER", "kind": "VARCHAR", "label": "VARCHAR",
                                  "quote": "VARCHAR", "value": "VARCHAR", "detail": "VARCHAR", "note_id": "VARCHAR",
                                  "span_start": "INTEGER", "span_end": "INTEGER", "transcript_id": "VARCHAR", "turn": "INTEGER",
                                  "result_id": "VARCHAR", "result_time": "TIMESTAMP", "rule_id": "VARCHAR",
                                  "rule_version": "VARCHAR", "rule_title": "VARCHAR", "url": "VARCHAR", "library_url": "VARCHAR"},
    # Each claim's history: submission, the clearinghouse's 999, the payer's 277CA and 835
    "p360_coding_claim_event": {"claim_id": "VARCHAR", "seq": "INTEGER", "ts": "TIMESTAMP", "source": "VARCHAR", "status": "VARCHAR",
                                "code": "VARCHAR", "message": "VARCHAR"},
    "p360_coding_finding": {"finding_id": "VARCHAR", "pat_id": "VARCHAR", "episode_id": "BIGINT", "pat_enc_csn_id": "BIGINT",
                            "hsp_account_id": "BIGINT", "claim_id": "VARCHAR", "record": "VARCHAR", "kind": "VARCHAR",
                            "kind_label": "VARCHAR", "code_coded": "VARCHAR", "code_coded_name": "VARCHAR",
                            "code_supported": "VARCHAR", "code_supported_name": "VARCHAR", "poa_coded": "VARCHAR",
                            "poa_supported": "VARCHAR", "critical": "BOOLEAN", "critical_reasons": "VARCHAR",
                            "critical_reasons_text": "VARCHAR", "payment_effect": "DOUBLE", "at_risk": "DOUBLE",
                            "payment_note": "VARCHAR", "from_drg": "VARCHAR", "to_drg": "VARCHAR", "quality_effect": "VARCHAR",
                            "deadline": "DATE", "summary": "VARCHAR", "why": "VARCHAR", "status": "VARCHAR",
                            "status_label": "VARCHAR", "is_open": "BOOLEAN", "confidence": "VARCHAR", "epic_action": "VARCHAR",
                            "action_ids": "VARCHAR", "found_by": "VARCHAR", "account_label": "VARCHAR", "p360_url": "VARCHAR",
                            "ccc_url": "VARCHAR", "urgency": "VARCHAR", "value_coded": "VARCHAR", "value_supported": "VARCHAR",
                            "review_json": "VARCHAR", "urgency_label": "VARCHAR", "is_inpatient": "BOOLEAN", "recovery": "DOUBLE",
                            "recovery_note": "VARCHAR", "topic": "VARCHAR", "change_kind": "VARCHAR", "note_says": "VARCHAR",
                            "notes_searched": "VARCHAR"},
    "p360_coding_citation": {"finding_id": "VARCHAR", "seq": "INTEGER", "kind": "VARCHAR", "label": "VARCHAR", "quote": "VARCHAR",
                             "value": "VARCHAR", "detail": "VARCHAR", "note_id": "VARCHAR", "span_start": "INTEGER",
                             "span_end": "INTEGER", "transcript_id": "VARCHAR", "turn": "INTEGER", "result_id": "VARCHAR",
                             "result_time": "TIMESTAMP", "rule_id": "VARCHAR", "rule_version": "VARCHAR",
                             "rule_title": "VARCHAR", "url": "VARCHAR", "library_url": "VARCHAR"},
    "p360_coding_action": {"action_id": "VARCHAR", "finding_id": "VARCHAR", "finding_ids": "VARCHAR", "pat_id": "VARCHAR",
                           "episode_id": "BIGINT", "pat_enc_csn_id": "BIGINT", "hsp_account_id": "BIGINT", "claim_id": "VARCHAR",
                           "kind": "VARCHAR", "epic_action": "VARCHAR", "epic_target": "VARCHAR", "title": "VARCHAR",
                           "summary": "VARCHAR", "status": "VARCHAR", "status_label": "VARCHAR", "who_acts": "VARCHAR",
                           "approver_role": "VARCHAR", "tier": "VARCHAR", "dollars": "DOUBLE", "due_date": "DATE",
                           "drafted_ts": "TIMESTAMP", "submitted_ts": "TIMESTAMP", "updated_ts": "TIMESTAMP",
                           "p360_url": "VARCHAR", "ccc_url": "VARCHAR", "query_json": "VARCHAR", "simulated": "BOOLEAN",
                           "due_label": "VARCHAR", "due_days_left": "INTEGER", "epic_step": "VARCHAR", "next_step": "VARCHAR",
                           "depends_on": "VARCHAR", "second_review": "VARCHAR"},
}
# The ambient transcripts' turns, in the documents silo (one row per turn).
TRANSCRIPT_COLUMNS = {"DocumentId": "VARCHAR", "TranscriptId": "VARCHAR", "PAT_ID": "VARCHAR", "PAT_ENC_CSN_ID": "BIGINT",
                      "Turn": "INTEGER", "TurnTime": "VARCHAR", "Speaker": "VARCHAR", "Role": "VARCHAR", "Text": "VARCHAR"}
NOTE_LINE = 4000  # characters per HNO_NOTE_TEXT line, under the SQL endpoint's varchar(8000)


class Paths:
    """Where the loader reads and writes (a test points it at its own folders)."""

    def __init__(self, export: Path = EXPORT, gen: Path = GEN_DIR):
        self.export = export
        self.p360 = gen / "p360"
        self.clarity = self.p360 / "bronze" / "clarity"
        self.documents = self.p360 / "bronze" / "documents"
        self.doc_files = gen / "documents"
        self.ledger = self.p360 / "local" / "coding_rows.json"
        self.demo_file = ROOT / "apps" / "patient360" / "demo_patients.json"


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def lit(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def read_export(paths: Paths) -> tuple[dict, dict[str, Path]]:
    manifest_file = paths.export / "manifest.json"
    if not manifest_file.exists():
        raise SystemExit(f"No export in {paths.export}. Run the coding command center's export first "
                         "(apps/coding/build/export_p360.py).")
    manifest = json.loads(manifest_file.read_text())
    files = {f.stem: f for f in sorted(paths.export.glob("*.parquet"))}
    return manifest, files


def split_note_text(notes: pd.DataFrame) -> pd.DataFrame:
    """Each note's text in LINEs of at most NOTE_LINE characters, cut after a newline where it can; joined in LINE
    order they are the original text exactly."""
    rows = []
    for note_id, g in notes.sort_values(["NOTE_ID", "LINE"]).groupby("NOTE_ID", sort=False):
        text = "".join("" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v) for v in g.NOTE_TEXT)
        parts, current = [], ""
        for line in text.splitlines(keepends=True):
            while len(line) > NOTE_LINE:
                if current:
                    parts.append(current)
                    current = ""
                parts.append(line[:NOTE_LINE])
                line = line[NOTE_LINE:]
            if len(current) + len(line) > NOTE_LINE:
                parts.append(current)
                current = ""
            current += line
        if current or not parts:
            parts.append(current)
        rows += [{"NOTE_ID": note_id, "LINE": i + 1, "NOTE_TEXT": p} for i, p in enumerate(parts)]
    return pd.DataFrame(rows, columns=["NOTE_ID", "LINE", "NOTE_TEXT"])


def with_required(con: duckdb.DuckDBPyConnection, view: str, required: dict[str, str]) -> str:
    """A SELECT over `view` with every required column in its type (typed nulls where the export leaves one out)."""
    have = {r[0]: r[1] for r in con.execute(f"DESCRIBE {view}").fetchall()}
    replace = [f"{cast(c, have[c], t)} AS {q(c)}" for c, t in required.items() if c in have and have[c] != t]
    extra = [f"CAST(NULL AS {t}) AS {q(c)}" for c, t in required.items() if c not in have]
    star = f"* REPLACE ({', '.join(replace)})" if replace else "*"
    return f"SELECT {star}{''.join(', ' + e for e in extra)} FROM {view}"


def cast(column: str, have: str, want: str, prefix: str = "") -> str:
    """`column` (of type `have`) as `want`; nested values (lists, structs) become JSON text."""
    if want == "VARCHAR" and ("[" in have or have.startswith(("STRUCT", "MAP"))):
        return f"CAST(to_json({prefix}{q(column)}) AS VARCHAR)"
    return f"CAST({prefix}{q(column)} AS {want})"


def mine(columns: set[str], keys: list[str], key_table: str | None) -> str:
    """The condition for rows an earlier run (or this export) wrote: a demo encounter, a new patient, or a key that
    the ledger or the export holds."""
    parts = [f"(TRY_CAST(o.{q(c)} AS BIGINT) BETWEEN {CSN_FIRST} AND {CSN_LAST})" for c in CSN_COLUMNS if c in columns]
    parts += [f"(CAST(o.{q(c)} AS VARCHAR) IN ({', '.join(repr(p) for p in NEW_PATIENTS)}))" for c in PATIENT_COLUMNS if c in columns]
    if key_table and keys:
        on = " AND ".join(f"k.{q(k)} = CAST(o.{q(k)} AS VARCHAR)" for k in keys)
        parts.append(f"EXISTS (SELECT 1 FROM {key_table} k WHERE {on})")
    return " OR ".join(parts) or "FALSE"


def columns_of(con: duckdb.DuckDBPyConnection, path: Path) -> dict[str, str]:
    return {r[0]: r[1] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({lit(path)})").fetchall()}


def rewrite(con: duckdb.DuckDBPyConnection, target: Path, select: str) -> None:
    tmp = target.with_suffix(".tmp.parquet")
    con.execute(f"COPY ({select}) TO {lit(tmp)} (FORMAT parquet, COMPRESSION zstd)")
    os.replace(tmp, target)


def key_table(con: duckdb.DuckDBPyConnection, name: str, keys: list[str], rows: list | None = None, select: str | None = None) -> None:
    """A temp table of key tuples as text: from `rows` (the ledger) and, or, a SELECT."""
    parts = [f"SELECT {', '.join(f'CAST({q(k)} AS VARCHAR) AS {q(k)}' for k in keys)} FROM ({select})"] if select else []
    if rows:
        parts.append(f"SELECT {', '.join(f'CAST(v[{i + 1}] AS VARCHAR) AS {q(k)}' for i, k in enumerate(keys))} "
                     "FROM (SELECT UNNEST(?) AS v)")
    sql = " UNION ".join(parts) or f"SELECT {', '.join(f'CAST(NULL AS VARCHAR) AS {q(k)}' for k in keys)} WHERE FALSE"
    con.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS {sql}", [[[str(x) for x in r] for r in rows]] if rows else None)


def in_keys(table: str, keys: list[str], alias: str) -> str:
    return f"EXISTS (SELECT 1 FROM {table} k WHERE {' AND '.join(f'k.{q(k)} = CAST({alias}.{q(k)} AS VARCHAR)' for k in keys)})"


def merge_base(con: duckdb.DuckDBPyConnection, paths: Paths, name: str, keys: list[str], ledger: dict,
               select_new: str | None) -> list:
    """One of 24's tables with the export's rows: first the table as 24 left it (the rows the last run added removed,
    and the rows it replaced put back), then the export's rows in, replacing any with the same key. The rows they
    replace are kept in local/coding_originals, so a later export that no longer carries them brings them back.
    Returns the keys this run added."""
    target = paths.clarity / f"{name}.parquet"
    originals = paths.p360 / "local" / "coding_originals" / f"{name}.parquet"
    old = columns_of(con, target)
    key_table(con, "gone", keys, (ledger.get("keys", {}).get(name) or []) + (
        [list(r) for r in con.execute(f"SELECT {', '.join(f'CAST({q(k)} AS VARCHAR)' for k in keys)} "
                                      f"FROM read_parquet({lit(originals)})").fetchall()] if originals.exists() else []))
    restore = f" UNION ALL BY NAME SELECT * FROM read_parquet({lit(originals)})" if originals.exists() else ""
    con.execute(f"CREATE OR REPLACE TEMP TABLE pristine AS SELECT * FROM read_parquet({lit(target)}) o "
                f"WHERE NOT ({mine(set(old), keys, 'gone')}){restore}")
    if select_new is None:
        if originals.exists():
            originals.unlink()
        rewrite(con, target, "SELECT * FROM pristine")
        return []
    key_table(con, "exported", keys, select=select_new)
    replaced = con.execute(f"SELECT COUNT(*) FROM pristine p WHERE {in_keys('exported', keys, 'p')}").fetchone()[0]
    if replaced:
        originals.parent.mkdir(parents=True, exist_ok=True)
        rewrite(con, originals, f"SELECT * FROM pristine p WHERE {in_keys('exported', keys, 'p')}")
    elif originals.exists():
        originals.unlink()
    added = [list(r) for r in con.execute(
        f"SELECT * FROM exported e WHERE NOT EXISTS (SELECT 1 FROM pristine p WHERE "
        f"{' AND '.join(f'CAST(p.{q(k)} AS VARCHAR) = e.{q(k)}' for k in keys)})").fetchall()]
    rewrite(con, target, f"SELECT * FROM pristine p WHERE NOT {in_keys('exported', keys, 'p')} UNION ALL BY NAME {select_new}")
    return added


def write_clarity(con: duckdb.DuckDBPyConnection, paths: Paths, files: dict[str, Path], ledger: dict, base: set[str]) -> dict:
    """Adds the export's rows to the Clarity tables 24 copied (`base`) and writes the coding demo's own tables whole."""
    written: dict = {"keys": {}, "tables": []}
    exported = {name: f for name, f in files.items() if name.isupper()}
    paths.clarity.mkdir(parents=True, exist_ok=True)
    for name in ledger.get("tables", []):  # a table an earlier export had and this one doesn't
        if name not in exported and name not in base and (paths.clarity / f"{name}.parquet").exists():
            (paths.clarity / f"{name}.parquet").unlink()
    for name, src in sorted(exported.items()):
        target = paths.clarity / f"{name}.parquet"
        con.execute(f"CREATE OR REPLACE TEMP VIEW new_rows AS SELECT * FROM read_parquet({lit(src)})")
        if name == "HNO_NOTE_TEXT":
            con.register("split_notes", split_note_text(con.execute("SELECT * FROM new_rows").df()))
            con.execute("CREATE OR REPLACE TEMP VIEW new_rows AS SELECT * FROM split_notes")
        cols = columns_of(con, src)
        if name == "EPISODE" and "PAT_LINK_ID" not in cols and "PAT_ID" in cols:  # Clarity's name for the patient
            con.execute(f"CREATE OR REPLACE TEMP VIEW new_rows AS SELECT * EXCLUDE (PAT_ID), PAT_ID AS PAT_LINK_ID "
                        f"FROM read_parquet({lit(src)})")
        if name not in base:
            rewrite(con, target, with_required(con, "new_rows", REQUIRED.get(name, {})))
            written["tables"].append(name)
            continue
        if not target.exists():
            raise SystemExit(f"{target} is missing: run scripts/24_patient360_data.py first")
        old = columns_of(con, target)
        new = {r[0]: r[1] for r in con.execute("DESCRIBE new_rows").fetchall()}
        # The export's rows in the Bronze copy's types; a wider integer (a CSN past int32) widens the column instead.
        select_new = "SELECT " + ", ".join(
            q(c) if c not in old or old[c] == t or (old[c] == "INTEGER" and t == "BIGINT") else f"CAST({q(c)} AS {old[c]}) AS {q(c)}"
            for c, t in new.items()) + " FROM new_rows"
        written["keys"][name] = merge_base(con, paths, name, KEYS.get(name) or [next(iter(old))], ledger, select_new)
    # 24's tables this export doesn't carry: back as 24 left them (an earlier export's rows out, replaced rows back).
    for target in sorted(paths.clarity.glob("*.parquet")):
        name = target.stem
        if name in exported or name not in base:
            continue
        merge_base(con, paths, name, KEYS.get(name) or [next(iter(columns_of(con, target)))], ledger, None)
    # Every table the record reads exists, empty if the export has none of it.
    for name, required in REQUIRED.items():
        target = paths.clarity / f"{name}.parquet"
        if not target.exists():
            rewrite(con, target, f"SELECT {', '.join(f'CAST(NULL AS {t}) AS {q(c)}' for c, t in required.items())} WHERE FALSE")
            written["tables"].append(name)
    return written


def clarity_view(con: duckdb.DuckDBPyConnection, paths: Paths) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS clarity")
    for f in sorted(paths.clarity.glob("*.parquet")):
        con.execute(f"CREATE OR REPLACE VIEW clarity.{q(f.stem)} AS SELECT * FROM read_parquet({lit(f)})")


def write_documents(con: duckdb.DuckDBPyConnection, paths: Paths, files: dict[str, Path], ledger: dict) -> dict:
    """The notes (HNO_INFO and HNO_NOTE_TEXT) and the ambient transcripts (DOC_INFORMATION and p360_ambient_transcript)
    as documents in Bronze_ClinicalDocuments, with their text files, and the transcripts' turns."""
    out = paths.doc_files / "coding"
    out.mkdir(parents=True, exist_ok=True)
    for doc_id in ledger.get("documents", []):
        if Path(doc_id).name == doc_id:
            (out / f"{doc_id}.txt").unlink(missing_ok=True)
    clarity_view(con, paths)
    have = {f.stem for f in paths.clarity.glob("*.parquet")}
    docs: list[dict] = []

    def place(csn) -> tuple[str | None, str | None]:
        if csn is None or pd.isna(csn):
            return None, None
        r = con.execute("""SELECT d.DEPARTMENT_NAME, d.REV_LOC_NAME FROM clarity.PAT_ENC e
                           LEFT JOIN clarity.CLARITY_DEP d ON d.DEPARTMENT_ID = e.DEPARTMENT_ID
                           WHERE e.PAT_ENC_CSN_ID = ?""", [int(csn)]).fetchone()
        return (r[0], r[1]) if r else (None, None)

    mrns = dict(con.execute("SELECT PAT_ID, PAT_MRN_ID FROM clarity.PATIENT").fetchall())

    def add(doc_id: str, kind: str, title: str, pat_id: str, csn, service, signed, author: str | None, text: str):
        rel = f"coding/{doc_id}.txt"
        (paths.doc_files / rel).write_text(text, encoding="utf-8")
        dept, campus = place(csn)
        docs.append({"DocumentId": doc_id, "DocumentType": kind, "Title": title, "Format": "Text", "IsScanned": False,
                     "PAT_ID": pat_id, "Mrn": mrns.get(pat_id), "PAT_ENC_CSN_ID": None if csn is None or pd.isna(csn) else int(csn),
                     "ORDER_PROC_ID": None, "AccessionNumber": None, "StudyInstanceUID": None,
                     "ServiceDateTime": pd.Timestamp(service) if service is not None and not pd.isna(service) else None,
                     "DocumentDateTime": pd.Timestamp(signed) if signed is not None and not pd.isna(signed) else None,
                     "AuthorName": author, "Department": dept, "Campus": campus, "OneLakePath": f"Files/{rel}",
                     "GroundTruthTextPath": None, "SizeBytes": len(text.encode("utf-8")), "Words": len(text.split())})

    if {"HNO_INFO", "HNO_NOTE_TEXT"} <= have:
        notes = con.execute(f"""
            SELECT CAST(n.NOTE_ID AS VARCHAR) AS note_id, n.PAT_ID, n.PAT_ENC_CSN_ID, n.NOTE_TYPE, n.NOTE_TITLE,
                   n.DATE_OF_SERVIC_DTTM, n.SIGNED_DTTM, s.PROV_NAME,
                   (SELECT string_agg(t.NOTE_TEXT, '' ORDER BY t.LINE) FROM clarity.HNO_NOTE_TEXT t
                     WHERE CAST(t.NOTE_ID AS VARCHAR) = CAST(n.NOTE_ID AS VARCHAR)) AS text
            FROM ({with_required(con, 'clarity.HNO_INFO', REQUIRED['HNO_INFO'])}) n
            LEFT JOIN clarity.CLARITY_SER s ON CAST(s.PROV_ID AS VARCHAR) = CAST(n.CURRENT_AUTHOR_ID AS VARCHAR)
            ORDER BY n.DATE_OF_SERVIC_DTTM""").df()
        for n in notes.itertuples():
            kind = str(n.NOTE_TYPE or "Note").rstrip("s") if str(n.NOTE_TYPE or "").endswith("Notes") else str(n.NOTE_TYPE or "Note")
            add(f"NOTE-{n.note_id}", kind, str(n.NOTE_TITLE or kind), n.PAT_ID, n.PAT_ENC_CSN_ID, n.DATE_OF_SERVIC_DTTM,
                n.SIGNED_DTTM if pd.notna(n.SIGNED_DTTM) else n.DATE_OF_SERVIC_DTTM, n.PROV_NAME, n.text or "")
    turns = pd.DataFrame(columns=list(TRANSCRIPT_COLUMNS))
    if "p360_ambient_transcript" in files:
        con.execute(f"CREATE OR REPLACE TEMP VIEW amb AS SELECT * FROM read_parquet({lit(files['p360_ambient_transcript'])})")
        t = con.execute("SELECT * FROM amb ORDER BY doc_id, turn").df()
        info = (con.execute(f"SELECT * FROM ({with_required(con, 'clarity.DOC_INFORMATION', REQUIRED['DOC_INFORMATION'])})").df()
                if "DOC_INFORMATION" in have else pd.DataFrame(columns=list(REQUIRED["DOC_INFORMATION"])))
        info = info.assign(DOC_INFO_ID=info.DOC_INFO_ID.astype(str)).set_index("DOC_INFO_ID")
        rows = []
        for doc_id, g in t.groupby(t.doc_id.astype(str), sort=False):
            d = info.loc[doc_id] if doc_id in info.index else None
            own = g.title.dropna() if "title" in g else pd.Series(dtype=str)
            title = (str(d.DOC_DESCR) if d is not None and pd.notna(d.DOC_DESCR)
                     else str(own.iloc[0]) if len(own) else "Ambient recording")
            start = pd.Timestamp(g.turn_time.min()) if g.turn_time.notna().any() else None
            names = list(dict.fromkeys(f"{s} ({r})" for s, r in zip(g.speaker, g.role)))
            lines = [f"AMBIENT RECORDING TRANSCRIPT (Simulated)", title,
                     f"Recorded {start:%d %b %Y %H:%M}" if start is not None else "", f"Speakers: {'; '.join(names)}", ""]
            for x in g.itertuples():
                when = f"[{pd.Timestamp(x.turn_time):%H:%M:%S}] " if pd.notna(x.turn_time) else ""
                lines.append(f"{when}{x.speaker} ({x.role}): {x.text}")
            csn = g.pat_enc_csn_id.iloc[0]
            add(f"AMB-{doc_id}", "Ambient Transcript", title, g.pat_id.iloc[0], csn, start,
                pd.Timestamp(g.turn_time.max()) if g.turn_time.notna().any() else start, None, "\n".join(lines) + "\n")
            for x in g.itertuples():
                rows.append({"DocumentId": f"AMB-{doc_id}", "TranscriptId": doc_id, "PAT_ID": x.pat_id,
                             "PAT_ENC_CSN_ID": None if pd.isna(x.pat_enc_csn_id) else int(x.pat_enc_csn_id),
                             "Turn": int(x.turn), "TurnTime": None if pd.isna(x.turn_time) else pd.Timestamp(x.turn_time).isoformat(),
                             "Speaker": x.speaker, "Role": x.role, "Text": x.text})
        turns = pd.DataFrame(rows, columns=list(TRANSCRIPT_COLUMNS))
    paths.documents.mkdir(parents=True, exist_ok=True)
    con.register("turns_df", turns)
    con.execute(f"COPY (SELECT {', '.join(f'CAST({q(c)} AS {t}) AS {q(c)}' for c, t in TRANSCRIPT_COLUMNS.items())} "
                f"FROM turns_df) TO {lit(paths.documents / 'ambient_transcript.parquet')} (FORMAT parquet)")

    index = paths.documents / "document_index.parquet"
    if not index.exists():
        raise SystemExit(f"{index} is missing: run scripts/24_patient360_data.py first")
    old = pd.read_parquet(index)
    new = pd.DataFrame(docs, columns=old.columns)
    gone = set(ledger.get("documents", [])) | set(new.DocumentId)
    csn = pd.to_numeric(old.PAT_ENC_CSN_ID, errors="coerce")
    keep = ~old.DocumentId.isin(gone) & ~csn.between(CSN_FIRST, CSN_LAST) & ~old.PAT_ID.isin(NEW_PATIENTS)
    merged = pd.concat([old[keep], new], ignore_index=True)
    for c in old.columns:  # the index's own types (nullable integers, timestamps, booleans)
        try:
            merged[c] = merged[c].astype(old[c].dtype)
        except (TypeError, ValueError):
            pass
    merged.to_parquet(index, index=False)
    return {"documents": sorted(new.get("DocumentId", pd.Series(dtype=str)).tolist())}


def write_derived(con: duckdb.DuckDBPyConnection, paths: Paths, files: dict[str, Path], as_of: str | None) -> dict[str, int]:
    """The command center's own tables, next to p360_demo, each with every column record.ts reads in one type (an
    export may write a CSN as text, or found_by as a struct); the episodes carry the engine's run time."""
    counts = {}
    for name, cols in DERIVED.items():
        target = paths.p360 / f"{name}.parquet"
        if name in files:
            con.execute(f"CREATE OR REPLACE TEMP VIEW d AS SELECT * FROM read_parquet({lit(files[name])})")
        else:
            con.execute(f"CREATE OR REPLACE TEMP VIEW d AS SELECT {', '.join(f'CAST(NULL AS {t}) AS {q(c)}' for c, t in cols.items())} WHERE FALSE")
        have = {r[0]: r[1] for r in con.execute("DESCRIBE d").fetchall()}
        select = []
        for c, t in cols.items():
            value = cast(c, have[c], t, "d.") if c in have else f"CAST(NULL AS {t})"
            if c == "as_of" and as_of:
                value = f"COALESCE({value}, CAST({lit(as_of)} AS TIMESTAMP))"
            select.append(f"{value} AS {q(c)}")
        select += [f"d.{q(c)}" for c in have if c not in cols]
        rewrite(con, target, f"SELECT {', '.join(select)} FROM d")
        counts[name] = con.execute(f"SELECT COUNT(*) FROM read_parquet({lit(target)})").fetchone()[0]
    return counts


def load_index_module():
    spec = importlib.util.spec_from_file_location("p360_data", SCRIPTS / "24_patient360_data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def demo_list(paths: Paths, patient_ids: set[str]) -> pd.DataFrame:
    """24's demo patients (demo_patients.json), with the five coding patients first, each with its coding story."""
    demo = json.loads(paths.demo_file.read_text()) if paths.demo_file.exists() else {"patients": []}
    base = demo["patients"] + [r for r in demo.get("research", []) if r["patient_id"] in patient_ids]
    findings = pd.read_parquet(paths.p360 / "p360_coding_finding.parquet")
    first = []
    for pid in CODING_PATIENTS:
        if pid not in patient_ids:
            continue
        title, why = STORIES[pid]
        f = findings[findings.pat_id == pid]
        open_ = f[f.is_open.fillna(False).astype(bool)]
        crit = int(open_.critical.fillna(False).astype(bool).sum())
        n = len(open_)
        counts = (f"{n} open code {'mismatch' if n == 1 else 'mismatches'}, {crit} critical." if n
                  else "No open code mismatches.")
        first.append({"patient_id": pid, "title": title, "why": f"{why} {counts}"})
    rest = [d for d in base if d["patient_id"] in patient_ids and d["patient_id"] not in CODING_PATIENTS]
    rows = first + rest
    return pd.DataFrame([{"demo_order": i + 1, **{k: d[k] for k in ("patient_id", "title", "why")}} for i, d in enumerate(rows)],
                        columns=["demo_order", "patient_id", "title", "why"])


def write_index(paths: Paths) -> tuple[int, int]:
    """The coding patients' rows of p360_patient, rebuilt with 24's index query over the updated Bronze copy, and the
    demo order, titles and whys of every patient from the new demo list."""
    m = load_index_module()
    con = duckdb.connect()
    for folder in ("clarity", "pacs", "documents"):
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {folder}")
        for f in sorted((paths.p360 / "bronze" / folder).glob("*.parquet")):
            con.execute(f"CREATE OR REPLACE VIEW {folder}.{q(f.stem)} AS SELECT * FROM read_parquet({lit(f)})")
    index_file = paths.p360 / "p360_patient.parquet"
    old = pd.read_parquet(index_file)
    fresh = con.execute(m.INDEX_SQL.format(crosswalk=GEN_DIR / "crosswalk")).df()
    fresh = fresh[fresh.patient_id.isin(CODING_PATIENTS)].reset_index(drop=True)
    genomes = m.genome_links()
    fresh["has_genome"] = fresh.patient_id.isin(genomes.patient_id).astype(int)
    fresh = m.list_columns(con, fresh, genomes)
    df = pd.concat([old[~old.patient_id.isin(CODING_PATIENTS)], fresh], ignore_index=True)
    demo = demo_list(paths, set(df.patient_id))
    df["demo_order"] = df.patient_id.map(dict(zip(demo.patient_id, demo.demo_order))).astype("Int64")
    df["demo_title"] = df.patient_id.map(dict(zip(demo.patient_id, demo.title)))
    df["demo_why"] = df.patient_id.map(dict(zip(demo.patient_id, demo.why)))
    df = df[old.columns.tolist() + [c for c in df.columns if c not in old.columns]]
    for c in old.columns:
        if str(old[c].dtype) != str(df[c].dtype):
            try:
                df[c] = df[c].astype(old[c].dtype)
            except (TypeError, ValueError):
                pass
    df.sort_values("patient_id").reset_index(drop=True).to_parquet(index_file, index=False)
    demo.to_parquet(paths.p360 / "p360_demo.parquet", index=False)
    return len(fresh), len(demo)


# What the record looks up for the coding rows: (label, the rows' ids, the table and column they must be found in).
LOOKUPS = [
    ("encounter diagnoses", "SELECT DX_ID AS id FROM clarity.PAT_ENC_DX WHERE {csn}", "CLARITY_EDG", "DX_ID"),
    ("account diagnoses", "SELECT DX_ID AS id FROM clarity.HSP_ACCT_DX_LIST", "CLARITY_EDG", "DX_ID"),
    ("charge diagnoses", "SELECT UNNEST([PRIMARY_DX_ID, DX_TWO_ID, DX_THREE_ID, DX_FOUR_ID, DX_FIVE_ID, DX_SIX_ID]) AS id "
                         "FROM clarity.ARPB_TRANSACTIONS", "CLARITY_EDG", "DX_ID"),
    ("account procedures", "SELECT FINAL_ICD_PX_ID AS id FROM clarity.HSP_ACCT_PX_LIST", "CL_ICD_PX", "ICD_PX_ID"),
    ("result components", "SELECT COMPONENT_ID AS id FROM clarity.ORDER_RESULTS WHERE {csn}", "CLARITY_COMPONENT", "COMPONENT_ID"),
    ("flowsheet rows", "SELECT m.FLO_MEAS_ID AS id FROM clarity.IP_FLWSHT_MEAS m JOIN clarity.IP_FLWSHT_REC r USING (FSD_ID) "
                       "JOIN clarity.PAT_ENC e ON e.INPATIENT_DATA_ID = r.INPATIENT_DATA_ID WHERE {csn_e}", "IP_FLO_GP_DATA", "FLO_MEAS_ID"),
    ("medicines", "SELECT MEDICATION_ID AS id FROM clarity.ORDER_MED WHERE {csn}", "CLARITY_MEDICATION", "MEDICATION_ID"),
    ("visit providers", "SELECT VISIT_PROV_ID AS id FROM clarity.PAT_ENC WHERE {csn}", "CLARITY_SER", "PROV_ID"),
    ("departments", "SELECT DEPARTMENT_ID AS id FROM clarity.PAT_ENC WHERE {csn}", "CLARITY_DEP", "DEPARTMENT_ID"),
    ("note authors", "SELECT CURRENT_AUTHOR_ID AS id FROM clarity.HNO_INFO", "CLARITY_SER", "PROV_ID"),
    ("payers", "SELECT PRIMARY_PAYOR_ID AS id FROM clarity.HSP_ACCOUNT", "CLARITY_EPM", "PAYOR_ID"),
    ("final DRGs", "SELECT FINAL_DRG_ID AS id FROM clarity.HSP_ACCOUNT", "CLARITY_DRG", "DRG_ID"),
]
# Citation kinds that rest on a coding rule (they carry its registry id), and kinds from the signed record.
RULE_KINDS = "'guideline', 'payer_policy', 'cms_rule', 'vital_records', 'quality_measure', 'code_set', 'cc_mcc', 'ncci'"
RECORD_KINDS = "'note', 'lab', 'vital', 'med', 'order'"
# Where each citation's evidence is: (kind, the condition that finds it).
CITED = {
    "lab": "EXISTS (SELECT 1 FROM clarity.ORDER_RESULTS r WHERE CAST(r.ORDER_PROC_ID AS VARCHAR) || '-' || CAST(r.LINE AS VARCHAR) = c.result_id)",
    "vital": "EXISTS (SELECT 1 FROM clarity.IP_FLWSHT_MEAS m WHERE CAST(m.FSD_ID AS VARCHAR) || '-' || CAST(m.LINE AS VARCHAR) = c.result_id)",
    "med": "EXISTS (SELECT 1 FROM clarity.MAR_ADMIN_INFO a WHERE CAST(a.ORDER_MED_ID AS VARCHAR) || '-' || CAST(a.LINE AS VARCHAR) = c.result_id)"
           " OR EXISTS (SELECT 1 FROM clarity.ORDER_MED o WHERE CAST(o.ORDER_MED_ID AS VARCHAR) = c.result_id)",
    "order": "EXISTS (SELECT 1 FROM clarity.ORDER_PROC o WHERE CAST(o.ORDER_PROC_ID AS VARCHAR) = c.result_id)",
    "transcript": "EXISTS (SELECT 1 FROM docs.ambient_transcript t WHERE t.TranscriptId = c.transcript_id AND t.Turn = c.turn)",
    "note": "c.quote IS NOT NULL AND substr(n.text, c.span_start + 1, c.span_end - c.span_start) = c.quote",
}


def check(paths: Paths) -> list[str]:
    """What the record can't resolve for the coding rows: ids without their master row, and citations whose evidence
    isn't there (a result, a transcript turn, a note quote at its span). Printed, never fatal."""
    con = duckdb.connect()
    clarity_view(con, paths)
    con.execute("CREATE SCHEMA IF NOT EXISTS docs")
    con.execute(f"CREATE VIEW docs.ambient_transcript AS SELECT * FROM read_parquet({lit(paths.documents / 'ambient_transcript.parquet')})")
    csn = f"PAT_ENC_CSN_ID BETWEEN {CSN_FIRST} AND {CSN_LAST}"
    problems = []
    for label, ids, table, column in LOOKUPS:
        sql = (f"SELECT DISTINCT CAST(id AS VARCHAR) FROM ({ids.format(csn=csn, csn_e='e.' + csn)}) "
               f"WHERE id IS NOT NULL AND CAST(id AS VARCHAR) NOT IN (SELECT CAST({q(column)} AS VARCHAR) FROM clarity.{q(table)})")
        try:
            missing = [r[0] for r in con.execute(sql).fetchall()]
        except duckdb.Error:  # a Bronze copy without that table or column (a test's)
            continue
        if missing:
            problems.append(f"{label}: {len(missing)} ids not in {table} ({', '.join(missing[:5])})")
    con.execute("""CREATE TEMP TABLE notes AS SELECT CAST(NOTE_ID AS VARCHAR) AS note_id, string_agg(NOTE_TEXT, '' ORDER BY LINE) AS text
                   FROM clarity.HNO_NOTE_TEXT GROUP BY 1""")
    for what, table, key in (("", "p360_coding_citation", "finding_id"), ("code ", "p360_coding_code_citation", "code_row_id")):
        path = paths.p360 / f"{table}.parquet"
        if not path.exists():
            continue
        con.execute(f"CREATE OR REPLACE VIEW cit AS SELECT * FROM read_parquet({lit(path)})")
        for kind, found in CITED.items():
            try:
                rows = con.execute(f"""SELECT c.{key}, COALESCE(c.result_id, c.note_id, c.transcript_id, c.label)
                                       FROM cit c LEFT JOIN notes n ON n.note_id = c.note_id
                                       WHERE c.kind = '{kind}' AND NOT ({found})""").fetchall()
            except duckdb.Error:
                continue
            if rows:
                problems.append(f"{what}{kind} citations: {len(rows)} don't resolve ({'; '.join(f'{a} {b}' for a, b in rows[:4])})")
        try:
            rules = con.execute(f"SELECT COUNT(*) FROM cit WHERE kind IN ({RULE_KINDS}) AND (rule_id IS NULL OR rule_version IS NULL)").fetchone()[0]
        except duckdb.Error:
            rules = 0
        if rules:
            problems.append(f"{what}rule citations: {rules} without the registry's rule id and version")
    codes = paths.p360 / "p360_coding_code.parquet"
    ccit = paths.p360 / "p360_coding_code_citation.parquet"
    con.execute(f"CREATE OR REPLACE VIEW code AS SELECT * FROM read_parquet({lit(codes)})")
    con.execute(f"CREATE OR REPLACE VIEW ccit AS SELECT * FROM read_parquet({lit(ccit)})")
    try:
        n, ids, dup = con.execute("""SELECT COUNT(*), COUNT(code_row_id), COUNT(code_row_id) - COUNT(DISTINCT code_row_id) FROM code""").fetchone()
        if ids and ids < n:
            problems.append(f"code lines: {n - ids} of {n} without a code_row_id")
        if dup:
            twice = [r[0] for r in con.execute("SELECT code_row_id FROM code GROUP BY 1 HAVING COUNT(*) > 1 AND code_row_id IS NOT NULL").fetchall()]
            problems.append(f"code lines: {dup} code_row_id used twice ({', '.join(twice[:4])})")
        if ids:
            # A service line's diagnoses (dx_row_ids) and a diagnosis's service lines (service_row_ids) are lines too.
            for col in ("dx_row_ids", "service_row_ids"):
                try:
                    bad = [r[0] for r in con.execute(f"""
                        SELECT DISTINCT trim(ref) FROM (SELECT unnest(string_split({col}, ',')) AS ref FROM code WHERE {col} IS NOT NULL)
                        WHERE trim(ref) <> '' AND trim(ref) NOT IN (SELECT code_row_id FROM code WHERE code_row_id IS NOT NULL)""").fetchall()]
                except duckdb.Error:  # an export without the column
                    bad = []
                if bad:
                    problems.append(f"code lines: {len(bad)} {col} that aren't lines ({', '.join(bad[:4])})")
            orphans = con.execute("SELECT COUNT(*) FROM ccit WHERE code_row_id NOT IN (SELECT code_row_id FROM code WHERE code_row_id IS NOT NULL)").fetchone()[0]
            if orphans:
                problems.append(f"code citations: {orphans} for a line that isn't in p360_coding_code")
            bare = [r[0] for r in con.execute(f"""
                SELECT k.code_row_id FROM code k WHERE k.supported AND k.code_row_id IS NOT NULL AND NOT (
                  EXISTS (SELECT 1 FROM ccit c WHERE c.code_row_id = k.code_row_id AND c.kind IN ({RECORD_KINDS}))
                  AND EXISTS (SELECT 1 FROM ccit c WHERE c.code_row_id = k.code_row_id AND c.rule_id IS NOT NULL))""").fetchall()]
            if bare:
                problems.append(f"supported lines: {len(bare)} without a citation from the record and a rule ({', '.join(bare[:4])})")
    except duckdb.Error:
        pass
    return problems


def run(paths: Paths, with_index: bool = True) -> dict:
    t0 = time.time()
    manifest, files = read_export(paths)
    ledger = json.loads(paths.ledger.read_text()) if paths.ledger.exists() else {}
    con = duckdb.connect()
    print(f"Export {paths.export} ({manifest.get('generated_ts') or manifest.get('generated_at') or 'no time'}): "
          f"{len(files)} tables")
    base = set(load_index_module().CLARITY)  # the Clarity tables 24 copies
    written = write_clarity(con, paths, files, ledger, base)
    print(f"  Clarity: {len(written['keys'])} tables extended, {len(written['tables'])} written whole")
    docs = write_documents(con, paths, files, ledger)
    print(f"  documents: {len(docs['documents'])} notes and transcripts")
    as_of = next((manifest[k] for k in ("engine_run", "engine_run_at", "generated_ts", "generated_at") if manifest.get(k)), None)
    counts = write_derived(con, paths, files, str(as_of).replace("Z", "") if as_of else None)
    print("  derived: " + ", ".join(f"{k.removeprefix('p360_coding_')} {v}" for k, v in counts.items()))
    paths.ledger.parent.mkdir(parents=True, exist_ok=True)
    paths.ledger.write_text(json.dumps({"export": str(paths.export), "manifest": {k: manifest.get(k) for k in
                                         ("generated_ts", "engine_run", "case_data_sha256") if k in manifest},
                                        **written, **docs}, indent=1))
    result = {"tables": written, "documents": docs, "derived": counts}
    if with_index:
        n, demo = write_index(paths)
        print(f"  index: {n} coding patients rebuilt; {demo} demo patients, the coding five first")
    problems = check(paths)
    print("Check: every id and citation resolves" if not problems else f"Check: {len(problems)} kinds of problem in the export")
    for p in problems:
        print(f"  {p}")
    result["problems"] = problems
    print(f"Done in {time.time() - t0:.0f} s")
    return result


# --- Fabric (--fabric) ------------------------------------------------------------------------------------------------
# The workspace gets what the local copy holds for the coding demo, so the app's T-SQL path reads what local mode reads:
# Rows are owned as locally: the ledger's keys, the rows the export replaced, encounters 9100000001-9100000099 and
# patients Z1009001 and Z1009002. A table whose owned rows already match is left alone, so a second run writes nothing.

FABRIC_ITEMS = ("Bronze_Clarity", "Bronze_ClinicalDocuments", "Patient360")


def _storage() -> dict:
    from common import storage_token
    return {"bearer_token": storage_token(), "use_fabric_endpoint": "true"}


def _uri(ws: str, item: str, table: str) -> str:
    return f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/{item}/Tables/{table}"


def _open(uri: str):
    from deltalake import DeltaTable
    from deltalake.exceptions import TableNotFoundError
    try:
        return DeltaTable(uri, storage_options=_storage())
    except TableNotFoundError:
        return None


def _fingerprint(table, extra: str = "") -> str:
    """The table's content, whatever its row order (a reload writes the same rows in another order)."""
    import hashlib

    import numpy as np
    h = hashlib.sha256((str(table.schema) + extra).encode())
    h.update(np.sort(pd.util.hash_pandas_object(table.to_pandas(), index=False).to_numpy()).tobytes())
    return h.hexdigest()[:24]


def _canon(df: pd.DataFrame) -> pd.DataFrame:
    """Rows as text in a fixed order, to compare two tables of the same schema."""
    cols = sorted(df.columns)
    out = df[cols].astype(object).where(df[cols].notna(), None)
    out = out.apply(lambda col: col.map(lambda v: None if v is None else str(v)))
    return out.sort_values(cols, na_position="first").reset_index(drop=True)


def _conform(table, schema, name: str, safe: bool = False):
    """`table` in a Delta table's own schema (its types, its column order); `safe` refuses a value the type can't hold."""
    import pyarrow as pa
    extra = sorted(set(table.column_names) - set(schema.names))
    if extra:
        raise SystemExit(f"{name}: the Fabric table has no {', '.join(extra)}")
    cols = [table.column(f.name).cast(f.type, safe=safe) if f.name in table.column_names else pa.nulls(table.num_rows, f.type)
            for f in schema]
    return pa.Table.from_arrays(cols, schema=schema)


def _clarity_arrow(path: Path, hidden: set[str]):
    """One of the coding demo's own Clarity tables for Bronze_Clarity: times the SQL endpoint should show as UTC
    timestamps (their clock times kept), the hidden ones as timestamp_ntz."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    t = pq.read_table(path)
    for i, f in enumerate(t.schema):
        if pa.types.is_timestamp(f.type) and f.type.tz is None:
            want = pa.timestamp("us") if f.name in hidden else pa.timestamp("us", tz="UTC")
            t = t.set_column(i, pa.field(f.name, want), t.column(i).cast(want, safe=False))
    return t


def _write_whole(ws: str, item: str, name: str, table, prev: dict, dry: bool) -> dict:
    """A table that is the coding demo's alone, written whole when it differs from the last write (or someone else
    has written it since)."""
    from deltalake import write_deltalake
    uri = _uri(ws, item, name)
    fp = _fingerprint(table)
    dt = _open(uri)
    if dt is not None and prev.get("fp") == fp and prev.get("version") == dt.version():
        print(f"  {name:<30} {table.num_rows:>9,} rows, unchanged")
        return prev
    print(f"  {name:<30} {table.num_rows:>9,} rows, {'would be ' if dry else ''}{'written' if dt is None else 'rewritten'}")
    if dry:
        return prev
    write_deltalake(uri, table, mode="overwrite", schema_mode="overwrite", storage_options=_storage())
    return {"fp": fp, "version": _open(uri).version(), "rows": table.num_rows}


def _key_strings(table, keys: list[str]):
    """Each row's key as text ('a|b' for two columns), as the ledger keeps keys."""
    import pyarrow as pa
    import pyarrow.compute as pc
    parts = [pc.cast(table.column(k), pa.string()) for k in keys]
    return parts[0] if len(parts) == 1 else pc.binary_join_element_wise(*parts, "|")


def _owned_fp(src, owned: set[tuple]) -> str:
    return _fingerprint(src, json.dumps(sorted(owned)))


def _merge_rows(ws: str, item: str, name: str, desired, keys: list[str], owned: set[tuple], prev: dict, dry: bool) -> dict:
    """A shared table's rows that the coding demo owns (`owned` keys, and the keys of `desired`) made equal to
    `desired`, in one Delta commit; no other row is touched."""
    import pyarrow as pa
    import pyarrow.compute as pc
    uri = _uri(ws, item, name)
    dt = _open(uri)
    if dt is None:
        raise SystemExit(f"{name} isn't in this workspace yet: run the stage that writes it first (docs/setup.md)")
    schema = pa.schema(dt.schema().to_arrow())
    if any(f.name in CSN_COLUMNS and pa.types.is_int32(f.type) for f in schema):
        raise SystemExit(f"{name}: encounter IDs require BIGINT. Reload the Clarity tables with 05_onelake_load.py first.")
    src = _conform(desired, schema, name)
    want = {tuple(str(r[k]) for k in keys) for r in src.select(keys).to_pylist()}
    owned = owned | want
    fp = _owned_fp(src, owned)
    if prev.get("fp") == fp and prev.get("version") == dt.version():
        print(f"  {name:<30} {src.num_rows:>9,} rows of ours, unchanged")
        return prev
    current = _conform(dt.to_pyarrow_table(), schema, name)
    key_of = _key_strings(current, keys)
    is_mine = pc.is_in(key_of, value_set=pa.array(sorted("|".join(k) for k in owned), pa.string()))
    is_wanted = pc.is_in(key_of, value_set=pa.array(sorted("|".join(k) for k in want), pa.string()))
    mine_now = current.filter(is_mine)
    if mine_now.num_rows == src.num_rows and _canon(mine_now.to_pandas()).equals(_canon(src.to_pandas())):
        print(f"  {name:<30} {src.num_rows:>9,} rows of ours, unchanged")
        return {"fp": fp, "version": dt.version()}
    gone = current.filter(pc.and_(is_mine, pc.invert(is_wanted)))
    print(f"  {name:<30} {src.num_rows:>9,} rows of ours {'would be ' if dry else ''}merged "
          f"({mine_now.num_rows:,} there now, {gone.num_rows:,} to remove)")
    if dry:
        return prev
    source = pa.concat_tables([
        src.append_column("_op", pa.array(["upsert"] * src.num_rows, pa.string())),
        gone.append_column("_op", pa.array(["delete"] * gone.num_rows, pa.string())),
    ])
    cols = {f'"{f.name}"': f's."{f.name}"' for f in schema}
    (dt.merge(source=source, predicate=" AND ".join(f't."{k}" = s."{k}"' for k in keys), source_alias="s", target_alias="t")
       .when_matched_delete(predicate="s._op = 'delete'")
       .when_matched_update(updates=cols, predicate="s._op = 'upsert'")
       .when_not_matched_insert(updates=cols, predicate="s._op = 'upsert'")
       .execute())
    return {"fp": fp, "version": _open(uri).version()}


def _base_plans(con: duckdb.DuckDBPyConnection, paths: Paths, ledger: dict, prev: dict) -> list[dict]:
    """For each Clarity table 24 copies: the local rows the coding demo owns and the keys it owns (typed)."""
    plans = []
    for name in sorted(load_index_module().CLARITY):
        target = paths.clarity / f"{name}.parquet"
        if not target.exists():
            continue
        cols = columns_of(con, target)
        keys = KEYS.get(name) or [next(iter(cols))]
        originals = paths.p360 / "local" / "coding_originals" / f"{name}.parquet"
        key_table(con, "owned", keys, (ledger.get("keys", {}).get(name) or []) + (prev.get(name) or []),
                  select=f"SELECT * FROM read_parquet({lit(originals)})" if originals.exists() else None)
        select = f"SELECT * FROM read_parquet({lit(target)}) o WHERE {mine(set(cols), keys, 'owned')}"
        arrow = con.execute(select).to_arrow_table()
        key_rows = con.execute(f"SELECT DISTINCT {', '.join(f'TRY_CAST({q(k)} AS {cols[k]})' for k in keys)} FROM owned").fetchall()
        if not arrow.num_rows and not key_rows:
            continue
        plans.append({"name": name, "keys": keys, "arrow": arrow, "key_rows": key_rows,
                      "owned": [[str(row[k]) for k in keys] for row in arrow.select(keys).to_pylist()]})
    return plans


def _sync_files(ws: str, item: str, folder: Path, remote: str, dry: bool) -> bool:
    """The text files of the notes and transcripts under the item's Files/<remote>: uploaded when they differ (by
    MD5), removed when they're no longer there locally."""
    import base64
    import hashlib

    import requests

    from common import ONELAKE_BLOB, ONELAKE_DFS, storage_token
    head = lambda: {"Authorization": f"Bearer {storage_token()}", "x-ms-version": "2023-11-03"}  # noqa: E731
    r = requests.get(f"{ONELAKE_DFS}/{ws}", params={"resource": "filesystem", "recursive": "false",
                                                    "directory": f"{item}/Files/{remote}"}, headers=head(), timeout=120)
    if r.status_code != 404:
        r.raise_for_status()
    there = {p["name"].split("/")[-1] for p in r.json().get("paths", [])} if r.ok else set()
    there = {n for n in there if n.startswith(("AMB-", "NOTE-")) and n.endswith(".txt")}
    local = {f.name: f for f in sorted(folder.glob("*.txt")) if f.name.startswith(("AMB-", "NOTE-"))}
    put = []
    for name, f in local.items():
        data = f.read_bytes()
        md5 = base64.b64encode(hashlib.md5(data).digest()).decode()
        if name in there:
            h = requests.head(f"{ONELAKE_BLOB}/{ws}/{item}/Files/{remote}/{name}", headers=head(), timeout=60)
            if h.ok and h.headers.get("Content-MD5") == md5:
                continue
        put.append((name, data, md5))
    gone = sorted(there - set(local))
    print(f"  Files/{remote:<24} {len(local):>9,} files, {len(put)} {'would be ' if dry else ''}uploaded, "
          f"{len(gone)} {'would be ' if dry else ''}removed")
    if dry:
        return bool(put or gone)
    for name, data, md5 in put:
        resp = requests.put(f"{ONELAKE_BLOB}/{ws}/{item}/Files/{remote}/{name}", data=data, timeout=300, headers={
            **head(), "x-ms-blob-type": "BlockBlob", "x-ms-blob-content-type": "text/plain; charset=utf-8",
            "x-ms-blob-content-md5": md5})
        if resp.status_code >= 300:
            raise RuntimeError(f"PUT Files/{remote}/{name} -> {resp.status_code}: {resp.text[:300]}")
    for name in gone:
        requests.delete(f"{ONELAKE_DFS}/{ws}/{item}/Files/{remote}/{name}", headers=head(), timeout=60).raise_for_status()
    return bool(put or gone)


def publish(paths: Paths, dry: bool = False, check_after: bool = True) -> None:
    """--fabric: the local copy's coding demo, written to the workspace."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from common import _for_sql_endpoint, fabric_list, load_state, refresh_endpoint, save_state, write_tables
    if not paths.ledger.exists():
        raise SystemExit("Load the export locally first: .venv/bin/python scripts/33_patient360_coding.py")
    ledger = json.loads(paths.ledger.read_text())
    state = load_state()
    if not state.get("workspace_id"):
        raise SystemExit("Run the Fabric setup through 24_patient360_data.py --fabric first.")
    ws = state["workspace_id"]
    items = {x["displayName"]: x["id"] for x in fabric_list(f"/workspaces/{ws}/lakehouses")}
    missing = [n for n in FABRIC_ITEMS if n not in items]
    if missing:
        raise SystemExit(f"Not in the workspace: {', '.join(missing)}")
    fledger = paths.p360 / "local" / f"coding_fabric_{items['Patient360']}.json"
    prev = json.loads(fledger.read_text()) if fledger.exists() else {}
    index = load_index_module()
    hidden = {t: set(times) for t, (_, _, times) in index.HIDDEN_TIMES.items()}
    out: dict = {"keys": {}, "base": {}, "clarity": {}, "documents": {}, "p360": {}}
    t0 = time.time()
    print(f"{'Dry run: nothing is written. ' if dry else ''}Workspace {ws}")

    with duckdb.connect() as con:
        plans = _base_plans(con, paths, ledger, prev.get("keys", {}))
    own = sorted(set(ledger.get("tables", [])) | set(REQUIRED))
    shortcuts = {s["name"] for s in fabric_list(f"/workspaces/{ws}/items/{items['Bronze_Clarity']}/shortcuts")}
    clash = sorted((set(own) | {p["name"] for p in plans}) & shortcuts)
    if clash:
        raise SystemExit(f"Expected native Delta tables in Bronze_Clarity, found shortcuts: {', '.join(clash)}")
    print("Bronze_Clarity (merge into the Epic tables from 05_onelake_load.py)")
    for p in plans:
        name = p["name"]
        out["keys"][name] = p["owned"]
        out["base"][name] = _merge_rows(ws, items["Bronze_Clarity"], name, p["arrow"], p["keys"],
                                       {tuple(str(v) for v in k) for k in p["key_rows"]},
                                       prev.get("base", {}).get(name, {}), dry)
    print("Bronze_Clarity (the coding demo's own tables)")
    for name in own:
        out["clarity"][name] = _write_whole(ws, items["Bronze_Clarity"], name,
                                            _clarity_arrow(paths.clarity / f"{name}.parquet", hidden.get(name, set())),
                                            prev.get("clarity", {}).get(name, {}), dry)
    print("Bronze_ClinicalDocuments")
    docs = pq.read_table(paths.documents / "document_index.parquet").to_pandas()
    ids = set(ledger.get("documents", [])) | set(prev.get("documents", {}).get("ids", []))
    csn = pd.to_numeric(docs.PAT_ENC_CSN_ID, errors="coerce")
    ours = docs[docs.DocumentId.isin(ids) | csn.between(CSN_FIRST, CSN_LAST) | docs.PAT_ID.isin(NEW_PATIENTS)]
    out["documents"]["ids"] = sorted(ours.DocumentId)
    out["documents"]["document_index"] = _merge_rows(ws, items["Bronze_ClinicalDocuments"], "document_index",
                                                     pa.Table.from_pandas(ours, preserve_index=False), ["DocumentId"],
                                                     {(i,) for i in ids}, prev.get("documents", {}).get("document_index", {}), dry)
    out["documents"]["ambient_transcript"] = _write_whole(ws, items["Bronze_ClinicalDocuments"], "ambient_transcript",
                                                          pq.read_table(paths.documents / "ambient_transcript.parquet"),
                                                          prev.get("documents", {}).get("ambient_transcript", {}), dry)
    files_changed = _sync_files(ws, items["Bronze_ClinicalDocuments"], paths.doc_files / "coding", "coding", dry)

    print("Patient360")
    # Nullable integers stay integers (a float id would read back as 7.3e+009 through T-SQL's CAST AS VARCHAR).
    frames = {name: pd.read_parquet(paths.p360 / f"{name}.parquet", dtype_backend="numpy_nullable") for name in DERIVED}
    frames["p360_demo"] = pd.read_parquet(paths.p360 / "p360_demo.parquet", dtype_backend="numpy_nullable")
    frames.update(index.time_tables())  # every hidden time with its key, from the local copy (as 24 --fabric writes them)
    write = {}
    for name, df in frames.items():
        fp = _fingerprint(_for_sql_endpoint(df))  # as common.write_tables writes it
        last = prev.get("p360", {}).get(name, {})
        dt = _open(_uri(ws, items["Patient360"], name))
        if dt is not None and last.get("fp") == fp and last.get("version") == dt.version():
            print(f"  {name:<30} {len(df):>9,} rows, unchanged")
            out["p360"][name] = last
            continue
        print(f"  {name:<30} {len(df):>9,} rows, {'would be ' if dry else ''}{'written' if dt is None else 'rewritten'}")
        write[name] = (df, fp)
    if write and not dry:
        print(f"  writing {len(write)} tables")
        write_tables(ws, items["Patient360"], {n: df for n, (df, _) in write.items()})
        for name, (df, fp) in write.items():
            out["p360"][name] = {"fp": fp, "version": _open(_uri(ws, items["Patient360"], name)).version(), "rows": len(df)}
    patients = pd.read_parquet(paths.p360 / "p360_patient.parquet")
    out["p360"]["p360_patient"] = _merge_rows(ws, items["Patient360"], "p360_patient",
                                              _for_sql_endpoint(patients[patients.patient_id.isin(CODING_PATIENTS)]),
                                              ["patient_id"], {(p,) for p in CODING_PATIENTS},
                                              prev.get("p360", {}).get("p360_patient", {}), dry)
    if dry:
        print(f"Dry run done in {time.time() - t0:.0f} s")
        return

    print("SQL analytics endpoints")
    for name in FABRIC_ITEMS:
        refresh_endpoint(ws, items[name])
        print(f"  {name} refreshed")
    fledger.write_text(json.dumps(out, indent=1))
    save_state(coding_lakehouse_id=items["Patient360"])
    print(f"Written in {time.time() - t0:.0f} s"
          f"{'; text files changed' if files_changed else ''}")
    if check_after:
        check_fabric(ws, items["Patient360"])


def check_fabric(ws: str, lakehouse: str, attempts: int = 6) -> None:
    """record.ts's T-SQL queries for the coding patients on the Patient360 SQL endpoint, compared with local mode
    (apps/patient360/local/check-fabric-coding.ts; local mode must be running on 5178). Allow time for SQL sync."""
    import subprocess

    from common import fabric
    host = fabric("GET", f"/workspaces/{ws}/lakehouses/{lakehouse}")["properties"]["sqlEndpointProperties"]["connectionString"]
    app = ROOT / "apps" / "patient360"
    env = {**os.environ, "P360_SQL_SERVER": host}
    for attempt in range(1, attempts + 1):
        print(f"Checking the T-SQL path against local mode{f' (try {attempt})' if attempt > 1 else ''}")
        done = subprocess.run(["npx", "tsx", "local/check-fabric-coding.ts"], cwd=app, env=env)
        if done.returncode == 0:
            return
        if attempt < attempts:
            time.sleep(60)
    raise SystemExit("The Fabric check found differences (above)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", type=Path, default=EXPORT, help="the coding command center's export folder")
    ap.add_argument("--fabric", action="store_true",
                    help="also write the coding demo to the workspace (Bronze_Clarity, "
                         "Bronze_ClinicalDocuments, Patient360) and check it through the SQL endpoint")
    ap.add_argument("--dry-run", action="store_true", help="with --fabric: print what would be written, write nothing")
    ap.add_argument("--no-check", action="store_true", help="with --fabric: skip the T-SQL check afterwards")
    args = ap.parse_args()
    if (args.dry_run or args.no_check) and not args.fabric:
        ap.error("--dry-run and --no-check require --fabric")
    paths = Paths(export=args.export)
    if not args.dry_run:
        if not (paths.p360 / "p360_patient.parquet").exists():
            raise SystemExit("Run scripts/24_patient360_data.py before loading the coding demo.")
        if run(paths)["problems"]:
            raise SystemExit("Coding checks failed. Fix the export before publishing.")
    if args.fabric:
        publish(paths, dry=args.dry_run, check_after=not args.no_check)


if __name__ == "__main__":
    main()

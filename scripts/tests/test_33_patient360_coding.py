"""Tests for scripts/33_patient360_coding.py: the coding export merged into a small Bronze copy, twice.

Run:  .venv/bin/python -m pytest scripts/tests -q
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("coding_loader", SCRIPTS / "33_patient360_coding.py")
loader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loader)

NOTE = "".join(f"Line {i}: acute metabolic encephalopathy due to sepsis, monitored and treated.\n" for i in range(160))


@pytest.fixture()
def work(tmp_path):
    clarity = tmp_path / "gen" / "p360" / "bronze" / "clarity"
    documents = tmp_path / "gen" / "p360" / "bronze" / "documents"
    clarity.mkdir(parents=True)
    documents.mkdir(parents=True)
    pd.DataFrame({"PAT_ID": ["Z1000001", "Z1000002"], "PAT_MRN_ID": ["1", "2"], "PAT_FIRST_NAME": ["Ann", "Bo"],
                  "PAT_LAST_NAME": ["Lee", "Wu"]}).to_parquet(clarity / "PATIENT.parquet", index=False)
    pd.DataFrame({"PAT_ENC_CSN_ID": pd.Series([200000001, 200000002], dtype="int32"), "PAT_ID": ["Z1000001", "Z1000002"],
                  "CONTACT_DATE": pd.to_datetime(["2020-01-01", "2021-01-01"]).date, "DEPARTMENT_ID": pd.Series([1, 1], dtype="int32"),
                  "INPATIENT_DATA_ID": [None, None]}).to_parquet(clarity / "PAT_ENC.parquet", index=False)
    pd.DataFrame({"DX_ID": pd.Series([100001], dtype="int32"), "DX_NAME": ["Abnormal gait"],
                  "CURRENT_ICD10_LIST": ["R26.9"]}).to_parquet(clarity / "CLARITY_EDG.parquet", index=False)
    pd.DataFrame({"DEPARTMENT_ID": pd.Series([1], dtype="int32"), "DEPARTMENT_NAME": ["CMC EMERGENCY DEPT"],
                  "REV_LOC_NAME": ["CONTOSO MEDICAL CENTER"]}).to_parquet(clarity / "CLARITY_DEP.parquet", index=False)
    pd.DataFrame({"PROV_ID": ["1001"], "PROV_NAME": ["RAGHAVAN, MEERA"]}).to_parquet(clarity / "CLARITY_SER.parquet", index=False)
    pd.DataFrame({"DocumentId": ["D1"], "PAT_ID": ["Z1000001"], "PAT_ENC_CSN_ID": [200000001],
                  "DocumentType": ["Report"], "OneLakePath": ["Files/report.txt"]}).to_parquet(
        documents / "document_index.parquet", index=False)

    export = tmp_path / "export"
    export.mkdir()
    (export / "manifest.json").write_text(json.dumps({"generated_at": "2026-12-15T11:00:00", "engine_run_at": "2026-12-15T07:00:00"}))
    pd.DataFrame({"PAT_ID": ["Z1009001"], "PAT_MRN_ID": ["9"], "PAT_FIRST_NAME": ["Alyssa"],
                  "PAT_LAST_NAME": ["Moretz"]}).to_parquet(export / "PATIENT.parquet", index=False)
    pd.DataFrame({"PAT_ENC_CSN_ID": pd.Series([9100000001, 9100000005], dtype="int64"), "PAT_ID": ["Z1000001", "Z1009001"],
                  "CONTACT_DATE": pd.to_datetime(["2026-11-23", "2026-12-01"]).date, "DEPARTMENT_ID": pd.Series([1, 1], dtype="int32"),
                  "INPATIENT_DATA_ID": ["910000001", None]}).to_parquet(export / "PAT_ENC.parquet", index=False)
    pd.DataFrame({"DX_ID": pd.Series([910000001], dtype="int32"), "DX_NAME": ["Sepsis, unspecified organism"],
                  "CURRENT_ICD10_LIST": ["A41.9"]}).to_parquet(export / "CLARITY_EDG.parquet", index=False)
    pd.DataFrame({"NOTE_ID": ["910000001"], "PAT_ID": ["Z1000001"], "PAT_ENC_CSN_ID": [9100000001], "NOTE_TYPE": ["Progress Notes"],
                  "NOTE_TITLE": ["Progress note, hospital day 2"], "CURRENT_AUTHOR_ID": ["1001"],
                  "DATE_OF_SERVIC_DTTM": pd.to_datetime(["2026-11-24 12:10"])}).to_parquet(export / "HNO_INFO.parquet", index=False)
    pd.DataFrame({"NOTE_ID": ["910000001"], "LINE": [1], "NOTE_TEXT": [NOTE]}).to_parquet(export / "HNO_NOTE_TEXT.parquet", index=False)
    pd.DataFrame({"EPISODE_ID": [91000001], "PAT_ID": ["Z1009001"], "NAME": ["Pregnancy"]}).to_parquet(export / "EPISODE.parquet", index=False)
    pd.DataFrame({"DOC_INFO_ID": ["910000050"], "PAT_ID": ["Z1000001"], "PAT_ENC_CSN_ID": [9100000001],
                  "DOC_DESCR": ["Bedside conversation, hospital day 2"],
                  "DOC_RECV_TIME": pd.to_datetime(["2026-11-24 09:05"])}).to_parquet(export / "DOC_INFORMATION.parquet", index=False)
    pd.DataFrame({"doc_id": ["910000050"] * 3, "pat_id": ["Z1000001"] * 3, "pat_enc_csn_id": [9100000001] * 3, "turn": [1, 2, 3],
                  "speaker": ["Dr. Raghavan", "Mr. Lee", "Mrs. Lee"], "role": ["clinician", "patient", "family"],
                  "turn_time": pd.to_datetime(["2026-11-24 09:05:08", "2026-11-24 09:05:19", "2026-11-24 09:05:26"]),
                  "text": ["Good morning.", "Morning.", "Yesterday he didn't know what day it was."]}).to_parquet(
        export / "p360_ambient_transcript.parquet", index=False)
    con = duckdb.connect()
    con.execute(f"""COPY (SELECT * FROM (VALUES
        ('c1-f01', 'Z1000001', 91000001, '9100000001', true, true, {{'path': 'ai_reader+rules', 'text': 'The AI reader quoted the note.'}}),
        ('c1-f02', 'Z1000001', 91000001, '9100000001', false, false, NULL))
        t(finding_id, pat_id, episode_id, pat_enc_csn_id, is_open, critical, found_by))
        TO '{export / "p360_coding_finding.parquet"}' (FORMAT parquet)""")
    return loader.Paths(export=export, gen=tmp_path / "gen"), export


def table(paths, name, folder="clarity"):
    base = paths.clarity if folder == "clarity" else paths.documents if folder == "documents" else paths.p360
    return pd.read_parquet(base / f"{name}.parquet")


def test_merges_the_export_into_the_bronze_copy(work):
    paths, _ = work
    loader.run(paths, with_index=False)
    enc = table(paths, "PAT_ENC")
    assert sorted(enc.PAT_ENC_CSN_ID) == [200000001, 200000002, 9100000001, 9100000005]
    assert str(enc.PAT_ENC_CSN_ID.dtype) == "int64"  # widened past int32 for the demo's CSNs
    assert set(table(paths, "PATIENT").PAT_ID) == {"Z1000001", "Z1000002", "Z1009001"}
    assert "PAT_LINK_ID" in table(paths, "EPISODE").columns
    # Tables the record reads exist even when the export has none of them.
    assert (paths.clarity / "HSP_ACCOUNT.parquet").exists() and table(paths, "HSP_ACCOUNT").empty


def test_note_text_is_split_into_lines_that_join_back_exactly(work):
    paths, _ = work
    loader.run(paths, with_index=False)
    lines = table(paths, "HNO_NOTE_TEXT").sort_values("LINE")
    assert len(lines) == -(-len(NOTE) // loader.NOTE_LINE) and lines.NOTE_TEXT.str.len().max() <= loader.NOTE_LINE
    assert "".join(lines.NOTE_TEXT) == NOTE


def test_notes_and_transcripts_become_documents(work):
    paths, _ = work
    loader.run(paths, with_index=False)
    docs = table(paths, "document_index", "documents").set_index("DocumentId")
    assert docs.loc["NOTE-910000001", "DocumentType"] == "Progress Note"
    assert docs.loc["NOTE-910000001", "PAT_ENC_CSN_ID"] == 9100000001
    assert docs.loc["AMB-910000050", "DocumentType"] == "Ambient Transcript"
    text = (paths.doc_files / docs.loc["AMB-910000050", "OneLakePath"].removeprefix("Files/")).read_text()
    assert "Mrs. Lee (family): Yesterday he didn't know what day it was." in text
    assert (paths.doc_files / docs.loc["NOTE-910000001", "OneLakePath"].removeprefix("Files/")).read_text() == NOTE
    assert table(paths, "ambient_transcript", "documents").Turn.tolist() == [1, 2, 3]


def test_derived_tables_have_every_column_the_record_reads(work):
    paths, _ = work
    loader.run(paths, with_index=False)
    f = table(paths, "p360_coding_finding", "p360")
    assert set(loader.DERIVED["p360_coding_finding"]) <= set(f.columns)
    f = f.set_index("finding_id")
    assert json.loads(f.loc["c1-f01", "found_by"])["path"] == "ai_reader+rules"  # a struct becomes JSON text
    assert f.loc["c1-f01", "pat_enc_csn_id"] == 9100000001 and bool(f.loc["c1-f01", "is_open"])
    assert table(paths, "p360_coding_action", "p360").empty
    assert str(table(paths, "p360_coding_episode", "p360").as_of.dtype).startswith("datetime64")


def test_running_again_replaces_what_the_last_run_wrote(work):
    paths, export = work
    loader.run(paths, with_index=False)
    first = {n: len(table(paths, n)) for n in ("PATIENT", "PAT_ENC", "CLARITY_EDG", "HNO_NOTE_TEXT")}
    first_docs = len(table(paths, "document_index", "documents"))
    loader.run(paths, with_index=False)
    assert {n: len(table(paths, n)) for n in first} == first
    assert len(table(paths, "document_index", "documents")) == first_docs
    # An encounter and a diagnosis the next export no longer has are removed with it.
    enc = pd.read_parquet(export / "PAT_ENC.parquet")
    enc[enc.PAT_ENC_CSN_ID == 9100000005].to_parquet(export / "PAT_ENC.parquet", index=False)
    (export / "CLARITY_EDG.parquet").unlink()
    loader.run(paths, with_index=False)
    assert sorted(table(paths, "PAT_ENC").PAT_ENC_CSN_ID) == [200000001, 200000002, 9100000005]
    assert table(paths, "CLARITY_EDG").DX_ID.tolist() == [100001]


def test_demo_list_puts_the_coding_patients_first_with_their_counts(work):
    paths, _ = work
    loader.run(paths, with_index=False)
    demo = loader.demo_list(paths, {"Z1001644", "Z1000001", "Z1002519"})
    assert demo.patient_id.iloc[0] == "Z1001644" and demo.demo_order.iloc[0] == 1
    assert demo.title.iloc[0].startswith("Coding:")
    assert demo.patient_id.tolist().count("Z1001644") == 1 and "Z1002519" in demo.patient_id.tolist()
    assert demo.why.iloc[0].endswith("No open code mismatches.")


def test_a_replaced_row_comes_back_when_the_export_stops_replacing_it(work):
    paths, export = work
    patients = pd.read_parquet(export / "PATIENT.parquet")
    moved = pd.DataFrame({"PAT_ID": ["Z1000001"], "PAT_MRN_ID": ["1"], "PAT_FIRST_NAME": ["Ann"], "PAT_LAST_NAME": ["Lee-Moved"]})
    pd.concat([patients, moved]).to_parquet(export / "PATIENT.parquet", index=False)
    loader.run(paths, with_index=False)
    loader.run(paths, with_index=False)
    names = table(paths, "PATIENT").set_index("PAT_ID").PAT_LAST_NAME
    assert names["Z1000001"] == "Lee-Moved" and len(names) == 3
    patients.to_parquet(export / "PATIENT.parquet", index=False)
    loader.run(paths, with_index=False)
    names = table(paths, "PATIENT").set_index("PAT_ID").PAT_LAST_NAME
    assert names["Z1000001"] == "Lee" and sorted(names.index) == ["Z1000001", "Z1000002", "Z1009001"]


def test_check_reports_code_lines_without_a_unique_id_their_evidence_or_their_rule(work):
    paths, export = work
    con = duckdb.connect()
    con.execute(f"""COPY (SELECT * FROM (VALUES
        ('Z1000001', 9100000001, 'hospital', 'icd10cm', 'A41.9', true, 'k-9100000001-hospital-A41.9', NULL),
        ('Z1000001', 9100000001, 'hospital', 'icd10cm', 'G93.41', true, 'k-9100000001-hospital-G93.41', NULL),
        ('Z1000001', 9100000001, 'hospital', 'icd10cm', 'A41.9', true, 'k-9100000001-hospital-A41.9', NULL),
        ('Z1000001', 9100000001, 'hospital', 'icd10cm', 'R65.20', false, 'k-9100000001-hospital-R65.20',
         'k-9100000001-hospital-A41.9,k-9100000001-professional-99285-1'))
        t(pat_id, pat_enc_csn_id, record, family, code, supported, code_row_id, dx_row_ids))
        TO '{export / "p360_coding_code.parquet"}' (FORMAT parquet)""")
    con.execute(f"""COPY (SELECT * FROM (VALUES
        ('k-9100000001-hospital-A41.9', 1, 'note', '{NOTE[:20]}', '910000001', 0, 20, NULL, NULL, NULL),
        ('k-9100000001-hospital-A41.9', 2, 'guideline', NULL, NULL, NULL, NULL, NULL, 'GL-I.C.1.d', 'FY2027'),
        ('k-9100000001-hospital-G93.41', 1, 'transcript', NULL, NULL, NULL, NULL, 3, NULL, NULL),
        ('k-9100000001-hospital-G93.41', 2, 'guideline', NULL, NULL, NULL, NULL, NULL, 'GL-I.C.6', NULL),
        ('k-9100000001-hospital-J18.9', 1, 'note', 'not in the note', '910000001', 0, 15, NULL, NULL, NULL))
        t(code_row_id, seq, kind, quote, note_id, span_start, span_end, turn, rule_id, rule_version))
        TO '{export / "p360_coding_code_citation.parquet"}' (FORMAT parquet)""")
    loader.run(paths, with_index=False)
    assert len(table(paths, "p360_coding_code_citation", "p360")) == 5
    problems = loader.check(paths)
    assert "code lines: 1 code_row_id used twice (k-9100000001-hospital-A41.9)" in problems
    assert "code note citations: 1 don't resolve (k-9100000001-hospital-J18.9 910000001)" in problems
    assert "code rule citations: 1 without the registry's rule id and version" in problems
    assert "code citations: 1 for a line that isn't in p360_coding_code" in problems
    assert "code lines: 1 dx_row_ids that aren't lines (k-9100000001-professional-99285-1)" in problems
    # A transcript turn corroborates; it never supports a line on its own. An unsupported line needs no evidence.
    assert "supported lines: 1 without a citation from the record and a rule (k-9100000001-hospital-G93.41)" in problems


def test_native_delta_preserves_large_encounter_ids_and_unrelated_rows(tmp_path, monkeypatch):
    import pyarrow as pa
    from deltalake import DeltaTable, write_deltalake

    stage = importlib.import_module("05_onelake_load")
    source = tmp_path / "PAT_ENC.csv"
    source.write_text("PAT_ENC_CSN_ID,PAT_ID\n31,base\n9100000001,demo\n")
    query = stage.table_query(source, [("PAT_ENC_CSN_ID", "INT"), ("PAT_ID", "VARCHAR")])
    with duckdb.connect() as con:
        original = con.execute(query).to_arrow_table()
    path = str(tmp_path / "delta")
    write_deltalake(path, original)
    monkeypatch.setattr(loader, "_uri", lambda *_: path)
    monkeypatch.setattr(loader, "_storage", lambda: {})
    replacement = pa.table({"PAT_ENC_CSN_ID": [9100000002], "PAT_ID": ["new"]})
    args = ("workspace", "item", "PAT_ENC", replacement, ["PAT_ENC_CSN_ID"], {("9100000001",)})
    loader._merge_rows(*args, {}, dry=True)
    assert DeltaTable(path).version() == 0
    saved = loader._merge_rows(*args, {}, dry=False)
    loader._merge_rows(*args, saved, dry=False)
    table = DeltaTable(path)
    assert table.version() == 1
    assert table.to_pyarrow_table().sort_by("PAT_ID").to_pydict() == {
        "PAT_ENC_CSN_ID": [31, 9100000002], "PAT_ID": ["base", "new"]}

"""Path A, the reader (owner E3): verbatim span checks, the cache, and the fallback when the SDK isn't available. No
test here calls a model; a fake client stands in for the Copilot SDK."""
from __future__ import annotations

import pytest

from ccc import reader
from ccc.reader import fallback, verify
from ccc.reader.documents import Doc, Encounter
from ccc.reader.llm import Answer, LLMUnavailable

NOTE = ("ASSESSMENT AND PLAN\nAcute metabolic encephalopathy due to sepsis, improving.\nNo acute kidney\n   injury. "
        "History of alcohol use disorder, none for 10 years.\n")


def _encounter(note_text: str = NOTE) -> Encounter:
    note = Doc(doc_id="note:t-n1", kind="note", note_id="t-n1", note_kind="progress", title="Progress note",
               author_title="hospitalist", author_role="physician", status="signed",
               service_from="2026-11-24T09:20:00", signed_ts="2026-11-24T12:10:00", text=note_text)
    turns = [{"turn": 1, "ts": "2026-11-24T09:05:00", "speaker": "dr", "role": "physician", "text": "How is the cough?"},
             {"turn": 2, "ts": "2026-11-24T09:05:10", "speaker": "pt", "role": "patient",
              "text": "My kidney doctor says I have stage 3 kidney disease."}]
    tr = Doc(doc_id="transcript:t-t1", kind="transcript", transcript_id="t-t1", turns=turns,
             ts_start="2026-11-24T09:05:00", ts_end="2026-11-24T09:06:00")
    return Encounter(csn="9999000001", case_id="test", source="challenge", setting="inpatient",
                     admit_ts="2026-11-23T14:00:00", discharge_ts="2026-11-27T11:00:00", documents=[note, tr])


def _span(text: str, concept: str, **kw) -> dict:
    return {"text": text, "concept": concept, "kind": "condition", "assertion": "present", **kw}


def test_spans_must_be_verbatim_and_rejections_are_counted():
    enc = _encounter()
    note = enc.documents[0]
    answer = {"spans": [
        _span("Acute metabolic encephalopathy due to sepsis", "acute metabolic encephalopathy", due_to=["sepsis"]),
        _span("No acute kidney injury", "acute kidney injury", assertion="absent"),  # the note wraps the line
        _span("Acute kidney injury, improving", "acute kidney injury"),               # paraphrase: not in the note
        _span("acute metabolic encephalopathy due to sepsis", "x"),                    # case differs: not verbatim
        _span("History of alcohol use disorder", "alcohol use disorder F10.20", assertion="historical"),
        _span("", "empty"),
    ]}
    spans, rejected, _ = verify.check_answer(answer, note, enc)
    assert [s["concept"] for s in spans] == ["acute metabolic encephalopathy", "acute kidney injury"]
    for s in spans:
        assert note.text[s["start"]:s["end"]] == s["text"]
        assert s["span_id"] == f"t-n1:{s['start']}-{s['end']}" and s["provider_documentation"] is True
    assert spans[1]["text"] == "No acute kidney\n   injury" and spans[1]["assertion"] == "absent"
    assert spans[0]["due_to"][0]["text"] == "sepsis"
    assert sorted(r["reason"] for r in rejected) == ["code_in_output", "empty", "not_verbatim", "not_verbatim"]


def test_transcript_spans_move_to_the_turn_that_holds_them_and_never_carry_a_code():
    enc = _encounter()
    tr = enc.documents[1]
    answer = {"spans": [
        _span("stage 3 kidney disease", "chronic kidney disease stage 3", turn=1),   # it's in turn 2
        _span("stage 4 kidney disease", "chronic kidney disease stage 4", turn=2),   # in no turn
    ]}
    spans, rejected, _ = verify.check_answer(answer, tr, enc)
    assert len(spans) == 1 and spans[0]["turn"] == 2 and spans[0]["speaker_role"] == "patient"
    assert spans[0]["provider_documentation"] is False and spans[0]["span_id"].startswith("t-t1#2:")
    assert tr.turns[1]["text"][spans[0]["start"]:spans[0]["end"]] == "stage 3 kidney disease"
    assert [r["reason"] for r in rejected] == ["wrong_turn"]


class FakeLLM:
    """Stands in for ccc.reader.llm.CopilotLLM: answers every document with the first sentence it can find."""

    def __init__(self, calls: list):
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def ask(self, prompt, schema, instructions):
        self.calls.append(prompt)
        if "ambient transcript" in prompt:
            spans = [_span("stage 3 kidney disease", "chronic kidney disease", turn=2)]
        else:
            spans = [_span("Acute metabolic encephalopathy due to sepsis", "acute metabolic encephalopathy"),
                     _span("not in the note", "made up")]
        return Answer(content={"spans": spans}, model="fake-model", tokens={"input": 100, "output": 20,
                                                                            "cache_read": 0}, latency_ms=7)


@pytest.fixture
def scratch_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CCC_LLM_CACHE", str(tmp_path / "llm-cache"))
    return tmp_path / "llm-cache"


def test_cache_hit_and_miss(scratch_cache):
    calls: list = []
    first = reader.read([_encounter()], model="fake-model", llm_factory=lambda: FakeLLM(calls))[0]
    assert len(calls) == 2 and first["path"] == "llm"
    assert [d["cached"] for d in first["documents"]] == [False, False]
    assert first["tokens"]["calls"] == 2 and first["tokens"]["input"] == 200
    assert first["counts"]["rejected"] == 1 and first["counts"]["rejected_by_reason"] == {"not_verbatim": 1}
    assert len(list((scratch_cache / "reader" / "calls").glob("*.json"))) == 2
    assert reader.load_output("9999000001")["counts"]["spans"] == 2

    again = reader.read([_encounter()], model="fake-model", llm_factory=lambda: FakeLLM(calls))[0]
    assert len(calls) == 2, "a cache hit asks nothing"
    assert [d["cached"] for d in again["documents"]] == [True, True]
    assert again["tokens"]["calls"] == 0 and again["tokens"]["cached_calls"] == 2
    assert [s["span_id"] for s in again["spans"]] == [s["span_id"] for s in first["spans"]]

    reader.read([_encounter(NOTE + "Plan unchanged.\n")], model="fake-model", llm_factory=lambda: FakeLLM(calls))
    assert len(calls) == 3, "a changed note is a miss; the unchanged transcript is a hit"
    reader.read([_encounter()], model="another-model", llm_factory=lambda: FakeLLM(calls))
    assert len(calls) == 5, "another model is a miss"
    reader.read([_encounter()], model="fake-model", refresh=True, llm_factory=lambda: FakeLLM(calls))
    assert len(calls) == 7, "refresh asks again"


class NoSDK:
    async def __aenter__(self):
        raise LLMUnavailable("no GitHub account is signed in to Copilot on this computer")

    async def __aexit__(self, *exc):
        return None


def test_fallback_runs_and_says_so_when_the_sdk_is_unavailable(scratch_cache):
    out = reader.read([_encounter()], model="fake-model", llm_factory=NoSDK)[0]
    assert out["path"] == "fallback" and out["model"] is None
    assert out["llm_status"].startswith("unavailable")
    assert all(d["path"] == "fallback" and "signed in" in d["error"] for d in out["documents"])
    by_concept = {s["concept"]: s for s in out["spans"]}
    assert by_concept["metabolic encephalopathy"]["assertion"] == "present"
    assert by_concept["acute kidney injury"]["assertion"] == "absent"
    assert by_concept["alcohol dependence"]["assertion"] == "historical"
    assert all(s["path"] == "fallback" for s in out["spans"])
    note = _encounter().documents[0]
    for s in out["spans"]:
        if s["source"] == "note":
            assert note.text[s["start"]:s["end"]] == s["text"]


def test_fallback_reads_negation_uncertainty_and_family_history():
    enc = _encounter("Assessment: Possible pneumonia. Denies chest pain. Mother with type 2 diabetes.\n"
                     "Severe sepsis present on admission.\n")
    got = {s["concept"]: s for s in fallback.extract_doc(enc.documents[0], enc)}
    assert got["pneumonia"]["assertion"] == "possible"
    assert got["chest pain"]["assertion"] == "absent"
    assert got["type 2 diabetes mellitus"]["assertion"] == "family"
    assert got["severe sepsis"]["assertion"] == "present"
    assert got["severe sepsis"]["timing"]["onset"] == "present_on_admission"


def _reference_db_ready() -> bool:
    from ccc import db

    try:
        with db.reader() as con:
            return bool(con.execute("SELECT count(*) FROM ref_icd10cm_index").fetchone()[0])
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _reference_db_ready(), reason="needs the built reference tables (build/build_reference.py)")
def test_lexicon_index_paths_resolve_in_the_fy2027_index():
    from ccc import db, refdata
    from ccc.reader.lexicon import TERMS

    with_index = [t for t in TERMS if t.index]
    try:
        missing = [t.concept for t in with_index
                   if not (refdata.index_lookup(list(t.index), "2026-12-01") or {}).get("code")]
    except db.DatabaseUnavailable as e:
        pytest.skip(f"the reference tables are being rebuilt ({e.reason})")
    if len(missing) == len(with_index):
        pytest.skip("the FY2027 index isn't loaded right now")
    assert not missing, f"index paths that don't resolve: {missing}"

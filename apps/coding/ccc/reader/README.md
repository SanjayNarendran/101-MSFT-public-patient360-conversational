# Reader (path A)

The reader sends each signed note and each transcript of an encounter to a model through the GitHub Copilot SDK and
gets back verbatim spans: the words in the document that name a condition, symptom, finding or procedure, with their
assertion, timing, acuity, laterality, cause links, speaker, and for pregnancies the fetus and gestational age. It
never asks for a code and drops any answer that contains one. Every span's text is checked against the document; a
span that isn't there word for word is rejected and counted. When the SDK isn't installed or no account is signed in,
a deterministic extractor (`fallback.py`, a term list with negation, uncertainty and history rules) produces spans in
the same format, and every document records which path ran.

Owner E3. The code builder (E1) reads the output described below. Fields may be added, never renamed.

## Where the output is

```
data/llm-cache/reader/
  calls/<key>.json         one model answer per document, keyed by input hash and model (the cache)
  encounters/<csn>.json    the checked path A output for one encounter: what the engines read
  index.json               csn -> {case_id, source, path, model, created_ts, documents, spans, rejected}
```

The same spans are in DuckDB after `build/build_reader.py` runs: `reader_doc` (one row per document) and
`reader_span` (one row per span), defined in `schema.sql` here.

From Python:

```python
from ccc import reader
out = reader.load_output("9100000001")        # the encounter file as a dict, or None when path A hasn't run
spans = reader.spans_for("9100000001", provider_only=True, assertions=("present", "possible"))
```

`load_output` reads the JSON file; it needs no database and no model.

## The cache key

`key = sha256("reader-<PROMPT_VERSION>\n<model>\n<sha256 of the prompt>")`. The prompt holds the instructions'
version, the encounter context (setting, admission, discharge and delivery times) and the document text, so a changed
note, a changed context or another model is a cache miss. `calls/<key>.json` keeps the model's raw answer with
`model`, `prompt_version`, `created_ts`, `tokens` (input, output, cache read) and `latency_ms`. A run reads the cache
first unless it's asked to refresh (`build/build_reader.py --refresh`), and the output says per document whether the
answer came from the cache (`cached: true`).

## How the model is asked

One session per document, with no tools. The system message keeps the SDK's safety section, drops the sections about
tools, code changes and the environment, and puts `schema.INSTRUCTIONS` in place of the general guidelines (about
3,000 input tokens a call). The instructions state the answer's JSON shape and allowed values; `verify.py` enforces
them on every answer. The SDK's strict structured-output mode (`response_schema`) returned placeholder answers for a
span object this wide in December 2026, so it is off unless `CCC_READER_STRUCTURED=1`. `CCC_READER_MODEL` picks the
model (default `claude-sonnet-5.5`).

## encounters/&lt;csn&gt;.json

```json
{
  "format": "ccc-reader/1",
  "csn": "9100000001",
  "case_id": "c1-medicine",
  "source": "reference_case",
  "simulated": true,
  "path": "llm",
  "model": "claude-sonnet-5.5",
  "prompt_version": "1",
  "created_ts": "2026-12-14T21:40:00",
  "setting": "inpatient",
  "admit_ts": "2026-11-23T14:06:00",
  "discharge_ts": "2026-11-27T11:45:00",
  "delivery_ts": null,
  "documents": [
    {"doc_id": "note:c1-n05", "kind": "note", "note_id": "c1-n05", "transcript_id": null,
     "note_kind": "progress", "title": "Progress note, hospital day 2", "author_id": "prov-raghavan-m",
     "author_role": "physician", "author_title": "hospitalist", "status": "signed",
     "service_from": "2026-11-24T09:20:00", "signed_ts": "2026-11-24T12:10:00",
     "provider_documentation": true, "text_sha256": "...",
     "path": "llm", "cached": true, "cache_key": "...", "model": "claude-sonnet-5.5",
     "tokens": {"input": 2400, "output": 900, "cache_read": 0}, "latency_ms": 8200,
     "spans_offered": 14, "spans_kept": 13,
     "rejected": [{"text": "acute kidney injury, improving", "reason": "not_verbatim"}],
     "error": null}
  ],
  "spans": [ "...span objects, below..." ],
  "counts": {"documents": 10, "spans": 120, "rejected": 3,
             "rejected_by_reason": {"not_verbatim": 2, "code_in_output": 1}},
  "tokens": {"input": 0, "output": 0, "cache_read": 0, "calls": 0, "cached_calls": 10},
  "latency_ms": 0
}
```

`source` is `reference_case` (data/cases), `challenge` (data/challenge) or `database` (notes read from the `note` and
`transcript` tables). `path` is `llm`, `fallback` or `mixed` (some documents each way). `model` is null when only the
fallback ran.

## A span

```json
{
  "span_id": "c1-n05:1655-1699",
  "doc_id": "note:c1-n05",
  "source": "note",
  "note_id": "c1-n05", "transcript_id": null, "turn": null,
  "start": 1655, "end": 1699,
  "text": "Acute metabolic encephalopathy due to sepsis",
  "concept": "acute metabolic encephalopathy",
  "kind": "condition",
  "assertion": "present",
  "timing": {"episode": null, "onset": "present_on_admission", "date": "2026-11-23",
             "date_text": null, "documented_ts": "2026-11-24T09:20:00"},
  "acuity": "acute",
  "severity": null,
  "laterality": null,
  "site": null,
  "organism": null,
  "due_to": [{"concept": "sepsis", "text": "sepsis", "span_id": "c1-n05:1040-1046"}],
  "qualifiers": ["metabolic"],
  "index_terms": ["Encephalopathy", "metabolic", "acute"],
  "speaker_role": "physician",
  "author_role": "physician",
  "provider_documentation": true,
  "pregnancy": {"fetus": null, "gestational_age": null},
  "section": "assessment_plan",
  "path": "llm"
}
```

- `start` and `end` are Python string offsets: `note.text[start:end] == text` for notes (the text in the `note` table,
  the case's `notes/*.txt`, or the challenge case's note `text`), and `turn_text[start:end] == text` for a transcript
  turn. `text` is always copied from the source at those offsets, never from the model.
- `span_id` is `<note_id>:<start>-<end>`, or `<transcript_id>#<turn>:<start>-<end>` for a transcript turn.
- `kind`: `condition`, `symptom`, `finding` (an abnormal result the author states) or `procedure`.
- `assertion`: `present`, `absent` (negated, ruled out, resolved before this encounter), `possible` (suspected,
  probable, likely, rule out, versus), `historical` (history of, no longer active), `family` (a relative's condition).
  The truth files call `absent` "negated".
- `timing.episode`: `antepartum`, `intrapartum`, `postpartum` or null. `timing.onset`: `present_on_admission`,
  `after_admission` or `unknown`. `timing.date` is an ISO date the text gives or implies for the condition (null when
  it doesn't), `date_text` the words that give it (checked against the document), `documented_ts` the note's service
  time (or the transcript turn's time).
- `acuity`: `acute`, `chronic`, `acute_on_chronic`, `subacute` or null. `severity`: `mild`, `moderate`, `severe` or
  null. `laterality`: `left`, `right`, `bilateral` or null. `site` and `organism` are words from the document or null.
- `due_to` lists the causes the text links ("due to", "secondary to", "from", "caused by"). `text` is checked against
  the document; `span_id` points at the cause's own span in the same document when there is one.
- `qualifiers` are words from the document that make the condition more specific (type, stage, "with severe
  features", "hypoxic"). Each is checked against the document.
- `index_terms` is the model's suggested path through the ICD-10-CM Alphabetic Index, in words (main term, then
  subterms). It's a hint for the code builder, which walks the official index itself (`ccc.refdata.index_lookup`) and
  may ignore it. It never contains a code.
- `speaker_role` is who said or wrote the words: the note's author, or the transcript turn's speaker (`physician`,
  `advanced_practice`, `nurse`, `dietitian`, `patient`, `family`, `other`). `author_role` is the role of the note's
  author (null for transcripts). Both come from the record, never from the model.
- `provider_documentation` is true only for a signed (or addendum) note whose author is a physician or advanced
  practice provider (nurse practitioner, physician assistant, certified nurse midwife). Nursing and dietitian notes,
  unsigned notes and every transcript turn are false: they are clinical indicators that can start a query and never
  carry a code by themselves (ICD-10-CM guidelines I.A.19, III.B). Guideline I.B.14 lets some details (BMI, pressure
  ulcer stage, coma scale) come from other clinicians when a provider documents the condition; that's the code
  builder's decision.
- `pregnancy.fetus` is the fetus the text names (`"1"`, `"2"`, `"A"`, `"B"`) or null. `pregnancy.gestational_age` is
  `{"weeks": 39, "days": 2}` when the document states it, else null.
- `section`: `chief_complaint`, `hpi`, `history`, `exam`, `results`, `assessment_plan`, `diagnoses`, `procedure`,
  `course`, `other`, or null.
- `path` is `llm` or `fallback`.

## Rejections

A span is dropped, and counted in its document's `rejected` list and the encounter's `counts`, when:

| reason | what happened |
| --- | --- |
| `not_verbatim` | the text isn't in the document, even allowing for differences in whitespace |
| `wrong_turn` | a transcript span isn't in the turn it names or in any other single turn |
| `code_in_output` | the concept, a qualifier, a cause or an index term contains something shaped like a code |
| `empty` | no text or no concept |

An enum field outside its list is cleared and the span kept; those are counted as `cleared_values`. Words the model
gives for `date_text`, `qualifiers`, `site`, `organism` or a cause that aren't in the document are cleared the same
way.

Whitespace runs match whitespace runs (notes wrap lines), and nothing else is forgiven: case, punctuation and word
order must match. When the text appears more than once, the first occurrence not already used by another span of the
same text is taken.

## The fallback

`fallback.py` finds terms from `lexicon.py` (conditions, symptoms and procedures, each with its Alphabetic Index path),
then sets the assertion from cue words in the same sentence (NegEx-style windows for "no", "denies", "negative for",
"ruled out", "without"; "possible", "suspected", "likely", "rule out", "versus"; "history of", "prior", "quit";
"mother", "father", "family history"), acuity and laterality from nearby words, causes from "due to" and "secondary
to", gestational age from "39 weeks 2 days", "39w2d" and "39+2", and the episode from the note's time against the
delivery time. Its spans carry one extra field, `family` (the lexicon's code family). It reads less than the model,
and the accuracy lab scores it on its own.

## Running it

`build/build_reader.py` runs path A over the five reference cases and the challenge set, then the accuracy lab
(`--reader-only` stops after path A; `--database --limit N` also reads the notes of other encounters in the
database). Encounters from the database load with `reader.from_db(csn, con)`.

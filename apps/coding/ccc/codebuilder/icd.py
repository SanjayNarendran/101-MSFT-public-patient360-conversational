"""From provider-documented facts to ICD-10-CM and ICD-10-PCS codes valid on the service date.

    build(ev, spans, ctx) -> {"dx": [...], "px": [...], "dropped": [...], "notes": [...]}

Every code comes from a walk of the Alphabetic Index (ccc.refdata.index_lookup) and the Tabular (children, 7th
characters, validity on the date), or from a structured row (outcome of delivery, weeks of gestation, newborn place of
birth, immunization, procedures), and cites the spans it rests on. The rules applied, each tied to a guideline rule in
the registry:

- GL-PROVIDER-DOCUMENTATION: only signed provider documentation codes (spans with provider_documentation).
- GL-UNCERTAIN-INPATIENT / GL-UNCERTAIN-OUTPATIENT: a 'possible' diagnosis is coded as established at an inpatient
  discharge and left out (its signs coded instead) in emergency, observation, outpatient and clinic settings.
- GL-ADDITIONAL-DIAGNOSES (I.B.5, I.B.6, Section III): signs integral to a coded diagnosis are left out.
- GL-CH1-SEVERE-SEPSIS, GL-CH9-HTN-HEART (and the CKD link), the "with" convention (I.A.15) for diabetes and CKD.
- GL-CH15-IN-CHILDBIRTH, GL-CH15-OUTCOME-OF-DELIVERY, GL-CH15-O80-ALONE, GL-CH15-MATERNAL-RECORD, GL-CH15-PDX-DELIVERY.
- GL-CH16-Z38, GL-CH21-BMI, GL-CH21-HISTORY, GL-POA and the outpatient first-listed rule.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from ccc import refdata

from . import lexicon as lx

SYMPTOM_SECTIONS = {"assessment", "assessment_plan", "impression", "diagnoses", "discharge_diagnoses", "preop_diagnoses",
                    "postop_diagnoses", "complications", "reason"}
FINDING_SECTIONS = SYMPTOM_SECTIONS | {"course", "mdm", "results"}
CONDITION_SECTIONS = SYMPTOM_SECTIONS | {"course", "procedure", "findings", "indications", "delivery_record", "header",
                                         "other", "plan"}
SUPPORT_SECTIONS = None  # any section supports a billed code

INPATIENT_SETTINGS = {"inpatient", "obstetric_inpatient", "newborn"}
OB_INTRAPARTUM = {"arrest_dilation", "arrest_descent", "prolonged_first_stage", "pph", "laceration", "chorioamnionitis",
                  "intrapartum_fever"}
OB_CONCEPTS = OB_INTRAPARTUM | {"preeclampsia", "hellp", "gestational_htn", "gdm"}

# I.B.5: signs and symptoms routinely associated with a diagnosis aren't coded with it. Hypoxemia isn't on any list:
# it isn't present in every pneumonia, so it is coded when documented (I.B.6).
INTEGRAL = {
    "pneumonia": {"fever", "cough", "lung_opacity", "dyspnea"},
    "sepsis": {"fever"}, "uti": {"fever"}, "pyelonephritis": {"fever"},
    "preeclampsia": {"headache", "edema", "hypertension"}, "gestational_htn": {"hypertension", "headache"},
    "heart_failure": {"dyspnea", "edema"}, "asthma": {"dyspnea", "cough"},
    "respiratory_failure": {"hypoxemia", "dyspnea"}, "chorioamnionitis": {"fever", "intrapartum_fever"},
}

CONCEPT_RULES = {
    "sepsis": "GL-CH1-SEVERE-SEPSIS", "severe_sepsis": "GL-CH1-SEVERE-SEPSIS", "septic_shock": "GL-CH1-SEVERE-SEPSIS",
    "hypertension": "GL-CH9-HTN-HEART", "respiratory_failure": "GL-CH10-RESP-FAILURE",
    "pressure_injury": "GL-CH12-PRESSURE-ULCER", "gdm": "GL-CH15-GDM", "preeclampsia": "GL-CH15-IN-CHILDBIRTH",
    "gestational_htn": "GL-CH15-IN-CHILDBIRTH", "tobacco_former": "GL-CH21-HISTORY", "obesity": "GL-CH21-BMI",
}


@dataclass
class Ctx:
    """What the builder needs to know about the encounter and the clocks."""
    csn: str
    setting: str
    service_date: dt.date
    as_of: object = None
    mode: str | None = None
    sex: str = "U"
    age: int | None = None
    admit: dt.datetime | None = None
    discharge: dt.datetime | None = None
    inpatient_order: dt.datetime | None = None
    delivery: dt.datetime | None = None
    delivered_here: bool = False
    newborn: bool = False
    ga_weeks: int | None = None
    plurality: int | None = None
    outcome: str | None = None
    method: str | None = None
    con: object = None
    notes: list = field(default_factory=list)

    @property
    def inpatient(self) -> bool:
        return self.setting in INPATIENT_SETTINGS

    @property
    def obstetric(self) -> bool:
        return self.setting == "obstetric_inpatient" or (self.delivered_here and not self.newborn)

    def kw(self) -> dict:
        out = {"con": self.con}
        if self.as_of is not None:
            out["as_of"] = self.as_of
        if self.mode:
            out["mode"] = self.mode
        return out


def ctx_from_evidence(ev: dict, service_date=None, as_of=None, mode=None, con=None) -> Ctx:
    d = ev.get("ob_delivery") or {}
    t = ev["times"]
    newborn = ev.get("setting") == "newborn"
    # The delivery is the mother's; a record filed on the baby's encounter (baby_csn) doesn't make the baby deliver.
    delivered_here = bool(d and d.get("csn") == ev["csn"] and d.get("delivery_ts") and not newborn
                          and d.get("baby_csn") != ev["csn"])
    return Ctx(csn=ev["csn"], setting=ev.get("setting") or "inpatient",
               service_date=service_date or t.get("service_date"), as_of=as_of, mode=mode, sex=ev.get("sex") or "U",
               age=ev.get("age"), admit=t.get("admit"), discharge=t.get("discharge"),
               inpatient_order=t.get("inpatient_order"), delivery=d.get("delivery_ts") if delivered_here else None,
               delivered_here=delivered_here, newborn=newborn,
               ga_weeks=d.get("ga_weeks"), plurality=d.get("plurality"), outcome=d.get("outcome"),
               method=d.get("method"), con=con)


# --- reference lookups --------------------------------------------------------------------------------------------------
def walk(path: list[str], ctx: Ctx) -> dict | None:
    try:
        return refdata.index_lookup(path, ctx.service_date, **ctx.kw())
    except Exception:  # noqa: BLE001 - a missing index term is a miss, not an error
        return None


def check(code: str, ctx: Ctx, family: str = "icd10cm") -> dict:
    return refdata.check(family, code, ctx.service_date, **ctx.kw())


def label_of(code: str, ctx: Ctx, family: str = "icd10cm") -> str:
    hit = refdata.lookup(family, code, ctx.service_date, **ctx.kw())
    return (hit or {}).get("label") or ""


def poa_exempt(code: str, ctx: Ctx) -> bool:
    hit = refdata.lookup("icd10cm", code, ctx.service_date, **ctx.kw())
    return bool(((hit or {}).get("extra") or {}).get("poa_exempt"))


def children(code: str, ctx: Ctx) -> list[dict]:
    c = check(code, ctx)
    return c.get("children") or []


def pick_child(code: str, ctx: Ctx, want: list[str], avoid: list[str] | None = None) -> str | None:
    """A billable child of a header code whose label contains every word in `want` (and none in `avoid`)."""
    kids = children(code, ctx)
    for k in kids:
        lab = (k.get("label") or "").lower()
        if all(w.lower() in lab for w in want) and not any(a.lower() in lab for a in avoid or []):
            return k["code"]
    return None


def best_child(code: str, ctx: Ctx, words: set[str], sides: list[str]) -> str | None:
    """The Tabular child whose label shares the most words with the provider's line (laterality must match); None when
    two children tie."""
    scored = []
    for k in children(code, ctx):
        lab = set(re.findall(r"[a-z]+", (k.get("label") or "").lower()))
        if sides and not all(sd in lab for sd in sides):
            continue
        if not sides and lab & {"right", "left", "bilateral"}:
            continue
        scored.append((len(lab & words), k["code"]))
    scored.sort(reverse=True)
    if not scored or (len(scored) > 1 and scored[0][0] == scored[1][0]):
        return None
    return scored[0][1]


def resolve(code: str | None, ctx: Ctx, want: list[str] | None = None, seventh: str | None = None) -> str | None:
    """A reportable code from an index answer: the code itself when billable, else a child chosen by label words, and
    a 7th character where the category requires one."""
    if not code:
        return None
    c = check(code, ctx)
    if c["valid"]:
        return c["code"]
    if seventh:
        rule = refdata.seventh_char_rule(code, ctx.service_date, **ctx.kw())
        if rule and rule.get("requires_seventh") and len(code) >= 3:
            base = code
            if want:
                kid = pick_child(code, ctx, want)
                if kid:
                    base = kid
            prefix = base.ljust(6, "X")[:6]
            cand = prefix + seventh
            if check(cand, ctx)["valid"]:
                return cand
            kid = pick_child(base, ctx, want or [])
            if kid and check(kid, ctx)["valid"]:
                return kid
    if want:
        kid = pick_child(code, ctx, want)
        if kid:
            return resolve(kid, ctx, want, seventh)
    return None


# --- facts per concept --------------------------------------------------------------------------------------------------
@dataclass
class Fact:
    concept: str
    spans: list = field(default_factory=list)
    qualifiers: set = field(default_factory=set)
    assertion: str | None = None
    first_ts: dt.datetime | None = None
    first_kind: str | None = None
    laterality: str | None = None
    organism: str | None = None
    stage: str | None = None
    due_to: set = field(default_factory=set)
    paths: set = field(default_factory=set)
    at_discharge: bool = False

    def has(self, *q: str) -> bool:
        return any(x in self.qualifiers for x in q)


def _note_time(sp: dict):
    t = (sp.get("timing") or {}).get("documented_ts") or sp.get("documented_ts")
    if isinstance(t, str):
        try:
            return dt.datetime.fromisoformat(t[:19])
        except ValueError:
            return None
    return t


def gather(spans: list[dict], ctx: Ctx, include_pending: bool = False) -> dict[str, Fact]:
    """Present (and, at an inpatient discharge, possible) provider-documented facts by concept. include_pending adds
    unsigned provider notes, for a draft to compare with a pended charge; those codes are marked pending."""
    facts: dict[str, Fact] = {}
    ruled_out: dict[str, tuple] = {}
    others: list[dict] = []
    for sp in spans:
        documented = sp.get("provider_documentation") or (include_pending and sp.get("pending_signature"))
        if not documented or sp.get("indicator"):
            # Diagnosis assignment rests on the provider's documentation (I.B.14); other clinicians' notes may only
            # supply the I.B.14 exceptions, read after the provider's facts below. Whether a diagnosis is clinically
            # valid is a separate question that signals and queries take up; it never adds or removes a code here.
            if not sp.get("indicator") and (sp.get("csn") in (None, ctx.csn)):
                others.append(sp)
            continue
        if sp.get("csn") and sp["csn"] != ctx.csn:
            continue  # another encounter's note
        if (sp.get("assertion") == "absent" and sp.get("kind", "condition") == "condition"
                and sp.get("concept") and not str(sp.get("concept")).startswith("index:")):
            key = _stmt_order(sp)
            if key > ruled_out.get(sp["concept"], (dt.datetime.min, -1)):
                ruled_out[sp["concept"]] = key
        c = lx.BY_ID.get(sp.get("concept"))
        if c is None and str(sp.get("concept") or "").startswith("index:") and sp.get("index"):
            c = lx.Concept(sp["concept"], r"$^", label=sp.get("text") or sp["concept"])  # a general Index lookup
        if c is None:
            continue
        sec = sp.get("section")
        allowed = SYMPTOM_SECTIONS if c.kind == "symptom" else FINDING_SECTIONS if c.kind == "finding" else None
        if allowed is not None and sec is not None and sec not in allowed:
            continue
        if c.kind == "condition" and sec is not None and sec not in CONDITION_SECTIONS and not c.chronic:
            continue
        if c.kind == "condition" and c.chronic and sec in ("family_history",):
            continue
        a = sp.get("assertion") or "present"
        if a in ("absent", "family"):
            continue
        if a == "historical" and c.kind != "status":
            continue
        f = facts.setdefault(c.cid, Fact(c.cid))
        norm = "present" if a in ("present", "historical") else a
        if f.assertion is None or norm == "present":
            f.assertion = norm
        f.spans.append(sp)
        f.qualifiers |= set(sp.get("qualifiers") or [])
        f.laterality = f.laterality or sp.get("laterality")
        f.organism = f.organism or sp.get("organism")
        f.stage = f.stage or sp.get("stage")
        f.due_to |= {d.get("concept") for d in sp.get("due_to") or [] if d.get("concept")}
        f.paths.add(sp.get("path") or "B")
        t = _note_time(sp)
        if t and (f.first_ts is None or t < f.first_ts):
            f.first_ts, f.first_kind = t, sp.get("note_kind")
        if sp.get("note_kind") == "discharge" or sec in ("discharge_diagnoses",):
            f.at_discharge = True
    _ib14_exceptions(facts, others)
    # 'possible' at discharge: the last provider statement decides (II.H applies to the diagnosis at discharge).
    for f in facts.values():
        if f.assertion == "possible":
            present = [s for s in f.spans if (s.get("assertion") or "present") == "present"]
            if present:
                f.assertion = "present"
    # A condition the provider rules out after documenting it ("AKI on CKD" on arrival, "No AKI" later) isn't coded.
    for cid, when in ruled_out.items():
        f = facts.get(cid)
        if f and when > max((_stmt_order(s) for s in f.spans), default=(dt.datetime.min, -1)):
            del facts[cid]
    return facts


# I.B.14: codes or code details that may come from clinicians other than the patient's provider, once the provider
# documents the associated diagnosis: BMI, depth of non-pressure chronic ulcers, pressure ulcer stage, coma scale,
# NIH stroke scale, social determinants of health, laterality, blood alcohol level and underimmunization status.
# SDOH and underimmunization need no provider diagnosis; the rest add detail to the provider's condition.
IB14_STANDALONE = {"sdoh", "underimmunization"}
IB14_DETAIL = {"pressure_injury": ("stage",), "ulcer": ("stage", "depth"), "stroke": ("nihss",),
               "coma": ("gcs",)}


def _ib14_exceptions(facts: dict, others: list[dict]) -> None:
    for sp in others:
        cid = sp.get("concept")
        if (sp.get("assertion") or "present") not in ("present",):
            continue
        if cid in IB14_STANDALONE:
            f = facts.setdefault(cid, Fact(cid, assertion="present"))
            f.spans.append({**sp, "ib14": True})
            f.paths.add(sp.get("path") or "B")
            continue
        f = facts.get(cid)
        if f is None:
            continue  # the provider hasn't documented the condition; another clinician's words can't add it
        if f.laterality is None and sp.get("laterality"):
            f.laterality = sp["laterality"]
            f.qualifiers.add("laterality_from_other_clinician")
        for attr in IB14_DETAIL.get(cid, ()):
            if getattr(f, attr, None) is None and sp.get(attr):
                setattr(f, attr, sp[attr])
                f.qualifiers.add(f"{attr}_from_other_clinician")


def _stmt_order(sp: dict) -> tuple:
    return (_note_time(sp) or dt.datetime.min, sp.get("start") or 0)


def support(spans: list[dict], ctx: Ctx) -> dict[str, list[dict]]:
    """Any provider mention (any section, present or possible) by concept, to check that a billed code has support."""
    out: dict[str, list[dict]] = {}
    for sp in spans:
        if not (sp.get("provider_documentation") or sp.get("pending_signature")) or sp.get("indicator"):
            continue
        if sp.get("csn") and sp["csn"] != ctx.csn:
            continue
        if (sp.get("assertion") or "present") in ("absent", "family"):
            continue
        out.setdefault(sp.get("concept"), []).append(sp)
    return out


# --- code construction --------------------------------------------------------------------------------------------------
def _code(code: str | None, ctx: Ctx, concept: str, fact: Fact | None, how: str, rule: str | None = None,
          path: list[str] | None = None) -> dict | None:
    if not code:
        return None
    c = check(code, ctx)
    if not c["valid"]:
        return None
    return {"code": c["code"], "label": c.get("label") or label_of(code, ctx), "concept": concept,
            "span_ids": [s["span_id"] for s in (fact.spans if fact else [])], "how": how, "index_path": path,
            "rule_id": rule or CONCEPT_RULES.get(concept) or "GL-PROVIDER-DOCUMENTATION",
            "paths": sorted(fact.paths) if fact else ["B"], "first_ts": fact.first_ts if fact else None,
            "first_kind": fact.first_kind if fact else None, "version_id": c.get("version_id")}


def _via(path: list[str], ctx: Ctx, concept: str, fact: Fact | None, want: list[str] | None = None,
         seventh: str | None = None, rule: str | None = None) -> dict | None:
    hit = walk(path, ctx)
    code = None
    if hit and hit.get("code"):
        code = resolve(hit["code"], ctx, want, seventh)
    return _code(code, ctx, concept, fact, "index", rule, path)


def _trimester(ctx: Ctx) -> str | None:
    w = ctx.ga_weeks
    if w is None:
        return None
    return "third trimester" if w >= 28 else "second trimester" if w >= 14 else "first trimester"


def _ob_episode_words(fact: Fact, ctx: Ctx) -> list[str]:
    """Which Chapter 15 subcategory the condition takes: in childbirth when she delivered this admission and the
    condition was present then, the puerperium when it began after delivery, else the trimester."""
    if ctx.delivered_here:
        # The puerperium only when the condition began after the birth: first written after delivery in a note other
        # than the discharge summary (which restates the whole stay), or called postpartum
        postpartum_words = any(re.search(r"\bpost-?partum\b|\bafter (?:the )?delivery\b", s.get("text") or "", re.I)
                               for s in fact.spans)
        if fact.first_ts and ctx.delivery and fact.first_ts > ctx.delivery and fact.concept not in OB_INTRAPARTUM \
                and (fact.first_kind != "discharge" or postpartum_words) \
                and not any((s.get("timing") or {}).get("episode") in ("antepartum", "intrapartum") for s in fact.spans):
            return ["puerperium"]
        return ["childbirth"]
    tri = _trimester(ctx)
    return [tri] if tri else ["unspecified trimester"]


INDEX_SKIP = ("O", "P", "Z", "V", "W", "X", "Y")


def index_code(fact: Fact, ctx: Ctx) -> list[dict]:
    """A code from a general Index lookup (facts.index_spans): complete it from the line's laterality, initial
    encounter for injuries, and keep it out of chapters the dedicated rules own."""
    present = [s for s in fact.spans if s.get("index") and (s.get("assertion") or "present") == "present"]
    sp = next(iter(present), None)
    if not sp:
        return []
    ix = sp["index"]
    code = ix["code"]
    if code.startswith(INDEX_SKIP) or (code.startswith("R") and ctx.inpatient):
        return []
    if code.startswith("R") and re.search(r"\bdue to\b|\bsecondary to\b|\bfrom\b", sp.get("text") or "", re.I):
        return []  # a sign explained by a documented cause (I.B.4-5): the cause is coded
    seventh = "A" if code[:1] in ("S", "T") else None
    full = code if check(code, ctx)["valid"] else None
    if full is None:
        kid = best_child(code, ctx, set(ix.get("words") or []), ix.get("sides") or [])
        full = resolve(kid or code, ctx, want=ix.get("sides") or [], seventh=seventh)
    out = _code(full, ctx, fact.concept, fact, "lookup", "GL-PROVIDER-DOCUMENTATION",
                path=(ix.get("path") or "").split(" > "))
    if out:
        onsets = {(s.get("timing") or {}).get("onset") for s in present}
        out["onset"] = "present_on_admission" if "present_on_admission" in onsets else \
            "after_admission" if onsets == {"after_admission"} else None
    return [out] if out else []


def codes_for(fact: Fact, facts: dict[str, Fact], ctx: Ctx, notes_text: str) -> list[dict]:
    c, f = fact.concept, fact
    if c.startswith("index:"):
        return index_code(f, ctx)
    out: list[dict | None] = []
    if c == "sepsis":
        org = f.organism or next((facts["pneumonia"].organism for _ in [0] if "pneumonia" in facts and
                                  facts["pneumonia"].organism), None)
        path = lx.ORGANISM_TERMS.get(org, {}).get("sepsis") if org else None
        out.append(_via(path, ctx, c, f) if path else None)
        if out[-1] is None:
            out[-1] = _via(["Sepsis"], ctx, c, f)
    elif c == "pneumonia":
        org = f.organism
        if org and lx.ORGANISM_TERMS.get(org, {}).get("pneumonia"):
            out.append(_via(lx.ORGANISM_TERMS[org]["pneumonia"], ctx, c, f))
        elif f.has("aspiration"):
            out.append(_via(["Pneumonia", "aspiration"], ctx, c, f))
        elif f.has("lobar"):
            out.append(_via(["Pneumonia", "lobar"], ctx, c, f))
        else:
            out.append(_via(["Pneumonia"], ctx, c, f))
    elif c == "encephalopathy":
        uncertain_type = f.has("qualifier_uncertain") and not ctx.inpatient and not any(
            "qualifier_uncertain" not in (s.get("qualifiers") or []) and re.search(r"metabolic|septic", s["text"], re.I)
            for s in f.spans)
        if f.has("metabolic", "septic") and not uncertain_type:
            out.append(_via(["Encephalopathy", "metabolic"], ctx, c, f))
        elif f.has("toxic"):
            out.append(_via(["Encephalopathy", "toxic"], ctx, c, f))
        elif f.has("hepatic"):
            out.append(_via(["Encephalopathy", "hepatic"], ctx, c, f))
        elif f.has("hypertensive"):
            out.append(_via(["Encephalopathy", "hypertensive"], ctx, c, f))
        else:
            out.append(_via(["Encephalopathy"], ctx, c, f))
    elif c == "aki":
        out.append(_code("N170", ctx, c, f, "tabular") if f.has("atn") else _via(["Injury", "kidney", "acute"], ctx, c, f))
    elif c == "renal_insufficiency":
        out.append(_via(["Insufficiency, insufficient", "renal (acute)"], ctx, c, f) or _code("N289", ctx, c, f, "tabular"))
    elif c == "ckd":
        st = (f.stage or "").lower()
        # N18.6 needs documented end-stage renal disease, or stage 5 requiring chronic dialysis (tabular note at N18.6)
        if f.has("esrd") or (st == "5" and f.has("dialysis")):
            out.append(_code("N186", ctx, c, f, "tabular"))
        elif st:
            out.append(_via(["Disease", "kidney", "chronic", f"stage {st}"], ctx, c, f))
        else:
            out.append(_via(["Disease", "kidney", "chronic"], ctx, c, f))
    elif c == "respiratory_failure":
        acute = f.has("acute_on_chronic") or f.has("acute")
        chronic = f.has("chronic") or f.has("acute_on_chronic")
        base = "J962" if (acute and chronic) else "J960" if acute else "J961" if chronic else "J969"
        # J96.x1 with hypoxia, J96.x2 with hypercapnia; both documented takes both codes (there is no J96.x3)
        kinds = [k for k, q in ((1, "hypoxic"), (2, "hypercapnic")) if f.has(q)] or [0]
        for kind in kinds:
            out.append(_code(f"{base}{kind}", ctx, c, f, "tabular"))
    elif c == "hypoxemia":
        out.append(_via(["Hypoxemia"], ctx, c, f))
    elif c == "asthma":
        sev = next((s for s in ("mild_intermittent", "mild_persistent", "moderate_persistent", "severe_persistent")
                    if f.has(s)), None)
        path = ["Asthma", sev.replace("_", " ")] if sev else ["Asthma"]
        hit = walk(path, ctx)
        code = (hit or {}).get("code")
        if code and f.has("exacerbation"):
            code = pick_child(code[:4] if len(code) > 4 else code, ctx, ["exacerbation"]) or code
        out.append(_code(resolve(code, ctx, ["uncomplicated"]) if code else None, ctx, c, f, "index", None, path))
    elif c == "diabetes_t2":
        added = False
        if f.has("hyperglycemia"):
            out.append(_via(["Diabetes, diabetic", "type 2", "with", "hyperglycemia"], ctx, c, f)); added = True
        if "ckd" in facts or f.has("ckd"):
            out.append(_via(["Diabetes, diabetic", "type 2", "with", "chronic kidney disease"], ctx, c, f,
                            rule="GL-PROVIDER-DOCUMENTATION")); added = True
        if f.has("hypoglycemia"):
            out.append(_code("E11649", ctx, c, f, "tabular")); added = True
        if f.has("neuropathy"):
            out.append(_via(["Diabetes, diabetic", "type 2", "with", "neuropathy"], ctx, c, f)); added = True
        if not added:
            out.append(_via(["Diabetes, diabetic", "type 2"], ctx, c, f))
    elif c == "diabetes_t1":
        if "ckd" in facts or f.has("ckd"):
            out.append(_via(["Diabetes, diabetic", "type 1", "with", "chronic kidney disease"], ctx, c, f)
                       or _code("E1022", ctx, c, f, "tabular"))
        else:
            out.append(_via(["Diabetes, diabetic", "type 1"], ctx, c, f))
    elif c == "hyperlipidemia":
        if re.search(r"hypercholesterolemia", " ".join(s["text"] for s in f.spans), re.I):
            out.append(_via(["Hypercholesterolemia"], ctx, c, f))
        else:
            out.append(_via(["Hyperlipemia"], ctx, c, f))
    elif c == "hypertension":
        if ctx.obstetric:
            return []  # Chapter 15 codes hypertension in pregnancy (O10-O16)
        ckd, hf = "ckd" in facts, "heart_failure" in facts
        st = (facts["ckd"].stage if ckd else "") or ""
        late = ckd and (st == "5" or facts["ckd"].has("esrd"))
        if ckd and hf:
            out.append(_code("I132" if late else "I130", ctx, c, f, "tabular", "GL-CH9-HTN-HEART"))
        elif ckd:
            out.append(_code("I120" if late else "I129", ctx, c, f, "tabular", "GL-CH9-HTN-HEART"))
        elif hf:
            out.append(_code("I110", ctx, c, f, "tabular", "GL-CH9-HTN-HEART"))
        else:
            out.append(_via(["Hypertension"], ctx, c, f))
    elif c == "heart_failure":
        t = "combined" if f.has("combined") or (f.has("systolic") and f.has("diastolic")) else \
            "systolic" if f.has("systolic") else "diastolic" if f.has("diastolic") else None
        a = "acute_on_chronic" if f.has("acute_on_chronic") or (f.has("acute") and f.has("chronic")) else \
            "acute" if f.has("acute") else "chronic" if f.has("chronic") else None
        base = {"systolic": "I502", "diastolic": "I503", "combined": "I504"}.get(t)
        code = (base + {"acute": "1", "chronic": "2", "acute_on_chronic": "3"}.get(a, "0")) if base else "I509"
        out.append(_code(code, ctx, c, f, "tabular"))
    elif c == "hyponatremia":
        out.append(_via(["Hyponatremia"], ctx, c, f))
    elif c == "malnutrition":
        sev = "severe" if f.has("severe") else "moderate" if f.has("moderate") else "mild" if f.has("mild") else None
        out.append(_via(["Malnutrition", "degree", sev] if sev and sev != "severe" else
                        ["Malnutrition", "severe"] if sev == "severe" else ["Malnutrition"], ctx, c, f))
    elif c == "obesity":
        cls = "3" if f.has("class3") else "2" if f.has("class2") else "1" if f.has("class1") else None
        if cls:
            out.append(_via(["Obesity", "class", cls], ctx, c, f))
        elif f.has("morbid"):
            out.append(_via(["Obesity", "morbid"], ctx, c, f) or _code("E6601", ctx, c, f, "tabular"))
        else:
            out.append(_via(["Obesity"], ctx, c, f))
    elif c == "tobacco_current":
        txt = notes_text.lower()
        if re.search(r"\bpacks?\b|\bcigarettes?\b|\bppd\b", txt):
            out.append(_via(["Dependence", "drug NEC", "nicotine", "cigarettes"], ctx, c, f))
        else:
            out.append(_via(["Dependence", "drug NEC", "nicotine"], ctx, c, f))
    elif c == "tobacco_former":
        out.append(_via(["History", "personal", "nicotine dependence"], ctx, c, f, rule="GL-CH21-HISTORY"))
    elif c == "lung_cancer_history":
        out.append(_code("Z85118", ctx, c, f, "index", rule="GL-CH21-HISTORY",
                         path=["History", "personal", "malignant neoplasm", "bronchus"]))
    elif c == "chemo_history":
        out.append(_code("Z9221", ctx, c, f, "index", rule="GL-CH21-HISTORY",
                         path=["History", "personal", "chemotherapy for neoplastic condition"]))
    elif c == "meniscus_tear":
        side = "medial" if f.has("medial") else "lateral" if f.has("lateral") else None
        kind = "complex" if f.has("complex") else "bucket-handle" if f.has("bucket_handle") else \
            "peripheral" if f.has("peripheral") else None
        lat = {"right": "right knee", "left": "left knee"}.get(f.laterality or "", "unspecified knee")
        if f.has("old"):
            out.append(_via(["Derangement", "knee", "meniscus", "due to old tear"], ctx, c, f, want=[lat]))
        else:
            path = ["Tear, torn", "meniscus", side] + ([kind] if kind else []) if side else ["Tear, torn", "meniscus"]
            out.append(_via(path, ctx, c, f, want=[lat], seventh="A"))
    elif c == "chondromalacia":
        lat = {"right": "right", "left": "left"}.get(f.laterality or "", "unspecified")
        if f.has("patella") and not f.has("knee"):
            out.append(_via(["Chondromalacia", "patella"], ctx, c, f, want=[lat]))
        else:
            out.append(_via(["Chondromalacia", "knee"], ctx, c, f, want=[f"{lat} knee"]))
    elif c == "preeclampsia":
        ep = _ob_episode_words(f, ctx)
        if f.has("superimposed") or ("hypertension" in facts and facts["hypertension"].assertion == "present"):
            # O11 (pre-existing hypertension with pre-eclampsia) has Excludes1 for O14 and asks for an O10 code too
            return [x for x in (_ob_child(["Hypertension, hypertensive", "complicating pregnancy", "pre-existing",
                                           "with pre-eclampsia"], "O11", ep, ctx, c, f),
                                _ob_child(["Hypertension, hypertensive", "complicating pregnancy", "pre-existing",
                                           "essential"], "O1001", ep, ctx, c, f)) if x]
        if f.has("hellp"):
            hit = walk(["Pre-eclampsia", "with hemolysis, elevated liver enzymes and low platelet count"], ctx)
        elif f.has("severe"):
            hit = walk(["Pre-eclampsia", "severe"], ctx)
        elif f.has("mild"):
            hit = walk(["Pre-eclampsia", "mild"], ctx) or {"code": "O140"}
        else:
            hit = walk(["Pre-eclampsia"], ctx)
        code = (hit or {}).get("code")
        if code:
            code = pick_child(code, ctx, ep) or (code if check(code, ctx)["valid"] else None)
        out.append(_code(code, ctx, c, f, "index", "GL-CH15-IN-CHILDBIRTH",
                         ["Pre-eclampsia", "severe" if f.has("severe") else ""] + ep))
    elif c == "gestational_htn":
        ep = _ob_episode_words(f, ctx)
        hit = walk(["Hypertension", "gestational"], ctx)
        code = (hit or {}).get("code")
        out.append(_code(pick_child(code, ctx, ep) if code else None, ctx, c, f, "index", "GL-CH15-IN-CHILDBIRTH"))
    elif c == "gdm":
        ep = _ob_episode_words(f, ctx)
        place = "childbirth" if ep == ["childbirth"] else "puerperium" if ep == ["puerperium"] else "pregnancy"
        ctrl = "diet" if f.has("diet") else "insulin" if f.has("insulin") else "oral" if f.has("oral") else "unspecified"
        stem = {"pregnancy": "O2441", "childbirth": "O2442", "puerperium": "O2443"}[place]
        out.append(_code(stem + {"diet": "0", "insulin": "4", "oral": "5", "unspecified": "9"}[ctrl], ctx, c, f, "tabular",
                         "GL-CH15-GDM"))
    elif c == "arrest_dilation":
        out.append(_via(["Labor", "arrested active phase"], ctx, c, f))
    elif c == "arrest_descent":
        out.append(_via(["Delivery", "complicated by", "prolonged labor", "second stage"], ctx, c, f))
    elif c == "prolonged_first_stage":
        out.append(_via(["Delivery", "complicated by", "prolonged labor", "first stage"], ctx, c, f))
    elif c == "pph":
        if f.has("retained"):
            out.append(_via(["Hemorrhage, hemorrhagic", "postpartum NEC", "retained placenta"], ctx, c, f))
        elif f.has("delayed"):
            out.append(_via(["Hemorrhage, hemorrhagic", "postpartum NEC", "delayed or secondary"], ctx, c, f))
        else:
            out.append(_via(["Hemorrhage, hemorrhagic", "postpartum NEC"], ctx, c, f))
    elif c == "chorioamnionitis":
        tri = _trimester(ctx) or "third trimester"
        out.append(_via(["Chorioamnionitis"], ctx, c, f, want=[tri], seventh="0"))
    elif c == "intrapartum_fever":
        out.append(_code("O752", ctx, c, f, "tabular"))
    elif c == "laceration":
        deg = next((d for d in ("d4", "d3", "d2", "d1") if f.has(d)), None)
        word = {"d1": "first degree", "d2": "second degree", "d3": "third degree", "d4": "fourth degree"}.get(deg)
        if word:
            hit = walk(["Delivery", "complicated by", "laceration", "perineum, perineal", word], ctx)
            code = (hit or {}).get("code")
            out.append(_code(resolve(code, ctx, ["unspecified"]) if code else None, ctx, c, f, "index"))
    elif c == "anemia":
        blood = f.has("blood_loss")
        if re.search(r"\banemia (?:of|in|due to|from|with|secondary to) (?:chronic kidney disease|CKD|chronic renal)",
                     " ".join(s["text"] for s in f.spans), re.I):
            # Anemia in chronic kidney disease, D63.1 (code first the stage of the kidney disease)
            out.append(_code("D631", ctx, c, f, "index", path=["Anemia", "in (due to) (with)", "chronic kidney disease"]))
        elif ctx.obstetric and (f.has("postpartum") or (ctx.delivery and f.first_ts and f.first_ts > ctx.delivery)):
            out.append(_via(["Anemia", "postpartum"], ctx, c, f))
            if blood:
                out.append(_via(["Anemia", "blood loss", "acute"], ctx, c, f))
        elif blood:
            out.append(_via(["Anemia", "blood loss", "acute"] if f.has("acute") or "post" in " ".join(
                s["text"].lower() for s in f.spans) else ["Anemia", "blood loss"], ctx, c, f))
        else:
            out.append(_via(["Anemia"], ctx, c, f))
    elif c == "fever":
        out.append(_via(["Fever"], ctx, c, f))
    elif c == "cough":
        out.append(_via(["Cough", "acute"], ctx, c, f) if f.has("acute") else
                   _via(["Cough", "chronic"], ctx, c, f) if f.has("chronic") else _via(["Cough"], ctx, c, f))
    elif c == "lung_opacity":
        out.append(_via(["Abnormal, abnormality, abnormalities", "diagnostic imaging", "lung"], ctx, c, f))
    elif c == "dyspnea":
        out.append(_via(["Dyspnea", "shortness of breath"], ctx, c, f))
    elif c == "headache":
        out.append(_via(["Headache"], ctx, c, f))
    elif c == "edema":
        out.append(_via(["Edema, edematous", "localized"], ctx, c, f))
    elif c in ("uti",):
        out.append(_via(["Infection, infected, infective", "urinary (tract)"], ctx, c, f))
    elif c in ("pyelonephritis",):
        out.append(_via(["Pyelonephritis", "acute"], ctx, c, f))
    elif c == "septic_shock":
        out.append(_via(["Sepsis", "with", "organ dysfunction", "with septic shock"], ctx, c, f,
                        rule="GL-CH1-SEVERE-SEPSIS"))
    elif c == "severe_sepsis":
        out.append(_via(["Sepsis", "severe"], ctx, c, f, rule="GL-CH1-SEVERE-SEPSIS"))
    return [x for x in out if x]


def _ob_child(path: list[str], stem: str, ep: list[str], ctx: Ctx, concept: str, fact: Fact) -> dict | None:
    """A Chapter 15 code by its Index path, completed with the episode (trimester, childbirth or puerperium)."""
    hit = walk(path, ctx)
    start = (hit or {}).get("code") or stem
    code = None
    # The episode can sit beside the Index code rather than under it (O10.01- pregnancy, O10.02 childbirth, O10.03
    # puerperium), so the parent category is tried too
    for cand in dict.fromkeys([start, start[:4], stem, stem[:4]]):
        if len(cand) < 3:
            continue
        code = pick_child(cand, ctx, ep)
        if code:
            break
    if code is None and check(start, ctx)["valid"]:
        code = start
    return _code(code, ctx, concept, fact, "index", "GL-CH15-IN-CHILDBIRTH", path + ep)


# --- the builder ----------------------------------------------------------------------------------------------------------
def build(ev: dict, spans: list[dict], ctx: Ctx, signals: list[dict] | None = None,
          include_pending: bool = False) -> dict:
    """ICD-10-CM codes for the encounter's setting and date, with POA and sequencing, and ICD-10-PCS procedures.

    include_pending reads unsigned provider notes too (a draft compared with a pended charge); every code that rests
    only on them is marked pending and never becomes a correction until the note is signed."""
    facts = gather(spans, ctx, include_pending=include_pending)
    notes_text = "\n".join(n["text"] for n in ev["notes"] if n.get("provider_documentation") or
                           (include_pending and n.get("pending_signature")))
    dropped: list[dict] = []
    # Uncertain diagnoses: inpatient discharge codes them (II.H); other settings code what is certain (IV.H).
    final_notes = _discharge_notes(ev, include_pending)
    for cid, f in list(facts.items()):
        if f.assertion == "possible":
            if ctx.inpatient:
                # II.H and III.C: coded as if established only when still uncertain at the time of discharge (the
                # discharge summary, or the last provider note when there is none)
                if final_notes and not any(s.get("note_id") in final_notes for s in f.spans) and not ctx.newborn:
                    dropped.append({"concept": cid, "reason": "uncertain_not_at_discharge",
                                    "rule_id": "GL-UNCERTAIN-INPATIENT", "span_ids": [s["span_id"] for s in f.spans]})
                    del facts[cid]
                    continue
                f.assertion = "present"
                f.qualifiers.add("coded_as_established")
            else:
                dropped.append({"concept": cid, "reason": "uncertain_outpatient", "rule_id": "GL-UNCERTAIN-OUTPATIENT",
                                "span_ids": [s["span_id"] for s in f.spans]})
                del facts[cid]
    if "hellp" in facts:
        h = facts.pop("hellp")
        p = facts.setdefault("preeclampsia", Fact("preeclampsia", assertion="present"))
        p.spans += h.spans
        p.qualifiers |= {"hellp", "severe"}
        p.paths |= h.paths
        p.first_ts = min([t for t in (p.first_ts, h.first_ts) if t], default=None)
    if ctx.newborn:
        for cid in list(facts):
            if cid in OB_CONCEPTS:
                dropped.append({"concept": cid, "reason": "maternal_record_only", "rule_id": "GL-CH15-MATERNAL-RECORD"})
                del facts[cid]
    # Septic shock: the systemic infection is coded first, then R65.21 (I.C.1.d.2)
    if "septic_shock" in facts and "sepsis" not in facts and facts["septic_shock"].assertion == "present":
        sh = facts["septic_shock"]
        facts["sepsis"] = Fact("sepsis", assertion="present", spans=list(sh.spans), paths=set(sh.paths),
                               first_ts=sh.first_ts, first_kind=sh.first_kind)
    # Severe sepsis: the provider links organ dysfunction to the sepsis (I.C.1.d.1.a(iv)).
    if "sepsis" in facts:
        f = facts["sepsis"]
        linked = f.has("organ_dysfunction") or any(
            "sepsis" in facts[o].due_to or facts[o].has("septic") for o in ("encephalopathy", "aki", "respiratory_failure")
            if o in facts)
        if linked and "septic_shock" not in facts and "severe_sepsis" not in facts:
            sp = [s for o in ("encephalopathy", "aki", "respiratory_failure") if o in facts
                  for s in facts[o].spans if "sepsis" in {d.get("concept") for d in s.get("due_to") or []}]
            sp += [s for s in f.spans if "organ_dysfunction" in (s.get("qualifiers") or [])]
            ss = Fact("severe_sepsis", spans=sp, paths=set(s.get("path") or "B" for s in sp) or {"B"},
                      first_ts=min((t for t in (_note_time(s) for s in sp) if t), default=f.first_ts),
                      first_kind=f.first_kind)
            facts["severe_sepsis"] = ss
    # I.B.5: signs integral to a coded diagnosis.
    for d, syms in INTEGRAL.items():
        if d in facts and facts[d].assertion == "present":
            for s in syms:
                if s in facts:
                    dropped.append({"concept": s, "reason": "integral", "to": d, "rule_id": "GL-ADDITIONAL-DIAGNOSES",
                                    "span_ids": [x["span_id"] for x in facts[s].spans]})
                    del facts[s]
    # Hypertension in a pregnancy is coded in Chapter 15; sepsis words in an OB note don't make an obstetric sepsis here.
    dx: list[dict] = []
    for cid, f in sorted(facts.items(), key=lambda kv: kv[0].startswith("index:")):
        for code in codes_for(f, facts, ctx, notes_text):
            same = next((x for x in dx if x["code"][:3] == code["code"][:3]), None)
            if code["how"] == "lookup" and same is not None:
                if same.get("how") == "lookup" and _vaguer(same, code):
                    dx[dx.index(same)] = code  # the more specific statement wins
                continue  # the dedicated rules already coded this category
            if not any(x["code"] == code["code"] for x in dx):
                dx.append(code)
    chapters = {_chapter(x["code"]) for x in dx if x.get("how") != "lookup" or not _unspecified(x)}
    dx = [x for x in dx if not (x.get("how") == "lookup" and _unspecified(x) and
                                sum(1 for y in dx if _chapter(y["code"]) == _chapter(x["code"]) and y is not x) and
                                _chapter(x["code"]) in chapters)]
    dx += structured_dx(ev, ctx, dx)
    dx += long_term_drugs(ev, ctx, dx, include_pending)
    dx += history_codes(ev, ctx, dx)
    if not ctx.inpatient and ev.get("setting") == "clinic":
        dx = resolved_followup(ev, ctx, dx, spans)
        dx = office_assessed(ev, dx)
    dx += bmi_codes(ev, ctx, dx, facts)
    for c in dx:
        sp = [s for s in spans if s["span_id"] in set(c.get("span_ids") or [])]
        c["pending"] = bool(c.pop("from_draft", False)) or (bool(sp) and all(
            s.get("pending_signature") and not s.get("provider_documentation") for s in sp))
    texts = {n["note_id"]: n.get("text") or "" for n in ev.get("notes") or []}
    by_concept: dict[str, list] = {}
    for cid, f in facts.items():
        by_concept.setdefault(cid, []).extend({**sp, "sentence": _sentence_around(texts.get(sp.get("note_id")), sp)}
                                              for sp in f.spans)
    assign_poa(dx, ctx, signals, by_concept)
    dx = sequence(dx, ev, ctx, facts)
    px = procedures(ev, ctx)
    return {"dx": dx, "px": px, "dropped": dropped, "facts": {k: _fact_view(v) for k, v in facts.items()}}


SENTENCE_END = re.compile(r"(?<!\b[A-Z])(?<!\bDr)(?<!\bvs)\.\s+(?=[A-Z(])|\n\s*\n|\n(?=\s*(?:\d+[.)]|[-*])\s)")


def _sentence_around(text: str | None, sp: dict) -> str:
    """The whole sentence around a span (POA words often sit beside the diagnosis, past the clause). An initial's
    period ("E. coli") and a wrapped line don't end a sentence."""
    if not text or not isinstance(sp.get("start"), int):
        return sp.get("text") or ""
    i, j = sp["start"], sp.get("end") or sp["start"]
    a = max((m.end() for m in SENTENCE_END.finditer(text, 0, i)), default=0)
    m = SENTENCE_END.search(text, j)
    b = m.start() + 1 if m else len(text)
    return text[a:b]


def _discharge_notes(ev: dict, include_pending: bool = False) -> set:
    """The notes that state the diagnoses at discharge: the discharge summary, else the last provider note."""
    prov = [n for n in ev.get("notes") or [] if n.get("provider_documentation") or
            (include_pending and n.get("pending_signature"))]
    if not prov or not (ev.get("times") or {}).get("discharge"):
        return set()
    dis = {n["note_id"] for n in prov if n.get("kind") == "discharge"}
    if dis:
        return dis
    last = max(prov, key=lambda n: n.get("service_from") or n.get("signed_ts") or dt.datetime.min)
    return {last["note_id"]}


def _unspecified(c: dict) -> bool:
    return "unspecified" in (c.get("label") or "").lower()


def _vaguer(a: dict, b: dict) -> bool:
    """True when code a says less than code b (unspecified against specified, or a shorter code)."""
    return (_unspecified(a) and not _unspecified(b)) or (_unspecified(a) == _unspecified(b) and len(a["code"]) < len(b["code"]))


def _chapter(code: str) -> str:
    return "ST" if code[:1] in "ST" else code[:1]


def _fact_view(f: Fact) -> dict:
    return {"concept": f.concept, "assertion": f.assertion, "qualifiers": sorted(f.qualifiers),
            "laterality": f.laterality, "organism": f.organism, "stage": f.stage, "due_to": sorted(f.due_to),
            "first_ts": f.first_ts, "span_ids": [s["span_id"] for s in f.spans], "paths": sorted(f.paths)}


def structured_dx(ev: dict, ctx: Ctx, have: list[dict]) -> list[dict]:
    """Codes that rest on structured rows: outcome of delivery (Z37), weeks of gestation (Z3A), the newborn's place
    and method of birth (Z38), and immunization (Z23)."""
    out = []
    codes = {c["code"] for c in have}
    d = ev.get("ob_delivery") or {}

    def add(code, concept, rule, why, ref):
        if code and code not in codes:
            c = check(code, ctx)
            if c["valid"]:
                out.append({"code": c["code"], "label": c.get("label"), "concept": concept, "span_ids": [], "how": "structured",
                            "rule_id": rule, "paths": ["B"], "first_ts": None, "first_kind": None, "evidence_ref": ref,
                            "why": why, "version_id": c.get("version_id")})
                codes.add(c["code"])

    if ctx.delivered_here:
        n = int(d.get("plurality") or 1)
        live = (d.get("outcome") or "live_birth").startswith("live")
        word = {1: "single", 2: "twins", 3: "triplets", 4: "quadruplets", 5: "quintuplets"}.get(n, "single")
        hit = walk(["Outcome of delivery", f"{word} NEC" if n == 1 else word, "liveborn" if live else "stillborn"], ctx) \
            or walk(["Outcome of delivery", word, "liveborn" if live else "stillborn"], ctx)
        add((hit or {}).get("code"), "outcome_of_delivery", "GL-CH15-OUTCOME-OF-DELIVERY",
            f"{word} {'liveborn' if live else 'stillborn'} at delivery", f"ob_delivery:{ev['csn']}")
        w = d.get("ga_weeks")
        if w:
            w = int(w)
            if 8 <= w <= 42:
                hit = walk(["Pregnancy", "weeks of gestation", f"{w} weeks"], ctx)
                add((hit or {}).get("code"), "weeks_of_gestation", "GL-PROVIDER-DOCUMENTATION",
                    f"{w} completed weeks at delivery", f"ob_delivery:{ev['csn']}")
    if ctx.newborn:
        m = ev.get("mother_delivery") or (d if d.get("baby_csn") == ev["csn"] else {})
        n = int(m.get("plurality") or _plurality_in_notes(ev) or 1)
        method = m.get("method") or _birth_method_in_notes(ev) or ""
        ces = "cesarean" in method
        # Z38.0- singleton, Z38.3- twin (0 vaginal, 1 cesarean); Z38.6- other multiples in pairs: triplet 61/62,
        # quadruplet 63/64, quintuplet 65/66, other 68/69 (vaginal, cesarean)
        if n == 1:
            z38 = "Z3801" if ces else "Z3800"
        elif n == 2:
            z38 = "Z3831" if ces else "Z3830"
        else:
            z38 = {3: ("Z3861", "Z3862"), 4: ("Z3863", "Z3864"), 5: ("Z3865", "Z3866")}.get(n, ("Z3868", "Z3869"))[int(ces)]
        add(z38, "newborn_birth", "GL-CH16-Z38",
            f"{'single' if n == 1 else 'multiple'} liveborn, born in hospital, {'cesarean' if ces else 'vaginal'}",
            f"ob_delivery:{m.get('csn') or ev.get('links', {}).get('mother_csn')}" if m else "note")
        for code, why in prematurity(ev, m, ctx):
            add(code, "prematurity", "GL-CH16-PREMATURITY", why, "note")
        if _ruled_out_infection(ev) and not any(c["code"][:1] in "AP" and c["code"][:3] in ("P36", "P39", "A41", "A40")
                                                for c in have):
            add("Z051", "observation_ruled_out", "GL-CH16-Z05", "evaluated for a suspected infection that was ruled out",
                "note")
    vax = next((r for r in ev.get("mar") or [] if re.search(r"\bvaccine\b", r.get("drug") or "", re.I)), None)
    if vax:
        add("Z23", "immunization", "GL-PROVIDER-DOCUMENTATION", "vaccine given during the stay",
            f"mar:{vax['drug']}@{vax['ts']:%Y-%m-%dT%H:%M:%S}" if hasattr(vax.get("ts"), "strftime") else "mar")
    elif _vaccine_in_notes(ev):
        add("Z23", "immunization", "GL-PROVIDER-DOCUMENTATION", "vaccine given during the stay, per the notes", "note")
    return out


def _sentences_of(ev: dict, provider_only: bool = False):
    for n in ev.get("notes") or []:
        if provider_only and not n.get("provider_documentation"):
            continue
        for sent in re.split(r"(?<=[.!?])\s+|\n\s*\n", n.get("text") or ""):
            yield n, sent


NOT_DONE = re.compile(r"\b(?:not|declined|deferred|refused|held|without|no)\b", re.I)


def _birth_method_in_notes(ev: dict) -> str | None:
    for _, sent in _sentences_of(ev):
        m = re.search(r"\b(?:born|delivered|delivery|birth)\b[^.\n]{0,80}?\b(cesarean|c-section|caesarean|"
                      r"vaginal(?:ly)?|NSVD|SVD|vacuum|forceps)\b|\b(cesarean|c-section|NSVD|SVD|vaginal)\b[^.\n]{0,30}"
                      r"\b(?:delivery|birth)\b", sent, re.I)
        if m:
            word = (m.group(1) or m.group(2) or "").lower()
            return "cesarean" if word in ("cesarean", "c-section", "caesarean") else "vaginal"
    return None


def _plurality_in_notes(ev: dict) -> int | None:
    for _, sent in _sentences_of(ev):
        if re.search(r"\b(?:twin|di-?di|mo-?di|mono-?di)\b", sent, re.I):
            return 2
        if re.search(r"\btriplet", sent, re.I):
            return 3
    return None


def _vaccine_in_notes(ev: dict) -> bool:
    for n, sent in _sentences_of(ev):
        m = re.search(r"\b(?:vaccine|vaccination|immunization)s?\b[^.\n]{0,40}\b(?:given|administered|received)\b|"
                      r"\b(?:given|administered|received)\b[^.\n]{0,40}\b(?:vaccine|vaccination|immunization)\b",
                      sent, re.I)
        if m and not NOT_DONE.search(sent[:m.end()]):
            return True
    return False


def _ruled_out_infection(ev: dict) -> bool:
    for _, sent in _sentences_of(ev, provider_only=True):
        if re.search(r"\b(?:sepsis|infection|chorioamnionitis exposure)\b[^.\n]{0,30}\bruled out\b|"
                     r"\brule[sd]? out (?:sepsis|infection)\b[^.\n]{0,40}\b(?:negative|no growth)\b", sent, re.I):
            return True
    return False


def prematurity(ev: dict, d: dict, ctx: Ctx) -> list[tuple[str, str]]:
    """P07 codes (I.C.16.d): only when a provider documents prematurity, then from the recorded birth weight (first)
    and gestational age."""
    documented = False
    for _, sent in _sentences_of(ev, provider_only=True):
        m = re.search(r"\b(?:preterm|premature|prematurity)\b", sent, re.I)
        if m and not re.search(r"\b(?:not|no|non)\b[^.\n]{0,12}$", sent[:m.start()], re.I) and \
                not re.search(r"preterm labor", sent[m.start():m.end() + 7], re.I):
            documented = True
            break
    if not documented:
        return []
    weeks = d.get("ga_weeks")
    grams = d.get("birth_weight_g")
    text = "\n".join(n.get("text") or "" for n in ev.get("notes") or [])
    if not weeks:
        m = re.search(r"\b([2-4]\d)\s*(?:\d/7\s*)?(?:weeks?|wks?)\b|\b([2-4]\d)w\d?d?\b", text, re.I)
        weeks = int(m.group(1) or m.group(2)) if m else None
    if not grams:
        m = re.search(r"\b(?:BW|birth ?weight)\b[^0-9]{0,15}(\d,?\d{3}|\d{3})\s*(?:g|grams)\b", text, re.I)
        grams = int(m.group(1).replace(",", "")) if m else None
    out = []
    if grams and grams < 2500:
        if grams < 1000:
            code = "P0701" if grams < 500 else "P0702" if grams < 750 else "P0703"
        else:
            code = {1: "P0714", 2: "P0715", 3: "P0716", 4: "P0717"}.get((grams - 1000) // 250 + 1, "P0718") \
                if grams < 2000 else "P0718"
        out.append((code, f"birth weight {grams} g"))
    if weeks and int(weeks) < 37:
        w = int(weeks)
        code = ("P0721" if w < 23 else f"P072{w - 21}") if w < 28 else f"P073{w - 27}"
        out.append((code, f"{w} completed weeks of gestation"))
    return out


TAKES = re.compile(r"\b(?:takes|taking|continue[sd]?|on|remains on|maintained on)\b", re.I)


def _med_blocks(n: dict, inpatient: bool):
    """Where a note names the patient's current medicines: the home medication list (inpatient), and for an office
    visit also the sentences that say she takes or continues a drug (I.C.4.a.3 asks for Z79.84 and Z79.4 from them)."""
    m = re.search(r"\n(?:MEDICATIONS(?: PRIOR TO ADMISSION)?|HOME MEDICATIONS|CURRENT MEDICATIONS)\s*\n(.{0,800}?)\n\s*\n",
                  n["text"], re.S)
    if m:
        yield m.start(1), m.group(1)
    if not inpatient:
        for sm in re.finditer(r"[^.\n]+[.\n]", n["text"]):
            if TAKES.search(sm.group(0)) and not re.search(r"\bstop(?:ped)?\b|\bdiscontinu|\bhold\b|\bnot taking\b",
                                                          sm.group(0), re.I):
                yield sm.start(), sm.group(0)


# Personal history and sequelae a provider states in the history: a cancer treated with no active disease (Z85,
# I.C.2.d), a stroke without residual deficits (Z86.73) and a stroke's lasting deficit (I69, I.C.9.d).
CANCER_SITE = {"breast": "Z853", "colon": "Z85038", "colorectal": "Z85038", "rectal": "Z85048", "lung": "Z85118",
               "prostate": "Z8546", "bladder": "Z8551", "kidney": "Z85528", "thyroid": "Z85850", "ovarian": "Z8543",
               "uterine": "Z8542", "endometrial": "Z8542", "cervical": "Z8541", "melanoma": "Z85820"}
CANCER_PAST = re.compile(r"\b(?:in|since) (?:19|20)\d\d\b|\btreated\b|\bno (?:recurrence|active disease|evidence of "
                         r"disease)\b|\bhistory of\b|\bin remission\b|\bresected\b|\bsurvivor\b", re.I)
CANCER_NOW = re.compile(r"\bmetastatic\b|\bon (?:chemotherapy|immunotherapy|radiation)\b|\breceiving\b|\bactive "
                        r"(?:cancer|disease)\b(?! on)|\bnewly diagnosed\b", re.I)
CANCER = re.compile(r"\b(breast|colon|colorectal|rectal|lung|prostate|bladder|kidney|thyroid|ovarian|uterine|"
                    r"endometrial|cervical) (?:cancer|carcinoma|adenocarcinoma)\b|\b(melanoma)\b", re.I)
STROKE_DEFICIT = re.compile(r"\bstroke\b[^.\n]{0,60}\b(?:residual|with|after|since)\b[^.\n]{0,30}\bmemory deficit\b|"
                            r"\bmemory deficit\b[^.\n]{0,40}\b(?:after|since|from|following)\b[^.\n]{0,40}\bstroke\b",
                            re.I)
STROKE_PRIOR = re.compile(r"\b(?:his|her|a|the)? ?(?:prior|previous|old|remote) (?:ischemic )?(?:stroke|CVA|cerebral "
                          r"infarction)\b|\bhistory of (?:ischemic )?(?:stroke|CVA|cerebral infarction)\b", re.I)
STROKE_NO_DEFICIT = re.compile(r"\b(?:stroke|TIA|transient ischemic attack)\b[^.\n]{0,40}\bwithout (?:any )?"
                               r"(?:residual|lasting) (?:deficits?|effects?)\b", re.I)


def history_codes(ev: dict, ctx: Ctx, have: list[dict]) -> list[dict]:
    if ctx.newborn:
        return []
    codes = {c["code"] for c in have}
    found: dict[str, dict] = {}
    for n in ev["notes"]:
        if not n.get("provider_documentation") or (n.get("csn") and n["csn"] != ctx.csn):
            continue
        text = n.get("text") or ""
        for sm in re.finditer(r"[^.\n]+(?:\.[^.\n]+)*?[.\n]", text):
            sent = sm.group(0)
            hits = []
            for m in CANCER.finditer(sent):
                site = (m.group(1) or m.group(2) or "").lower()
                if CANCER_PAST.search(sent) and not CANCER_NOW.search(sent) and site in CANCER_SITE:
                    hits.append((CANCER_SITE[site], m))
            m = STROKE_DEFICIT.search(sent)
            if m:
                hits.append(("I69311", m))
            m = STROKE_NO_DEFICIT.search(sent) or STROKE_PRIOR.search(sent)
            if m and not STROKE_DEFICIT.search(sent):
                hits.append(("Z8673", m))
            for code, m in hits:
                if code in codes:
                    continue
                start = sm.start() + m.start()
                found.setdefault(code, []).append({"note": n, "start": start, "end": start + len(m.group(0)),
                                                   "text": m.group(0)})
    if "I69311" in found or any(c.startswith("I69") for c in codes):
        found.pop("Z8673", None)  # I69 sequelae and Z86.73 exclude each other
    out = []
    for code, hs in found.items():
        c = check(code, ctx)
        if not c["valid"]:
            continue
        h, n = hs[0], hs[0]["note"]
        out.append({"code": c["code"], "label": c.get("label"), "concept": "history_" + code.lower(),
                    "span_ids": [f"{x['note']['note_id']}:{x['start']}-{x['end']}" for x in hs], "how": "index",
                    "rule_id": "GL-CH21-HISTORY" if code.startswith("Z") else "GL-PROVIDER-DOCUMENTATION", "paths": ["B"],
                    "first_ts": n.get("service_from"), "first_kind": n.get("kind"), "version_id": c.get("version_id"),
                    "span": {"note_id": n["note_id"], "start": h["start"], "end": h["end"], "text": h["text"]}})
    return out


ASSESSMENT_HEAD = re.compile(r"ASSESSMENT|IMPRESSION|PLAN\b|DIAGNOS", re.I)
KEEP_OFFICE = ("Z79", "Z09")


def office_assessed(ev: dict, dx: list[dict]) -> list[dict]:
    """An office visit codes the conditions that affect this visit's care (IV.J): the ones the provider's assessment
    and plan address, plus the long-term drug codes and the follow-up code. A history listed only in the past medical
    history isn't coded for the visit, unless a coded condition's Tabular "use additional code" note calls for it (J43.9
    and the history of tobacco dependence, Z87.891)."""
    out = _office_assessed(ev, dx)
    called = _use_additional(out, (ev.get("times") or {}).get("service_date"))
    return [c for c in dx if c in out or any(c["code"] == x or (x.endswith("-") and c["code"].startswith(x[:-1]))
                                             for x in called)]


def _use_additional(dx: list[dict], on) -> set[str]:
    """The codes the coded conditions' "use additional code" notes name (F17.- as "F17-")."""
    out: set[str] = set()
    for c in dx:
        try:
            notes = refdata.notes(c["code"], on, kinds=["use_additional"]) if on else []
        except Exception:  # noqa: BLE001 - no code sets loaded
            notes = []
        for n in notes:
            out |= {x.replace(".", "") for x in re.findall(r"\(([A-Z]\d{2}(?:\.[0-9A-Z]{1,4})?-?)\)", n.get("text") or "")}
    return out


def _office_assessed(ev: dict, dx: list[dict]) -> list[dict]:
    texts = {n["note_id"]: n.get("text") or "" for n in ev["notes"]}

    def heading(note_id: str, pos: int) -> str:
        text = texts.get(note_id) or ""
        heads = [m for m in re.finditer(r"(?m)^([A-Z][A-Z /&,()-]{3,})\s*$", text[:pos])]
        return heads[-1].group(1) if heads else ""

    out = []
    for c in dx:
        if c["code"].startswith(KEEP_OFFICE) or str(c.get("concept") or "").startswith(("followup_", "long_term")):
            out.append(c)
            continue
        ok = not c.get("span_ids")
        for sid in c.get("span_ids") or []:
            m = re.match(r"^(.+):(\d+)-(\d+)$", sid)
            if not m:
                ok = True
                break
            text = texts.get(m.group(1))
            # A span from another encounter's note (earlier documentation), or a note without an assessment heading,
            # can't be placed; it stays.
            if text is None or not re.search(r"(?m)^\s*(?:ASSESSMENT|IMPRESSION)", text) or \
                    ASSESSMENT_HEAD.search(heading(m.group(1), int(m.group(2)))):
                ok = True
                break
        if ok:
            out.append(c)
    return out


RESOLVED = re.compile(r"\bresolved\b|\bcompleted (?:treatment|antibiotics)\b|\bfinished (?:the |his |her )?"
                      r"(?:antibiotics?|course|cefpodoxime|amoxicillin|azithromycin|levofloxacin)\b", re.I)
HISTORY_AFTER = {"pneumonia": "Z8701"}
FOLLOWUP_AFTER = ("pneumonia", "sepsis", "severe_sepsis", "uti", "pyelonephritis")


def resolved_followup(ev: dict, ctx: Ctx, dx: list[dict], spans: list[dict]) -> list[dict]:
    """An office visit after a treated condition that the note calls resolved: the condition isn't coded as current;
    the visit is a follow-up exam after completed treatment (Z09) with the history code where one exists (Z87.01 for
    pneumonia). ICD-10-CM I.C.21.c.8 and the Z09 instructional note."""
    by_id = {s["span_id"]: s for s in spans}
    texts = {n["note_id"]: n.get("text") or "" for n in ev["notes"]}

    def resolved(c: dict) -> bool:
        ss = [by_id[i] for i in c.get("span_ids") or [] if i in by_id]
        if not ss:
            return False
        for s_ in ss:
            text = texts.get(s_.get("note_id")) or ""
            start = text.rfind("\n", 0, s_.get("start") or 0) + 1
            end = text.find("\n", s_.get("end") or 0)
            line = text[start:end if end >= 0 else None]
            if not RESOLVED.search(line) and not RESOLVED.search(s_.get("text") or ""):
                return False
        return True

    gone = [c for c in dx if c.get("concept") in FOLLOWUP_AFTER and resolved(c)]
    if not gone:
        return dx
    out = [c for c in dx if c not in gone]
    have = {c["code"] for c in out}
    first = gone[0]
    for code in ["Z09"] + [HISTORY_AFTER[c["concept"]] for c in gone if c["concept"] in HISTORY_AFTER]:
        if code in have:
            continue
        c = check(code, ctx)
        if c["valid"]:
            out.append({"code": c["code"], "label": c.get("label"), "concept": f"followup_{first['concept']}",
                        "span_ids": first.get("span_ids") or [], "how": "index", "rule_id": "GL-CH21-HISTORY",
                        "paths": first.get("paths") or ["B"], "first_ts": first.get("first_ts"),
                        "first_kind": first.get("first_kind"), "version_id": c.get("version_id")})
            have.add(c["code"])
    # Z09 is listed first: the reason for the visit
    out.sort(key=lambda c: 0 if c["code"] == "Z09" else 1)
    return out


def long_term_drugs(ev: dict, ctx: Ctx, have: list[dict], include_pending: bool = False) -> list[dict]:
    """Z79 status codes from the provider's medication list (inpatient) or the visit note's own statements (office),
    when the condition is coded. A code read from an unsigned draft is marked pending, like the draft's diagnoses."""
    if ctx.newborn:
        return []
    out = []
    codes = {c["code"] for c in have}
    for n in ev["notes"]:
        draft = include_pending and n.get("pending_signature") and not n.get("provider_documentation")
        if not (n.get("provider_documentation") or draft):
            continue
        if n.get("csn") and n["csn"] != ctx.csn:
            continue
        if ctx.inpatient and n.get("kind") not in ("hp", "ed", "discharge"):
            continue
        for base, meds in _med_blocks(n, ctx.inpatient):
            for c in _z79_from(meds, base, n, ctx, have, codes):
                c["from_draft"] = bool(draft)
                out.append(c)
    return out


def _z79_from(meds: str, base: int, n: dict, ctx: Ctx, have: list[dict], codes: set) -> list[dict]:
    out = []
    for _ in (0,):
        for key, pat in lx.LONG_TERM_DRUGS:
            hit = re.search(pat, meds, re.I)
            if not hit or re.search(r"\bstopped\b|\bdiscontinued\b", meds[hit.end():hit.end() + 60], re.I):
                continue
            code = {"oral_hypoglycemic": "Z7984", "insulin": "Z794", "anticoagulant": "Z7901",
                    "antiplatelet": "Z7902"}[key]
            if key in ("oral_hypoglycemic", "insulin") and not any(c["code"].startswith(("E11", "E10", "E13", "O24"))
                                                                    for c in have):
                continue
            if code in codes:
                continue
            c = check(code, ctx)
            if c["valid"]:
                start = base + hit.start()
                out.append({"code": c["code"], "label": c.get("label"), "concept": f"long_term_{key}",
                            "span_ids": [f"{n['note_id']}:{start}-{start + len(hit.group(0))}"], "how": "medication_list",
                            "rule_id": "GL-PROVIDER-DOCUMENTATION", "paths": ["B"], "first_ts": n.get("service_from"),
                            "first_kind": n.get("kind"), "version_id": c.get("version_id"),
                            "span": {"note_id": n["note_id"], "start": start, "end": start + len(hit.group(0)),
                                     "text": hit.group(0)}})
                codes.add(c["code"])
    return out


def bmi_codes(ev: dict, ctx: Ctx, have: list[dict], facts: dict) -> list[dict]:
    """Z68 BMI from any clinician's record, only when a provider documents the associated condition (I.B.14)."""
    if "obesity" not in facts and "malnutrition" not in facts:
        return []
    vals = [r for r in ev["flowsheet"] if r["measure"] == "bmi" and r.get("value")]
    if not vals or (ctx.age or 0) < 20:
        return []
    b = vals[0]["value"]
    if "obesity" not in facts and b >= 20:
        return []  # malnutrition with a BMI of 20 or more: the BMI isn't what the weight diagnosis describes
    if b >= 70:
        cands = ["Z6845"]
    elif b >= 40:
        cands = ["Z6841" if b < 45 else "Z6842" if b < 50 else "Z6843" if b < 60 else "Z6844"]
    elif b >= 20:
        cands = [f"Z68{int(b)}"]
    else:
        cands = ["Z6818" if b < 18.5 else "Z6819", "Z681"]  # FY2027 splits Z68.1 at 18.5
    c = next((x for x in (check(code, ctx) for code in cands) if x["valid"]), None)
    if c is None:
        return []
    return [{"code": c["code"], "label": c.get("label"), "concept": "bmi", "span_ids": [], "how": "structured",
             "rule_id": "GL-CH21-BMI", "paths": ["B"], "first_ts": vals[0]["ts"], "first_kind": "flowsheet",
             "evidence_ref": f"flowsheet:bmi@{vals[0]['ts']:%Y-%m-%dT%H:%M:%S}", "version_id": c.get("version_id")}]


# --- present on admission ---------------------------------------------------------------------------------------------
# Appendix I cues in the provider's words: onset before the inpatient order, after it, or not determinable
POA_YES_WORDS = re.compile(r"\bon (?:admission|arrival|presentation)\b|\bpresent(?:ed|ing)? (?:on|at|with)\b|"
                           r"\bprior to admission\b|\bbefore admission\b|\bat home\b|\bin the (?:ED|emergency)\b|"
                           r"\bsince arrival\b|\bon admit\b", re.I)
POA_NO_WORDS = re.compile(r"\bdeveloped (?:on|during|after|overnight)\b|\bnew (?:since|after) admission\b|"
                          r"\bhospital[- ](?:acquired|onset)\b|\bon hospital day\b|\bpost-?op(?:erative)?(?:ly| day)?\b|"
                          r"\bafter admission\b|\boccurred (?:on|during) (?:the )?(?:stay|admission)\b|"
                          # a value that was normal at admission and changed later ("Cr 2.1 from 1.0 on admission")
                          r"\bfrom [\d.]+(?: ?[a-zA-Z/%]+)? on admission\b|\(\s*[\d.]+(?: ?[a-zA-Z/%]+)? on admission\s*\)|"
                          r"\b(?:normal|baseline) on admission\b", re.I)
# Complications of care during the stay (postprocedural and device complications) began after admission
CARE_COMPLICATION = re.compile(r"^(?:T8[0-8]|J95[89]|K91[6-8]|N99[6-8]|I97[3-8]|E89[8]|G97[3-6]|L76|M96[6-8])")
POA_UNDETERMINED_WORDS = re.compile(r"\bunable to (?:clinically )?determine\b[^.\n]{0,60}\b(?:admission|present)|"
                                    r"\bclinically undetermined\b|\bcannot determine whether\b[^.\n]{0,60}admission",
                                    re.I)
# Newborn conditions that arise in utero or during delivery (Appendix I: present at birth): maternal effects P00-P04,
# growth and gestation P05-P08, birth injury P10-P15, perinatal hypoxia and aspiration at birth, congenital Q00-Q99
NEWBORN_IN_UTERO = ("P00", "P01", "P02", "P03", "P04", "P05", "P07", "P08", "P10", "P11", "P12", "P13", "P14", "P15",
                    "P19", "P22", "P24", "Q")


def _without_no_words(words: str) -> str:
    return POA_NO_WORDS.sub(" ", words)


def _span_words(c: dict, facts_spans: dict) -> str:
    return " ".join(s.get("sentence") or s.get("text") or "" for s in facts_spans.get(c.get("concept") or "", []))


def assign_poa(dx: list[dict], ctx: Ctx, signals: list[dict] | None = None, spans_by_concept: dict | None = None) -> None:
    """GL-POA (Appendix I) for inpatient claims; outpatient claims carry no indicator.

    Y: present at the inpatient order (documented in the ED or H&P, signs before the order, chronic conditions, or the
    provider says so); N: developed after the order; W: the provider documents that onset can't be clinically
    determined; U: the record doesn't say, which calls for a query. A newborn's conditions that began in utero or
    during delivery are Y; ones that develop after birth are N."""
    words_by = spans_by_concept or {}
    for c in dx:
        if not ctx.inpatient:
            c["poa"] = None
            continue
        if poa_exempt(c["code"], ctx) or c["code"].startswith(("Z37", "Z3A", "Z38", "Z23")):
            c["poa"] = None
            c["poa_basis"] = "exempt"
            continue
        concept = c.get("concept") or ""
        order = ctx.inpatient_order or ctx.admit
        first = c.get("first_ts")
        lx_c = lx.BY_ID.get(concept)
        words = _span_words(c, words_by)
        if POA_UNDETERMINED_WORDS.search(words):
            c["poa"], c["poa_basis"] = "W", "provider_cannot_determine"
            continue
        if ctx.newborn:
            birth = ctx.delivery or ctx.admit
            if c["code"].startswith(NEWBORN_IN_UTERO):
                c["poa"], c["poa_basis"] = "Y", "in_utero_or_during_delivery"
            elif c.get("first_kind") == "hp" or (first and birth and first <= birth + dt.timedelta(hours=1)):
                c["poa"], c["poa_basis"] = "Y", "present_at_birth"
            elif first and birth and first > birth:
                c["poa"], c["poa_basis"] = "N", "developed_after_birth"
            else:
                c["poa"], c["poa_basis"] = "U", "documentation_insufficient"
        elif concept in OB_INTRAPARTUM or (concept == "anemia" and ctx.delivered_here):
            after = first is None or order is None or first > order
            c["poa"], c["poa_basis"] = ("N", "developed_in_labor_or_after_delivery") if after else ("Y", "present_at_order")
        elif lx_c and lx_c.chronic:
            c["poa"], c["poa_basis"] = "Y", "chronic"
        elif c.get("how") == "lookup" and c.get("onset") in ("present_on_admission", "after_admission"):
            c["poa"], c["poa_basis"] = ("Y", "reader_onset") if c["onset"] == "present_on_admission" else \
                ("N", "reader_onset")
        elif POA_NO_WORDS.search(words) and POA_YES_WORDS.search(_without_no_words(words)):
            c["poa"], c["poa_basis"] = "U", "documentation_conflicts_query"
        elif POA_NO_WORDS.search(words):
            c["poa"], c["poa_basis"] = "N", "provider_places_onset_after_admission"
        elif c.get("first_kind") in ("ed", "hp") or (first and order and first <= order):
            c["poa"], c["poa_basis"] = "Y", "documented_on_arrival"
        elif POA_YES_WORDS.search(words):
            c["poa"], c["poa_basis"] = "Y", "provider_places_onset_before_admission"
        elif any(_signal_before(s, concept, order) for s in signals or []):
            c["poa"], c["poa_basis"] = "Y", "indicators_before_order"
        elif c.get("how") == "medication_list":
            c["poa"], c["poa_basis"] = "Y", "home_medication"
        elif CARE_COMPLICATION.match(c["code"]):
            c["poa"], c["poa_basis"] = "N", "complication_of_care_in_this_stay"
        else:
            # Appendix I: a condition diagnosed during the stay that was present at the order is Y even when it was
            # named later; the documentation here gives no sign that it began after the order. (Indicators charted
            # after the order don't place the onset: they are when the criteria were first counted.)
            c["poa"], c["poa_basis"] = "Y", "diagnosed_during_stay_no_sign_of_later_onset"


SIGNAL_CONCEPTS = {"SIG-KDIGO": "aki", "SIG-ENCEPHALOPATHY": "encephalopathy", "SIG-SIRS": "sepsis", "SIG-SOFA": "sepsis",
                   "SIG-HYPOXEMIA": "hypoxemia", "SIG-RESP-FAILURE": "respiratory_failure",
                   "SIG-HYPONATREMIA": "hyponatremia", "SIG-ABLA": "anemia", "SIG-PPH": "pph",
                   "SIG-SEVERE-HTN": "preeclampsia", "SIG-PREECLAMPSIA-SEVERE": "preeclampsia"}


def _signal_after(sig: dict, concept: str, order) -> bool:
    """Indicators of the condition first met after the inpatient order."""
    if SIGNAL_CONCEPTS.get(sig.get("rule_id")) != concept or not sig.get("met", True):
        return False
    t = sig.get("ts")
    if isinstance(t, str):
        t = dt.datetime.fromisoformat(t[:19])
    return bool(t and order and t > order)


def _signal_before(sig: dict, concept: str, order) -> bool:
    if SIGNAL_CONCEPTS.get(sig.get("rule_id")) != concept or not sig.get("met", True):
        return False
    t = sig.get("ts")
    if isinstance(t, str):
        t = dt.datetime.fromisoformat(t[:19])
    return bool(t and order and t <= order)


# --- sequencing -------------------------------------------------------------------------------------------------------
def sequence(dx: list[dict], ev: dict, ctx: Ctx, facts: dict) -> list[dict]:
    """Principal (inpatient) or first-listed (outpatient) diagnosis, then the rest, numbered from 1."""
    if not dx:
        return dx
    first = None
    reason = ""
    if ctx.newborn:
        first = next((c for c in dx if c["code"].startswith("Z38")), None)
        reason = "GL-CH16-Z38"
    elif ctx.delivered_here:
        adm = admission_reason(ev, facts)
        first = next((c for c in dx if c.get("concept") == adm), None) if adm else None
        if first is None:
            ind = next((c for c in dx if c.get("concept") in OB_CONCEPTS), None)
            first = ind
        reason = "GL-CH15-PDX-DELIVERY"
    elif ctx.inpatient:
        sep = next((c for c in dx if c.get("concept") == "sepsis" and c.get("poa") == "Y"), None)
        if sep:
            first, reason = sep, "GL-CH1-SEVERE-SEPSIS"
        else:
            first = _discharge_principal(ev, dx, facts)
            reason = "GL-ADDITIONAL-DIAGNOSES"
    else:
        first = _first_listed(ev, dx, facts)
        if first is not None:
            first = _code_first(first, dx)  # a "code first" note outranks the order of the assessment
        reason = "GL-OUTPATIENT-FIRST-LISTED"
    rest = [c for c in dx if c is not first]
    order = {"sepsis": 0, "pneumonia": 1, "severe_sepsis": 2, "septic_shock": 2}

    def chronic(c):
        lc = lx.BY_ID.get(c.get("concept") or "")
        return 1 if (lc and lc.chronic) else 0

    rest.sort(key=lambda c: (0 if c.get("concept") in order else 1, order.get(c.get("concept"), 9),
                             1 if c["code"].startswith("Z") else 0, chronic(c),
                             c.get("first_ts") or dt.datetime.max, _first_offset(c)))
    out = ([first] if first else []) + rest
    out = _use_additional_after(out)
    for i, c in enumerate(out, start=1):
        c["line"] = i
    if first:
        first["sequenced_by"] = reason
    return out


# "Use additional code" pairs: the stage of chronic kidney disease (N18.-) follows the codes that direct it, hypertensive
# CKD (I12, I13; I.C.9.a.2) and diabetes with diabetic CKD (E10.22, E11.22, E13.22)
ADDITIONAL_AFTER = [("N18", ("I12", "I13", "E1022", "E1122", "E1322"))]


def _use_additional_after(dx: list[dict]) -> list[dict]:
    out = list(dx)
    for child, parents in ADDITIONAL_AFTER:
        for c in [x for x in out if x["code"].startswith(child)]:
            i = out.index(c)
            last = max((j for j, x in enumerate(out) if x["code"].startswith(parents)), default=-1)
            if last > i and i > 0:
                out.pop(i)
                out.insert(last, c)
    return out


def _first_offset(c: dict) -> int:
    ids = c.get("span_ids") or []
    try:
        return min(int(s.split(":")[1].split("-")[0]) for s in ids if ":" in s)
    except ValueError:
        return 10 ** 6


def admission_reason(ev: dict, facts: dict) -> str | None:
    """The condition the H&P admits her for ('Admit ... for preeclampsia with severe features')."""
    for n in ev["notes"]:
        if n.get("kind") != "hp" or not n.get("provider_documentation"):
            continue
        m = re.search(r"\badmit(?:ted)?\b[^.\n]{0,160}?\bfor\b([^.\n]{0,160})", n["text"], re.I)
        if m:
            for c in lx.CONCEPTS:
                if c.cid in facts and c.regex.search(m.group(1)):
                    return c.cid
        for c in lx.CONCEPTS:
            if c.cid in facts and c.cid in OB_CONCEPTS:
                sec = re.search(r"\nASSESSMENT\s*\n(.{0,600})", n["text"], re.S)
                if sec and c.regex.search(sec.group(1)):
                    return c.cid
    return None


CHRONIC_CATEGORIES = ("I10", "I11", "I12", "I13", "E78", "E11", "E10", "E66", "F17", "E03", "K21", "J45", "N18", "I25",
                      "I48", "M17", "G47", "F32", "F41", "E55", "D64")


def _is_chronic(c: dict) -> bool:
    lab = (c.get("label") or "").lower()
    if re.search(r"acute|exacerbation|decompensat|with hemorrhage|infection|injury|fracture", lab):
        return False
    lc = lx.BY_ID.get(c.get("concept") or "")
    if lc is not None:
        return bool(lc.chronic)
    return c["code"][:3] in CHRONIC_CATEGORIES or bool(re.search(r"\bchronic\b", lab))


# A combination code that the Tabular says to code first, with the manifestation after it (I.A.13, I.C.9.a).
CODE_FIRST = [(("I50",), ("I110", "I130", "I132")),
              (("N18",), ("I120", "I129", "I130", "I131", "I132", "E1022", "E1122", "E1322")),
              (("E11",), ())]


def _code_first(first: dict, dx: list[dict]) -> dict:
    for manifest, combos in CODE_FIRST:
        if first["code"].startswith(manifest):
            hit = next((c for c in dx if c["code"] in combos), None)
            if hit:
                return hit
    return first


def _discharge_principal(ev: dict, dx: list[dict], facts: dict | None = None) -> dict | None:
    """UHDDS: the condition established after study to be chiefly responsible for the admission. The discharge
    summary's principal or first discharge diagnosis when it names a coded condition; otherwise the first acute
    condition the providers assess (earliest note, earliest line), ahead of chronic conditions, history and status."""
    spans_of = {}
    for c in dx:
        f = (facts or {}).get(c.get("concept") or "")
        spans_of[c["code"]] = f.spans if f else []
    for n in reversed(ev["notes"]):
        if n.get("kind") != "discharge" or not n.get("provider_documentation"):
            continue
        m = re.search(r"Principal(?: diagnosis)?:\s*([^\n]+)", n["text"]) or \
            re.search(r"DIAGNOS[IE]S\s*\n\s*(?:1[.)]\s*)?([^\n]+)", n["text"])
        if not m:
            continue
        for c in lx.CONCEPTS:
            if c.regex.search(m.group(1)):
                hit = next((x for x in dx if x.get("concept") == c.cid), None)
                if hit:
                    return _code_first(hit, dx)
        a, b = m.start(1), m.end(1)
        hit = next((x for x in dx if any(s.get("note_id") == n["note_id"] and (s.get("start") or 0) < b and
                                         (s.get("end") or 0) > a for s in spans_of[x["code"]])), None)
        if hit:
            return _code_first(hit, dx)
    from .text import DIAGNOSTIC  # noqa: PLC0415

    def first_assessed(c):
        pos = [(_note_time(sp) or dt.datetime.max, sp.get("start") or 0) for sp in spans_of.get(c["code"], [])
               if sp.get("note_id") and (sp.get("section") in DIAGNOSTIC or sp.get("section") is None)]
        return min(pos) if pos else (dt.datetime.max, 10 ** 6)

    cands = [c for c in dx if not c["code"].startswith(("Z", "R"))] or [c for c in dx if not c["code"].startswith("Z")]
    if not cands:
        return dx[0]
    return _code_first(min(cands, key=lambda c: (_is_chronic(c), first_assessed(c), dx.index(c))), dx)


def _first_listed(ev: dict, dx: list[dict], facts: dict | None = None) -> dict | None:
    """IV.G: the condition chiefly responsible for the visit; for observation, the reason observation was ordered;
    otherwise the first diagnosis the provider lists in the assessment. A follow-up visit after completed treatment
    lists Z09 first (its instructional note: the history code follows)."""
    z09 = next((c for c in dx if c["code"] == "Z09"), None)
    if z09 is not None:
        return z09
    for n in ev["notes"]:
        if not (n.get("provider_documentation") or n.get("pending_signature")):
            continue
        for pat in (r"REASON FOR (?:OBSERVATION|ADMISSION|VISIT)\s*\n([^\n]+(?:\n[^\n]+)?)",
                    r"POSTOPERATIVE DIAGNOS[IE]S\s*\n([^\n]+)", r"PREOPERATIVE DIAGNOSIS\s*\n([^\n]+)"):
            m = re.search(pat, n["text"])
            if not m:
                continue
            best, pos = None, 10 ** 6
            for c in dx:
                lc = lx.BY_ID.get(c.get("concept") or "")
                if lc:
                    mm = lc.regex.search(m.group(1))
                    if mm and mm.start() < pos:
                        best, pos = c, mm.start()
                    continue
                f = (facts or {}).get(c.get("concept") or "")
                for sp in (f.spans if f else []):
                    if sp.get("note_id") == n["note_id"] and m.start(1) <= (sp.get("start") or -1) < m.end(1):
                        if sp["start"] - m.start(1) < pos:
                            best, pos = c, sp["start"] - m.start(1)
            if best:
                return best
    from .text import DIAGNOSTIC  # noqa: PLC0415

    def spans(c):
        f = (facts or {}).get(c.get("concept") or "")
        return f.spans if f else []

    # Observation: the discharge summary's opening statement names why the patient stayed ("Syncope due to sinus node
    # dysfunction"): the condition coded from it, not a sign it explains.
    if ev.get("setting") == "observation":
        for n in reversed(ev["notes"]):
            if n.get("kind") != "discharge" or not n.get("provider_documentation"):
                continue
            lines = [m for m in re.finditer(r"[^\n]+", n["text"]) if not re.fullmatch(r"[A-Z][A-Z /&-]+:?\s*", m.group(0))]
            if not lines:
                continue
            a, b = lines[0].start(), lines[0].end()
            hits = [c for c in dx if not c["code"].startswith(("R", "Z")) and any(
                sp.get("note_id") == n["note_id"] and a <= (sp.get("start") or -1) < b for sp in spans(c))]
            if hits:
                return min(hits, key=lambda c: min(sp["start"] for sp in spans(c) if sp.get("note_id") == n["note_id"]))

    def stable(c):
        """1 when the provider calls the problem stable on its line: a worsening or changed problem drives the visit."""
        for sp in spans(c):
            note = next((x for x in ev["notes"] if x["note_id"] == sp.get("note_id")), None)
            if not note:
                continue
            st = sp.get("start") or 0
            line = note["text"][note["text"].rfind("\n", 0, st) + 1:note["text"].find("\n", st) % (len(note["text"]) + 1)]
            if re.search(r"\bstable\b", line, re.I) and not re.search(r"\bunstable\b|worsen|not at goal|above (?:the )?goal",
                                                                     line, re.I):
                return 1
        return 0

    def first_assessed(c):
        pos = [(stable(c), _note_time(sp) or dt.datetime.max, sp.get("start") or 0) for sp in spans(c)
               if (sp.get("section") in DIAGNOSTIC or sp.get("section") is None) and sp.get("note_id")]
        return min(pos) if pos else None

    ranked = sorted((x for x in ((first_assessed(c), i, c) for i, c in enumerate(dx) if not c["code"].startswith("Z"))
                     if x[0] is not None), key=lambda x: (x[0], x[1]))
    if ranked:
        return ranked[0][2]
    return next((c for c in dx if not c["code"].startswith("Z")), dx[0])


# --- procedures ---------------------------------------------------------------------------------------------------------
AROM_DONE = re.compile(r"artificial rupture of membranes|amniotomy|\bAROM\b", re.I)
AROM_RESULT = re.compile(r"\b(?:clear|meconium|bloody|blood-tinged|fluid|performed|done|ruptured)\b", re.I)
AROM_PLAN = re.compile(r"\b(?:plan|planned|consider|will|if|when|after|defer|hold)\b", re.I)
BALLOON = re.compile(r"(?:transcervical|cervical ripening|Foley|Cook|double) balloon[^.\n]{0,40}\b(?:placed|inserted)\b|"
                     r"\bballoon (?:catheter )?(?:was )?(?:placed|inserted)\b[^.\n]{0,30}cervi", re.I)


def _arom_performed(ev: dict, order: dict) -> bool:
    """An amniotomy order counts only with evidence it was done: the delivery record says the membranes were ruptured
    artificially, or the order or a note records the result."""
    d = ev.get("ob_delivery") or {}
    if (d.get("rom_type") or "").lower() == "artificial" and d.get("rom_ts"):
        return True
    detail = order.get("detail") or ""
    if AROM_RESULT.search(detail) and not AROM_PLAN.search(detail):
        return True
    return any(AROM_DONE.search(sent) and AROM_RESULT.search(sent) and not AROM_PLAN.search(sent)
               and not NOT_DONE.search(sent) for _, sent in _sentences_of(ev))


def _oxytocin_purpose(ev: dict, row: dict) -> str | None:
    """Induction (started to bring on labor), augmentation (added to labor that began on its own) or neither (given
    after the birth for the uterus, which isn't an induction or augmentation code)."""
    d = ev.get("ob_delivery") or {}
    birth = d.get("delivery_ts")
    if birth and row["ts"] >= birth:
        return None
    why = (row.get("order_reason") or "").lower()
    if "augment" in why:
        return "augmentation"
    if "induc" in why:
        return "induction"
    onset, induction_start = d.get("labor_start_ts"), d.get("induction_start_ts")
    if d.get("induction") and (induction_start is None or row["ts"] >= induction_start) and (
            onset is None or induction_start is None or onset >= induction_start):
        return "induction"
    if d.get("augmentation") or (onset and row["ts"] >= onset):
        return "augmentation"
    return None


def procedures(ev: dict, ctx: Ctx) -> list[dict]:
    """ICD-10-PCS for inpatient stays from structured rows and the operative note: cesarean, cervical ripening balloon,
    artificial rupture of membranes (when it was done), oxytocin for induction or augmentation, red cell transfusion,
    and the newborn's intramuscular vaccine."""
    if not ctx.inpatient:
        return []
    out = []
    d = ev.get("ob_delivery") or {}
    if ctx.newborn:
        return _newborn_procedures(ev, ctx)

    def add(code, day, concept, ref, span=None, ts=None):
        c = refdata.check("icd10pcs", code, ctx.service_date, **ctx.kw())
        if c["valid"] and not any(p["code"] == code for p in out):
            out.append({"code": code, "label": c.get("label"), "px_date": day, "concept": concept, "evidence_ref": ref,
                        "span_ids": [span] if span else [], "version_id": c.get("version_id"),
                        "ts": ts or dt.datetime.combine(day, dt.time())})

    if ctx.delivered_here and "cesarean" in (d.get("method") or ""):
        op = next((n for n in ev["notes"] if n.get("kind") == "op" and n.get("provider_documentation")), None)
        txt = (op or {}).get("text", "")
        qual = "0" if re.search(r"\bclassical\b", txt, re.I) else "2" if re.search(r"extraperitoneal", txt, re.I) else "1"
        m = re.search(r"low transverse cesarean|classical cesarean|cesarean delivery", txt, re.I)
        add(f"10D00Z{qual}", (d.get("incision_ts") or d.get("delivery_ts")).date(), "cesarean", f"ob_delivery:{ev['csn']}",
            f"{op['note_id']}:{m.start()}-{m.end()}" if (op and m) else None)
    for r in ev.get("orders") or []:
        detail = r.get("detail") or ""
        # 0U7C7DJ: dilation of cervix with an intraluminal device, temporary (a transcervical ripening balloon)
        if BALLOON.search(detail):
            add("0U7C7DJ", r["ts"].date(), "cervical_ripening_balloon", f"orders:{r['kind']}@{r['ts']:%Y-%m-%dT%H:%M:%S}",
                ts=r["ts"])
        if AROM_DONE.search(detail) and _arom_performed(ev, r):
            add("10907ZC", r["ts"].date(), "arom", f"orders:{r['kind']}@{r['ts']:%Y-%m-%dT%H:%M:%S}", ts=r["ts"])
    for r in ev.get("mar") or []:
        drug = (r.get("drug") or "").lower()
        if drug.startswith("oxytocin"):
            purpose = _oxytocin_purpose(ev, r)
            if purpose:
                add("3E033VJ", r["ts"].date(), f"oxytocin_{purpose}", f"mar:{r['drug']}@{r['ts']:%Y-%m-%dT%H:%M:%S}",
                    ts=r["ts"])
        if re.search(r"red blood cells|\bPRBC\b", drug) and re.search(r"\bIV\b|intravenous", r.get("route") or "", re.I):
            add("30233N1", r["ts"].date(), "transfusion", f"mar:{r['drug']}@{r['ts']:%Y-%m-%dT%H:%M:%S}", ts=r["ts"])
    # The principal procedure first (the delivery), the rest in the order they were done.
    out = out[:1] + sorted(out[1:], key=lambda p: p["ts"]) if out and out[0]["concept"] == "cesarean" else \
        sorted(out, key=lambda p: p["ts"])
    for i, p in enumerate(out, start=1):
        p["line"] = i
        p["done_ts"] = p.pop("ts", None)
    return out


def _newborn_procedures(ev: dict, ctx: Ctx) -> list[dict]:
    """3E0234Z for a vaccine given into muscle (the hepatitis B birth dose), reported with Z23."""
    out = []
    for r in ev.get("mar") or []:
        if re.search(r"\bvaccine\b", r.get("drug") or "", re.I) and re.search(r"\bIM\b|intramusc", r.get("route") or "",
                                                                             re.I):
            c = refdata.check("icd10pcs", "3E0234Z", ctx.service_date, **ctx.kw())
            if c["valid"] and not out:
                out.append({"code": "3E0234Z", "label": c.get("label"), "px_date": r["ts"].date(), "concept": "vaccine",
                            "evidence_ref": f"mar:{r['drug']}@{r['ts']:%Y-%m-%dT%H:%M:%S}", "span_ids": [],
                            "version_id": c.get("version_id"), "line": 1, "done_ts": r["ts"]})
    return out

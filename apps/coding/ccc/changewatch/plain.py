"""The plain timeline of changes for the Changes page (DEMO.md): what changes, who publishes it, when it takes effect,
what it touches here, which demo patients, what we do and how ready we are, January 2025 to December 2028.

The entries are written for people who don't code. The recurring releases (ICD-10, MS-DRG, CPT, HCPCS, NCCI, the
yearly Medicare payment rules, eCQMs, CMS-HCC, Coding Clinic) follow their publishers' calendars; the one-off changes
(payer bulletins, NC Medicaid notices, corrections) are listed by hand. Each entry links to the change watch's items and
the rules registry's versions behind it: they give the dates the sources state, the readiness steps and their
receipts, the deployment here and the counted impact. Dates that come only from a publisher's usual calendar are
marked approximate, and a release not published yet is expected. Change-watch items that no entry covers are listed
as minor, in their own words.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re

import duckdb

from ccc import paths

from . import readiness, sources, store
from .config import READINESS_KEYS
from .dates import parse_date

WINDOW = (dt.date(2025, 1, 1), dt.date(2028, 12, 31))

GLOSSARY = {
    "ICD-10-CM": "The diagnosis codes on every claim, for what the patient has.",
    "ICD-10-PCS": "The procedure codes for hospital inpatient stays.",
    "CPT": "The codes for what doctors and outpatient departments do, kept by the American Medical Association.",
    "HCPCS": "Medicare's codes for supplies, drugs and services that CPT doesn't cover.",
    "E/M": "Evaluation and management, the CPT codes for office, hospital and emergency visits.",
    "DRG": "Diagnosis-related group, the payment group a hospital stay falls into, set by its diagnoses and procedures.",
    "MS-DRG": "Medicare's version of the DRG system, updated each October and April.",
    "CC/MCC": "A complication or comorbidity (CC), or a major one (MCC), is an extra diagnosis that can move a stay "
              "into a higher-paying DRG.",
    "POA": "Present on admission, the flag that says whether a diagnosis was there when the patient was admitted.",
    "HCC": "Hierarchical condition category, a group of diagnoses that raises a Medicare Advantage member's risk score "
           "and so the plan's payment.",
    "Risk adjustment": "Paying a health plan more or less by how sick its members are, read from their diagnoses.",
    "Medicare Advantage": "Private plans that cover people on Medicare and pay hospitals under their own contracts.",
    "NCCI": "Medicare's correct coding edits, which stop code pairs that shouldn't be billed together and cap the "
            "units of a service per day.",
    "IPPS": "Medicare's payment system for hospital inpatient stays.",
    "OPPS": "Medicare's payment system for hospital outpatient and emergency care.",
    "PFS": "Medicare's physician fee schedule, which prices what doctors bill.",
    "eCQM": "An electronic clinical quality measure, calculated from the record and reported to CMS.",
    "Coding Clinic": "The American Hospital Association's quarterly advice on applying the ICD-10 codes; coders "
                     "follow it.",
    "Global maternity package": "One CPT code that pays for the prenatal visits, the delivery and the postpartum care "
                                "together.",
    "Modifier": "A two-character add-on to a CPT or HCPCS code that changes how it is paid.",
    "Proposed rule": "A draft that CMS publishes for comment before the final rule.",
    "Correction notice": "A notice in which CMS fixes errors in a rule it already published.",
    "340B": "A federal program that lets some hospitals buy outpatient drugs at a discount.",
}

PUBLISHERS = {
    "cms": ("CMS", "Centers for Medicare & Medicaid Services"),
    "cms_cdc": ("CMS and CDC", "Centers for Medicare & Medicaid Services, with CDC's National Center for Health "
                               "Statistics"),
    "cdc": ("CDC", "Centers for Disease Control and Prevention"),
    "ama": ("AMA", "American Medical Association"),
    "aha": ("AHA", "American Hospital Association, Coding Clinic"),
    "hhs": ("HHS", "U.S. Department of Health and Human Services"),
    "tjc": ("The Joint Commission", "The Joint Commission"),
    "ncm": ("NC Medicaid", "North Carolina Medicaid, NC Department of Health and Human Services"),
    "bcbsnc": ("Blue Cross NC", "Blue Cross and Blue Shield of North Carolina"),
    "cigna": ("Cigna", "Cigna Healthcare"),
    "aetna": ("Aetna", "Aetna"),
    "uhc": ("UnitedHealthcare", "UnitedHealthcare"),
    "amerihealth": ("AmeriHealth Caritas NC", "AmeriHealth Caritas North Carolina"),
    "cch": ("Carolina Complete Health", "Carolina Complete Health"),
    "scm": ("SC Medicaid", "South Carolina Healthy Connections Medicaid"),
    "acog": ("ACOG", "American College of Obstetricians and Gynecologists"),
    "ahrq": ("AHRQ", "Agency for Healthcare Research and Quality"),
    "nc": ("NC Vital Records", "North Carolina Vital Records"),
}
# The publisher of a change-watch item that no entry covers, by its source.
SOURCE_PUBLISHER = {"bcbsnc-index": "bcbsnc", "cigna-wp": "cigna", "aetna-olu": "aetna", "uhc-sitemap": "uhc",
                    "amerihealth-nc": "amerihealth", "cch-sepsis-policy": "cch", "cch-newsroom": "cch",
                    "acog-sitemap": "acog", "ahrq-qi": "ahrq", "nc-vital-ebrs": "nc", "tjc-manual": "tjc",
                    "ama-sitemap": "ama", "ama-cpt-files": "ama", "coding-clinic": "aha", "cdc-smm": "cdc",
                    "nchs-cm-meetings": "cdc", "nchs-icd10cm-files": "cdc", "cdc-sitemap": "cdc"}
# Change-watch sources whose items are web pages found in a sitemap: what changed on them waits for a person, so they
# stay off the plain timeline unless an entry names them.
PAGE_SOURCES = {"cms-sitemap-codes", "cms-sitemap-rules", "cdc-sitemap", "nchs-icd10cm-files", "ama-sitemap"}
# Journals' current issues: research articles, which change no code or rule, so they stay off the timeline.
JOURNAL_SOURCES = {"ajog-rss", "jognn-rss"}

AREAS = ("Hospital inpatient", "Outpatient and ED", "Physician billing", "Quality", "Payers", "State")
HOSP, OUT, PRO, QUAL, PAYER, STATE = AREAS
CODERS, BILLING, ED, OB, QUALITY, CDI, IT = ("Hospital coders", "Physician billing", "Emergency department",
                                            "Obstetrics", "Quality", "Clinical documentation (CDI)", "IT / Epic build")
MODULE_AREAS = {"inpatient": HOSP, "births": HOSP, "crossrecord": HOSP, "quality": QUAL, "emergency": OUT,
                "outpatient": OUT, "status": OUT, "profee": PRO, "denials": PRO, "hcc": PRO}
MODULE_ROLES = {"inpatient": (CODERS, CDI), "births": (OB, CODERS), "crossrecord": (OB,), "quality": (QUALITY,),
                "emergency": (ED,), "outpatient": (CODERS,), "status": (ED, CODERS), "profee": (BILLING,),
                "denials": (BILLING,), "hcc": (BILLING, CDI)}

STATUS_LABEL = {"past": "Past", "in_force": "In force", "upcoming": "Upcoming", "proposed": "Proposed",
                "expected": "Expected"}
STEP_LABEL = {"rule_drafted": "Rules updated in our system", "tests_passing": "Checked on test cases",
              "approved": "Signed off", "staff_told": "Staff told"}

# The demo patients' encounters (DEMO.md). The names shown are read from the patient records (_patient_names), and
# the dates from the encounter table when it has them; these are the fallbacks.
ENCOUNTERS = {
    "stanley_stay": ("Z1001644", "Stanley Bernhard", "9100000001", "Sepsis hospital stay"),
    "stanley_visit": ("Z1001644", "Stanley Bernhard", "9100000004", "Clinic follow-up"),
    "karly_ed": ("Z1002941", "Karly Lakin", "9100000002", "Emergency visit kept for observation"),
    "bret_surgery": ("Z1003261", "Bret Collier", "9100000003", "Outpatient knee surgery"),
    "alyssa_delivery": ("Z1009001", "Alyssa Moretz", "9100000005", "Delivery stay"),
    "newborn": ("Z1009002", "Girl Alyssa Moretz", "9100000006", "Birth stay"),
}
CODED_FY2027 = "Coded with the FY2027 diagnosis and procedure codes, which apply from 1 October 2026."

URLS = {
    "icd10": "https://www.cms.gov/medicare/coding-billing/icd-10-codes",
    "msdrg": "https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps/"
             "ms-drg-classifications-and-software",
    "hcpcs": "https://www.cms.gov/medicare/coding-billing/healthcare-common-procedure-system/quarterly-update",
    "ncci": "https://www.cms.gov/medicare/coding-billing/national-correct-coding-initiative-ncci-edits",
    "ipps": "https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps",
    "opps": "https://www.cms.gov/medicare/payment/prospective-payment-systems/hospital-outpatient",
    "pfs": "https://www.cms.gov/medicare/payment/fee-schedules/physician",
    "cpt": "https://www.ama-assn.org/practice-management/cpt",
    "ecqm": "https://ecqi.healthit.gov/eh-cah",
    "coding_clinic": "https://www.codingclinicadvisor.com/",
    "hcc": "https://www.cms.gov/medicare/payment/medicare-advantage-rates-statistics/risk-adjustment",
    "tjc": "https://manual.jointcommission.org/",
    "ncm": "https://medicaid.ncdhhs.gov/",
}


def _e(id: str, title: str, what: str, who: str, **kw) -> dict:
    """One timeline entry. Keyword fields: series, effective, published, kind (final, proposed, correction, notice),
    expected, approx, watch, versions, url, areas, affects, todo, demo [(encounter, line)], terms, major, source_id,
    lifecycle, ends (when it stops applying, if no later entry of its series says so) and here (False when the linked
    item's count describes something narrower than the entry)."""
    return {"id": id, "title": title, "what": what, "who": who, "series": kw.pop("series", None),
            "effective": kw.pop("effective", None), "published": kw.pop("published", None),
            "kind": kw.pop("kind", "final"), "expected": kw.pop("expected", False), "approx": kw.pop("approx", False),
            "watch": tuple(kw.pop("watch", ())), "versions": tuple(kw.pop("versions", ())), "url": kw.pop("url", None),
            "areas": tuple(kw.pop("areas", ())), "affects": tuple(kw.pop("affects", ())), "todo": kw.pop("todo", ""),
            "demo": tuple(kw.pop("demo", ())), "terms": tuple(kw.pop("terms", ())), "major": kw.pop("major", True),
            "source_id": kw.pop("source_id", None), "lifecycle": kw.pop("lifecycle", None),
            "ends": kw.pop("ends", None), "here": kw.pop("here", True), **kw}


# --- the recurring releases ---------------------------------------------------------------------------------------------
def _icd10() -> list[dict]:
    common = dict(series="icd10", who="cms_cdc", areas=(HOSP, OUT, PRO), affects=(CODERS, BILLING, CDI, IT),
                  terms=("ICD-10-CM", "ICD-10-PCS"), source_id="cms-icd10", url=URLS["icd10"])
    todo = ("Load the new code files into Epic and the encoder, tell coders and doctors what changed, and check "
            "that claims use codes valid on the date of service.")
    out = [
        _e("icd10-fy2025", "Yearly diagnosis and procedure code update for fiscal 2025",
           "The yearly update of the diagnosis and procedure code sets, used from 1 October 2024.",
           effective="2024-10-01", published="2024-06-01", approx=True, todo=todo, major=False, **common),
        _e("icd10-2025-04", "Mid-year diagnosis and procedure code update, April 2025",
           "A mid-year update that added codes for discharges and visits from 1 April 2025.",
           effective="2025-04-01", published="2024-12-01", approx=True, todo=todo, major=False,
           ends="2025-10-01", **{**common, "series": "icd10_apr"}),
        _e("icd10-fy2026", "Yearly diagnosis and procedure code update for fiscal 2026",
           "The yearly update of the diagnosis and procedure code sets and their official coding guidelines, used "
           "from 1 October 2025.", effective="2025-10-01",
           versions=("icd10cm-fy2026", "icd10pcs-fy2026", "ICD10CM-GUIDELINES-FY2026"), todo=todo, **common),
        _e("icd10-2026-04", "Mid-year diagnosis and procedure code update, April 2026",
           "A mid-year update that added diagnosis and procedure codes for discharges and visits from 1 April 2026.",
           effective="2026-04-01", versions=("icd10cm-fy2026-apr", "icd10pcs-fy2026-apr"), todo=todo, major=False,
           ends="2026-10-01", **{**common, "series": "icd10_apr"}),
        _e("icd10-fy2027", "New diagnosis and procedure codes for fiscal 2027, including pregnancy codes",
           "190 new diagnosis codes, 44 of them for pregnancy and childbirth, new procedure codes and updated coding "
           "guidelines, for discharges and visits from 1 October 2026.", effective="2026-10-01",
           watch=("cms-icd10-2026-10-01",), versions=("icd10cm-fy2027", "icd10pcs-fy2027", "ICD10CM-GUIDELINES-FY2027"),
           todo=todo, demo=[(k, CODED_FY2027) for k in ENCOUNTERS], **common),
        _e("icd10-2027-04", "Mid-year code update, April 2027, mostly new procedure codes",
           "Two new skin condition diagnosis codes and 93 new procedure codes, mostly for types of coronary balloon "
           "dilation, for discharges from 1 April 2027. No pregnancy codes change.", effective="2027-04-01",
           watch=("cms-icd10-2027-04-01", "exp-icd10-apr-2027-04-01"),
           versions=("icd10cm-fy2027-apr", "icd10pcs-fy2027-apr"), todo=todo, ends="2027-10-01",
           **{**common, "series": "icd10_apr"}),
        _e("icd10-fy2028", "Yearly diagnosis and procedure code update for fiscal 2028",
           "The yearly update, expected to take effect on 1 October 2027. The committee's proposals include new sepsis "
           "codes built on the Sepsis-3 definition, which would change how sepsis stays like Stanley Bernhard's are "
           "coded.", effective="2027-10-01", expected=True, watch=("exp-icd10-oct-2027-10-01",), todo=todo,
           demo=[("stanley_stay", "A sepsis stay like his would take the new Sepsis-3 codes from 1 October 2027, if "
                                  "they're adopted.")], **common),
        _e("icd10-2028-04", "Mid-year diagnosis and procedure code update, April 2028",
           "The mid-year update expected for discharges from 1 April 2028.", effective="2028-04-01", expected=True,
           watch=("exp-icd10-apr-2028-04-01",), todo=todo, major=False, ends="2028-10-01",
           **{**common, "series": "icd10_apr"}),
        _e("icd10-fy2029", "Yearly diagnosis and procedure code update for fiscal 2029",
           "The yearly update expected for discharges and visits from 1 October 2028.", effective="2028-10-01",
           published="2028-06-01", expected=True, approx=True, todo=todo, major=False, **common),
    ]
    return out


def _icd10_proposals() -> list[dict]:
    common = dict(who="cdc", areas=(HOSP, QUAL), affects=(CODERS, CDI, QUALITY), terms=("ICD-10-CM",),
                  source_id="nchs-cm-meetings")
    return [
        _e("icd10-sepsis3-proposal", "Proposed new sepsis codes based on the Sepsis-3 definition",
           "At its September 2026 meeting the diagnosis code committee proposed rebuilding the sepsis codes around "
           "Sepsis-3 (sepsis with organ dysfunction), with matching changes to pregnancy and newborn sepsis codes, "
           "for 1 October 2027.", kind="proposed", effective="2027-10-01",
           watch=("nchs-cm-2026-09", "exp-icd10-fy2028-proposed-tables"), lifecycle="sepsis3-codes",
           todo="Follow the proposal through the FY2028 inpatient rule and plan training for CDI and coders before "
                "October 2027.",
           demo=[("stanley_stay", "His sepsis with organ dysfunction would be coded with the new codes from 1 "
                                  "October 2027, if they're adopted.")], **common),
    ]


def _msdrg() -> list[dict]:
    common = dict(series="msdrg", who="cms", areas=(HOSP,), affects=(CODERS, CDI, IT), terms=("MS-DRG", "DRG"),
                  source_id="cms-msdrg", url=URLS["msdrg"])
    todo = "Install the new grouper version in Epic and the encoder and check a sample of stays groups the same way."
    out = [
        _e("msdrg-v42", "Medicare's hospital stay payment groups, version 42, from October 2024",
           "Version 42 of the grouper that turns a stay's "
           "codes into a DRG, its payment group, for discharges from 1 October 2024.", effective="2024-10-01",
           published="2024-08-01", approx=True, todo=todo, major=False, **common),
        _e("msdrg-v42-1", "Medicare's hospital stay payment groups, version 42.1, from April 2025",
           "The mid-year grouper version for the April "
           "2025 code update.", effective="2025-04-01", published="2024-12-01", approx=True, todo=todo, major=False,
           **common),
        _e("msdrg-v43", "Medicare's hospital stay payment groups, version 43, from October 2025",
           "Version 43 of the grouper that turns a stay's "
           "codes into a DRG, for discharges from 1 October 2025.", effective="2025-10-01", versions=("msdrg-v43",),
           todo=todo, major=False, **common),
        _e("msdrg-v43-1", "Medicare's hospital stay payment groups, version 43.1, from April 2026",
           "The mid-year grouper version for the April "
           "2026 code update.", effective="2026-04-01", versions=("msdrg-v43.1",), todo=todo, major=False, **common),
        _e("msdrg-v44", "Hospital stay payment groups, version 44, with new and deleted groups",
           "Version 44 has 766 DRGs, with new ones for some heart, spine and kidney stays and several deleted. "
           "Housing-problem codes no longer count as a CC. The pregnancy and delivery groups are unchanged.",
           effective="2026-10-01", watch=("cms-msdrg-v44",), versions=("msdrg-v44",), todo=todo,
           demo=[("stanley_stay", "Grouped by version 44 into a sepsis DRG."),
                 ("alyssa_delivery", "Grouped by version 44 into a cesarean delivery DRG."),
                 ("newborn", "Grouped by version 44 into the normal newborn DRG.")], terms=("MS-DRG", "DRG", "CC/MCC"),
           **{k: v for k, v in common.items() if k != "terms"}),
        _e("msdrg-v44-1", "Hospital stay payment groups, version 44.1, for April 2027",
           "The mid-year grouper version for the April 2027 code update; the pregnancy groups don't change.",
           effective="2027-04-01", watch=("cms-msdrg-v44-1", "exp-msdrg-apr-2027-04-01"), versions=("msdrg-v44.1",),
           todo=todo, **common),
        _e("msdrg-v45", "Hospital stay payment groups, version 45, for fiscal 2028",
           "The grouper version expected with the FY2028 inpatient rule, for discharges from 1 October 2027.",
           effective="2027-10-01", expected=True, watch=("exp-msdrg-oct-2027-10-01",), todo=todo, **common),
        _e("msdrg-v45-1", "Hospital stay payment groups, version 45.1, for April 2028",
           "The mid-year grouper version expected for the April 2028 code update.", effective="2028-04-01",
           expected=True, watch=("exp-msdrg-apr-2028-04-01",), todo=todo, major=False, **common),
        _e("msdrg-v46", "Hospital stay payment groups, version 46, for fiscal 2029",
           "The grouper version expected for discharges from 1 October 2028.", effective="2028-10-01",
           published="2028-08-01", expected=True, approx=True, todo=todo, major=False, **common),
    ]
    return out


def _quarters(first: int, last: int):
    for year in range(first, last + 1):
        for q, month in enumerate((1, 4, 7, 10), start=1):
            yield year, q, dt.date(year, month, 1)


MONTH = {1: "January", 4: "April", 7: "July", 10: "October"}


def _hcpcs() -> list[dict]:
    known = {"2025-10": "hcpcs-2025-10", "2026-01": "hcpcs-2026-01", "2026-04": "hcpcs-2026-04",
             "2026-07": "hcpcs-2026-07", "2026-10": "hcpcs-2026-10", "2027-01": "hcpcs-2027-01"}
    out = []
    for year, _q, day in _quarters(2025, 2028):
        key = f"{year}-{day.month:02d}"
        watch = ("cms-hcpcs-2027-01",) if key == "2027-01" else (f"exp-hcpcs-quarterly-{day.isoformat()}",)
        published = None if key in known or day >= dt.date(2027, 1, 1) else \
            (day - dt.timedelta(days=21)).isoformat()
        title = f"Medicare's quarterly update to HCPCS supply and drug codes, {MONTH[day.month]} {year}"
        what = (f"Medicare's quarterly update of codes for drugs, supplies and services, for dates of service from 1 "
                f"{MONTH[day.month]} {year}.")
        if key == "2027-01":
            title = "HCPCS code update for January 2027 adds 155 codes, deletes 37"
            what = ("155 new codes, many for quality reporting and new drugs, and 37 deleted codes, for dates of service "
                    "from 1 January 2027. New modifiers arrive too.")
        out.append(_e(f"hcpcs-{key}", title, what, "cms", series="hcpcs", effective=day.isoformat(),
                      published=published, approx=published is not None, expected=day > dt.date(2027, 1, 1),
                      watch=watch, versions=(known[key],) if key in known else (), areas=(OUT, PRO),
                      affects=(BILLING, CODERS, IT), terms=("HCPCS",), source_id="cms-hcpcs", url=URLS["hcpcs"],
                      todo="Load the quarterly file into Epic's charge tools and update the chargemaster where codes "
                           "are deleted.", major=key == "2027-01"))
    return out


def _ncci() -> list[dict]:
    out = []
    for year, q, day in _quarters(2025, 2028):
        version = f"{31 + year - 2025}.{q - 1}"
        key = f"{year}-q{q}"
        watch = ("ncci-ptp-v330r0", "ncci-mue-2027q1-20261205", "ncci-mue-2027q1-20261201",
                 "exp-ncci-quarterly-2027-01-01") if key == "2027-q1" else (f"exp-ncci-quarterly-{day.isoformat()}",)
        demo = ()
        if key == "2026-q4":
            demo = (("bret_surgery", "His surgeon's claim billed the cartilage shaving separately from the meniscus "
                                     "surgery; these edits treat it as part of that surgery."),)
        expected = day > dt.date(2027, 1, 1)
        out.append(_e(f"ncci-{key}", f"Correct coding edits, version {version}, from {MONTH[day.month]} {year}",
                      "Medicare's quarterly correct coding edits: code pairs that can't be billed together and the "
                      f"most units of a service allowed per day, for claims from 1 {MONTH[day.month]} {year}.", "cms",
                      series="ncci", effective=day.isoformat(),
                      published=None if expected or key == "2027-q1" else (day - dt.timedelta(days=30)).isoformat(),
                      approx=not expected and key != "2027-q1", expected=expected, watch=watch,
                      versions=("NCCI-PM-2027",) if key == "2027-q1" else ("NCCI-PM-2026",) if key == "2026-q1" else (),
                      areas=(OUT, PRO), affects=(BILLING, CODERS, IT), terms=("NCCI",), source_id="cms-ncci-ptp",
                      url=URLS["ncci"], todo="Load the new edit tables into the claim scrubber before the quarter "
                                             "starts.", demo=demo, major=key in ("2027-q1", "2026-q4")))
    return out


def _ioce() -> list[dict]:
    out = []
    for year, _q, day in _quarters(2025, 2028):
        expected = day > dt.date(2026, 12, 15)
        out.append(_e(f"ioce-{year}-{day.month:02d}",
                      f"Medicare's outpatient claim editing software update, {MONTH[day.month]} {year}",
                      "The quarterly update of the software Medicare uses to edit and price hospital outpatient claims, "
                      f"for claims from 1 {MONTH[day.month]} {year}.", "cms", series="ioce", effective=day.isoformat(),
                      published=None if expected else (day - dt.timedelta(days=14)).isoformat(),
                      approx=not expected, expected=expected, watch=(f"exp-ioce-quarterly-{day.isoformat()}",),
                      areas=(OUT,), affects=(CODERS, IT), terms=("OPPS",), source_id="cms-ioce",
                      url="https://www.cms.gov/medicare/coding-billing/outpatient-code-editor-oce/quarterly-release-files",
                      todo="Install the update in the claim scrubber before the quarter starts.", major=False))
    return out


def _coding_clinic() -> list[dict]:
    dates = {1: (3, 15), 2: (5, 22), 3: (8, 24), 4: (10, 1)}
    out = []
    for year in range(2025, 2029):
        for q in range(1, 5):
            m, d = dates[q]
            day = dt.date(year, m, d)
            key = f"{year}-q{q}"
            watch = ("coding-clinic-icd-2026q4",) if key == "2026-q4" else \
                (f"exp-coding-clinic-quarterly-{day.isoformat()}",)
            what = ("The American Hospital Association's quarterly coding advice, which coders follow from the date "
                    "it's published.")
            if key == "2026-q4":
                what = ("The quarterly coding advice for the new fiscal year, covering ectopic pregnancy and vanishing "
                        "twin coding among other topics.")
            ordinal = ("first", "second", "third", "fourth")[q - 1]
            out.append(_e(f"coding-clinic-{key}", f"Coding Clinic advice for coders, {ordinal} quarter {year}", what,
                          "aha", series="coding_clinic", effective=day.isoformat(), published=day.isoformat(),
                          approx=key != "2026-q4", expected=day > dt.date(2026, 12, 15), kind="notice",
                          watch=watch, areas=(HOSP, OUT), affects=(CODERS, CDI), terms=("Coding Clinic",),
                          source_id="coding-clinic", url=URLS["coding_clinic"],
                          todo="Read the issue, update coding policies where the advice changes them and tell the "
                               "coders.", major=key == "2026-q4"))
    return out


def _cpt() -> list[dict]:
    common = dict(series="cpt", who="ama", areas=(PRO, OUT), affects=(BILLING, CODERS, IT), terms=("CPT",),
                  source_id="ama-sitemap", url=URLS["cpt"])
    todo = "Load the new CPT codes into Epic and the chargemaster, retire deleted ones and train the billing teams."
    return [
        _e("cpt-2025", "Yearly update to the CPT codes doctors and outpatient departments use, 2025", "The yearly update of the codes for what doctors and "
           "outpatient departments do, for dates of service from 1 January 2025.", effective="2025-01-01",
           versions=("cpt-2025",), todo=todo, major=False, **common),
        _e("cpt-2026", "Yearly update to the CPT codes doctors and outpatient departments use, 2026", "The yearly update of the codes for what doctors and "
           "outpatient departments do, for dates of service in 2026.", effective="2026-01-01",
           versions=("cpt-2026", "CPT-2026"), todo=todo,
           demo=[("stanley_visit", "His doctor bills the visit with a 2026 office visit code."),
                 ("karly_ed", "Her doctors bill the emergency and observation care with 2026 visit codes."),
                 ("bret_surgery", "His surgeon bills the knee surgery with 2026 codes."),
                 ("alyssa_delivery", "Her pregnancy care is billed with the 2026 maternity codes.")], **common),
        _e("cpt-2027", "New CPT codes for 2027, with maternity care billed differently",
           "453 changes, 299 of them new codes. Maternity care changes most. The single code that paid for a whole "
           "pregnancy goes away, so prenatal visits, the delivery and postpartum care are billed separately, and 12 "
           "new maternity codes replace 17 old ones.", effective="2027-01-01", watch=("ama-cpt-2027",),
           versions=("cpt-2027", "CPT-2027"),
           todo="Load the 2027 codes, rebuild the maternity charge and billing setup in Epic, bill the remaining 2026 "
                "prenatal visits for pregnancies due after 1 January before the old codes end, and train obstetric "
                "staff and billers.",
           demo=[("alyssa_delivery", "She delivered in December 2026, so her care bills under the 2026 codes. "
                                     "Pregnancies that deliver from 1 January 2027 bill each prenatal visit "
                                     "separately.")],
           terms=("CPT", "Global maternity package"), affects=(BILLING, OB, CODERS, IT),
           **{k: v for k, v in common.items() if k not in ("terms", "affects")}),
        _e("cpt-2028", "Yearly update to the CPT codes doctors and outpatient departments use, 2028", "The yearly update expected for dates of service from 1 "
           "January 2028; the AMA usually publishes it in September.", effective="2028-01-01",
           published="2027-09-01", expected=True, approx=True, todo=todo, **common),
    ]


def _rule(id: str, title: str, what: str, rule: str, **kw) -> dict:
    kinds = {"ipps": (HOSP,), "opps": (OUT,), "pfs": (PRO,)}
    roles = {"ipps": (CODERS, CDI, IT), "opps": (CODERS, ED, IT), "pfs": (BILLING, IT)}
    terms = {"ipps": ("IPPS", "DRG"), "opps": ("OPPS",), "pfs": ("PFS",)}
    todo = {"ipps": "Load the new DRG weights and rates into Epic's contract pricing and check expected payments.",
            "opps": "Load the new outpatient payment rates and status indicators into Epic's contract pricing.",
            "pfs": "Load the new fee schedule into Epic's professional billing and check expected payments."}
    kw.setdefault("areas", kinds[rule])
    kw.setdefault("affects", roles[rule])
    kw.setdefault("terms", terms[rule])
    kw.setdefault("todo", todo[rule] if kw.get("kind", "final") != "proposed" else
                  "Read the proposal, estimate what it would change here and send comments if needed.")
    kw.setdefault("url", URLS[rule])
    kw.setdefault("source_id", "fr-documents")
    return _e(id, title, what, "cms", **kw)


def _rules() -> list[dict]:
    out = [
        # inpatient
        _rule("ipps-fy2025", "Medicare's yearly payment rule for hospital stays, fiscal year 2025",
              "The yearly Medicare rule that set the DRG weights and rates for hospital stays from 1 October 2024.",
              "ipps", series="ipps", effective="2024-10-01", versions=("CMS-1808-FR", "CMS-1808-CN"), major=False),
        _rule("ipps-fy2026", "Medicare's yearly payment rule for hospital stays, fiscal year 2026",
              "The yearly Medicare rule that set the DRG weights and rates for hospital stays from 1 October 2025.",
              "ipps", series="ipps", effective="2025-10-01", versions=("CMS-1833-FR", "ipps-fy2026")),
        _rule("ipps-fy2027-proposed", "Medicare proposes its inpatient payment rule for fiscal 2027",
              "CMS's draft of the fiscal 2027 inpatient rule, open for comment, with two small corrections.", "ipps",
              kind="proposed", effective="2026-10-01", watch=("fr-2026-07203", "fr-2026-07470", "fr-2026-10276"),
              lifecycle="cms-1849", major=False),
        _rule("ipps-fy2027", "Medicare's inpatient payment rule for fiscal 2027, with version 44 groups",
              "The yearly rule for hospital stays from 1 October 2026: new DRG weights and rates and version 44 of "
              "the payment groups.", "ipps", series="ipps", effective="2026-10-01", watch=("fr-2026-15833",),
              versions=("CMS-1849-FR", "ipps-fy2027-fr"), lifecycle="cms-1849",
              demo=[("stanley_stay", "His stay is paid under the fiscal 2027 DRG weights and rates.")]),
        _rule("ipps-fy2027-correction", "CMS corrects the fiscal 2027 hospital payment weights",
              "Two days before the new year started, CMS corrected 683 of the 766 DRG weights. Stays discharged from "
              "1 October and priced on the August weights are repriced; the corrected weights reached this system on "
              "9 October 2026.", "ipps", kind="correction", effective="2026-10-01", watch=("fr-2026-19946",),
              versions=("CMS-1849-CN", "ipps-fy2027-cn"), lifecycle="cms-1849", terms=("DRG", "Correction notice"),
              todo="Reprice the stays discharged from 1 to 8 October 2026 that were priced on the August weights.",
              demo=[("stanley_stay", "Discharged after 9 October, so his stay is priced on the corrected weights.")]),
        _rule("ipps-fy2027-quality", "Inpatient quality program changes from the fiscal 2027 rule",
              "The fiscal 2027 rule adds a sepsis readmission measure, a diabetes measure and others over the next "
              "years, removes some older measures and updates the maternal morbidity measure.", "ipps",
              effective="2027-10-01", watch=("seed-ipps-fy2027-quality",), areas=(QUAL, HOSP), affects=(QUALITY,),
              terms=("IPPS",), todo="Plan the data collection for each new measure before its first reporting "
                                    "period."),
        _rule("ipps-fy2028-proposed", "Medicare proposes its inpatient payment rule for fiscal 2028",
              "The draft rule for hospital stays from 1 October 2027, usually published in April; it carries the "
              "proposed sepsis code changes.", "ipps", kind="proposed", expected=True, effective="2027-10-01",
              watch=("exp-ipps-proposed-2027-10-01",)),
        _rule("ipps-fy2028", "Medicare's yearly payment rule for hospital stays, fiscal year 2028",
              "The final rule for hospital stays from 1 October 2027, usually published in early August.", "ipps",
              series="ipps", expected=True, effective="2027-10-01", watch=("exp-ipps-final-2027-10-01",)),
        _rule("ipps-fy2029-proposed", "Medicare proposes its inpatient payment rule for fiscal 2029",
              "The draft rule for hospital stays from 1 October 2028, usually published in April.", "ipps",
              kind="proposed", expected=True, approx=True, effective="2028-10-01", published="2028-04-10",
              major=False),
        _rule("ipps-fy2029", "Medicare's yearly payment rule for hospital stays, fiscal year 2029",
              "The final rule for hospital stays from 1 October 2028, usually published in early August.", "ipps",
              series="ipps", expected=True, approx=True, effective="2028-10-01", published="2028-08-01",
              major=False),
        # outpatient
        _rule("opps-cy2025", "Medicare's yearly payment rule for hospital outpatient and emergency care, 2025",
              "The yearly rule that set Medicare's hospital outpatient and emergency payment rates for 2025.", "opps",
              series="opps", effective="2025-01-01", versions=("opps-cy2025",), major=False),
        _rule("opps-cy2026", "Medicare's yearly payment rule for hospital outpatient and emergency care, 2026",
              "The yearly rule that sets Medicare's hospital outpatient and emergency payment rates for 2026, with a "
              "correction in February 2026.", "opps", series="opps", effective="2026-01-01",
              watch=("fr-2025-20907", "fr-2026-03578"), versions=("opps-cy2026",),
              demo=[("karly_ed", "Her emergency visit and observation hours are paid as one outpatient payment "
                                 "under the 2026 rule."),
                    ("bret_surgery", "The hospital's claim for his surgery is paid under the 2026 rule.")]),
        _rule("opps-cy2027-proposed", "Medicare proposes its outpatient payment rule for 2027",
              "CMS's draft of the 2027 outpatient rule, open for comment.", "opps", kind="proposed",
              effective="2027-01-01", watch=("fr-2026-13656",), lifecycle="cms-1850", major=False),
        _rule("opps-cy2027", "Medicare's outpatient payment rule for 2027 raises the base rate 9.4%",
              "The base rate rises 9.4%, mostly because money cut from discounted-drug payments moves to other "
              "services. Maternity and delivery services keep leaving the inpatient-only list, and the new maternity "
              "codes get outpatient payment groups.", "opps", series="opps", effective="2027-01-01",
              watch=("fr-2026-22739",), versions=("opps-cy2027",), lifecycle="cms-1850", terms=("OPPS", "340B")),
        _rule("opps-340b-remedy-2027", "Hospitals on the 340B repayment list are paid 2% less",
              "From 1 January 2027, hospitals on Addendum R receive 2.0 percentage points less for most services "
              "to repay the 2018 to 2022 drug payment remedy.", "opps", effective="2027-01-01", watch=("opps-340b-remedy-cy2027",),
              versions=("opps-cy2027",), lifecycle="cms-1850", terms=("OPPS", "340B"),
              todo="Update expected outpatient payments for the listed hospitals in Epic's contract pricing."),
        _rule("opps-prior-auth-botox", "Botox injections in hospital outpatient care need prior approval",
              "From 1 July 2027, Medicare needs prior authorization before a hospital outpatient department gives "
              "botulinum toxin injections.", "opps", effective="2027-07-01", watch=("seed-opps-prior-auth-botox",),
              lifecycle="cms-1850", affects=(CODERS, IT), terms=("OPPS",),
              todo="Add the authorization check to scheduling for these injections."),
        _rule("opps-cy2028-proposed", "Medicare proposes its outpatient payment rule for 2028",
              "The draft outpatient rule for 2028, usually published in July.", "opps", kind="proposed",
              expected=True, effective="2028-01-01", watch=("exp-opps-proposed-2028-01-01",), major=False),
        _rule("opps-cy2028", "Medicare's yearly payment rule for hospital outpatient and emergency care, 2028",
              "The final outpatient rule for 2028, usually published in early November.", "opps", series="opps",
              expected=True, effective="2028-01-01", watch=("exp-opps-final-2028-01-01",)),
        _rule("opps-cy2029-proposed", "Medicare proposes its outpatient payment rule for 2029",
              "The draft outpatient rule for 2029, usually published in July 2028.", "opps", kind="proposed",
              expected=True, approx=True, effective="2029-01-01", published="2028-07-10", major=False),
        _rule("opps-cy2029", "Medicare's yearly payment rule for hospital outpatient and emergency care, 2029",
              "The final outpatient rule for 2029, usually published in early November 2028.", "opps", series="opps",
              expected=True, approx=True, effective="2029-01-01", published="2028-11-01", major=False),
        # physician fee schedule
        _rule("pfs-cy2025", "Medicare's yearly fee schedule that prices doctors' services, 2025",
              "The yearly rule that prices what doctors bill Medicare in 2025.", "pfs", series="pfs",
              effective="2025-01-01", versions=("pfs-cy2025",), major=False),
        _rule("pfs-cy2026", "Medicare's yearly fee schedule that prices doctors' services, 2026",
              "The yearly rule that prices what doctors bill Medicare in 2026, corrected twice since.", "pfs",
              series="pfs", effective="2026-01-01", watch=("fr-2025-21458", "fr-2026-04797"),
              versions=("pfs-cy2026",), here=False,
              demo=[("stanley_visit", "His doctor's visit is priced from the 2026 fee schedule."),
                    ("karly_ed", "Her doctors' visits are priced from the 2026 fee schedule."),
                    ("bret_surgery", "His surgeon's claim is priced from the 2026 fee schedule.")]),
        _rule("pfs-cy2027-proposed", "Medicare proposes its physician fee schedule for 2027",
              "CMS's draft of the 2027 fee schedule, open for comment.", "pfs", kind="proposed",
              effective="2027-01-01", watch=("fr-2026-14327",), lifecycle="cms-1848", major=False),
        _rule("pfs-cy2027", "Medicare's 2027 physician fee schedule lowers the base rate",
              "The base rate falls about 2% for most doctors. Medicare adopts the new 2027 maternity codes.", "pfs",
              series="pfs", effective="2027-01-01", watch=("fr-2026-22743",), versions=("pfs-cy2027",),
              lifecycle="cms-1848"),
        _rule("pfs-cy2028-proposed", "Medicare proposes its physician fee schedule for 2028",
              "The draft fee schedule for 2028, usually published in July.", "pfs", kind="proposed", expected=True,
              effective="2028-01-01", watch=("exp-pfs-proposed-2028-01-01",), major=False),
        _rule("pfs-cy2028", "Medicare's yearly fee schedule that prices doctors' services, 2028",
              "The final fee schedule for 2028, usually published in early November.", "pfs", series="pfs",
              expected=True, effective="2028-01-01", watch=("exp-pfs-final-2028-01-01",)),
        _rule("pfs-cy2029-proposed", "Medicare proposes its physician fee schedule for 2029",
              "The draft fee schedule for 2029, usually published in July 2028.", "pfs", kind="proposed",
              expected=True, approx=True, effective="2029-01-01", published="2028-07-10", major=False),
        _rule("pfs-cy2029", "Medicare's yearly fee schedule that prices doctors' services, 2029",
              "The final fee schedule for 2029, usually published in early November 2028.", "pfs", series="pfs",
              expected=True, approx=True, effective="2029-01-01", published="2028-11-01", major=False),
    ]
    return out


def _quality() -> list[dict]:
    common = dict(who="cms", areas=(QUAL,), affects=(QUALITY, IT), terms=("eCQM",), source_id="ecqi-sitemap",
                  url=URLS["ecqm"])
    todo = "Update the measure logic in Epic, test it on recent cases and check the first reports."
    return [
        _e("ecqm-2025", "Yearly update to the hospital quality measures reported to CMS, 2025",
           "The yearly update of the electronic quality measures hospitals report to CMS, for 2025.", series="ecqm",
           effective="2025-01-01", published="2024-05-01", approx=True, todo=todo, major=False, **common),
        _e("ecqm-2026", "Yearly update to the hospital quality measures reported to CMS, 2026",
           "The yearly update of the electronic quality measures, including the cesarean birth (PC-02) and severe "
           "obstetric complications (PC-07) measures, for 2026.", series="ecqm", effective="2026-01-01",
           versions=("ECQM-2026",), todo=todo,
           demo=[("alyssa_delivery", "Her delivery is reviewed for the 2026 cesarean birth and severe obstetric "
                                     "complications measures.")], **common),
        _e("ecqm-2027", "New versions of all 17 hospital quality measures for 2027",
           "Every hospital measure moves to a new version for 2027. The cesarean birth measure applies its "
           "exclusions whatever the delivery method, and the severe complications measure excludes placenta "
           "accreta.", series="ecqm", effective="2027-01-01", watch=("ecqi-2027-hospital-ecqms",),
           versions=("ECQM-2027",), todo=todo, affects=(QUALITY, OB, IT),
           **{k: v for k, v in common.items() if k != "affects"}),
        _e("ecqm-2028", "Yearly update to the hospital quality measures reported to CMS, 2028",
           "The yearly update expected in May 2027, for 2028.", series="ecqm", effective="2028-01-01", expected=True,
           watch=("exp-ecqm-annual-2028-01-01",), todo=todo, **common),
        _e("qrda-2026-deadline", "Send 2026 quality measure results to CMS by 1 March 2027",
           "Hospitals send four quarters of 2026 measure data by 1 March 2027, including the cesarean birth and "
           "severe obstetric complications measures.", effective="2027-03-01", kind="notice",
           watch=("seed-qrda-cy2026-deadline",), todo="Run the 2026 measure files, fix rejected cases and submit "
                                                      "before the deadline.",
           demo=[("alyssa_delivery", "Her delivery's measure results go in this submission.")], **common),
        _e("tjc-2027a", "Joint Commission quality measure manual for hospital discharges in 2027",
           "The 2027 Joint Commission manual drops two emergency department measures and changes how newborn "
           "records are checked; a later fix restored the cesarean birth measure's 2026 logic.", "tjc",
           effective="2027-01-01", watch=("tjc-tjc2027a", "tjc-tjc2027a1"), areas=(QUAL,), affects=(QUALITY, OB),
           source_id="tjc-manual", url=URLS["tjc"], series="tjc",
           todo="Update the abstraction tools and train the quality abstractors."),
        _e("tjc-2027b", "Joint Commission quality manual update for July 2027",
           "The mid-year manual update expected for discharges from 1 July 2027.", "tjc", effective="2027-07-01",
           expected=True, watch=("exp-tjc-b-2027-07-01",), areas=(QUAL,), affects=(QUALITY,),
           source_id="tjc-manual", url=URLS["tjc"], series="tjc", todo="Update the abstraction tools.", major=False),
        _e("tjc-2028a", "Joint Commission quality measure manual for hospital discharges in 2028",
           "The yearly manual expected for discharges from 1 January 2028.", "tjc", effective="2028-01-01",
           expected=True, watch=("exp-tjc-a-2028-01-01",), areas=(QUAL,), affects=(QUALITY,),
           source_id="tjc-manual", url=URLS["tjc"], series="tjc", todo="Update the abstraction tools.", major=False),
        _e("smm-list-2026", "CDC updates its list of severe pregnancy complication codes",
           "CDC changed the list of codes that mark severe complications of pregnancy and delivery on 6 November "
           "2026, without listing the edits.", "cdc", kind="notice", effective="2026-11-06",
           watch=("cdc-smm-2026-11-06",), areas=(QUAL, HOSP), affects=(QUALITY, OB), terms=("ICD-10-CM",),
           source_id="cdc-smm", todo="Compare the new list with the one our maternal quality reports use."),
    ]


def _hcc() -> list[dict]:
    common = dict(who="cms", areas=(PRO, PAYER), affects=(BILLING, CDI), terms=("HCC", "Risk adjustment",
                                                                               "Medicare Advantage"),
                  source_id="cms-hcc-mappings", url=URLS["hcc"])
    return [
        _e("hcc-py2025", "Medicare Advantage risk scores for 2025 use mostly the new model",
           "For 2025 payments, two thirds of each Medicare Advantage member's risk score comes from the 2024 "
           "condition model (version 28) and one third from the older model.", series="hcc", effective="2025-01-01",
           published="2024-04-01", approx=True, todo="Keep CDI and coding focused on the conditions version 28 "
                                                     "counts.", major=False, **common),
        _e("hcc-py2026", "Medicare Advantage risk scores fully on the version 28 model",
           "From 2026 payments, risk scores come entirely from the version 28 condition model.", series="hcc",
           effective="2026-01-01", versions=("hcc-v28-py2026",),
           todo="Keep CDI and coding focused on the conditions version 28 counts.", **common),
        _e("hcc-py2027", "Medicare Advantage payment rules for 2027 drop some diagnosis sources",
           "CMS keeps the version 28 model for 2027. Diagnoses from chart reviews not tied to a visit stop "
           "counting, and so do diagnoses from audio-only visits.", series="hcc", effective="2027-01-01",
           watch=("seed-ma-rate-announcement-cy2027",), versions=("hcc-v28-py2027",),
           todo="Make sure each risk-adjusting diagnosis is documented at a face-to-face or video visit.", **common),
        _e("hcc-py2027-mapping", "Risk score code list for 2027 leaves out the new codes",
           "CMS's first 2027 list of which diagnosis codes count toward risk scores is the 2026 file unchanged, so "
           "none of the 190 codes added in October 2026 count yet. A person decides how to treat them until CMS "
           "posts a corrected list.", kind="notice", effective="2027-01-01",
           watch=("seed-cms-hcc-py2027-mapping-unchanged",),
           todo="Decide how risk adjustment treats the new codes until CMS publishes the mid-year list.", **common),
        _e("hcc-py2027-midyear", "Corrected list of codes that count toward 2027 risk scores",
           "The corrected list of codes that count toward 2027 risk scores, expected in March 2027.", kind="notice",
           effective="2027-03-05", expected=True, watch=("exp-cms-hcc-py2027-midyear",),
           todo="Load the list and recheck the new codes' risk scores.", **common),
        _e("hcc-py2028-notice", "CMS proposes Medicare Advantage payment and risk score changes for 2028",
           "CMS's advance notice for 2028 payments, expected in early February 2027.", kind="proposed",
           effective="2028-01-01", expected=True, watch=("exp-ma-advance-notice-2027-02-05",),
           todo="Review the proposals for changes to the risk model.", major=False, **common),
        _e("hcc-py2028", "Medicare Advantage payment and risk score rules for 2028",
           "The rate announcement for 2028 payments, due by the first Monday in April 2027.", series="hcc",
           effective="2028-01-01", expected=True, watch=("exp-ma-rate-announcement-2028-01-01",),
           todo="Update risk adjustment training for any model changes.", **common),
        _e("ma-2028-proposed-rule", "CMS proposes changes to Medicare Advantage plan rules for 2028",
           "CMS proposed changes to Medicare Advantage rules for 2028; comments are due on 19 January 2027.",
           kind="proposed", effective="2028-01-01", watch=("fr-2026-23960",), source_id="fr-documents",
           todo="Review what the proposals would change for claims and appeals with these plans.", major=False,
           **{k: v for k, v in common.items() if k != "source_id"}),
        _e("radv-expansion", "Medicare Advantage chart audits extended to every plan",
           "CMS audits the diagnoses behind risk scores for every eligible Medicare Advantage contract, with "
           "earlier payment years sped up. Parts of this come from secondary sources and wait for review.",
           kind="notice", effective=None, watch=("seed-radv-expansion",), source_id="cms-newsroom",
           todo="Keep the records behind each risk-adjusting diagnosis easy to retrieve.", major=False,
           **{k: v for k, v in common.items() if k != "source_id"}),
    ]


# --- maternity and the payers ------------------------------------------------------------------------------------------
MAT_TODO = ("Bill 2026 prenatal visits for pregnancies due after 1 January before the old codes end, set up the new "
            "maternity billing in Epic and tell obstetric staff and billers.")


def _maternity_and_payers() -> list[dict]:
    mat = dict(areas=(PRO, PAYER), affects=(BILLING, OB, IT), terms=("CPT", "Global maternity package", "E/M",
                                                                      "Modifier"))
    alyssa_old = ("alyssa_delivery", "She delivered in December 2026, before the change, so her care bills under the "
                                     "2026 codes.")
    out = [
        _e("hhs-maternity-discretion", "Payers may accept the old maternity codes during 2027",
           "HHS lets payers accept the 2026 maternity codes during 2027 for pregnancies that began in 2026, each "
           "under its own instructions. No North Carolina payer has said it will.", "hhs", kind="notice",
           effective="2027-01-01", watch=("hhs-maternity-enforcement-discretion",),
           versions=("policy-medicare-maternity-2027",), source_id="cms-enforcement-letter",
           todo="Follow each payer's own instructions; don't assume the old codes are accepted.", **mat),
        _e("hhs-maternity-discretion-ends", "From 2028, every payer requires the 2027 maternity codes",
           "After 31 December 2027, pregnancies that began in 2026 are billed with the 2027 maternity codes at "
           "every payer.", "hhs", kind="notice", effective="2027-12-31", watch=("seed-maternity-discretion-ends",),
           source_id="cms-enforcement-letter", todo="Close out any 2026 pregnancies still billed the old way.",
           major=False, **mat),
        _e("ncm-maternity-2027", "NC Medicaid moves to the new maternity codes on 1 January 2027",
           "NC Medicaid has taken prenatal visits billed one at a time since 1 September 2026, and the old "
           "maternity codes leave its fee schedule on 1 January 2027.", "ncm", effective="2027-01-01",
           watch=("ncm-20260710-transition-american-medical-association-maternit",),
           versions=("policy-ncmedicaid-maternity-2027",), source_id="ncm-blog", todo=MAT_TODO,
           demo=[alyssa_old], **{**mat, "areas": (PRO, STATE)}),
        _e("ncm-policy-1e-5", "NC Medicaid proposes a new maternity and newborn care policy",
           "The proposed policy ends billing a whole pregnancy as one package and bills each visit instead. Its "
           "effective date isn't set.", "ncm", kind="proposed", effective=None,
           watch=("seed-ncm-policy-1e-5",), source_id="ncm-proposed-policies",
           todo="Read the proposal and comment if it differs from how we plan to bill.",
           **{**mat, "areas": (PRO, STATE)}),
        _e("ncm-high-risk-pregnancy", "High-risk pregnancy care management moves to the health plans",
           "From 1 January 2027, care management for high-risk pregnancies and at-risk children moves from NC "
           "Medicaid to the health plans.", "ncm", kind="notice", effective="2027-01-01",
           watch=("ncm-20261103-update-care-coordination-high-risk-pregnant-wome",), source_id="ncm-blog",
           areas=(STATE,), affects=(OB,), todo="Update referral contacts for each NC Medicaid plan.", major=False),
        _e("ncm-ob-rates-2026-12", "NC Medicaid raises its obstetric payment rates from 10 December 2026",
           "Obstetric rates rise 2 percentage points from 10 December 2026.", "ncm", effective="2026-12-10",
           watch=("seed-ncm-rate-notice-26-0014",), source_id="ncm-blog", areas=(STATE, PRO), affects=(BILLING, OB),
           todo="Update the NC Medicaid fee schedule in Epic.",
           demo=[("alyssa_delivery", "Her delivery, discharged after 10 December 2026, falls under the new rates.")]),
        _e("ncm-drg-v44", "NC Medicaid's hospital stay payment weights, version 44",
           "NC Medicaid's own weights for version 44 of the payment groups, for discharges from 1 October 2026.",
           "ncm", effective="2026-10-01", versions=("nc-medicaid-drg-v44",), source_id="ncm-blog",
           areas=(STATE, HOSP), affects=(CODERS, IT), terms=("DRG",),
           todo="Load the weights into Epic's NC Medicaid contract.",
           demo=[("alyssa_delivery", "Her delivery stay is priced with these weights through her AmeriHealth "
                                     "Caritas plan."),
                 ("newborn", "Her birth stay is priced with these weights.")]),
        _e("ncm-base-rates-2025", "NC Medicaid hospital base rates from July 2025",
           "NC Medicaid's yearly hospital base rates, from 1 July 2025.", "ncm", series="ncm_base",
           effective="2025-07-01", versions=("nc-medicaid-base-2025-07",), source_id="ncm-blog",
           areas=(STATE, HOSP), affects=(IT,), todo="Load the rates into Epic's NC Medicaid contract.", major=False),
        _e("ncm-base-rates-2026", "NC Medicaid hospital base rates from July 2026",
           "NC Medicaid's yearly hospital base rates, from 1 July 2026.", "ncm", series="ncm_base",
           effective="2026-07-01", versions=("nc-medicaid-base-2026-07",), source_id="ncm-blog",
           areas=(STATE, HOSP), affects=(IT,), todo="Load the rates into Epic's NC Medicaid contract.", major=False),
        # payers' maternity policies
        _e("bcbsnc-maternity-2027", "Blue Cross NC bills prenatal visits one at a time",
           "For pregnancies delivering in 2027, Blue Cross NC wants prenatal and postpartum visits billed one at a "
           "time as office visits with a pregnancy modifier. It sent the notice in May 2026, with an update in "
           "September and a reminder in December.", "bcbsnc", effective="2027-01-01",
           watch=("bcbsnc-changes-to-billing-for-global-maternity-services-effective-1-1-27",
                  "bcbsnc-update-changes-to-billing-for-global-maternity-services-ef-4a7fce",
                  "bcbsnc-reminder-changes-to-billing-for-global-maternity-services-238a28"),
           versions=("policy-bcbsnc-maternity-2027",), source_id="bcbsnc-index", todo=MAT_TODO, **mat),
        _e("cigna-maternity-2027", "Cigna sets how 2026 prenatal care is billed",
           "Cigna bills 2026 prenatal care by the number of visits. Fewer than 4 visits are billed as office "
           "visits, and 4 or more use the old prenatal codes.", "cigna", effective="2027-01-01",
           watch=("cigna-2495-update-on-maternity-coding-and-reimbursement",),
           versions=("policy-cigna-maternity-2027",), source_id="cigna-wp", todo=MAT_TODO, **mat),
        _e("aetna-maternity-2027", "Aetna splits maternity billing at 1 January 2027",
           "Aetna splits maternity care billed before and after 1 January 2027 and adds new claim edits from 1 "
           "March 2027; the details are on its provider portal.", "aetna", effective="2027-01-01",
           watch=("aetna-olu-2026-12",), versions=("policy-aetna-maternity-2027",), source_id="aetna-olu",
           todo=MAT_TODO, **mat),
        _e("aetna-claim-edits-2027-03", "Aetna adds new claim edits from March 2027",
           "Aetna announced new claim edits from 1 March 2027; the list is on its provider portal.", "aetna",
           effective="2027-03-01", watch=("seed-aetna-claim-edits-2027-03",), source_id="aetna-olu",
           areas=(PAYER, PRO, OUT), affects=(BILLING, IT), todo="Get the edit list from the portal and add it to the "
                                                                "claim scrubber."),
        _e("uhc-maternity-2027", "UnitedHealthcare bills pregnancy care in phases from 2027",
           "UnitedHealthcare's commercial and community plans bill obstetric care by phase from 1 January 2027, "
           "with rules for 2026 prenatal care billed alone.", "uhc", effective="2027-01-01",
           watch=("seed-uhc-obstetrical-policy-2027",), versions=("policy-uhc-maternity-2027",),
           source_id="uhc-sitemap", todo=MAT_TODO, **mat),
        _e("amerihealth-maternity-2027", "AmeriHealth Caritas NC alerts providers to the maternity code change",
           "AmeriHealth Caritas North Carolina, an NC Medicaid plan, alerted providers to the 1 January 2027 "
           "maternity code changes.", "amerihealth", effective="2027-01-01",
           watch=("seed-amerihealth-maternity-code-alert",), source_id="amerihealth-nc", todo=MAT_TODO,
           demo=[("alyssa_delivery", "AmeriHealth Caritas covers her. She delivered in December 2026, before the "
                                     "change.")], **mat),
        _e("scm-maternity-2027", "SC Medicaid keeps the old maternity codes after January 2027",
           "South Carolina Medicaid keeps paying the 2026 maternity codes after 1 January 2027.", "scm",
           effective="2027-01-01", versions=("policy-scmedicaid-maternity-2027",), source_id="ncm-blog",
           url="https://www.scdhhs.gov/", todo="Keep the old maternity billing for SC Medicaid patients.", **mat),
        # other payer policies
        _e("bcbsnc-drg-review", "Blue Cross NC checks hospital stay payment groups before paying",
           "Blue Cross NC has reviewed the DRG on inpatient claims before payment since 26 November 2025, which "
           "can delay payment.", "bcbsnc", effective="2025-11-26",
           watch=("bcbsnc-update-drg-pre-payment-review-starting-11-26-25",),
           versions=("policy-bcbsnc-drg-prepay-2025-11", "policy-bcbsnc-drg-prepay-2026-09"),
           source_id="bcbsnc-index", areas=(PAYER, HOSP), affects=(CODERS, CDI), terms=("DRG",),
           todo="Make sure the record supports each stay's DRG before the claim goes out."),
        _e("bcbsnc-itemized-review", "Blue Cross NC reviews itemized bills for claims over $50,000",
           "From 1 September 2026, hospital claims over $50,000 go through an itemized bill review, a lower "
           "threshold than before.", "bcbsnc", effective="2026-09-01",
           watch=("bcbsnc-enhanced-claims-review-for-claims-over-50000-beginning-09-26",), source_id="bcbsnc-index",
           areas=(PAYER, HOSP), affects=(CODERS,), todo="Send itemized bills with large claims to avoid holds."),
        _e("bcbsnc-revenue-codes", "Blue Cross NC needs a procedure code on some supply lines",
           "From 15 December 2026, hospital claim lines for supplies and implants (revenue codes 0275, 0276 and "
           "0278) need a matching CPT or HCPCS code.", "bcbsnc", effective="2026-12-15",
           watch=("bcbsnc-reimbursement-policy-update-additional-revenue-codes-will-2bfa30",),
           source_id="bcbsnc-index", areas=(PAYER, OUT), affects=(CODERS, IT), terms=("CPT", "HCPCS"),
           todo="Add the codes to these chargemaster lines."),
        _e("bcbsnc-treatment-room", "Blue Cross NC stops paying treatment room charges separately",
           "From 1 January 2027, outpatient treatment room charges are paid as part of the services billed with "
           "them.", "bcbsnc", effective="2027-01-01",
           watch=("bcbsnc-facility-billing-guidelines-reimbursement-policy-update-tr-1c1303",),
           source_id="bcbsnc-index", areas=(PAYER, OUT), affects=(CODERS, IT),
           todo="Update expected payments for these charges in Epic."),
        _e("bcbsnc-implants", "Blue Cross NC pays some implants inside the outpatient service",
           "From 1 January 2027, implant codes that Medicare pays as part of another service are paid that way "
           "by Blue Cross NC too.", "bcbsnc", effective="2027-01-01",
           watch=("bcbsnc-reimbursement-policy-update-status-n-implant-codes-include-dbb9fd",),
           source_id="bcbsnc-index", areas=(PAYER, OUT), affects=(CODERS, IT),
           todo="Update expected payments for these implants in Epic."),
        _e("bcbsnc-modifier-25", "Blue Cross NC requires modifier 25 on some office visits",
           "From 1 February 2027, an office visit billed on the same day as a minor procedure needs modifier 25 for "
           "Blue Cross NC commercial plans.", "bcbsnc", effective="2027-02-01",
           watch=("bcbsnc-reimbursement-policy-update-e-m-services-reported-with-xxx-a545d5",),
           source_id="bcbsnc-index", areas=(PAYER, PRO), affects=(BILLING,), terms=("E/M", "Modifier"),
           todo="Add a claim edit that asks for the modifier."),
        _e("bcbsnc-ncci-ma", "Blue Cross NC updates its coding edits for Medicare Advantage",
           "From 1 February 2027, Blue Cross NC updates its correct coding edits for its Medicare Advantage claims, "
           "with a rule for doctors in the same group.", "bcbsnc", effective="2027-02-01",
           watch=("bcbsnc-reimbursement-policy-update-ncci-editing-reimbursement-pol-f169e2",),
           source_id="bcbsnc-index", areas=(PAYER, PRO), affects=(BILLING,), terms=("NCCI",),
           todo="Update the claim scrubber's rules for these plans."),
        _e("bcbsnc-experience-health", "Blue Cross NC's Experience Health Medicare plan ends",
           "Blue Cross NC ends the Experience Health Medicare Advantage plan on 31 December 2026 and moves its "
           "members to another of its plans. This system has no patients in it.", "bcbsnc", kind="notice",
           effective="2027-01-01", watch=("bcbsnc-experience-health-medicare-advantage-plan-to-end-12-31-2026",),
           source_id="bcbsnc-index", areas=(PAYER,), affects=(BILLING,), terms=("Medicare Advantage",),
           todo="Nothing here, since none of our patients are in the plan.", major=False),
        _e("cigna-em-review", "Cigna pays some high-level office visits one level lower",
           "Since 1 October 2025, Cigna adjusts level 4 and 5 office visits the claim doesn't support down one "
           "level.", "cigna", effective="2025-10-01", versions=("policy-cigna-em-2025-10",), source_id="cigna-wp",
           url="https://providernewsroom.com/cigna-healthcare/", areas=(PAYER, PRO), affects=(BILLING, CDI),
           terms=("E/M",), todo="Check that visit notes support the level billed."),
        _e("uhc-readmission", "UnitedHealthcare readmission denials will arrive on the payment remittance",
           "From 31 December 2026, UnitedHealthcare Medicare Advantage and Medicaid readmission denials come on the "
           "remittance advice.", "uhc", kind="notice", effective="2026-12-31",
           watch=("uhc-2026-readmission-claims-review-process-change",), source_id="uhc-sitemap",
           areas=(PAYER, HOSP), affects=(BILLING,), todo="Route these denials to the appeals team.", major=False),
        _e("amerihealth-nicu-review", "AmeriHealth Caritas NC has newborn intensive care stays reviewed",
           "From 5 January 2027, ProgenyHealth reviews newborn intensive care stays and checks their claims for "
           "AmeriHealth Caritas North Carolina.", "amerihealth", effective="2027-01-05",
           watch=("seed-amerihealth-nicu-review",), source_id="amerihealth-nc", areas=(PAYER, HOSP),
           affects=(CODERS, OB), todo="Send newborn intensive care records to the reviewer when asked."),
        _e("cch-sepsis", "Carolina Complete Health checks sepsis claims against Sepsis-3",
           "Carolina Complete Health, an NC Medicaid plan, pays sepsis claims only when the record meets the "
           "Sepsis-3 definition (organ dysfunction). The plan sets the effective date.", "cch",
           effective="2026-02-26", watch=("cch-sepsis-policy-cc-pp-073",), versions=("CC.PP.073-2025-11",),
           source_id="cch-sepsis-policy", areas=(PAYER, HOSP), affects=(CODERS, CDI),
           todo="Ask doctors to document organ dysfunction when they diagnose sepsis."),
    ]
    return out


def _federal_other() -> list[dict]:
    return [
        _e("ob-cop-phase-3", "Hospital obstetric rules, phase 3, from January 2027",
           "The third phase of Medicare's obstetric hospital rules adds staff training and quality improvement for "
           "obstetric care from 1 January 2027. CMS has proposed removing it.", "cms", effective="2027-01-01",
           watch=("seed-ob-cop-phase-3",), source_id="ecfr-482", areas=(QUAL, HOSP), affects=(OB, QUALITY),
           todo="Keep the obstetric training plan ready while the proposal to remove it is open."),
        _e("ob-cop-removal-proposed", "CMS proposes removing the new obstetric staff training requirements",
           "CMS proposes dropping phase 3 of the obstetric hospital rules; comments are due on 11 January 2027.",
           "cms", kind="proposed", effective=None, watch=("fr-2026-22812",), source_id="fr-documents",
           areas=(QUAL, HOSP), affects=(OB, QUALITY), todo="Decide whether to comment.", major=False),
        _e("team-year-2", "Year 2 of Medicare's surgical episode payment model, called TEAM",
           "Year 2 of TEAM, Medicare's payment model that holds hospitals to a target for certain surgical episodes, "
           "starts on 1 January 2027; spine fusion episodes gained three DRGs in October 2026.", "cms",
           effective="2027-01-01", watch=("seed-team-year-2", "seed-team-spinal-fusion-drgs"),
           source_id="fr-documents", areas=(HOSP,), affects=(CODERS, QUALITY), terms=("DRG",),
           todo="Check which stays fall into the model's episodes."),
    ]


def catalog() -> list[dict]:
    return (_icd10() + _icd10_proposals() + _msdrg() + _hcpcs() + _ncci() + _ioce() + _coding_clinic() + _cpt()
            + _rules()
            + _quality() + _hcc() + _maternity_and_payers() + _federal_other()
            + [_e("hcpcs-g2211-ends", "Add-on code G2211 for ongoing visit complexity ends after 2026",
                  "CMS's January 2027 code file ends G2211, the add-on code doctors bill when they are a patient's "
                  "ongoing point of care, on 31 December 2026. Visits from 1 January 2027 can't carry it.", "cms",
                  effective="2027-01-01", watch=("seed-hcpcs-g2211-ends-2026",), versions=("hcpcs-2027-01",),
                  source_id="cms-hcpcs", areas=(PRO,), affects=(BILLING, IT), terms=("HCPCS", "E/M"),
                  todo="Remove G2211 from visit charge templates in Epic for dates from 1 January 2027.",
                  demo=[("stanley_visit", "His 14 December visit bills G2211; a visit like it from 1 January 2027 "
                                          "can't.")])])


# --- building the timeline ---------------------------------------------------------------------------------------------
def _encounter_dates(con) -> dict[str, tuple]:
    try:
        rows = con.execute("SELECT CAST(csn AS VARCHAR), admit_ts, discharge_ts FROM encounter WHERE CAST(csn AS VARCHAR) "
                           "IN (SELECT unnest(?::VARCHAR[]))", [[e[2] for e in ENCOUNTERS.values()]]).fetchall()
    except Exception:  # noqa: BLE001 - a database without encounters: the lines stand without dates
        return {}
    return {r[0]: (r[1], r[2]) for r in rows}


def _span(admit, discharge) -> str:
    a, d = parse_date(admit), parse_date(discharge)
    if not a:
        return ""
    if not d or d == a:
        return f"{a.day} {a:%b %Y}"
    if (a.year, a.month) == (d.year, d.month):
        return f"{a.day} to {d.day} {d:%b %Y}"
    return f"{a.day} {a:%b} to {d.day} {d:%b %Y}"


# Where the demo patients' names come from, first that has them: E1's Patient 360 export (the findings both apps
# show), the same export in Patient 360's data, then Patient 360's PATIENT table (first and last name).
NAME_SOURCES = (
    (paths.DATA / "export" / "p360" / "p360_coding_finding.parquet", "pat_id", "patient_name"),
    (paths.REPO / "data" / "generated" / "p360" / "p360_coding_finding.parquet", "pat_id", "patient_name"),
    (paths.REPO / "data" / "generated" / "p360" / "bronze" / "clarity" / "PATIENT.parquet", "PAT_ID",
     "concat_ws(' ', PAT_FIRST_NAME, PAT_LAST_NAME)"),
)
_names: dict = {}


def _patient_names() -> dict[str, str]:
    """Each demo patient's name as both apps show it, first name and last name. Read again when a file changes."""
    stamp = tuple(f.stat().st_mtime_ns if f.exists() else None for f, *_ in NAME_SOURCES)
    if _names.get("stamp") == stamp:
        return _names["names"]
    wanted = sorted({e[0] for e in ENCOUNTERS.values()})
    found: dict[str, str] = {}
    con = duckdb.connect()
    try:
        for f, pid, name in NAME_SOURCES:
            if not f.exists() or len(found) == len(wanted):
                continue
            try:
                rows = con.execute(f"SELECT DISTINCT {pid}, {name} FROM read_parquet('{f.as_posix()}') "
                                   f"WHERE {pid} IN (SELECT unnest(?::VARCHAR[]))", [wanted]).fetchall()
            except duckdb.Error as e:
                logging.getLogger("ccc.changewatch").info("names from %s: %s", f, e)
                continue
            for pat, full in rows:
                if full and str(full).strip():
                    found.setdefault(pat, " ".join(str(full).split()))
    finally:
        con.close()
    _names.update(stamp=stamp, names=found)
    return found


def _demo(entry: dict, dates: dict) -> list[dict]:
    base = os.environ.get("CCC_P360_BASE", "http://127.0.0.1:5178").rstrip("/")
    names = _patient_names()
    out = []
    for key, line in entry["demo"]:
        pat, name, csn, what = ENCOUNTERS[key]
        name = names.get(pat, name)
        span = _span(*dates.get(csn, (None, None)))
        out.append({"pat_id": pat, "name": name, "csn": csn, "encounter": f"{what}, {span}" if span else what,
                    "line": line, "link": f"{base}/p/{pat}?tab=coding"})
    return out


def _status(e: dict, today: dt.date) -> str:
    eff, pub, ends = e["effective_on"], e["published_on"], e["ends_on"]
    if e["kind"] == "proposed":
        if e["expected"] and (pub is None or pub > today):
            return "expected"
        return "past" if e.get("superseded") else "proposed"
    if e["expected"] and (pub is None or pub > today) and not e["confirmed"]:
        return "expected"
    if eff and eff > today:
        return "upcoming"
    if ends and ends <= today:
        return "past"
    return "in_force"


COUNT_WORDS = {"episodes": "open maternity episodes", "expected_deliveries": "of them due from the change date",
               "findings": "pregnancies with 2026 visits to bill", "visits_posted": "2026 visits that have happened",
               "visits_forecast": "2026 visits still to come", "encounters": "encounters", "accounts":
               "hospital accounts", "claims": "claims", "charges": "professional charges", "diagnoses": "diagnoses",
               "deliveries": "deliveries", "charges_after_end": "charges after the end date",
               "charges_last_90_days": "charges in the 90 days before", "deleted_codes": "codes deleted",
               "added_codes": "codes added", "unmapped_codes": "new codes without a risk score",
               "encounters_90_days_before": "encounters in the 90 days before"}


def _here(item: dict | None) -> dict | None:
    imp = (item or {}).get("impact") or {}
    if imp.get("status") != "computed":
        return None
    figures = [{"label": COUNT_WORDS.get(k, k.replace("_", " ")), "value": v, "unit": "count"}
               for k, v in (imp.get("counts") or {}).items() if isinstance(v, (int, float))]
    forecast = imp.get("forecast") or {}
    billed = imp.get("dollars") if isinstance(imp.get("dollars"), (int, float)) else None
    projected = forecast.get("dollars") if isinstance(forecast.get("dollars"), (int, float)) else None
    if billed is not None:
        figures.append({"label": "dollars billable now" if projected is not None else "dollars",
                        "value": billed, "unit": "dollars"})
    if projected is not None:
        figures.append({"label": "dollars still to come", "value": projected, "unit": "dollars"})
    return {"text": imp.get("note") if not imp.get("basis") else imp["basis"], "figures": figures, "billed": billed,
            "projected": projected, "label": imp.get("label") or "Simulated", "impact": imp}


def _readiness(e: dict, item: dict | None, reg: dict) -> tuple[dict, object]:
    """The four steps: done when the registry's versions behind the entry show it, or the linked change-watch item
    does (its steps carry a person's marks too)."""
    linked = {r["step"]: r for r in (item or {}).get("readiness_receipts") or []}
    synth = {"item_id": e["id"], "source_id": e["source_id"], "lifecycle_id": e["lifecycle"], "kind": e["kind"],
             "effective_on": e["effective_on"], "published_on": e["published_on"], "title": e["title"],
             "url": e["source_url"]}
    matched = readiness.by_ids(e["versions"], reg) if e["versions"] else None
    if matched is None and linked:
        found = {k: (bool(linked[k]["done"]), linked[k].get("basis")) for k in READINESS_KEYS if k in linked}
        versions = readiness.match({**item, "kind": item.get("kind")}, reg)[0]
    else:
        found = readiness.evidence(synth, reg, matched)
        versions = matched[0] if matched else readiness.match(synth, reg)[0]
    receipts = []
    for k in READINESS_KEYS:
        done, basis = found.get(k, (False, None))
        mine = linked.get(k) or {}
        if mine.get("done") and not done:
            done, basis, by = True, mine.get("basis"), mine.get("by")
        else:
            by = (mine.get("by") if mine.get("done") else None) or ("registry" if done else None)
        receipts.append({"step": k, "done": done, "by": by, "basis": basis})
    deployed = parse_date((item or {}).get("deployed_on")) or \
        (readiness.deployments(versions, reg) or [(None, None)])[0][1]
    steps = [{"step": r["step"], "label": STEP_LABEL[r["step"]], "done": bool(r["done"]), "by": r.get("by"),
              "basis": r.get("basis")} for r in receipts]
    done = sum(1 for s in steps if s["done"])
    total = len(READINESS_KEYS)
    return ({"steps": steps, "done": done, "total": total, "percent": round(100 * done / total),
             "label": f"{done} of {total} steps done"}, deployed)


_LEAD = re.compile(r"^(reminder|update|updated|new)\s*:\s*", re.I)
_JOINERS = {"and", "or", "for", "of", "the", "to", "in", "on", "with", "a", "an", "from", "by", "at"}


def _title_words(title: str, publisher: str, published: dt.date | None) -> str:
    """A publisher's title cut or filled to 8 to 12 words: a short one says who posted it and when."""
    title = _LEAD.sub("", title).strip()
    title = title[:1].upper() + title[1:]
    words = title.split()
    if len(words) > 12:
        words = words[:12]
        while words and (words[-1].lower().strip(",:;") in _JOINERS or words[-1].endswith(",")):
            words.pop()
        return " ".join(words).rstrip(",:;")
    if len(words) < 8:
        tries = ([f"{title}, from {publisher} in {published:%B %Y}"] if published else []) + \
            [f"{title}, from {publisher}", f"{title}, a notice from {publisher}"]
        return next((t for t in tries if 8 <= len(t.split()) <= 12), tries[0])
    return title


def _auto(item: dict) -> dict:
    """An entry for a change-watch item that no catalog entry covers, in its own words."""
    sid = item.get("source_id") or ""
    fam = item.get("family")
    who = SOURCE_PUBLISHER.get(sid) or ("ncm" if fam == "state" else "cms")
    modules = item.get("modules") or []
    areas = [MODULE_AREAS[m] for m in modules if m in MODULE_AREAS]
    if fam == "payers":
        areas.append(PAYER)
    elif fam == "state":
        areas.append(STATE)
    elif fam == "quality":
        areas.append(QUAL)
    roles = [r for m in modules for r in MODULE_ROLES.get(m, ())]
    original = (item.get("title") or "").strip()
    title = _title_words(original, PUBLISHERS[who][0], parse_date(item.get("published_on")))
    summary = (item.get("summary") or "").strip()
    what = summary if summary and len(summary) <= 320 else \
        f"{PUBLISHERS[who][0]} posted a notice titled \u201c{original}\u201d; open the source for the details."
    kind = {"proposed": "proposed", "correction": "correction", "expected": "final"}.get(item.get("kind"), "notice")
    return _e(f"watch-{item['item_id']}", title, what, who, kind=kind, expected=item.get("kind") == "expected",
              watch=(item["item_id"],), areas=tuple(dict.fromkeys(areas)), affects=tuple(dict.fromkeys(roles)),
              todo="A person reads the notice and decides whether it changes anything here.", major=False,
              source_id=sid, effective=None, published=None)


def build(con, today: dt.date, date_from: dt.date, date_to: dt.date) -> dict:
    rows = {r["item_id"]: r for r in store.list_items(con, include_undated=True, limit=10000)}
    reg = readiness.registry(con)
    dates = _encounter_dates(con)
    entries = catalog()
    covered = {w for e in entries for w in e["watch"]}
    for r in rows.values():
        if r["item_id"] in covered or r.get("status") == "dismissed" or \
                r.get("source_id") in PAGE_SOURCES | JOURNAL_SOURCES:
            continue
        if r.get("kind") == "expected" and r.get("status") == "confirmed":
            continue
        # an unread page from a sitemap or a measure listing waits for a person before it's shown; a payer's or the
        # state's notice is shown at once (sitemap titles are only the page's address, so those wait too)
        if r.get("status") == "needs_review" and (r.get("family") not in ("payers", "state")
                                                  or r.get("source_id") == "uhc-sitemap"):
            continue
        entries.append(_auto(r))
    out = []
    for e in entries:
        items = [rows[w] for w in e["watch"] if w in rows and rows[w].get("status") != "dismissed"]
        item = items[0] if items else None
        versions = [reg["versions"][v] for v in e["versions"] if v in reg["versions"]]
        eff = parse_date(e["effective"]) or parse_date((item or {}).get("effective_on")) or \
            (versions[0]["valid_from"] if versions else None)
        pub = parse_date(e["published"]) or parse_date((item or {}).get("published_on")) or \
            parse_date(versions[0].get("published_on") if versions else None) or \
            (parse_date(versions[0].get("recorded_at")) if versions else None)
        if eff is None and e["kind"] in ("notice", "final", "correction") and pub:
            eff = pub                                   # a notice without a stated date applies once it's out
        confirmed = bool(item and item.get("kind") != "expected") or any(
            i.get("kind") == "expected" and i.get("status") == "confirmed" for i in items)
        e.update(effective_on=eff, published_on=pub, confirmed=confirmed,
                 source_url=(item or {}).get("url") or e["url"] or (versions[0].get("url") if versions else None)
                 or (sources.BY_ID[e["source_id"]].url if e["source_id"] in sources.BY_ID else None),
                 item=item)
        out.append(e)
    # a release ends when the next one in its series takes effect; a proposal is done once its final rule is out
    by_series: dict[str, list[dict]] = {}
    for e in out:
        e["ends_on"] = parse_date(e["ends"])
        if e["series"] and e["effective_on"] and not e["ends_on"]:
            by_series.setdefault(e["series"], []).append(e)
    for group in by_series.values():
        group.sort(key=lambda x: x["effective_on"])
        for a, b in zip(group, group[1:]):
            a["ends_on"] = a["ends_on"] or b["effective_on"]
    finals = {(e["series"], e["effective_on"]) for e in out if e["series"] and e["kind"] != "proposed"
              and e["published_on"] and e["published_on"] <= today and not (e["expected"] and not e["confirmed"])}
    for e in out:
        e["superseded"] = e["kind"] == "proposed" and any(
            s in ("ipps", "opps", "pfs") and d == e["effective_on"] for s, d in finals if e["id"].startswith(s))
    items_out = []
    for e in out:
        eff, pub = e["effective_on"], e["published_on"]
        if not _in_window(e, date_from, date_to):
            continue
        status = _status(e, today)
        ready, deployed = _readiness(e, e["item"], reg)
        short, long_name = PUBLISHERS[e["who"]]
        items_out.append({
            "id": e["id"], "plain_title": e["title"], "what_changes": e["what"], "who_publishes": short,
            "publisher_name": long_name, "source_url": e["source_url"], "effective_on": eff, "published_on": pub,
            "deployed_on": deployed, "ends_on": e["ends_on"], "dates_approximate": e["approx"],
            "status": status, "status_label": STATUS_LABEL[status], "kind": e["kind"],
            "areas": list(e["areas"]), "affects": list(e["affects"]),
            "here": _here(e["item"]) if e["major"] and e["here"] else None,
            "demo_patients": _demo(e, dates), "what_we_do": e["todo"], "readiness": ready,
            "terms": [t for t in e["terms"] if t in GLOSSARY], "importance": "major" if e["major"] else "minor",
            "series": e["series"], "watch_ids": [w for w in e["watch"] if w in rows], "version_ids":
                [v for v in e["versions"] if v in reg["versions"]]})
    items_out.sort(key=lambda i: (i["effective_on"] or i["published_on"] or dt.date.max, i["id"]))
    return {"items": items_out, "summary": summary(items_out, today)}


def _in_window(e: dict, lo: dt.date, hi: dt.date) -> bool:
    eff, pub, ends = e["effective_on"], e["published_on"], e["ends_on"]
    if eff is None and pub is None:
        return True                                     # undated: shown until someone dates or dismisses it
    if pub and lo <= pub <= hi:
        return True
    if eff is None:
        return False
    return eff <= hi and (ends is None or ends > lo)


def summary(items: list[dict], today: dt.date, days: int = 90) -> dict:
    by_status = {k: 0 for k in STATUS_LABEL}
    for i in items:
        by_status[i["status"]] += 1
    until = today + dt.timedelta(days=days)
    soon = [i for i in items if i["effective_on"] and today <= i["effective_on"] <= until]
    return {"total": len(items), "major": sum(1 for i in items if i["importance"] == "major"),
            "by_status": by_status,
            "next_90_days": {"from": today, "to": until, "count": len(soon),
                             "major": sum(1 for i in soon if i["importance"] == "major"),
                             "item_ids": [i["id"] for i in soon]}}


def last_checked(con) -> dict:
    """When the change watch last checked its sources, and when it checks next."""
    row = con.execute("SELECT max(last_checked_ts), count(*) FILTER (WHERE last_status IN ('ok', 'no_change')), "
                      "count(*) FILTER (WHERE last_status = 'failed'), min(next_check_ts) FROM cw_source "
                      "WHERE polling_allowed").fetchone()
    return {"at": row[0], "sources_checked": row[1], "sources_failed": row[2], "next_check_at": row[3]}

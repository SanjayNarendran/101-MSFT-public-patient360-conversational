"""Every rate the population's findings are drawn at, with its source and how it was reached.

Two lenses. The coding baseline (RATES, EVENT) is a large system with an established coding compliance program: code
accuracy near the industry's 95% standard, DRG-changing findings on 5 to 8% of discharges with missed CC/MCC more
common than unsupported ones, E/M and emergency levels wrong on about 1 visit in 10 split about evenly, and POA as
published. CERT's improper-payment rates and OIG's audit findings are Medicare audit rates, sampled from claims chosen
for review: they never set the baseline, and price only the payer-audit lens (AUDIT): what a Medicare review would put
at risk, shown as "At risk on Medicare review" in the module pages and the denials module.

basis:
- published: the figure as printed in the source.
- derived: arithmetic on published figures, shown in `how`.
- calibrated: an event rate tuned so a published dollar rate comes out (the dollar rate is the target tested).
- assumption: no public figure; a stated Simulated choice.

The build writes each rate with the value it realized to the pop_rate table; tests/test_population.py checks every
realized value against its target within the tolerance listed here. rates.md lists the same rates for people.
"""
from __future__ import annotations

from ccc.synth.population_sources import src

GOLDMAN_2011 = src(
    "The accuracy of present-on-admission reporting in administrative data (Health Serv Res 2011;46(6 Pt 1))",
    "Goldman LE et al.", "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3393034/", "2011",
    "POA agreed with chart review 74%; over-reported 13.7%, under-reported 11.9%")
CERT_2026 = src(
    "2026 Medicare Fee-for-Service Supplemental Improper Payment Data", "CMS",
    "https://www.cms.gov/files/document/2026-medicare-fee-service-supplemental-improper-payment-data.pdf", "2026-11",
    "Part A IPPS: upcoding errors 0.4% of payments (Table K6), underpayments 0.3% (Table M4); improper rate by length "
    "of stay 0 or 1 day 23.2%, 2 days 10.1%, 3 days 6.0%, 4 days 4.0%, 5 days 4.4%, more than 5 days 1.7% (Table B7); "
    "medical necessity 49.9% of IPPS improper payments (Table J4); one-level E/M improper rates 99233 14.9%, 99285 "
    "14.1%, 99223 9.8%, 99215 9.2%, 99205 11.0%, 99284 3.6%, 99239 3.5%, 99212 3.7%, 99204 2.3%, 99203 1.8%, 99213 "
    "1.6%, 99214 1.4%, 99232 1.0%, 99231 5.9%, 99222 0.4% (Table K2); improper rate adjusted for Part A to B rebilling "
    "5.2% to 4.5% (Table A1)")
ACDIS_2026 = src(
    "CDI Week 2026 Industry Survey", "ACDIS", "https://acdis.org/sites/acdis/files/cdi-week/Industry-Report-CDI-Week-2026.pdf",
    "2026-09", "Denials: clinical validation 41.6%, medical necessity 22.7%, DRG validation 18.1%; top-five denied "
    "diagnoses: sepsis 89%, respiratory failure 80%, encephalopathy 57%, malnutrition 52%; most common per-reviewer "
    "query rate 31-40%; 41% of programs report 91-100% query agreement")
KODIAK_2026 = src(
    "State of the healthcare revenue cycle, March 2026 benchmarking report", "Kodiak Solutions",
    "https://www.kodiaksolutions.io/internal/benchmarking_reports/march_2026_benchmarking_intelligence_report",
    "2026-03", "2025 initial denial rates, inpatient: Medicaid 44%, commercial 21%, managed Medicaid 18%, Medicare "
    "Advantage 11%, Medicare 5%; outpatient: Medicaid 30%, commercial 11%, managed Medicaid 11%, Medicare Advantage 9%, "
    "Medicare 3%; clinical initial denial overturn rate 42.1%", "Read from the report's chart images (rounded)")
OIG_MALNUTRITION = src(
    "Hospitals Overbilled Medicare $1 Billion by Incorrectly Assigning Severe Malnutrition Diagnosis Codes (A-03-17-00010)",
    "HHS OIG", "https://oig.hhs.gov/oas/reports/region3/31700010.pdf", "2020-07-13",
    "82 percent of the claims reviewed were not correctly billed (164 of 200)")
OIG_SEPSIS = src(
    "Medicare could put billions of dollars to better use by adjusting payments to the updated sepsis definition "
    "(OEI-02-24-00230)", "HHS OIG", "https://oig.hhs.gov/documents/evaluation/11987/OEI-02-24-00230.pdf", "2026-11-16",
    "615,007 FY2024 stays with sepsis but not severe sepsis or shock; 407,389 would be paid less under Sepsis-3")
OIG_HUMANA = src(
    "Medicare Advantage compliance audit of specific diagnosis codes, HumanaChoice H5216 (A-05-24-00010)", "HHS OIG",
    "https://oig.hhs.gov/reports/all/2026/medicare-advantage-compliance-audit-of-specific-diagnosis-codes-that-humanachoice-contract-h5216-submitted-to-cms/",
    "2026-09", "178 of 220 high-risk diagnosis codes not supported by the medical records")
OIG_MODIFIER59 = src(
    "Use of modifier 59 to bypass Medicare's National Correct Coding Initiative edits (OEI-03-02-00771)", "HHS OIG",
    "https://oig.hhs.gov/reports/all/2005/use-of-modifier-59-to-bypass-medicares-national-correct-coding-initiative/",
    "2005-11", "40 percent of code pairs billed with modifier 59 didn't meet program requirements")
GRIFFIN_2020 = src(
    "Are ICD-10 codes accurate for identifying postpartum hemorrhage? (Am J Obstet Gynecol 2020;222(1 Suppl):S227)",
    "Griffin M et al.", "https://www.ajog.org/article/S0002-9378(19)31723-5/fulltext", "2020-01",
    "160 of 206 transfused postpartum hemorrhages (77.6%) coded, 46 (22.3%) not: nearly 1 in 4")
PROBLEM_LIST = src(
    "Problem list completeness in electronic health records (J Am Med Inform Assoc 2016;23(6):1107)", "JAMIA",
    "https://academic.oup.com/jamia/article/23/6/1107/2399255", "2016", "Problem lists were 43% to 80% complete")
NCHS_BIRTH = src(
    "Birth certificate data quality, New York City validation", "CDC NCHS", "https://stacks.cdc.gov/view/cdc/79113",
    "2016", "Sensitivity below 40% for several obstetric items")
AHIMA_95 = src(
    "In Pursuit of Compatible Coding Audit Benchmarks (Journal of AHIMA)", "AHIMA (Stanfill)",
    "https://journal.ahima.org/Portals/0/archives/AHIMA%20files/In%20Pursuit%20of%20Compatible%20Coding%20Audit%20Benchmarks.pdf",
    "n.d.", "95% coding accuracy is the de facto industry standard; its worked 25-case audit changed 3 DRGs (88% DRG "
    "accuracy), all from diagnosis codes, several of them CC or MCC")
AMBCI_2025 = src(
    "Impact of Coding Accuracy on Hospital Revenue: 2025 Report", "AMBCI",
    "https://ambci.org/medical-billing-and-coding-certification-blog/impact-of-coding-accuracy-on-hospital-revenue-2025-report",
    "2025-11-24", "95-98% claim-level accuracy is a realistic minimum for high-acuity hospitals; at least 98% DRG "
    "agreement in audits as the inpatient target")
AAPC_ED = src(
    "Case Study Targets E/M Services in the ED", "AAPC Knowledge Center",
    "https://www.aapc.com/blog/90599-case-study-targets-e-m-services-in-the-ed/", "2024-06-03",
    "1,173 emergency E/M levels were 86% accurate: 9% overcoded, 3% undercoded, 2% other; ICD-10-CM codes 87% accurate, "
    "4% incorrect and the rest of the errors supported codes not added")
KING_2001 = src(
    "Accuracy of CPT Evaluation and Management Coding by Family Physicians (J Am Board Fam Pract 2001;14(3):184-92)",
    "King MS, Sharp L, Lipsky MS", "https://www.jabfm.org/content/jabfp/14/3/184.full.pdf", "2001",
    "Established patient visits agreed with expert coders 52% of the time, undercoded 33%, overcoded 16%; new patient "
    "visits agreed 17%, overcoded 82%")
ACDIS_2024 = src(
    "Early query data from the 2024 CDI Week Industry Survey", "ACDIS",
    "https://acdis.org/articles/note-associate-editorial-director-early-query-data-2024-industry-survey-your-experience",
    "2024-07-11", "Most common query rate 31-40% of reviewed cases (29.69% of programs), next 21-30% (21.09%); 73.44% "
    "report a 91-100% response rate; just over 40% report a 91-100% agreement rate")
CMS_RATE_2027 = src(
    "Announcement of Calendar Year (CY) 2027 Medicare Advantage Capitation Rates and Part C and Part D Payment Policies",
    "CMS", "https://www.cms.gov/files/document/2027-announcement.pdf", "2026-04",
    "FFS USPCC (non-ESRD): current projected 2027 $1,297.74 a month; prior projected 2026 $1,230.52 a month")
ACDIS_QA = src(
    "Q&A: Measuring CDI specialist productivity", "ACDIS", "https://acdis.org/articles/qa-measuring-cdi-specialist-productivity",
    "n.d.", "Benchmarks of a 20-25% query rate, a 90% response rate and an 80% agreement rate, which a mature program "
    "can push to 85%")
POLICY_CCH = src(
    "Payment policy CC.PP.073, Sepsis Diagnosis", "Carolina Complete Health",
    "https://network.carolinacompletehealth.com/content/dam/centene/carolinacompletehealth/policies/payment-policies/CC.PP.073.pdf",
    "2026-02-26", "Sepsis-3 criteria, last review 11/2025 (registry rule PAYER-CCH-SEPSIS, version CC.PP.073-2025-11, "
    "valid from 26 February 2026)")
POLICY_BCBSNC = src(
    "Update: DRG pre-payment review starting November 26, 2025", "Blue Cross NC",
    "https://www.bcbsnc.com/providers/provider-news/2026/update-drg-pre-payment-review-starting-11-26-25", "2026-05-26",
    "DRG pre-payment review effective 26 November 2025")
ASSUMED = {"title": "Simulated assumption", "publisher": "Coding command center", "url": None, "date": "2026-12-14",
           "figure": "No public figure; a stated choice for the synthetic population"}


def R(rid, module, ftype, label, target, tolerance, unit, basis, source, how=None):
    return {"rate_id": rid, "module": module, "type": ftype, "label": label, "target": target, "tolerance": tolerance,
            "unit": unit, "basis": basis, "source": source, "how": how}


# Event rates the generator draws at. The calibrated ones were tuned on full builds so the DRG change rate and its
# direction (ip_drg_change, ip_drg_up_share) come out; rates.md records the tuning.
EVENT = {
    "ip_documented_not_coded": 0.057,    # share of discharged non-delivery inpatient accounts (calibrated)
    "ip_too_vague": 0.025,               # (calibrated with the line above)
    "ip_coded_unsupported": 0.060,       # (calibrated)
    "ip_sequencing": 0.003,              # assumption
    "ip_malnutrition_billed": 0.0115,    # E43 on the claim and supported by the record (assumption)
    "ip_query_opportunity": 0.071,       # derived: 35.5% query-worthy x 20% left without a query (assumption)
    "cdi_review": 0.70,                  # share of non-delivery inpatient accounts CDI reviews (assumption)
    "cdi_query": 0.355,                  # of reviewed accounts (ACDIS: 31-40% most common, midpoint)
    "cdi_agree": 0.85,                   # of answered queries (ACDIS Q&A: 80% benchmark, 85% for a mature program)
    "status_ur_share": 0.25,             # share of CERT's medical-necessity rate left after utilization review (assumption)
    "obs_should_be_inpatient": 0.02,     # assumption
    "invalid_oct_peak": 0.60,            # planted: share of FY2027 accounts with a changed code coded the old way on
    "invalid_oct_days": 30.0,            # 1 October 2026, falling by e every 30 days (assumption)
    "ed_level_error": 0.10,              # emergency levels wrong (AAPC case: 14% before education; 8-12% target)
    "ed_level_down_share": 0.55,         # of those, overcoded (AAPC case: overcoding leads, 9% to 3%)
    "em_level_error": 0.10,              # hospital and office E/M levels wrong (8-12% target)
    "em_level_down_share": 0.45,         # of those, overcoded (King 2001: established visits undercoded 33%, over 16%)
    "ed_uncertain": 0.02,                # assumption
    "ed_facility_level": 0.05,           # assumption
    "office_new_share": 0.08,            # assumption
    "cigna_em_downcode": 0.10,           # assumption
    "arthroscopy_pair": 0.25,            # share of arthroscopies billing 29877 with 29881 (assumption)
    "modifier59_unsupported": 0.10,      # internal rate after claim scrubbing (assumption); OIG's 40% is the audit lens
    "colonoscopy_high_risk_unsupported": 0.05,  # assumption
    "hcc_gap": 0.06,                     # assumption
    "hcc_high_risk_billed": 0.005,       # pre-bill HCC edits keep most off the claim (assumption)
    "hcc_high_risk_unsupported": 0.50,   # internal rate (assumption); OIG's 80.91% is the audit lens
    "pph": 0.03,                         # assumption
    "severe_preeclampsia": 0.02,         # assumption
    "antepartum_on_delivery": 0.10,      # of severe preeclampsia deliveries (assumption)
    "blood_loss_anemia_query": 0.02,     # assumption
    "transfusion_given_pph": 0.25,       # assumption
    "newborn_mismatch": 0.02,            # assumption
    "parity_mismatch": 0.03,             # assumption
    "sterilization_with_cesarean": 0.08, # assumption
    "laceration_repair": 0.25,           # assumption
    "cch_sepsis_denial": 0.90,           # of CCH sepsis claims without Sepsis-3 support after the policy date (assumption)
    "bcbsnc_prepay_extra": 0.08,         # extra DRG validation denials after 26 November 2025 (assumption)
    "drift_huntersville_level5": 0.12,   # planted: extra 99285 share at Huntersville from 1 May 2026 (assumption)
    "drift_huntersville_factor": 1.8,    # planted: its overcoding rate times this (assumption)
    "drift_oakfield_vague": 4.0,       # planted: heart failure too_vague rate times this at Oakfield from 1 Aug 2026
}

STATUS_BY_LOS = {"0-1": 0.232, "2": 0.101, "3": 0.060, "4": 0.040, "5": 0.044, "6+": 0.017}   # CERT 2026 Table B7
MEDICAL_NECESSITY_SHARE = 0.499                                                             # CERT 2026 Table J4
# A stay denied for medical necessity is rebilled under Part B. CERT's rebilling adjustment takes the IPPS rate from
# 5.2% to 4.5% (Table A1) and medical necessity is 49.9% of IPPS improper payments (Table J4), so a rebill recovers
# 0.7 / (5.2 x 0.499) = 27% of a denied stay's payment (derived).
PART_B_RECOVERY = round((5.2 - 4.5) / (5.2 * MEDICAL_NECESSITY_SHARE), 4)   # 0.2698
POA_OVER, POA_UNDER = 0.137, 0.119
DENIAL_INPATIENT = {"medicare": 0.05, "medicare_advantage": 0.11, "medicaid_ffs": 0.44, "medicaid_plan": 0.18,
                    "commercial": 0.21, "self_pay": 0.0}
DENIAL_OUTPATIENT = {"medicare": 0.03, "medicare_advantage": 0.09, "medicaid_ffs": 0.30, "medicaid_plan": 0.11,
                     "commercial": 0.11, "self_pay": 0.0}
DENIAL_CATEGORY = {"clinical_validation": 0.416, "medical_necessity": 0.227, "drg_validation": 0.181, "technical": 0.176}
OVERTURN = 0.421
SEPSIS3_UNSUPPORTED = round(407389 / 615007, 4)     # 0.6624
MALNUTRITION_UNSUPPORTED = 0.82
HCC_HIGH_RISK_UNSUPPORTED = round(178 / 220, 4)     # 0.8091
PPH_NOT_CODED = round(46 / 206, 4)                  # 0.2233
MODIFIER59_UNSUPPORTED = 0.40
PROBLEM_LIST_MISSING = round(1 - (0.43 + 0.80) / 2, 4)   # 0.385
BIRTH_CERT_MISS = 0.60
ELIXHAUSER_OMIT = 0.05
ED_LEVEL_DOWN = {"99285": 0.141, "99284": 0.036}
PRO_LEVEL_DOWN = {"99233": 0.149, "99223": 0.098, "99215": 0.092, "99205": 0.110, "99239": 0.035, "99212": 0.037,
                  "99204": 0.023, "99203": 0.018, "99213": 0.016, "99214": 0.014, "99232": 0.010, "99231": 0.059,
                  "99222": 0.004}
IP_UP_DOLLARS, IP_DOWN_DOLLARS = 0.003, 0.004       # CERT 2026 Tables M4 and K6
# The audit-lens figures above (CERT's status, E/M and IPPS rates; OIG's malnutrition, high-risk HCC and modifier 59
# rates) price AUDIT below; the baseline draws at EVENT. SEPSIS3_UNSUPPORTED marks which sepsis stays a payer applying
# Sepsis-3 (Carolina Complete Health) would dispute, so it belongs to the payer lens too.
# The yearly risk-adjustment value of one point of CMS-HCC V28 risk score: the national FFS per capita cost (USPCC,
# non-ESRD) of the payment year, times 12. Illustrative: a plan's payment uses its county benchmark and bid, and an ACO
# its own benchmark. Visits in 2025 set payment year 2026's score, visits in 2026 payment year 2027's.
RISK_DOLLARS_PER_POINT = {"hcc-v28-py2026": round(1230.52 * 12, 2), "hcc-v28-py2027": round(1297.74 * 12, 2)}
RISK_BASIS = ("CMS-HCC V28 coefficient (community, non-dual, aged) x the payment year's national FFS per capita cost "
              "(USPCC, non-ESRD: $1,297.74 a month for 2027, $1,230.52 for 2026) x 12; illustrative, since a plan is "
              "paid on its county benchmark and bid")
STATUS_SHORT_STAY = round(STATUS_BY_LOS["0-1"] * MEDICAL_NECESSITY_SHARE * EVENT["status_ur_share"], 4)   # 0.0289

RATES = [
    R("code_accuracy", "inpatient", "coded_unsupported", "Billed codes the record supports", 0.95, 0.01,
      "share of billed codes: diagnoses, procedures, CPT and HCPCS lines and emergency facility levels", "published",
      AHIMA_95, "1 minus the code-changing findings over the billed codes. AMBCI 2025: 95-98% claim-level accuracy."),
    R("ip_drg_change", "inpatient", "documented_not_coded", "Discharges whose findings change the DRG", 0.065, 0.015,
      "share of discharged medical and surgical stays", "derived", AMBCI_2025,
      "5 to 8% of discharges, midpoint: above the 2% a 98% DRG agreement target allows (AMBCI) and below the 12% of "
      "AHIMA's worked 25-case audit (3 DRGs changed), a sample chosen for review."),
    R("ip_drg_up_share", "inpatient", "documented_not_coded", "DRG changes that raise the DRG", 0.625, 0.05,
      "share of discharges whose DRG changes", "derived", AAPC_ED,
      "Missed codes outnumber incorrect ones about 2 to 1 in audits (AAPC: 9% of diagnosis codes supported and not added "
      "against 4% incorrect), read as 60 to 65% of DRG changes up."),
    R("ed_level_error", "emergency", "level", "Emergency visit levels the record supports at another level",
      EVENT["ed_level_error"], 0.015, "share of emergency professional visits outside Huntersville's planted drift",
      "derived", AAPC_ED, "An audited program within 8-12%, below the 14% AAPC's case found before education."),
    R("em_level_error", "profee", "level", "Hospital and office E/M levels the record supports at another level",
      EVENT["em_level_error"], 0.015, "share of hospital inpatient and office E/M visits", "derived", KING_2001,
      "An audited program within 8-12%; King's family physicians coding their own visits disagreed with experts far more."),
    R("level_down_share", "profee", "level", "Level errors that are overcoded", 0.50, 0.06, "share of level findings",
      "derived", KING_2001, "Overcoding leads in emergency levels (AAPC: 9% over, 3% under) and undercoding in "
      "established office visits (King: 33% under, 16% over); about even overall."),
    R("poa_over", "quality", "poa", "POA flags reported Y when the condition arose in the hospital", POA_OVER, 0.01,
      "share of POA-sensitive secondary diagnoses", "published", GOLDMAN_2011),
    R("poa_under", "quality", "poa", "POA flags reported N when the condition was present on admission", POA_UNDER, 0.01,
      "share of POA-sensitive secondary diagnoses", "published", GOLDMAN_2011),
    R("status_short_stay", "status", "status", "Inpatient stays of 0 to 1 day that fit observation", STATUS_SHORT_STAY,
      0.008, "share of 0 to 1 day stays", "assumption", CERT_2026,
      "A quarter of CERT's Medicare rate for these stays (23.2% improper x 49.9% medical necessity) remains after "
      "utilization review (assumption); CERT's full rate prices the audit lens."),
    R("cdi_query_rate", "inpatient", "query_open", "CDI queries per reviewed account", EVENT["cdi_query"], 0.015,
      "share of CDI-reviewed accounts", "derived", ACDIS_2024, "midpoint of 31% to 40%, the most common range"),
    R("sepsis3_unsupported", "denials", "coded_unsupported",
      "Sepsis stays without severe sepsis or shock that Sepsis-3 doesn't support (payer lens)", SEPSIS3_UNSUPPORTED,
      0.03, "share of sepsis stays without R65.2x", "derived", OIG_SEPSIS,
      "407,389 / 615,007; marks the stays Carolina Complete Health's Sepsis-3 policy would dispute"),
    R("denial_cv_share", "denials", "coded_unsupported", "Clinical validation share of inpatient denials",
      DENIAL_CATEGORY["clinical_validation"], 0.03, "share of inpatient denials outside the planted payer policies",
      "published", ACDIS_2026),
    R("denial_medicare_ip", "denials", "coded_unsupported", "Medicare inpatient initial denial rate",
      DENIAL_INPATIENT["medicare"], 0.01, "share of Medicare inpatient claims with a remit", "published", KODIAK_2026),
    R("denial_ma_ip", "denials", "coded_unsupported", "Medicare Advantage inpatient initial denial rate",
      DENIAL_INPATIENT["medicare_advantage"], 0.015, "share of MA inpatient claims with a remit", "published", KODIAK_2026),
    R("pph_not_coded", "births", "documented_not_coded", "Documented postpartum hemorrhages not coded", PPH_NOT_CODED,
      0.05, "share of deliveries with a documented hemorrhage", "published", GRIFFIN_2020),
    R("problem_list_missing", "crossrecord", "record_mismatch", "Chronic HCC conditions on the claim, missing from the "
      "problem list", PROBLEM_LIST_MISSING, 0.02, "share of patients with a coded chronic HCC condition", "derived",
      PROBLEM_LIST, "1 - midpoint of 43% to 80% complete"),
    R("birth_cert_transfusion", "crossrecord", "record_mismatch", "Birth certificate worksheets missing a maternal "
      "transfusion", BIRTH_CERT_MISS, 0.08, "share of deliveries with a transfusion", "derived", NCHS_BIRTH,
      "sensitivity under 40% read as at least 60% missed"),
]


def A(rid, module, label, rate, source, how, applies):
    return {"rate_id": rid, "module": module, "label": label, "rate": rate, "source": source, "how": how,
            "applies": applies, "lens": "Medicare audit rate"}


# The payer-audit lens: Medicare audit rates applied to this system's Medicare claims, as the dollars a review would
# put at risk (population_exposure.py). Never drawn as findings.
AUDIT = [
    A("cert_status", "status", "Inpatient stays CERT finds should have been outpatient", STATUS_BY_LOS, CERT_2026,
      "Improper rate by length of stay (Table B7) x 49.9% medical necessity (Table J4) x the 73% of the DRG payment a "
      "Part B rebill doesn't recover", "Medicare inpatient claims"),
    A("cert_ipps_upcoding", "inpatient", "IPPS upcoding", IP_DOWN_DOLLARS, CERT_2026,
      "0.4% of IPPS payments (Table K6)", "Medicare inpatient claims"),
    A("oig_malnutrition", "inpatient", "Severe malnutrition claims OIG found unsupported", MALNUTRITION_UNSUPPORTED,
      OIG_MALNUTRITION, "82% x the payment difference when the claim regroups without E43",
      "Medicare inpatient claims with E43"),
    A("cert_em_level", "profee", "Hospital and office E/M levels CERT finds one level too high", PRO_LEVEL_DOWN,
      CERT_2026, "One-level improper rate by code (Table K2) x the fee difference to the level below",
      "Medicare E/M lines"),
    A("cert_ed_level", "emergency", "Emergency levels CERT finds one level too high", ED_LEVEL_DOWN, CERT_2026,
      "One-level improper rate by code (Table K2) x the fee difference to the level below", "Medicare emergency visits"),
    A("oig_hcc_high_risk", "hcc", "High-risk diagnosis codes OIG found unsupported", HCC_HIGH_RISK_UNSUPPORTED,
      OIG_HUMANA, "80.91% x the code's yearly risk-adjustment value (its V28 coefficient over the history code's, x "
                  "the payment year's FFS per capita cost x 12)",
      "Medicare Advantage visits with a high-risk code"),
    A("oig_modifier59", "outpatient", "Modifier 59 pairs OIG found unsupported", MODIFIER59_UNSUPPORTED, OIG_MODIFIER59,
      "40% x what the bundled line adds to the claim under the multiple endoscopy rule",
      "Medicare arthroscopy pairs billed with modifier 59"),
]

SOURCES = {"goldman_2011": GOLDMAN_2011, "cert_2026": CERT_2026, "acdis_2026": ACDIS_2026, "kodiak_2026": KODIAK_2026,
           "acdis_2024": ACDIS_2024, "acdis_qa": ACDIS_QA, "aapc_ed": AAPC_ED, "king_2001": KING_2001,
           "ambci_2025": AMBCI_2025, "cms_rate_2027": CMS_RATE_2027,
           "oig_malnutrition": OIG_MALNUTRITION, "oig_sepsis": OIG_SEPSIS, "oig_humana": OIG_HUMANA,
           "oig_modifier59": OIG_MODIFIER59, "griffin_2020": GRIFFIN_2020, "problem_list": PROBLEM_LIST,
           "nchs_birth": NCHS_BIRTH, "ahima_95": AHIMA_95, "policy_cch": POLICY_CCH, "policy_bcbsnc": POLICY_BCBSNC,
           "assumption": ASSUMED}

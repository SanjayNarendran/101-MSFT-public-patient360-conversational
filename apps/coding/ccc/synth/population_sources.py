"""Public figures the population is scaled to, each with its source, as read on 14 December 2026.

Volumes start from the system profile (data/profiles/<system>.json: Medicare discharges by DRG, Medicare IPPS cases,
births and deliveries per hospital) and these stated factors. Rates for findings live in population_rates.py.
Every figure here is real and public; the encounters built from them are Simulated.
"""
from __future__ import annotations

RETRIEVED = "2026-12-14"


def src(title: str, publisher: str, url: str, date: str, figure: str, note: str | None = None) -> dict:
    out = {"title": title, "publisher": publisher, "url": url, "date": date, "figure": figure, "retrieved": RETRIEVED}
    if note:
        out["note"] = note
    return out


# --- CMS hospital cost reports (Worksheet S-3), the all-payer to Medicare factor per CCN ------------------------------
COST_REPORT = src(
    "Hospital Provider Cost Report, 2024", "CMS", "https://data.cms.gov/provider-compliance/cost-reports/hospital-provider-cost-report",
    "2026-10-05", "Total Discharges (V + XVIII + XIX + Unknown), Total Discharges Title XVIII, Total Days",
    "Adults and pediatrics, newborns excluded. Data API dataset 44060663-47d8-4ced-a115-b53b4c270acb.")
# ccn: (fiscal year begin, end, total discharges, Title XVIII discharges, Title XIX discharges, total days)
COST_REPORT_2024 = {
    "340003": ("2023-10-01", "2024-09-30", 3548, 823, 155, 15769),
    "340014": ("2024-01-01", "2024-12-31", 43144, 7315, 1232, 262302),
    "340015": ("2024-01-01", "2024-12-31", 9224, 1562, 312, 47446),
    "340053": ("2024-01-01", "2024-12-31", 28923, 4233, 976, 174621),
    "340085": ("2024-01-01", "2024-12-31", 3863, 387, 169, 14106),
    "340141": ("2024-01-01", "2024-12-31", 41017, 10827, 1340, 253200),
    "340148": ("2024-01-01", "2024-12-31", 487, 75, 5, 1296),
    "340158": ("2024-01-01", "2024-12-31", 5138, 1623, 181, 19548),
    "340171": ("2024-01-01", "2024-12-31", 9649, 2070, 187, 44607),
    "340183": ("2024-01-01", "2024-12-31", 8402, 2036, 170, 41103),
    "340190": ("2024-01-01", "2024-12-31", 2837, 584, 73, 8547),
    "340195": ("2024-01-01", "2024-12-31", 2033, 572, 3, 7010),
    "341307": ("2024-01-01", "2024-12-31", 134, 50, 2, 3012),
    "420080": ("2024-02-01", "2024-12-31", 4989, 2006, 126, 17245),
    "420089": ("2024-02-01", "2024-12-31", 4027, 856, 40, 14831),
}
# CCN 420101 (Coastal Carolina) has no 2023 or 2024 cost report row in the dataset; its factor is the median of the
# system's other South Carolina hospitals (stated in population_volumes.py).

# --- Ratios from national and system sources ------------------------------------------------------------------------
ED_VISITS_PER_DISCHARGE = 3.89  # illustrative assumption for Contoso

HCUP_FAST_STATS_2023 = src(
    "HCUP Fast Stats, national trends in inpatient stays and emergency department visits (2023 data)", "AHRQ",
    "https://datatools.ahrq.gov/hcup-fast-stats/", "2026-02",
    "Stays 33,718,585 (Medicare 13,858,356; Medicaid 7,494,257; private 9,770,277; self-pay 1,399,985). ED visits "
    "142,193,558, of which 20,973,122 resulted in admission; ED visits by payer: Medicare 37,022,718; Medicaid "
    "43,575,392; private 42,634,513; self-pay 12,950,844")
ED_ADMITTED_SHARE = round(20973122 / 142193558, 4)            # 0.1475
INPATIENT_PAYER_SHARE = {                                     # of stays with these four payers
    "medicare": 13858356, "medicaid": 7494257, "private": 9770277, "self_pay": 1399985}
ED_PAYER_SHARE = {"medicare": 37022718, "medicaid": 43575392, "private": 42634513, "self_pay": 12950844}

NHAMCS_2022 = src(
    "NHAMCS 2022 Emergency Department Summary Tables, Table 23", "CDC NCHS",
    "https://www.cdc.gov/nchs/data/nhamcs/web_tables/2022-nhamcs-ed-web-tables.pdf", "2024-10-30",
    "Admit to observation unit 2.5% of ED visits")
ED_OBSERVATION_SHARE = 0.025

MEDPAC_2026 = src(
    "A Data Book: Health Care Spending and the Medicare Program, Charts 6-11 and 7-8", "MedPAC",
    "https://www.medpac.gov/wp-content/uploads/2026/07/July2026_MedPAC_DataBook_Sec7_SEC.pdf", "2026-07",
    "Outpatient observation stays 29 per 1,000 FFS beneficiaries (CY2024); IPPS stays 197 per 1,000 (FY2024)")
OBSERVATION_PER_DISCHARGE = round(29 / 197, 4)                # 0.1472

HCUP_NASS = src(
    "Nationwide Ambulatory Surgery Sample overview", "AHRQ HCUP", "https://hcup-us.ahrq.gov/nassoverview.jsp", "2026",
    "13.5 million ambulatory surgery encounters in hospital-owned facilities (2024)")
OUTPATIENT_SURGERY_PER_DISCHARGE = round(13.5e6 / 33718585, 4)   # 0.4004

WEIDNER_2018 = src(
    "Burnout and Scope of Practice in New Family Physicians (Ann Fam Med 2018;16(3):200-205), Table 2",
    "Annals of Family Medicine", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5951247/", "2018-05",
    "Patient encounters per day: mean 20.3")
PCP_ENCOUNTERS_PER_DAY = 20.3
PCP_CLINIC_DAYS_PER_YEAR = 220   # assumption (Simulated): 44 weeks of 5 clinic days

KFF_MA_2026 = src(
    "Medicare Advantage in 2026: Enrollment Update and Key Trends, Appendix Figure 1", "KFF",
    "https://www.kff.org/medicare/medicare-advantage-in-2026-enrollment-update-and-key-trends/", "2026-06-05",
    "Medicare Advantage share of beneficiaries with Parts A and B: North Carolina 60.86%, South Carolina 49.20%")
MA_PENETRATION = {"NC": 0.6086, "SC": 0.4920}

NC_MCPAR_2025 = src(
    "Standard Plan MCPAR 2025, items D1I.1-D1I.2", "NC Medicaid (NC DHHS)",
    "https://medicaid.ncdhhs.gov/standard-plan-mcpar-2025/open", "2025-12-24",
    "Average monthly members 7/2024-6/2025: Healthy Blue 611,656; WellCare 495,738; UnitedHealthcare 480,165; "
    "AmeriHealth Caritas 393,750; Carolina Complete Health 279,434; statewide 3,127,610 (Medicaid Direct and "
    "Tailored Plans make up the rest)")
NC_MEDICAID_MEMBERS = {
    "nc-healthy-blue": 611656, "nc-wellcare": 495738, "nc-uhc-community": 480165, "nc-amerihealth": 393750,
    "nc-cch": 279434,
    # The rest of the 3,127,610 statewide members (Medicaid Direct, Tailored Plans, Tribal Option) is priced at the
    # fee-for-service rate, so it rolls up under NC Medicaid Direct here.
    "nc-medicaid-direct": 3127610 - (611656 + 495738 + 480165 + 393750 + 279434),
}

CMS_PART_B_2024 = src(
    "Medicare Physician & Other Practitioners - by Geography and Service, data year 2024", "CMS",
    "https://data.cms.gov/provider-summary-by-type-of-service/medicare-physician-other-practitioners/"
    "medicare-physician-other-practitioners-by-geography-and-service", "2026-05-21",
    "National services: 99281 5,830; 99282 144,826; 99283 981,836; 99284 4,532,507; 99285 9,078,142; 99212 "
    "6,770,557; 99213 69,283,490; 99214 103,737,268; 99215 12,922,225")
ED_LEVEL_SERVICES = {"99281": 5830, "99282": 144826, "99283": 981836, "99284": 4532507, "99285": 9078142}
OFFICE_LEVEL_SERVICES = {"99212": 6770557, "99213": 69283490, "99214": 103737268, "99215": 12922225}

# Every source above, for rates.md and the API's source tags.
ALL = {
    "cost_report_2024": COST_REPORT, "hcup_2023": HCUP_FAST_STATS_2023,
    "nhamcs_2022": NHAMCS_2022, "medpac_2026": MEDPAC_2026, "hcup_nass": HCUP_NASS, "weidner_2018": WEIDNER_2018,
    "kff_ma_2026": KFF_MA_2026, "nc_mcpar_2025": NC_MCPAR_2025, "cms_partb_2024": CMS_PART_B_2024,
}

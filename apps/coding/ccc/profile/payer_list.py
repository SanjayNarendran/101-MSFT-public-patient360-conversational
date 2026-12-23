"""Payers for a North Carolina and South Carolina health system, and the payer policies the engines check.

Payer pricing methods (read by ccc.drg.pricing):
- medicare_ipps / medicare_opps / medicare_pfs: CMS's IPPS, outpatient PPS (APC) and physician fee schedule files.
- nc_medicaid_drg: NC Medicaid's MS-DRG v44 weights times the hospital's NC base rate; NC Medicaid plans pay at least
  the fee-for-service rate (pct_of_ffs 1.0).
- pct_medicare: a percentage of the Medicare amount. For Medicare Advantage and commercial payers the percentages are
  illustrative, labeled Simulated: real contract rates are confidential. Medicaid outpatient claims use it too, as an
  illustrative stand-in for methods the app doesn't have.
- aprdrg_placeholder: SC Medicaid pays APR-DRG v42, which Solventum licenses; the app shows a labeled placeholder.
"""

from __future__ import annotations

SIM = "Simulated contract rate (illustrative): real contract terms are confidential."


def _pct(pct: float, note: str = SIM, prof_pct: float | None = None, out_pct: float | None = None) -> dict:
    return {"inpatient": {"method": "pct_medicare", "pct": pct, "basis": "contract_pct_medicare",
                          "illustrative": True, "note": note},
            "outpatient": {"method": "pct_medicare", "pct": out_pct if out_pct is not None else pct,
                           "basis": "contract_pct_medicare", "illustrative": True, "note": note},
            "professional": {"method": "pct_medicare", "pct": prof_pct if prof_pct is not None else pct,
                             "basis": "contract_pct_medicare", "illustrative": True, "note": note}}


NC_MEDICAID_OUT = {"method": "pct_medicare", "pct": 0.85, "basis": "illustrative", "illustrative": True,
                   "source_url": "https://medicaid.ncdhhs.gov/documents/files/spa-21-0005-outpatient-hospital/open",
                   "note": "NC Medicaid pays hospital outpatient claims from each hospital's outpatient ratio of cost "
                           "to charges (State Plan amendment 21-0005), which the app doesn't have; an illustrative "
                           "85 percent of Medicare's APC amount stands in."}

NC_MEDICAID_PROF = {"method": "pct_medicare", "pct": 0.95, "basis": "illustrative", "illustrative": True,
                    "note": "NC Medicaid's professional fee schedule isn't loaded (its portal forbids automated "
                            "download); priced at an illustrative 95 percent of Medicare."}

PAYERS: list[dict] = [
    {"payer_id": "medicare", "name": "Medicare fee-for-service", "short": "Medicare", "kind": "medicare",
     "state": None, "grouper": "msdrg_v44", "parent": "CMS",
     "pricing": {"inpatient": {"method": "medicare_ipps", "basis": "medicare_ipps"},
                 "outpatient": {"method": "medicare_opps", "basis": "medicare_opps"},
                 "professional": {"method": "medicare_pfs", "basis": "medicare_pfs"}}},
    {"payer_id": "ma-uhc", "name": "UnitedHealthcare Medicare Advantage", "short": "UHC Medicare Advantage",
     "kind": "medicare_advantage", "state": None, "grouper": "msdrg_v44", "parent": "UnitedHealthcare",
     "pricing": _pct(1.00, "Medicare Advantage in-network rate set at 100 percent of Medicare (illustrative, "
                           "Simulated).")},
    {"payer_id": "ma-humana", "name": "Humana Medicare Advantage", "short": "Humana Medicare Advantage",
     "kind": "medicare_advantage", "state": None, "grouper": "msdrg_v44", "parent": "Humana",
     "pricing": _pct(1.00, "Medicare Advantage in-network rate set at 100 percent of Medicare (illustrative, "
                           "Simulated).")},
    {"payer_id": "ma-aetna", "name": "Aetna Medicare Advantage", "short": "Aetna Medicare Advantage",
     "kind": "medicare_advantage", "state": None, "grouper": "msdrg_v44", "parent": "Aetna",
     "pricing": _pct(1.00, "Medicare Advantage in-network rate set at 100 percent of Medicare (illustrative, "
                           "Simulated).")},
    {"payer_id": "nc-medicaid-direct", "name": "NC Medicaid Direct", "short": "NC Medicaid Direct",
     "kind": "medicaid_ffs", "state": "NC", "grouper": "msdrg_v44_nc", "parent": "NC Medicaid",
     "pricing": {"inpatient": {"method": "nc_medicaid_drg", "basis": "nc_medicaid", "pct_of_ffs": 1.0},
                 "outpatient": NC_MEDICAID_OUT, "professional": NC_MEDICAID_PROF}},
]

for pid, name, short, parent in [
    ("nc-amerihealth", "AmeriHealth Caritas North Carolina", "AmeriHealth Caritas NC", "AmeriHealth Caritas"),
    ("nc-cch", "Carolina Complete Health", "Carolina Complete Health", "Centene"),
    ("nc-healthy-blue", "Healthy Blue NC", "Healthy Blue NC", "Elevance Health with Blue Cross NC"),
    ("nc-uhc-community", "UnitedHealthcare Community Plan of North Carolina", "UHC Community Plan NC",
     "UnitedHealthcare"),
    ("nc-wellcare", "WellCare of North Carolina", "WellCare NC", "Centene"),
]:
    PAYERS.append({
        "payer_id": pid, "name": name, "short": short, "kind": "medicaid_plan", "state": "NC",
        "grouper": "msdrg_v44_nc", "parent": parent,
        "pricing": {"inpatient": {"method": "nc_medicaid_drg", "basis": "nc_medicaid", "pct_of_ffs": 1.0,
                                  "note": "NC Medicaid health plans pay at least the fee-for-service rate; this "
                                          "plan is priced at the fee-for-service rate."},
                    "outpatient": NC_MEDICAID_OUT, "professional": NC_MEDICAID_PROF}})

PAYERS += [
    {"payer_id": "bcbsnc", "name": "Blue Cross and Blue Shield of North Carolina", "short": "Blue Cross NC",
     "kind": "commercial", "state": "NC", "grouper": "contract", "parent": "Blue Cross NC",
     "pricing": _pct(2.10, prof_pct=1.30, out_pct=2.50)},
    {"payer_id": "uhc", "name": "UnitedHealthcare (commercial)", "short": "UnitedHealthcare", "kind": "commercial",
     "state": None, "grouper": "contract", "parent": "UnitedHealthcare", "pricing": _pct(2.25, prof_pct=1.35, out_pct=2.65)},
    {"payer_id": "aetna", "name": "Aetna (commercial)", "short": "Aetna", "kind": "commercial", "state": None,
     "grouper": "contract", "parent": "Aetna", "pricing": _pct(2.20, prof_pct=1.30, out_pct=2.60)},
    {"payer_id": "cigna", "name": "Cigna Healthcare (commercial)", "short": "Cigna", "kind": "commercial",
     "state": None, "grouper": "contract", "parent": "Cigna", "pricing": _pct(2.30, prof_pct=1.40, out_pct=2.70)},
    {"payer_id": "sc-medicaid", "name": "South Carolina Healthy Connections Medicaid", "short": "SC Medicaid",
     "kind": "medicaid_ffs", "state": "SC", "grouper": "aprdrg_v42_placeholder", "parent": "SC DHHS",
     "pricing": {"inpatient": {"method": "aprdrg_placeholder", "basis": "illustrative", "pct": 0.85,
                               "illustrative": True,
                               "note": "SC Medicaid pays APR-DRG v42; Solventum licenses its grouper and weights, "
                                       "so this placeholder prices the MS-DRG at 85 percent of Medicare "
                                       "(illustrative)."},
                 "outpatient": {"method": "pct_medicare", "pct": 0.85, "basis": "illustrative", "illustrative": True,
                                "note": "SC Medicaid's outpatient hospital method isn't loaded; 85 percent of "
                                        "Medicare's APC amount (illustrative)."},
                 "professional": {"method": "pct_medicare", "pct": 0.85, "basis": "illustrative",
                                  "illustrative": True,
                                  "note": "SC Medicaid's physician fee schedule isn't loaded; 85 percent of "
                                          "Medicare (illustrative)."}}},
    {"payer_id": "bcbssc", "name": "BlueCross BlueShield of South Carolina", "short": "BlueCross SC",
     "kind": "commercial", "state": "SC", "grouper": "contract", "parent": "BlueCross SC",
     "pricing": _pct(2.05, prof_pct=1.25, out_pct=2.45)},
    {"payer_id": "self-pay", "name": "Self-pay", "short": "Self-pay", "kind": "self_pay", "state": None,
     "grouper": "contract", "parent": None,
     "pricing": {"inpatient": {"method": "pct_medicare", "pct": 1.00, "basis": "illustrative", "illustrative": True,
                               "note": "Self-pay accounts priced at 100 percent of Medicare, as many financial "
                                       "assistance policies do (illustrative)."},
                 "outpatient": {"method": "pct_medicare", "pct": 1.00, "basis": "illustrative", "illustrative": True,
                                "note": "100 percent of Medicare (illustrative)."},
                 "professional": {"method": "pct_medicare", "pct": 1.00, "basis": "illustrative",
                                  "illustrative": True, "note": "100 percent of Medicare (illustrative)."}}},
]


# ------------------------------------------------------------------------------------------- payer policies
# Each policy is a rule (kind payer_policy) with one version row per published version. Facts come from the
# change-feeds research and facts ledger of 14 December 2026; `verified` says whether the source was read directly.

NC_MEDICAID_BULLETIN = ("https://medicaid.ncdhhs.gov/blog/2026/07/10/transition-american-medical-association-"
                        "maternity-current-procedural-terminology-2027-code-changes")
NC_PLANS = ["nc-medicaid-direct", "nc-amerihealth", "nc-cch", "nc-healthy-blue", "nc-uhc-community", "nc-wellcare"]

POLICIES: list[dict] = [
    {"rule_id": "payer-bcbsnc-drg-prepayment-review", "module": "inpatient", "owner": "Revenue integrity",
     "title": "Blue Cross NC reviews DRG claims before payment",
     "payers": ["bcbsnc"],
     "versions": [
         {"version": "2025-11", "version_id": "policy-bcbsnc-drg-prepay-2025-11", "valid_from": "2025-11-26",
          "published_on": None, "verified": False,
          "source_url": "https://www.bcbsnc.com/providers/provider-news/2026/update-drg-pre-payment-review-starting-11-26-25",
          "body": {"applies_to": "inpatient DRG claims", "review": "clinical and DRG validation before payment",
                   "starts": "2025-11-26", "records": "medical records requested before payment"},
          "change_note": "DRG pre-payment review starts 26 November 2025."},
         {"version": "2026-09", "version_id": "policy-bcbsnc-drg-prepay-2026-09", "valid_from": "2026-09-01",
          "published_on": "2026-07-01", "verified": False,
          "source_url": "https://www.bcbsnc.com/providers/provider-news/2026/update-drg-pre-payment-review-starting-11-26-25",
          "body": {"applies_to": "inpatient DRG claims", "review": "clinical and DRG validation before payment",
                   "starts": "2025-11-26",
                   "itemized_bill_review": {"from": "2026-09-01", "billed_over": 50000}},
          "change_note": "Adds itemized-bill review for claims billed over $50,000 from 1 September 2026."},
     ]},
    # One rule for CC.PP.073 (merged with E1's copy on 14 December 2026). The posted PDF is dated 26 February 2026 and
    # prints "Last Review Date: 11/2025": the version is named for that review, which stays a field of the version.
    {"rule_id": "PAYER-CCH-SEPSIS", "module": "inpatient", "owner": "CDI",
     "title": "Carolina Complete Health validates sepsis with Sepsis-3 (CC.PP.073)",
     "payers": ["nc-cch"],
     "versions": [
         {"version": "2025-11", "version_id": "CC.PP.073-2025-11", "valid_from": "2026-02-26",
          "published_on": "2026-02-26", "verified": True,
          "source_url": "https://network.carolinacompletehealth.com/content/dam/centene/carolinacompletehealth/"
                        "policies/payment-policies/CC.PP.073.pdf",
          "body": {"policy": "CC.PP.073", "condition": "sepsis", "codes": ["A40", "A41", "R6520", "R6521"],
                   "last_review": "2025-11", "posted": "2026-02-26",
                   "revision": "11/25: the SOFA score is calculated from the member's baseline; clinicians review",
                   "applies_to": "inpatient facility claims for members 18 or older",
                   "criteria": "Sepsis-3: suspected or confirmed infection with an acute rise in SOFA score of 2 "
                               "points or more from the member's baseline, with treatment for sepsis documented "
                               "(blood cultures, antibiotics, fluids for a MAP above 70)",
                   "sofa_rise_min": 2, "local_infection_points_counted": False, "min_age": 18,
                   "not_accepted": ["SIRS", "SEP-1", "qSOFA"],
                   "effect": "sepsis codes without Sepsis-3 support are removed and the claim regrouped",
                   "citation": "Carolina Complete Health payment policy CC.PP.073, Sepsis Diagnosis, last review "
                               "11/2025"},
          "change_note": "Payment policy as posted on 26 February 2026 (last review 11/2025)."},
     ]},
    {"rule_id": "payer-cigna-em-level-review", "module": "profee", "owner": "Professional coding",
     "title": "Cigna adjusts high-level E/M visits that the claim doesn't support",
     "payers": ["cigna"],
     "versions": [
         {"version": "2025-10", "version_id": "policy-cigna-em-2025-10", "valid_from": "2025-10-01",
          "published_on": None, "verified": False, "source_url": "https://www.providernewsroom.com/cigna-healthcare/",
          "body": {"codes": ["99204", "99205", "99214", "99215"],
                   "action": "level 4 and 5 office visits may be paid one level lower when the claim's diagnoses "
                             "and services don't support the level",
                   "starts": "2025-10-01"},
          "change_note": "E/M downcoding from 1 October 2025."},
     ]},
    # Maternity: the CPT 2027 restructure (17 deleted, 12 added, 6 revised) and how each payer handles pregnancies
    # that span 1 January 2027.
    {"rule_id": "payer-ncmedicaid-maternity-2027", "module": "births", "owner": "Women's services billing",
     "title": "NC Medicaid moves to per-encounter maternity codes on 1 January 2027",
     "payers": NC_PLANS,
     "versions": [
         {"version": "2027", "version_id": "policy-ncmedicaid-maternity-2027", "valid_from": "2026-09-01",
          "published_on": "2026-07-10", "verified": False, "source_url": NC_MEDICAID_BULLETIN,
          "body": {"global_codes_end": "2027-01-01",
                   "removed_codes": "every current maternity code, the global packages included, leaves the fee "
                                    "schedule on 1 January 2027",
                   "prenatal_visits_2027_deliveries": "E/M with modifier TH encouraged from 1 September 2026",
                   "new_codes_from": "2027-01-01", "hhs_enforcement_discretion": "not cited",
                   "plans": "NC Medicaid health plans follow the same transition",
                   "postpartum_incentive_s0281": "still names deleted delivery codes; needs a policy update "
                                                 "(inference)"},
          "change_note": "Bulletin of 10 July 2026."},
     ]},
    {"rule_id": "payer-bcbsnc-maternity-2027", "module": "births", "owner": "Women's services billing",
     "title": "Blue Cross NC bills prenatal visits as E/M with TH for 2027 deliveries",
     "payers": ["bcbsnc"],
     "versions": [
         {"version": "2027", "version_id": "policy-bcbsnc-maternity-2027", "valid_from": "2026-09-01",
          "published_on": "2026-05-26", "verified": False,
          "source_url": "https://www.bcbsnc.com/providers/provider-news/2026/update-changes-to-billing-for-global-"
                        "maternity-services-effective-01-01-27",
          "body": {"prenatal_visits_through": "2026-08-31", "prenatal_codes_through_2026_08_31": ["59425", "59426"],
                   "prenatal_visits_from_2026_09_01": "E/M with modifier TH and Z34 or O09",
                   "global_codes_end": "2027-01-01", "hhs_enforcement_discretion": "not cited"},
          "change_note": "Notices of 26 May, 16 September and 14 December 2026."},
     ]},
    {"rule_id": "payer-uhc-maternity-2027", "module": "births", "owner": "Women's services billing",
     "title": "UnitedHealthcare splits 2026 and 2027 maternity care by phase",
     "payers": ["uhc", "ma-uhc", "nc-uhc-community"],
     "versions": [
         {"version": "2027", "version_id": "policy-uhc-maternity-2027", "valid_from": "2027-01-01",
          "published_on": "2026-12-01", "verified": False, "source_url": "https://www.uhcprovider.com/",
          "body": {"approach": "phase-based billing",
                   "antepartum_2026_only": {"7_or_more_visits": "59426", "4_to_6_visits": "59425",
                                            "1_to_3_visits": "E/M per visit"},
                   "visits_2027": "E/M with modifier TH", "hhs_enforcement_discretion": "not cited"},
          "change_note": "Reimbursement bulletins of 1 and 10 December 2026 (commercial and Community Plan)."},
     ]},
    {"rule_id": "payer-aetna-maternity-2027", "module": "births", "owner": "Women's services billing",
     "title": "Aetna splits maternity billing by date and adds claim edits from March 2027",
     "payers": ["aetna", "ma-aetna"],
     "versions": [
         {"version": "2027", "version_id": "policy-aetna-maternity-2027", "valid_from": "2027-01-01",
          "published_on": "2026-11-16", "verified": False,
          "source_url": "https://www.aetna.com/content/dam/aetna/pdfs/olu/officelink-updates-december-2026-olu.pdf",
          "body": {"approach": "care before 1 January 2027 on 2026 codes, after it on 2027 codes",
                   "new_claim_edits_from": "2027-03-01", "edit_list": "on Availity (login)",
                   "hhs_enforcement_discretion": "not cited"},
          "change_note": "OfficeLink Updates, December 2026."},
     ]},
    {"rule_id": "payer-cigna-maternity-2027", "module": "births", "owner": "Women's services billing",
     "title": "Cigna bills 2026 prenatal care by visit count (policy R55)",
     "payers": ["cigna"],
     "versions": [
         {"version": "2027", "version_id": "policy-cigna-maternity-2027", "valid_from": "2027-01-01",
          "published_on": "2026-11-17", "verified": False,
          "source_url": "https://www.providernewsroom.com/cigna-healthcare/update-on-maternity-coding-and-reimbursement/",
          "body": {"policy": "R55", "antepartum_2026": {"fewer_than_4_visits": "E/M with modifier TH",
                                                         "4_to_6_visits": "59425", "7_or_more_visits": "59426"},
                   "hhs_enforcement_discretion": "not cited"},
          "change_note": "Notice of 24 August 2026, updated 17 November 2026."},
     ]},
    {"rule_id": "payer-scmedicaid-maternity-2027", "module": "births", "owner": "Women's services billing",
     "title": "SC Medicaid keeps the 2026 maternity codes after 1 January 2027 (MB# 26-057)",
     "payers": ["sc-medicaid"],
     "versions": [
         {"version": "2027", "version_id": "policy-scmedicaid-maternity-2027", "valid_from": "2027-01-01",
          "published_on": "2026-12-09", "verified": False,
          "source_url": "https://www.scdhhs.gov/communications/temporary-extension-existing-maternity-care-procedure-codes",
          "body": {"bulletin": "MB# 26-057", "new_codes": "delayed", "existing_codes": "temporarily extended",
                   "end_date": None},
          "change_note": "Bulletin of 9 December 2026."},
     ]},
    {"rule_id": "payer-medicare-maternity-2027", "module": "births", "owner": "Women's services billing",
     "title": "Medicare pays the 2027 maternity codes; HHS lets payers accept 2026 codes through 2027",
     "payers": ["medicare"],
     "versions": [
         {"version": "2027", "version_id": "policy-medicare-maternity-2027", "valid_from": "2027-01-01",
          "published_on": "2026-11-09", "verified": False,
          "source_url": "https://www.federalregister.gov/documents/2026/11/09/2026-22743/",
          "body": {"adopted_codes": ["59080", "59081", "59082", "59083", "59431", "59432", "59433", "59434",
                                     "59502", "59503", "59504", "59623"],
                   "g_codes": "the 15 proposed G-codes were not adopted",
                   "hhs_enforcement_discretion": {"letter": "2026-10-30", "through": "2027-12-31",
                                                  "scope": "payers may accept 2026 codes for maternity episodes "
                                                           "that began in 2026"}},
          "change_note": "CY2027 physician fee schedule final rule (Federal Register 2026-22743)."},
     ]},
]

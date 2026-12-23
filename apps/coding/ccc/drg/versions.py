"""Version rows (both clocks) for everything F1c loads: DRG weights, grouper and MCE logic, CC/MCC lists, pricing.

Clocks follow the registry's rules (ccc/rules/registry.py): valid_to is exclusive; recorded_at defaults to the
publication date, standing in for the health system's own history. The FY2027 weights rows (CMS-1849-FR and
CMS-1849-CN) are also seeded by the registry with the same ids and clocks; the loader adds the file it read.
"""

from __future__ import annotations

FR_DOC = "https://www.federalregister.gov/documents"

WEIGHTS = [
    {"version_id": "CMS-1808-FR", "label": "CMS-1808-F", "fiscal_year": "FY2025", "grouper": "msdrg-v42",
     "valid_from": "2024-10-01", "valid_to": "2025-10-01", "published_on": "2024-08-28",
     "superseded_at": "2024-10-02", "superseded_by": "CMS-1808-CN",
     "file": "FY2025 IPPS Final Rule Table 5.txt", "zip": "FY2025",
     "notes": "FY2025 IPPS final rule (Federal Register 2024-17021, 28 August 2024): MS-DRG v42 relative weights, "
              "Table 5."},
    {"version_id": "CMS-1808-CN", "label": "CMS-1808-CN2", "fiscal_year": "FY2025", "grouper": "msdrg-v42",
     "valid_from": "2024-10-01", "valid_to": "2025-10-01", "published_on": "2024-10-02",
     "file": "FY2025 IPPS Correction Notice Table 5.txt", "zip": "FY2025",
     "notes": "FY2025 IPPS correction notice (Federal Register 2024-22501, docket CMS-1808-CN2, 2 October 2024): "
              "corrected MS-DRG v42 weights for discharges from 1 October 2024."},
    {"version_id": "CMS-1833-FR", "label": "CMS-1833-F", "fiscal_year": "FY2026", "grouper": "msdrg-v43",
     "valid_from": "2025-10-01", "valid_to": "2026-10-01", "published_on": "2025-08-04",
     "file": "CMS-1833-F Table 5.txt", "zip": "FY2026",
     "notes": "FY2026 IPPS final rule (Federal Register 2025-14681, 4 August 2025): MS-DRG v43 relative weights, "
              "Table 5. No correction notice changed these weights: the only CMS-1833 correction in the Federal "
              "Register (2025-10261, 5 June 2025) corrects the proposed rule, and CMS's Table 5 file holds the final "
              "rule only (checked 14 December 2026)."},
    {"version_id": "CMS-1849-FR", "label": "CMS-1849-FR", "fiscal_year": "FY2027", "grouper": "msdrg-v44",
     "valid_from": "2026-10-01", "valid_to": "2027-10-01", "published_on": "2026-08-04",
     "superseded_at": "2026-09-29", "superseded_by": "CMS-1849-CN",
     "file": "CMS-1849-FR Table 5.txt", "zip": "FY2027",
     "notes": "FY2027 IPPS final rule (Federal Register 2026-15833, 4 August 2026): MS-DRG v44 relative weights, "
              "Table 5."},
    {"version_id": "CMS-1849-CN", "label": "CMS-1849-CN", "fiscal_year": "FY2027", "grouper": "msdrg-v44",
     "valid_from": "2026-10-01", "valid_to": "2027-10-01", "published_on": "2026-09-29",
     "file": "CMS-1849-CN Table 5.txt", "zip": "FY2027",
     "notes": "FY2027 IPPS correction notice (Federal Register 2026-19946, docket CMS-1849-CN3, 29 September 2026, "
              "effective 1 October 2026): corrected MS-DRG v44 weights. 683 of the 766 paid weights (with the 10 "
              "percent cap) differ from the final rule; 724 differ before the cap."},
]

GROUPER = [
    {"version_id": "msdrg-v43", "label": "v43", "valid_from": "2025-10-01", "valid_to": "2026-04-01",
     "published_on": "2025-08-04", "java": "v43",
     "notes": "MS-DRG v43 (FY2026). Grouping logic run with CMS's Java grouper (gov.agency.msdrg.v430)."},
    {"version_id": "msdrg-v43.1", "label": "v43.1", "valid_from": "2026-04-01", "valid_to": "2026-10-01",
     "published_on": "2026-02-03", "java": "v43.1",
     "notes": "MS-DRG v43.1 (April 2026 codes). CMS's Java grouper (gov.agency.msdrg.v431)."},
    {"version_id": "msdrg-v44", "label": "v44", "valid_from": "2026-10-01", "valid_to": "2027-04-01",
     "published_on": "2026-08-04", "java": "v44",
     "notes": "MS-DRG v44 (FY2027). CMS's Java grouper (gov.agency.msdrg.v440), software posted 26 August 2026."},
    {"version_id": "msdrg-v44.1", "label": "v44.1", "valid_from": "2027-04-01", "valid_to": "2027-10-01",
     "published_on": "2026-11-30", "java": None,
     "notes": "MS-DRG v44.1 (April 2027 codes): CMS posted the new code lists (2 diagnosis, 93 procedure codes) on "
              "30 November 2026; the grouper software isn't posted yet, so v44.1 claims run on v44 and say so."},
]

MCE = [
    {"version_id": "mce-v43", "label": "MCE v43", "valid_from": "2025-10-01", "valid_to": "2026-04-01",
     "published_on": "2025-08-04", "notes": "Medicare Code Editor v43 (Definitions of Medicare Code Edits v43)."},
    {"version_id": "mce-v43.1", "label": "MCE v43.1", "valid_from": "2026-04-01", "valid_to": "2026-10-01",
     "published_on": "2026-01-23", "notes": "Medicare Code Editor v43.1."},
    {"version_id": "mce-v44", "label": "MCE v44", "valid_from": "2026-10-01", "valid_to": "2027-10-01",
     "published_on": "2026-08-04",
     "notes": "Medicare Code Editor v44. CMS's MCE 44 Java component edits by discharge date and gives the same "
              "edits as the v43 component for FY2026 discharges (1,500 test claims)."},
]

CCMCC = [
    {"version_id": "ccmcc-v43", "label": "FY2026 Tables 6I-6K", "fiscal_year": "FY2026", "valid_from": "2025-10-01",
     "valid_to": "2026-10-01", "published_on": "2025-08-04", "zip": "FY2026",
     "notes": "CMS-1833-F Tables 6I (MCC), 6J (CC) and 6K (CC exclusions), MS-DRG v43."},
    {"version_id": "ccmcc-v44", "label": "FY2027 Tables 6I-6K", "fiscal_year": "FY2027", "valid_from": "2026-10-01",
     "valid_to": "2027-10-01", "published_on": "2026-08-04", "zip": "FY2027",
     "notes": "CMS-1849-F Tables 6I (MCC), 6J (CC) and 6K (CC exclusions), MS-DRG v44."},
]

IPPS = [
    {"version_id": "ipps-fy2026", "label": "CMS-1833-F rates", "fiscal_year": "FY2026", "valid_from": "2025-10-01",
     "valid_to": "2026-10-01", "published_on": "2025-08-04", "table1": "CMS-1833-F Tables 1A - 1E.txt",
     "table2": "CMS-1833-F Tables 2.txt", "zip": "FY2026", "impact": ("FY2026", "final"),
     "notes": "FY2026 IPPS Tables 1A-1E (standardized amounts), Table 2 and the impact file (wage index by CCN), "
              "CMS-1833-F."},
    {"version_id": "ipps-fy2027-fr", "label": "CMS-1849-F rates", "fiscal_year": "FY2027", "valid_from": "2026-10-01",
     "valid_to": "2027-10-01", "published_on": "2026-08-04", "superseded_at": "2026-09-29",
     "superseded_by": "ipps-fy2027-cn", "table1": "CMS-1849-F Tables 1A - 1E.txt", "table2": "CMS-1849-F Table 2.txt",
     "zip": "FY2027", "impact": ("FY2027", "final"), "notes": "FY2027 IPPS final rule Tables 1A-1E and Table 2, CMS-1849-F."},
    {"version_id": "ipps-fy2027-cn", "label": "CMS-1849-CN rates", "fiscal_year": "FY2027", "valid_from": "2026-10-01",
     "valid_to": "2027-10-01", "published_on": "2026-09-29", "table1": "CMS-1849-CN Tables 1A - 1E.txt",
     "table2": "CMS-1849-CN Table 2.txt", "zip": "FY2027", "impact": ("FY2027", "correction"),
     "notes": "FY2027 IPPS correction notice Tables 1A-1E (standardized amount $6,848.00 against $6,848.98 in the "
              "final rule). Wage indexes come from the correction notice impact file (0.9765 against 0.9761 for "
              "the NC hospitals here), because CMS reposted Table 2 unchanged."},
]

# An IPPS release: the MS-DRG weights (Table 5) and the rates (Table 1 standardized amounts, with the wage index by
# CCN) one Federal Register document published together. Pricing pins them as a set so a reproduction never mixes a
# final rule's weights with a correction notice's rates. Ids are the rates' version ids.
RELEASES = {
    "ipps-fy2026": {"label": "FY2026 IPPS final rule (CMS-1833-F)", "msdrg_weights": "CMS-1833-FR",
                    "pricing_ipps": "ipps-fy2026"},
    "ipps-fy2027-fr": {"label": "FY2027 IPPS final rule (CMS-1849-F)", "msdrg_weights": "CMS-1849-FR",
                       "pricing_ipps": "ipps-fy2027-fr"},
    "ipps-fy2027-cn": {"label": "FY2027 IPPS correction notice (CMS-1849-CN)", "msdrg_weights": "CMS-1849-CN",
                       "pricing_ipps": "ipps-fy2027-cn"},
}

NC_WEIGHTS = {"version_id": "nc-medicaid-drg-v44", "label": "NC Medicaid MS-DRG v44 weights",
              "valid_from": "2026-10-01", "valid_to": "2027-03-31", "published_on": "2026-09-22",
              "notes": "NC Medicaid Version 44 Grouper Fee Schedule (last updated 22 September 2026), effective "
                       "1 October 2026 through 30 March 2027 as printed. NC's own weights for MS-DRG v44 plus its "
                       "LARC DRGs (1774 and up); psychiatric DRGs carry no weight."}
NC_BASE = [
    {"version_id": "nc-medicaid-base-2025-07", "label": "NC DRG base rates July 2025", "valid_from": "2025-07-01",
     "valid_to": "2026-07-01", "published_on": None,
     "notes": "Hospital DRG base rates effective 1 July 2025, from the prior-rate column of NC Medicaid's 2026 file."},
    {"version_id": "nc-medicaid-base-2026-07", "label": "NC DRG base rates July 2026", "valid_from": "2026-07-01",
     "valid_to": "2027-07-01", "published_on": "2026-08-26",
     "notes": "Hospital DRG base rates effective 1 July 2026 through 30 June 2027 (NC Medicaid, last updated "
              "26 August 2026)."},
]

PFS = [
    {"version_id": "pfs-cy2025", "label": "CY2025 PFS (RVU25D)", "year": "2025", "valid_from": "2025-01-01",
     "valid_to": "2026-01-01", "published_on": "2024-12-09", "zip": "rvu25d-updated-09-11-2025",
     "rvu": "PPRRVU2025_Oct.csv", "gpci": "GPCI2025.csv", "anes": "ANES2025.csv",
     "url": "https://www.cms.gov/files/zip/rvu25d-updated-09/11/2025.zip",
     "notes": "CY2025 physician fee schedule final rule (Federal Register 2024-25382, 9 December 2024), October "
              "2025 relative value file (RVU25D, released 11 September 2025), the release in effect for the "
              "October to December 2025 services in the data window. It stands in for the whole year; the "
              "January to July 2025 releases aren't loaded. Conversion factor $32.3465 (one factor for 2025)."},
    {"version_id": "pfs-cy2026", "label": "CY2026 PFS (RVU26A)", "year": "2026", "valid_from": "2026-01-01",
     "valid_to": "2027-01-01", "published_on": "2025-11-05", "zip": "rvu26a-updated-12-29-2025",
     "rvu": "PPRRVU2026_Jan_nonQPP.csv", "gpci": "GPCI2026.csv", "anes": "ANES2026.csv",
     "url": "https://www.cms.gov/files/zip/rvu26a-updated-12-29-2025.zip",
     "notes": "CY2026 physician fee schedule, January 2026 relative value file (RVU26A, released 29 December 2025). "
              "Conversion factor $33.4009; $33.5675 for qualifying APM participants. The October 2026 release (RVU26D) "
              "has the same RVUs and conversion factor for the app's codes (checked 14 December 2026)."},
    {"version_id": "pfs-cy2027", "label": "CY2027 PFS (RVU27A)", "year": "2027", "valid_from": "2027-01-01",
     "valid_to": "2028-01-01", "published_on": "2026-11-09", "zip": "rvu27a-updated-12-08-2026",
     "rvu": "PPRRVU2027_Jan.csv", "gpci": "GPCI2027.csv", "anes": "ANES2027.csv",
     "url": "https://www.cms.gov/files/zip/rvu27a-updated-12-08-2026.zip",
     "notes": "CY2027 physician fee schedule final rule (Federal Register 2026-22743, 9 November 2026), January 2027 "
              "relative value file (RVU27A, released 8 December 2026). Conversion factors are read from the file."},
]

# Hospital outpatient PPS: Addendum A (every APC with its national payment rate) and Addendum B (status indicator and
# APC of the codes the app uses). Keys name the files in sources.OPPS.
OPPS = [
    {"version_id": "opps-cy2025", "label": "CY2025 OPPS (October 2025 addenda)", "year": "2025",
     "valid_from": "2025-01-01", "valid_to": "2026-01-01", "published_on": "2024-11-27",
     "a": "cy2025-a", "b": "cy2025-b", "r": None, "rule_text": "cy2025", "rule": "CMS-1809-FC", "wage_fy": "FY2025",
     "notes": "CY2025 OPPS final rule (CMS-1809-FC, Federal Register 2024-25521, 27 November 2024); October 2025 "
              "Addendum A and B (updated 31 October 2025), the snapshot in effect for the October to December "
              "2025 services in the data window. It stands in for the whole year. Conversion factor $89.169, as "
              "the rule states and Addendum A's rates confirm. The 340B remedy offset starts in CY2026."},
    {"version_id": "opps-cy2026", "label": "CY2026 OPPS (January 2026 addenda)", "year": "2026",
     "valid_from": "2026-01-01", "valid_to": "2027-01-01", "published_on": "2025-11-25",
     "a": "cy2026-a", "b": "cy2026-b", "r": "cy2026-rule", "rule_text": "cy2026", "rule": "CMS-1834-FC",
     "wage_fy": "FY2026",
     "notes": "CY2026 OPPS final rule (CMS-1834-FC, Federal Register 2025-20907, 25 November 2025); January 2026 "
              "Addendum A and B (updated 29 December 2025). The October 2026 Addendum B has the same status "
              "indicators, APCs and rates for the app's codes (checked 14 December 2026). Conversion factor "
              "$91.415: 2.6 percent over CY2025's $89.169 with the wage index, cap, cancer hospital and pass-through "
              "adjustments, as the rule states and Addendum A's rates confirm. Hospitals on the rule's Addendum R "
              "(the 340B remedy offset) are paid 0.5 percentage point less: ratio 0.9951."},
    {"version_id": "opps-cy2027", "label": "CY2027 OPPS (final rule addenda)", "year": "2027",
     "valid_from": "2027-01-01", "valid_to": "2028-01-01", "published_on": "2026-11-06",
     "a": "cy2027", "b": "cy2027", "r": "cy2027", "rule_text": "cy2027", "rule": "CMS-1850-FC", "wage_fy": "FY2027",
     "notes": "CY2027 OPPS final rule (CMS-1850-FC, Federal Register 2026-22739, 6 November 2026), Addendum A and B "
              "of the final rule (updated 10 November 2026). CMS hadn't posted the January 2027 quarterly addenda "
              "on 14 December 2026. Conversion factor $99.970, as the rule states (91 FR 70325) and Addendum A's "
              "rates confirm ($99.97). It is 9.4 percent over CY2026's $91.415, not the 2.3 percent fee schedule "
              "increase alone: the rule also applies a 1.075 budget neutrality adjustment that moves the money "
              "cut from 340B-acquired drug payments to non-drug services, with wage index 0.9952, cap 0.9996, cost of "
              "living 0.9992, cancer hospital 0.9996 and pass-through (+0.07 point) adjustments. Hospitals on "
              "Addendum R (the 340B remedy offset) are paid 2.0 percentage points less: ratio 0.9804. The new "
              "maternity codes map to comprehensive APCs 5414 to 5416."},
]

# Families F1c adds to the registry. Pricing tables use one family each so select_version can pick by date.
FAMILIES = {
    "msdrg_weights": WEIGHTS, "msdrg": GROUPER, "mce": MCE, "ccmcc": CCMCC,
    "pricing_ipps": IPPS, "pricing_nc_medicaid_weights": [NC_WEIGHTS], "pricing_nc_medicaid_base": NC_BASE,
    "pricing_pfs": PFS, "pricing_opps": OPPS,
}

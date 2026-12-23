"""Where every DRG and pricing reference file comes from (URLs checked on 14 December 2026)."""

CMS = "https://www.cms.gov"

# path under data/reference -> (url, version label)
TABLE5 = {
    "FY2025": ("drg/fy2025-ipps-fr-table-5.zip", CMS + "/files/zip/fy-2025-ipps-final-rule-table-5.zip"),
    "FY2026": ("drg/fy2026-ipps-fr-table-5.zip", CMS + "/files/zip/fy2026-ipps-fr-table-5.zip"),
    "FY2027": ("drg/fy2027-ipps-fr-table-5.zip", CMS + "/files/zip/fy2027-ipps-fr-table-5.zip"),
}

TABLES6 = {
    "FY2026": ("drg/fy2026-ipps-fr-tables-6a-6k-6p.zip", CMS + "/files/zip/fy2026-ipps-fr-tables-6a-6k-6p.zip"),
    "FY2027": ("drg/fy2027-ipps-fr-tables-6a-6k.zip", CMS + "/files/zip/fy2027-ipps-fr-tables-6a-6k.zip"),
}

DEFINITIONS = {
    "v43": ("drg/icd10-ms-drg-definitions-manual-files-v43.zip",
            CMS + "/files/zip/icd10-ms-drg-definitions-manual-files-v43.zip"),
    "v43.1": ("drg/icd10-ms-drg-definitions-manual-files-v43-1.zip",
              CMS + "/files/zip/icd10-ms-drg-definitions-manual-files-v43-1.zip"),
    "v44": ("drg/fy2027-fr-icd10-ms-drg-definitions-manual-files-v44.zip",
            CMS + "/files/zip/fy2027-fr-icd10-ms-drg-definitions-manual-files-v44.zip"),
}

MCE_DEFINITIONS = {
    "v43": ("drg/definition-medicare-code-edits-v43.zip", CMS + "/files/zip/definition-medicare-code-edits-v43.zip"),
    "v43.1": ("drg/definition-medicare-code-edits-v43-1.zip",
              CMS + "/files/zip/definition-medicare-code-edits-v43-1.zip"),
    "v44": ("drg/fy2027-fr-definition-mce-v44.zip", CMS + "/files/zip/fy2027-fr-definition-mce-v44.zip"),
}

# "Java Source Code and Reference Implementation Binaries"
JAVA = {
    "v43": ("drg/ms-drg-mce-v43-standalone-jars.zip", CMS + "/files/zip/ms-drg-mce-v43-standalone-jars.zip"),
    "v43.1": ("drg/ms-drg-mce-v43-1-standalone-jars.zip", CMS + "/files/zip/ms-drg-mce-v43-1-standalone-jars.zip"),
    "v44": ("drg/ms-drg-mce-v44-java-jars.zip", CMS + "/files/zip/ms-drg-mce-v44-java-jars.zip"),
}

# Open-source libraries the CMS grouper needs on its classpath (named in CMS's MS-DRG Java API guide):
# Solventum's Grouper Foundation Classes base API (source only, compiled here), protobuf-java and slf4j.
JAVA_DEPS = {
    "gfc-base-api": ("drg/deps/GFC-Grouper-Foundation-Classes-3.4.9.zip",
                     "https://github.com/solventum-oss/GFC-Grouper-Foundation-Classes/archive/refs/tags/v3.4.9.zip"),
    "protobuf-java": ("drg/deps/protobuf-java-3.25.5.jar",
                      "https://repo1.maven.org/maven2/com/google/protobuf/protobuf-java/3.25.5/protobuf-java-3.25.5.jar"),
    "slf4j-api": ("drg/deps/slf4j-api-1.7.36.jar",
                  "https://repo1.maven.org/maven2/org/slf4j/slf4j-api/1.7.36/slf4j-api-1.7.36.jar"),
    "slf4j-nop": ("drg/deps/slf4j-nop-1.7.36.jar",
                  "https://repo1.maven.org/maven2/org/slf4j/slf4j-nop/1.7.36/slf4j-nop-1.7.36.jar"),
}

# v44.1 (1 April 2027): CMS has posted the code lists; the software follows nearer the date.
V44_1 = ("drg/icd-10-ms-drgs-v44-1.zip", CMS + "/files/zip/icd-10-ms-drgs-v44-1.zip")

MSDRG_PAGE = CMS + "/medicare/payment/prospective-payment-systems/acute-inpatient-pps/ms-drg-classifications-and-software"

# IPPS rates and wage indexes
TABLE1 = {
    "FY2026": ("pricing/fy2026-ipps-fr-table-1a-1e.zip", CMS + "/files/zip/fy2026-ipps-fr-table-1a-1e.zip"),
    "FY2027": ("pricing/fy2027-ipps-fr-table-1a-1e.zip", CMS + "/files/zip/fy2027-ipps-fr-table-1a-1e.zip"),
}
TABLE2 = {
    "FY2026": ("pricing/fy2026-ipps-fr-tables-2-3-4a-4b.zip", CMS + "/files/zip/fy2026-ipps-fr-tables-2-3-4a-4b.zip"),
    "FY2027": ("pricing/fy2027-ipps-fr-tables-2-3-4a-4b.zip", CMS + "/files/zip/fy2027-ipps-fr-tables-2-3-4a-4b.zip"),
}

IMPACT = {
    "FY2026": ("pricing/fy2026-ipps-fr-impact-file.zip", CMS + "/files/zip/fy2026-ipps-fr-impact-file.zip"),
    "FY2027": ("pricing/fy2027-ipps-fr-impact-file.zip", CMS + "/files/zip/fy2027-ipps-fr-impact-file.zip"),
}

IPPS_HOME = {
    "FY2025": CMS + "/medicare/payment/prospective-payment-systems/acute-inpatient-pps/fy-2025-ipps-final-rule-home-page",
    "FY2026": CMS + "/medicare/payment/prospective-payment-systems/acute-inpatient-pps/fy-2026-ipps-final-rule-home-page",
    "FY2027": CMS + "/medicare/payment/prospective-payment-systems/acute-inpatient-pps/fy-2027-ipps-final-rule-home-page",
}

# NC Medicaid (NCDHHS document service)
NC_MEDICAID = {
    "weights_v44": ("pricing/nc-medicaid-grouper-drg-weight-table-v44.xlsx",
                    "https://ncdhhs.servicenowservices.com/api/g_ncd2/pubatt/dl/bc5206e7cf274f104528fa742f851cc6"),
    "base_rates": ("pricing/nc-medicaid-hospital-drg-base-rate.xlsx",
                   "https://ncdhhs.servicenowservices.com/api/g_ncd2/pubatt/dl/1972a77d3b430b10b287bc0864e45af5"),
}

# Hospital outpatient PPS addenda: Addendum A (APCs with payment rates) and Addendum B (HCPCS codes with status
# indicator and APC). Quarterly snapshots where CMS has posted them, else the final rule's addenda.
OPPS_QUARTERLY = CMS + "/medicare/payment/prospective-payment-systems/hospital-outpatient-pps/quarterly-addenda-updates"
OPPS_RULES = CMS + "/medicare/payment/prospective-payment-systems/hospital-outpatient/regulations-notices"
OPPS = {
    "cy2025-a": ("pricing/opps/october-2025-addendum.zip", CMS + "/files/zip/october-2025-addendum.zip"),
    "cy2025-b": ("pricing/opps/october-2025-addendum-b.zip", CMS + "/files/zip/october-2025-addendum-b.zip"),
    "cy2026-a": ("pricing/opps/january-2026-opps-addendum.zip", CMS + "/files/zip/january-2026-opps-addendum.zip"),
    "cy2026-b": ("pricing/opps/january-2026-opps-addendum-b.zip", CMS + "/files/zip/january-2026-opps-addendum-b.zip"),
    "cy2026-b-oct": ("pricing/opps/october-2026-opps-addendum-b.zip", CMS + "/files/zip/October-2026-OPPS-Addendum-B.zip"),
    "cy2026-rule": ("pricing/opps/2026-nfrm-opps-addenda.zip", CMS + "/files/zip/2026-nfrm-opps-addenda.zip"),
    "cy2027": ("pricing/opps/2027-fr-opps-addenda-updated-11-10-2026.zip",
               CMS + "/files/zip/2027-fr-opps-addenda-updated-11-10-2026.zip"),
}
# The final rules' text (Federal Register), read for the conversion factor each rule states.
FR_TEXT = "https://www.federalregister.gov/documents/full_text/text"
OPPS_RULE_TEXT = {
    "cy2025": ("pricing/opps/federal-register-2024-25521.txt", FR_TEXT + "/2024/11/27/2024-25521.txt"),
    "cy2026": ("pricing/opps/federal-register-2025-20907.txt", FR_TEXT + "/2025/11/25/2025-20907.txt"),
    "cy2027": ("pricing/opps/federal-register-2026-22739.txt", FR_TEXT + "/2026/11/06/2026-22739.txt"),
}

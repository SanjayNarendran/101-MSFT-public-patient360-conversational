"""The public files behind each code-set version: where they come from and which dates they cover.

Each Release becomes one row in `version`. Files are cached under data/reference/<family>/<folder>/ and listed in
data/reference/MANIFEST.json. Validity windows follow the publishers' own statements (CMS: "use these codes for
discharges occurring from ..."; HCPCS by quarter; CPT by calendar year; HCUP by fiscal year).
"""

from __future__ import annotations

from dataclasses import dataclass, field

CMS = "https://www.cms.gov"
HCUP = "https://hcup-us.ahrq.gov/toolssoftware/comorbidityicd10"
CDC_SMM = "https://www.cdc.gov/maternal-infant-health/php/severe-maternal-morbidity/icd.html"
CMS_ICD10_PAGE = f"{CMS}/medicare/coding-billing/icd-10-codes"
CMS_HCPCS_PAGE = f"{CMS}/medicare/coding-billing/healthcare-common-procedure-system/quarterly-update"
CMS_RA_PAGE = f"{CMS}/medicare/payment/medicare-advantage-rates-statistics/risk-adjustment"

@dataclass(frozen=True)
class RefFile:
    kind: str
    url: str
    main: bool = False          # its SHA-256 becomes version.source_sha256
    required: bool = True

    @property
    def name(self) -> str:
        return self.url.rstrip("/").rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Release:
    family: str
    folder: str
    version_id: str
    label: str
    valid_from: str
    valid_to: str | None
    page: str
    files: tuple[RefFile, ...] = field(default_factory=tuple)
    notes: str = ""
    published_on: str | None = None   # when the files' Last-Modified date isn't the publication date

    def file(self, kind: str) -> RefFile | None:
        return next((f for f in self.files if f.kind == kind), None)


def _z(path: str) -> str:
    return f"{CMS}/files/zip/{path}"


def _d(path: str) -> str:
    return f"{CMS}/files/document/{path}"


ICD10CM = (
    Release("icd10cm", "FY2026", "icd10cm-fy2026", "FY2026", "2025-10-01", "2026-04-01", CMS_ICD10_PAGE, (
        RefFile("order", _z("2026-code-descriptions-tabular-order.zip"), main=True),
        RefFile("addenda", _z("2026-addendum.zip")),
        RefFile("tables", _z("2026-code-tables-tabular-and-index.zip")),
        RefFile("conversion", _z("2026-conversion-table.zip")),
        RefFile("poa_exempt", _z("2026-poa-exempt-codes.zip")),
        RefFile("guidelines", _d("fy-2026-icd-10-cm-coding-guidelines.pdf")),
    ), notes="CMS: use for discharges and encounters from 1 October 2025 to 31 March 2026."),
    Release("icd10cm", "FY2026-April", "icd10cm-fy2026-apr", "FY2026 April", "2026-04-01", "2026-10-01",
            CMS_ICD10_PAGE, (
        RefFile("order", _z("april-1-2026-code-descriptions-tabular-order.zip"), main=True),
        RefFile("addenda", _z("april-1-2026-addendum.zip")),
        RefFile("tables", _z("april-1-2026-code-tables-tabular-index.zip")),
        RefFile("conversion", _z("icd-10-cm-conversion-table-fy2026-april-1-2026.zip")),
    ), notes="CMS: use for discharges and encounters from 1 April 2026 to 30 September 2026. "
             "POA-exempt list: the FY2026 file applies."),
    Release("icd10cm", "FY2027", "icd10cm-fy2027", "FY2027", "2026-10-01", "2027-04-01", CMS_ICD10_PAGE, (
        RefFile("order", _z("2027-code-descriptions-tabular-order.zip"), main=True),
        RefFile("addenda", _z("2027-icd-10-addendum.zip")),
        RefFile("tables", _z("2027-code-tables-tabular-index.zip")),
        RefFile("conversion", _z("2027-conversion-table.zip")),
        RefFile("poa_exempt", _z("2027-poa-exempt-codes.zip")),
        RefFile("guidelines", _d("fy-2027-icd-10-cm-coding-guidelines.pdf")),
    ), notes="CMS: use for discharges and encounters from 1 October 2026 to 31 March 2027."),
    Release("icd10cm", "FY2027-April", "icd10cm-fy2027-apr", "FY2027 April", "2027-04-01", "2027-10-01",
            CMS_ICD10_PAGE, (
        RefFile("order", _z("april-1-2027-code-descriptions-tabular-order.zip"), main=True),
        RefFile("addenda", _z("april-1-2027-icd-10-cm-addendum.zip")),
        RefFile("tables", _z("april-1-2027-code-tables-tabular-index.zip")),
    ), notes="CMS: use for discharges and encounters from 1 April 2027 to 30 September 2027. "
             "POA-exempt list and conversion table: the FY2027 files apply."),
)

ICD10PCS = (
    Release("icd10pcs", "FY2026", "icd10pcs-fy2026", "FY2026", "2025-10-01", "2026-04-01", CMS_ICD10_PAGE, (
        RefFile("order", _z("2026-icd-10-pcs-order-file-long-and-abbreviated-titles.zip"), main=True),
        RefFile("addenda", _z("2026-icd-10-pcs-addendum.zip")),
    ), notes="CMS: use for discharges from 1 October 2025 to 31 March 2026."),
    Release("icd10pcs", "FY2026-April", "icd10pcs-fy2026-apr", "FY2026 April", "2026-04-01", "2026-10-01",
            CMS_ICD10_PAGE, (
        RefFile("order", _z("april-1-2026-icd-10-pcs-order-file-long-abbreviated-titles.zip"), main=True),
        RefFile("addenda", _z("april-1-2026-icd-10-pcs-addendum.zip")),
    ), notes="CMS: use for discharges from 1 April 2026 to 30 September 2026."),
    Release("icd10pcs", "FY2027", "icd10pcs-fy2027", "FY2027", "2026-10-01", "2027-04-01", CMS_ICD10_PAGE, (
        RefFile("order", _z("2027-icd-10-pcs-order-file-long-abbreviated-titles.zip"), main=True),
        RefFile("addenda", _z("2027-icd-10-pcs-addendum.zip")),
    ), notes="CMS: use for discharges from 1 October 2026 to 31 March 2027."),
    Release("icd10pcs", "FY2027-April", "icd10pcs-fy2027-apr", "FY2027 April", "2027-04-01", "2027-10-01",
            CMS_ICD10_PAGE, (
        RefFile("order", _z("april-1-2027-icd-10-pcs-order-file-long-abbreviated-titles.zip"), main=True),
        RefFile("addenda", _z("april-1-2027-icd-10-pcs-addendum.zip")),
    ), notes="CMS: use for discharges from 1 April 2027 to 30 September 2027."),
)

_QUARTERS = (
    ("2025-10", "october-2025", "Oct 2025", "2025-10-01", "2026-01-01"),
    ("2026-01", "january-2026", "Jan 2026", "2026-01-01", "2026-04-01"),
    ("2026-04", "april-2026", "Apr 2026", "2026-04-01", "2026-07-01"),
    ("2026-07", "july-2026", "Jul 2026", "2026-07-01", "2026-10-01"),
    ("2026-10", "october-2026", "Oct 2026", "2026-10-01", "2027-01-01"),
    ("2027-01", "january-2027", "Jan 2027", "2027-01-01", "2027-04-01"),
)

HCPCS = tuple(
    Release("hcpcs", folder, f"hcpcs-{folder}", label, start, end, CMS_HCPCS_PAGE, (
        RefFile("alpha_numeric", _z(f"{slug}-alpha-numeric-hcpcs-file.zip"), main=True),
    ), notes=f"CMS HCPCS Level II quarterly file for services from {start}; codes carry their own add, "
             f"action-effective and termination dates.")
    for folder, slug, label, start, end in _QUARTERS
)

SMM = (
    # The folder is the page's own date (meta DC.date), known once the page is fetched.
    Release("smm", "", "", "CDC", "2015-10-01", None, CDC_SMM, (
        RefFile("page", CDC_SMM, main=True),
    ), notes="CDC list of 21 severe maternal morbidity indicators with ICD-10-CM and ICD-10-PCS codes, for "
             "delivery hospitalizations from October 2015. Blood transfusion is marked 'excluded, but could be "
             "examined separately'."),
)

HCC = (
    Release("hcc", "PY2026", "hcc-v28-py2026", "V28 PY2026", "2025-01-01", "2026-01-01",
            f"{CMS_RA_PAGE}/2026-model-software-icd-10-mappings", (
        RefFile("mapping", _z("2026-midyear-final-icd-10-mappings.zip"), main=True),
        RefFile("software", _z("2026-midyear-final-model-software-python.zip"), required=False),
    ), notes="CMS-HCC V28, payment year 2026 midyear/final mappings: diagnoses from 2025 dates of service. "
             "Valid dates here are dates of service."),
    Release("hcc", "PY2027", "hcc-v28-py2027", "V28 PY2027", "2026-01-01", "2027-01-01",
            f"{CMS_RA_PAGE}/2027-model-software-icd-10-mappings", (
        RefFile("mapping", _z("2027-initial-icd-10-cm-mappings.zip"), main=True),
        RefFile("software", _z("py-2027-initial-model-software.zip"), required=False),
    ), notes="CMS-HCC V28, payment year 2027 initial mappings: diagnoses from 2026 dates of service. "
             "Valid dates here are dates of service."),
)

ELIXHAUSER = (
    Release("elixhauser", "v2026.1", "elixhauser-v2026.1", "v2026.1", "2025-10-01", "2026-10-01",
            f"{HCUP}/comorbidity_icd10_archive.jsp", (
        RefFile("software", f"{HCUP}/CMR-v2026-1.zip", main=True),
    ), notes="HCUP Elixhauser Comorbidity Software Refined for ICD-10-CM v2026.1 (released 19 November 2025), "
             "valid for ICD-10-CM codes through September 2026.", published_on="2025-11-19"),
    Release("elixhauser", "v2027.1", "elixhauser-v2027.1", "v2027.1", "2026-10-01", "2027-10-01",
            f"{HCUP}/comorbidity_icd10.jsp", (
        RefFile("reference", f"{HCUP}/CMR-Reference-File-v2027-1.xlsx", main=True),
    ), notes="HCUP Elixhauser Comorbidity Software Refined for ICD-10-CM v2027.1 (released 10 November 2026), "
             "valid for ICD-10-CM codes through September 2027.", published_on="2026-11-10"),
)

ALL: tuple[Release, ...] = ICD10CM + ICD10PCS + HCPCS + SMM + HCC + ELIXHAUSER


def releases(family: str | None = None) -> tuple[Release, ...]:
    return tuple(r for r in ALL if family is None or r.family == family)

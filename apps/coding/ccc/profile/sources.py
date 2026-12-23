"""Public data sources for a health system profile: CMS Provider Data Catalog, CMS Medicare inpatient data, IPPS
impact files, NC State Center for Health Statistics births and the US Census geocoder."""

PDC = "https://data.cms.gov/provider-data/api/1"
DATASETS = {
    "hospital_general": "xubh-q36u",     # Hospital General Information
    "maternal_hospital": "nrdb-3fcy",    # Maternal Health - Hospital (PC-02, PC-07a, PC-07b, SM-7)
    "maternal_state": "by6q-6tc4",
    "maternal_national": "anxg-51lp",
    "birthing_friendly_map": "hbf-map",  # Birthing-Friendly hospitals with geocoded addresses
}
CARE_COMPARE = "https://www.medicare.gov/care-compare/"

# Medicare Inpatient Hospitals - by Provider and Service, data year 2024 (latest on data.cms.gov, posted 23 Apr 2026)
MEDICARE_INPATIENT = {
    "year": "2024",
    "api": "https://data.cms.gov/data-api/v1/dataset/690ddc6c-2767-4618-b277-420ffb2bf27c/data",
    "page": "https://data.cms.gov/provider-summary-by-type-of-service/medicare-inpatient-hospitals/"
            "medicare-inpatient-hospitals-by-provider-and-service",
}

IMPACT = {
    "FY2026": ("pricing/fy2026-ipps-fr-impact-file.zip", "https://www.cms.gov/files/zip/fy2026-ipps-fr-impact-file.zip"),
    "FY2027": ("pricing/fy2027-ipps-fr-impact-file.zip", "https://www.cms.gov/files/zip/fy2027-ipps-fr-impact-file.zip"),
}

SCHS_BIRTHS_2024 = ("https://schs.dph.ncdhhs.gov/data/provisional/Birth/2024/"
                    "CY2024PB2OccurrencesbyHospitalbyMonth.html")

CENSUS_GEOCODER = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"

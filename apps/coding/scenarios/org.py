"""Hospitals, payers and synthetic providers the reference encounters use.

Contoso facilities, providers, patients and claims are simulated. CCNs select public benchmark rates;
they are not identities for Contoso. The scenarios use real payer names with illustrative terms. The rows go to
data/cases/providers.json and data/cases/payers.json for F1c to load or map.
"""
from __future__ import annotations

HOSPITALS = {
    "pinecrest": {"hospital_id": "pinecrest", "ccn": "340014", "name": "Contoso Health Pinecrest Medical Center",
                   "short": "Pinecrest", "city": "Winston-Salem", "state": "NC"},
    "lakeshore": {"hospital_id": "lakeshore", "ccn": "340053",
                        "name": "Contoso Health Lakeshore Medical Center", "short": "Lakeshore",
                        "city": "Charlotte", "state": "NC"},
    "oakfield": {"hospital_id": "oakfield", "ccn": "340171", "name": "Contoso Health Oakfield Medical Center",
                    "short": "Oakfield", "city": "Oakfield", "state": "NC"},
    # Outside records only: Patient 360's synthetic Massachusetts history (Care Everywhere). Never priced.
    "contoso-medical-center": {"hospital_id": "contoso-medical-center", "ccn": None, "name": "Contoso Medical Center",
                               "short": "Contoso Boston", "city": "Boston", "state": "MA", "outside": True,
                               "fictional": True},
    "contoso-central-hospital": {"hospital_id": "contoso-central-hospital", "ccn": None,
                                 "name": "Contoso Central Hospital", "short": "Contoso Worcester", "city": "Worcester",
                                 "state": "MA", "outside": True, "fictional": True},
}

CLINIC = {"location_id": "chmg-silverleaf-pc", "name": "Contoso Health Silverleaf Primary Care",
          "group": "Contoso Health Medical Group", "city": "Winston-Salem", "state": "NC", "fictional": True,
          "market_hospital_id": "pinecrest",
          "note": "Fictional clinic name. Its visits roll up to the Pinecrest market in system views."}

PAYERS = {
    # Ids and pricing follow F1c's profile (data/profiles/contoso-health.json); the cases price with them.
    "nc-cch": {"payer_id": "nc-cch", "name": "Carolina Complete Health", "kind": "medicaid_plan", "state": "NC",
               "grouper": "msdrg_v44_nc", "program": "NC Medicaid Standard Plan",
               "pricing": {"inpatient": "NC Medicaid MS-DRG v44 (NC weights x the hospital's NC base rate); the plan "
                                        "pays at least the fee-for-service rate",
                           "professional_pct_of_medicare": 0.95, "professional_basis": "illustrative",
                           "outpatient_pct_of_medicare": 0.85}},
    "nc-amerihealth": {"payer_id": "nc-amerihealth", "name": "AmeriHealth Caritas North Carolina",
                       "kind": "medicaid_plan", "state": "NC", "grouper": "msdrg_v44_nc",
                       "program": "NC Medicaid Standard Plan",
                       "pricing": {"inpatient": "NC Medicaid MS-DRG v44 (NC weights x the hospital's NC base rate); "
                                                "the plan pays at least the fee-for-service rate",
                                   "professional_pct_of_medicare": 0.95, "professional_basis": "illustrative",
                                   "outpatient_pct_of_medicare": 0.85}},
    "bcbsnc": {"payer_id": "bcbsnc", "name": "Blue Cross and Blue Shield of North Carolina", "kind": "commercial",
               "state": "NC", "grouper": "contract",
               "pricing": {"professional_pct_of_medicare": 1.30, "inpatient_pct_of_medicare": 2.10,
                           "outpatient_pct_of_medicare": 2.50, "basis": "illustrative",
                           "note": "Simulated contract rates from F1c's profile."}},
    "ma-humana": {"payer_id": "ma-humana", "name": "Humana Medicare Advantage", "kind": "medicare_advantage",
                  "state": "NC", "grouper": "msdrg_v44",
                  "pricing": {"professional_pct_of_medicare": 1.0, "inpatient_pct_of_medicare": 1.0,
                              "outpatient_pct_of_medicare": 1.0, "basis": "illustrative"}},
    "medicare": {"payer_id": "medicare", "name": "Medicare", "kind": "medicare", "state": None, "grouper": "msdrg_v44",
                 "pricing": {"professional_pct_of_medicare": 1.0, "inpatient_pct_of_medicare": 1.0,
                             "outpatient_pct_of_medicare": 1.0, "basis": "medicare_ipps"}},
    "nc-healthy-blue": {"payer_id": "nc-healthy-blue", "name": "Healthy Blue (NC Medicaid)", "kind": "medicaid_plan",
                        "state": "NC", "grouper": "msdrg_v44_nc", "program": "NC Medicaid Standard Plan",
                        "pricing": {"inpatient": "NC Medicaid MS-DRG v44 (NC weights x the hospital's NC base rate); "
                                                 "the plan pays at least the fee-for-service rate",
                                    "professional_pct_of_medicare": 0.95, "professional_basis": "illustrative",
                                    "outpatient_pct_of_medicare": 0.85}},
    "nc-wellcare": {"payer_id": "nc-wellcare", "name": "WellCare of North Carolina", "kind": "medicaid_plan",
                    "state": "NC", "grouper": "msdrg_v44_nc", "program": "NC Medicaid Standard Plan",
                    "pricing": {"inpatient": "NC Medicaid MS-DRG v44 (NC weights x the hospital's NC base rate); "
                                             "the plan pays at least the fee-for-service rate",
                                "professional_pct_of_medicare": 0.95, "professional_basis": "illustrative",
                                "outpatient_pct_of_medicare": 0.85}},
    "uhc": {"payer_id": "uhc", "name": "UnitedHealthcare (commercial)", "kind": "commercial", "state": None,
            "grouper": "contract",
            "pricing": {"professional_pct_of_medicare": 1.35, "inpatient_pct_of_medicare": 2.25,
                        "outpatient_pct_of_medicare": 2.65, "basis": "illustrative",
                        "note": "Simulated contract rates from F1c's profile."}},
    "ma-uhc": {"payer_id": "ma-uhc", "name": "UnitedHealthcare Medicare Advantage", "kind": "medicare_advantage",
               "state": "NC", "grouper": "msdrg_v44",
               "pricing": {"professional_pct_of_medicare": 1.0, "inpatient_pct_of_medicare": 1.0,
                           "outpatient_pct_of_medicare": 1.0, "basis": "illustrative"}},
    "ma-aetna": {"payer_id": "ma-aetna", "name": "Aetna Medicare Advantage", "kind": "medicare_advantage",
                 "state": "NC", "grouper": "msdrg_v44",
                 "pricing": {"professional_pct_of_medicare": 1.0, "inpatient_pct_of_medicare": 1.0,
                             "outpatient_pct_of_medicare": 1.0, "basis": "illustrative"}},
}

# Synthetic providers. Names are invented and belong to no real person.
PROVIDERS = [
    # c1 Pinecrest
    {"prov_id": "prov-whitlock-g", "credential": "MD", "role": "emergency physician", "name": "Graham Whitlock, MD", "specialty": "Emergency Medicine",
     "hospital_id": "pinecrest", "group": "medical_group", "cases": ["c1-medicine"]},
    {"prov_id": "prov-raghavan-m", "credential": "MD", "role": "hospitalist", "name": "Meera Raghavan, MD", "specialty": "Hospital Medicine",
     "hospital_id": "pinecrest", "group": "medical_group", "cases": ["c1-medicine"]},
    {"prov_id": "prov-venn-p", "credential": "MD", "role": "radiologist", "name": "Priscilla Venn, MD", "specialty": "Diagnostic Radiology",
     "hospital_id": "pinecrest", "group": "independent", "cases": ["c1-medicine"]},
    {"prov_id": "staff-greene-t", "credential": "RN", "role": "registered nurse", "name": "Tasha Greene, RN", "specialty": "Nursing", "hospital_id": "pinecrest",
     "group": "medical_group", "cases": ["c1-medicine"]},
    {"prov_id": "staff-duarte-k", "credential": "RN", "role": "registered nurse", "name": "Kevin Duarte, RN", "specialty": "Nursing", "hospital_id": "pinecrest",
     "group": "medical_group", "cases": ["c1-medicine"]},
    {"prov_id": "staff-pike-l", "credential": "RD", "role": "dietitian", "name": "Lauren Pike, RD, LDN", "specialty": "Clinical Nutrition",
     "hospital_id": "pinecrest", "group": "medical_group", "cases": ["c1-medicine"]},
    # c2 Lakeshore
    {"prov_id": "prov-okoro-d", "credential": "MD", "role": "emergency physician", "name": "Danielle Okoro, MD", "specialty": "Emergency Medicine",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c2-emergency"]},
    {"prov_id": "prov-hsu-v", "credential": "MD", "role": "hospitalist", "name": "Victor Hsu, MD", "specialty": "Hospital Medicine",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c2-emergency"]},
    {"prov_id": "prov-marsh-e", "credential": "MD", "role": "radiologist", "name": "Ellen Marsh, MD", "specialty": "Diagnostic Radiology",
     "hospital_id": "lakeshore", "group": "independent", "cases": ["c2-emergency"]},
    {"prov_id": "staff-castillo-r", "credential": "RN", "role": "registered nurse", "name": "Rosa Castillo, RN", "specialty": "Nursing",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c2-emergency"]},
    # c3 Oakfield
    {"prov_id": "prov-lindqvist-g", "credential": "MD", "role": "orthopedist", "name": "Gregory Lindqvist, MD", "specialty": "Orthopaedic Surgery",
     "hospital_id": "oakfield", "group": "medical_group", "cases": ["c3-surgery"]},
    {"prov_id": "prov-bhatt-r", "credential": "MD", "role": "anesthesiologist", "name": "Ravi Bhatt, MD", "specialty": "Anesthesiology",
     "hospital_id": "oakfield", "group": "independent", "cases": ["c3-surgery"]},
    {"prov_id": "staff-nguyen-a", "credential": "RN", "role": "registered nurse", "name": "Anh Nguyen, RN", "specialty": "Perioperative Nursing",
     "hospital_id": "oakfield", "group": "medical_group", "cases": ["c3-surgery"]},
    # c4 clinic (Pinecrest market)
    {"prov_id": "prov-abernethy-c", "credential": "MD", "role": "primary care physician", "name": "Catherine Abernethy, MD", "specialty": "Family Medicine",
     "hospital_id": "pinecrest", "group": "medical_group", "cases": ["c4-clinic"],
     "location_id": "chmg-silverleaf-pc"},
    {"prov_id": "prov-rahimi-f", "credential": "MD", "role": "nephrologist", "name": "Faisal Rahimi, MD", "specialty": "Nephrology",
     "hospital_id": "contoso-medical-center", "group": "outside", "cases": ["c4-clinic"]},
    {"prov_id": "staff-boyd-j", "credential": "CMA", "role": "medical assistant", "name": "Jalisa Boyd, CMA", "specialty": "Medical Assistant",
     "hospital_id": "pinecrest", "group": "medical_group", "cases": ["c4-clinic"],
     "location_id": "chmg-silverleaf-pc"},
    # c5 Lakeshore
    {"prov_id": "prov-castellano-l", "credential": "MD", "role": "obstetrician", "name": "Lauren Castellano, MD", "specialty": "Obstetrics and Gynecology",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c5-births"]},
    {"prov_id": "prov-treadwell-m", "credential": "MD", "role": "laborist", "name": "Monica Treadwell, MD", "specialty": "Obstetrics and Gynecology",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c5-births"]},
    {"prov_id": "prov-fairley-o", "credential": "MD", "role": "anesthesiologist", "name": "Owen Fairley, MD", "specialty": "Anesthesiology",
     "hospital_id": "lakeshore", "group": "independent", "cases": ["c5-births"]},
    {"prov_id": "prov-park-n", "credential": "MD", "role": "newborn hospitalist", "name": "Naomi Park, MD", "specialty": "Pediatrics (Newborn Hospitalist)",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c5-births"]},
    {"prov_id": "staff-ruiz-c", "credential": "RN", "role": "registered nurse", "name": "Carmen Ruiz, RN", "specialty": "Labor and Delivery Nursing",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c5-births"]},
    {"prov_id": "staff-ellison-b", "credential": "RN", "role": "registered nurse", "name": "Brianna Ellison, RN", "specialty": "Mother-Baby Nursing",
     "hospital_id": "lakeshore", "group": "medical_group", "cases": ["c5-births"]},
]

PROV = {p["prov_id"]: p for p in PROVIDERS}

"""Reference data for the revenue cycle build: facilities, payers and contracts, DRGs, services, CARC/RARC codes,
denial categories and work queues.

Payer names are real national payers; every rate, denial and payment in the dataset is
synthetic. Medicare base rates, DRG weights and OPPS/MPFS amounts are rounded approximations of public CMS figures and
are replaced by CMS's FY2026 Table 5 weights when that file is available (see public.py).
CPT codes carry short descriptions written for this demo (not AMA descriptors).
"""
from __future__ import annotations

from datetime import date

AS_OF = date(2026, 7, 15)          # last discharge in the Epic data; "today" for the app
DATA_START = date(2024, 1, 1)      # accounts start here (six months of history before the displayed window)
DISPLAY_START = date(2024, 7, 1)   # trends start here
FY_START_MONTH = 10                # fiscal year runs October to September (FY2026 = Oct 2025 - Sep 2026)
SEED = 20261213

# --- Facilities (REV_LOC_ID from CLARITY_DEP) ---------------------------------------------------------------------
# share = share of system volume; base = Medicare IPPS payment per DRG weight (wage index, IME and DSH folded in);
# markup = gross charge / Medicare payment.
FACILITIES = {
    "CONTOSO MEDICAL CENTER": dict(code="CMC", city="Boston", kind="Academic medical center", share=0.36, base=13600, markup=3.3),
    "CONTOSO CENTRAL HOSPITAL": dict(code="CCH", city="Worcester", kind="Teaching hospital", share=0.15, base=10900, markup=2.95),
    "CONTOSO NORTH SHORE HOSPITAL": dict(code="CNS", city="Lowell", kind="Community hospital", share=0.13, base=10100, markup=2.85),
    "CONTOSO WESTERN HOSPITAL": dict(code="CWH", city="Springfield", kind="Teaching hospital", share=0.12, base=10500, markup=2.85),
    "CONTOSO SOUTH COAST HOSPITAL": dict(code="CSC", city="New Bedford", kind="Community hospital", share=0.10, base=9800, markup=2.75),
    "CONTOSO CAPE AND ISLANDS HOSPITAL": dict(code="CCI", city="Hyannis", kind="Community hospital", share=0.08, base=9900, markup=2.75),
    "CONTOSO BERKSHIRE HOSPITAL": dict(code="CBH", city="Pittsfield", kind="Community hospital", share=0.06, base=9600, markup=2.7),
}

# --- Financial classes and payers ---------------------------------------------------------------------------------
FIN_CLASSES = {1: "Commercial", 2: "Medicare", 3: "Medicaid", 4: "Self-pay", 5: "Workers' comp", 6: "Medicare Advantage", 7: "Managed Medicaid"}

# denial: base initial denial probability by billing group (IP, OP, PB); adj: median days to adjudicate;
# mult: contract as a multiple of Medicare (ip, op, pb); tf: timely filing limit (days); appeal: appeal window (days);
# overturn: base appeal overturn rate; synthea: Synthea Coherent payer names that map here.
PAYERS = [
    dict(id=1001, name="Medicare", fc=2, short="Medicare", denial=(0.045, 0.065, 0.055), adj=14, mult=(1.00, 1.00, 1.00), tf=365, appeal=120, overturn=0.56),
    dict(id=1002, name="UnitedHealthcare Medicare Advantage", fc=6, short="UHC MA", denial=(0.125, 0.105, 0.085), adj=21, mult=(1.01, 1.00, 1.00), tf=90, appeal=60, overturn=0.44),
    dict(id=1003, name="Humana Medicare Advantage", fc=6, short="Humana MA", denial=(0.115, 0.11, 0.09), adj=23, mult=(1.00, 1.00, 1.00), tf=180, appeal=60, overturn=0.41),
    dict(id=1004, name="Aetna Medicare Advantage", fc=6, short="Aetna MA", denial=(0.105, 0.095, 0.08), adj=20, mult=(1.02, 1.01, 1.00), tf=120, appeal=60, overturn=0.46),
    dict(id=1005, name="Medicaid", fc=3, short="Medicaid", denial=(0.10, 0.115, 0.11), adj=31, mult=(0.82, 0.78, 0.74), tf=90, appeal=60, overturn=0.47),
    dict(id=1006, name="UnitedHealthcare Community Plan", fc=7, short="UHC Community", denial=(0.13, 0.125, 0.12), adj=29, mult=(0.86, 0.82, 0.78), tf=90, appeal=60, overturn=0.45),
    dict(id=1007, name="Blue Cross Blue Shield", fc=1, short="BCBS", denial=(0.07, 0.08, 0.07), adj=19, mult=(2.05, 2.25, 1.45), tf=90, appeal=180, overturn=0.55),
    dict(id=1008, name="UnitedHealthcare", fc=1, short="UHC", denial=(0.105, 0.10, 0.09), adj=22, mult=(1.90, 2.05, 1.35), tf=90, appeal=180, overturn=0.50),
    dict(id=1009, name="Aetna", fc=1, short="Aetna", denial=(0.09, 0.09, 0.08), adj=21, mult=(1.95, 2.10, 1.40), tf=120, appeal=180, overturn=0.52),
    dict(id=1010, name="Cigna Healthcare", fc=1, short="Cigna", denial=(0.09, 0.095, 0.085), adj=20, mult=(1.98, 2.15, 1.40), tf=90, appeal=180, overturn=0.51),
    dict(id=1011, name="Anthem", fc=1, short="Anthem", denial=(0.10, 0.10, 0.09), adj=24, mult=(1.85, 2.00, 1.32), tf=90, appeal=180, overturn=0.49),
    dict(id=1012, name="Workers' Compensation", fc=5, short="Workers' comp", denial=(0.15, 0.14, 0.13), adj=44, mult=(1.25, 1.30, 1.20), tf=180, appeal=90, overturn=0.40),
    dict(id=1013, name="Self-pay", fc=4, short="Self-pay", denial=(0.0, 0.0, 0.0), adj=0, mult=(0.38, 0.38, 0.38), tf=9999, appeal=0, overturn=0.0),
]
PAYER_BY_ID = {p["id"]: p for p in PAYERS}
MCR, UHC_MA, HUM_MA, AET_MA, MCD, UHC_CP, BCBS, UHC, AETNA, CIGNA, ANTHEM, WC, SELF = (p["id"] for p in PAYERS)

# Benefit plans: (plan_id, payer_id, plan name, product type, share within payer)
PLANS = [
    (2001, MCR, "Medicare Part A and B", "Medicare FFS", 1.0),
    (2002, UHC_MA, "AARP Medicare Advantage HMO", "MA HMO", 0.55), (2003, UHC_MA, "AARP Medicare Advantage PPO", "MA PPO", 0.45),
    (2004, HUM_MA, "Humana Gold Plus HMO", "MA HMO", 0.6), (2005, HUM_MA, "Humana Choice PPO", "MA PPO", 0.4),
    (2006, AET_MA, "Aetna Medicare Eagle PPO", "MA PPO", 1.0),
    (2007, MCD, "Medicaid Standard", "Medicaid FFS", 1.0),
    (2008, UHC_CP, "Community Plan Medicaid MCO", "Medicaid MCO", 1.0),
    (2009, BCBS, "Blue Choice HMO", "HMO", 0.38), (2010, BCBS, "Blue Care PPO", "PPO", 0.40), (2011, BCBS, "Blue Saver HDHP", "HDHP", 0.22),
    (2012, UHC, "Choice Plus PPO", "PPO", 0.55), (2013, UHC, "Navigate HMO", "HMO", 0.2), (2014, UHC, "Choice Plus HDHP", "HDHP", 0.25),
    (2015, AETNA, "Open Access Managed Choice", "PPO", 0.6), (2016, AETNA, "Aetna HMO", "HMO", 0.2), (2017, AETNA, "Aetna HDHP with HSA", "HDHP", 0.2),
    (2018, CIGNA, "Open Access Plus", "PPO", 0.65), (2019, CIGNA, "Cigna HDHP", "HDHP", 0.35),
    (2020, ANTHEM, "Blue Access PPO", "PPO", 0.6), (2021, ANTHEM, "Anthem HDHP", "HDHP", 0.4),
    (2022, WC, "Workers' compensation claim", "Workers' comp", 1.0),
    (2023, SELF, "Uninsured", "Self-pay", 1.0),
]

# Payer mix (share of accounts) by age band and billing group; rows: payer id -> weight
MIX_65_PLUS = {MCR: 0.52, UHC_MA: 0.17, HUM_MA: 0.10, AET_MA: 0.07, MCD: 0.04, BCBS: 0.04, UHC: 0.02, AETNA: 0.015, CIGNA: 0.01, ANTHEM: 0.005, SELF: 0.01, WC: 0.0}
MIX_UNDER_65 = {MCD: 0.17, UHC_CP: 0.10, BCBS: 0.24, UHC: 0.13, AETNA: 0.10, CIGNA: 0.08, ANTHEM: 0.07, MCR: 0.04, WC: 0.025, SELF: 0.045, UHC_MA: 0.0, HUM_MA: 0.0, AET_MA: 0.0}

# Synthea Coherent payer names -> demo payer for the Epic (chart-linked) patients
SYNTHEA_PAYER = {"Medicare": MCR, "Medicaid": MCD, "Dual Eligible": MCR, "Humana": HUM_MA, "Blue Cross Blue Shield": BCBS,
                 "UnitedHealthcare": UHC, "Aetna": AETNA, "Cigna Health": CIGNA, "Anthem": ANTHEM, "NO_INSURANCE": SELF}

# --- Patient classes (HB and PB) ----------------------------------------------------------------------------------
# annual: accounts per year system-wide; group: index into payer denial/mult tuples (0 IP, 1 OP, 2 PB)
CLASSES = {
    "Inpatient": dict(annual=58000, group=0, bill="HB", form="837I", age65=0.52),
    "Observation": dict(annual=15000, group=1, bill="HB", form="837I", age65=0.55),
    "Emergency": dict(annual=140000, group=1, bill="HB", form="837I", age65=0.28),
    "Outpatient surgery": dict(annual=37000, group=1, bill="HB", form="837I", age65=0.45),
    "Outpatient imaging": dict(annual=112000, group=1, bill="HB", form="837I", age65=0.42),
    "Infusion and oncology": dict(annual=33000, group=1, bill="HB", form="837I", age65=0.50),
    "Outpatient clinic": dict(annual=72000, group=1, bill="HB", form="837I", age65=0.38),
    "Professional": dict(annual=265000, group=2, bill="PB", form="837P", age65=0.36),
}

# --- DRGs (MS-DRG v43, FY2026). weight = approximate relative weight; replaced by CMS Table 5 when available -------
# (drg, name, weight, gmlos, service line, family, tier, share within IP volume)
DRGS = [
    ("871", "Septicemia or severe sepsis without MV >96 hours with MCC", 1.92, 4.4, "Medicine", "SEPSIS", "MCC", 0.060),
    ("872", "Septicemia or severe sepsis without MV >96 hours without MCC", 1.05, 3.3, "Medicine", "SEPSIS", "NONE", 0.024),
    ("870", "Septicemia or severe sepsis with MV >96 hours", 4.55, 11.6, "Medicine", "SEPSIS_MV", "MV", 0.005),
    ("291", "Heart failure and shock with MCC", 1.34, 3.9, "Cardiology", "HF", "MCC", 0.032),
    ("292", "Heart failure and shock with CC", 0.91, 3.0, "Cardiology", "HF", "CC", 0.020),
    ("293", "Heart failure and shock without CC/MCC", 0.66, 2.3, "Cardiology", "HF", "NONE", 0.010),
    ("190", "Chronic obstructive pulmonary disease with MCC", 1.16, 3.6, "Pulmonary", "COPD", "MCC", 0.014),
    ("191", "Chronic obstructive pulmonary disease with CC", 0.90, 2.9, "Pulmonary", "COPD", "CC", 0.011),
    ("192", "Chronic obstructive pulmonary disease without CC/MCC", 0.72, 2.4, "Pulmonary", "COPD", "NONE", 0.007),
    ("193", "Simple pneumonia and pleurisy with MCC", 1.31, 3.9, "Pulmonary", "PNEU", "MCC", 0.020),
    ("194", "Simple pneumonia and pleurisy with CC", 0.89, 3.0, "Pulmonary", "PNEU", "CC", 0.013),
    ("195", "Simple pneumonia and pleurisy without CC/MCC", 0.67, 2.4, "Pulmonary", "PNEU", "NONE", 0.006),
    ("189", "Pulmonary edema and respiratory failure", 1.24, 3.4, "Pulmonary", "RESP", "NONE", 0.012),
    ("207", "Respiratory system diagnosis with ventilator support >96 hours", 5.62, 12.3, "Pulmonary", "VENT", "MV", 0.004),
    ("177", "Respiratory infections and inflammations with MCC", 1.72, 5.0, "Pulmonary", "RESPINF", "MCC", 0.008),
    ("064", "Intracranial hemorrhage or cerebral infarction with MCC", 1.86, 4.3, "Neurosciences", "STROKE", "MCC", 0.010),
    ("065", "Intracranial hemorrhage or cerebral infarction with CC or tPA in 24 hours", 1.09, 3.0, "Neurosciences", "STROKE", "CC", 0.011),
    ("066", "Intracranial hemorrhage or cerebral infarction without CC/MCC", 0.80, 2.2, "Neurosciences", "STROKE", "NONE", 0.004),
    ("101", "Seizures without MCC", 0.80, 2.4, "Neurosciences", "SEIZ", "NONE", 0.008),
    ("682", "Renal failure with MCC", 1.48, 4.1, "Nephrology", "RENAL", "MCC", 0.014),
    ("683", "Renal failure with CC", 0.90, 3.1, "Nephrology", "RENAL", "CC", 0.012),
    ("684", "Renal failure without CC/MCC", 0.62, 2.3, "Nephrology", "RENAL", "NONE", 0.004),
    ("689", "Kidney and urinary tract infections with MCC", 1.12, 3.5, "Medicine", "UTI", "MCC", 0.012),
    ("690", "Kidney and urinary tract infections without MCC", 0.79, 2.6, "Medicine", "UTI", "NONE", 0.014),
    ("377", "GI hemorrhage with MCC", 1.76, 4.0, "Gastroenterology", "GIB", "MCC", 0.008),
    ("378", "GI hemorrhage with CC", 0.99, 3.0, "Gastroenterology", "GIB", "CC", 0.010),
    ("379", "GI hemorrhage without CC/MCC", 0.68, 2.3, "Gastroenterology", "GIB", "NONE", 0.003),
    ("392", "Esophagitis, gastroenteritis and misc digestive disorders without MCC", 0.76, 2.5, "Gastroenterology", "GI", "NONE", 0.022),
    ("603", "Cellulitis without MCC", 0.86, 3.2, "Medicine", "CELL", "NONE", 0.016),
    ("638", "Diabetes with CC", 0.85, 2.8, "Medicine", "DM", "CC", 0.010),
    ("641", "Misc disorders of nutrition, metabolism, fluids and electrolytes without MCC", 0.81, 2.7, "Medicine", "META", "NONE", 0.012),
    ("312", "Syncope and collapse", 0.81, 2.3, "Cardiology", "SYNC", "NONE", 0.014),
    ("313", "Chest pain", 0.62, 1.6, "Cardiology", "CP", "NONE", 0.012),
    ("309", "Cardiac arrhythmia and conduction disorders with CC", 0.82, 2.4, "Cardiology", "ARR", "CC", 0.014),
    ("280", "Acute myocardial infarction, discharged alive with MCC", 1.70, 4.1, "Cardiology", "AMI", "MCC", 0.008),
    ("281", "Acute myocardial infarction, discharged alive with CC", 1.04, 2.7, "Cardiology", "AMI", "CC", 0.005),
    ("885", "Psychoses", 1.26, 7.0, "Behavioral health", "PSY", "NONE", 0.030),
    ("897", "Alcohol, drug abuse or dependence without rehabilitation therapy without MCC", 0.76, 3.3, "Behavioral health", "SUD", "NONE", 0.012),
    ("917", "Poisoning and toxic effects of drugs with MCC", 1.42, 3.4, "Medicine", "POIS", "MCC", 0.006),
    ("918", "Poisoning and toxic effects of drugs without MCC", 0.71, 2.1, "Medicine", "POIS", "NONE", 0.007),
    ("811", "Red blood cell disorders with MCC", 1.21, 3.4, "Medicine", "RBC", "MCC", 0.004),
    ("812", "Red blood cell disorders without MCC", 0.83, 2.5, "Medicine", "RBC", "NONE", 0.008),
    ("948", "Signs and symptoms without MCC", 0.76, 2.6, "Medicine", "SS", "NONE", 0.008),
    ("470", "Major hip and knee joint replacement or reattachment of lower extremity without MCC", 1.91, 2.0, "Orthopedics", "JOINT", "NONE", 0.022),
    ("469", "Major hip and knee joint replacement or reattachment of lower extremity with MCC", 3.06, 4.6, "Orthopedics", "JOINT", "MCC", 0.003),
    ("481", "Hip and femur procedures except major joint with CC", 2.03, 4.3, "Orthopedics", "HIPFX", "CC", 0.006),
    ("480", "Hip and femur procedures except major joint with MCC", 3.04, 6.2, "Orthopedics", "HIPFX", "MCC", 0.004),
    ("460", "Spinal fusion except cervical without MCC", 4.02, 2.8, "Orthopedics", "SPINE", "NONE", 0.008),
    ("473", "Cervical spinal fusion without CC/MCC", 2.62, 1.4, "Orthopedics", "CSPINE", "NONE", 0.004),
    ("321", "Percutaneous cardiovascular procedures with intraluminal device with MCC or 4+ arteries/stents", 2.94, 3.3, "Cardiology", "PCI", "MCC", 0.006),
    ("322", "Percutaneous cardiovascular procedures with intraluminal device without MCC", 1.96, 1.8, "Cardiology", "PCI", "NONE", 0.008),
    ("266", "Endovascular cardiac valve replacement and supplement procedures with MCC", 6.68, 3.8, "Cardiology", "TAVR", "MCC", 0.002),
    ("267", "Endovascular cardiac valve replacement and supplement procedures without MCC", 4.86, 1.7, "Cardiology", "TAVR", "NONE", 0.005),
    ("216", "Cardiac valve and other major cardiothoracic procedures with cardiac catheterization with MCC", 9.62, 11.2, "Cardiothoracic surgery", "VALVE", "MCC", 0.002),
    ("329", "Major small and large bowel procedures with MCC", 4.62, 9.6, "General surgery", "BOWEL", "MCC", 0.004),
    ("330", "Major small and large bowel procedures with CC", 2.62, 5.3, "General surgery", "BOWEL", "CC", 0.006),
    ("418", "Laparoscopic cholecystectomy without CDE with CC", 1.67, 3.1, "General surgery", "CHOLE", "CC", 0.006),
    ("853", "Infectious and parasitic diseases with OR procedure with MCC", 4.95, 10.4, "General surgery", "INFOR", "MCC", 0.004),
    ("025", "Craniotomy and endovascular intracranial procedures with MCC", 4.82, 6.8, "Neurosciences", "CRANI", "MCC", 0.003),
    ("003", "ECMO or tracheostomy with MV >96 hours or principal diagnosis except face, mouth and neck with major OR", 18.4, 25.9, "Critical care", "TRACH", "MV", 0.0012),
    ("807", "Vaginal delivery without sterilization or D&C without CC/MCC", 0.63, 1.9, "Obstetrics", "VAG", "NONE", 0.050),
    ("806", "Vaginal delivery without sterilization or D&C with CC", 0.74, 2.2, "Obstetrics", "VAG", "CC", 0.014),
    ("788", "Cesarean section without sterilization without CC/MCC", 0.89, 2.6, "Obstetrics", "CSEC", "NONE", 0.020),
    ("787", "Cesarean section without sterilization with CC", 0.99, 3.0, "Obstetrics", "CSEC", "CC", 0.008),
    ("795", "Normal newborn", 0.20, 2.0, "Newborn", "NB", "NONE", 0.055),
    ("790", "Extreme immaturity or respiratory distress syndrome, neonate", 5.15, 17.9, "Newborn", "NICU", "NONE", 0.003),
    ("846", "Chemotherapy without acute leukemia as secondary diagnosis with MCC", 2.25, 5.4, "Oncology", "CHEMO", "MCC", 0.004),
    ("847", "Chemotherapy without acute leukemia as secondary diagnosis with CC", 1.12, 3.1, "Oncology", "CHEMO", "CC", 0.006),
    ("834", "Acute leukemia without major OR procedure with MCC", 5.48, 13.0, "Oncology", "LEUK", "MCC", 0.002),
    ("014", "Allogeneic bone marrow transplant", 11.2, 25.0, "Oncology", "BMT", "NONE", 0.0008),
    ("652", "Kidney transplant", 3.20, 4.6, "Transplant", "KTX", "NONE", 0.001),
]
# CDI tier upgrades within a family: lower tier -> next tier up (what a documented CC/MCC changes)
DRG_UPGRADE = {"872": "871", "292": "291", "293": "292", "191": "190", "192": "191", "194": "193", "195": "194",
               "065": "064", "066": "065", "683": "682", "684": "683", "690": "689", "378": "377", "379": "378",
               "281": "280", "812": "811", "918": "917", "330": "329", "806": None, "481": "480", "470": "469",
               "322": "321", "267": "266", "847": "846"}

# --- Outpatient (HB) and professional (PB) services ---------------------------------------------------------------
# (code, short description, class, service line, Medicare payment, auth group, share within class)
# auth group: "AUTH" = commercial/MA/Medicaid managed plans require prior authorization; "" = none
SERVICES = [
    # Emergency (facility levels)
    ("99282", "ED visit, facility level 2", "Emergency", "Emergency medicine", 165, "", 0.10),
    ("99283", "ED visit, facility level 3", "Emergency", "Emergency medicine", 295, "", 0.32),
    ("99284", "ED visit, facility level 4", "Emergency", "Emergency medicine", 470, "", 0.36),
    ("99285", "ED visit, facility level 5", "Emergency", "Emergency medicine", 690, "", 0.18),
    ("99291", "ED critical care, first hour", "Emergency", "Emergency medicine", 1020, "", 0.04),
    # Observation (comprehensive APC)
    ("G0378", "Hospital observation services, per hour (comprehensive)", "Observation", "Medicine", 2650, "", 1.0),
    # Outpatient surgery
    ("45380", "Colonoscopy with biopsy", "Outpatient surgery", "Gastroenterology", 1120, "", 0.16),
    ("43239", "Upper GI endoscopy with biopsy", "Outpatient surgery", "Gastroenterology", 960, "", 0.10),
    ("29881", "Knee arthroscopy with meniscectomy", "Outpatient surgery", "Orthopedics", 3450, "AUTH", 0.07),
    ("66984", "Cataract removal with lens implant", "Outpatient surgery", "Ophthalmology", 2310, "", 0.10),
    ("47562", "Laparoscopic cholecystectomy", "Outpatient surgery", "General surgery", 5650, "AUTH", 0.06),
    ("49650", "Laparoscopic inguinal hernia repair", "Outpatient surgery", "General surgery", 4320, "AUTH", 0.06),
    ("27447", "Total knee arthroplasty (outpatient)", "Outpatient surgery", "Orthopedics", 12650, "AUTH", 0.05),
    ("27130", "Total hip arthroplasty (outpatient)", "Outpatient surgery", "Orthopedics", 12650, "AUTH", 0.03),
    ("92928", "Coronary stent placement (outpatient)", "Outpatient surgery", "Cardiology", 11240, "AUTH", 0.04),
    ("93458", "Left heart catheterization with angiography", "Outpatient surgery", "Cardiology", 3320, "AUTH", 0.07),
    ("93656", "Atrial fibrillation ablation", "Outpatient surgery", "Cardiology", 24600, "AUTH", 0.02),
    ("19301", "Partial mastectomy (lumpectomy)", "Outpatient surgery", "Oncology", 5420, "AUTH", 0.04),
    ("52000", "Cystoscopy", "Outpatient surgery", "Urology", 610, "", 0.08),
    ("64721", "Carpal tunnel release", "Outpatient surgery", "Orthopedics", 2050, "AUTH", 0.05),
    ("63030", "Lumbar laminotomy and discectomy", "Outpatient surgery", "Orthopedics", 6800, "AUTH", 0.04),
    ("33208", "Pacemaker insertion, dual chamber", "Outpatient surgery", "Cardiology", 10900, "AUTH", 0.03),
    # Outpatient imaging
    ("71046", "Chest X-ray, 2 views", "Outpatient imaging", "Imaging", 72, "", 0.18),
    ("70450", "CT head without contrast", "Outpatient imaging", "Imaging", 190, "", 0.10),
    ("71260", "CT chest with contrast", "Outpatient imaging", "Imaging", 285, "AUTH", 0.09),
    ("74177", "CT abdomen and pelvis with contrast", "Outpatient imaging", "Imaging", 410, "AUTH", 0.10),
    ("70553", "MRI brain without and with contrast", "Outpatient imaging", "Imaging", 515, "AUTH", 0.07),
    ("72148", "MRI lumbar spine without contrast", "Outpatient imaging", "Imaging", 265, "AUTH", 0.08),
    ("73721", "MRI knee without contrast", "Outpatient imaging", "Imaging", 265, "AUTH", 0.05),
    ("78815", "PET/CT, skull base to mid-thigh", "Outpatient imaging", "Imaging", 1460, "AUTH", 0.04),
    ("76700", "Ultrasound, complete abdomen", "Outpatient imaging", "Imaging", 150, "", 0.10),
    ("77067", "Screening mammography with tomosynthesis", "Outpatient imaging", "Imaging", 205, "", 0.11),
    ("93306", "Transthoracic echocardiogram, complete", "Outpatient imaging", "Cardiology", 560, "", 0.05),
    ("78452", "Myocardial perfusion imaging (SPECT), multiple", "Outpatient imaging", "Cardiology", 1110, "AUTH", 0.03),
    # Infusion and oncology (drug + administration)
    ("J9271", "Pembrolizumab infusion, 200 mg", "Infusion and oncology", "Oncology", 11600, "AUTH", 0.16),
    ("J9312", "Rituximab infusion", "Infusion and oncology", "Oncology", 7900, "AUTH", 0.07),
    ("J1745", "Infliximab infusion", "Infusion and oncology", "Rheumatology", 4200, "AUTH", 0.10),
    ("J0897", "Denosumab injection", "Infusion and oncology", "Oncology", 2350, "AUTH", 0.12),
    ("J2506", "Pegfilgrastim injection", "Infusion and oncology", "Oncology", 3300, "AUTH", 0.10),
    ("J9035", "Bevacizumab infusion", "Infusion and oncology", "Oncology", 2900, "AUTH", 0.08),
    ("96413", "Chemotherapy infusion, first hour (with standard drug)", "Infusion and oncology", "Oncology", 1850, "AUTH", 0.20),
    ("77385", "IMRT radiation treatment delivery (course)", "Infusion and oncology", "Radiation oncology", 9800, "AUTH", 0.07),
    ("90935", "Hemodialysis, single evaluation", "Infusion and oncology", "Nephrology", 310, "", 0.10),
    # Outpatient clinic (hospital-based facility fees and therapy)
    ("G0463", "Hospital outpatient clinic visit (facility fee)", "Outpatient clinic", "Primary care", 135, "", 0.55),
    ("97110", "Therapeutic exercise, PT, per series", "Outpatient clinic", "Rehabilitation", 260, "AUTH", 0.15),
    ("95810", "Polysomnography (sleep study)", "Outpatient clinic", "Pulmonary", 820, "AUTH", 0.06),
    ("93798", "Cardiac rehabilitation session series", "Outpatient clinic", "Cardiology", 640, "", 0.06),
    ("36415", "Outpatient laboratory panel", "Outpatient clinic", "Laboratory", 48, "", 0.18),
    # Professional (PB)
    ("99213", "Office visit, established, low complexity", "Professional", "Primary care", 92, "", 0.21),
    ("99214", "Office visit, established, moderate complexity", "Professional", "Primary care", 131, "", 0.20),
    ("99215", "Office visit, established, high complexity", "Professional", "Specialty care", 184, "", 0.06),
    ("99204", "Office visit, new patient, moderate complexity", "Professional", "Specialty care", 171, "", 0.06),
    ("99223", "Initial hospital care, high complexity", "Professional", "Hospital medicine", 210, "", 0.06),
    ("99233", "Subsequent hospital care, high complexity", "Professional", "Hospital medicine", 151, "", 0.08),
    ("99285", "ED physician visit, high complexity", "Professional", "Emergency medicine", 191, "", 0.07),
    ("G2211", "Visit complexity add-on with office visit", "Professional", "Primary care", 16, "", 0.04),
    ("99442", "Telehealth visit, 11-20 minutes", "Professional", "Primary care", 75, "", 0.04),
    ("27447-PB", "Total knee arthroplasty, surgeon fee", "Professional", "Orthopedics", 1330, "AUTH", 0.02),
    ("33361-PB", "TAVR, surgeon fee", "Professional", "Cardiology", 1210, "AUTH", 0.005),
    ("47562-PB", "Laparoscopic cholecystectomy, surgeon fee", "Professional", "General surgery", 650, "AUTH", 0.015),
    ("00790-PB", "Anesthesia, upper abdominal procedure", "Professional", "Anesthesiology", 420, "", 0.04),
    ("70553-26", "MRI brain, professional interpretation", "Professional", "Radiology", 98, "", 0.05),
    ("71260-26", "CT chest, professional interpretation", "Professional", "Radiology", 52, "", 0.05),
    ("88305-26", "Surgical pathology, professional component", "Professional", "Pathology", 41, "", 0.04),
    ("93306-26", "Echocardiogram, professional interpretation", "Professional", "Cardiology", 64, "", 0.025),
    ("92928-PB", "Coronary stent placement, physician fee", "Professional", "Cardiology", 520, "AUTH", 0.01),
]

# --- CARC / RARC (code, group, short description written for this demo, category) ----------------------------------
CARC = {
    "27": ("CO", "Expenses incurred after coverage terminated", "Eligibility and registration"),
    "31": ("CO", "Patient cannot be identified as the payer's insured", "Eligibility and registration"),
    "109": ("CO", "Service not covered by this payer; submit to the correct payer", "Eligibility and registration"),
    "22": ("CO", "Care may be covered by another payer (coordination of benefits)", "Eligibility and registration"),
    "197": ("CO", "Precertification or authorization absent", "Prior authorization"),
    "198": ("CO", "Precertification or authorization exceeded", "Prior authorization"),
    "50": ("CO", "Not deemed a medical necessity by the payer", "Medical necessity"),
    "167": ("CO", "Diagnosis is not covered", "Medical necessity"),
    "151": ("CO", "Information does not support this many services or this frequency", "Medical necessity"),
    "50L": ("CO", "Inpatient level of care not supported; payable at observation level", "Level of care"),
    "4": ("CO", "Procedure code inconsistent with modifier, or modifier missing", "Coding and bundling"),
    "11": ("CO", "Diagnosis inconsistent with the procedure", "Coding and bundling"),
    "97": ("CO", "Service included in the payment for another service", "Coding and bundling"),
    "236": ("CO", "Procedure or modifier combination not compatible on the same day (NCCI)", "Coding and bundling"),
    "16": ("CO", "Claim lacks information or has billing errors", "Missing information and documentation"),
    "252": ("CO", "Attachment or other documentation required", "Missing information and documentation"),
    "29": ("CO", "Time limit for filing has expired", "Timely filing"),
    "18": ("CO", "Exact duplicate claim or service", "Duplicate claim"),
    "96": ("CO", "Non-covered charge", "Non-covered service"),
    "B7": ("CO", "Provider not certified or eligible on this date of service", "Provider enrollment"),
}
RARC = {
    "N10": "Adjusted based on medical review",
    "M127": "Missing patient medical record for this service",
    "N290": "Missing or invalid rendering provider identifier",
    "MA130": "Incomplete or invalid claim information; correct and resubmit",
    "N479": "Missing explanation of benefits from the other payer",
    "N54": "Claim information does not match the authorized services",
    "M51": "Missing, incomplete or invalid procedure code",
    "N30": "Patient ineligible for this service",
    "N657": "Bill with the appropriate code for these services",
    "N130": "Refer to plan benefit documents for restrictions on this service",
    "M80": "Not covered when performed in the same session as another processed service",
    "N211": "This decision may not be appealed",
}
DENIAL_CATEGORIES = [
    # name, root-cause owner, preventable, CARC codes (weights), default RARC, rework action
    ("Eligibility and registration", "Patient Access", True, {"27": 0.35, "31": 0.30, "109": 0.20, "22": 0.15}, "N30", "Corrected claim"),
    ("Prior authorization", "Patient Access (authorization)", True, {"197": 0.85, "198": 0.15}, "N54", "Appeal"),
    ("Medical necessity", "Utilization review and CDI", False, {"50": 0.70, "167": 0.15, "151": 0.15}, "N10", "Appeal"),
    ("Level of care", "Utilization review", False, {"50L": 1.0}, "N10", "Appeal"),
    ("Coding and bundling", "HIM coding", True, {"4": 0.30, "11": 0.20, "97": 0.25, "236": 0.25}, "M51", "Corrected claim"),
    ("Missing information and documentation", "Billing", True, {"16": 0.65, "252": 0.35}, "MA130", "Corrected claim"),
    ("Timely filing", "Billing", True, {"29": 1.0}, "N211", "Write-off"),
    ("Duplicate claim", "Billing", True, {"18": 1.0}, "", "Void"),
    ("Non-covered service", "Patient Access (financial clearance)", True, {"96": 1.0}, "N130", "Bill patient"),
    ("Provider enrollment", "Provider enrollment", True, {"B7": 1.0}, "N290", "Corrected claim"),
]
CATEGORY_INFO = {c[0]: dict(owner=c[1], preventable=c[2], carcs=c[3], rarc=c[4], action=c[5]) for c in DENIAL_CATEGORIES}

# Work queues (Epic-style WQ names) -> owning team
WORK_QUEUES = [
    ("WQ101", "PA - Eligibility exceptions", "Patient Access"),
    ("WQ102", "PA - Authorization needed for scheduled services", "Authorization"),
    ("WQ201", "HIM - Inpatient coding", "HIM coding"),
    ("WQ202", "CDI - Open physician queries", "CDI"),
    ("WQ203", "Charge review - Documented services without charges", "Revenue integrity"),
    ("WQ301", "HB - Claim edits", "Billing"),
    ("WQ302", "HB - Clearinghouse rejections", "Billing"),
    ("WQ401", "Denials - Eligibility and registration", "Denials"),
    ("WQ402", "Denials - Authorization", "Denials"),
    ("WQ403", "Denials - Clinical (medical necessity and level of care)", "Clinical appeals"),
    ("WQ404", "Denials - Coding and technical", "Denials"),
    ("WQ501", "AR follow-up - No payer response", "AR follow-up"),
    ("WQ502", "AR follow-up - Timely filing at risk", "AR follow-up"),
    ("WQ601", "Underpayments - Contract variance", "Managed care"),
    ("WQ701", "Self-pay - Financial assistance screening", "Patient financial services"),
    ("WQ702", "Self-pay - Payment plan follow-up", "Patient financial services"),
]
# Stable identifiers for each team, the Insights topic each queue
# belongs to, and the financial classes in the order the app lists them. An id stays when its label changes.
TEAM_IDS = {"Patient Access": "patient-access", "Authorization": "authorization", "HIM coding": "him-coding", "CDI": "cdi",
            "Revenue integrity": "revenue-integrity", "Billing": "billing", "Denials": "denials", "Clinical appeals": "clinical-appeals",
            "AR follow-up": "ar-follow-up", "Managed care": "managed-care", "Patient financial services": "patient-financial-services"}
QUEUE_TOPICS = {"WQ101": "patient-access", "WQ102": "patient-access", "WQ201": "mid-cycle", "WQ202": "mid-cycle", "WQ203": "mid-cycle",
                "WQ301": "mid-cycle", "WQ302": "claims-denials", "WQ401": "claims-denials", "WQ402": "claims-denials",
                "WQ403": "claims-denials", "WQ404": "claims-denials", "WQ501": "ar-cash", "WQ502": "ar-cash", "WQ601": "ar-cash",
                "WQ701": "patient-financial", "WQ702": "patient-financial"}
FIN_CLASS_IDS = {1: "commercial", 2: "medicare", 6: "medicare-advantage", 3: "medicaid", 7: "managed-medicaid", 5: "workers-comp", 4: "self-pay"}

# --- Staff costs, illustrative assumptions in typical US ranges and not survey data ------------------------------------
# Revenue cycle teams: FTEs, loaded annual cost per FTE (salary plus benefits), the work and items per FTE a day; used for
# cost to collect and capacity
TEAMS = [
    ("Patient Access", 215, 76000, "Eligibility and registration exceptions", 60),
    ("Authorization", 62, 80000, "Prior authorizations", 18),
    ("HIM coding", 78, 98000, "Inpatient and outpatient coding", 22),
    ("CDI", 26, 128000, "Clinical documentation reviews and queries", 14),
    ("Revenue integrity", 12, 105000, "Charge review", 30),
    ("Billing", 58, 74000, "Claim edits and rejections", 45),
    ("Denials", 46, 78000, "Technical denial rework", 24),
    ("Clinical appeals", 16, 128000, "Medical necessity and level-of-care appeals", 5),
    ("AR follow-up", 64, 72000, "No-response and timely-filing follow-up", 40),
    ("Managed care", 9, 132000, "Underpayment variance review", 12),
    ("Patient financial services", 52, 64000, "Patient balances and financial assistance", 55),
    ("Leadership and analytics", 22, 155000, "Leadership, reporting and training", 0),
]
# An hour of a team's work costs its loaded annual cost over the productive hours of a year (2,080 paid hours less
# leave, holidays and training), $36 to $73 by team. Contract inpatient coders bill $75 to $95 an hour; the build uses $85.
PRODUCTIVE_HOURS = 1800
TEAM_HOURLY_COST = {TEAM_IDS[t[0]]: round(t[2] / PRODUCTIVE_HOURS, 2) for t in TEAMS if t[0] in TEAM_IDS}
CONTRACT_CODER_HOUR = 85.0

FIRST_NAMES = """James Mary Robert Patricia John Jennifer Michael Linda David Elizabeth William Barbara Richard Susan Joseph Jessica
Thomas Sarah Charles Karen Christopher Lisa Daniel Nancy Matthew Betty Anthony Sandra Mark Margaret Donald Ashley Steven Kimberly
Andrew Emily Paul Donna Joshua Michelle Kenneth Carol Kevin Amanda Brian Melissa George Deborah Timothy Stephanie Ronald Dorothy
Jason Rebecca Edward Sharon Jeffrey Laura Ryan Cynthia Jacob Amy Gary Kathleen Nicholas Angela Eric Shirley Jonathan Brenda Stephen
Emma Larry Pamela Justin Nicole Scott Anna Brandon Samantha Benjamin Katherine Samuel Christine Gregory Debra Alexander Rachel Patrick
Carolyn Frank Janet Raymond Maria Jack Olivia Dennis Heather Jerry Helen Tyler Catherine Aaron Diane Jose Julie Adam Victoria Nathan
Joyce Henry Lauren Zachary Kelly Douglas Christina Peter Ruth Kyle Joan Noah Virginia Ethan Judith Jeremy Evelyn Walter Hannah
Christian Andrea Keith Megan Roger Cheryl Terry Jacqueline Austin Madison Sean Teresa Gerald Abigail Carl Sophia Harold Martha
Dylan Sara Arthur Gloria Lawrence Janice Jordan Kathryn Jesse Ann Bryan Isabella Billy Judy Bruce Charlotte Gabriel Julia Joe Grace
Logan Amber Alan Alice Juan Jean Albert Denise Willie Frances Elijah Danielle Wayne Marilyn Randy Natalie Vincent Beverly Mason
Diana Roy Brittany Ralph Theresa Bobby Kayla Russell Alexis Bradley Doris Philip Lori Eugene Tiffany Luis Mei Wei Priya Arjun
Aisha Omar Fatima Hiroshi Yuki Carlos Sofia Mateo Lucia Diego Camila Thanh Minh Kwame Ama Rafael Ines Siobhan Declan""".split()
LAST_NAMES = """Smith Johnson Williams Brown Jones Garcia Miller Davis Rodriguez Martinez Hernandez Lopez Gonzalez Wilson Anderson
Thomas Taylor Moore Jackson Martin Lee Perez Thompson White Harris Sanchez Clark Ramirez Lewis Robinson Walker Young Allen King
Wright Scott Torres Nguyen Hill Flores Green Adams Nelson Baker Hall Rivera Campbell Mitchell Carter Roberts Gomez Phillips Evans
Turner Diaz Parker Cruz Edwards Collins Reyes Stewart Morris Morales Murphy Cook Rogers Gutierrez Ortiz Morgan Cooper Peterson
Bailey Reed Kelly Howard Ramos Kim Cox Ward Richardson Watson Brooks Chavez Wood James Bennett Gray Mendoza Ruiz Hughes Price
Alvarez Castillo Sanders Patel Myers Long Ross Foster Jimenez Powell Jenkins Perry Russell Sullivan Bell Coleman Butler Henderson
Barnes Gonzales Fisher Vasquez Simmons Romero Jordan Patterson Alexander Hamilton Graham Reynolds Griffin Wallace Moreno West Cole
Hayes Bryant Herrera Gibson Ellis Tran Medina Aguilar Stevens Murray Ford Castro Marshall Owens Harrison Fernandez McDonald Woods
Washington Kennedy Wells Vargas Henry Chen Freeman Webb Tucker Guzman Burns Crawford Olson Simpson Porter Hunter Gordon Mendez Silva
Shaw Snyder Mason Dixon Munoz Hunt Hicks Holmes Palmer Wagner Black Robertson Boyd Rose Stone Salazar Fox Warren Mills Meyer Rice
Schmidt Garza Daniels Ferguson Nichols Stephens Soto Weaver Ryan Gardner Payne Grant Dunn Kelley Spencer Hawkins Arnold Pierce
Hansen Peters Santos Hart Bradley Knight Elliott Cunningham Duncan Armstrong Hudson Carroll Lane Riley Andrews Ray Berry Perkins
Hoffman Johnston Matthews Pena Richards Contreras Willis Carpenter Lawrence Sandoval OBrien Doherty Callahan Fitzgerald Walsh
Nakamura Tanaka Singh Shah Kapoor Haddad Khalil Okafor Mensah Pham Vo Le Silva Costa Oliveira Pereira Lima""".split()

"""The clinical vocabulary of the population: conditions, their codes and how they group. All codes without dots.

Inpatient conditions are keyed to the MS-DRG families of the profile's Medicare discharges by DRG, so each hospital's
inpatient mix follows its own public Medicare mix. Each condition lists principal diagnoses (weights), procedures for
surgical families, and the secondary diagnoses that set the severity level. The codes are checked against the code set
releases (ccc.refdata via ref_code) for every date in the window and grouped with CMS's grouper (ccc.drg.group_py) by the
build; tests/test_population.py checks both. Weights within a list are relative (Simulated).

A code that changes with the release carries a replacement in VERSIONED: on and after the date the release takes effect
the supported code is the new one, and coding the old one makes an invalid_for_date finding.
"""
from __future__ import annotations

# Codes deleted or expanded in the FY2027 ICD-10-CM release (ref_code_change, icd10cm-fy2027) that the population
# uses, with the code that replaces them for discharges from 1 October 2026.
FY2027_START = "2026-10-01"
VERSIONED = {
    "I420": "I4200",    # dilated cardiomyopathy, expanded to I42.00-I42.09
    "I428": "I4289",    # other cardiomyopathies, expanded to I42.81-I42.89
    "I498": "I4989",    # other specified arrhythmias, expanded to I49.81-I49.89
    "D691": "D6919",    # qualitative platelet defects, expanded to D69.11-D69.19
}

# --- secondary diagnosis pools ----------------------------------------------------------------------------------------
# Chronic conditions most inpatients carry; none is a CC or MCC in v43 or v44 (the build checks and drops any that is).
NONCC = [
    ("I10", 30), ("E785", 25), ("E119", 18), ("Z87891", 15), ("K219", 12), ("F329", 10), ("E039", 10), ("Z7901", 8),
    ("Z794", 8), ("G4733", 6), ("E669", 10), ("F419", 8), ("Z8673", 4), ("I252", 5), ("Z955", 5), ("M1990", 6),
    ("D649", 8), ("G629", 3), ("E559", 4), ("Z9181", 5), ("Z66", 3), ("I4891", 7), ("N1830", 5), ("E1122", 6),
    ("J449", 8), ("F1020", 3), ("D6959", 2), ("M810", 4), ("G8929", 3), ("Z7982", 5), ("E876", 6), ("R2681", 2),
]
# CCs as secondary diagnoses (v43 and v44); the build drops any a principal diagnosis excludes.
CC = [
    ("N184", 6), ("I5022", 8), ("I5032", 8), ("I4819", 6), ("I4820", 4), ("E871", 8), ("D62", 4), ("N179", 10),
    ("E440", 3), ("F05", 4), ("J9611", 4), ("N390", 6), ("I69351", 2), ("N185", 2), ("E1152", 1), ("Z6841", 2), ("I420", 3),
]
# MCCs as secondary diagnoses.
MCC = [
    ("J9601", 12), ("G9341", 10), ("N170", 3), ("R6520", 5), ("I5023", 8), ("I5033", 8), ("I214", 4), ("I2699", 3),
    ("E43", 5), ("J690", 4), ("L89154", 2), ("N186", 3), ("R570", 1), ("J9602", 3), ("D65", 1), ("K7200", 1),
]

# Conditions a payer's clinical validation reviews target, weighted by the share of CDI programs that rank each in
# their top five denied diagnoses (ACDIS 2026 CDI Week Industry Survey: sepsis 89%, respiratory failure 80%,
# encephalopathy 57%, malnutrition 52%); kidney injury, cardiomyopathy and blood loss anemia are the CMS RAC
# proposal of 3 December 2026 and the vendor review topics, weighted lower (assumption).
CV_TARGETS = {
    "sepsis": {"codes": ["A419", "A4151", "A4101", "A4102", "A4189", "A4159", "A4152", "A403", "A4181", "R6520"],
               "weight": 0.89, "label": "Sepsis"},
    "respiratory_failure": {"codes": ["J9601", "J9602", "J9621", "J9622"], "weight": 0.80,
                            "label": "Acute respiratory failure"},
    "encephalopathy": {"codes": ["G9341", "G9340", "G9349"], "weight": 0.57, "label": "Encephalopathy"},
    "malnutrition": {"codes": ["E43", "E440", "E441"], "weight": 0.52, "label": "Malnutrition"},
    "kidney_injury": {"codes": ["N179", "N170", "N178"], "weight": 0.40, "label": "Acute kidney injury"},
    "cardiomyopathy": {"codes": ["I420", "I4200", "I4209", "I428", "I4289", "I429"], "weight": 0.20,
                       "label": "Cardiomyopathy"},
    "blood_loss_anemia": {"codes": ["D62"], "weight": 0.20, "label": "Acute blood loss anemia"},
}

# Secondary diagnoses whose present-on-admission flag moves a quality measure (CMS HAC categories, AHRQ PSIs, the
# PC-07 not-POA rule and Elixhauser's POA-dependent measures). Goldman et al. 2011's over- and under-reporting rates
# apply to these.
POA_SENSITIVE = {
    "L89152", "L89153", "L89154", "N179", "N170", "J9601", "J9602", "I2699", "I82401", "T83511A", "T80211A", "J95811",
    "E871", "D62", "F05", "G9341", "R6520", "A419", "J690", "E1010", "O721", "S72001A", "S0990XA", "I214",
}

# Specific codes and the unspecified code a coder picks when the documentation is read too broadly (too_vague).
VAGUE = {
    "I5023": "I509", "I5033": "I509", "I5043": "I509", "I5021": "I509", "I5031": "I509", "I5022": "I509",
    "I5032": "I509", "J1569": "J189", "J151": "J189", "J690": "J189", "J9601": "R0902", "N170": "N179",
    "E43": "E46", "E440": "E46", "G9341": "R4182", "I63512": "I639", "I63511": "I639", "D62": "D649",
}

# --- inpatient conditions (non-obstetric) -----------------------------------------------------------------------------
# key, label, service line, template, kind (med or surg), the DRG families (current and earlier numbers) they stand
# for, principal diagnoses, procedure sets (surgical), extra secondary diagnoses, length of stay (median days, spread)
# and age (mean, sd).
def C(key, label, line, template, kind, drgs, pdx, px=None, extra=None, los=(4.0, 0.5), age=(70, 13), mcc=None,
      cc=None, female=0.5):
    return {"key": key, "label": label, "service_line": line, "template": template, "kind": kind,
            "drgs": [f"{int(d):03d}" for d in drgs], "pdx": pdx, "px": px or [], "extra": extra or [], "los": los,
            "age": age, "mcc": mcc or [], "cc": cc or [], "female": female}


HM, CCM, CARD, SURG, ORTHO = "Hospital Medicine", "Critical Care", "Cardiology", "General Surgery", "Orthopaedics"
NEPH = "Nephrology"

INPATIENT = [
    C("sepsis", "Sepsis", HM, "sepsis", "med", [870, 871, 872],
      [("A419", 55), ("A4151", 14), ("A4101", 6), ("A4102", 3), ("A4189", 6), ("A4159", 4), ("A4152", 3), ("A403", 3),
       ("A4181", 3)],
      extra=[("J189", 30), ("N390", 30), ("N10", 6), ("L03115", 4), ("L03116", 4)],
      mcc=[("R6520", 30), ("N170", 4), ("G9341", 12), ("J9601", 12), ("R6521", 6)], cc=[("N179", 20), ("E871", 6)],
      los=(5.0, 0.55), age=(71, 14)),
    C("heart_failure", "Heart failure", CARD, "heart_failure", "med", [291, 292, 293],
      [("I110", 30), ("I130", 15), ("I5023", 12), ("I5033", 12), ("I5043", 6), ("I5021", 4), ("I5031", 4),
       ("I509", 8)],
      extra=[("I420", 15), ("I428", 5), ("I4891", 10)], mcc=[("I5023", 20), ("I5033", 20), ("I5043", 6), ("J9601", 8)],
      cc=[("I5022", 10), ("I5032", 10), ("N179", 10), ("E871", 4)], los=(4.2, 0.5), age=(74, 12)),
    C("pneumonia", "Pneumonia", HM, "respiratory", "med", [193, 194, 195],
      [("J189", 75), ("J181", 8), ("J13", 5), ("J180", 7), ("J14", 5)], los=(3.8, 0.5), age=(72, 14)),
    C("resp_infection", "Respiratory infection", HM, "respiratory", "med", [177, 178, 179],
      [("J690", 40), ("J1569", 15), ("J151", 10), ("J15212", 5), ("J150", 5), ("J15211", 5), ("U071", 10), ("J851", 3)],
      extra=[("J1282", 0)], los=(5.0, 0.55), age=(73, 13)),
    C("resp_failure", "Respiratory failure", CCM, "respiratory", "med", [189, 207, 208],
      [("J9601", 60), ("J9621", 20), ("J9602", 10), ("J9622", 5), ("J810", 5)],
      extra=[("J441", 25), ("J189", 25), ("I5033", 10)], los=(4.5, 0.55), age=(70, 13)),
    C("copd", "COPD", HM, "respiratory", "med", [190, 191, 192], [("J441", 65), ("J440", 30), ("J449", 5)],
      extra=[("J189", 15)], los=(3.6, 0.5), age=(69, 11)),
    C("asthma", "Asthma or bronchitis", HM, "respiratory", "med", [202, 203],
      [("J45901", 50), ("J4541", 15), ("J4551", 15), ("J209", 20)], los=(2.8, 0.45), age=(48, 18)),
    C("pe", "Pulmonary embolism", HM, "respiratory", "med", [175, 176],
      [("I2699", 70), ("I2609", 10), ("I2694", 10), ("I2692", 10)], los=(3.5, 0.5), age=(64, 15)),
    C("effusion", "Pleural effusion", HM, "respiratory", "med", [186, 187, 188], [("J90", 100)], los=(4.0, 0.5)),
    C("lung_cancer", "Lung cancer", HM, "generic", "med", [180, 181, 182],
      [("C3490", 50), ("C3411", 30), ("C3412", 20)], los=(5.0, 0.55), age=(69, 10)),
    C("ild", "Interstitial lung disease", HM, "respiratory", "med", [196, 197, 198], [("J8410", 50), ("J84112", 50)],
      los=(5.0, 0.5), age=(71, 10)),
    C("uti", "Kidney or urinary infection", HM, "generic", "med", [689, 690], [("N390", 70), ("N10", 20), ("N3000", 10)],
      extra=[("B9620", 40)], los=(3.4, 0.5), age=(73, 15), female=0.65),
    C("renal_failure", "Kidney failure", NEPH, "generic", "med", [682, 683, 684],
      [("N179", 80), ("N170", 10), ("N178", 5), ("N19", 5)], los=(4.2, 0.55), age=(72, 13)),
    C("other_kidney", "Other kidney and urinary", NEPH, "generic", "med", [698, 699, 700],
      [("N289", 40), ("N2889", 30), ("N281", 30)], los=(3.6, 0.5), age=(73, 13)),
    C("gi_bleed", "Gastrointestinal bleeding", HM, "generic", "med", [377, 378, 379],
      [("K922", 40), ("K921", 20), ("K920", 10), ("K254", 10), ("K5731", 15), ("K625", 5)],
      cc=[("D62", 40)], los=(3.6, 0.5), age=(70, 14)),
    C("gastroenteritis", "Gastroenteritis and digestive disorders", HM, "generic", "med", [391, 392],
      [("K529", 45), ("A084", 25), ("K2100", 15), ("R112", 15)], los=(2.9, 0.5), age=(60, 19)),
    C("gi_obstruction", "Bowel obstruction", SURG, "generic", "med", [388, 389, 390],
      [("K56609", 50), ("K5651", 25), ("K5650", 15), ("K56600", 10)], los=(4.0, 0.55), age=(66, 15)),
    C("other_digestive", "Other digestive", HM, "generic", "med", [393, 394, 395],
      [("K6389", 30), ("K9289", 20), ("K660", 20), ("K635", 30)], los=(3.2, 0.5), age=(62, 18)),
    C("major_gi", "Major GI disorder or peritoneal infection", HM, "generic", "med", [371, 372, 373],
      [("A0472", 50), ("K650", 20), ("K651", 15), ("K6819", 15)], los=(4.5, 0.55), age=(66, 16)),
    C("cirrhosis", "Cirrhosis", HM, "generic", "med", [432, 433, 434], [("K7031", 40), ("K7469", 30), ("K7460", 30)],
      los=(4.5, 0.55), age=(60, 11)),
    C("pancreatitis", "Pancreatitis", HM, "generic", "med", [438, 439, 440], [("K8590", 50), ("K8520", 30), ("K8510", 20)],
      los=(4.0, 0.5), age=(54, 16)),
    C("liver", "Liver disorder", HM, "generic", "med", [441, 442, 443], [("K7290", 40), ("K759", 30), ("K7689", 30)],
      los=(4.2, 0.5), age=(60, 14)),
    C("biliary", "Biliary disorder", HM, "generic", "med", [444, 445, 446], [("K8000", 40), ("K8050", 30), ("K8309", 30)],
      los=(3.6, 0.5), age=(63, 17)),
    C("lap_chole", "Laparoscopic cholecystectomy", SURG, "surgery", "surg", [417, 418, 419],
      [("K8000", 60), ("K8012", 40)], px=[(["0FT44ZZ"], 100)], los=(2.6, 0.45), age=(55, 18), female=0.6),
    C("stroke", "Stroke", HM, "generic", "med", [61, 62, 63, 64, 65, 66],
      [("I639", 40), ("I63512", 20), ("I63511", 20), ("I619", 10), ("I6340", 10)],
      extra=[("R1310", 10)], mcc=[("G936", 10), ("J690", 10)], cc=[("G8191", 10), ("R4701", 10)],
      los=(4.0, 0.55), age=(71, 13)),
    C("tia", "Transient ischemic attack", HM, "generic", "med", [69], [("G459", 85), ("G458", 15)], los=(2.0, 0.4)),
    C("seizure", "Seizure", HM, "generic", "med", [100, 101], [("G40909", 40), ("R569", 50), ("G40901", 10)],
      los=(2.8, 0.5), age=(55, 20)),
    C("degenerative", "Degenerative nervous system disorder", HM, "generic", "med", [56, 57],
      [("G309", 50), ("G20A1", 30), ("G1221", 20)], los=(4.6, 0.5), age=(79, 9)),
    C("other_cerebro", "Encephalopathy and other cerebrovascular", HM, "generic", "med", [70, 71, 72],
      [("G9341", 50), ("I672", 20), ("G9349", 15), ("G9389", 15)], los=(4.0, 0.5), age=(74, 12)),
    C("nervous_other", "Other nervous system disorder", HM, "generic", "med", [91, 92, 93],
      [("G7281", 40), ("G930", 30), ("G729", 30)], los=(4.0, 0.5), age=(68, 15)),
    C("tbi", "Traumatic brain injury", CCM, "generic", "med", [82, 83, 84, 85, 86, 87, 88, 89, 90],
      [("S065X0A", 40), ("S066X0A", 30), ("S062X0A", 10), ("S069X0A", 20)], extra=[("W19XXXA", 60)],
      los=(3.6, 0.55), age=(70, 18)),
    C("arrhythmia", "Arrhythmia", CARD, "generic", "med", [308, 309, 310],
      [("I4891", 40), ("I480", 25), ("I4892", 10), ("I4710", 10), ("I495", 5), ("I498", 10)], los=(2.8, 0.5),
      age=(72, 12)),
    C("ami", "Heart attack", CARD, "generic", "med", [280, 281, 282, 283, 284, 285],
      [("I214", 70), ("I2119", 10), ("I2109", 10), ("I21A1", 10)], los=(3.4, 0.5), age=(71, 12), female=0.4),
    C("pci", "Coronary stent", CARD, "surgery", "surg", [246, 247, 248, 249, 250, 251, 321, 322],
      [("I214", 40), ("I2510", 30), ("I25110", 30)], px=[(["027034Z"], 70), (["02703DZ"], 10), (["027134Z"], 20)],
      los=(2.4, 0.5), age=(67, 11), female=0.35),
    C("intracardiac", "Ablation or atrial appendage closure", CARD, "surgery", "surg", [273, 274],
      [("I480", 50), ("I4819", 30), ("I4891", 20)], px=[(["02L73DK"], 50), (["02583ZZ"], 50)], los=(1.4, 0.4),
      age=(72, 9)),
    C("tavr", "Transcatheter aortic valve replacement", CARD, "surgery", "surg", [266, 267],
      [("I350", 90), ("I352", 10)], px=[(["02RF38H"], 100)], los=(1.8, 0.5), age=(79, 7)),
    C("pacemaker", "Pacemaker", CARD, "surgery", "surg", [242, 243, 244],
      [("I442", 40), ("I495", 40), ("I441", 20)], px=[(["0JH606Z", "02H63JZ", "02HK3JZ"], 100)], los=(2.2, 0.5),
      age=(78, 9)),
    C("cabg", "Coronary bypass", CARD, "surgery", "surg", [231, 232, 233, 234, 235, 236],
      [("I2510", 50), ("I25110", 30), ("I214", 20)],
      px=[(["021209W", "02100Z9", "06BQ4ZZ", "5A1221Z"], 70), (["021209W", "02100Z9", "06BQ4ZZ", "5A1221Z", "4A023N7"], 30)],
      los=(6.0, 0.4), age=(66, 9), female=0.25),
    C("vascular", "Peripheral vascular procedure", CARD, "surgery", "surg", [252, 253, 254],
      [("I70213", 60), ("I70222", 40)], px=[(["047K3ZZ"], 50), (["047L3ZZ"], 50)], los=(2.6, 0.55), age=(70, 10)),
    C("bowel_resection", "Bowel resection", SURG, "surgery", "surg", [329, 330, 331],
      [("C189", 30), ("K5720", 30), ("K56609", 20), ("C182", 20)], px=[(["0DTN0ZZ"], 40), (["0DTN4ZZ"], 30),
                                                                       (["0DTF4ZZ"], 30)],
      los=(5.5, 0.45), age=(65, 13)),
    C("infection_or", "Infection with an operation", SURG, "sepsis", "surg", [853, 854, 855],
      [("A419", 60), ("A4101", 20), ("A4151", 20)], px=[(["0JBN0ZZ"], 50), (["0JBP0ZZ"], 50)],
      extra=[("L03115", 30), ("L03116", 30)], los=(7.5, 0.45), age=(64, 14)),
    C("hip_fracture_fix", "Hip fracture repair", ORTHO, "surgery", "surg", [480, 481, 482],
      [("S72141A", 50), ("S72142A", 50)], px=[(["0QS634Z"], 100)], extra=[("W19XXXA", 80)], los=(4.5, 0.4),
      age=(82, 8), female=0.7),
    C("hip_fracture_arthroplasty", "Hip replacement for fracture", ORTHO, "surgery", "surg", [521, 522],
      [("S72001A", 50), ("S72002A", 50)], px=[(["0SRR0J9"], 100)], extra=[("W19XXXA", 80)], los=(4.6, 0.4),
      age=(82, 8), female=0.7),
    C("joint_replacement", "Hip or knee replacement", ORTHO, "surgery", "surg", [461, 462, 469, 470],
      [("M1711", 30), ("M1712", 30), ("M1611", 20), ("M1612", 20)], px=[(["0SRC0J9"], 30), (["0SRD0J9"], 30),
                                                                         (["0SR9049"], 20), (["0SRB049"], 20)],
      los=(1.8, 0.45), age=(68, 9), female=0.6),
    C("spinal_fusion", "Spinal fusion", ORTHO, "surgery", "surg", [402, 426, 427, 428, 429, 430, 447, 448, 450, 451,
                                                                       453, 454, 455, 456, 457, 458, 459, 460, 471,
                                                                       472, 473],
      [("M4316", 50), ("M48062", 50)], px=[(["0SG00AJ"], 100)], los=(3.0, 0.45), age=(63, 11)),
    C("craniotomy", "Craniotomy", SURG, "surgery", "surg", [23, 24, 25, 26, 27],
      [("C719", 40), ("S065X0A", 30), ("I609", 30)], px=[(["00B00ZZ"], 40), (["00C40ZZ"], 30), (["03VG3DZ"], 30)],
      los=(5.5, 0.5), age=(62, 15)),
    C("lung_resection", "Lung resection", SURG, "surgery", "surg", [163, 164, 165],
      [("C3411", 60), ("C3431", 40)], px=[(["0BTC4ZZ"], 60), (["0BTF4ZZ"], 40)], los=(4.0, 0.45), age=(68, 9)),
    C("hypertension", "Hypertension", CARD, "generic", "med", [304, 305], [("I160", 40), ("I161", 40), ("I10", 20)],
      los=(2.4, 0.45), age=(64, 15)),
    C("syncope", "Syncope", HM, "generic", "med", [312], [("R55", 100)], los=(2.2, 0.45), age=(72, 14)),
    C("chest_pain", "Chest pain", CARD, "generic", "med", [313], [("R0789", 60), ("R079", 40)], los=(1.8, 0.4),
      age=(60, 14)),
    C("other_circulatory", "Other circulatory", CARD, "generic", "med", [314, 315, 316],
      [("I959", 50), ("T827XXA", 25), ("I309", 25)], los=(3.6, 0.5)),
    C("peripheral_vascular", "Peripheral vascular disorder", CARD, "generic", "med", [299, 300, 301],
      [("I82401", 40), ("I739", 30), ("I70213", 30)], los=(3.2, 0.5)),
    C("cath", "Cardiac catheterization", CARD, "generic", "med", [286, 287],
      [("I2510", 40), ("I209", 30), ("I5033", 30)], px=[(["4A023N7"], 100)], los=(2.4, 0.45), age=(67, 11)),
    C("metabolic", "Fluid, electrolyte or nutrition disorder", HM, "generic", "med", [640, 641],
      [("E871", 30), ("E860", 30), ("E876", 15), ("E875", 15), ("E8720", 10)], los=(3.0, 0.5), age=(74, 14)),
    C("diabetes", "Diabetes", HM, "generic", "med", [637, 638, 639],
      [("E1165", 30), ("E1010", 25), ("E1110", 15), ("E11649", 15), ("E1100", 15)], los=(2.8, 0.5), age=(55, 18)),
    C("endocrine", "Endocrine disorder", HM, "generic", "med", [643, 644, 645], [("E0590", 40), ("E2740", 30), ("E222", 30)],
      los=(3.2, 0.5), age=(62, 17)),
    C("cellulitis", "Cellulitis", HM, "generic", "med", [602, 603],
      [("L03115", 35), ("L03116", 35), ("L03113", 10), ("L0390", 10), ("L02415", 10)], los=(3.4, 0.5), age=(60, 17)),
    C("back", "Back problems", ORTHO, "generic", "med", [551, 552], [("M5416", 35), ("M48062", 35), ("M5450", 30)], los=(3.0, 0.5), age=(70, 13)),
    C("pelvic_fracture", "Hip and pelvis fracture", ORTHO, "generic", "med", [535, 536],
      [("S32509A", 50), ("S32810A", 50)], extra=[("W19XXXA", 80)], los=(4.0, 0.5), age=(80, 10), female=0.7),
    C("fracture_other", "Other fracture or sprain", ORTHO, "generic", "med", [562, 563],
      [("S42201A", 40), ("S42202A", 40), ("S52501A", 20)], extra=[("W19XXXA", 80)], los=(3.0, 0.5), age=(75, 13)),
    C("anemia", "Red blood cell disorder", HM, "generic", "med", [811, 812],
      [("D649", 35), ("D62", 20), ("D500", 25), ("D5700", 10), ("D509", 10)], los=(2.8, 0.5), age=(66, 18)),
    C("coagulation", "Coagulation disorder", HM, "generic", "med", [813], [("D689", 25), ("D696", 35), ("D6959", 25), ("D691", 15)],
      los=(3.0, 0.5)),
    C("psychoses", "Psychoses", HM, "generic", "med", [885], [("F319", 20), ("F209", 25), ("F332", 25), ("F259", 15),
                                                               ("F29", 15)], los=(7.0, 0.55), age=(42, 15)),
    C("organic", "Delirium and dementia", HM, "generic", "med", [884], [("F0390", 50), ("F0280", 25), ("F01A0", 25)],
      los=(5.0, 0.5), age=(81, 8)),
    C("substance", "Alcohol or drug dependence", HM, "generic", "med", [894, 895, 896, 897],
      [("F10239", 30), ("F10230", 30), ("F1123", 20), ("F10129", 20)], los=(3.6, 0.5), age=(48, 13), female=0.35),
    C("poisoning", "Poisoning", HM, "generic", "med", [917, 918],
      [("T391X1A", 25), ("T424X2A", 25), ("T40411A", 25), ("T510X1A", 25)], los=(2.4, 0.5), age=(42, 17)),
    C("complication", "Complication of care", SURG, "generic", "med", [919, 920, 921],
      [("T8189XA", 40), ("T8130XA", 30), ("T8183XA", 30)], los=(4.0, 0.5), age=(63, 15)),
    C("symptoms", "Signs and symptoms", HM, "generic", "med", [947, 948],
      [("R531", 30), ("R4182", 30), ("R5381", 20), ("R5383", 20)], los=(3.0, 0.5), age=(78, 12)),
    C("dysequilibrium", "Dizziness", HM, "generic", "med", [149], [("R42", 50), ("H8110", 30), ("H8113", 20)],
      los=(2.2, 0.4), age=(70, 14)),
    C("chemotherapy", "Chemotherapy", HM, "generic", "med", [846, 847, 848], [("Z5111", 100)],
      extra=[("C3490", 50), ("C189", 30), ("C50911", 20)], los=(3.6, 0.5), age=(62, 12)),
    C("lymphoma", "Lymphoma", HM, "generic", "med", [840, 841, 842], [("C8338", 50), ("C8590", 50)], los=(5.0, 0.55),
      age=(66, 13)),
    C("gi_cancer", "Digestive cancer", HM, "generic", "med", [374, 375, 376], [("C189", 50), ("C169", 25), ("C20", 25)],
      los=(5.0, 0.55), age=(68, 12)),
    C("hpb_cancer", "Liver or pancreas cancer", HM, "generic", "med", [435, 436, 437],
      [("C259", 50), ("C220", 25), ("C787", 25)], los=(5.0, 0.55), age=(68, 11)),
    C("brain_tumor", "Nervous system cancer", HM, "generic", "med", [54, 55], [("C7931", 60), ("C719", 40)],
      los=(4.5, 0.55), age=(64, 13)),
    C("bone_disease", "Bone and joint disease", ORTHO, "generic", "med", [553, 554], [("M109", 50), ("M1990", 50)],
      los=(3.2, 0.5), age=(70, 13)),
    C("rhabdo", "Muscle disorder", HM, "generic", "med", [557, 558], [("M6282", 100)], los=(3.0, 0.5),
      age=(60, 19)),
    C("skin_trauma", "Skin injury", HM, "generic", "med", [604, 605], [("S0181XA", 50), ("S51812A", 50)],
      extra=[("W19XXXA", 60)], los=(2.6, 0.5), age=(74, 15)),
    C("chest_trauma", "Rib fractures", CCM, "generic", "med", [183, 184, 185], [("S2241XA", 50), ("S2242XA", 50)],
      extra=[("W19XXXA", 70)], los=(3.6, 0.5), age=(72, 15)),
]

# --- births: mothers and newborns --------------------------------------------------------------------------------------
# Delivery admissions (setting obstetric_inpatient). Each delivery: a principal diagnosis by method, Z37.0 and a
# gestational age code, the delivery procedure and, for some, a complication.
GA_CODES = [("Z3A37", 12), ("Z3A38", 22), ("Z3A39", 38), ("Z3A40", 20), ("Z3A41", 8)]
VAGINAL_PDX = [("O80", 55), ("O4202", 6), ("O701", 14), ("O99824", 8), ("O24420", 6),
               ("O134", 6), ("O1404", 5)]
CESAREAN_PDX = [("O34211", 40), ("O321XX0", 12), ("O621", 14), ("O76", 10), ("O1414", 6), ("O1404", 6),
                ("O24420", 6), ("O99214", 6)]
DELIVERY_PX = {"vaginal": "10E0XZZ", "cesarean": "10D00Z1"}
STERILIZATION_PX = "0UT70ZZ"       # resection of bilateral fallopian tubes, open (with a cesarean)
LACERATION_REPAIR_PX = "0KQM0ZZ"   # repair of perineum muscle, open (second degree laceration)
TRANSFUSION_PX = "30233N1"         # transfusion of nonautologous red blood cells into peripheral vein
PPH = "O721"                       # other immediate postpartum hemorrhage (a CC in v44)
PREECLAMPSIA_DELIVERY = "O1414"    # severe pre-eclampsia complicating childbirth
PREECLAMPSIA_ANTEPARTUM = "O1413"  # severe pre-eclampsia, third trimester (antepartum, an MCC): wrong on a delivery

# Newborns (setting newborn): Z38.00 vaginal, Z38.01 cesarean, plus the newborn's conditions.
NEWBORN_BASE = {"vaginal": "Z3800", "cesarean": "Z3801"}
NEWBORN_EXTRA = [(None, 78), ("P599", 9), ("P0737", 4), ("P221", 3), ("P0738", 3), ("P704", 2), ("P369", 1)]

# --- emergency, observation, outpatient surgery, clinic ------------------------------------------------------------------
ED_DX = [
    ("R079", 9), ("R1084", 7), ("R109", 5), ("S93401A", 4), ("J069", 7), ("N390", 5), ("R519", 5), ("M5450", 5),
    ("S0181XA", 4), ("K529", 4), ("R55", 3), ("R0602", 4), ("J029", 3), ("R509", 3), ("T7840XA", 2), ("F10129", 2),
    ("R42", 3), ("S0990XA", 3), ("J45901", 2), ("R112", 3), ("K5900", 2), ("L03115", 2), ("N200", 2), ("R0789", 4),
    ("J189", 3), ("H1033", 1), ("S6991XA", 2),
]
ED_SECONDARY = [(None, 45), ("I10", 18), ("E119", 8), ("Z87891", 8), ("F17210", 8), ("J449", 3), ("E785", 6), ("F419", 4)]
# Uncertain diagnoses ("suspected", "possible", "rule out") and the symptom codes the outpatient rules require.
UNCERTAIN = {"J189": ["R0602", "R509", "R051"], "N390": ["R300", "R3915"], "K3580": ["R1031"], "S82201A": ["M79661"],
             "I214": ["R079"], "G459": ["R4781"], "A419": ["R509", "R6510"]}
OBS_DX = [("R079", 20), ("R0789", 10), ("R55", 12), ("G459", 8), ("L03115", 5), ("L03116", 5), ("E860", 8),
          ("R1084", 8), ("J441", 5), ("N390", 5), ("R42", 6), ("I4891", 4), ("J189", 4)]
OP_SURGERY = [
    # key, weight, dx choices, professional codes (curated CPT and HCPCS only), anesthesia code
    {"key": "knee_arthroscopy", "weight": 30, "label": "Knee arthroscopy", "service_line": ORTHO,
     "dx": [("M23221", 25), ("M23222", 25), ("S83241A", 20), ("S83242A", 20), ("M94261", 10)],
     "codes": [(["29881"], 62), (["29880"], 13), (["29881", "29877"], 25)], "anesthesia": "01400"},
    {"key": "colonoscopy", "weight": 30, "label": "Screening colonoscopy", "service_line": SURG,
     "dx": [("Z1211", 75), ("Z860101", 15), ("Z800", 10)], "codes": [(["G0121"], 75), (["G0105"], 25)],
     "anesthesia": None},
    {"key": "diagnostic_colonoscopy", "weight": 10, "label": "Diagnostic colonoscopy", "service_line": SURG,
     "dx": [("K635", 40), ("K921", 20), ("D125", 20), ("K5730", 20)], "codes": [(["45378"], 55), (["45380"], 45)],
     "anesthesia": None},
    {"key": "cataract", "weight": 12, "label": "Cataract surgery", "service_line": SURG,
     "dx": [("H2511", 50), ("H2512", 50)], "codes": [(["66984"], 100)], "anesthesia": None},
    {"key": "inguinal_hernia", "weight": 7, "label": "Inguinal hernia repair", "service_line": SURG,
     "dx": [("K4090", 100)], "codes": [(["49505"], 100)], "anesthesia": None},
    {"key": "lap_chole", "weight": 6, "label": "Laparoscopic cholecystectomy", "service_line": SURG,
     "dx": [("K8020", 100)], "codes": [(["47562"], 100)], "anesthesia": None},
    {"key": "egd", "weight": 5, "label": "Upper endoscopy with biopsy", "service_line": SURG,
     "dx": [("K219", 45), ("K2970", 30), ("R1310", 25)], "codes": [(["43239"], 100)], "anesthesia": None},
]
CLINIC_DX = [
    ("I10", 24), ("E119", 14), ("E785", 12), ("J069", 6), ("M5450", 5), ("E1122", 5), ("N1831", 3),
    ("N1832", 2), ("J449", 4), ("I5022", 2), ("F329", 5), ("E039", 4), ("E669", 4), ("K219", 4), ("G4733", 2),
    ("M1990", 3), ("I4891", 3), ("E6601", 2), ("F331", 2),
]
# Clinic conditions that map to a CMS-HCC V28 payment HCC (ccc.refdata.hcc_for confirms the mapping by date).
HCC_CHRONIC = ["E1122", "N1832", "N184", "I5022", "J449", "E6601", "F331", "I4891"]
# Codes that OIG audits treat as high risk when they appear on outpatient claims (acute stroke, acute heart attack,
# embolism, cancers and major depression without support), with the code the record usually supports instead.
HCC_HIGH_RISK = {"I639": "Z8673", "I214": "I252", "I2699": "Z86711", "C3490": "Z85118", "C50911": "Z853", "F322": "F329"}

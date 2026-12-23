"""Synthetic providers for a profile's hospitals. Every name is made up (Simulated); no real people.

Deterministic: the same profile gives the same providers. Counts scale with each hospital's size and services.
"""

from __future__ import annotations

import hashlib
import random

FIRST = ["Aaron", "Adele", "Alma", "Amara", "Anika", "Ari", "Bea", "Bennett", "Bram", "Callie", "Cam", "Cleo",
         "Corin", "Dalia", "Dane", "Delphine", "Desmond", "Dina", "Edie", "Elio", "Elise", "Emeric", "Esme", "Ezra",
         "Fern", "Finley", "Galen", "Gemma", "Gideon", "Greer", "Hale", "Hana", "Ines", "Ingrid", "Ivo", "Jada",
         "Jonah", "Juno", "Kai", "Kiran", "Lark", "Laszlo", "Lena", "Linus", "Lior", "Mabel", "Malik", "Mara",
         "Marlow", "Mina", "Nadia", "Nico", "Noor", "Odette", "Omar", "Orla", "Pax", "Petra", "Quinn", "Rafe",
         "Rania", "Reed", "Rhea", "Rowan", "Sabine", "Saoirse", "Selim", "Sena", "Tamsin", "Teo", "Thea", "Tobin",
         "Uma", "Vera", "Viggo", "Wren", "Yara", "Yusuf", "Zadie", "Zev", "Ayla", "Bastian", "Coralie", "Dorian",
         "Elan", "Farah", "Hugo", "Isla", "Joaquin", "Kenji", "Leona", "Maren", "Nils", "Oriana", "Priya", "Rosalind",
         "Soren", "Talia", "Valen", "Wynn"]
LAST = ["Abernethy", "Achterberg", "Adeyemi", "Alcott", "Arkwright", "Ashdown", "Balasubramanian", "Barrowclough",
        "Beaumont", "Bellweather", "Birchall", "Blackwood", "Brightwater", "Calloway", "Castellanos", "Chadwick",
        "Corrigan", "Crestfield", "Dalrymple", "Darrow", "Delacroix", "Dunmore", "Eastbrook", "Ellingsworth",
        "Emberly", "Fairbanks", "Farrington", "Fenwick", "Galloway", "Garroway", "Glenhaven", "Greywood",
        "Hallworth", "Harrowgate", "Hawthorne-Lisle", "Holloway", "Ingersoll", "Iyengar", "Jaramillo", "Kestrel",
        "Kingsley", "Lachance", "Larkspur", "Lindqvist", "Lockridge", "Mabry", "Marchetti", "Merriweather",
        "Montclair", "Nakashima", "Northcott", "Oakhurst", "Okonkwo", "Ortolani", "Pemberton", "Penhaligon",
        "Quintero", "Radcliffe", "Ravensworth", "Redgrave", "Rosenthal-Ware", "Saltonstall", "Sandoval-Reyes",
        "Selwyn", "Silverthorne", "Stanhope", "Strathmore", "Sutherby", "Tallis", "Thistlewood", "Thornbury",
        "Underhill", "Vanterpool", "Vasquez-Lowe", "Wainwright", "Waverly", "Westerberg", "Whitlock", "Winslow-Hart",
        "Yarborough", "Ziegler-Moss", "Ashcombe", "Bramhall", "Coldwell", "Duquesne", "Everleigh", "Fairweather",
        "Gaskell", "Hightower", "Ivesdale", "Kenwood", "Larchmont", "Mossgrove", "Nettleton", "Oakridge", "Prentiss",
        "Rookwood", "Stillwater", "Tamborine", "Upshaw", "Vellacott", "Wickersham"]

# specialty: (role, credential pool, providers per 100 beds, minimum per hospital, needs L&D, needs NICU,
#             share in the medical group, needs an emergency department)
SPECIALTIES = {
    "Hospital medicine": ("hospitalist", ["MD", "DO"], 4.0, 2, False, False, 0.85, False),
    "Emergency medicine": ("emergency physician", ["MD", "DO"], 3.0, 2, False, False, 0.30, True),
    "Obstetrics and gynecology": ("obstetrician", ["MD", "DO"], 2.0, 2, True, False, 0.75, False),
    "Obstetric hospitalist": ("laborist", ["MD", "DO"], 1.0, 1, True, False, 0.80, False),
    "Nurse midwifery": ("certified nurse midwife", ["CNM"], 1.2, 1, True, False, 0.90, False),
    "Anesthesiology": ("anesthesiologist", ["MD", "DO"], 2.0, 1, False, False, 0.20, False),
    "General surgery": ("surgeon", ["MD", "DO"], 1.5, 1, False, False, 0.60, False),
    "Orthopaedic surgery": ("orthopedist", ["MD", "DO"], 1.5, 1, False, False, 0.55, False),
    "Family medicine": ("primary care physician", ["MD", "DO"], 2.0, 1, False, False, 0.90, False),
    "Internal medicine": ("primary care physician", ["MD", "DO"], 1.5, 1, False, False, 0.90, False),
    "Critical care medicine": ("intensivist", ["MD", "DO"], 1.0, 1, False, False, 0.80, False),
    "Neonatology": ("neonatologist", ["MD", "DO"], 1.0, 1, True, True, 0.85, False),
    "Cardiology": ("cardiologist", ["MD", "DO"], 1.0, 0, False, False, 0.80, False),
    "Nephrology": ("nephrologist", ["MD", "DO"], 0.6, 0, False, False, 0.50, False),
    "Pulmonology": ("pulmonologist", ["MD", "DO"], 0.6, 0, False, False, 0.70, False),
    "Infectious disease": ("infectious disease physician", ["MD", "DO"], 0.4, 0, False, False, 0.70, False),
}


def _rng(system_id: str, hospital_id: str) -> random.Random:
    seed = int(hashlib.sha256(f"{system_id}:{hospital_id}".encode()).hexdigest()[:12], 16)
    return random.Random(seed)


def generate(profile: dict) -> list[dict]:
    """Providers for every hospital in the profile: [{prov_id, name, specialty, hospital_id, group, credential, role}]."""
    system_id = profile.get("system_id", "system")
    used: set[str] = set()
    out: list[dict] = []
    n = 0
    for h in profile["hospitals"]:
        rng = _rng(system_id, h["hospital_id"])
        beds = h.get("beds") or 100
        services = h.get("services") or {}
        has_ld = bool(services.get("labor_delivery"))
        nicu = (services.get("nicu") or {}).get("value") if isinstance(services.get("nicu"), dict) else None
        emergency = services.get("emergency", True)
        for spec, (role, creds, per100, minimum, need_ld, need_nicu, mg_share, need_ed) in SPECIALTIES.items():
            if (need_ld and not has_ld) or (need_nicu and not nicu) or (need_ed and not emergency):
                continue
            if h.get("campus_of") and spec in ("Neonatology", "Critical care medicine"):
                continue
            count = max(minimum, round(per100 * min(beds, 900) / 100 * 0.6))
            for _ in range(count):
                for _attempt in range(200):
                    name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                    if name not in used:
                        break
                used.add(name)
                cred = rng.choice(creds)
                n += 1
                out.append({"prov_id": f"prov-{n:04d}", "name": f"{name}, {cred}", "specialty": spec,
                            "hospital_id": h["hospital_id"],
                            "group": "medical_group" if rng.random() < mg_share else "independent",
                            "credential": cred, "role": role})
    return out

/* Guide and glossary on the Overview (section #ov-plain), and definitions on hover for the abbreviations
   and terms in every tab's text. Exposes window.RCMGlossary = { terms, define(term), annotate(root) }: core.js calls
   annotate(view) after each tab render, and a mutation observer annotates rows that a tab redraws later (filters, the
   account drawer). The amounts in the worked example are illustrative; the payer figures are computed from RCM_DATA. */
(function () {
  "use strict";
  const R = () => window.RCM;
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const reEsc = (s) => String(s).replace(/[.*+?^${}()|[\]\\/-]/g, "\\$&");
  const slug = (s) => String(s).toLowerCase().replace(/&/g, "and").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  const pad = (n) => String(n).padStart(2, "0");
  const SVG_NS = "http://www.w3.org/2000/svg";

  // --- groups and places in the app --------------------------------------------------------------------------------------
  const CATS = [
    { id: "people", label: "People and teams" },
    { id: "access", label: "Patient access" },
    { id: "care", label: "Hospital care" },
    { id: "codes", label: "Codes, claims and billing" },
    { id: "denials", label: "Denials and appeals" },
    { id: "money", label: "Money and accounting" },
    { id: "payers", label: "Payers and plans" },
    { id: "measures", label: "Measures and benchmarks" },
    { id: "edi", label: "Electronic transactions" },
    { id: "rules", label: "Rules and regulations" },
    { id: "epic", label: "Epic systems and terms" },
    { id: "analytics", label: "Analytics and prediction" },
    { id: "fabric", label: "Microsoft Fabric and this app" },
  ];
  const CAT = Object.fromEntries(CATS.map((c) => [c.id, c]));

  // Anchors the links point to. Chapter ids are the ones each tab registers with RCM.chapter().
  const PLACES = {
    insights: ["#insights", "Insights", "measures and findings"],
    "ov-what": ["#ov-what", "Overview", "What revenue cycle management is"],
    "ov-predict": ["#ov-predict", "Overview", "Predicting instead of reporting"],
    "ov-data": ["#ov-data", "Overview", "Where the data comes from"],
    "ov-fabric": ["#ov-fabric", "Overview", "How it runs on Microsoft Fabric"],
    "ov-reports": ["#ov-reports", "Overview", "From reports to one platform"],
    stay: ["#ov-gl-stay", "Guide", "Follow one hospital stay"],
    payers: ["#ov-gl-payers", "Guide", "Who pays"],
    read: ["#ov-gl-read", "Guide", "How to read this app"],
    explore: ["#explore", "Explore", "pivot and drill to the account"],
    reports: ["#reports", "Reports", "paginated reports"],
    ask: ["#ask", "Ask Copilot", "questions to Copilot about the same data"],
  };
  // the sections of Insights and Operational Intelligence, numbered the way their rails show them
  if (window.RCM && window.RCM.sectionIds) window.RCM.sectionIds().forEach((id) => { const sec = window.RCM.section(id); PLACES[id] = [`#${id}`, sec.label, sec.name]; });

  /* --- glossary entries ----------------------------------------------------------------------------------------------
     t term, x what the letters stand for (or a short gloss), c group, d definition, at places in the app.
     Hover: k tokens matched case-sensitively as whole words (a token object can carry its own x and d, a regex in re with
     a key, or a not-followed-by string); p phrases matched without case. list: a code table shown under the entry. */
  const G = [
    // People and teams
    { t: "Patient access", x: "The front-end team", c: "people", at: ["ins-access", "ops-auth"],
      k: [{ k: "PA", x: "Patient access", d: "In work queue names, PA marks a patient access queue, such as eligibility exceptions or authorizations for scheduled services." }],
      d: "The staff who schedule visits, register patients, check insurance, obtain authorizations, give estimates and collect at check-in. Many preventable denials start with a gap in this work." },
    { t: "HIM", x: "Health information management", c: "people", at: ["ops-dnfb", "ops-queues", "ops-capacity"], k: ["HIM"],
      d: "The department that keeps the medical record complete and codes it. Its coders assign the diagnosis and procedure codes that set what an inpatient stay is paid, so a coding backlog holds bills back." },
    { t: "CDI", x: "Clinical documentation integrity", c: "people", at: ["ins-midcycle", "int-integrity", "ops-queues"], k: ["CDI"],
      d: "Nurses and doctors who review charts during the stay and send the treating doctor a query when a note is vague or a likely condition is missing, such as acute kidney injury suggested by lab results. Clear notes support the right codes and DRG and hold up when a payer reviews the claim." },
    { t: "PFS", x: "Patient financial services, also called the business office", c: "people", at: ["ops-patient", "ops-ar", "ops-denials"], k: ["PFS"],
      d: "The team that sends claims, follows up with payers, posts payments, works denials and answers patients' billing questions. The role switcher calls it the business office." },
    { t: "Utilization review", x: "UR", c: "people", at: ["ins-denials", "ops-denials"], k: ["UR"],
      d: "Nurses who check during the stay that an admission meets the payer's criteria for inpatient care. A physician advisor backs them up and speaks with the payer's doctors when a stay is challenged." },
    { t: "Managed care", x: "The payer contracting team", c: "people", at: ["ops-payer-issues", "int-underpay"],
      d: "The team that negotiates each payer's contract and checks that payers pay what it says. It takes payer-wide problems, such as a new denial pattern or an underpaid fee schedule, to the payer's provider representative." },
    { t: "Revenue integrity", c: "people", at: ["int-integrity", "ops-queues"],
      d: "The team that keeps the chargemaster and charge capture accurate, so each documented service becomes a correct charge. In this app it works the queue of services that were documented and never charged." },
    { t: "Provider enrollment", x: "Also called payer enrollment or credentialing", c: "people", at: ["ins-denials"],
      d: "Registering each doctor and clinic with each payer before they bill it. A claim for a doctor the payer has not enrolled is denied with reason code B7, however good the care was." },

    // Patient access
    { t: "Scheduling", c: "access", at: ["ops-auth", "step-01"],
      d: "Booking a visit, test or surgery. For planned care it starts the revenue cycle, because the date sets the deadline for checking coverage and getting approval." },
    { t: "Registration", x: "Pre-registration when it is done before the visit", c: "access", at: ["ins-access", "ops-queues"],
      d: "Recording who the patient is, which plan covers them and who is responsible for the bill when the account is opened. A wrong plan, an ended policy or a mistyped member ID turns into a denial weeks later, with reason code 27, 31 or 16." },
    { t: "MRN", x: "Medical record number", c: "access", at: ["ops-today"], k: ["MRN"],
      d: "The hospital's ID for a patient, shared by all of the patient's visits. Each visit or stay also gets its own account number for billing." },
    { t: "Eligibility verification", x: "Also called insurance verification", c: "access", at: ["ins-access", "ops-auth", "int-prevent"],
      d: "An electronic check that the patient's coverage is active on the date of service, under the right plan and member ID, with how much deductible is left. It runs as an X12 270 inquiry and 271 response and takes seconds." },
    { t: "Prior authorization", x: "Also called precertification or prior approval", c: "access", at: ["ops-auth", "ins-access", "ins-denials"], p: ["prior authorization", "prior authorizations"],
      d: "The payer's approval before a planned service such as surgery, advanced imaging or an infusion drug. Without it on file the claim is usually denied with reason code 197, and a request after the fact, a retro-authorization, is often refused." },
    { t: "Financial clearance", c: "access", at: ["ins-denials", "ops-auth"],
      d: "Confirming before a scheduled service that coverage is verified, any authorization is approved and the patient has an estimate and a way to pay their share. A cleared visit rarely ends in a denial or bad debt." },
    { t: "Estimate", x: "Patient cost estimate; a good faith estimate for uninsured patients", c: "access", at: ["ins-access", "ops-auth"],
      d: "What the patient is expected to owe for a planned service, worked out from the plan's benefits and the expected charges. The No Surprises Act requires a good faith estimate for patients who are uninsured or paying for themselves." },
    { t: "POS", x: "Point of service", c: "access", at: ["ins-access", "ins-benchmarks"], k: ["POS"],
      d: "Collecting the patient's share at or before the visit, such as copays at check-in, deposits before surgery and earlier balances. Money collected then costs little to collect, and the same balance billed weeks later is paid less often. Elsewhere POS also names a type of health plan." },

    // Hospital care
    { t: "Inpatient", x: "IP", c: "care", at: ["ins-midcycle", "int-warnings"], k: ["IP"],
      d: "A patient admitted to the hospital on a doctor's order, usually expected to stay at least two midnights. Inpatient stays are paid per stay by DRG, so the admission decision changes the payment." },
    { t: "Outpatient", x: "OP", c: "care", at: ["int-underpay", "ins-access"], k: ["OP"],
      d: "Hospital care without an inpatient admission, such as clinic visits, imaging, infusions, same-day surgery, emergency visits and observation stays. Outpatient services are paid per service or per group of related services." },
    { t: "ED", x: "Emergency department", c: "care", at: ["ins-access"], k: ["ED"],
      d: "The hospital's emergency room. Patients arrive without notice and often at night, so registration and insurance checks happen during or after care, and errors are more common." },
    { t: "Observation", x: "Outpatient status in a hospital bed", c: "care", at: ["int-warnings", "ops-denials"], p: ["observation"],
      d: "A short stay, usually less than two midnights, while doctors decide whether to admit the patient. It is billed as outpatient, by the hour with HCPCS code G0378, and pays far less than an inpatient stay." },
    { t: "Level of care", c: "care", at: ["int-warnings", "ins-denials", "ops-denials"], p: ["level of care", "level-of-care"],
      d: "Whether a stay qualifies as inpatient or should have been observation. A level-of-care denial accepts that the patient needed care and offers to pay the lower observation rate; Medicare Advantage plans issue many of them." },
    { t: "LOS and GMLOS", x: "Length of stay; geometric mean length of stay", c: "care", at: ["ov-data"],
      k: [{ k: "LOS", x: "Length of stay", d: "The number of days from admission to discharge. Under DRG payment a longer stay costs the hospital more without raising the payment." },
        { k: "GMLOS", x: "Geometric mean length of stay", d: "The typical length of stay CMS publishes for each MS-DRG in its Table 5. A geometric mean keeps a few very long stays from pulling it up." }],
      d: "LOS is the number of days from admission to discharge. GMLOS is the typical stay CMS publishes for each MS-DRG; under DRG payment, days beyond it cost the hospital without raising the payment." },
    { t: "Patient class", x: "Inpatient, outpatient, emergency, observation and others", c: "care", at: ["int-warnings", "int-underpay"],
      d: "The category of a visit in Epic. It decides the claim form, the payment method and which payer rules apply; this app uses classes such as inpatient, emergency, outpatient imaging and infusion and oncology." },
    { t: "Service line", c: "care", at: ["int-warnings"],
      d: "A group of related services, such as cardiology, orthopedics or oncology, managed and reported together. Denial patterns often follow a service line because its procedures share payer rules." },
    { t: "Infusion", c: "care", at: ["ins-access", "ops-denials"],
      d: "A drug given through a vein in an outpatient center, such as chemotherapy or a biologic for arthritis. The drugs are expensive, billed by dose with HCPCS J-codes, and usually need prior authorization." },
    { t: "PACS", x: "Picture archiving and communication system", c: "care", at: ["int-integrity", "ov-data"], k: ["PACS"],
      d: "The system that stores medical images such as CT and MRI scans. Each study has an accession number that also appears on its signed report, which lets this app find studies that were read and never charged." },
    { t: "CT, MRI, PET, XR", x: "Kinds of imaging", c: "care", at: ["int-integrity"],
      k: [{ k: "CT", x: "Computed tomography", d: "A CT scan builds cross-section images from X-rays. Advanced imaging such as CT often needs prior authorization." },
        { k: "MRI", x: "Magnetic resonance imaging", d: "An MRI scan uses a magnet and radio waves to image soft tissue. It is costly and usually needs prior authorization." },
        { k: "PET", x: "Positron emission tomography", d: "A PET scan shows how tissue takes up a tracer, mostly to stage cancer. It is among the costliest imaging studies and needs prior authorization." },
        { k: "XR", x: "X-ray", d: "A plain X-ray image, the most common imaging study." }],
      d: "CT is computed tomography, MRI magnetic resonance imaging, PET positron emission tomography and XR a plain X-ray. Advanced imaging usually needs prior authorization, and a study that was read and never charged is lost revenue." },
    { t: "ECMO, MV, OR, GI, IMRT, BMI", x: "Clinical abbreviations in service names", c: "care", at: ["ops-today", "int-integrity"],
      k: [{ k: "ECMO", x: "Extracorporeal membrane oxygenation", d: "A machine that pumps and oxygenates the blood when the heart or lungs fail. Stays with ECMO group to MS-DRG 003, one of the highest-paying DRGs." },
        { k: "MV", x: "Mechanical ventilation", d: "A breathing machine. In DRG names, MV >96 hours means more than four days on a ventilator, which moves a stay to a higher-paying DRG." },
        { re: "OR(?= procedure)", key: "OR", x: "Operating room", d: "In DRG names, an OR procedure is a surgery CMS counts as significant, which moves the stay into a surgical DRG." },
        { k: "GI", x: "Gastrointestinal", d: "The stomach and bowel, as in GI hemorrhage, bleeding in the digestive tract." },
        { k: "IMRT", x: "Intensity-modulated radiation therapy", d: "A precise form of radiation treatment for cancer, given as a course of sessions and billed per session." },
        { k: "BMI", x: "Body mass index", d: "Weight relative to height. A BMI of 40 or more, with the obesity documented by the doctor, counts as a comorbidity that can raise the DRG." }],
      d: "ECMO is extracorporeal membrane oxygenation, a heart and lung machine; MV is mechanical ventilation; OR is the operating room; GI is gastrointestinal; IMRT is intensity-modulated radiation therapy; BMI is body mass index. They appear in DRG and procedure names and in documentation checks." },
    { t: "Hospital codes", x: "Contoso Health's seven hospitals", c: "care", at: ["ops-dnfb", "ins-midcycle"], list: "facilities",
      d: "Tables and charts name each hospital by a three-letter code." },

    // Codes, claims and billing
    { t: "Charge capture", c: "codes", at: ["int-integrity", "ins-midcycle"],
      d: "Recording each service as a charge on the patient's account, mostly automatically from orders and documentation in Epic. A charge that posts after the claim has gone out is a late charge and forces a corrected claim." },
    { t: "Chargemaster", x: "CDM, the charge description master", c: "codes", at: ["int-integrity", "ins-revenue"], k: ["CDM"], p: ["chargemaster"],
      d: "The hospital's price list, with every billable item and service, its code and its list price. Few payers pay these prices, but they set gross charges, and an error in one line repeats on every claim that uses it." },
    { t: "Claim", c: "codes", at: ["ins-denials", "ops-queues"],
      d: "The bill sent to a payer. It names the patient, codes what was done and why, and lists the charges; the payer's processing of it is called adjudication. Hospitals send claims electronically in the X12 837 format." },
    { t: "Claim edit", x: "A scrubber edit", c: "codes", at: ["ops-dnfb", "int-prevent", "ops-queues"],
      d: "An automatic check that holds a claim with a likely error before it goes out, such as a missing modifier or a code pair the payer will not pay together. Staff fix the claim and release it; overriding an edit without fixing it raises the denial risk." },
    { t: "Clearinghouse", c: "codes", at: ["ops-queues", "ops-ar"], p: ["clearinghouse"],
      d: "A company that collects claims from many hospitals, checks their format and forwards each one to the right payer, then returns the payers' acknowledgments. A claim it rejects never reached the payer and has to be fixed and sent again." },
    { t: "Rejection", c: "codes", at: ["ops-queues"],
      d: "A claim turned back before the payer processes it, for a format error or missing data. It is fixed and resent; a denial comes later, after the payer has processed the claim and decided against paying." },
    { t: "Remittance", x: "Remittance advice, often called the remit", c: "codes", at: ["int-underpay", "ins-denials"], p: ["remittance", "remittances"],
      d: "The payer's statement of what it paid, adjusted or denied on each claim, with a reason code for every adjustment. Hospitals receive it electronically as an X12 835 and post it to the accounts." },
    { t: "EOB", x: "Explanation of benefits", c: "codes", at: ["step-11"], k: ["EOB", "EOBs"],
      d: "The statement a patient gets from their insurer after a claim, showing what was billed, what the plan paid and what the patient owes. It is the patient's copy of the payer's decision and usually arrives before the hospital's bill." },
    { t: "UB-04 and CMS-1500", x: "The two claim forms", c: "codes", at: ["step-07"],
      k: [{ k: "UB-04", x: "Uniform bill, the institutional claim form", d: "The standard claim form for hospital facility services, also called the CMS-1450. Hospitals send the same data electronically as the 837I." },
        { k: "CMS-1500", x: "The professional claim form", d: "The standard claim form for doctors and other clinicians. Its electronic version is the 837P." }],
      d: "The UB-04 is the claim form for hospital facility services and the CMS-1500 the form for doctors and other clinicians. Almost all are sent electronically, as the 837I and the 837P." },
    { t: "Technical and professional charges", c: "codes", at: ["int-integrity", "ops-today"],
      d: "Many services have a technical part, for the equipment, staff and supplies the hospital provides, and a professional part, for the doctor's work. A CT scan produces a hospital charge for the scan and a radiologist's charge for reading it." },
    { t: "DRG", x: "Diagnosis related group", c: "codes", at: ["ins-midcycle", "int-integrity", "ins-benchmarks"], k: ["DRG", "DRGs"],
      d: "A payment group for inpatient stays. Medicare and many other payers pay one fixed amount per stay by DRG, and the DRG comes from the coded diagnoses and procedures, so documentation and coding decide the payment." },
    { t: "MS-DRG", x: "Medicare severity diagnosis related group", c: "codes", at: ["ov-data", "ins-midcycle"], k: ["MS-DRG", "MS-DRGs"],
      d: "The DRG system CMS has used for Medicare inpatient payment since fiscal year 2008. Many conditions come in up to three versions, with an MCC, with a CC and without either, and each has its own weight." },
    { t: "DRG weight", x: "Relative weight", c: "codes", at: ["int-prevent", "ov-data"],
      d: "How costly a DRG is compared with the average Medicare stay, which has a weight of 1.0. Payment is roughly the weight times the hospital's base rate, so a weight of 2.0 pays about twice as much." },
    { t: "CC and MCC", x: "Complication or comorbidity; major complication or comorbidity", c: "codes", at: ["int-integrity", "ins-midcycle"],
      k: ["CC/MCC", { k: "MCC", x: "Major complication or comorbidity" }, { k: "MCCs", x: "Major complications or comorbidities" }, { k: "CC", not: " BY", x: "Complication or comorbidity" }, { k: "CCs", x: "Complications or comorbidities" }],
      d: "Secondary diagnoses that make a stay more complex, such as acute kidney injury or severe malnutrition. Coding one can move a stay to a higher-paying MS-DRG, which is why CDI looks for them in the notes and lab results." },
    { t: "Principal diagnosis", c: "codes", at: ["ops-today", "ins-midcycle"],
      d: "The condition found, after study, to be chiefly responsible for the admission. It sets the DRG family, and the secondary diagnoses then set the severity level." },
    { t: "ICD-10-CM", x: "International Classification of Diseases, 10th revision, Clinical Modification", c: "codes", at: ["step-05", "int-integrity"], k: ["ICD-10-CM", "ICD-10"],
      d: "The US code set for diagnoses, with more than 70,000 codes. Every claim uses them to say why care was given; M17.11, for example, is primary osteoarthritis of the right knee." },
    { t: "ICD-10-PCS", x: "ICD-10 Procedure Coding System", c: "codes", at: ["step-05"], k: ["ICD-10-PCS"],
      d: "The US code set for procedures during inpatient stays, with seven-character codes; 0SRC0J9 is a cemented replacement of the right knee joint. With the diagnoses it decides the DRG." },
    { t: "CPT", x: "Current Procedural Terminology", c: "codes", at: ["int-integrity", "int-prevent"],
      k: ["CPT", { k: "AMA", x: "American Medical Association", d: "The national association of US physicians. It owns the CPT code set and surveys doctors on the burden of prior authorization." }],
      d: "Five-character codes for procedures and services, owned by the American Medical Association (AMA). Doctors bill with them and hospitals use them for outpatient services; 71260 is a CT of the chest with contrast." },
    { t: "HCPCS", x: "Healthcare Common Procedure Coding System", c: "codes", at: ["ops-today", "ops-auth"], k: ["HCPCS", { k: "J-code", x: "HCPCS Level II code for a drug" }, { k: "J-codes", x: "HCPCS Level II codes for drugs" }],
      d: "Level I of HCPCS is CPT. Level II codes, a letter and four digits, cover drugs, supplies and some hospital services. J-codes are injected or infused drugs billed by dose, such as J9271 for pembrolizumab, and G0378 is an hour of observation." },
    { t: "Modifier", c: "codes", at: ["ins-denials", "ops-denials"],
      d: "Two characters added to a CPT or HCPCS code to give more detail, such as which side of the body or that a procedure was separate from another on the same day. A missing or wrong modifier is a common denial, reason code 4." },
    { t: "NCCI", x: "National Correct Coding Initiative", c: "codes", at: ["ins-denials", "insights"], k: ["NCCI"],
      d: "CMS edits that list pairs of codes that should not be billed together for one patient on one day, and the most units allowed per code. Medicare and Medicaid apply them and most other payers use similar edits; a broken pair is denied with reason code 236." },
    { t: "MUE", x: "Medically unlikely edit", c: "codes", at: ["ins-denials"], k: ["MUE", "MUEs"],
      d: "The most units of a service CMS will pay for one patient on one day, part of NCCI. A line that bills more units than the MUE, for example of a drug, is denied." },
    { t: "Bundling", x: "And unbundling", c: "codes", at: ["ins-denials"],
      d: "Paying one amount for services that belong together, such as the supplies used in a surgery. Billing a bundled part separately is unbundling, and the payer denies it as included in another service, reason code 97." },
    { t: "DNFB", x: "Discharged, not final billed", c: "codes", at: ["ins-midcycle", "ops-dnfb", "int-backlog"], k: ["DNFB"],
      d: "Accounts for patients who have gone home but whose claim has not been sent yet, waiting on coding, a doctor's answer to a query, a charge review or a claim edit. The first few days are a normal bill hold for late charges; after that every dollar is care the hospital cannot yet collect." },
    { t: "Coding", x: "Medical coding", c: "codes", at: ["ins-midcycle", "int-backlog"],
      d: "Translating the medical record into standard codes, with ICD-10-CM for diagnoses, ICD-10-PCS or CPT for procedures and HCPCS for drugs and supplies. Coders can code only what the doctor documented, and the codes set the payment." },
  ];

  G.push(
    // Denials and appeals
    { t: "Denial", c: "denials", at: ["ins-denials", "ops-denials", "int-prevent"],
      d: "A payer's decision, after processing a claim, to pay nothing or less than billed, for a reason it names in a code. The initial denial rate counts claims denied the first time; this app calls a denial preventable when it started with registration, authorization, coding, billing or enrollment." },
    { t: "CARC", x: "Claim adjustment reason code", c: "denials", at: ["ins-denials", "ops-denials"], k: ["CARC", "CARCs"],
      d: "The code on a remittance that explains why a claim was paid differently from the bill, such as 50 for not medically necessary or 197 for no prior authorization. It follows a group code such as CO or PR, which says who bears the amount." },
    { t: "RARC", x: "Remittance advice remark code", c: "denials", at: ["ov-what"], k: ["RARC", "RARCs"],
      d: "A second code on the remittance that adds detail to a CARC, such as which document the payer wants. CMS maintains the list, and every RARC starts with M or N." },
    { t: "Group codes", x: "CO, PR, OA and PI", c: "denials", at: ["ins-denials"],
      d: "The two letters before a reason code say who bears an adjustment. CO, contractual obligation, stays with the hospital and cannot be billed to the patient; PR, patient responsibility, moves to the patient's bill; OA covers other adjustments and PI reductions the payer makes on its own." },
    { t: "Reason codes in this data", x: "Group code and CARC", c: "denials", at: ["ins-denials", "ops-denials"], list: "carc",
      d: "The reason codes that appear in this app and what each means in practice. CO-45 and the PR codes appear on almost every paid claim; the others are denials." },
    { t: "Appeal", c: "denials", at: ["ops-denials", "ins-payers"],
      d: "A formal request that the payer reverse a denial, with the medical record and the policy or contract terms that support payment. Each level of appeal has a deadline, and a missed one turns the denial into a write-off; the overturn rate is the share of appeals the payer reverses." },
    { t: "Peer-to-peer review", c: "denials", at: ["ops-denials"], p: ["peer-to-peer"],
      d: "A phone call between the hospital's doctor and the payer's medical director about a denied stay or authorization. It can settle a level-of-care or medical-necessity dispute before a written appeal." },
    { t: "Corrected claim", x: "Also called a replacement claim", c: "denials", at: ["ops-denials"],
      d: "A claim sent again with the error fixed, such as the right member ID or an added modifier. Technical denials are usually fixed this way; clinical denials need an appeal." },

    // Money and accounting
    { t: "RCM", x: "Revenue cycle management", c: "money", at: ["ov-what"], k: ["RCM"],
      d: "All the work between scheduling a visit and collecting its last dollar, from patient access, documentation and coding to billing, follow-up, denials, payment posting and patient collections. HFMA describes it as the administrative and clinical functions that capture, manage and collect patient service revenue." },
    { t: "Gross charges", c: "money", at: ["ins-revenue"], p: ["gross charges"],
      d: "The total of a visit's charges at chargemaster prices. Every claim starts from it, yet few payers pay it; the gap between charges and what the contract allows is the contractual allowance." },
    { t: "Contractual allowance", x: "Also called the contractual adjustment", c: "money", at: ["ins-revenue", "step-08"], p: ["contractual allowance", "contractual allowances", "contractual adjustment"],
      d: "The difference between gross charges and what the payer's contract allows. The hospital agreed to it in the contract and writes it off when the remittance is posted; it is usually the largest adjustment on an account." },
    { t: "Allowed amount", c: "money", at: ["int-underpay", "step-08"],
      d: "The most a plan will pay for a service under its contract, counting both the plan's payment and the patient's share. If a hospital bills $50,000 and the contract allows $18,000, the plan and the patient split the $18,000." },
    { t: "Expected reimbursement", x: "Expected payment", c: "money", at: ["ins-revenue", "int-underpay"], p: ["expected reimbursement"],
      d: "What the hospital expects to collect for an account under the payer's contract, from the plan and the patient together. Epic calculates it from the contract terms; this app uses it as net revenue and to find underpayments." },
    { t: "Net patient revenue", x: "NPR, also net patient service revenue (NPSR)", c: "money", at: ["ins-revenue", "insights"], k: ["NPR", "NPSR"], p: ["net patient revenue"],
      d: "Gross charges minus contractual allowances, which is what the hospital expects to be paid for the care it gave. Most finance measures divide by it, such as net days in AR and denial write-offs as a share of revenue." },
    { t: "AR", x: "Accounts receivable, also written A/R", c: "money", at: ["ins-ar", "ops-ar"], k: ["AR", "A/R"],
      d: "Money owed to the hospital for care already given, in claims waiting for payment, denials being worked, unbilled accounts and patient balances. The longer it waits the less of it is collected, so AR is measured in days of revenue and by age." },
    { t: "AR aging buckets", x: "0-30, 31-60, 61-90, 91-120, 121-180, 181-365 and 365+ days", c: "money", at: ["ins-ar"],
      d: "AR grouped by days since the date of service. Balances older than 90 days are much harder to collect, so the share over 90 days is a standard warning sign." },
    { t: "ATB", x: "Aged trial balance", c: "money", at: ["reports", "ins-ar"], k: ["ATB"],
      d: "The standard report listing every open account with its balance by aging bucket and payer, tied to the general ledger at month-end. Finance uses it to set reserves and the business office to plan follow-up." },
    { t: "Write-off", x: "Also called an adjustment", c: "money", at: ["ins-revenue"],
      d: "Removing from an account a balance the hospital will not collect. Each write-off carries a reason, such as contractual, denial, small balance, bad debt or charity care, because each says something different about the lost money." },
    { t: "Bad debt", x: "MAP Key AR-7 as a share of revenue", c: "money", at: ["ins-patient", "int-propensity", "ins-benchmarks"], k: ["AR-7"], p: ["bad debt"],
      d: "Patient balances the hospital billed and tried to collect, then wrote off as uncollectible, often after a collection agency tried too. HFMA's AR-7 divides it by gross revenue; this app divides by net revenue to compare with the CMS cost report." },
    { t: "Charity care", x: "Financial assistance; MAP Key AR-8 as a share of revenue", c: "money", at: ["int-propensity", "ops-patient", "ins-benchmarks"], k: ["AR-8"], p: ["charity care", "presumptive charity"],
      d: "Care given free or at a discount to patients who qualify under the hospital's financial assistance policy, mostly by income. Nonprofit hospitals must check for it before serious collection steps, such as reporting a debt to a credit bureau, and presumptive charity qualifies patients from outside data, such as Medicaid enrollment, without an application." },
    { t: "Patient responsibility", x: "The patient's share; PR on the remittance", c: "money", at: ["ins-patient", "ops-patient"],
      d: "The part of the allowed amount the plan leaves to the patient, made up of the deductible, coinsurance and copays, plus services the plan does not cover. It is billed after the plan pays, or collected earlier from an estimate." },
    { t: "Deductible", c: "money", at: ["ins-patient"],
      d: "The amount a patient pays each plan year before the plan starts paying. Most deductibles reset in January, so patient balances jump early in the year; an out-of-pocket maximum caps the patient's total share for the year." },
    { t: "Coinsurance", c: "money", at: ["ins-patient"],
      d: "A percentage of the allowed amount the patient pays after the deductible, such as 20%. On an $18,000 allowed amount, 20% would be $3,600, unless the out-of-pocket maximum is lower." },
    { t: "Copay", x: "Copayment", c: "money", at: ["ins-patient", "step-02"],
      d: "A fixed dollar amount the patient pays for a service, such as $30 for a clinic visit or a set amount per hospital stay. It is known in advance, so it is the easiest share to collect at check-in." },
    { t: "Payment plan", c: "money", at: ["ins-patient", "ops-patient"],
      d: "An agreement for a patient to pay a balance in monthly installments. A plan set up early keeps the account active and out of bad debt." },
    { t: "Underpayment", x: "Contract variance", c: "money", at: ["int-underpay", "ops-queues"], p: ["underpayment", "underpayments"],
      d: "A payment below what the contract says the payer owes; the gap is the variance. Each one is often small, but a fee schedule loaded wrong at the payer underpays every claim of that kind until someone notices." },
    { t: "Payment posting", x: "Also called cash posting", c: "money", at: ["int-underpay", "int-cash"],
      d: "Recording each payment and adjustment from the remittance on the right account, and matching it to the deposit in the bank. Posting moves the patient's share to their bill and shows whether the payer paid the contract." },
    { t: "FY, FYTD and YTD", x: "Fiscal year; fiscal year to date; year to date", c: "money", at: ["insights", "ins-revenue"],
      k: [{ re: "FY(?:20\\d{2}|\\d{2})?", key: "FY", test: "^FY(?:20\\d{2}|\\d{2})?$", x: "Fiscal year", d: (D) => `Contoso Health's accounting year, October to September. ${D.meta.fy} began on ${R().date(D.meta.fy_start)}.` },
        { k: "FYTD", x: "Fiscal year to date", d: "From the start of the fiscal year, 1 October, to the data date. The app compares FYTD figures with the same months a year earlier." },
        { k: "YTD", x: "Year to date" },
        { k: "H1", x: "First half of the year", d: "January to June, as in Kodiak's H1 2026 benchmark." }],
      d: (D) => `Contoso Health's fiscal year runs from October to September, so ${D.meta.fy} began on ${R().date(D.meta.fy_start)}. FYTD figures cover the fiscal year so far and are compared with the same months a year earlier; H1 is the first half of a calendar year.` },

    // Payers and plans
    { t: "Payer", c: "payers", at: ["ins-payers", "payers"],
      d: "The organization that pays a claim, whether a government program such as Medicare or Medicaid, an insurer, an employer's plan or the patient. Each has its own rates, rules, deadlines and speed of payment." },
    { t: "Traditional Medicare", x: "TM; also original Medicare or Medicare fee-for-service", c: "payers", at: ["payers", "ins-payers"], k: ["TM"],
      d: "The federal program for people 65 and older and some younger people with disabilities, run by CMS through regional contractors. It pays set rates, per inpatient stay by MS-DRG and per outpatient service group, asks for prior authorization for few services and pays most clean claims within a month." },
    { t: "Medicare Advantage", x: "MA; also Medicare Part C", c: "payers", at: ["int-warnings", "ins-payers", "payers"], k: ["MA"], p: ["Medicare Advantage"],
      d: "Private plans, such as UnitedHealthcare, Humana and Aetna, that Medicare pays to cover its members. In 2026, 55% of eligible Medicare beneficiaries were enrolled in one. The plans add networks, prior authorization and their own reviews of hospital stays, so they deny more claims and pay more slowly than traditional Medicare." },
    { t: "Medicaid", x: "MassHealth in Massachusetts", c: "payers", at: ["payers", "ins-payers"], k: ["MassHealth"],
      d: "The health program for people with low incomes, funded by the federal government and each state. It pays hospitals less than other payers, and coverage can start and stop during the year, so eligibility is checked at every visit." },
    { t: "Managed Medicaid", x: "Medicaid MCO; MCO is a managed care organization", c: "payers", at: ["payers", "ins-payers"], k: [{ k: "MCO", x: "Managed care organization" }, { k: "MCOs", x: "Managed care organizations" }],
      d: "Medicaid benefits run by a private insurer under contract with the state, such as UnitedHealthcare Community Plan. Most Medicaid members are in these plans, which add their own authorization and claim rules to the state's." },
    { t: "FFS", x: "Fee-for-service", c: "payers", at: ["ins-patient"], k: ["FFS"],
      d: "Paying separately for each service or stay at a set rate. Medicare FFS is traditional Medicare, and Medicaid FFS is the state paying claims directly." },
    { t: "Commercial insurance", x: "Employer and individual plans", c: "payers", at: ["payers", "ins-payers"],
      d: "Health plans from private insurers, mostly bought through employers and also on the HealthCare.gov marketplaces. They pay the highest rates, negotiated with each hospital, and their rules and deadlines vary by insurer and plan." },
    { t: "HMO", x: "Health maintenance organization", c: "payers", at: ["ins-patient", "ops-auth"], k: ["HMO", "HMOs"],
      d: "A plan that covers care from its own network and usually needs a primary care referral for specialists. Care outside the network or without a referral can be denied." },
    { t: "PPO", x: "Preferred provider organization", c: "payers", at: ["ins-patient", "ops-auth"], k: ["PPO", "PPOs"],
      d: "A plan with a network that also pays part of out-of-network care and needs no referrals. Members pay less when they stay in the network." },
    { t: "HDHP", x: "High-deductible health plan", c: "payers", at: ["ins-patient", "ops-auth"], k: ["HDHP", "HDHPs"],
      d: "A plan with a lower premium and a high deductible, at least $1,700 for one person in 2026, often paired with a health savings account. Its members owe more of each bill, so patient balances and bad debt rise with HDHP enrollment." },
    { t: "Self-pay", x: "Uninsured patients and patient balances", c: "payers", at: ["ins-ar", "ops-patient"],
      d: "A patient without insurance, or the balance an insured patient owes after the plan pays. Uninsured patients are offered a discount, a good faith estimate for planned care and screening for Medicaid and financial assistance." },
    { t: "Workers' compensation", x: "Workers' comp", c: "payers", at: ["ins-payers", "payers"],
      d: "Insurance employers carry for work injuries, usually paying hospitals by a state fee schedule. Claims need the employer and the injury claim number, and they wait until the insurer accepts that the injury happened at work." },
    { t: "Secondary insurance", c: "payers", at: ["payers", "ins-ar"],
      d: "A second plan that pays after the first, such as a Medigap or Medicaid plan behind Medicare, or a spouse's employer plan. It is billed once the primary plan's remittance arrives, so these balances wait on two payers." },
    { t: "Coordination of benefits", x: "COB", c: "payers", at: ["ins-denials", "payers"], k: ["COB"], p: ["coordination of benefits"],
      d: "The rules that decide which plan pays first when a patient has more than one. Billing the wrong plan first brings a denial with reason code 22, and the claim has to go to the right payer." },
    { t: "BCBS", x: "Blue Cross Blue Shield", c: "payers", at: ["ins-payers"], k: ["BCBS"],
      d: "An association of independent, locally run insurers that share the Blue Cross Blue Shield name. Each state has its own Blue plan, often the largest commercial payer there." },
    { t: "UHC", x: "UnitedHealthcare", c: "payers", at: ["ins-payers", "int-warnings"], k: ["UHC"],
      d: "A national insurer that sells commercial, Medicare Advantage (UHC MA) and managed Medicaid (UHC Community Plan) coverage. This app treats each line of business as a separate payer with its own rates and behavior." },
    { t: "Payer contract", x: "The managed care agreement", c: "payers", at: ["int-underpay"],
      d: "The agreement that sets what a payer pays and the rules both sides follow. Rates can be a fixed amount per DRG, a daily rate, a fee schedule per code or a percentage of charges, and a hospital under contract is in network." },
  );

  G.push(
    // Measures and benchmarks
    { t: "KPI", x: "Key performance indicator", c: "measures", at: ["insights", "read"], k: ["KPI", "KPIs"],
      d: "A measure leaders track over time against a target, such as net days in AR. Each of the three main tabs opens with a strip of KPI tiles." },
    { t: "HFMA", x: "Healthcare Financial Management Association", c: "measures", at: ["ins-benchmarks", "ov-what"], k: ["HFMA"],
      d: "The US professional association for healthcare finance. It publishes the MAP Keys, the standard definitions of revenue cycle measures, and gives the MAP Award to hospitals that perform well on them." },
    { t: "MAP Keys", x: "HFMA's standard revenue cycle measures", c: "measures", at: ["ins-benchmarks", "insights"], k: ["MAP Keys", "MAP Key", "MAP"],
      d: "HFMA's set of revenue cycle measures, each with a code and an exact formula so hospitals compare like with like. The letters in a code name the stage, such as PA for patient access, PB for pre-billing, CL for claims, AR for account resolution and FM for financial management." },
    { t: "MAP Award", c: "measures", at: ["ins-benchmarks"], k: ["MAP Award"],
      d: "HFMA's yearly award for hospitals with high revenue cycle performance on the MAP Keys. This app uses the median of the winners as a benchmark." },
    { t: "Benchmark", c: "measures", at: ["ins-benchmarks"],
      d: "A reference value to compare against. This app uses the median of HFMA's MAP Award winners, medians from Kodiak Solutions, a revenue cycle analytics company that pools its client hospitals' data, and the Massachusetts hospitals in the CMS cost report." },
    { t: "Net days in AR", x: "MAP Key FM-1", c: "measures", at: ["ins-ar", "insights"], k: ["FM-1"],
      d: "Net receivables divided by average daily net patient revenue over the last three months, which gives the number of days of revenue waiting to be collected. Fewer days means care turns into cash sooner." },
    { t: "Cash collection rate", x: "MAP Key FM-2", c: "measures", at: ["ins-revenue", "ins-benchmarks"], k: ["FM-2"],
      d: "Cash collected in a period divided by net patient revenue for the same period. Close to 100% means revenue turns into cash about as fast as it is booked." },
    { t: "Case mix index", x: "CMI, MAP Key FM-5", c: "measures", at: ["ins-midcycle", "ins-benchmarks"], k: ["CMI", "FM-5"], p: ["case mix index"],
      d: "The average DRG weight of a hospital's inpatient discharges, leaving out normal newborns, which shows how complex its patients are. Complications missing from the documentation lower it, and the payment with it." },
    { t: "Cost to collect", x: "MAP Key FM-6", c: "measures", at: ["insights"],
      k: ["FM-6", { k: "FTE", x: "Full-time equivalent", d: "A unit of staffing equal to one person working full time, or two working half time." },
        { k: "FTEs", x: "Full-time equivalents", d: "Units of staffing. One person working full time, or two working half time, count as one FTE." }],
      d: "What it costs to run the revenue cycle, staff counted in full-time equivalents (FTEs) plus vendor fees, as a share of the cash it collects. Typical hospitals spend 3% to 4%." },
    { t: "Clean claim rate", x: "MAP Key CL-1", c: "measures", at: ["ins-denials", "insights"], k: ["CL-1"], p: ["clean claim rate"],
      d: "The share of claims that pass every edit with no manual touch the first time. Claims that need fixing cost staff time, are paid later and are more often denied." },
    { t: "DNFB days", x: "MAP Key PB-1; DNSP is PB-3", c: "measures", at: ["ins-midcycle", "ins-benchmarks"],
      k: ["PB-1", { k: "DNSP", x: "Discharged, not submitted to payer", d: "MAP Key PB-3. It adds the claims that are final billed but not yet sent to the payer to DNFB, in days of gross revenue, so it runs a little higher than DNFB days." },
        { k: "PB-3", x: "Discharged, not submitted to payer (DNSP)", d: "DNFB plus claims that are final billed but not yet sent to the payer, in days of gross revenue." }],
      d: "Gross charges waiting in DNFB divided by average daily gross charges, which gives the days of billing held back. DNSP, MAP Key PB-3, adds claims that are final billed but not yet sent, so it runs a little higher." },
    { t: "Point-of-service cash", x: "MAP Key PA-7", c: "measures", at: ["ins-access", "insights"], k: ["PA-7"],
      d: "Patient payments collected before the visit, at it or within seven days after discharge, as a share of all patient cash. A higher share means less billing of patients later and less bad debt." },
    { t: "Denial write-offs", x: "MAP Key AR-6", c: "measures", at: ["ins-denials", "ins-revenue", "ins-benchmarks"], k: ["AR-6"],
      d: "Denied dollars written off after appeals are exhausted or the hospital stops pursuing them, divided by net patient revenue. It is the money denials cost for good, on top of the work they cause." },
    { t: "AR over 90 days", x: "Aged AR, as in MAP Key AR-1", c: "measures", at: ["ins-ar", "insights"], k: ["AR-1"],
      d: "Billed balances more than 90 days past the date of service, as a share of all billed AR. A rising share means claims are stuck with payers or patients." },
    { t: "Initial denial rate", c: "measures", at: ["ins-denials", "ins-benchmarks"],
      d: "Claims denied in full or in part the first time the payer processes them, as a share of claims processed. Kodiak publishes a national median with the same definition." },
    { t: "Net collection rate", c: "measures", at: ["ins-payers"],
      d: "What a payer actually paid, including recovered denials and secondary payments, divided by what the contract says it owed, for services old enough to have settled. Below 100% is money lost to denials, underpayments and write-offs." },
    { t: "Days to pay", c: "measures", at: ["ins-payers", "int-warnings"],
      d: "The median days from sending a claim to receiving payment, for claims paid without a denial. A payer that slows by a week holds an extra week of its revenue in AR." },
    { t: "Coding lag", c: "measures", at: ["ins-midcycle"],
      d: "Days from discharge to the final bill for inpatient stays. Coding, CDI queries and charge review all add to it, and each extra day adds to DNFB." },
    { t: "Cost report", x: "The Medicare cost report", c: "measures", at: ["ins-benchmarks", "ov-data"],
      d: "The annual financial report every hospital paid by Medicare files with CMS, with its costs, revenue, bad debt and charity care. CMS publishes the data, which lets this app compare Contoso with Massachusetts hospitals." },

    // Electronic transactions
    { t: "X12", x: "The US standard for health care transactions", c: "edi", at: ["ov-what", "ins-access", "ops-ar"], k: ["X12"],
      d: "The standards body whose electronic formats US health care must use, under HIPAA, for claims, remittances, eligibility, claim status and authorizations. Each transaction has a number, such as 837 for a claim and 835 for a remittance." },
    { t: "270/271", x: "Eligibility inquiry and response", c: "edi", at: ["ins-access", "ops-today"], k: ["270/271"],
      d: "The hospital's question to the payer, the 270, and the payer's answer, the 271, about whether a person is covered today, under which plan and with how much deductible left. It runs in seconds at scheduling and again before the visit." },
    { t: "276/277", x: "Claim status inquiry and response", c: "edi", at: ["ops-ar"], k: ["276/277"],
      d: "A question to the payer about where a claim stands, the 276, and the answer, the 277. Staff send it for claims with no response before they call the payer." },
    { t: "277CA", x: "Claim acknowledgment", c: "edi", at: ["ops-ar", "ops-today"], k: ["277CA"],
      d: "The report that says whether each claim in a batch was accepted for processing or rejected, and why. It is also the proof that a claim was filed on time if the payer later says it never arrived." },
    { t: "278", x: "Health care services review", c: "edi", at: ["ops-auth", "ov-what"], k: [{ re: "(?<=X12 )278", key: "278" }],
      d: "The X12 transaction for requesting prior authorization and receiving the decision. Many requests still go by payer portal or fax; CMS-0057-F requires FHIR-based authorization APIs from 2027 for the plans it covers." },
    { t: "835", x: "Electronic remittance advice (ERA)", c: "edi", at: ["int-underpay", "ov-what"],
      k: [{ re: "(?<=(?:X12|[Tt]he|an|each|new) )835s?(?![\\w,.%])|835(?= remit)", key: "835" }, "ERA", "ERAs"],
      d: "The payer's electronic explanation of payment, listing for each claim and line what was paid and every adjustment with its group code, CARC and RARC. Payment posting reads it to update each account." },
    { t: "837", x: "Electronic claim; 837I institutional, 837P professional", c: "edi", at: ["ov-what", "ov-fabric"],
      k: ["837I", "837P", { re: "(?<=(?:X12|[Tt]he|an) )837(?![\\w,.%])", key: "837" }],
      d: "The X12 claim format. Hospitals send facility claims as the 837I, the electronic UB-04, and doctors send the 837P, the electronic CMS-1500." },
    { t: "999", x: "Implementation acknowledgment", c: "edi", at: ["step-07"], k: [{ re: "(?<=(?:X12|[Tt]he|[Aa]) )999(?![\\w,.%])", key: "999" }],
      d: "The automatic reply confirming that a batch of claims or other transactions could be read and followed the X12 rules. A rejected batch has to be fixed and sent again." },
    { t: "EFT", x: "Electronic funds transfer", c: "edi", at: ["step-10", "int-cash"], k: ["EFT", "EFTs"],
      d: "The payment itself, deposited in the hospital's bank account. Posting matches each EFT to its 835 by a trace number, so the money lands on the right accounts." },
    { t: "FHIR", x: "Fast Healthcare Interoperability Resources", c: "edi", at: ["ov-what"], k: ["FHIR"],
      d: "HL7's web API standard for health data. CMS-0057-F requires many payers to offer FHIR APIs for prior authorization from January 2027, which can replace portal and fax requests." },
    { t: "Payer portal", c: "edi", at: ["ops-auth", "ov-fabric"],
      d: "A payer's website where staff check eligibility, submit authorizations, upload records and look up claims. Portals fill gaps in the X12 transactions, but each payer's works differently and takes staff time." },

    // Rules and regulations
    { t: "CMS", x: "Centers for Medicare & Medicaid Services", c: "rules", at: ["ov-data", "ins-benchmarks"], k: ["CMS"],
      d: "The federal agency that runs Medicare, oversees Medicaid and sets national billing rules and code sets. It also publishes the public data this app uses for benchmarks." },
    { t: "HIPAA", x: "Health Insurance Portability and Accountability Act of 1996", c: "rules", at: ["ov-what"], k: ["HIPAA"],
      d: "The federal law that requires the standard X12 transactions and code sets for claims. It also sets the privacy and security rules for patients' health information." },
    { t: "Two-midnight rule", c: "rules", at: ["int-warnings", "ops-denials", "step-09"], p: ["two-midnight rule", "two-midnight"],
      k: [{ k: "CMS-4201-F", x: "The 2024 Medicare Advantage rule", d: "A CMS rule that, from 2024, requires Medicare Advantage plans to follow traditional Medicare's coverage criteria, including the two-midnight rule for inpatient admissions." }],
      d: "Medicare's rule that an inpatient admission is generally appropriate when the doctor expects the patient to need hospital care across at least two midnights and documents why. Since 2024 Medicare Advantage plans must follow it too (CMS-4201-F), which makes it the hospital's main argument against level-of-care denials." },
    { t: "Medical necessity", c: "rules", at: ["ins-denials", "ops-denials"], p: ["medical necessity"],
      d: "A payer's test that a service was reasonable and needed for the patient's condition, judged against accepted practice and the payer's published medical policy. A service that fails it is denied with reason code 50, however well it was performed." },
    { t: "Timely filing", c: "rules", at: ["ops-ar", "ins-payers"], p: ["timely filing"],
      d: "The deadline for sending a claim, counted from the date of service. It is one year for traditional Medicare and often 90 to 180 days for commercial plans. A late claim is denied with reason code 29 and cannot be billed to the patient, so the 277CA acceptance is kept as proof." },
    { t: "No Surprises Act", x: "NSA", c: "rules", at: ["step-02"], k: ["NSA"], p: ["No Surprises Act"],
      d: "A federal law in effect since 2022 that protects patients from surprise out-of-network bills for emergency care and for some care at in-network hospitals. It also requires good faith estimates for uninsured and self-pay patients, with a dispute process when the bill exceeds the estimate by $400 or more." },
    { t: "Price transparency", c: "rules", at: ["ins-benchmarks"],
      d: "A CMS rule in effect since 2021 that requires each hospital to publish its standard charges, including the rates negotiated with each payer, in a machine-readable file and to show prices for common shoppable services. A companion rule, Transparency in Coverage, requires health plans to publish their negotiated rates." },
    { t: "Transparency in Coverage PUF", x: "PUF is a public use file", c: "rules", at: ["ins-benchmarks", "ov-data"], k: ["PUF", "TiC"],
      d: "A CMS file that reports, for each insurer selling plans on HealthCare.gov, how many in-network claims it received and denied. This app uses it as an outside benchmark for commercial denial rates." },
    { t: "CMS-0057-F", x: "The Interoperability and Prior Authorization final rule", c: "rules", at: ["ov-what", "ops-auth"], k: ["CMS-0057-F"],
      d: "A 2024 CMS rule for Medicare Advantage, Medicaid and marketplace plans. From 2026 the Medicare Advantage and Medicaid plans must decide urgent prior authorization requests within 72 hours and standard ones within seven days, all must give a specific reason for a denial, and from 2027 they must offer FHIR APIs for authorization." },
    { t: "IPPS", x: "Inpatient prospective payment system", c: "rules", at: ["ov-data"], k: ["IPPS"],
      d: "Medicare's method for paying inpatient stays, a set amount per stay by MS-DRG adjusted for local wages, teaching and low-income patients, with extra payment for extremely costly cases. CMS publishes each year's DRG weights and typical stays in its Table 5." },

    // Epic systems and terms
    { t: "Epic", c: "epic", at: ["ov-data"],
      d: "The electronic health record used by many large US health systems, including Contoso Health. Its scheduling, clinical and billing applications share one database, so a registration error and the denial it causes can be traced on the same account." },
    { t: "Clarity", c: "epic", at: ["ov-data", "ov-reports"], k: [{ re: "(?<=Epic )Clarity|Clarity(?= (?:tables|SQL|and Caboodle))", key: "Clarity" }],
      d: "Epic's reporting database, a relational copy of the live system refreshed each night, which analysts query with SQL. The data behind this app follows Clarity's tables." },
    { t: "Caboodle", c: "epic", at: ["ov-fabric"], k: ["Caboodle"],
      d: "Epic's data warehouse, built from Clarity and other sources into a model designed for reporting. Fabric can bring it into OneLake with mirroring or shortcuts." },
    { t: "Cogito", c: "epic", at: ["ov-reports"], k: ["Cogito"],
      d: "Epic's name for its analytics and reporting tools as a whole, including Clarity, Caboodle, Reporting Workbench, Radar and SlicerDicer." },
    { t: "Resolute", c: "epic", at: ["ops-queues"], k: ["Resolute"],
      d: "Epic's billing applications, Resolute Hospital Billing for facility claims and Resolute Professional Billing for doctors' claims. Work queues, claim edits and payment posting live there." },
    { t: "Reporting Workbench", c: "epic", at: ["ov-reports"], p: ["Reporting Workbench"],
      d: "Epic's tool for running list reports inside the application, such as accounts waiting for coding. Teams often export the lists to Excel to keep their own logs." },
    { t: "Radar", c: "epic", at: ["ov-reports"], k: [{ re: "Radar(?= dashboard)", key: "Radar" }],
      d: "Epic's dashboards, built from metric and report components that users see on their home screen." },
    { t: "SlicerDicer", c: "epic", at: ["ov-reports"], k: ["SlicerDicer"],
      d: "Epic's self-service tool for counting and filtering patients and visits without writing a query." },
    { t: "Work queue", x: "WQ", c: "epic", at: ["ops-today", "ops-queues"], k: ["WQ"], p: ["work queue", "work queues"],
      d: "An Epic list of accounts, claims or denials that need a person's action, filled by rules and owned by a team. This app ranks the items from all its queues in one list by expected value." },
    { t: "HAR", x: "Hospital account record", c: "epic", at: ["ops-today", "step-01"], k: ["HAR", "HARs"],
      d: "Epic's billing account for one hospital visit or stay. It gathers every charge, the coverage and the payments, and is billed as one claim. A series of recurring visits, such as chemotherapy, can share one HAR." },
    { t: "HB", x: "Hospital billing", c: "epic", at: ["ops-queues"], k: ["HB"],
      d: "The facility side of the bill, with the hospital's charges for rooms, nursing, equipment, drugs and supplies, sent on the UB-04 or 837I. In Epic it is Resolute Hospital Billing." },
    { t: "PB", x: "Professional billing", c: "epic", at: ["ins-midcycle"], k: ["PB"],
      d: "The doctors' side of the bill, with the fees for the physician's work, sent on the CMS-1500 or 837P. A surgery produces both an HB and a PB claim." },

    // Analytics and prediction
    { t: "ML", x: "Machine learning", c: "analytics", at: ["int-models"], k: ["ML"],
      d: "Statistical models that learn patterns from past data to predict an outcome, such as whether a claim will be denied. This app's models are trained on history and checked on later data they never saw." },
    { t: "Gradient-boosted trees", c: "analytics", at: ["int-models", "int-prevent"],
      d: "A machine learning method that adds up many small decision trees, each correcting the errors of the ones before. It works well on tables of claims and drives the denial risk, appeal and propensity models here." },
    { t: "Denial risk score", c: "analytics", at: ["int-prevent", "read"],
      d: "The model's estimate, from 0% to 100%, that a claim will be denied the first time the payer processes it, with the likely reason and a fix to try. Claims scored 35% or more count as high risk in this app." },
    { t: "AUC", x: "Area under the ROC curve", c: "analytics", at: ["int-models", "int-prevent"], k: ["AUC"],
      d: "The chance that a model scores a randomly chosen denied claim above a randomly chosen paid one. 0.5 is a coin toss and 1.0 is perfect; around 0.8 is useful for ranking work." },
    { t: "Calibration", c: "analytics", at: ["int-prevent"],
      d: "Whether predicted chances come true at the stated rate. Of claims scored 20%, about 20% should be denied. A calibrated score can be multiplied by dollars to give dollars at risk." },
    { t: "Lift", x: "Top-decile capture", c: "analytics", at: ["int-prevent"],
      d: "How many more denials a model finds than picking claims at random. If the riskiest tenth of claims holds 40% of denials, working that tenth first finds four times as many as a random tenth." },
    { t: "Permutation importance", c: "analytics", at: ["int-prevent"],
      d: "How much a model's accuracy drops when the values of one input are shuffled. A large drop means the model relies on that input, such as the procedure or the payer's recent denial rate." },
    { t: "P10, P50, P90", x: "The 10th, 50th and 90th percentiles", c: "analytics", at: ["int-cash", "ov-predict"], k: ["P10", "P50", "P90", "P10s", "P90s"],
      d: "Points in a forecast's range. Actual cash should fall below the P10 about one week in ten and above the P90 about one week in ten; the P50 is the middle estimate, and the shaded band runs from P10 to P90." },
    { t: "Monte Carlo simulation", c: "analytics", at: ["int-cash"],
      d: "Running a model many times with random draws to see the range of outcomes. The cash forecast simulates every open claim's payment date hundreds of times, and the spread of the runs gives P10, P50 and P90." },
    { t: "Backtest", c: "analytics", at: ["int-cash"],
      d: "Running a forecast as if from a past date, with only what was known then, and comparing it with what happened. It shows how far to trust the forecast made today." },
    { t: "MAPE", x: "Mean absolute percentage error", c: "analytics", at: ["int-cash", "int-models"], k: ["MAPE"],
      d: "The average size of a forecast's misses as a share of the actual value, whether high or low. A 5% MAPE on weekly cash means a typical week was off by 5%." },
    { t: "Propensity to pay", c: "analytics", at: ["int-propensity", "ops-patient"], p: ["propensity to pay"],
      d: "A score for each patient balance that gives the chance the patient pays at least half of it. High scores get a payment link, middle scores a payment plan offer and low scores a financial assistance screen, before the account ages into bad debt." },
    { t: "Expected value and priority", c: "analytics", at: ["ops-today", "read"],
      d: "Expected value is the dollars at stake times the chance that working an item brings them in. Priority raises it by 25% when the deadline is within 21 days and by 60% within seven days, and the work lists are sorted by priority." },
    { t: "Early warning", x: "The weekly shift test", c: "analytics", at: ["int-warnings", "ov-predict"],
      d: "A weekly statistical test of each payer's, hospital's and service line's denial rate against its own 26-week baseline. It fires when the last five weeks run clearly above the baseline, typically weeks before a monthly report would show the change." },

    // Microsoft Fabric and this app
    { t: "Microsoft Fabric", c: "fabric", at: ["ov-fabric"],
      d: "Microsoft's analytics platform combines data engineering, data science, real-time analytics and Power BI. It can host this dashboard as a protected Fabric app." },
    { t: "OneLake", c: "fabric", at: ["ov-fabric"], k: ["OneLake"],
      d: "Fabric's single data lake for the whole organization. Lakehouses and warehouses store their tables there in the open Delta Parquet format, so notebooks, SQL and the semantic model read the same copy." },
    { t: "Lakehouse", c: "fabric", at: ["ov-fabric"],
      d: "A Fabric item that holds tables and files in OneLake, queried with Spark or SQL. The Bronze, Silver and Gold layers of this solution are lakehouses." },
    { t: "Bronze, Silver and Gold", x: "Medallion layers", c: "fabric", at: ["ov-fabric"],
      d: "Stages of refinement. Bronze holds source data as it arrived, Silver holds cleaned and joined tables such as accounts and remittances, and Gold holds the star schema and measures that reports read." },
    { t: "Shortcut and mirroring", c: "fabric", at: ["ov-fabric"],
      d: "Two ways to bring data into OneLake. A shortcut points to data where it already lives; mirroring keeps a near real-time copy of an operational database, such as Epic's reporting database." },
    { t: "Semantic model", x: "Formerly a Power BI dataset", c: "fabric", at: ["ov-fabric"], p: ["semantic model"],
      d: "A layer of tables, relationships and measures that can define each KPI once for many reports. This demo computes its revenue cycle KPIs in Python." },
    { t: "Direct Lake", c: "fabric", at: ["ov-fabric", "int-models"], p: ["Direct Lake"],
      d: "A semantic model mode that reads the Delta tables in OneLake directly, so reports show new data without an import refresh or queries against the source system." },
    { t: "Notebook", c: "fabric", at: ["int-models"],
      d: "A Fabric item for Python, Spark or SQL code that prepares data and trains and scores models. Here the denial, appeal and propensity models train during the local build." },
    { t: "MLflow", c: "fabric", at: ["int-models"], k: ["MLflow"],
      d: "An open-source tool built into Fabric that records each training run's settings and accuracy and keeps a registry of model versions. A new version goes live only after review, and earlier ones stay available." },
    { t: "PREDICT", c: "fabric", at: ["int-models", "ov-fabric"], k: ["PREDICT"],
      d: "Fabric's function for scoring a table with a registered MLflow model. A production notebook could run it nightly to refresh the scores." },
    { t: "Real-Time Intelligence", c: "fabric", at: ["ov-fabric"], p: ["Real-Time Intelligence"],
      d: "The Fabric workload for streaming and event data, such as remittances arriving through the day, with alerts that fire as the data lands." },
    { t: "Activator", c: "fabric", at: ["ov-fabric", "int-models"], k: ["Activator"],
      d: "A Fabric tool that watches data for a condition, such as a payer's denial rate crossing a threshold, and starts an action like a Teams message or a Power Automate flow." },
    { t: "Fabric data agent", c: "fabric", at: ["ov-fabric"],
      d: "A Fabric item that answers typed questions over chosen tables and semantic models, another way to ask the same governed data." },
    { t: "Power BI", c: "fabric", at: ["ov-fabric", "reports"],
      d: "Microsoft's reporting tool, part of Fabric. Finance teams can use the same semantic model in Power BI and Excel." },
    { t: "SSRS", x: "SQL Server Reporting Services", c: "fabric", at: ["ov-reports", "reports"], k: ["SSRS"],
      d: "Microsoft's server for paginated reports, fixed-layout reports made to print or export, often written against Epic Clarity. Power BI paginated reports in Fabric serve the same purpose." },
    { t: "Rayfin", x: "Fabric apps", c: "fabric", at: ["ov-fabric"], k: ["Rayfin"],
      d: "Project Rayfin, the toolkit for building Fabric apps. This dashboard can be hosted in a workspace with Fabric sign-in." },
    { t: "Copilot", x: "GitHub Copilot", c: "fabric", at: ["ask"],
      d: "The AI assistant in the Ask tab and Quick chat. It answers questions over the same data as the dashboard, draws charts and can draft an appeal letter for a person to review." },
    { t: "Azure Container Apps", x: "The Copilot relay", c: "fabric", at: ["ov-fabric"],
      d: "An Azure service that runs containers without managing servers. Here it hosts the relay between the Fabric app and GitHub Copilot, and it scales down to zero when no one is asking." },
    { t: "DuckDB", c: "fabric", at: ["ov-fabric"], k: ["DuckDB"],
      d: "An analytical database that runs inside an application. Copilot and Explore query the tables locally or through the optional shared relay." },
    { t: "Synthetic data", x: "Synthea and the simulated revenue cycle", c: "fabric", at: ["ov-data", "read"],
      d: "Made-up records that behave like real ones. Contoso's patients come from Synthea, an open-source patient simulator, and the accounts, claims and payments are simulated on top; payer names are real, and their rates and behavior here are invented." },
  );

  // --- reason codes, drug codes, the worked example and the payer types ------------------------------------------------
  // Group codes and claim adjustment reason codes, in short (the X12 code list has the official wording).
  const GROUP = {
    CO: "CO, contractual obligation, means the hospital absorbs the amount and cannot bill the patient for it.",
    PR: "PR, patient responsibility, means the amount moves to the patient's bill.",
    OA: "OA is an other adjustment, neither the hospital's nor the patient's.",
    PI: "PI is a reduction the payer made on its own initiative.",
  };
  const CARC = {
    1: ["Deductible", "The patient's deductible for the year."],
    2: ["Coinsurance", "The patient's coinsurance, a percentage of the allowed amount."],
    3: ["Copay", "The patient's copay, a fixed amount set by the plan."],
    4: ["Modifier missing or wrong", "The procedure code needs a modifier it lacks, or the modifier used does not fit the code."],
    11: ["Diagnosis does not support the procedure", "The diagnosis codes on the claim do not justify the procedure billed."],
    16: ["Information missing", "The claim lacks information or has a billing error, and is fixed and sent again as a corrected claim."],
    18: ["Duplicate claim", "The payer already has this claim or service; the original is checked and the duplicate voided."],
    22: ["Another payer may be primary", "Coordination of benefits says another plan should pay first."],
    27: ["Coverage had ended", "The date of service falls after the patient's coverage ended, usually a registration or eligibility miss."],
    29: ["Filed too late", "The claim reached the payer after its timely filing limit."],
    31: ["Patient not found as a member", "The payer cannot match the patient to a member, often because of a wrong member ID or date of birth."],
    45: ["Contractual adjustment", "Charges above the contract's allowed amount, written off as the contractual allowance on almost every paid claim."],
    50: ["Not medically necessary", "The payer judged the service not medically necessary under its policy. In this app it also marks inpatient stays the payer would pay only as observation."],
    96: ["Service not covered", "The patient's plan does not cover this service."],
    97: ["Included in another service", "The payer counts the service as part of another one it already paid, a bundling denial."],
    109: ["Send to another payer", "This payer is the wrong one for the service; the claim goes to the correct payer."],
    151: ["More services than the policy allows", "The payer says the records do not support this many services or this frequency."],
    167: ["Diagnosis not covered", "The plan does not cover care for this diagnosis."],
    197: ["No prior authorization", "The service needed the payer's approval in advance and none was on file."],
    198: ["Authorization exceeded", "The service went beyond what the approval covered, such as more days or visits."],
    236: ["Code pair not allowed together", "The procedure, or its modifier, cannot be billed with another procedure on the same day under NCCI."],
    252: ["Records or attachment needed", "The payer wants documents, such as the medical record, before it decides."],
    B7: ["Provider not enrolled", "The doctor was not enrolled or certified with the payer on the date of service."],
  };
  // HCPCS Level II codes that appear in the work lists.
  const HCPCS = {
    J9271: "Pembrolizumab, an immunotherapy drug for many cancers, billed per 1 mg.",
    J9312: "Rituximab, an infused drug for lymphoma and some autoimmune diseases, billed per 10 mg.",
    J1745: "Infliximab, an infused drug for Crohn's disease and arthritis, billed per 10 mg.",
    J2506: "Pegfilgrastim, an injection that raises white blood cells after chemotherapy, billed per 0.5 mg.",
    J9035: "Bevacizumab, an infused cancer drug, billed per 10 mg.",
    J0897: "Denosumab, an injection for bone loss and for cancer that has spread to bone, billed per 1 mg.",
    G0378: "Hospital observation care, billed per hour.",
    G0463: "A hospital outpatient clinic visit: the facility's fee for the visit.",
  };

  // The worked example. Round, illustrative amounts; the codes and rules are real.
  const STEPS = [
    { day: "30 days before", title: "Scheduling and registration", money: "$18,000", cap: "expected under the contract, estimated at booking", at: ["ops-auth", "ins-access"],
      text: ["The surgeon's office books the surgery a month ahead. Patient access registers Ruth with her address, her plan and member ID from her insurance card, and the person responsible for the bill. Epic opens a hospital account record (HAR) that will collect every charge for the stay, and the contract model estimates what the stay will pay."] },
    { day: "29 days before", title: "The insurance check, or eligibility", money: "$1,500", cap: "Ruth's copay, given to her as an estimate", at: ["ins-access", "ops-queues"],
      text: ["An electronic eligibility check, an X12 270 and 271, confirms that Ruth's plan is active on the surgery date, that the hospital and surgeon are in its network and what she will owe. Her plan charges a fixed $1,500 copay for a hospital stay, so patient access gives her an estimate for that amount. A wrong member ID or an ended plan found here costs a phone call; found after the claim, it costs a denial."] },
    { day: "21 to 14 days before", title: "Prior authorization", money: "$18,000", cap: "at risk without the approval", at: ["ops-auth", "ins-denials"],
      text: ["Ruth's plan approves knee replacements in advance. The authorization team sends the request through the plan's portal, or as an X12 278, with the surgeon's notes, the X-rays and the treatments she has already tried. A week later the plan approves the surgery and issues an authorization number, which goes on the claim. Without it the plan would deny the whole claim with reason code CO-197."] },
    { day: "Day 0 to day 2", title: "The stay and the documentation", money: "$0", cap: "billed so far", at: ["int-integrity", "ins-midcycle"],
      text: ["Ruth has surgery on a Monday and goes home on Wednesday, after two midnights in the hospital. The surgeon admits her as an inpatient because her sleep apnea needs monitoring overnight after anesthesia, and writes that reason in the record. The anesthesiologist, nurses and physical therapists add their notes, and a CDI nurse reads the chart during the stay and asks the surgeon to clarify one vague diagnosis."] },
    { day: "Day 3", title: "Coding and the DRG", money: "$18,000", cap: "set by MS-DRG 470", at: ["ins-midcycle", "ops-dnfb", "int-backlog"],
      text: ["An HIM coder reads the finished record and assigns ICD-10-CM M17.11 for osteoarthritis of the right knee, ICD-10-PCS 0SRC0J9 for the cemented knee replacement and codes for her sleep apnea and other conditions. Software groups the stay into MS-DRG 470, major hip and knee joint replacement without MCC, and her plan's contract pays a fixed $18,000 for that DRG. A documented major complication would have moved her to MS-DRG 469, which pays more."] },
    { day: "Day 0 to day 4", title: "Charges and the chargemaster", money: "$50,000", cap: "gross charges at list price", at: ["int-integrity", "ins-revenue"],
      text: ["Every service during the stay posted a charge at its chargemaster price, including two days of room and nursing care, operating room time, the implant, anesthesia, drugs, physical therapy and lab tests. Together they come to $50,000 of gross charges. The account waits a few days in bill hold so late charges can post, and until the claim goes out it counts in DNFB."] },
    { day: "Day 5", title: "The claim and the clearinghouse", money: "$50,000", cap: "billed to the plan", at: ["ops-queues", "int-prevent"],
      text: ["Billing builds the claim, a UB-04 sent electronically as an X12 837I, with the codes, the charges and the authorization number. Claim edits check it first, then the clearinghouse checks the format and forwards it to the plan. A 999 confirms the file could be read and a 277CA confirms the plan accepted the claim; the 277CA is also the proof that it was filed on time."] },
    { day: "Day 30", title: "The payer's decision", money: "$18,000", cap: "allowed, after a $32,000 contractual allowance", at: ["ins-revenue", "ins-payers"],
      text: ["The plan prices the claim by its contract. The allowed amount is $18,000, and the $32,000 difference from the charges is the contractual allowance, which the hospital agreed to and writes off.",
        "Of the $18,000, the plan assigns Ruth her $1,500 copay, a fixed amount per stay. Other plans use a deductible, which the patient pays each year before the plan pays anything, and coinsurance, a share such as 20% of the rest. The plan's part is $16,500."] },
    { day: "Day 30 to day 70", title: "A denial and the appeal", money: "$16,500", cap: "denied on day 30, paid on day 70", at: ["ins-denials", "ops-denials", "int-warnings"],
      text: ["The first remittance pays nothing. It carries reason code CO-50, because the plan says Ruth's stay should have been billed as observation, which pays far less than an inpatient stay.",
        "The denial lands in the clinical appeals work queue. A utilization review nurse and a physician advisor appeal with the surgeon's note and the two-midnight rule, which Medicare Advantage plans must follow, and ask for a peer-to-peer call with the plan's medical director. Forty days after the denial the plan overturns it."] },
    { day: "Day 70", title: "Payment posting and the remittance", money: "$16,500", cap: "posted with the $32,000 adjustment", at: ["int-underpay", "int-cash", "ins-payers"],
      text: ["The plan pays $16,500 by EFT and sends a new X12 835 remittance. Payment posting matches the two and records three lines on the account, the $16,500 payment, the $32,000 contractual adjustment (CO-45) and Ruth's $1,500 copay (PR-3), which moves to her side of the account. The contract model checks the payment; had the plan paid $15,900, the $600 gap would be an underpayment for managed care to dispute."] },
    { day: "Day 75 to day 195", title: "The patient statement and a payment plan", money: "$1,000", cap: "billed to Ruth after $500 at check-in", at: ["ins-patient", "ops-patient", "int-propensity"],
      text: ["Ruth paid $500 of her estimate at check-in, a point-of-service collection. After the plan pays she receives a statement for the remaining $1,000, which matches the explanation of benefits her plan sent her. She sets up a payment plan of $250 a month, and her last payment arrives 195 days after the surgery."] },
    { day: "After about 120 days", title: "When a balance goes unpaid", money: "$1,000", cap: "charity care or bad debt if unpaid", at: ["int-propensity", "ins-patient", "ins-benchmarks"],
      text: ["Had Ruth stopped paying, the hospital would first check whether she qualifies for financial assistance; if she does, the balance is written off as charity care. If she can pay and does not, the balance is written off as bad debt after several statements, usually around 120 days, and may go to a collection agency. The propensity model starts this sorting at the first statement."] },
  ];

  // Payer types for "Who pays"; cls matches fin_class in RCM_DATA.
  const PAYER_TYPES = [
    { cls: "Commercial", t: "Commercial plans", x: "Employer and individual coverage", at: ["ins-payers"],
      text: (names) => [`${names || "Private insurers"} sell these plans, mostly through employers. Each negotiates its rates with the hospital, and they are the highest the hospital receives, but every insurer keeps its own authorization lists, filing limits and appeal steps.`,
        "The plan type changes what the patient owes. An HMO covers care in its network, usually with referrals; a PPO also pays part of out-of-network care; an HDHP has a deductible of at least $1,700 for one person in 2026, so its members owe more of each bill."] },
    { cls: "Medicare", t: "Traditional Medicare", x: "The federal program, paying hospitals directly", at: ["ins-payers"],
      text: () => ["The federal program for people 65 and older and some younger people with disabilities, run by CMS through regional contractors. It pays set rates adjusted for each hospital, a fixed amount per inpatient stay by MS-DRG, asks for prior authorization for few services and pays most clean claims within a month. Claims must be filed within a year of the service."] },
    { cls: "Medicare Advantage", t: "Medicare Advantage", x: "Private plans paid by Medicare", at: ["int-warnings", "ins-payers"],
      text: () => ["Private plans that Medicare pays to cover its members. In 2026, 55% of eligible Medicare beneficiaries were enrolled in one. Contracts often pay close to Medicare's rates, but the plans add networks, prior authorization and their own reviews of hospital stays, so they deny more claims and pay later.",
        "The costliest of their denials are often level-of-care denials, which pay an inpatient stay at the lower observation rate. Since 2024 the plans must follow Medicare's two-midnight rule, the main ground for an appeal."] },
    { cls: "Medicaid", t: "Medicaid", x: "The federal and state program for low incomes", at: ["ins-payers"],
      text: () => ["The program for people with low incomes, paid for by the federal government and the state; in Massachusetts it is called MassHealth. It pays the lowest rates of the main payers, and coverage can start and stop during the year, so eligibility is checked at every visit."] },
    { cls: "Managed Medicaid", t: "Managed Medicaid", x: "Medicaid through a private plan", at: ["ins-payers"],
      text: () => ["Medicaid run by private insurers under contract with the state, such as UnitedHealthcare Community Plan. Most Medicaid members are in these plans, which pay close to Medicaid rates and add their own authorization and claim rules."] },
    { cls: "Workers' comp", t: "Workers' compensation", x: "Work injuries", at: ["ins-payers"],
      text: () => ["The employer's insurer pays for work injuries, usually at a state fee schedule. Claims need the employer and the injury claim number, and payment waits until the insurer accepts that the injury happened at work."] },
    { cls: "Self-pay", t: "Self-pay", x: "Uninsured patients and patient balances", at: ["ins-patient", "ops-patient"],
      text: () => ["Patients without insurance, and the balances insured patients owe after their plan pays. Uninsured patients are offered a discount, a good faith estimate before planned care and screening for Medicaid and financial assistance; what remains is collected at the visit, by statement or through a payment plan."] },
    { cls: null, t: "Secondary insurance", x: "And coordination of benefits", at: ["ins-ar", "ins-denials"],
      text: () => ["Some patients have two plans, such as Medicare with a Medigap or Medicaid plan, or coverage through two jobs in one family. Coordination of benefits rules decide which plan pays first. The second plan is billed after the first one's remittance arrives, and billing them in the wrong order brings a denial with reason code CO-22."] },
  ];

  // --- index and lookup --------------------------------------------------------------------------------------------------
  const DATA = () => (window.RCM && window.RCM.DATA) || window.RCM_DATA || {};
  const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
  const ENTRIES = G.map((g) => Object.assign({ id: slug(g.t) }, g));
  const BY_ID = new Map(ENTRIES.map((e) => [e.id, e]));
  const defText = (d) => (typeof d === "function" ? d(DATA()) : d || "");
  const TOK = new Map();     // exact token -> { e, o, not }
  const REX = [];            // tokens given as a regex: { src, test, key, e, o }
  const PHR = new Map();     // lower-case phrase -> entry
  const ALIAS = new Map();   // lower-case term, token key or phrase -> { e, o, key }
  ENTRIES.forEach((e) => {
    ALIAS.set(e.t.toLowerCase(), { e, o: null });
    (e.k || []).forEach((k) => {
      const o = typeof k === "string" ? { k } : k;
      const own = o.x || o.d ? o : null, key = o.key || o.k;
      if (o.re) REX.push({ src: o.re, test: o.test ? new RegExp(o.test) : null, key, e, o: own });
      else TOK.set(o.k, { e, o: own, not: o.not || "" });
      if (!ALIAS.has(key.toLowerCase())) ALIAS.set(key.toLowerCase(), { e, o: own, key });
    });
    (e.p || []).forEach((p) => { PHR.set(p.toLowerCase(), e); if (!ALIAS.has(p.toLowerCase())) ALIAS.set(p.toLowerCase(), { e, o: null }); });
  });
  // Codes whose meaning comes from the data or from the tables above: reason codes, work queues, drug codes.
  const DYN = [
    { src: "(?:CO|PR|OA|PI)-(?:\\d{1,3}|[A-Z]\\d{1,2})", fn: carcDef },
    { src: "WQ\\d{3}", fn: wqDef },
    { src: "[JG]\\d{4}", fn: hcpcsDef },
  ];
  DYN.forEach((d) => { d.test = new RegExp(`^(?:${d.src})$`); });
  let FAC = null;
  function facilities() {
    if (!FAC) { FAC = new Map(); (((DATA().meta || {}).facilities) || []).forEach((f) => FAC.set(f.code, f)); }
    return FAC;
  }

  function entryDef(e, o, head) {
    const cat = CAT[e.c];
    // an abbreviation of a spelled-out entry ("MA" for Medicare Advantage) shows the entry's name as its expansion
    const spelled = !o && head && head !== e.t && /[a-z]{2}/.test(e.t) && !/,| and /.test(e.t) && !e.t.startsWith(head);
    return { key: head || e.t, term: head || e.t, expansion: (o && o.x) || (spelled ? e.t : e.x) || "", definition: defText((o && o.d) || e.d),
      category: cat ? cat.label : "", id: e.id, at: e.at || [], dk: o ? `${e.id}:${head}` : e.id };
  }
  function carcDef(s) {
    const [g, code] = s.split("-"), c = CARC[code], e = BY_ID.get("reason-codes-in-this-data");
    return { key: s, term: s, expansion: c ? c[0] : `Reason code ${code}`, definition: `${c ? `${c[1]} ` : ""}${GROUP[g] || ""}`.trim(),
      category: CAT.denials.label, id: e.id, at: e.at, dk: s };
  }
  function wqDef(s) {
    const q = (((DATA().work || {}).queues) || []).find((x) => x.wq_id === s), e = BY_ID.get("work-queue");
    return { key: s, term: s, expansion: q ? q.queue : "Work queue",
      definition: q ? `An Epic work queue owned by ${q.team}. It holds ${R().num(q.items)} open items worth ${R().usd(q.amount)} today, ranked on Operational Intelligence against every other queue by expected value.` : defText(e.d),
      category: CAT.epic.label, id: e.id, at: ["ops-queues"], dk: s };
  }
  function hcpcsDef(s) {
    const e = BY_ID.get("hcpcs"), drug = s[0] === "J";
    return { key: s, term: s, expansion: drug ? "HCPCS Level II drug code" : "HCPCS Level II code",
      definition: `${HCPCS[s] ? `${HCPCS[s]} ` : ""}${drug ? "J-codes bill injected and infused drugs by dose, and the costly ones usually need prior authorization." : "Level II codes cover drugs, supplies and some hospital services."}`,
      category: CAT.codes.label, id: e.id, at: e.at, dk: s };
  }
  function facDef(f) {
    const n = facilities().size;
    return { key: f.code, term: f.code, expansion: f.name, definition: `${f.kind} in ${f.city}, one of Contoso Health's ${WORDS[n] || n} hospitals.`,
      category: CAT.care.label, id: "hospital-codes", at: ["ins-midcycle"], dk: f.code };
  }

  // define("DNFB"), define("CO-197"), define("level of care"): the definition shown on hover, or null.
  const CACHE = new Map();
  function define(term) {
    if (term == null) return null;
    const s = String(term).trim();
    if (!s) return null;
    if (CACHE.has(s)) return CACHE.get(s);
    let out = null;
    const t = TOK.get(s), f = facilities().get(s), dyn = DYN.find((d) => d.test.test(s)), rx = REX.find((r) => r.key === s || (r.test && r.test.test(s)));
    if (t) out = entryDef(t.e, t.o, s);
    else if (f) out = facDef(f);
    else if (dyn) out = dyn.fn(s);
    else if (rx) out = entryDef(rx.e, rx.o, rx.key);
    else {
      const a = ALIAS.get(s.toLowerCase()), e = BY_ID.get(s) || BY_ID.get(slug(s));
      if (a) out = entryDef(a.e, a.o, a.o ? a.key : null);
      else if (e) out = entryDef(e, null, null);
    }
    CACHE.set(s, out);
    return out;
  }

  // One case-sensitive regex for abbreviations and codes (whole words only) and one for phrases, built on first use.
  let TOKEN_RX = null, PHRASE_RX = null;
  function buildRx() {
    if (TOKEN_RX) return;
    const toks = [...TOK.keys(), ...facilities().keys()].sort((a, b) => b.length - a.length)
      .map((k) => { const t = TOK.get(k); return reEsc(k) + (t && t.not ? `(?!${reEsc(t.not)})` : ""); });
    const parts = REX.map((r) => `(${r.src})`).concat(DYN.map((d) => `(${d.src})`), [`(${toks.join("|")})`]);
    TOKEN_RX = new RegExp(`(?<![A-Za-z0-9_])(?:${parts.join("|")})(?![A-Za-z0-9_])`, "g");
    const ph = [...PHR.keys()].sort((a, b) => b.length - a.length).map(reEsc);
    PHRASE_RX = new RegExp(`(?<![A-Za-z0-9_])(?:${ph.join("|")})(?![A-Za-z0-9_])`, "gi");
  }
  const matchKey = (m) => { for (let i = 0; i < REX.length; i++) if (m[i + 1] !== undefined) return REX[i].key; return m[0]; };
  function scan(text) {
    const out = [];
    let m;
    TOKEN_RX.lastIndex = 0;
    while ((m = TOKEN_RX.exec(text))) { const key = matchKey(m), def = define(key); if (def) out.push({ i: m.index, s: m[0], key, def }); }
    PHRASE_RX.lastIndex = 0;
    while ((m = PHRASE_RX.exec(text))) { const key = m[0].toLowerCase(), def = define(key); if (def) out.push({ i: m.index, s: m[0], key, def }); }
    if (out.length < 2) return out;
    out.sort((a, b) => a.i - b.i || b.s.length - a.s.length);
    const res = [];
    let end = -1;
    out.forEach((h) => { if (h.i >= end) { res.push(h); end = h.i + h.s.length; } });
    return res;
  }

  // --- annotate: wrap the first mention of each term per paragraph-level element ----------------------------------------
  const BLOCK_TAGS = new Set(["P", "LI", "H1", "H2", "H3", "H4", "H5", "DT", "DD", "TD", "TH", "FIGCAPTION", "BLOCKQUOTE", "CAPTION"]);
  // A KPI strip counts as one block, so a term such as FYTD is underlined in the first tile that uses it.
  const BLOCK_CLASSES = ["lede", "sub", "kpis", "pain-text", "q-toc-title", "fd-viz-title", "ins-val-note", "acct-pred-n", "acct-note"];
  const SKIP_TAGS = new Set(["BUTTON", "A", "INPUT", "TEXTAREA", "SELECT", "OPTION", "CODE", "PRE", "KBD", "SAMP", "SCRIPT", "STYLE", "ABBR", "LABEL", "CANVAS", "IFRAME", "TEMPLATE", "NOSCRIPT", "MARK"]);
  // clinical text in the account drawer (notes, diagnoses, lab results) is left as written
  const SKIP_CLASSES = ["mono", "tooltip", "kpi-value", "chapter-tag", "chapter-pill", "legend-inline", "gl-nav", "acct-doc", "acct-dx", "acct-labs", "acct-supp"];
  const BLOCK_SEL = `p, li, h1, h2, h3, h4, h5, dt, dd, td, th, figcaption, blockquote, caption, ${BLOCK_CLASSES.map((c) => `.${c}`).join(", ")}`;
  const SKIP_SEL = `svg, button, a, input, textarea, select, code, pre, kbd, samp, abbr, label, mark, [data-no-gloss], [title], [contenteditable], ${SKIP_CLASSES.map((c) => `.${c}`).join(", ")}`;
  // Keyboard users get one tab stop per term in each of these areas, and none in table cells.
  const SCOPE_SEL = ".chapter, .doc-sec, .finding, .findings, .hero, .kpis, .q-rail, .gl-part, .acct-body, .acct-drawer, main";

  function isBlock(el) {
    if (BLOCK_TAGS.has(el.tagName)) return true;
    const cl = el.classList;
    if (!cl || !cl.length) return false;
    for (let i = 0; i < BLOCK_CLASSES.length; i++) if (cl.contains(BLOCK_CLASSES[i])) return true;
    return false;
  }
  function skipEl(el) {
    if (SKIP_TAGS.has(el.tagName) || el.namespaceURI === SVG_NS) return true;
    if (el.hasAttribute("data-no-gloss") || el.hasAttribute("title") || el.hasAttribute("contenteditable")) return true;
    const cl = el.classList;
    if (cl && cl.length) for (let i = 0; i < SKIP_CLASSES.length; i++) if (cl.contains(SKIP_CLASSES[i])) return true;
    return false;
  }
  const dkOf = (ab) => { const d = define(ab.dataset.term); return d ? d.dk : ab.dataset.term; };
  function wrapHits(node, hits) {
    for (let i = hits.length - 1; i >= 0; i--) {
      const h = hits[i];
      const mid = h.i > 0 ? node.splitText(h.i) : node;
      if (h.s.length < mid.data.length) mid.splitText(h.s.length);
      const ab = document.createElement("abbr");
      ab.className = "gl-term";
      ab.dataset.term = h.key;
      if (h.tab) ab.tabIndex = 0;
      mid.parentNode.replaceChild(ab, mid);
      ab.appendChild(mid);
    }
  }

  const stats = { calls: 0, byView: {}, last: null };
  function annotate(root, internal) {
    if (!root || root.nodeType !== 1 || !root.isConnected) return 0;
    if (root.closest(SKIP_SEL) && !(root.matches && root.matches("main"))) return 0;
    buildRx();
    const t0 = performance.now();
    const startBlock = isBlock(root) ? root : (root.parentElement ? root.parentElement.closest(BLOCK_SEL) : null);
    const seen = new Map(), scopeOf = new Map(), scopeSeen = new Map();
    const mark = (block, dk) => { let s = seen.get(block); if (!s) { s = new Set(); seen.set(block, s); } s.add(dk); };
    if (startBlock && startBlock !== root) startBlock.querySelectorAll("abbr.gl-term").forEach((a) => mark(startBlock, dkOf(a)));
    // walk the tree in document order, skipping excluded subtrees and remembering the paragraph-level element
    const nodes = [root], blocks = [startBlock], jobs = [];
    while (nodes.length) {
      const node = nodes.pop(), block = blocks.pop();
      if (node.nodeType === 3) { if (block && node.data.length > 1) jobs.push(node, block); continue; }
      if (node !== root) {
        if (node.tagName === "ABBR" && node.classList.contains("gl-term")) { if (block) mark(block, dkOf(node)); continue; }
        if (skipEl(node)) continue;
      }
      const b = node !== root && isBlock(node) ? node : block;
      for (let c = node.lastChild; c; c = c.previousSibling) if (c.nodeType === 1 || c.nodeType === 3) { nodes.push(c); blocks.push(b); }
    }
    let wrapped = 0;
    for (let j = 0; j < jobs.length; j += 2) {
      const node = jobs[j], block = jobs[j + 1];
      const hits = scan(node.data);
      if (!hits.length) continue;
      let set = seen.get(block);
      if (!set) { set = new Set(); seen.set(block, set); }
      let scope = scopeOf.get(block);
      if (scope === undefined) { scope = block.closest(SCOPE_SEL); scopeOf.set(block, scope); }
      let ss = scopeSeen.get(scope);
      if (!ss) { ss = new Set(scope ? Array.from(scope.querySelectorAll("abbr.gl-term[tabindex]"), dkOf) : []); scopeSeen.set(scope, ss); }
      // table cells get hover only, so a long work list adds no tab stops between its rows
      const cell = block.tagName === "TD" || block.tagName === "TH", keep = [];
      hits.forEach((h) => {
        if (set.has(h.def.dk)) return;
        set.add(h.def.dk);
        if (!cell && !ss.has(h.def.dk)) { ss.add(h.def.dk); h.tab = true; }
        keep.push(h);
      });
      if (keep.length) { wrapHits(node, keep); wrapped += keep.length; }
    }
    const ms = performance.now() - t0;
    stats.calls += 1;
    stats.last = { root: root.id || root.className || root.tagName, ms: Math.round(ms * 100) / 100, wrapped, texts: jobs.length / 2 };
    if (root.id) stats.byView[root.id] = stats.last;
    // drop the records of this call's own wrapping; keep any change made elsewhere meanwhile
    if (mo) onMutations(mo.takeRecords(), root);
    return wrapped;
  }

  // Rows that a tab redraws after its render (a filter, a sort, the account drawer) are annotated in the next frame.
  let mo = null, raf = 0;
  const pending = new Set();
  function onMutations(recs, except) {
    for (const r of recs) {
      if (r.target.closest && r.target.closest("[data-no-gloss]")) continue;
      for (const n of r.addedNodes) {
        // text set with innerHTML or textContent arrives as text nodes: annotate the element that holds them
        const el = n.nodeType === 3 ? r.target : n;
        if (!el || el.nodeType !== 1 || el.namespaceURI === SVG_NS || el.closest("abbr.gl-term")) continue;
        if (except && except.contains(el)) continue;
        pending.add(el);
      }
    }
    if (pending.size && !raf) raf = requestAnimationFrame(flush);
  }
  function flush() {
    raf = 0;
    const list = Array.from(pending).filter((n) => n.isConnected);
    pending.clear();
    const roots = list.length > 60 ? Array.from(new Set(list.map((n) => n.closest("main, .acct-drawer")).filter(Boolean)))
      : list.filter((n) => !list.some((o) => o !== n && o.contains(n)));
    roots.forEach((n) => { try { annotate(n, true); } catch (e) { console.error(e); } });
  }
  function observe() {
    if (mo || !window.MutationObserver) return;
    mo = new MutationObserver((recs) => onMutations(recs, null));
    document.querySelectorAll("main.view, #acctDrawer").forEach((el) => { if (el.id !== "view-ask") mo.observe(el, { childList: true, subtree: true }); });
  }

  // --- the definition in the app's tooltip, on hover and on keyboard focus ------------------------------------------------
  function tipHtml(def) {
    return `<div class="tt-head">${esc(def.term)}</div>${def.expansion && def.expansion !== def.term ? `<div class="gl-tt-x">${esc(def.expansion)}</div>` : ""}` +
      `<div class="gl-tt-d">${esc(def.definition)}</div><div class="gl-tt-c">${esc(def.category)}</div>`;
  }
  let tip = null;
  function hide() {
    if (!tip) return;
    if (tip.focus) tip.ab.removeAttribute("aria-describedby");
    tip = null;
    R().hideTip();
  }
  function bindTips() {
    document.addEventListener("mouseover", (ev) => {
      const ab = ev.target instanceof Element ? ev.target.closest("abbr.gl-term") : null;
      if (!ab) return;
      const def = define(ab.dataset.term);
      if (!def) return;
      tip = { ab, html: tipHtml(def), focus: false };
      R().showTip(ev, tip.html);
    });
    document.addEventListener("mousemove", (ev) => {
      if (!tip || tip.focus) return;
      if (!tip.ab.isConnected || !(ev.target instanceof Node) || !tip.ab.contains(ev.target)) { hide(); return; }
      R().showTip(ev, tip.html);   // after any tooltip of the cell underneath, so the definition stays on top
    }, { passive: true });
    document.addEventListener("mouseout", (ev) => {
      if (!tip || tip.focus) return;
      if (ev.relatedTarget instanceof Node && tip.ab.contains(ev.relatedTarget)) return;
      if (tip.ab === ev.target || tip.ab.contains(ev.target)) hide();
    });
    document.addEventListener("focusin", (ev) => {
      const ab = ev.target;
      if (!(ab instanceof Element) || !ab.matches("abbr.gl-term") || !ab.matches(":focus-visible")) return;
      const def = define(ab.dataset.term);
      if (!def) return;
      const r = ab.getBoundingClientRect();
      tip = { ab, html: tipHtml(def), focus: true };
      ab.setAttribute("aria-describedby", "tooltip");
      R().showTip({ clientX: r.left, clientY: r.bottom + 2 }, tip.html);
    });
    document.addEventListener("focusout", (ev) => { if (tip && tip.focus && ev.target === tip.ab) hide(); });
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hide(); });
    window.addEventListener("scroll", () => {
      if (!tip || !tip.focus) return;
      const r = tip.ab.getBoundingClientRect();
      R().showTip({ clientX: r.left, clientY: r.bottom + 2 }, tip.html);   // tabbing to a term below the fold scrolls the page
    }, { passive: true });
  }

  // --- the guide on the Overview: HTML ------------------------------------------------------------------------------------
  function place(id) {
    if (PLACES[id]) return PLACES[id];
    const m = /^step-(\d+)$/.exec(id || ""), s = m && STEPS[+m[1] - 1];
    return s ? [`#ov-gl-step-${m[1]}`, `Guide step ${+m[1]}`, s.title] : null;
  }
  const links = (at) => (at || []).map(place).filter(Boolean).map(([href, a, b]) => `<a href="${href}">${esc(a)} · ${esc(b)}</a>`).join(", ");
  const placesText = (at) => (at || []).map(place).filter(Boolean).map(([, a, b]) => `${a} (${b})`).join(", ") || "the Overview";
  const listJoin = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
  const cap1 = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const cmpCode = (a, b) => (isNaN(a) - isNaN(b)) || (+a - +b) || String(a).localeCompare(String(b));
  const byTerm = (a, b) => a.t.localeCompare(b.t, "en", { sensitivity: "base", numeric: true });
  const inCat = (c) => ENTRIES.filter((e) => e.c === c).sort(byTerm);

  function listRows(e) {
    if (e.list === "carc") {
      const used = new Set((((DATA().denials || {}).carc) || []).map((r) => String(r.carc).replace(/L$/, "")));
      ["1", "2", "3", "45"].forEach((c) => used.add(c));
      return Object.keys(CARC).filter((c) => used.has(c)).sort(cmpCode).map((c) => [`${+c >= 1 && +c <= 3 ? "PR" : "CO"}-${c}`, CARC[c][0]]);
    }
    if (e.list === "facilities") return Array.from(facilities().values()).map((f) => [f.code, `${f.name}, ${f.city}`]);
    return [];
  }
  function hay(e) {
    if (!e._hay) {
      const toks = (e.k || []).map((k) => (typeof k === "string" ? k : `${k.key || k.k} ${k.x || ""}`));
      e._hay = [e.t, e.x, defText(e.d), CAT[e.c].label].concat(toks, e.p || [], listRows(e).map((r) => r.join(" "))).join(" \u2022 ").toLowerCase();
    }
    return e._hay;
  }

  function headHtml() {
    const parts = [
      ["ov-gl-stay", "Follow one hospital stay", `${cap1(WORDS[STEPS.length] || String(STEPS.length))} steps from booking to the last payment`],
      ["ov-gl-payers", "Who pays", `${cap1(WORDS[PAYER_TYPES.length] || String(PAYER_TYPES.length))} kinds of payer and Contoso's mix`],
      ["ov-gl-read", "How to read this app", `${readItems().length} conventions and analytics terms`],
      ["ov-gl-terms", "Glossary", `${ENTRIES.length} terms in ${CATS.length} groups, with search`],
    ];
    return `<div class="doc-head">
      <h2 id="ov-gl-h">Hospital finance guide and glossary</h2>
      <p>For readers who know hospitals and are new to their finances. It follows one patient's stay from booking to the last payment, then defines every term and abbreviation the app uses.</p>
      <nav class="gl-nav" aria-label="Parts of the guide"><ol>${parts.map(([id, t, s], i) =>
        `<li><a href="#${id}" data-part="${id}"><b>${i + 1}</b><span>${esc(t)}<small>${esc(s)}</small></span></a></li>`).join("")}</ol></nav>
      <p class="gl-hint">Terms such as <abbr class="gl-term" data-term="DNFB" tabindex="0">DNFB</abbr> have a dotted underline wherever they appear in the app. Point at one, or tab to it, to read its definition.</p>
    </div>`;
  }

  function stepHtml(s, i) {
    const n = pad(i + 1);
    return `<li class="gl-step" id="ov-gl-step-${n}" data-step="${i}">
      <div class="gl-step-when" data-no-gloss><span class="gl-step-n">${n}</span><span class="gl-step-day">${esc(s.day)}</span></div>
      <div class="gl-step-main"><h4 data-no-gloss>${esc(s.title)}</h4>${s.text.map((p) => `<p>${esc(p)}</p>`).join("")}
        <p class="gl-where">Where the app shows it: ${links(s.at)}</p></div>
      <div class="gl-step-money" data-no-gloss><b>${esc(s.money)}</b><span>${esc(s.cap)}</span></div>
    </li>`;
  }
  function stayHtml() {
    return `<div class="gl-part" id="ov-gl-stay">
      <h3 class="gl-part-h"><span class="gl-part-n">1</span>Follow one hospital stay</h3>
      <p class="gl-lead">Ruth is 67 and has a Medicare Advantage HMO plan. Her surgeon books a right knee replacement at Contoso Medical Center. The amounts are round numbers for illustration, and the codes and rules are real.</p>
      ${R().fig({ cls: "gl-fig", eyebrow: "Fig A · Ruth's knee replacement, illustrative amounts", title: "Of the $50,000 billed, the contract allows $18,000; the plan pays $16,500 after an appeal and Ruth pays $1,500",
        sub: "Each row expands one amount from the row above.", chart: "gl-money" })}
      ${R().fig({ cls: "gl-fig", eyebrow: "Fig B · The same stay, cash collected by day", title: "The last dollar arrives 195 days after surgery, and the denial holds $16,500 back for 40 days",
        sub: "Days from the day of surgery. The orange band is the time the claim spent denied and under appeal.", chart: "gl-time" })}
      <ol class="gl-steps">${STEPS.map(stepHtml).join("")}</ol>
      <p class="gl-after">From booking to the last payment took about seven months. The hospital collected the $18,000 its contract allows on a $50,000 bill; the denial alone held $16,500 back for 40 days and took a nurse's and a doctor's time to overturn.</p>
    </div>`;
  }

  function payerStats() {
    const D = DATA(), ps = D.payers || [], by = {}, ar = {};
    const tot = ps.reduce((s, p) => s + (p.net_revenue || 0), 0) || 1;
    ps.slice().sort((a, b) => (b.net_revenue || 0) - (a.net_revenue || 0)).forEach((p) => {
      const b = by[p.fin_class] || (by[p.fin_class] = { rev: 0, claims: 0, den: 0, dtp: 0, names: [] });
      b.rev += p.net_revenue || 0; b.claims += p.claims || 0;
      b.den += (p.denial_rate || 0) * (p.claims || 0); b.dtp += (p.days_to_pay || 0) * (p.claims || 0);
      b.names.push(p.payer);
    });
    (((D.ar || {}).by_fin_class) || []).forEach((r) => { ar[r.fin_class] = (ar[r.fin_class] || 0) + (r.balance || 0); });
    const sec = ((((D.ar || {}).by_status) || []).find((r) => /secondary/i.test(r.status)) || {}).balance;
    return { by, ar, tot, sec, patient: (D.ar || {}).patient };
  }
  function payerNums(pt, st) {
    const b = pt.cls ? st.by[pt.cls] : null, nums = [];
    const add = (label, plain, bar) => nums.push({ label, plain, bar });
    if (b && b.claims) {
      add("Share of insurer payments", R().pct(b.rev / st.tot, 0), b.rev / st.tot);
      add("Denied the first time", R().pct(b.den / b.claims, 1));
      add("Typical days to pay", String(Math.round(b.dtp / b.claims)));
    }
    if (pt.cls && st.ar[pt.cls] != null) add(pt.cls === "Self-pay" ? "Owed by uninsured patients" : "Owed today", R().usd(st.ar[pt.cls]));
    if (pt.cls === "Self-pay" && st.patient) add("Owed by all patients", R().usd(st.patient));
    if (!pt.cls && st.sec) add("Waiting on a second payer", R().usd(st.sec));
    return nums;
  }
  const numsHtml = (nums) => `<dl class="gl-pnums" data-no-gloss>${nums.map((n) => `<div><dt>${esc(n.label)}${n.bar != null
    ? `<span class="gl-pbar" aria-hidden="true"><i style="width:${(n.bar * 100).toFixed(1)}%"></i></span>` : ""}</dt><dd><b>${esc(n.plain)}</b></dd></div>`).join("")}</dl>`;
  function payersHtml() {
    const st = payerStats();
    const rows = PAYER_TYPES.map((pt, i) => {
      const nums = payerNums(pt, st), b = pt.cls ? st.by[pt.cls] : null;
      return `<div class="gl-payer" data-i="${i}">
        <div class="gl-payer-main"><h4 data-no-gloss>${esc(pt.t)}<span>${esc(pt.x)}</span></h4>${pt.text(pt.cls === "Commercial" && b ? listJoin(b.names) : "").map((p) => `<p>${esc(p)}</p>`).join("")}
          <p class="gl-where">Where the app shows it: ${links(pt.at)}</p></div>
        ${nums.length ? numsHtml(nums) : ""}
      </div>`;
    }).join("");
    return `<div class="gl-part" id="ov-gl-payers">
      <h3 class="gl-part-h"><span class="gl-part-n">2</span>Who pays</h3>
      <p class="gl-lead">Hospitals are paid by a few kinds of payer, and each pays at its own rates and by its own rules. Beside each type are Contoso Health's figures for ${esc(DATA().meta.fy)} to date from the payer scorecard. They show each type's share of the expected payment from insurers, the share of its claims denied the first time, the typical days to pay a clean claim and the balance owed today.</p>
      <div class="gl-payers">${rows}</div>
    </div>`;
  }

  // App conventions and analytics terms, with numbers from this build of the data.
  function readItems() {
    const D = DATA(), M = D.models || {}, dc = (M.denial || {}).card || {}, A = ((M.drift || {}).alerts) || [], R_ = R();
    const leads = A.map((a) => a.lead_days).filter((v) => v != null), a0 = A[0];
    const NAMES = { "payer and class 28-day denial rate": "the payer's recent denial rate for the patient class", "payer's 28-day denial rate": "the payer's recent denial rate" };
    const imp = (((M.denial || {}).importance) || []).slice().sort((p, q) => q.importance - p.importance)
      .map((r) => { const l = String(r.label).toLowerCase(); return NAMES[l] || `the ${l}`; });
    const catAdj = (c) => (/^level of care$/i.test(c) ? "level-of-care" : String(c).toLowerCase());
    const mape = (M.cash || {}).mape, pauc = ((M.prop || {}).card || {}).auc, capt = dc.top_decile_capture;
    return [
      ["KPI tiles", "Each tile shows one measure for the fiscal year to date. The change under the value compares it with the same months a year earlier, blue when it improved and orange when it got worse, and the line traces the last 24 months against a dashed benchmark.", ["insights"]],
      ["MAP Keys and benchmarks", "A code such as FM-1 in a tile's note means HFMA's exact formula, so the value compares with other hospitals'. Benchmarks are the median of HFMA's MAP Award winners, a Kodiak Solutions median or the Massachusetts hospitals in the CMS cost report.", ["ins-benchmarks"]],
      ["Findings", "The list at the top of each tab names problems found in the data, each with its dollars, the evidence, the team that owns it and the next step. An orange square marks the most severe; open one to see its chart.", ["insights"]],
      ["Role switcher", "The six role buttons above the findings, from CFO to managed care, put the chosen role's findings first on Insights and Operational Intelligence. The choice is remembered on this computer.", ["insights"]],
      ["Numbered sections", "Each tab is a series of numbered sections, listed in the rail on the left. The rail shows the current section's title sentence, which states its main result, and Hide folds a section away.", ["ins-revenue"]],
      ["More info", "Buttons such as How the early warnings work open a short note on what a figure shows, how it is computed and why it matters.", ["int-warnings"]],
      ["Right-click to ask Copilot", "Right-click a tile, chart, table row, finding or glossary entry to see suggested questions about it, or type your own. Quick chat opens beside the dashboard and answers about the item you clicked.", ["ask"]],
      ["Account drawer", "Clicking a row in a work list opens the account on the right, with what happened, what is owed, what the models predict and the timeline from service to today. Accounts marked Epic chart also show the diagnoses, notes and results behind the bill.", ["ops-today"]],
      ["Expected value and priority", "Each open item has dollars at stake and a chance that working it pays; expected value multiplies the two. Priority adds 25% when the deadline is within 21 days and 60% within seven days, and the work lists are sorted by it.", ["ops-today"]],
      ["Early warnings and lead days", `Each week a test compares the last five weeks of denials for every payer, hospital and service line with the 26 weeks before. Lead days count how much sooner an alert fired than the monthly report that would have shown the change${leads.length ? `, ${Math.min(...leads)} to ${Math.max(...leads)} days in this data` : ""}.`, ["int-warnings"]],
      ["Baseline and recent rate", `The baseline is a rate before a change, over the 26 weeks before the test window, and the recent rate is the last five weeks.${a0 ? ` In the first alert, ${catAdj(a0.category)} denials on ${String(a0.label).replace(/, /g, " ")} claims went from a baseline of ${R_.pct(a0.baseline_rate)} to a recent rate of ${R_.pct(a0.recent_rate)}.` : ""}`, ["int-warnings"]],
      ["Denial risk score", `The chance, from 0% to 100%, that a claim is denied when the payer first processes it${dc.train_rows ? `, from a model trained on ${R_.num(dc.train_rows)} past claims` : ""}. Scores of 35% or more count as high risk, and each comes with the likely reason and a fix the model has tested.`, ["int-prevent"]],
      ["AUC", `How well a model ranks, measured as the chance that a denied claim scores above a paid one; 0.5 is a coin toss.${dc.auc != null ? ` The denial model scores ${Number(dc.auc).toFixed(2)} on claims it never saw.` : ""}`, ["int-models"]],
      ["Calibration", "A chart of predicted against actual denial rates by score band. Points on the diagonal mean a score of 30% is denied about 30% of the time, so scores can be multiplied by dollars.", ["int-prevent"]],
      ["Lift", capt != null ? `How much faster the model finds denials than random picking. The riskiest tenth of claims holds ${R_.pct(capt, 0)} of denials, about ${WORDS[Math.round(capt * 10)] || Math.round(capt * 10)} times as many as a random tenth.` : "How much faster the model finds denials than picking claims at random.", ["int-prevent"]],
      ["Permutation importance", `The drop in accuracy when one input is shuffled. The longest bars are the inputs the model relies on most${imp.length > 1 ? `, here ${imp[0]}, then ${imp[1]}` : ""}.`, ["int-prevent"]],
      ["P10, P50, P90 and the band", "The cash forecast is a range. P50 is the middle; actual cash should land below P10 about one week in ten and above P90 about one week in ten, and the shaded band spans the two.", ["int-cash"]],
      ["Backtest and MAPE", `The forecast was rerun from 13 weeks earlier with only what was known then and compared with the cash that came in.${mape != null ? ` Its MAPE, the average weekly miss as a share of actual cash, was ${R_.pct(mape)}.` : ""}`, ["int-cash"]],
      ["Propensity to pay", `A score for each patient balance that gives the chance the patient pays at least half. It sends each balance down a path, from a payment link to a financial assistance screen${pauc != null ? `; the model's AUC is ${Number(pauc).toFixed(2)}` : ""}.`, ["int-propensity"]],
      ["Colors", "Ink is the normal color. Orange marks what needs attention, such as a worse result, an alert or a forecast, and blue marks a result that improved.", ["insights"]],
      ["Dates and fiscal years", `The data runs to ${R_.date(D.meta.as_of)}, the last discharge in it. The fiscal year runs October to September, so FYTD means since ${R_.date(D.meta.fy_start)}.`, ["insights"]],
      ["Synthetic data", "Every patient, account and dollar is made up. The patients come from Synthea and the claims, payments and denials are simulated on top; payer names are real, and their rates and behavior here are invented.", ["ov-data"]],
    ];
  }
  function kpiParts() {
    const k = (DATA().kpis || []).find((x) => x.id === "ar_days");
    if (!k) return [];
    const diff = k.value - k.prior, worse = k.good === "down" ? diff > 0 : diff < 0;
    return [
      ["Label and value", `Net days in AR for the fiscal year to date, ${k.value.toFixed(1)} days.`],
      ["Change", `${diff >= 0 ? "+" : "-"}${Math.abs(diff).toFixed(1)} against the same months a year earlier, ${worse ? "in orange because more days is worse" : "in blue because fewer days is better"}.`],
      ["Line", "The last 24 months, with the benchmark as a dashed line."],
      ["Note", `The benchmark and its source, here the ${k.target_label || k.note}. Right-click the tile to ask Copilot about it.`],
    ];
  }
  function readHtml() {
    return `<div class="gl-part" id="ov-gl-read">
      <h3 class="gl-part-h"><span class="gl-part-n">3</span>How to read this app</h3>
      <p class="gl-lead">The conventions the tabs share, and the analytics terms behind the predictions. Numbers quoted here come from this build of the data.</p>
      <div class="gl-kpi-demo"><div class="kpis gl-kpi-one" id="glKpiDemo"></div>
        <dl class="gl-kpi-parts">${kpiParts().map(([t, d]) => `<div><dt data-no-gloss>${esc(t)}</dt><dd>${esc(d)}</dd></div>`).join("")}</dl></div>
      <dl class="gl-read">${readItems().map(([t, d, at]) => `<div><dt data-no-gloss>${esc(t)}</dt><dd>${esc(d)}${at && at.length ? `<span class="gl-where">${links(at)}</span>` : ""}</dd></div>`).join("")}</dl>
    </div>`;
  }

  function entryHtml(e) {
    const list = listRows(e);
    return `<div class="gl-entry" id="ov-gl-t-${e.id}" data-id="${e.id}">
      <dt><span class="gl-t">${esc(e.t)}</span>${e.x ? `<span class="gl-x">${esc(e.x)}</span>` : ""}</dt>
      <dd><p class="gl-d">${esc(defText(e.d))}</p>${list.length ? `<dl class="gl-codes">${list.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>` : ""}${(e.at || []).length ? `<p class="gl-at">In the app: ${links(e.at)}</p>` : ""}</dd>
    </div>`;
  }
  function termsHtml() {
    const n = ENTRIES.length;
    const chips = [`<button type="button" class="chip on" data-cat="" aria-pressed="true">All <span>${n}</span></button>`]
      .concat(CATS.map((c) => `<button type="button" class="chip" data-cat="${c.id}" aria-pressed="false">${esc(c.label)} <span>${inCat(c.id).length}</span></button>`)).join("");
    return `<div class="gl-part" id="ov-gl-terms">
      <h3 class="gl-part-h"><span class="gl-part-n">4</span>Glossary</h3>
      <p class="gl-lead">${n} terms in ${CATS.length} groups, A to Z within each group. The search matches the term, what its letters stand for and its definition. Right-click an entry to ask Copilot how it shows up in this health system's data.</p>
      <div class="gl-tools">
        <label class="search gl-search"><svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="7" cy="7" r="5"/><path d="m11 11 3 3"/></svg>
          <input type="search" id="glSearch" placeholder="Search, for example DNFB, deductible or 835" aria-label="Search the glossary" autocomplete="off" spellcheck="false" /></label>
        <span class="gl-count" id="glCount" aria-live="polite">${n} terms</span>
      </div>
      <div class="chips gl-chips" role="group" aria-label="Show one group">${chips}</div>
      <div class="gl-terms" id="glTerms" data-no-gloss>${CATS.map((c) => `<section class="gl-cat" data-cat="${c.id}" aria-labelledby="gl-cat-${c.id}">
        <h4 class="gl-cat-h" id="gl-cat-${c.id}">${esc(c.label)}</h4>
        <dl class="gl-list">${inCat(c.id).map(entryHtml).join("")}</dl></section>`).join("")}</div>
      <p class="gl-empty" id="glEmpty" hidden>No term matches that search. Try fewer letters, or ask Copilot in the Ask tab.</p>
    </div>`;
  }

  // --- the guide's two figures (D3, redrawn on each render so theme and width changes reach them) -----------------------
  function drawMoney(el) {
    if (!el || !window.d3) return;
    const css = R().css, W = Math.max(300, Math.round(el.clientWidth || 800));
    const ink = css("--text"), acc = css("--accent");
    const rows = [
      { amt: "$50,000", cap: "billed at chargemaster prices", segs: [
        { v: 32000, a: "Contractual allowance", b: "$32,000, written off", fill: css("--surface-3"), stroke: css("--border-strong"), lab: ink },
        { v: 18000, a: "Allowed by the contract", b: "$18,000", fill: ink, lab: ink, zoom: true }] },
      { amt: "$18,000", cap: "allowed by the plan's contract", segs: [
        { v: 16500, a: "Paid by the plan", b: "$16,500, after an appeal", fill: ink, lab: ink },
        { v: 1500, a: "Owed by Ruth", b: "$1,500 copay", fill: acc, lab: acc, zoom: true }] },
      { amt: "$1,500", cap: "owed by Ruth", segs: [
        { v: 500, a: "Paid at check-in", b: "$500", fill: acc, lab: acc },
        { v: 1000, a: "Paid on a payment plan", b: "$1,000, $250 a month", fill: acc, op: 0.45, lab: acc }] },
    ];
    const capH = 22, barH = 22, labH = 40, gap = 22, step = capH + barH + labH + gap, H = rows.length * step - gap;
    el.innerHTML = "";
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H).attr("role", "img")
      .attr("aria-label", "Ruth's $50,000 bill: a $32,000 contractual allowance and $18,000 allowed by the contract. Of the $18,000 the plan pays $16,500 and Ruth $1,500: $500 at check-in and $1,000 on a payment plan.");
    const bands = svg.append("g"), fg = svg.append("g");
    rows.forEach((row, ri) => {
      const y0 = ri * step, by = y0 + capH, tot = d3.sum(row.segs, (s) => s.v);
      let x = 0;
      row.segs.forEach((s) => { s.x0 = x; s.x1 = x + (s.v / tot) * W; x = s.x1; });
      const cap = fg.append("text").attr("x", 0).attr("y", y0 + 15).attr("font-size", 12.5);
      cap.append("tspan").attr("fill", ink).attr("font-weight", 600).text(row.amt);
      cap.append("tspan").attr("fill", css("--text-2")).text(` ${row.cap}`);
      row.segs.forEach((s, si) => {
        const gapX = si ? 1.5 : 0;
        fg.append("rect").attr("x", s.x0 + gapX).attr("y", by).attr("width", Math.max(1, s.x1 - s.x0 - gapX)).attr("height", barH)
          .attr("fill", s.fill).attr("fill-opacity", s.op || 1).attr("stroke", s.stroke || "none").attr("stroke-width", s.stroke ? 1 : 0);
        const right = s.zoom, tx = right ? s.x1 : s.x0 + gapX, anchor = right ? "end" : "start";
        fg.append("text").attr("x", tx).attr("y", by + barH + 15).attr("text-anchor", anchor).attr("font-size", 12).attr("fill", css("--text-2")).text(s.a);
        fg.append("text").attr("x", tx).attr("y", by + barH + 31).attr("text-anchor", anchor).attr("font-size", 12.5).attr("font-weight", 600).attr("fill", s.lab).text(s.b);
        if (s.zoom && ri < rows.length - 1) {
          // the band opens from the zoomed segment to the full width of the next band's caption line
          const top = by + barH, bottom = (ri + 1) * step + 2;
          bands.append("path").attr("d", `M${s.x0},${top} L${s.x1},${top} L${W},${bottom} L0,${bottom} Z`).attr("fill", s.fill).attr("fill-opacity", 0.07);
          const edges = `${s.x0 > 1 ? `M${s.x0},${top} L0,${bottom}` : ""}${W - s.x1 > 1 ? ` M${s.x1},${top} L${W},${bottom}` : ""}`;
          if (edges) bands.append("path").attr("d", edges).attr("fill", "none").attr("stroke", s.fill).attr("stroke-opacity", 0.3);
        }
      });
    });
  }

  function drawTime(el) {
    if (!el || !window.d3) return;
    const css = R().css, W = Math.max(300, Math.round(el.clientWidth || 800)), H = 214, m = { t: 34, r: 12, b: 28, l: 12 };
    const ink = css("--text"), acc = css("--accent"), muted = css("--muted");
    const x = d3.scaleLinear().domain([-35, 210]).range([m.l, W - m.r]);
    const y = d3.scaleLinear().domain([0, 18000]).range([H - m.b, m.t + 10]);
    const pay = [{ d: -1, v: 500 }, { d: 70, v: 16500, plan: true }, { d: 105, v: 250 }, { d: 135, v: 250 }, { d: 165, v: 250 }, { d: 195, v: 250 }];
    let c = 0;
    const pts = [{ d: -35, c: 0 }];
    pay.forEach((p) => { c += p.v; p.c = c; pts.push({ d: p.d, c }); });
    pts.push({ d: 210, c });
    el.innerHTML = "";
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H).attr("role", "img")
      .attr("aria-label", "Cash collected for Ruth's stay by day: $500 at check-in the day before surgery, nothing while the claim is denied from day 30 to day 70, $16,500 from the plan on day 70, then $250 a month until day 195.");
    svg.append("rect").attr("x", x(30)).attr("y", m.t).attr("width", x(70) - x(30)).attr("height", H - m.b - m.t).attr("fill", acc).attr("fill-opacity", 0.1);
    svg.append("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y(18000)).attr("y2", y(18000)).attr("stroke", css("--border-strong")).attr("stroke-dasharray", "3,3");
    svg.append("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y(0)).attr("y2", y(0)).attr("stroke", css("--border-strong"));
    [-30, 0, 30, 60, 90, 120, 150, 180].forEach((d) => {
      svg.append("line").attr("x1", x(d)).attr("x2", x(d)).attr("y1", y(0)).attr("y2", y(0) + 4).attr("stroke", css("--border-strong"));
      svg.append("text").attr("x", x(d)).attr("y", H - 8).attr("text-anchor", "middle").attr("font-size", 11).attr("fill", muted).text(d === 180 ? "180 days" : d < 0 ? `\u2212${-d}` : d);
    });
    const events = [{ d: 0, t: "Surgery", side: -1 }, { d: 30, t: "Denied", side: 1 }, { d: 70, t: "Paid on appeal", side: 1 }, { d: 195, t: "Last payment", side: -1 }];
    events.forEach((e) => {
      svg.append("line").attr("x1", x(e.d)).attr("x2", x(e.d)).attr("y1", m.t - 6).attr("y2", y(0)).attr("stroke", e.d === 30 ? acc : css("--text-2")).attr("stroke-opacity", 0.55).attr("stroke-dasharray", "2,3");
      svg.append("text").attr("x", x(e.d) + 4 * e.side).attr("y", m.t - 12).attr("text-anchor", e.side < 0 ? "end" : "start").attr("font-size", 11.5).attr("font-weight", 500)
        .attr("fill", e.d === 30 ? acc : css("--text-2")).text(e.t);
    });
    svg.append("path").datum(pts).attr("fill", ink).attr("fill-opacity", 0.06)
      .attr("d", d3.area().x((p) => x(p.d)).y0(y(0)).y1((p) => y(p.c)).curve(d3.curveStepAfter));
    svg.append("path").datum(pts).attr("fill", "none").attr("stroke", ink).attr("stroke-width", 1.8)
      .attr("d", d3.line().x((p) => x(p.d)).y((p) => y(p.c)).curve(d3.curveStepAfter));
    pay.forEach((p) => svg.append("circle").attr("cx", x(p.d)).attr("cy", y(p.c)).attr("r", 3.5).attr("fill", p.plan ? ink : acc));
    const lab = (tx, ty, anchor, color, s, w) => svg.append("text").attr("x", tx).attr("y", ty).attr("text-anchor", anchor).attr("font-size", 12).attr("font-weight", w || 400).attr("fill", color).text(s);
    lab(x(-1) + 6, y(500) - 8, "start", acc, "$500 at check-in");
    lab(x(70) + 7, y(17000) + 17, "start", ink, "$16,500 from the plan", 600);
    lab(x(150), y(17750) + 34, "middle", acc, "$250 a month");
    lab(W - m.r, y(18000) - 6, "end", ink, "$18,000 collected", 600);
  }

  // --- render, search and right-click ------------------------------------------------------------------------------------
  const state = { q: "", cat: "" };
  let built = false, spyBound = false, tipsBound = false;

  function hl(text, q) {
    const s = String(text || "");
    if (!q) return esc(s);
    const lo = s.toLowerCase();
    let out = "", i = 0, j;
    while ((j = lo.indexOf(q, i)) !== -1) { out += `${esc(s.slice(i, j))}<mark class="gl-mark">${esc(s.slice(j, j + q.length))}</mark>`; i = j + q.length; }
    return out + esc(s.slice(i));
  }
  function highlight(row, e, q) {
    if ((row.__glq || "") === q) return;
    row.__glq = q;
    row.querySelector(".gl-t").innerHTML = hl(e.t, q);
    const x = row.querySelector(".gl-x");
    if (x) x.innerHTML = hl(e.x, q);
    row.querySelector(".gl-d").innerHTML = hl(defText(e.d), q);
  }
  function applyFilter(sec) {
    const q = state.q.trim().toLowerCase(), counts = {};
    let shown = 0;
    sec.querySelectorAll(".gl-entry").forEach((row) => {
      const e = BY_ID.get(row.dataset.id), hit = !q || hay(e).includes(q), ok = hit && (!state.cat || e.c === state.cat);
      if (hit) counts[e.c] = (counts[e.c] || 0) + 1;
      row.hidden = !ok;
      if (ok) shown += 1;
      highlight(row, e, ok && q.length >= 2 ? q : "");
    });
    sec.querySelectorAll(".gl-cat").forEach((c) => { c.hidden = !c.querySelector(".gl-entry:not([hidden])"); });
    const all = Object.values(counts).reduce((s, v) => s + v, 0);
    sec.querySelectorAll(".gl-chips .chip").forEach((b) => {
      const on = b.dataset.cat === state.cat;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
      b.querySelector("span").textContent = b.dataset.cat ? (counts[b.dataset.cat] || 0) : all;
    });
    sec.querySelector("#glCount").textContent = q || state.cat ? `${shown} of ${ENTRIES.length} terms` : `${ENTRIES.length} terms`;
    sec.querySelector("#glEmpty").hidden = shown > 0;
  }

  const FIRST = {
    people: (t) => `What does the ${t} team have open today, and which items are worth the most?`,
    access: (t) => `How does ${t} show up in Contoso Health's patient access data?`,
    care: (t) => `How does ${t} show up in this health system's accounts and denials?`,
    codes: (t) => `Where does ${t} cause denials or delays in this data?`,
    denials: (t) => `How does ${t} show up in this year's denials, by payer and by team?`,
    money: (t) => `What is ${t} for Contoso Health this fiscal year, and what drives it?`,
    payers: (t) => `How does ${t} show up in this data, and how does it compare across payers?`,
    measures: (t) => `What is our ${t} now, and how does it compare with the benchmark?`,
    edi: (t) => `Where do ${t} transactions show up in this data?`,
    rules: (t) => `Which claims or denials in this data does ${t} affect?`,
    epic: (t) => `Which Epic reports or work queues does this app cover for ${t}?`,
    analytics: (t) => `How is ${t} computed in this app, and how far can I trust it?`,
    fabric: (t) => `How does this app use ${t}?`,
  };
  const prompts = (e) => [FIRST[e.c](e.t), `Show me one account in this data where ${e.t} matters, and explain it.`,
    `Explain ${e.t} to someone new to hospital finance, with numbers from this health system.`];

  function bindGuide(sec) {
    const D = DATA(), asOf = (D.meta || {}).as_of;
    sec.querySelectorAll(".gl-entry").forEach((row) => {
      const e = BY_ID.get(row.dataset.id);
      R().bindAsk(row, { kind: "Glossary term", title: e.x ? `${e.t} · ${e.x}` : e.t, sub: CAT[e.c].label,
        context: `Glossary term ${e.t}${e.x ? ` (${e.x})` : ""}: ${defText(e.d)} In this app it appears in ${placesText(e.at)}. Data as of ${asOf}.`,
        prompts: prompts(e) });
    });
    sec.querySelectorAll(".gl-step").forEach((li) => {
      const s = STEPS[+li.dataset.step], n = +li.dataset.step + 1;
      R().bindAsk(li, { kind: "Guide step", title: `Step ${n}: ${s.title}`, sub: `${s.money} · ${s.cap}`,
        context: `Guide and glossary, illustrative worked example (Ruth, 67, Medicare Advantage HMO plan, planned knee replacement, round illustrative amounts). Step ${n}, ${s.title} (${s.day}): ${s.text.join(" ")} Data as of ${asOf}.`,
        prompts: [`How often does this step, ${s.title.toLowerCase()}, go wrong at Contoso Health, and what does it cost?`, "Show me a real account in this data with a problem at this step, and walk me through it.",
          "Which team owns this step here, and what is in its work queue today?"] });
    });
    const st = payerStats();
    sec.querySelectorAll(".gl-payer").forEach((row) => {
      const pt = PAYER_TYPES[+row.dataset.i], nums = payerNums(pt, st), name = pt.t.toLowerCase();
      R().bindAsk(row, { kind: "Payer type", title: pt.t, sub: nums.map((n) => `${n.label} ${n.plain}`).join(" · "),
        context: `Payer type ${pt.t} (${pt.x}). ${pt.text("").join(" ")} Contoso Health, ${D.meta.fy} to date: ${nums.map((n) => `${n.label.toLowerCase()} ${n.plain}`).join("; ") || "no separate figures"}. Data as of ${asOf}.`,
        prompts: [`How does ${name} compare with the other payers here on denials, days to pay and underpayments?`, `What are the biggest open problems with ${name} in this data?`,
          `Which ${name} claims or balances should the business office work first?`] });
    });
    const figs = sec.querySelectorAll(".gl-fig");
    if (figs[0]) R().bindAsk(figs[0], { kind: "Figure", title: "Where the money goes on one hospital stay", sub: "Illustrative: $50,000 billed, $18,000 allowed",
      context: "Illustrative worked example: a $50,000 knee replacement bill for a Medicare Advantage patient. A $32,000 contractual allowance leaves $18,000 allowed; the plan pays $16,500 after an appeal and the patient owes a $1,500 copay, $500 paid at check-in and $1,000 on a payment plan.",
      prompts: ["What share of gross charges does Contoso Health collect for knee replacements, by payer?", "How large are contractual allowances this year, and how do they vary by payer?",
        "Which inpatient stays had the largest gap between charges and payment this year?"] });
    if (figs[1]) R().bindAsk(figs[1], { kind: "Figure", title: "When the money arrives on one hospital stay", sub: "Illustrative: last dollar on day 195",
      context: "Illustrative worked example: $500 collected at check-in, the claim denied on day 30 and paid on appeal on day 70 ($16,500), then a $250 monthly payment plan until day 195.",
      prompts: ["How long do Medicare Advantage inpatient claims take to pay here, from discharge to cash?", "How much cash is held up in open appeals right now?",
        "How many days does a denial add to the time to collect, by payer?"] });

    const input = sec.querySelector("#glSearch");
    input.value = state.q;
    input.addEventListener("input", () => { state.q = input.value; applyFilter(sec); });
    input.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && input.value) { ev.stopPropagation(); input.value = ""; state.q = ""; applyFilter(sec); } });
    sec.querySelectorAll(".gl-chips .chip").forEach((b) => b.addEventListener("click", () => { state.cat = b.dataset.cat === state.cat ? "" : b.dataset.cat; applyFilter(sec); }));
    applyFilter(sec);
  }

  // The guide's contents list in the sticky head follows the scroll.
  function bindSpy() {
    if (spyBound) return;
    spyBound = true;
    const ids = ["ov-gl-stay", "ov-gl-payers", "ov-gl-read", "ov-gl-terms"];
    let tick = false;
    const run = () => {
      tick = false;
      const nav = document.querySelector("#ov-plain .gl-nav");
      if (!nav || !nav.offsetParent) return;
      let cur = null;
      ids.forEach((id) => { const el = document.getElementById(id); if (el && el.getBoundingClientRect().top < window.innerHeight * 0.4) cur = id; });
      nav.querySelectorAll("a").forEach((a) => a.classList.toggle("on", a.dataset.part === cur));
    };
    window.addEventListener("scroll", () => { if (!tick) { tick = true; requestAnimationFrame(run); } }, { passive: true });
  }

  // Runs on first view of the Overview and again after a theme, width or role change: the section is built once, so
  // the search and the chosen group survive, and the figures and the example tile are redrawn with current colors.
  function render() {
    const sec = document.getElementById("ov-plain");
    if (!sec) return;
    if (!built || !sec.querySelector(".gl-body")) {
      sec.innerHTML = `${headHtml()}<div class="doc-body gl-body">${stayHtml()}${payersHtml()}${readHtml()}${termsHtml()}</div>`;
      sec.setAttribute("aria-labelledby", "ov-gl-h");
      built = true;
      bindGuide(sec);
      bindSpy();
    }
    drawMoney(sec.querySelector('[data-chart="gl-money"]'));
    drawTime(sec.querySelector('[data-chart="gl-time"]'));
    const demo = sec.querySelector("#glKpiDemo");
    if (demo) R().renderKpis(demo, ["ar_days"]);
  }

  let TERMS = null;
  window.RCMGlossary = {
    get terms() {
      if (!TERMS) TERMS = ENTRIES.map((e) => ({ id: e.id, term: e.t, expansion: e.x || "", category: CAT[e.c].label, definition: defText(e.d), at: (e.at || []).slice() }));
      return TERMS;
    },
    define(term) {
      const d = define(term);
      return d ? { term: d.term, expansion: d.expansion, definition: d.definition, category: d.category, id: d.id,
        links: (d.at || []).map(place).filter(Boolean).map(([href, a, b]) => ({ href, label: `${a} · ${b}` })) } : null;
    },
    annotate: (root) => annotate(root, false),
    stats,
  };
  if (window.RCM && window.RCM.onRender) window.RCM.onRender("overview", render);
  document.addEventListener("DOMContentLoaded", () => {
    if (!tipsBound) { tipsBound = true; bindTips(); }
    observe();
  });
})();

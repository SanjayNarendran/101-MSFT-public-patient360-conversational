// Plain glosses for the coding terms the Changes and About pages use. The change watch sends its own glossary with the
// changes (GET /api/changes/plain); its entries win, and these fill any term it doesn't cover.

export const GLOSSARY: Record<string, string> = {
  'ICD-10-CM': 'The diagnosis codes used in the United States, kept by CDC (NCHS). Every encounter\'s diagnoses are coded in it; a new edition starts each 1 October.',
  'ICD-10-PCS': 'The procedure codes for hospital inpatient stays, kept by CMS and updated each 1 October.',
  CPT: 'The codes for procedures and services billed by physicians and outpatient departments, published by the AMA each 1 January.',
  HCPCS: 'Medicare\'s codes for supplies, drugs and services that CPT doesn\'t cover, updated by CMS every quarter.',
  DRG: 'Diagnosis-related group: the category a hospital stay falls in, set by its diagnoses and procedures. Medicare and many payers pay one amount per group.',
  'MS-DRG': 'Medicare\'s version of the diagnosis-related groups, with a payment weight for each group, updated each 1 October.',
  'CC/MCC': 'Complication or comorbidity, and major complication or comorbidity: secondary diagnoses that move a stay into a higher-paying DRG.',
  POA: 'Present on admission: whether a diagnosis was already there when the patient was admitted. Conditions that start in the hospital can lower payment and count against quality.',
  HCC: 'Hierarchical condition category: groups of diagnoses that adjust payments for how sick a patient is, used by Medicare Advantage. A missed diagnosis understates the risk.',
  'E/M': 'Evaluation and management: the codes for office, hospital and emergency visits, levelled by the complexity of the medical decision or by time.',
  NCCI: 'National Correct Coding Initiative: CMS\'s edits that stop pairs of codes from being billed together and cap units per day.',
  MCE: 'Medicare Code Editor: CMS\'s checks on inpatient claims, such as invalid codes or a diagnosis that doesn\'t fit the patient\'s age or sex.',
  IPPS: 'Inpatient Prospective Payment System: how Medicare pays hospital stays. Its yearly rule sets the DRG weights and rates from 1 October.',
  OPPS: 'Outpatient Prospective Payment System: how Medicare pays hospital outpatient and emergency services, set each year from 1 January.',
  PFS: 'Physician Fee Schedule: how Medicare pays physicians, set each year from 1 January as relative value units times a conversion factor.',
  FY: 'Federal fiscal year, 1 October to 30 September. FY2027 starts on 1 October 2026.',
  CY: 'Calendar year, 1 January to 31 December.',
  eCQM: 'Electronic clinical quality measure: a quality measure computed from the electronic record and reported to CMS.',
  QRDA: 'The file format hospitals use to send eCQM results to CMS.',
  'Medicare Advantage': 'Medicare coverage through a private health plan, which can set some billing and review policies of its own.',
  'Global maternity package': 'A single code that covers routine prenatal visits, the delivery and postpartum care, billed once after the birth.',
  'Sepsis-3': 'The 2016 clinical definition of sepsis, based on organ dysfunction. Some payers use it to review sepsis claims.',
  HAR: 'Hospital account record: Epic\'s billing account for a stay or a visit, where the final codes and charges sit.',
  CSN: 'Contact serial number: Epic\'s number for one encounter.',
  Clarity: 'Epic\'s reporting database, copied nightly from the live system.',
  'In Basket': 'Epic\'s message inbox for clinicians. Queries to physicians arrive there.',
  'Physician query': 'A question to the physician to clarify the record, worded so it doesn\'t lead to an answer.',
  Modifier: 'Two characters added to a CPT or HCPCS code to say more about the service, such as a separate procedure on the same day.',
  'Revenue code': 'A four-digit code on a hospital claim that says which department or kind of service a charge belongs to.',
  'Conversion factor': 'The dollar amount that turns the fee schedule\'s relative value units into a payment.',
};

/** The glossary with the change watch's entries over these. */
export function mergeGlossary(server?: Record<string, string> | null): Record<string, string> {
  return { ...GLOSSARY, ...(server ?? {}) };
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&');

/** A pattern that finds a term as a whole word ("CPT" in "CPT 2027", not in "CPTs"; "DRG" not inside "MS-DRG"). */
export function termPattern(term: string): RegExp {
  return new RegExp(`(?<![\\w/-])${escape(term)}(?![\\w/-])`);
}

/** The terms a text uses, in the glossary's order. */
export function termsIn(text: string, glossary: Record<string, string>): string[] {
  return Object.keys(glossary).filter((t) => termPattern(t).test(text));
}

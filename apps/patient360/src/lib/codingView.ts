/**
 * The Coding tab's logic, kept apart from the drawing so it can be tested: what `?e=` points at, the order findings
 * and codes are read in, the money for each encounter and the episode, where a citation leads, and the plain glosses
 * of the coding terms. Every figure here is Simulated, like the review it comes from.
 */
import type {
  CodingAccount,
  CodingAction,
  CodingBundle,
  CodingCitation,
  CodingCode,
  CodingEncounter,
  CodingEpisode,
  CodingFinding,
  CodingNote,
} from '@/components/patient/coding/types';
import type { ClaimX } from '@/lib/codingClaims';

/** The coding command center's address: VITE_CCC_APP_URL, which the deploy sets to the Fabric app; on this computer,
 * port 8774. Set, it wins over the bases the export names. */
const CCC_APP_URL = String(import.meta.env.VITE_CCC_APP_URL ?? '')
  .trim()
  .replace(/\/+$/, '');

export const WORKLIST_BASE = `${CCC_APP_URL || 'http://127.0.0.1:8774'}/#/worklist`;

export const LIBRARY_BASE = `${CCC_APP_URL || 'http://127.0.0.1:8774'}/#/library`;

/** The command center's Rules and sources page, opened at one rule. */
export function libraryUrl(c: { libraryBase?: string | null } | null | undefined, ruleId: string): string {
  const base = (CCC_APP_URL ? null : c?.libraryBase) || LIBRARY_BASE;
  return `${base}${base.includes('?') ? '&' : '?'}rule=${encodeURIComponent(ruleId)}`;
}

/** The command center's worklist, opened at one finding. */
export function worklistUrl(c: Pick<CodingBundle, 'worklistBase'> | null | undefined, findingId: string): string {
  const base = (CCC_APP_URL ? null : c?.worklistBase) || WORKLIST_BASE;
  return `${base}${base.includes('?') ? '&' : '?'}f=${encodeURIComponent(findingId)}`;
}

const CLOSED = new Set(['resolved', 'closed', 'done', 'dismissed', 'withdrawn', 'accepted', 'fixed', 'corrected']);

export function isOpen(f: Pick<CodingFinding, 'status'> & { is_open?: boolean | null }): boolean {
  if (typeof f.is_open === 'boolean') return f.is_open;
  return !CLOSED.has((f.status ?? '').toLowerCase());
}

/** Open findings and open critical findings: the two numbers on the patient table. */
export function codingCounts(c: CodingBundle | null | undefined, episodeId?: string): { open: number; critical: number } {
  const list = (c?.findings ?? []).filter((f) => isOpen(f) && (!episodeId || f.episode_id === episodeId));
  return { open: list.length, critical: list.filter((f) => f.critical).length };
}

export function hasCoding(c: CodingBundle | null | undefined): c is CodingBundle {
  return !!c && Array.isArray(c.episodes) && c.episodes.length > 0;
}

/* ------------------------------------------------------------------ time */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Wall-clock parts of an Epic timestamp ("2026-11-23T14:52:00"), read as written. */
function parts(iso: string): { y: number; m: number; d: number; hh: number; mm: number; time: boolean } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(iso);
  if (!m) return null;
  return { y: +m[1], m: +m[2] - 1, d: +m[3], hh: m[4] ? +m[4] : 0, mm: m[5] ? +m[5] : 0, time: !!m[4] };
}

/** Milliseconds for an Epic timestamp read as wall-clock time, so the data and the axis never shift by a time zone. */
export function wall(iso: string | null | undefined): number {
  const p = iso ? parts(iso) : null;
  return p ? Date.UTC(p.y, p.m, p.d, p.hh, p.mm) : NaN;
}

export function fmtDay(iso: string | null | undefined, year = false): string {
  const p = iso ? parts(iso) : null;
  return p ? `${p.d} ${MONTHS[p.m]}${year ? ` ${p.y}` : ''}` : '';
}

/** "23 Nov 14:52", or "23 Nov" for a date. */
export function fmtWhen(iso: string | null | undefined, year = false): string {
  const p = iso ? parts(iso) : null;
  if (!p) return '';
  const time = p.time ? ` ${String(p.hh).padStart(2, '0')}:${String(p.mm).padStart(2, '0')}` : '';
  return `${p.d} ${MONTHS[p.m]}${year ? ` ${p.y}` : ''}${time}`;
}

export function fmtTime(iso: string | null | undefined): string {
  const p = iso ? parts(iso) : null;
  return p && p.time ? `${String(p.hh).padStart(2, '0')}:${String(p.mm).padStart(2, '0')}` : '';
}

/** "23–27 Nov 2026", "30 Nov to 2 Dec 2026", "14 Dec 2026". */
export function fmtRange(start: string | null | undefined, end: string | null | undefined): string {
  const a = start ? parts(start) : null;
  const z = end ? parts(end) : null;
  if (!a) return '';
  if (!z || (a.y === z.y && a.m === z.m && a.d === z.d)) return `${a.d} ${MONTHS[a.m]} ${a.y}`;
  if (a.y === z.y && a.m === z.m) return `${a.d}–${z.d} ${MONTHS[a.m]} ${a.y}`;
  if (a.y === z.y) return `${a.d} ${MONTHS[a.m]} to ${z.d} ${MONTHS[z.m]} ${a.y}`;
  return `${a.d} ${MONTHS[a.m]} ${a.y} to ${z.d} ${MONTHS[z.m]} ${z.y}`;
}

/**
 * An episode's dates: "8–12 Dec 2026" once it has ended; while it goes on (no end date, and Epic's episode active or a
 * visit still planned), from its start "to now", with the visit planned next ("14 May 2026 to now · postpartum visit
 * planned 20 Jan 2027").
 */
export function episodeDates(ep: Pick<CodingEpisode, 'start' | 'end' | 'clinical_status' | 'next_visit'>): string {
  const ongoing = !ep.end && !!ep.start && (/active/i.test(ep.clinical_status ?? '') || !!ep.next_visit);
  if (!ongoing) return fmtRange(ep.start, ep.end);
  const next = ep.next_visit ? ` · ${ep.next_visit.charAt(0).toLowerCase()}${ep.next_visit.slice(1)}` : '';
  return `${fmtRange(ep.start, null)} to now${next}`;
}

/** Whole days from `from` to `to` (dates only). */
export function daysBetween(from: string | null | undefined, to: string | null | undefined): number | null {
  const a = wall(from?.slice(0, 10));
  const z = wall(to?.slice(0, 10));
  return Number.isFinite(a) && Number.isFinite(z) ? Math.round((z - a) / 86_400_000) : null;
}

const byTime = (a: string | null | undefined, z: string | null | undefined) => (wall(a) || 0) - (wall(z) || 0);

/* ------------------------------------------------------------------ episodes and selection */

export function episodesInOrder(c: CodingBundle): CodingEpisode[] {
  return [...c.episodes].sort((a, z) => byTime(a.start, z.start));
}

/**
 * The episode's encounters on this patient's record, in date order: the ones the episode lists (a newborn's birth
 * stay in the mother's pregnancy episode lists only the newborn's own), or by episode id when it lists none.
 */
export function episodeEncounters(c: CodingBundle, ep: CodingEpisode): CodingEncounter[] {
  const ids = new Set(ep.csns);
  return c.encounters
    .filter((e) => (ids.size ? ids.has(e.csn) : e.episode_id === ep.episode_id))
    .sort((a, z) => (a.seq ?? 0) - (z.seq ?? 0) || byTime(a.start, z.start));
}

/**
 * What `?e=` selects in the Coding tab: a finding (and its episode), an episode, or an encounter (`v:<CSN>` or the
 * CSN). Anything else opens the episode with the most open critical findings, then the most open, then the latest.
 */
export function resolveSelection(
  c: CodingBundle,
  e: string | null | undefined
): { episodeId: string | null; findingId: string | null; csn: string | null; claimId?: string | null } {
  const eps = episodesInOrder(c);
  const key = (e ?? '').trim();
  const episodeOfCsn = (csn: string | null) => (csn ? eps.find((x) => x.csns.includes(csn))?.episode_id ?? null : null);
  if (key) {
    const f = c.findings.find((x) => x.finding_id === key);
    if (f) return { episodeId: (f.episode_id && eps.some((x) => x.episode_id === f.episode_id) ? f.episode_id : episodeOfCsn(f.csn)) ?? eps[0]?.episode_id ?? null, findingId: f.finding_id, csn: f.csn };
    const ep = eps.find((x) => x.episode_id === key);
    if (ep) return { episodeId: ep.episode_id, findingId: null, csn: null };
    // A claim: the episode of the encounters it bills.
    for (const a of c.accounts) {
      const cl = a.claims.find((x) => x.claim_id === key);
      if (!cl) continue;
      const own = [cl.csn, ...(cl.csns ?? []), ...a.csns].map((x) => episodeOfCsn(x ?? null)).find(Boolean);
      if (own) return { episodeId: own, findingId: null, csn: null, claimId: cl.claim_id };
    }
    const csn = key.replace(/^v:/, '');
    const own = episodeOfCsn(csn);
    if (own) return { episodeId: own, findingId: null, csn };
  }
  const ranked = [...eps].sort((a, z) => {
    const ca = codingCounts(c, a.episode_id);
    const cz = codingCounts(c, z.episode_id);
    return cz.critical - ca.critical || cz.open - ca.open || byTime(z.start, a.start);
  });
  return { episodeId: ranked[0]?.episode_id ?? null, findingId: null, csn: null };
}

/** An open finding with something due soon ("Claim C1-837I-01 is set to go out tonight"). */
export function isUrgent(f: Pick<CodingFinding, 'status'> & { is_open?: boolean | null; urgency?: string | null; urgency_label?: string | null }): boolean {
  return isOpen(f) && !!(f.urgency || f.urgency_label);
}

/**
 * The episode's findings in the order to review them: critical, then urgent, then the other open ones, then closed;
 * within each, in encounter order, then by payment effect.
 */
export function episodeFindings(c: CodingBundle, ep: CodingEpisode): CodingFinding[] {
  const order = new Map(episodeEncounters(c, ep).map((e, i) => [e.csn, i]));
  const rank = (f: CodingFinding) => (!isOpen(f) ? 3 : f.critical ? 0 : isUrgent(f) ? 1 : 2);
  return c.findings
    .filter((f) => f.episode_id === ep.episode_id || (!!f.csn && ep.csns.includes(f.csn)))
    .sort(
      (a, z) =>
        rank(a) - rank(z) ||
        (order.get(a.csn ?? '') ?? 99) - (order.get(z.csn ?? '') ?? 99) ||
        Math.abs(z.payment_delta ?? 0) - Math.abs(a.payment_delta ?? 0)
    );
}

/**
 * What a finding changes, in a few words: "J18.9 → R09.02", "Add G93.41", "O62.1 POA Y → N", "29877 → bundled into
 * 29881", "99285 → 99285 or 99284", "G1P1 → G1P0". Empty for a question to the physician, which changes no code yet.
 */
export function changeText(c: Pick<CodingBundle, 'codes'>, f: CodingFinding): string {
  const list = (xs: { code: string }[]) => xs.map((x) => x.code).join(', ');
  const word = (s: string) => s.trim().split(/\s+/)[0];
  const coded = list(f.coded);
  const supported = list(f.supported);
  if (f.review) return `${coded || f.review.if_high} → ${[f.review.if_high, f.review.if_moderate].filter(Boolean).join(' or ')}`;
  // A question to the physician changes nothing until it is answered.
  if (isQuestion(f)) return coded ? `${coded}, depending on the answer` : '';
  // A value that reads like a code (G1P1 → G1P0); a sentence is in the records table's own columns instead.
  const [vc, vs] = [word(f.value_coded ?? ''), word(f.value_supported ?? '')];
  if (/\d/.test(vc) && /\d/.test(vs)) return `${vc} → ${vs}`;
  if (coded && supported) {
    const [a, b] = [f.coded[0]?.poa, f.supported[0]?.poa];
    if (coded === supported) return a && b && a !== b ? `${coded} POA ${a} → ${b}` : coded;
    return `${coded} → ${supported}`;
  }
  if (supported) return `Add ${supported}`;
  if (coded) {
    const line = c.codes.find((x) => x.finding_id === f.finding_id && x.line_status === 'flagged' && /included in/i.test(x.line_note ?? ''));
    const into = /included in ([^;.,\s]+)/i.exec(line?.line_note ?? '')?.[1];
    return into ? `${coded} → bundled into ${into}` : `Remove ${coded}`;
  }
  return '';
}

export function findingActions(c: CodingBundle, f: CodingFinding): CodingAction[] {
  const ids = new Set(f.action_ids);
  return c.actions.filter((a) => ids.has(a.action_id) || a.finding_ids.includes(f.finding_id));
}

export function episodeActions(c: CodingBundle, findings: CodingFinding[]): CodingAction[] {
  const ids = new Set(findings.map((f) => f.finding_id));
  return c.actions.filter((a) => a.finding_ids.some((x) => ids.has(x)) || (!!a.finding_id && ids.has(a.finding_id)));
}

/* ------------------------------------------------------------------ codes */

export type CodeState = 'agree' | 'missed' | 'unsupported' | 'poa';

/** How a code on the record compares with what the signed documentation supports. */
export function codeState(x: Pick<CodingCode, 'assigned' | 'supported' | 'poa' | 'poa_supported'>): CodeState {
  if (x.assigned && !x.supported) return 'unsupported';
  if (!x.assigned && x.supported) return 'missed';
  if (x.poa_supported && x.poa && x.poa_supported !== x.poa) return 'poa';
  return 'agree';
}

export const CODE_STATE_LABEL: Record<CodeState, string> = {
  agree: 'Agrees',
  missed: 'Missed',
  unsupported: 'Not supported',
  poa: 'POA differs',
};

const isService = (x: CodingCode) => x.family === 'cpt' || x.family === 'hcpcs';

/** An account charge with a revenue code and no CPT or HCPCS code (room, pharmacy, supplies): there is no code to check. */
export const isRevenueOnly = (x: Pick<CodingCode, 'family' | 'kind'>) => x.kind === 'revenue' || x.family === 'revenue';

/** A hospital account charge line: a revenue code, with its CPT or HCPCS code when it has one. */
export const isCharge = (x: Pick<CodingCode, 'record' | 'family' | 'kind'>) =>
  x.record === 'hospital' && (x.family === 'cpt' || x.family === 'hcpcs' || isRevenueOnly(x));

/**
 * One row per code: the same code listed twice on one record (the account's list and a recomputed one) is merged,
 * coded if either row was coded and supported if either was, keeping the first label.
 */
export function mergeCodes(codes: CodingCode[]): CodingCode[] {
  const out = new Map<string, CodingCode>();
  // A charge line is its own row: the same visit code on two days (99232 on 25 and 26 Nov) stays two lines, and so does
  // a revenue-only charge on each day (two days of 0120 room).
  const service = (x: CodingCode) => (isService(x) || isRevenueOnly(x) ? `|${x.tx_id ?? `${x.date ?? ''}|${x.line ?? ''}|${x.modifiers ?? ''}`}` : '');
  const base = (x: CodingCode) => `${x.csn}|${x.record}|${x.family}|${x.code}${service(x)}`;
  // A row without a claim id (the review's side of a comparison) joins the same code on a claim, when there is one.
  const onClaim = new Map<string, string>();
  for (const x of codes) if (x.claim_id && !onClaim.has(base(x))) onClaim.set(base(x), x.claim_id);
  for (const x of codes) {
    const k = `${x.csn}|${x.record}|${x.claim_id ?? onClaim.get(base(x)) ?? ''}|${x.family}|${x.code}${service(x)}`;
    const y = out.get(k);
    if (!y) {
      out.set(k, { ...x });
      continue;
    }
    y.assigned ||= x.assigned;
    y.supported ||= x.supported;
    y.poa ??= x.poa;
    y.poa_supported ??= x.poa_supported;
    y.cc_mcc ??= x.cc_mcc;
    y.hcc ??= x.hcc;
    y.finding_id ??= x.finding_id;
    y.code_row_id ??= x.code_row_id;
    y.on_claim ??= x.on_claim;
    y.claim_ref ??= x.claim_ref;
    y.support_summary ??= x.support_summary;
    y.support_found_by ??= x.support_found_by;
    if (!y.citations?.length && x.citations?.length) y.citations = x.citations;
    y.can_add ??= x.can_add;
    y.can_add_reason ??= x.can_add_reason;
    y.change_kind ??= x.change_kind;
    if (y.role !== 'principal' && x.role === 'principal') y.role = x.role;
    y.line = Math.min(y.line ?? 999, x.line ?? 999);
  }
  return [...out.values()];
}

/**
 * A line's stable id: the export's code_row_id, or the same form built from the code, k-<csn>-<record>-<code without
 * its dot>[-<tx_id>] (a professional diagnosis Epic holds only as a charge's pointer has none in the export, and the
 * command center's claim lines name it this way).
 */
export function lineId(x: CodingCode): string {
  if (x.code_row_id) return x.code_row_id;
  return `k-${x.csn ?? ''}-${x.record}-${x.code.replace(/\./g, '')}${isService(x) ? `-${x.tx_id ?? x.line ?? x.date ?? ''}` : ''}`;
}

/** On a claim now, whatever its status: as the export says, or before it said, coded on the account or printed on a claim. */
export function onClaim(x: CodingCode): boolean {
  if (x.on_claim !== null && x.on_claim !== undefined) return x.on_claim;
  return x.record === 'hospital' ? x.assigned : !!x.claim_id;
}

/** The claims a line is on: the export's list, or its claim id split. */
export function lineClaims(x: CodingCode): string[] {
  if (x.claim_ids?.length) return x.claim_ids;
  return (x.claim_id ?? '').split(',').map((v) => v.trim()).filter(Boolean);
}

/** The line's place in its claim's order: the number in "Diagnosis 4" or "Line 3", else the principal first, then its
 * line; a line not on the claim, its place in the order the record supports. */
function claimSeq(x: CodingCode): number {
  const m = /\b(?:Diagnosis|Procedure|Line)s? (\d+)/.exec(x.claim_ref ?? '') ?? (/:/.test(x.claim_ref ?? '') ? null : /\d+/.exec(x.claim_ref ?? ''));
  if (m) return Number(m[1] ?? m[0]);
  if (x.role === 'principal') return 0;
  return (onClaim(x) ? x.line : (x.seq_supported ?? x.line)) ?? 999;
}

/**
 * The hospital account's codes for an encounter in claim order: those on the claim (the principal diagnosis, the other
 * diagnoses, the procedures, then the charges' CPT and HCPCS codes), then those not on it, in the same order, and last
 * what an open query's answer would add.
 */
export function hospitalCodes(c: CodingBundle, csn: string): CodingCode[] {
  const famOrder: Record<string, number> = { icd10cm: 0, icd10pcs: 1, cpt: 2, hcpcs: 2, revenue: 2 };
  return mergeCodes(c.codes.filter((x) => x.csn === csn && x.record === 'hospital')).sort(
    (a, z) =>
      Number(onClaim(z)) - Number(onClaim(a)) ||
      // What an open query's answer would add comes after the codes the record already supports.
      Number(!!a.blocked_by) - Number(!!z.blocked_by) ||
      (famOrder[a.family] ?? 9) - (famOrder[z.family] ?? 9) ||
      claimSeq(a) - claimSeq(z) ||
      (a.line ?? 999) - (z.line ?? 999) ||
      a.code.localeCompare(z.code)
  );
}

/**
 * The physician claims' diagnoses on an encounter, one row each (a diagnosis on two claims is one row), in claim order:
 * those on a claim by their first claim and place there, then the others.
 */
export function proDiagnoses(c: CodingBundle, csn: string): CodingCode[] {
  const claimOf = (x: CodingCode) => lineClaims(x)[0] ?? '~';
  return mergeCodes(c.codes.filter((x) => x.csn === csn && x.record === 'professional' && (x.family === 'icd10cm' || x.family === 'icd10pcs'))).sort(
    (a, z) =>
      Number(onClaim(z)) - Number(onClaim(a)) ||
      claimOf(a).localeCompare(claimOf(z)) ||
      (a.line ?? 999) - (z.line ?? 999) ||
      (a.seq_supported ?? 999) - (z.seq_supported ?? 999) ||
      a.code.localeCompare(z.code)
  );
}

/** One line of a professional claim: the service (E/M visit level, CPT or HCPCS) with the diagnoses billed on it. */
export interface ServiceLine {
  claimId: string | null;
  date: string | null;
  service: CodingCode | null;
  dx: CodingCode[];
}

/**
 * An encounter's professional claim lines; a line differs when its service or any of its diagnoses does. Each service
 * line takes its diagnoses from its links (dx_row_ids, in pointer order: a diagnosis on two claims is one row that both
 * claims' lines point to), in claim order, with what isn't on a claim after; the diagnoses no line points to form a
 * line of their own. An older export lists each service code followed by its diagnoses, and is read in that order.
 */
export function serviceLines(c: CodingBundle, csn: string): ServiceLine[] {
  const rows = mergeCodes(c.codes.filter((y) => y.csn === csn && y.record === 'professional'));
  if (rows.some((x) => isService(x) && x.dx_row_ids?.length)) {
    const byId = new Map(rows.map((x) => [lineId(x), x]));
    const claimOf = (x: CodingCode) => lineClaims(x)[0] ?? null;
    const lines: ServiceLine[] = rows
      .filter(isService)
      .sort((a, z) => Number(onClaim(z)) - Number(onClaim(a)) || (claimOf(a) ?? '').localeCompare(claimOf(z) ?? '') || claimSeq(a) - claimSeq(z) || (a.date ?? '').localeCompare(z.date ?? ''))
      .map((s) => ({ claimId: claimOf(s), date: s.date ?? null, service: s, dx: (s.dx_row_ids ?? []).map((id) => byId.get(id)).filter((d): d is CodingCode => !!d) }));
    const used = new Set(lines.flatMap((l) => l.dx));
    const loose = rows.filter((x) => (x.family === 'icd10cm' || x.family === 'icd10pcs') && !used.has(x));
    return loose.length ? [...lines, { claimId: null, date: null, service: null, dx: loose }] : lines;
  }
  const out: ServiceLine[] = [];
  let cur: ServiceLine | null = null;
  for (const x of rows) {
    const claim = x.claim_id ?? null;
    if (isService(x) || !cur || cur.claimId !== claim) {
      cur = { claimId: claim, date: x.date ?? null, service: isService(x) ? x : null, dx: [] };
      out.push(cur);
      if (isService(x)) continue;
    }
    if (x.family === 'icd10cm' || x.family === 'icd10pcs') cur.dx.push(x);
  }
  // Lines that name their diagnoses (the claim's diagnosis pointers) take them from the claim's diagnosis rows, and
  // the claim-wide list keeps only the diagnoses no line points to.
  if (!out.some((l) => ((l.service as CodeX | null)?.dx ?? []).length)) return out;
  const dxRows = rows.filter((r) => r.family === 'icd10cm' || r.family === 'icd10pcs');
  const used = new Set<CodingCode>();
  for (const l of out) {
    const ptr = (l.service as CodeX | null)?.dx ?? [];
    if (!l.service || !ptr.length) continue;
    l.dx = ptr
      .map((code) => dxRows.find((d) => d.code === code && (!l.claimId || !d.claim_id || d.claim_id === l.claimId)) ?? null)
      .filter((d): d is CodingCode => !!d);
    l.dx.forEach((d) => used.add(d));
  }
  for (const l of out) if (!l.service) l.dx = l.dx.filter((d) => !used.has(d));
  return out.filter((l) => l.service || l.dx.length);
}

/**
 * The hospital account lines that sit under one "Facility charges" row, by their place in the layout: every
 * revenue-only charge, and on an inpatient account (paid by its DRG, coded in ICD-10) the CPT and HCPCS charges too.
 * An outpatient facility claim's CPT and HCPCS lines are coded, so they stay in view, as does any line with an issue,
 * a part of one or a question, and any line not on the claim. Fewer than two lines aren't grouped.
 */
export function chargeGroup(l: Pick<EncIssueLayout, 'codes' | 'hospital'>, inpatient: boolean): Set<number> {
  const idx = l.codes.flatMap((x, i) => {
    const ri = l.hospital.get(i);
    const busy = (ri?.under.length ?? 0) + (ri?.refs?.length ?? 0) > 0;
    return !busy && onClaim(x) && isCharge(x) && (isRevenueOnly(x) || inpatient) ? [i] : [];
  });
  return new Set(idx.length >= 2 ? idx : []);
}

export function lineState(l: ServiceLine): CodeState {
  const states = [l.service, ...l.dx].filter((x): x is CodingCode => !!x).map(codeState);
  return states.find((s) => s === 'unsupported') ?? states.find((s) => s === 'missed') ?? states.find((s) => s === 'poa') ?? 'agree';
}

/* ------------------------------------------------------------------ settings and code roles */

/** The review fields are optional on the type: an older export leaves them out, and the tab still draws. */
export type CodeX = CodingCode;
export type EncounterX = CodingEncounter;

const INPATIENT_KINDS = new Set(['inpatient', 'delivery', 'newborn']);

/**
 * An inpatient stay is coded with a principal diagnosis, POA flags and a DRG; every other encounter (emergency and
 * observation, surgery, clinic, prenatal) with a first-listed diagnosis and no POA.
 */
export function isInpatient(enc: Pick<EncounterX, 'kind' | 'patient_class'> & { setting?: string | null }): boolean {
  if (enc.setting) return enc.setting.toLowerCase() === 'inpatient';
  return INPATIENT_KINDS.has(enc.kind) || (enc.patient_class ?? '').toLowerCase() === 'inpatient';
}

/**
 * What a diagnosis does for the DRG: the principal diagnosis is never a CC or MCC; a secondary one can be a CC or an
 * MCC, or be excluded as one (with the reason). Uses the engine's role when the export has it.
 */
export function drgRole(x: CodeX, inpatient: boolean): { label: string; note: string | null } | null {
  if (x.family !== 'icd10cm') return null;
  const role = (x.drg_role ?? '').toLowerCase();
  if (!inpatient) return x.role === 'principal' || role === 'first_listed' ? { label: 'First-listed', note: null } : null;
  if (role === 'principal' || (!role && x.role === 'principal')) return { label: 'Principal', note: null };
  if (role === 'mcc') return { label: 'MCC', note: x.drg_role_note ?? null };
  if (role === 'cc') return { label: 'CC', note: x.drg_role_note ?? null };
  if (role === 'excluded') return { label: 'Excluded', note: x.drg_role_note ?? null };
  if (role === 'secondary') return null;
  const cc = (x.cc_mcc ?? '').toUpperCase();
  return cc === 'MCC' || cc === 'CC' ? { label: cc, note: null } : null;
}

/** A code as billed, with its modifiers: 99284-25, 29881-RT. */
export function codeWithModifiers(x: Pick<CodingCode, 'code' | 'modifiers'>): string {
  const mods = (x.modifiers ?? '').split(/[\s,;]+/).filter(Boolean);
  return mods.length ? `${x.code}-${mods.join('-')}` : x.code;
}

const HCPCS_GROUP: Record<string, string> = {
  A: 'Supply or ambulance service',
  C: 'Hospital outpatient item',
  E: 'Medical equipment',
  G: 'Medicare service or procedure',
  J: 'Drug given by injection or infusion',
  L: 'Orthotic or prosthetic',
  Q: 'Temporary Medicare code',
};

/**
 * A CPT or HCPCS code's kind in plain words, for a line without a description: CPT descriptions are the AMA's and are
 * not shown, so the line says which part of the code set it is from ("Laboratory test", "Imaging").
 */
export function serviceCategory(x: Pick<CodingCode, 'code' | 'family'>): string | null {
  const c = x.code.toUpperCase();
  if (/^[A-V]\d{4}$/.test(c)) return HCPCS_GROUP[c[0]] ?? 'Medicare service (HCPCS)';
  if (!/^\d{4}[0-9FT]$/.test(c)) return null;
  if (c.endsWith('F')) return 'Quality measure code';
  if (c.endsWith('T')) return 'Emerging technology code';
  const n = Number(c);
  if (n >= 100 && n <= 1999) return 'Anesthesia';
  if (n >= 10004 && n <= 69990) return 'Surgery';
  if (n >= 70010 && n <= 79999) return 'Imaging';
  if (n >= 80047 && n <= 89398) return 'Laboratory test';
  if (n >= 96360 && n <= 96379) return 'Infusion or injection';
  if (n >= 99202 && n <= 99499) return 'Visit (evaluation and management)';
  if (n >= 90281 && n <= 99199) return 'Medicine service';
  return null;
}

/* ------------------------------------------------------------------ encounters, their issues and the claims */

/** An encounter with its accounts and payment, as section 2 lists it. */
export type EncRow = { enc: CodingEncounter; money: Money | null; accounts: CodingAccount[] };

/** One row of section 2: an encounter, or a run of encounters with nothing to show (prenatal visits, planned ones). */
export interface EncBlock {
  kind: 'coded' | 'quiet' | 'planned';
  rows: EncRow[];
}

/**
 * The episode's encounters as section 2 lists them: one block per encounter with codes, open issues or a payment; a
 * run of encounters with none of those (prenatal visits billed with the delivery), or of planned ones, is one block.
 */
export function encounterBlocks(c: CodingBundle, ep: CodingEpisode): EncBlock[] {
  const withIssues = new Set(c.findings.filter((f) => isOpen(f) && f.csn).map((f) => f.csn as string));
  const kindOf = (r: EncRow): EncBlock['kind'] =>
    withIssues.has(r.enc.csn)
      ? 'coded'
      : (r.enc.status ?? '').toLowerCase() === 'planned'
        ? 'planned'
        : !r.money && !hospitalCodes(c, r.enc.csn).length && !serviceLines(c, r.enc.csn).length
          ? 'quiet'
          : 'coded';
  const out: EncBlock[] = [];
  for (const r of episodeMoney(c, ep).rows) {
    const kind = kindOf(r);
    const last = out[out.length - 1];
    if (kind !== 'coded' && last && last.kind === kind && last.rows[0].enc.label === r.enc.label) last.rows.push(r);
    else out.push({ kind, rows: [r] });
  }
  return out;
}

/** The episode's open issues under their encounters, in review order; those on no encounter of the episode apart. */
export function issuesByEncounter(
  c: CodingBundle,
  ep: CodingEpisode
): { byCsn: Map<string, CodingFinding[]>; other: CodingFinding[]; closed: number; placed: Map<string, CodingFinding[]> } {
  const csns = new Set(episodeEncounters(c, ep).map((e) => e.csn));
  const byCsn = new Map<string, CodingFinding[]>();
  // The open issues and those accepted onto a draft claim, which stay on their lines until the claim goes out.
  const placed = new Map<string, CodingFinding[]>();
  const other: CodingFinding[] = [];
  let closed = 0;
  for (const f of episodeFindings(c, ep)) {
    const here = !!f.csn && csns.has(f.csn);
    if (here && (isOpen(f) || isAccepted(f))) placed.set(f.csn!, [...(placed.get(f.csn!) ?? []), f]);
    if (!isOpen(f)) closed += 1;
    else if (here) byCsn.set(f.csn!, [...(byCsn.get(f.csn!) ?? []), f]);
    else other.push(f);
  }
  return { byCsn, other, closed, placed };
}

/** Accepted onto a claim the command center drafted: no longer open, and its line says where it went. */
export const isAccepted = (f: Pick<CodingFinding, 'status'>) => (f.status ?? '').toLowerCase() === 'accepted';

/** A code line whose issues were all accepted onto a draft claim: it waits on that claim, not on the coder. */
export function onDraftClaim(c: CodingBundle, x: CodingCode | null | undefined): boolean {
  if (!x) return false;
  const ids = new Set([x.finding_id, ...(x.finding_ids ?? [])].filter((id): id is string => !!id));
  const fs = c.findings.filter((f) => ids.has(f.finding_id));
  return fs.some(isAccepted) && !fs.some(isOpen);
}

/** The claim an accepted issue went onto, from its label ("Accepted, on draft claim C5-837I-01 v2"). */
export function acceptedClaim(f: Pick<CodingFinding, 'status' | 'status_label'>): { claim: string; text: string } | null {
  if (!isAccepted(f)) return null;
  const m = /on (?:draft )?claim (\S+?)(?: v(\d+))?(?: \((\w+)\))?$/.exec((f.status_label ?? '').trim());
  if (!m) return null;
  // A draft waiting for its second review is still a draft ("… (needs_second_review)").
  const review = m[3]?.toLowerCase() === 'needs_second_review';
  const draft = review || /draft/.test(f.status_label ?? '');
  const sent = m[3] ? ` (${statusWord(m[3])})` : '';
  return { claim: m[1], text: `on ${draft ? 'draft ' : 'claim '}${m[1]}${m[2] ? ` v${m[2]}` : ''}${sent}` };
}

/** A question to the physician: it changes no code until it is answered, so it sits with the records, not a code line. */
export const isQuestion = (f: Pick<CodingFinding, 'kind'>) => f.kind === 'missing_documentation' || f.kind === 'query';

/** A question the visit's recording raised: what was said there, beside what the signed notes say about it. */
export interface VisitCompare {
  /** The transcript turns, in the order they were said. */
  said: CodingCitation[];
  /** The signed notes' words on it. */
  notes: CodingCitation[];
  /** One plain line on what the signed notes say: the export's, else the reading most of the quotes share ("Memory
   * deficit; no dementia diagnosis"). */
  noteSays: string | null;
  /** That shared reading, which the quotes then don't repeat one by one. */
  shared: string | null;
  /** The signed notes read for it. */
  searched: CodingNote[];
}

/**
 * For a question started by what was said in the visit (kind `query`, or found from the transcript): the turns cited,
 * the signed notes' quotes and the notes searched. Null for any other issue, including questions that cite a turn only
 * as context beside the labs that started them.
 */
export function visitCompare(c: Pick<CodingBundle, 'notes' | 'transcripts'>, f: CodingFinding): VisitCompare | null {
  if (!isQuestion(f)) return null;
  const marked = f.kind === 'query' || /transcript/i.test(`${f.topic ?? ''} ${f.found_by?.path ?? ''}`) || !!f.note_says || !!f.notes_searched?.length;
  const cits = dedupeCitations(f.citations);
  const said = cits.filter((x) => (x.kind ?? '').toLowerCase() === 'transcript' && !!x.transcript_id);
  if (!marked || !said.length) return null;
  const startOf = (id: string | null) => c.transcripts.find((t) => t.transcript_id === id)?.start ?? '';
  said.sort((a, z) => startOf(a.transcript_id).localeCompare(startOf(z.transcript_id)) || (a.turn ?? 0) - (z.turn ?? 0));
  const notes = cits.filter((x) => (x.kind ?? '').toLowerCase() === 'note' && !!x.note_id && !!x.quote);
  const counts = new Map<string, number>();
  for (const x of notes) if (x.detail?.trim()) counts.set(x.detail.trim(), (counts.get(x.detail.trim()) ?? 0) + 1);
  const top = [...counts].sort((a, z) => z[1] - a[1])[0];
  const shared = top && top[1] * 2 > notes.length ? top[0] : null;
  const searched = (f.notes_searched ?? []).map((id) => c.notes.find((n) => n.note_id === id)).filter((n): n is CodingNote => !!n);
  return { said, notes, noteSays: f.note_says?.trim() || shared, shared, searched };
}

/** The issues on one code row: those whose summary sits under it, and those it is part of whose summary is elsewhere. */
export interface RowIssues {
  under: CodingFinding[];
  refs: CodingFinding[];
}

/**
 * An encounter's tables and where its open issues sit in them. The rows: the hospital account's codes in claim order
 * (hospitalCodes), the professional service lines (serviceLines with a service), then the records table. An issue sits
 * under the first code row that carries it; an issue no row carries sits under the row of the code it is about;
 * questions to the physician and issues about the record itself (the problem list, a worksheet, a quality record) go in
 * the records table. issueLayouts numbers every row in that order (`no`) and counts each line's place on its claim
 * where the export doesn't say it (`refs`).
 */
export interface EncIssueLayout {
  codes: CodingCode[];
  /** The physician claims' diagnoses, each a row of its own, when the export links them to their service lines. */
  dx: CodingCode[];
  lines: ServiceLine[];
  hospital: Map<number, RowIssues>;
  dxIssues: Map<number, RowIssues>;
  pro: Map<number, RowIssues>;
  records: CodingFinding[];
  order: CodingFinding[];
  /** Each row's number; `charges` is the facility charges row's, whose lines are numbered under it (2.1.14.1). */
  no: { hospital: string[]; charges: string | null; dx: string[]; pro: string[]; records: string[] };
  refs: Map<string, string>;
}

export const emptyLayout = (): EncIssueLayout => ({
  codes: [],
  dx: [],
  lines: [],
  hospital: new Map(),
  dxIssues: new Map(),
  pro: new Map(),
  records: [],
  order: [],
  no: { hospital: [], charges: null, dx: [], pro: [], records: [] },
  refs: new Map(),
});

/**
 * The hospital table's rows in the order it shows them: each code by its index, with the facility charges row
 * ('charges') and all its lines together where the first of them falls in claim order.
 */
export function hospitalRows(l: Pick<EncIssueLayout, 'codes' | 'hospital'>, inpatient: boolean): (number | 'charges')[] {
  const group = chargeGroup(l, inpatient);
  const grouped = [...group].sort((a, z) => a - z);
  const out: (number | 'charges')[] = [];
  l.codes.forEach((_, i) => {
    if (!group.has(i)) out.push(i);
    else if (i === grouped[0]) out.push('charges', ...grouped);
  });
  return out;
}

/** Where each line sits on its claim, when the export doesn't say: "Diagnosis 1 (principal)", "Procedure 2", "Line 3". */
function countedRefs(codes: CodingCode[], lines: ServiceLine[], inpatient: boolean): Map<string, string> {
  const refs = new Map<string, string>();
  const n = { dx: 0, px: 0, line: 0 };
  for (const x of codes) {
    if (!onClaim(x)) continue;
    if (x.family === 'icd10cm') {
      n.dx += 1;
      refs.set(lineId(x), n.dx === 1 ? `Diagnosis 1 (${inpatient ? 'principal' : 'first-listed'})` : `Diagnosis ${n.dx}`);
    } else if (x.family === 'icd10pcs') refs.set(lineId(x), `Procedure ${(n.px += 1)}`);
    else refs.set(lineId(x), `Line ${(n.line += 1)}`);
  }
  const perClaim = new Map<string, number>();
  for (const l of lines) {
    if (!l.service || !onClaim(l.service)) continue;
    const k = l.claimId ?? '';
    perClaim.set(k, (perClaim.get(k) ?? 0) + 1);
    refs.set(lineId(l.service), `Line ${perClaim.get(k)}`);
  }
  return refs;
}

export function encounterIssueLayout(c: CodingBundle, csn: string, open: CodingFinding[], elsewhere: CodingFinding[] = []): EncIssueLayout {
  const byId = new Map(open.map((f) => [f.finding_id, f]));
  // An open question on another of the episode's encounters that a line here names (the surgery account's Z87.891 and
  // the pre-op visit's tobacco query): the line links to it, and the question stays with its own encounter.
  const asked = new Map(elsewhere.filter(isQuestion).map((f) => [f.finding_id, f]));
  const hospital = new Map<number, RowIssues>();
  const dxIssues = new Map<number, RowIssues>();
  const pro = new Map<number, RowIssues>();
  const placed = new Set<string>();
  const at = (m: Map<number, RowIssues>, i: number) => m.get(i) ?? m.set(i, { under: [], refs: [] }).get(i)!;
  const put = (m: Map<number, RowIssues>, i: number, id: string | null | undefined) => {
    const f = id ? (byId.get(id) ?? asked.get(id)) : undefined;
    if (!f) return;
    const row = at(m, i);
    if (row.under.includes(f) || row.refs.includes(f)) return;
    if (isQuestion(f) || placed.has(f.finding_id)) row.refs.push(f);
    else {
      placed.add(f.finding_id);
      row.under.push(f);
    }
  };
  const hosp = hospitalCodes(c, csn);
  const lines = serviceLines(c, csn).filter((l) => l.service);
  // An export that links each service line to its diagnoses gives every diagnosis a row of its own; an older one lists
  // them on their service lines only.
  const linked = lines.some((l) => !!l.service?.dx_row_ids?.length);
  const dx = linked ? proDiagnoses(c, csn) : [];
  const enc = c.encounters.find((e) => e.csn === csn);
  // A line names its issues in finding_ids (finding_id is the first); an older export names one.
  const ids = (x: CodingCode) => (x.finding_ids?.length ? x.finding_ids : [x.finding_id]);
  hosp.forEach((x, i) => ids(x).forEach((id) => put(hospital, i, id)));
  dx.forEach((x, i) => ids(x).forEach((id) => put(dxIssues, i, id)));
  lines.forEach((l, i) => (linked ? [l.service!] : [l.service!, ...l.dx]).forEach((x) => ids(x).forEach((id) => put(pro, i, id))));
  // An issue about a code that no row names as its own: under the row of the code billed, else the code supported.
  for (const f of open) {
    if (placed.has(f.finding_id) || isQuestion(f)) continue;
    for (const code of [...f.coded, ...f.supported].map((x) => x.code)) {
      const h = hosp.findIndex((x) => x.code === code);
      const d = dx.findIndex((x) => x.code === code);
      const p = lines.findIndex((l) => l.service!.code === code || l.dx.some((y) => y.code === code));
      if (h < 0 && d < 0 && p < 0) continue;
      placed.add(f.finding_id);
      (h >= 0 ? at(hospital, h) : d >= 0 ? at(dxIssues, d) : at(pro, p)).under.push(f);
      break;
    }
  }
  const inOrder = (m: Map<number, RowIssues>) => [...m.keys()].sort((a, z) => a - z).flatMap((i) => m.get(i)!.under);
  const order = [...inOrder(hospital), ...inOrder(dxIssues), ...inOrder(pro)];
  const records = open.filter((f) => !placed.has(f.finding_id));
  const refs = countedRefs(hosp, lines, !!enc && isInpatient(enc));
  return {
    codes: hosp,
    dx,
    lines,
    hospital,
    dxIssues,
    pro,
    records,
    order: [...order, ...records],
    no: { hospital: [], charges: null, dx: [], pro: [], records: [] },
    refs,
  };
}

/** The letter of each issue on a line that carries two or more (2.3.1a, 2.3.1b). */
const LETTERS = 'abcdefghij';

/**
 * Each encounter's layout and the numbers: every row of an encounter, in the order its tables show them (the section,
 * the encounter's place there and the row's place in the encounter, "2.1.7"); the facility charges row takes one
 * number and its lines are numbered under it ("2.1.14.1"), so the codes after it go on from 2.1.15. An issue takes
 * its line's number, with a letter when its line carries two (2.3.1a, 2.3.1b). `lines` gives each line's number by its
 * id (in an older export, a professional diagnosis takes the first service line that points to it). Issues on no
 * encounter of the episode come last.
 */
export function issueLayouts(
  c: CodingBundle,
  blocks: EncBlock[],
  byCsn: Map<string, CodingFinding[]>,
  other: CodingFinding[],
  sec = '2'
): { numbers: Map<string, string>; layouts: Map<string, EncIssueLayout>; lines: Map<string, string> } {
  const numbers = new Map<string, string>();
  const lines = new Map<string, string>();
  const layouts = new Map<string, EncIssueLayout>();
  const all = [...byCsn.values()].flat();
  blocks.forEach((b, k) =>
    b.rows.forEach((r) => {
      const l = encounterIssueLayout(c, r.enc.csn, byCsn.get(r.enc.csn) ?? [], all.filter((f) => f.csn !== r.enc.csn));
      layouts.set(r.enc.csn, l);
      let i = 0;
      const next = () => `${sec}.${k + 1}.${(i += 1)}`;
      const inpatient = isInpatient(r.enc);
      const group = chargeGroup(l, inpatient);
      const hospitalNo: string[] = new Array(l.codes.length);
      let charges: string | null = null;
      let sub = 0;
      for (const row of hospitalRows(l, inpatient)) {
        if (row === 'charges') charges = next();
        else hospitalNo[row] = group.has(row) ? `${charges}.${(sub += 1)}` : next();
      }
      l.no = { hospital: hospitalNo, charges, dx: l.dx.map(next), pro: l.lines.map(next), records: l.records.map(next) };
      const take = (m: Map<number, RowIssues>, no: string[]) =>
        m.forEach((ri, at) => ri.under.forEach((f, j) => numbers.set(f.finding_id, ri.under.length > 1 ? `${no[at]}${LETTERS[j] ?? j + 1}` : no[at])));
      take(l.hospital, l.no.hospital);
      take(l.dxIssues, l.no.dx);
      take(l.pro, l.no.pro);
      l.records.forEach((f, j) => numbers.set(f.finding_id, l.no.records[j]));
      l.codes.forEach((x, j) => lines.set(lineId(x), l.no.hospital[j]));
      l.dx.forEach((x, j) => lines.set(lineId(x), l.no.dx[j]));
      l.lines.forEach((sl, j) => [sl.service!, ...sl.dx].forEach((x) => lines.has(lineId(x)) || lines.set(lineId(x), l.no.pro[j])));
    })
  );
  other.forEach((f, i) => numbers.set(f.finding_id, `${sec}.${blocks.length + 1}.${i + 1}`));
  return { numbers, layouts, lines };
}

/** A claim with what happened to it: the payer's number, the 277CA and 835, the history and the remittances, and what
 * the command center knows about it (codingClaims.ts). */
export type { ClaimX } from '@/lib/codingClaims';

/** A claim in section 3, or an account's charges that aren't on a claim yet (claim null). */
export interface ClaimRow {
  claim: ClaimX | null;
  account: CodingAccount;
  issues: CodingFinding[];
  /** Its issues accepted onto a draft claim: they no longer count as open. */
  accepted: CodingFinding[];
  /** Charges on the claim. */
  charges: number | null;
  /** Expected payment as billed and as the record supports. */
  expectedBilled: number | null;
  expected: number | null;
}

export interface ClaimGroup {
  key: string;
  /** The encounters the group's claims bill. */
  encs: CodingEncounter[];
  /** Claims that bill several encounters at once (a global maternity package). */
  episodeLevel: boolean;
  rows: ClaimRow[];
}

/** The open issues on a claim: those naming it, or for a facility claim, those on its hospital account's claim. */
function claimIssues(open: CodingFinding[], cl: ClaimX | null, a: CodingAccount): CodingFinding[] {
  if (!cl) return open.filter((f) => !f.claim_id && f.record === 'pro_claim' && !!f.csn && a.csns.includes(f.csn));
  return open.filter((f) => (f.claim_id ? f.claim_id === cl.claim_id : cl.form === '837I' && !!f.har && f.har === (cl.har ?? a.har) && f.record === 'facility_claim'));
}

/**
 * The episode's claims for section 3, grouped by the encounter they bill: its facility claim (one per hospital account)
 * first, then the physician claims (per physician and date of service). Claims that bill several encounters at once
 * form their own group at the end.
 */
export function claimGroups(c: CodingBundle, ep: CodingEpisode): ClaimGroup[] {
  const encs = episodeEncounters(c, ep);
  const order = new Map(encs.map((e, i) => [e.csn, i]));
  const open = episodeFindings(c, ep).filter(isOpen);
  const accepted = episodeFindings(c, ep).filter(isAccepted);
  const groups = new Map<string, ClaimGroup>();
  for (const a of c.accounts) {
    const claims = a.claims as ClaimX[];
    const span = [...new Set([...a.csns, ...claims.flatMap((cl) => [cl.csn, ...(cl.csns ?? [])])].filter((x): x is string => !!x && order.has(x)))].sort(
      (x, z) => order.get(x)! - order.get(z)!
    );
    if (!span.length) continue;
    const episodeLevel = a.kind === 'professional' && span.length > 1;
    const key = episodeLevel ? 'episode' : span[0];
    const g = groups.get(key) ?? { key, encs: [], episodeLevel, rows: [] };
    for (const csn of span) if (!g.encs.some((e) => e.csn === csn)) g.encs.push(encs[order.get(csn)!]);
    const one = claims.length === 1;
    const rows: ClaimRow[] = claims.length
      ? claims.map((cl) => ({
          claim: cl,
          account: a,
          issues: claimIssues(open, cl, a),
          accepted: claimIssues(accepted, cl, a),
          charges: cl.total,
          expectedBilled: cl.expected_billed ?? (one ? (a.payment?.billed ?? null) : null),
          expected: cl.expected_supported ?? (one ? (a.payment?.supported ?? null) : null),
        }))
      : [
          {
            claim: null,
            account: a,
            issues: claimIssues(open, null, a),
            accepted: claimIssues(accepted, null, a),
            charges: a.total_charges,
            expectedBilled: null,
            expected: null,
          },
        ];
    g.rows.push(...rows);
    groups.set(key, g);
  }
  const form = (r: ClaimRow) => (r.account.kind === 'hospital' ? 0 : r.claim ? 1 : 2);
  for (const g of groups.values()) {
    g.encs.sort((x, z) => order.get(x.csn)! - order.get(z.csn)!);
    g.rows.sort((x, z) => form(x) - form(z) || (x.claim?.claim_id ?? '').localeCompare(z.claim?.claim_id ?? ''));
  }
  return [...groups.values()].sort((x, z) => Number(x.episodeLevel) - Number(z.episodeLevel) || order.get(x.encs[0].csn)! - order.get(z.encs[0].csn)!);
}

export type StepState = 'done' | 'current' | 'todo' | 'bad';

export interface ClaimProgress {
  steps: { key: 'built' | 'sent' | 'accepted' | 'paid'; label: string; state: StepState; date: string | null }[];
  /** What the claim is at, with its date: "Paid 14 Dec", "Drafted 10 Dec", "Rejected 12 Dec". */
  label: string;
  bad: boolean;
}

/**
 * Where a claim is on built, sent, accepted (277CA) and paid (835): the steps done, the one it is at, and a rejection
 * or denial in red. Charges not on a claim yet have no step done.
 */
export function claimProgress(cl: ClaimX | null, pending?: string | null): ClaimProgress {
  const hist = cl?.history ?? [];
  const at = (re: RegExp) => hist.find((h) => re.test(h.event))?.ts ?? null;
  const day = (d: string | null) => (d ? ` ${fmtDay(d)}` : '');
  const built = cl ? (at(/837 (drafted|pending|built|held)/i) ?? hist[0]?.ts ?? null) : null;
  const sent = cl ? (cl.submitted ?? cl.billed_on ?? at(/837 submitted/i)) : null;
  const accepted = cl ? (cl.accepted ?? at(/277CA accepted/i)) : null;
  const paid = cl ? (cl.paid_on ?? at(/835 paid/i)) : null;
  const rejected = !!cl?.rejection_reason && !accepted;
  const denied = !!cl?.denial_reason;
  const done = [!!cl, !!sent, !!accepted || rejected, !!paid || cl?.paid_amount != null || denied];
  const last = done.lastIndexOf(true);
  const keys = ['built', 'sent', 'accepted', 'paid'] as const;
  const names = ['Built', 'Sent', 'Accepted', 'Paid'];
  const dates = [built, sent, rejected ? at(/277CA rejected/i) : accepted, denied ? at(/835 denied/i) : paid];
  const steps = keys.map((key, i) => ({
    key,
    label: names[i],
    date: dates[i],
    state: (i === last && ((i === 2 && rejected) || (i === 3 && denied)) ? 'bad' : i < last ? 'done' : i === last ? 'current' : 'todo') as StepState,
  }));
  if (!cl) return { steps, label: pending ? cap1(pending) : 'Not on a claim yet', bad: false };
  const label = rejected
    ? `Rejected${day(dates[2])}`
    : denied
      ? `Denied${day(dates[3])}`
      : last === 0
        ? `${cap1(statusWord(cl.status) || 'Built')}${day(built)}`
        : `${names[last]}${day(dates[last])}`;
  return { steps, label, bad: rejected || denied };
}

const cap1 = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** A claim status in words: needs_second_review reads "needs second review". */
export const statusWord = (status: string | null | undefined) => (status ?? '').toLowerCase().replace(/_/g, ' ');

/** The claims in one line: "6 claims · 4 paid · 1 drafted · 1 pending · $X charged · $Y paid". */
export function claimSummary(groups: ClaimGroup[]): { claims: number; byStatus: [string, number][]; charged: number; paid: number; unbilled: number } {
  const rows = groups.flatMap((g) => g.rows);
  const claims = [...new Map(rows.filter((r) => r.claim).map((r) => [r.claim!.claim_id, r.claim!])).values()];
  const order = ['paid', 'accepted', 'submitted', 'pending', 'drafted', 'held', 'rejected', 'denied'];
  const counts = new Map<string, number>();
  for (const cl of claims) counts.set(cl.status.toLowerCase(), (counts.get(cl.status.toLowerCase()) ?? 0) + 1);
  const byStatus = [...counts].sort((a, z) => (order.indexOf(a[0]) + 1 || 99) - (order.indexOf(z[0]) + 1 || 99));
  return {
    claims: claims.length,
    byStatus,
    charged: claims.reduce((s, cl) => s + (cl.total ?? 0), 0),
    paid: claims.reduce((s, cl) => s + (cl.paid_amount ?? 0), 0),
    unbilled: rows.filter((r) => !r.claim).reduce((s, r) => s + (r.charges ?? 0), 0),
  };
}

/** The claim an issue is about: the claim it names, or its hospital account's facility claim. */
export function claimOf(c: CodingBundle, f: CodingFinding): string | null {
  if (f.claim_id) return f.claim_id;
  if (!f.har || f.record !== 'facility_claim') return null;
  const a = c.accounts.find((x) => x.har === f.har || x.account_id === f.har);
  const cls = (a?.claims ?? []).filter((x) => x.form === '837I');
  return cls[cls.length - 1]?.claim_id ?? null;
}

const ENC_TYPE: Record<string, string> = {
  inpatient: 'Inpatient',
  delivery: 'Inpatient',
  newborn: 'Inpatient',
  ed: 'ED and observation',
  observation: 'ED and observation',
  ed_obs: 'ED and observation',
  surgery: 'Surgery',
  clinic: 'Clinic',
  preop: 'Clinic',
  postpartum: 'Clinic',
  prenatal: 'Prenatal',
};

/** The encounter's type, for its badge: Inpatient, ED and observation, Surgery, Clinic, Prenatal. */
export function encounterType(enc: Pick<CodingEncounter, 'kind'>): string {
  return ENC_TYPE[enc.kind] ?? 'Encounter';
}

/** An item billed for the episode as a whole, such as a global maternity package. */
export type EpisodeItem = NonNullable<CodingEpisode['items']>[number];

const GLOBAL_OB = new Set(['59400', '59510', '59610', '59618']);

/** The episode's items billed as a whole: the export's, or a global maternity package found on its codes. */
export function episodeItems(c: CodingBundle, ep: CodingEpisode): EpisodeItem[] {
  if (ep.items?.length) return ep.items;
  const csns = new Set(ep.csns);
  const seen = new Set<string>();
  return c.codes
    .filter((x) => GLOBAL_OB.has(x.code) && !!x.csn && csns.has(x.csn) && !seen.has(x.code) && !!seen.add(x.code))
    .map((x) => ({
      code: x.code,
      label: x.label,
      claim_id: x.claim_id,
      status: x.line_status === 'pending' ? 'Pending' : x.assigned ? 'On the claim' : 'Not billed yet',
      note: x.line_note ?? null,
      source: null,
    }));
}

/* ------------------------------------------------------------------ money */

export interface Money {
  billed: number | null;
  supported: number | null;
  delta: number | null;
}

const add = (xs: (number | null | undefined)[]): number | null => {
  const ok = xs.filter((x): x is number => typeof x === 'number' && Number.isFinite(x));
  return ok.length ? ok.reduce((s, x) => s + x, 0) : null;
};

/** An account's expected payment as billed and as the record supports; the engine reprices each account once. */
export function accountMoney(a: CodingAccount): Money | null {
  const p = a.payment;
  if (!p || (p.billed === null && p.supported === null)) return null;
  const delta = typeof p.effect === 'number' ? p.effect : p.billed !== null && p.supported !== null ? p.supported - p.billed : null;
  return { billed: p.billed, supported: p.supported, delta };
}

/**
 * The episode's accounts, each under the first of its encounters in the episode (an account covering an ED visit
 * and the admission it led to is counted once). Accounts on encounters outside the episode are left out.
 */
export function accountsByEncounter(c: CodingBundle, ep: CodingEpisode): Map<string, CodingAccount[]> {
  const encs = episodeEncounters(c, ep);
  const out = new Map<string, CodingAccount[]>(encs.map((e) => [e.csn, []]));
  for (const a of c.accounts) {
    const csns = [...a.csns, ...a.claims.map((x) => x.csn).filter((x): x is string => !!x)];
    const home = encs.find((e) => csns.includes(e.csn));
    if (home) out.get(home.csn)!.push(a);
  }
  return out;
}

export function sumMoney(list: (Money | null)[]): Money | null {
  const ok = list.filter((m): m is Money => !!m);
  if (!ok.length) return null;
  return { billed: add(ok.map((m) => m.billed)), supported: add(ok.map((m) => m.supported)), delta: add(ok.map((m) => m.delta)) };
}

/** Each encounter's payment (its accounts summed) and the episode total (every encounter summed). */
export function episodeMoney(c: CodingBundle, ep: CodingEpisode): { rows: { enc: CodingEncounter; money: Money | null; accounts: CodingAccount[] }[]; total: Money | null } {
  const byEnc = accountsByEncounter(c, ep);
  const rows = episodeEncounters(c, ep).map((enc) => {
    const accounts = byEnc.get(enc.csn) ?? [];
    return { enc, accounts, money: sumMoney(accounts.map(accountMoney)) };
  });
  return { rows, total: sumMoney(rows.map((r) => r.money)) };
}

export function fmtUsd(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '–';
  const s = Math.round(Math.abs(n)).toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
  return n < 0 && Math.round(n) !== 0 ? `−${s}` : s;
}

/** Dollars and cents, for DRG payments the review quotes exactly: "$15,808.58". */
export function fmtUsdCents(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '–';
  const s = Math.abs(n).toLocaleString('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return n < 0 ? `−${s}` : s;
}

export function fmtDeltaCents(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '–';
  if (Math.abs(n) < 0.005) return 'no change';
  return `${n > 0 ? '+' : '−'}${fmtUsdCents(Math.abs(n))}`;
}

/** A payment difference with its sign: "+$6,927", "−$51", "no change". */
export function fmtDelta(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '–';
  if (Math.round(n) === 0) return 'no change';
  return `${n > 0 ? '+' : '−'}${fmtUsd(Math.abs(n))}`;
}

/* ------------------------------------------------------------------ evidence */

/** The evidence lanes, in the order the timeline draws them and the reader lists them. */
export type Lane = 'transcripts' | 'notes' | 'labs' | 'vitals' | 'meds' | 'orders';

export const LANES: { id: Lane; label: string }[] = [
  { id: 'transcripts', label: 'Transcripts' },
  { id: 'notes', label: 'Notes' },
  { id: 'labs', label: 'Labs' },
  { id: 'vitals', label: 'Vitals' },
  { id: 'meds', label: 'Medications' },
  { id: 'orders', label: 'Orders' },
];

/** What the evidence reader shows: an item in a lane, and the words or the turn to bring into view. */
export interface Focus {
  lane: Lane;
  id: string | null;
  start?: number | null;
  end?: number | null;
  quote?: string | null;
  turn?: number | null;
}

/** One mark on an evidence lane; `key` is the item's id, the one its citations name. */
export interface EvItem {
  key: string;
  lane: Lane;
  csn: string;
  t0: number;
  t1?: number;
  title: string;
  detail?: string;
  flag?: boolean;
}

function valueText(v: number | string | null, unit?: string | null): string {
  if (v === null || v === undefined || v === '') return '';
  return `${v}${unit ? ` ${unit}` : ''}`;
}

/** The ids of the episode's encounters, and of older encounters its findings cite (a nephrology visit last year). */
export function evidenceCsns(c: CodingBundle, ep: CodingEpisode): Set<string> {
  return new Set(episodeEncounters(c, ep).map((e) => e.csn));
}

/** Every piece of evidence recorded at the episode's encounters, as marks for the timeline. */
export function evidenceItems(c: CodingBundle, ep: CodingEpisode): EvItem[] {
  const csns = evidenceCsns(c, ep);
  const out: EvItem[] = [];
  for (const x of c.transcripts) {
    if (csns.has(x.csn)) out.push({ key: x.transcript_id, lane: 'transcripts', csn: x.csn, t0: wall(x.start), t1: x.end ? wall(x.end) : undefined, title: x.title, detail: `${fmtWhen(x.start)}, ${x.turns.length} turns` });
  }
  for (const x of c.notes) {
    const at = x.signed ?? x.service_from;
    if (csns.has(x.csn)) out.push({ key: x.note_id, lane: 'notes', csn: x.csn, t0: wall(at), title: x.title, detail: [x.author, x.signed ? `signed ${fmtWhen(x.signed)}` : 'not signed'].filter(Boolean).join(', ') });
  }
  for (const x of c.labs) if (csns.has(x.csn)) out.push({ key: x.result_id, lane: 'labs', csn: x.csn, t0: wall(x.ts), title: `${resultName(x.name)} ${valueText(x.value, resultUnit(x.unit))}`.trim(), detail: fmtWhen(x.ts), flag: !!x.flag });
  for (const x of c.vitals) if (csns.has(x.csn)) out.push({ key: x.result_id, lane: 'vitals', csn: x.csn, t0: wall(x.ts), title: `${resultName(x.name)} ${valueText(x.value, resultUnit(x.unit))}`.trim(), detail: fmtWhen(x.ts), flag: !!x.flag });
  for (const x of c.meds) if (csns.has(x.csn)) out.push({ key: x.result_id, lane: 'meds', csn: x.csn, t0: wall(x.ts), title: [x.name, x.dose, x.route].filter(Boolean).join(' '), detail: [x.action, fmtWhen(x.ts)].filter(Boolean).join(', ') });
  for (const x of c.orders) if (csns.has(x.csn)) out.push({ key: x.result_id, lane: 'orders', csn: x.csn, t0: wall(x.ts), title: x.name, detail: [x.kind, fmtWhen(x.ts)].filter(Boolean).join(', ') });
  return out.filter((x) => Number.isFinite(x.t0));
}

/* ------------------------------------------------------------------ citations */

const RULE_KINDS = new Set(['guideline', 'payer_policy', 'cms_rule', 'vital_records', 'coding_guideline', 'policy', 'rule']);

const CITE_GROUPS: [string, (kind: string) => boolean][] = [
  ['Guidelines and rules', (k) => RULE_KINDS.has(k)],
  ['Notes', (k) => k === 'note'],
  ['Labs and vital signs', (k) => k === 'lab' || k === 'vital'],
  ['Transcripts', (k) => k === 'transcript'],
  ['Medications and orders', (k) => k === 'med' || k === 'medication' || k === 'order'],
  ['Claims and records', () => true],
];

/** A finding's citations by kind, in the order a coder reads them: the rules, the notes, the results, the recording. */
export function citationGroups(cits: CodingCitation[]): { label: string; items: CodingCitation[] }[] {
  const out = CITE_GROUPS.map(([label]) => ({ label, items: [] as CodingCitation[] }));
  for (const cit of cits) out[CITE_GROUPS.findIndex(([, test]) => test((cit.kind ?? '').toLowerCase()))].items.push(cit);
  return out.filter((g) => g.items.length);
}

/** Citations that are rules (coding guidelines, payer policies, CMS rules), as opposed to the patient's record. */
export function isRule(cit: Pick<CodingCitation, 'kind'>): boolean {
  return RULE_KINDS.has((cit.kind ?? '').toLowerCase());
}

/** A result row is the cited one: the same id, or, for a cited order (a bare ORDER_MED_ID such as a prescription),
 * one of its lines (`<ORDER_MED_ID>-<LINE>`). */
export function sameMed(rowId: string, citedId: string | null | undefined): boolean {
  return !!citedId && (rowId === citedId || (!citedId.includes('-') && rowId.replace(/-\d+$/, '') === citedId));
}

/** Where a citation leads: a place in the evidence reader, or the rule's page. */
export function citationFocus(cit: CodingCitation): { focus: Focus } | { url: string } | null {
  const k = (cit.kind ?? '').toLowerCase();
  if (k === 'note' && cit.note_id) return { focus: { lane: 'notes', id: cit.note_id, start: cit.start, end: cit.end, quote: cit.quote } };
  if (k === 'transcript' && cit.transcript_id) return { focus: { lane: 'transcripts', id: cit.transcript_id, turn: cit.turn, quote: cit.quote } };
  if (k === 'lab' && cit.result_id) return { focus: { lane: 'labs', id: cit.result_id } };
  if (k === 'vital' && cit.result_id) return { focus: { lane: 'vitals', id: cit.result_id } };
  if ((k === 'med' || k === 'medication') && cit.result_id) return { focus: { lane: 'meds', id: cit.result_id } };
  if (k === 'order' && cit.result_id) return { focus: { lane: 'orders', id: cit.result_id } };
  if (cit.url) return { url: cit.url };
  return null;
}

/** The evidence the findings' citations point at, as item keys (what the timeline marks as cited). */
export function citedKeys(findings: CodingFinding[]): Set<string> {
  const out = new Set<string>();
  for (const f of findings) {
    for (const cit of f.citations) {
      const r = citationFocus(cit);
      if (r && 'focus' in r && r.focus.id) out.add(r.focus.id);
    }
  }
  return out;
}

/** The first citation that opens the patient's record (a transcript turn, a note quote, a result), for a finding opened by link. */
export function firstEvidence(f: CodingFinding): Focus | null {
  // The engine lists a finding's evidence most telling first (the note a code rests on, the lab that starts a query).
  for (const cit of f.citations) {
    const r = citationFocus(cit);
    if (r && 'focus' in r) return r.focus;
  }
  return null;
}

const norm = (s: string) => s.replace(/\s+/g, ' ').trim().toLowerCase();

/**
 * The quote's place in the note. The exported span is used when the text there is the quote; otherwise the quote is
 * looked up (spacing and case aside), so a shifted span still lands on the right words.
 */
export function quoteRange(text: string, start: number | null | undefined, end: number | null | undefined, quote: string | null | undefined): [number, number] | null {
  if (typeof start === 'number' && typeof end === 'number' && start >= 0 && end > start && end <= text.length) {
    if (!quote || norm(text.slice(start, end)) === norm(quote)) return [start, end];
  }
  if (!quote) return null;
  const i = text.indexOf(quote);
  if (i >= 0) return [i, i + quote.length];
  const lower = text.toLowerCase();
  const j = lower.indexOf(quote.toLowerCase());
  if (j >= 0) return [j, j + quote.length];
  // A quote whose line breaks or spacing differ from the note's: match it word by word.
  const words = quote.trim().split(/\s+/).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (!words.length) return null;
  const m = new RegExp(words.join('\\s+'), 'i').exec(text);
  return m ? [m.index, m.index + m[0].length] : null;
}

/**
 * A note as it reads on screen: the line breaks the note was wrapped at become spaces, so sentences flow; headings,
 * lists, labelled lines ("Neuro: ...") and short lines keep their breaks. One character becomes one character, so a
 * quote's offsets into the note still point at the same words.
 */
export function softWrap(text: string): string {
  const out = text.split('');
  let lineStart = 0;
  for (let i = 0; i < text.length; i++) {
    if (text[i] !== '\n') continue;
    const prev = text.slice(lineStart, i);
    const next = text.slice(i + 1, text.indexOf('\n', i + 1) < 0 ? text.length : text.indexOf('\n', i + 1));
    lineStart = i + 1;
    if (prev.length < 70 || /[.:;?!]\s*$/.test(prev) || !next.trim()) continue;
    if (/^\s*([-*•]|\d+[.)]\s|[A-Z][A-Za-z /&-]{1,30}:)/.test(next)) continue;
    out[i] = ' ';
  }
  return out.join('');
}

const DANGLING = /\b(on|the|a|an|to|and|of|with|for|in|at|by|or|but|that|is|was|my|his|her|their|I|we|he|she|it)\s*$/i;

/**
 * A quotation as the reader should see it. A quote cut off mid-word, or ending on a word that can't end a phrase
 * ("That's on"), is completed from its source to the end of the sentence (up to 160 more characters); a quote that
 * ends cleanly is left as it is.
 */
export function completeQuote(source: string | null | undefined, quote: string): string {
  const q = quote.replace(/\s+/g, ' ').trim();
  if (!source || !q) return q;
  const r = quoteRange(source, null, null, q);
  if (!r) return q;
  let [s, e] = r;
  while (s > 0 && /\w/.test(source[s - 1]) && /\w/.test(source[s])) s -= 1;
  const midWord = /\w/.test(source[e - 1] ?? '') && /\w/.test(source[e] ?? '');
  if (midWord || DANGLING.test(q)) {
    const m = /^[^.!?\n]*[.!?]/.exec(source.slice(e, e + 160));
    if (m) e += m[0].length;
    else while (e < source.length && /\w/.test(source[e])) e += 1;
  }
  return source.slice(s, e).replace(/\s+/g, ' ').trim();
}

/** A finding's citations without repeats: one per transcript turn and one per note passage, the longest quote kept. */
export function dedupeCitations(cits: CodingCitation[]): CodingCitation[] {
  const out: CodingCitation[] = [];
  const at = new Map<string, number>();
  for (const cit of cits) {
    const k = (cit.kind ?? '').toLowerCase();
    const key =
      k === 'transcript' && cit.transcript_id ? `t|${cit.transcript_id}|${cit.turn}` :
      k === 'note' && cit.note_id ? `n|${cit.note_id}|${cit.start ?? cit.quote}` :
      cit.result_id ? `r|${cit.result_id}` :
      cit.rule_id ? `g|${cit.rule_id}` : null;
    if (key && at.has(key)) {
      const i = at.get(key)!;
      if ((cit.quote ?? '').length > (out[i].quote ?? '').length) out[i] = cit;
      continue;
    }
    if (key) at.set(key, out.length);
    out.push(cit);
  }
  return out;
}

/** Where a quote sits in a transcript turn's text. */
export function turnQuote(text: string, quote: string | null | undefined): [number, number] | null {
  return quote ? quoteRange(text, null, null, quote) : null;
}

/* ------------------------------------------------------------------ actions */

export const STATE_LABEL: Record<string, string> = {
  drafted: 'Waiting for approval',
  approved: 'Approved, ready to send',
  submitted: 'Sent to Epic',
  acknowledged: 'Received in Epic',
  done: 'Done',
  rejected: 'Rejected, needs a fix',
  retrying: 'Sending again',
  withdrawn: 'Withdrawn',
  reversed: 'Reversed',
};

export function stateLabel(a: Pick<CodingAction, 'state' | 'state_label'>, live?: string | null): string {
  if (live) return STATE_LABEL[live] ?? live;
  return a.state_label || STATE_LABEL[a.state] || a.state;
}

/** What a person can do next with an action: approve a draft, send an approved one. */
export function nextVerb(state: string): { verb: 'approve' | 'send'; label: string } | null {
  if (state === 'drafted') return { verb: 'approve', label: 'Approve' };
  if (state === 'approved') return { verb: 'send', label: 'Send to Epic' };
  return null;
}

/* ------------------------------------------------------------------ glossary */

export type Term = 'ICD-10-CM' | 'ICD-10-PCS' | 'CPT' | 'E/M' | 'HCPCS' | 'POA' | 'CC/MCC' | 'HCC' | 'DRG';

export const GLOSSARY: Record<Term, string> = {
  'ICD-10-CM': 'the diagnosis codes on every claim',
  'ICD-10-PCS': 'the procedure codes for a hospital stay',
  CPT: 'the codes for procedures and visits billed by clinicians and outpatient departments',
  'E/M': 'the level of a visit, set by how complex the medical decisions were',
  HCPCS: "Medicare's codes for services and supplies outside CPT",
  POA: 'present on admission: Y when the condition was there when the patient came in, N when it began in hospital',
  'CC/MCC': 'a complication or comorbidity (CC), or a major one (MCC), that can move a stay to a higher-paying DRG',
  HCC: "a condition Medicare counts toward a patient's risk score, which sets what a Medicare Advantage plan is paid",
  DRG: 'diagnosis-related group: the category that sets what the payer pays for a hospital stay',
};

export const TERM_ORDER: Term[] = ['ICD-10-CM', 'POA', 'CC/MCC', 'HCC', 'ICD-10-PCS', 'DRG', 'CPT', 'E/M', 'HCPCS'];

/** The coding terms these codes use, in reading order. */
export function termsForCodes(codes: CodingCode[], hasDrg: boolean): Term[] {
  const used = new Set<Term>();
  for (const x of codes) {
    if (x.family === 'icd10cm') used.add('ICD-10-CM');
    if (x.family === 'icd10pcs') used.add('ICD-10-PCS');
    if (x.family === 'cpt') used.add('CPT');
    if (x.role === 'em') used.add('E/M');
    if (x.family === 'hcpcs') used.add('HCPCS');
    if (x.poa || x.poa_supported) used.add('POA');
    if (x.cc_mcc) used.add('CC/MCC');
    if (x.hcc) used.add('HCC');
  }
  if (hasDrg) used.add('DRG');
  return TERM_ORDER.filter((x) => used.has(x));
}

/** The terms a text uses. */
export function termsInText(text: string): Term[] {
  const out = new Set<Term>();
  if (/\bDRGs?\b/.test(text)) out.add('DRG');
  if (/\b(CCs?|MCCs?)\b/.test(text)) out.add('CC/MCC');
  if (/\bPOA\b/.test(text)) out.add('POA');
  if (/\bHCCs?\b/.test(text)) out.add('HCC');
  if (/\bCPT\b/.test(text)) out.add('CPT');
  if (/\bE\/M\b/.test(text)) out.add('E/M');
  if (/\bICD-10-CM\b/.test(text)) out.add('ICD-10-CM');
  if (/\bICD-10-PCS\b/.test(text)) out.add('ICD-10-PCS');
  if (/\bHCPCS\b/.test(text)) out.add('HCPCS');
  return TERM_ORDER.filter((x) => out.has(x));
}

/* ------------------------------------------------------------------ how a finding was found */

const PATH_TEXT: Record<string, string> = {
  rules: 'The rules engine found it in the structured record (codes, edits, grouping or a payer policy)',
  'ai_reader+rules': "The AI reader quoted the provider's words in the signed record and the rules engine coded them",
  indicator: 'Results and vital signs met the rule for a question to the physician; results alone never add a code',
  transcript: "What was said in the visit's recording differs from the signed notes; the recording starts a question to the physician and never adds a code",
};

/** "ICD-10-CM guideline I.A.19 (FY2027)" for a rule. */
export function ruleName(r: { rule_id: string; version?: string | null; title?: string | null }): string {
  return `${r.title || r.rule_id}${r.version ? ` (${r.version})` : ''}`;
}

/**
 * The plain "How this was found" line. The engine writes it (`found_by.text`); without one it is built from the path,
 * the reader model and the rules.
 */
export function foundByText(f: Pick<CodingFinding, 'found_by'>): string | null {
  const fb = f.found_by;
  if (!fb) return null;
  if (fb.text) return fb.text;
  const head = PATH_TEXT[fb.path] ?? `Found by ${fb.path}`;
  const model = fb.model ? ` (reader ${fb.model}${fb.prompt_version ? `, prompt ${fb.prompt_version}` : ''})` : '';
  const rules = fb.rules.length ? ` under ${fb.rules.map(ruleName).join('; ')}` : '';
  return `${head}${model}${rules}.`;
}

/* ------------------------------------------------------------------ result names and units */

const RESULT_NAME: Record<string, string> = {
  dbp: 'Diastolic blood pressure',
  sbp: 'Systolic blood pressure',
  map: 'Mean arterial pressure',
  hr: 'Heart rate',
  rr: 'Respiratory rate',
  spo2: 'Oxygen saturation',
  gcs: 'Glasgow Coma Scale',
  'cam icu': 'CAM-ICU (delirium screen)',
  rass: 'RASS (sedation scale)',
  'temp c': 'Temperature',
  'o2 device': 'Oxygen device',
  'o2 lpm': 'Oxygen flow',
  'urine ml': 'Urine output',
  'weight kg': 'Weight',
  pain: 'Pain score',
  bmi: 'BMI',
};

/** A flowsheet or lab name in plain words: "Heart rate" for HR, "CAM-ICU (delirium screen)" for cam_icu. */
export function resultName(name: string): string {
  return RESULT_NAME[name.trim().toLowerCase().replace(/_/g, ' ')] ?? name;
}

/** A unit as people write it: none for scores ({score}), °C for Cel. */
export function resultUnit(unit: string | null | undefined): string {
  if (!unit) return '';
  if (/^\{.*\}$/.test(unit)) return '';
  if (unit === 'Cel') return '°C';
  if (unit === '[degF]') return '°F';
  return unit.replace('mm[Hg]', 'mmHg').replace(/m2$/, 'm²');
}

/**
 * Text for coders and executives without the engine's rule keys: "(GL-PROVIDER-DOCUMENTATION)" and
 * "(EM-MDM-ED, CPT2026)" go; the keys stay under the finding's technical details.
 */
export function withoutKeys(text: string | null | undefined): string {
  if (!text) return '';
  return text
    .replace(/\s*\((?:[A-Z][A-Z0-9]*-)+[A-Z0-9]+(?:,\s*[^()]{1,24})?\)/g, '')
    .replace(/\s+([,.;])/g, '$1')
    .trim();
}

/** A quality field as plain text: the export may carry a small JSON object of effects, or effects joined by "; ". */
export function qualityText(q: string | null | undefined): string | null {
  if (!q) return null;
  let s = q.trim();
  if (s.startsWith('{')) {
    try {
      const o = JSON.parse(s) as Record<string, unknown>;
      const vals = Object.values(o).filter((v) => typeof v === 'string' && v) as string[];
      if (!vals.length) return null;
      s = vals.join('; ');
    } catch {
      return s;
    }
  }
  // One sentence: a capital only at the start ("Adds the flag; adds G93.41"), codes and acronyms as they are.
  s = s.replace(/; ([A-Z])(?=[a-z])/g, (_, a: string) => `; ${a.toLowerCase()}`);
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// The version control: reproduce what was decided with the rules in force (and deployed here) on an as-of date, or
// reprice the same evidence under a chosen version. It asks GET /api/encounter/{csn}/replay; in fixture mode the replay
// fixture carries the scenarios captured from it (FY2027 weights from the final rule against the correction notice, the
// professional claim under CPT 2026 against CPT 2027) and the view applies the matching one.

import { fmtDate, h, popover, seg, tag, type SegHandle } from '../../kit';
import type { Api, EncounterDetail, ReplayOptions } from '../../api';
import { X, type EncX, type Scenario } from './model';

export interface VersionState { mode: 'reproduce' | 'reprice'; version: string | null; asOf: string }
export interface VersionAlt { key: string; short: string; label: string; note?: string }

const SHORT: Record<string, string> = {
  'cpt-2026': 'CPT 2026', 'cpt-2027': 'CPT 2027', 'CMS-1849-CN': 'Weights CN', 'CMS-1849-FR': 'Weights FR',
};

/** Alternatives from the replay fixture's scenarios; on a live server the scenarios list is absent and the versions of
 *  the encounter's weights or CPT family are offered instead. */
export async function alternatives(api: Api, e: EncounterDetail): Promise<{ alts: VersionAlt[]; scenarios: Scenario[] }> {
  let scenarios: Scenario[] = [];
  try {
    const r = await api.replay(e.csn, { mode: 'reproduce', as_of: dayOf(e) });
    scenarios = X(r).scenarios ?? [];
  } catch { scenarios = []; }
  const alts: VersionAlt[] = [];
  const base = scenarios.find((s) => s.when.mode === 'reproduce');
  if (base) {
    const v = e.versions.selected.find((x) => scenarios.some((s) => s.when.version && SHORT[s.when.version] && x.version_id.split('-')[0] === s.when.version.split('-')[0]));
    const key = v?.version_id ?? base.key;
    alts.push({ key, short: SHORT[key] ?? v?.label ?? key, label: base.label, note: base.note });
  }
  for (const s of scenarios) {
    if (!s.when.version || alts.some((a) => a.key === s.when.version)) continue;
    alts.push({ key: s.when.version, short: SHORT[s.when.version] ?? s.when.version, label: s.label, note: s.note });
  }
  if (!scenarios.length) alts.push(...await liveAlternatives(api, e));
  return { alts, scenarios };
}

/** On a live server: the versions worth repricing under. The inpatient contrast of an outpatient stay reprices under
 *  the other weights of its fiscal year (final rule against correction notice); a professional claim under next
 *  year's CPT. The version in force comes first. */
async function liveAlternatives(api: Api, e: EncounterDetail): Promise<VersionAlt[]> {
  const x = X(e);
  const sd = e.versions.service_date;
  const inForce = x.setting_contrast?.if_inpatient.version_id
    ?? (x.pro_claim ? e.versions.selected.find((v) => v.family === 'cpt')?.version_id : undefined)
    ?? e.versions.selected.find((v) => v.family === 'msdrg_weights')?.version_id;
  const fam = x.setting_contrast || e.versions.selected.some((v) => v.family === 'msdrg_weights') && !x.pro_claim ? 'msdrg_weights' : x.pro_claim ? 'cpt' : null;
  if (!fam || !inForce) return [];
  let vs: Awaited<ReturnType<Api['versions']>> = [];
  try { vs = await api.versions(fam); } catch { return []; }
  const next = String(Number(sd.slice(0, 4)) + 1);
  const pick = vs.filter((v) => (v.valid_from <= sd && (!v.valid_to || v.valid_to > sd)) || (fam === 'cpt' && v.valid_from.slice(0, 4) === next));
  if (!pick.some((v) => v.version_id === inForce) || pick.length < 2) return [];
  const order = [inForce, ...pick.map((v) => v.version_id).filter((id) => id !== inForce)].slice(0, 3);
  return order.map((id) => {
    const v = pick.find((y) => y.version_id === id)!;
    return { key: id, short: SHORT[id] ?? versionText(v), label: versionText(v) };
  });
}

/** Apply a replay answer: the server's whole payload, or the fixture scenario that matches the state. A reprice the
 *  fixture has no scenario for (the version in force, or one it doesn't carry) shows the claim as decided, with
 *  scenario null so the caller can say so. */
export interface ReplayResult { e: EncX; scenario: Scenario | null; live: boolean; kept: string[] }

export function applyReplay(base: EncounterDetail, answer: EncounterDetail, st: VersionState): ReplayResult {
  const sc = X(answer).scenarios;
  if (!sc?.length) {
    // The server's whole answer. What it leaves out that the stay had (the inpatient contrast) stays, under its own version
    const e: EncX = { ...(answer as EncX), versions: { ...answer.versions, mode: st.mode, as_of: st.asOf } };
    const kept: string[] = [];
    if (!e.setting_contrast && X(base).setting_contrast) { e.setting_contrast = X(base).setting_contrast; kept.push('setting_contrast'); }
    return { e, scenario: null, live: true, kept };
  }
  const asDecided = sc.find((s) => s.when.mode === 'reproduce') ?? sc[0]!;
  const exact = st.mode === 'reproduce' ? asDecided : sc.find((s) => s.when.mode === 'reprice' && s.when.version === st.version) ?? null;
  const patch = (exact ?? asDecided).patch as Partial<EncX>;
  const versions = { ...(patch.versions ?? base.versions), mode: st.mode, as_of: st.asOf };
  return { e: { ...(base as EncX), ...patch, versions }, scenario: exact, live: false, kept: [] };
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** The day the stay is known as of (the server may send a time with it): the as-of date the control and links use. */
export const dayOf = (e: EncounterDetail): string => e.versions.as_of.slice(0, 10);

/** The rules state a link asks for, in the replay API's names: #/encounter/{csn}?mode=reproduce|reprice&as_of=YYYY-MM-DD
 *  &version=<version_id>. Null when the link names none of them. */
export function stateFromQuery(q: URLSearchParams, e: EncounterDetail, alts: VersionAlt[]): VersionState | null {
  const m = q.get('mode'), a = q.get('as_of'), v = q.get('version');
  if (!m && !a && !v) return null;
  const mode: VersionState['mode'] = m === 'reprice' || m === 'reproduce' ? m : v ? 'reprice' : 'reproduce';
  let asOf = a && DATE.test(a) && !Number.isNaN(Date.parse(a)) ? a : dayOf(e);
  if (asOf > dayOf(e)) asOf = dayOf(e);
  const version = mode === 'reprice' ? v || alts[1]?.key || alts[0]?.key || null : alts[0]?.key ?? null;
  return { mode, version, asOf };
}

/** The state with nothing asked: reproduce, as of today. */
export const defaultState = (e: EncounterDetail, alts: VersionAlt[]): VersionState => ({ mode: 'reproduce', version: alts[0]?.key ?? null, asOf: dayOf(e) });

export const isDefault = (st: VersionState, e: EncounterDetail): boolean => st.mode === 'reproduce' && st.asOf === dayOf(e);

/** The same state in the route's query, so the address names what is on screen (and a link reopens it). */
export function queryWith(qs: string, st: VersionState, e: EncounterDetail): string {
  const q = new URLSearchParams(qs);
  for (const k of ['mode', 'as_of', 'version']) q.delete(k);
  if (!isDefault(st, e)) {
    q.set('mode', st.mode);
    q.set('as_of', st.asOf);
    if (st.mode === 'reprice' && st.version) q.set('version', st.version);
  }
  return q.toString();
}

export const shortVersion = (key: string): string => SHORT[key] ?? key;

/** The replay API's query for a state; the stay's own as-of day asks with the server's full as-of time. */
export function replayOptions(st: VersionState, e?: EncounterDetail): ReplayOptions {
  return { mode: st.mode, as_of: e && st.asOf === dayOf(e) ? e.versions.as_of : st.asOf, version: st.version ?? undefined };
}

export class VersionControl {
  readonly el: HTMLElement;
  private modeSeg: SegHandle<'reproduce' | 'reprice'>;
  private altSeg: SegHandle<string> | null = null;
  private asOfBtn: HTMLButtonElement;
  private st: VersionState;

  constructor(private e: EncounterDetail, private alts: VersionAlt[], private onChange: (s: VersionState) => void, initial?: VersionState) {
    this.st = initial ? { ...initial } : defaultState(e, alts);
    this.modeSeg = seg([
      { value: 'reproduce', label: 'Reproduce', title: 'What was decided: the versions in force and deployed here on the as-of date' },
      { value: 'reprice', label: 'Reprice', title: 'What the same evidence comes to under a chosen version' },
    ], this.st.mode, (m) => this.change({ mode: m, version: m === 'reproduce' ? this.alts[0]?.key ?? null : this.alts[1]?.key ?? this.st.version }), { label: 'Rules mode', small: false });
    this.asOfBtn = h('button', { type: 'button', class: 'btn vc-asof', title: 'The as-of date: what was recorded and deployed by then' });
    popover(this.asOfBtn, (close) => this.asOfMenu(close), { label: 'As-of date', width: '22rem', align: 'end' });
    this.el = h('div', { class: 'vc' }, h('span', { class: 'eyebrow' }, 'Rules'), this.modeSeg.el, this.asOfBtn);
    this.ensureAlt(this.st.version);
    this.paint();
  }

  get state(): VersionState { return { ...this.st }; }

  /** The version buttons, for a view that shows them beside what they price (they leave the header). */
  get altEl(): HTMLElement | null { return this.altSeg?.el ?? null; }

  /** Set the state from outside (the demo, a link), emitting the change. */
  set(next: Partial<VersionState>): void {
    this.ensureAlt(next.version ?? null);
    this.change(next);
  }

  /** The version buttons; a version a link asks for that the alternatives don't list gets its own. */
  private ensureAlt(version: string | null): void {
    const add = !!version && !this.alts.some((a) => a.key === version);
    if (add) this.alts.push({ key: version!, short: shortVersion(version!), label: version! });
    if (!add && this.altSeg) return;
    const alts = this.alts;
    const old = this.altSeg?.el ?? null;
    this.altSeg = alts.length > 1 ? seg(alts.map((a) => ({ value: a.key, label: a.short, title: a.label, tone: 'blue' as const })), this.st.version ?? alts[0]!.key,
      (v) => this.change({ mode: v === alts[0]!.key ? this.st.mode : 'reprice', version: v }), { label: 'Version' }) : null;
    this.altSeg?.el.classList.add('vc-alt');
    if (old && this.altSeg) old.replaceWith(this.altSeg.el);
    else if (this.altSeg) this.el.append(this.altSeg.el);
  }

  private change(next: Partial<VersionState>): void {
    const s2 = { ...this.st, ...next };
    if (s2.mode === 'reproduce') s2.version = this.alts[0]?.key ?? null;
    if (s2.mode === this.st.mode && s2.version === this.st.version && s2.asOf === this.st.asOf) { this.paint(); return; }
    this.st = s2;
    this.paint();
    this.onChange({ ...this.st });
  }

  private paint(): void {
    this.modeSeg.set(this.st.mode);
    if (this.altSeg && this.st.version) this.altSeg.set(this.st.version);
    // The stay's own as-of is when its claim was decided (first priced, else sent, else the discharge); any other is a
    // date. A reprice has no as-of: it applies the chosen version to the same care, so the date leaves the header
    this.asOfBtn.replaceChildren(h('span', { class: 'k' }, this.st.asOf === dayOf(this.e) ? 'decided' : 'as of'), h('b', null, fmtDate(this.st.asOf)));
    this.asOfBtn.hidden = this.st.mode === 'reprice';
  }

  private asOfMenu(close: () => void): HTMLElement {
    const sd = this.e.versions.service_date;
    const picks: [string, string][] = [[dayOf(this.e), 'When the claim was decided'], [sd, 'Date of service']];
    for (const v of this.e.versions.selected) {
      if (v.deployed_on && v.deployed_on > sd) picks.push([v.deployed_on, `${v.label} deployed here`]);
      else if (v.recorded_at.slice(0, 10) > sd) picks.push([v.recorded_at.slice(0, 10), `${v.label} recorded`]);
    }
    const input = h('input', { type: 'date', class: 'vc-date', value: this.st.asOf, min: sd, max: dayOf(this.e) }) as HTMLInputElement;
    input.addEventListener('change', () => { if (input.value) { this.change({ asOf: input.value }); close(); } });
    return h('div', null,
      h('div', { class: 'pop-h eyebrow' }, 'Reproduce as of'),
      [...new Map(picks.map((p) => [p[0], p])).values()].sort((a, b) => b[0].localeCompare(a[0])).map(([d, l]) => {
        const b = h('button', { type: 'button', class: 'row', 'aria-selected': String(d === this.st.asOf) }, fmtDate(d), h('span', null, l));
        b.addEventListener('click', () => { this.change({ asOf: d }); close(); });
        return b;
      }),
      h('div', { class: 'note' }, 'Reproduce uses the versions recorded by this date, and for local rules the ones deployed here by then. ', input));
  }
}

// A code set's label is its year ("FY2027", "v44"); the chip names the family so it reads on its own
const FAMILY: Record<string, string> = {
  icd10cm: 'ICD-10-CM', icd10pcs: 'ICD-10-PCS', msdrg: 'MS-DRG', ccmcc: 'CC/MCC', cpt: 'CPT', hcpcs: 'HCPCS',
  coding_guideline: 'ICD-10-CM guidelines', hcc: 'CMS-HCC', msdrg_weights: 'FY2027 weights',
};

export function versionText(v: { family: string; label: string }): string {
  const name = FAMILY[v.family];
  if (!name || v.label.toLowerCase().includes(name.toLowerCase().split(' ')[0]!)) return v.label;
  return `${name} ${v.label}`;
}

export function versionsLine(e: EncounterDetail): HTMLElement {
  const sel = e.versions.selected;
  const criteria = sel.filter((v) => v.family === 'signal_criteria');
  const when = (v: (typeof sel)[number]) => `valid ${fmtDate(v.valid_from)}${v.valid_to ? ` to ${fmtDate(v.valid_to)}` : ''}; recorded ${fmtDate(v.recorded_at.slice(0, 10))}${v.deployed_on ? `; deployed here ${fmtDate(v.deployed_on)}` : ''}`;
  return h('div', { class: 'vc-sel' },
    sel.filter((v) => v.family !== 'signal_criteria').map((v) => h('span', { class: 'vs', title: `${v.family}: ${when(v)}` }, versionText(v))),
    criteria.length ? h('span', { class: 'vs', title: criteria.map((v) => v.label).join('\n') }, `Signal criteria · ${criteria.length}`) : null,
    e.versions.mode === 'reprice' ? tag('proposed', 'Repriced') : null);
}

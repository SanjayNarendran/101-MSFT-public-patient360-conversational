// The core scene (#/scene): the gap river across the system on the stage, the agent's flight strips beside it, and the
// rule-change horizon in the strip underneath. A hairline spine of hospitals over the river eases it to one hospital's
// leaks. A leak opens when pointed at and lists its encounters in the right panel; an encounter flies the camera into its
// replay (the river shrinks into a mini-map with the encounter's leak ringed, and the encounter view takes the stage). The
// as-of playhead reproduces the FY2027 weight correction: claims priced on the August weights before the corrected ones
// went live, against what they come to now. ?autoplay=1 plays the demo; Space plays it by hand.

import './scene.css';
import {
  countUp, ease, fmtDate, fmtNum, h, headline, isNum, legend, onTheme, rem, ringOnce, seg, sourceTag, step, tag, tip, toMs,
  tween, wait, wallNow, type HeadlinePart, type LegendItem, type NumPart, type SegHandle, type Step, type TimeAxis,
} from '../../kit';
import type { ActionBoard, ActionEventMessage, ActionState, CwItem, Headline, Health, Receipt, River, Version } from '../../api';
import { defineView, type ViewContext, type ViewInstance } from '../types';
import {
  asOfState, biggestLeak, fillAsOfDates, fromRiver, gapOf, leakById, merge, MEASURES, partOf, quietIn, receiptRows, sum,
  type EncounterM, type LeakM, type Measure, type RiverModel,
} from './model';
import { RiverStage, type AsOfMark } from './river';
import { Strips, type RuleRef, type StripAction } from './strips';
import { deployedOn, horizonLayer, keyChanges, type HorizonState, type Pile } from './horizon';
import { sceneMinimap } from './minimap';
import { cardLead, leadRow, leakPanel } from './panel';
import { HospitalSpine, type SpineItem } from './spine';

const MEASURE_LABEL: Record<Measure, string> = { count: 'Count', dollars: 'Dollars', quality: 'Quality' };
/** The legend covers every mark the river draws in the measure. */
const LEGEND: Record<Measure, LegendItem[]> = {
  dollars: [
    { label: 'Missed, documented', swatch: 'solid', color: 'blue' },
    { label: 'Billed without support', swatch: 'hatch', color: 'accent', hatch: 'failed' },
    { label: 'If open queries are answered', swatch: 'outline', color: 'blue', title: 'Conditional: never in a total or a gate' },
  ],
  count: [
    { label: 'Owed more', swatch: 'solid', color: 'blue' },
    { label: 'Waiting on a query', swatch: 'hatch', color: 'blue', hatch: 'proposed' },
    { label: 'Billed too high', swatch: 'hatch', color: 'accent', hatch: 'failed' },
    { label: 'Reports only', swatch: 'solid', color: 'ink' },
  ],
  quality: [
    { label: 'Owed more', swatch: 'solid', color: 'blue' },
    { label: 'Waiting on a query', swatch: 'hatch', color: 'blue', hatch: 'proposed' },
    { label: 'Billed too high', swatch: 'hatch', color: 'accent', hatch: 'failed' },
    { label: 'Reports only', swatch: 'solid', color: 'ink' },
  ],
};
/** What the river's width is, in a line for the rail. */
const MEASURE_LINE: Record<Measure, string> = {
  dollars: 'Blue missed, orange billed without support; repriced once.',
  count: 'Encounters, each counted once at its first leak.',
  quality: 'Quality measure entries the findings move.',
};
const QUIET_WORDS: Record<Measure, string> = { dollars: 'No dollar effect', count: 'No encounters', quality: 'No quality effect' };
const DOMAIN: [string, string] = ['2025-10-01', '2027-07-01'];
const DEMO_CSN = '9100000001';
const DEMO_ACTION = 'c1-a02';
const DAY = 864e5;
const SETTING_OF: Record<string, string> = { obstetric_inpatient: 'births', newborn: 'births' };
/** Where an action's encounter came from, by its module, when nothing better is known. */
const MODULE_SETTING: Record<string, string> = {
  inpatient: 'inpatient', quality: 'inpatient', status: 'inpatient', emergency: 'emergency', outpatient: 'outpatient_surgery',
  profee: 'clinic', hcc: 'clinic', births: 'births', crossrecord: 'births', denials: 'inpatient',
};
const LEAK_OF_TYPE: Record<string, string> = {
  missing_documentation: 'no_doc', query_open: 'no_doc', documented_not_coded: 'not_coded', hcc_gap: 'not_coded', too_vague: 'vague',
  coded_unsupported: 'unsupported', invalid_for_date: 'invalid', invalid_for_setting: 'invalid', edit_failure: 'invalid', sequencing: 'invalid',
  level: 'level', status: 'status', poa: 'poa', record_mismatch: 'mismatch',
};

/** The scene on screen now: the demo's later steps find it again after the camera has been into an encounter and back. */
let live: Scene | null = null;
/** True once the demo has begun, so a scene mounted halfway through doesn't hide its river for a first frame. */
let demoRunning = false;

const fmtFor = (m: Measure, v: number) => (m === 'dollars' ? fmtNum(v, 'usd_compact') : fmtNum(v));

/** Whole percents that add up to 100 (largest remainder); a sliver shows as <1%. */
function percents(vals: number[]): number[] {
  const tot = vals.reduce((a, v) => a + Math.max(0, v), 0);
  if (!tot) return vals.map(() => 0);
  const raw = vals.map((v) => (Math.max(0, v) / tot) * 100);
  const out = raw.map(Math.floor);
  let left = 100 - out.reduce((a, b) => a + b, 0);
  for (const i of raw.map((r, i) => [r - out[i]!, i] as const).sort((a, b) => b[0] - a[0]).map((x) => x[1])) {
    if (left <= 0) break;
    out[i]! += 1;
    left -= 1;
  }
  return out;
}
const pctText = (p: number, v: number) => (p === 0 && v > 0 ? '<1%' : `${p}%`);

/** A headline's closing conditional sentence (open queries' value if answered), apart from the sentence it follows. */
function splitConditional(parts: HeadlinePart[]): { main: HeadlinePart[]; cond: HeadlinePart[] } {
  const i = parts.findIndex((p) => isNum(p) && ((p as NumPart & { conditional?: boolean }).conditional || p.key === 'if_answered'));
  if (i < 0) return { main: parts, cond: [] };
  const start = i > 0 && !isNum(parts[i - 1]!) ? i - 1 : i;
  const cond = parts.slice(start).map((p, j) => (j === 0 && typeof p === 'object' && 'text' in p && typeof p.text === 'string' ? { ...p, text: p.text.trimStart() } : p));
  return { main: parts.slice(0, start), cond };
}

class Scene {
  model: RiverModel;
  /** The whole system's river: the one the spine's hospitals are a part of. */
  system: RiverModel;
  measure: Measure = 'dollars';
  river: RiverStage;
  strips: Strips;
  spine: HospitalSpine;
  axis: TimeAxis | null = null;
  root: HTMLElement;
  riverEl: HTMLElement;
  drawEl: HTMLElement;
  seg: SegHandle<Measure>;
  legendHost: HTMLElement;
  asOfTag: HTMLElement;
  railLede: HTMLElement;
  railRows: HTMLElement;
  agentBody: HTMLElement;
  clockBody: HTMLElement;
  hstate: HorizonState;
  piles: { piles: Pile[] } = { piles: [] };
  keyIds: ReturnType<typeof keyChanges>;
  asOfT: number;
  nowMs: number;
  asOfActive = false;
  /** The camera is on its way into an encounter. */
  flying = false;
  /** The still copy of the river the camera carries into its corner. */
  private ghostEl: HTMLElement | null = null;
  selected: string | null = null;
  anchors = new Map<string, HTMLElement>();
  forecast: { episodes: number; label: string } | null;
  hl: Headline | null;
  rules = new Map<string, RuleRef>();
  /** Rivers of one hospital, fetched once each. */
  private byHospital = new Map<string, Promise<RiverModel | null>>();
  private hoverTimer = 0;
  /** Where each listed action's encounter sits in the river (its leak and setting), from its encounter's details. */
  private whereOf = new Map<string, { leak: string | null; setting: string | null }>();
  private offTheme: () => void;
  private versions: Version[];

  constructor(readonly ctx: ViewContext, river: River, hl: Headline | null, board: ActionBoard | null, changes: CwItem[], versions: Version[], readonly actionsLive: boolean) {
    // Hospital names the river doesn't carry come from the profile.
    this.model = fromRiver(river, this.names());
    this.system = this.model;
    this.versions = versions;
    if (this.model.asOf) fillAsOfDates(this.model.asOf, versions);
    this.hl = hl;
    this.nowMs = wallNow().getTime();  // today on the as-of axis, in the frame of the server's wall-clock times
    this.asOfT = this.nowMs;
    const fc = (river as Record<string, unknown>).forecast as Record<string, { episodes?: number; label?: string }> | undefined;
    const mat = fc?.cpt_2027_maternity;
    this.forecast = mat?.episodes ? { episodes: mat.episodes, label: mat.label ?? '' } : null;

    // The stage: the river with its legend bar and the hospital spine, and the strips beside it.
    this.seg = seg<Measure>(MEASURES.map((m) => ({ value: m, label: MEASURE_LABEL[m], title: this.model.units[m] ?? '' })), this.measure, (m) => this.setMeasure(m), { label: 'Measure' });
    this.legendHost = h('div', { class: 'sc-legend' });
    this.asOfTag = h('span', { class: 'sc-asof-tag', hidden: true });
    const head = h('div', { class: 'sc-head' }, this.seg.el, this.legendHost, h('span', { class: 'spacer' }), this.asOfTag, tag('sim'));
    this.riverEl = h('div', { class: 'sc-river' }, head);
    const payers = new Map((ctx.profile?.payers ?? []).map((p) => [p.payer_id, String((p as { short?: string }).short || p.name)]));
    this.strips = new Strips({
      // While the demo plays, the strips play their answers here, so a demo against a live server leaves its data as it was.
      api: ctx.api, mode: ctx.mode(), simulate: () => ctx.api.state.mode === 'fixture' || !actionsLive || demoRunning,
      emit: (msg) => ctx.stream.emitLocal('action', msg),
      focus: (a) => this.focusAction(a),
      changed: () => this.renderAgent(),
      payer: (id) => payers.get(id),
      rule: (id) => this.rules.get(id),
    });
    this.root = h('div', { class: 'sc-root' }, this.riverEl, this.strips.el);
    ctx.shell.body.append(this.root);
    ctx.shell.stage.classList.add('v-scene');
    this.spine = new HospitalSpine(this.riverEl, { hover: (id) => this.previewHospital(id), pick: (id) => void this.pickHospital(id) });
    this.river = new RiverStage(this.riverEl, { hover: (id) => this.onHover(id), select: (id) => this.selectLeak(id) });
    this.drawEl = this.river.el;
    this.river.setModel(this.model, this.measure);
    this.strips.set((board?.items ?? []) as StripAction[], board);
    this.updateHead();
    this.updateSpine();

    this.railLede = h('p', { class: 'sr-measure' });
    this.railRows = h('div', { class: 'sr-rows' });
    this.agentBody = h('div', { class: 'sr-agent' });
    this.clockBody = h('div', { class: 'sr-clock' });

    this.keyIds = keyChanges(changes);
    // Without the river's forecast, the January change's own impact, once the change watch has counted it.
    const counts = (this.keyIds.cpt?.impact as { counts?: { episodes?: number } } | null | undefined)?.counts;
    if (!this.forecast && counts?.episodes) this.forecast = { episodes: counts.episodes, label: 'maternity episodes open on 1 January cross the change' };
    this.hstate = { deployedOn: deployedOn(versions, this.model.asOf?.rule.deployedCn ?? null), lit: null, allStems: false, names: false };
    this.setupStrip(changes);
    this.offTheme = onTheme(() => requestAnimationFrame(() => { this.river.retheme(); this.spine.retheme(); }));
  }

  destroy(): void {
    this.ctx.shell.stage.classList.remove('v-scene');
    this.offTheme();
    clearTimeout(this.hoverTimer);
    for (const a of this.anchors.values()) a.remove();
    this.river.destroy();
    this.spine.destroy();
    this.strips.destroy();
    if (live === this) live = null;
  }

  private names(): Map<string, string> {
    return new Map((this.ctx.profile?.hospitals ?? []).map((hp) => [hp.hospital_id, hp.short || hp.name]));
  }

  // Rail -------------------------------------------------------------------------------------------------------------------

  railContent() {
    const sys = this.ctx.profile?.system.name ?? 'The system';
    const n = this.ctx.profile?.hospitals.length ?? this.model.hospitals.size;
    const parts: HeadlinePart[] = this.hl?.parts ?? this.model.headline.dollars ?? [`${sys} has `, { value: n }, ' hospitals.'];
    // The conditional sentence (what open queries could add) is a quieter line under the headline; it never competes.
    const { main, cond } = splitConditional(parts);
    const condEl = cond.length ? headline(cond, { tag: 'span', className: 'sr-cond' }) : null;
    this.renderRows();
    this.renderAgent();
    this.renderClock(false);
    return {
      content: {
        eyebrow: this.hl?.eyebrow ?? `${sys} · ${n} hospitals · since 1 Oct 2025`,
        headline: main,
        tags: [...(this.hl?.tags ?? this.model.tags), sourceTag('CMS FY2027 IPPS', 'Sep 2026')],
        lede: condEl?.el,
        sections: [
          { id: 'leaks', title: 'Where the gap leaks', meta: this.leaksMeta(), body: h('div', null, this.railLede, this.railRows), open: true },
          { id: 'agent', title: "The agent's flight strips", meta: this.agentMeta(), body: this.agentBody },
          { id: 'clock', title: 'The rules clock', meta: this.clockMeta(), body: this.clockBody },
        ],
        foot: 'Hospitals from CMS provider data; patients, encounters and every figure about them are Simulated. '
          + 'Weights and rates: CMS FY2027 IPPS (CMS-1849-FR, Aug 2026; CMS-1849-CN, Sep 2026).',
      },
      all: [...main, ...cond],
      cond: condEl,
    };
  }

  private setMeta(id: string, text: string): void {
    const el = this.ctx.shell.rail.section(id)?.querySelector('.sx-head .meta');
    if (el) el.textContent = text;
  }

  private leaksMeta(): string {
    const hosp = this.model.hospital ? this.model.hospitals.get(this.model.hospital) ?? this.model.hospital : null;
    return [MEASURE_LABEL[this.measure].toLowerCase(), hosp].filter(Boolean).join(' · ');
  }

  private agentMeta(): string {
    const { total, byState: s } = this.strips.boardCounts();
    const waiting = (s.drafted ?? 0) + (s.rejected ?? 0);
    return `${fmtNum(waiting)} wait · ${fmtNum(total)} today`;
  }

  private clockMeta(): string {
    const a = this.model.asOf;
    const n = a ? asOfState(a, this.asOfT).claims.length : 0;
    return `${this.asOfActive ? `as of ${fmtDate(this.asOfT)}` : 'as of today'}${a ? ` · ${fmtNum(n)} claims` : ''}`;
  }

  renderRows(): void {
    const m = this.measure;
    const gap = gapOf(this.model, m);
    this.railLede.textContent = MEASURE_LINE[m];
    const list = [...this.model.leaks].filter((l) => !quietIn(l, m) && l.total[m] > 0).sort((a, b) => b.total[m] - a.total[m]);
    const pct = percents(list.map((l) => l.total[m]));
    const shown = list.length > 6 ? list.slice(0, 5) : list;
    const rows: HTMLElement[] = shown.map((l, i) => {
      // A leak that goes both ways shows both of its figures, each in its own colour.
      const up = partOf(l, 'up', m), down = partOf(l, 'down', m);
      const both = up > 0 && down > 0;
      const first = l.query ? 'up' : both ? (down > up ? 'down' : 'up') : l.dominant;
      const figs = both
        ? [h('b', { class: first, 'data-dir': first }, fmtFor(m, first === 'up' ? up : down)), h('b', { class: `${first === 'up' ? 'down' : 'up'} sm`, 'data-dir': first === 'up' ? 'down' : 'up' }, fmtFor(m, first === 'up' ? down : up))]
        : [h('b', { class: first, 'data-dir': first }, fmtFor(m, l.total[m]))];
      const b = h('button', { type: 'button', class: `sr-row${this.selected === l.id ? ' on' : ''}`, 'data-leak': l.id },
        h('span', { class: 'f' }, figs),
        h('span', { class: 't' }, l.label, h('small', null, `${fmtNum(l.total.count)} encounters`)),
        h('span', { class: 'p' }, pctText(pct[i]!, l.total[m])));
      b.addEventListener('pointerenter', () => this.river.setHover(l.id));
      b.addEventListener('pointerleave', () => this.river.setHover(null));
      b.addEventListener('click', () => this.selectLeak(this.selected === l.id ? null : l.id));
      return b;
    });
    const rest = list.slice(shown.length);
    if (rest.length) {
      const p = pct.slice(shown.length).reduce((a, x) => a + x, 0);
      rows.push(h('div', { class: 'sr-more' },
        h('span', { class: 'f' }, fmtFor(m, sum(rest.map((l) => l.total[m])))),
        h('span', { class: 't' }, `and ${rest.length} more: `, rest.map((l, i) => [i ? ', ' : '', l.label])),
        h('span', { class: 'p' }, pctText(p, 1))));
    }
    // A leak worth $0 whose open queries have a conditional value says so; the rest with nothing in the measure share a line.
    for (const l of this.model.leaks.filter((x) => m === 'dollars' && !(x.total.dollars > 0) && x.ifAnswered)) {
      rows.push(h('div', { class: 'sr-cond-row', title: l.ifAnswered!.note }, h('span', { class: 'f' }, '$0'),
        h('span', { class: 't' }, l.label, ' ', h('small', null, `up to ${fmtNum(l.ifAnswered!.amount, 'usd_compact')} if confirmed`))));
    }
    const quiet = this.model.leaks.filter((l) => (quietIn(l, m) || !(l.total[m] > 0)) && !(m === 'dollars' && l.ifAnswered));
    if (quiet.length) rows.push(h('div', { class: 'sr-quiet' }, `${QUIET_WORDS[m]}: `, quiet.map((l, i) => [i ? ', ' : '', l.label])));
    this.railRows.replaceChildren(...rows);
    this.railRows.dataset.gap = String(gap);
  }

  renderAgent(): void {
    // The whole board's numbers (the server's total and counts by state), not the rows drawn as strips; the parts add up to
    // the total.
    const { total, byState: s } = this.strips.boardCounts();
    const c = (...k: ActionState[]) => k.reduce((t, x) => t + (s[x] ?? 0), 0);
    const parts: [number, string][] = [
      [c('drafted', 'rejected'), 'wait for a person'],
      [c('approved'), 'are approved and held'],
      [c('submitted', 'retrying', 'acknowledged', 'done'), 'have gone out'],
      [c('withdrawn'), 'were withdrawn'],
      [c('reversed'), 'were reversed'],
    ];
    const known = parts.reduce((a, [n]) => a + n, 0);
    if (total > known) parts.push([total - known, 'are in other states']);
    const said = parts.filter(([n], i) => n > 0 || i === 0);
    const auto = this.ctx.mode() === 'auto';
    this.agentBody.replaceChildren(
      h('p', null, 'The agent has ', h('b', null, `${fmtNum(total)} actions`), ' on the board today: ',
        said.map(([n, words], i) => [i ? (i === said.length - 1 ? ' and ' : ', ') : '', h('b', { 'data-n': String(n) }, fmtNum(n)), ` ${words}`]), '.'),
      h('p', { class: 'sr-sub' }, 'Each strip opens its checks before it is sent and its receipt after: inputs, checks, rules, model and tokens, and what the target system answered.'),
      h('div', { class: 'sr-tiers' }, auto
        ? 'Auto: actions the rules let the agent take alone go out when their veto window closes. The rest wait for the person their rules name.'
        : 'Approval: every action waits for the person its rules name. Auto lets the agent send the ones its rules allow, after a veto window.'));
    this.setMeta('agent', this.agentMeta());
  }

  renderClock(animate: boolean): void {
    const a = this.model.asOf;
    const t = this.asOfT;
    const date = fmtDate(t);
    this.setMeta('clock', this.clockMeta());
    if (!a) {
      this.clockBody.replaceChildren(h('p', null, `As of ${date}. Drag the playhead in the strip to see the rules in force on any date.`));
      return;
    }
    const st = asOfState(a, t);
    const n = st.claims.length;
    const diff = Math.round((st.reprice - st.reproduce) * 100) / 100;
    // Day and month of the versions' dates ("29 Sep"), from the data.
    const dm = (d: string, fallback: string) => (d ? fmtDate(d).replace(/ \d{4}$/, '') : fallback);
    const corrected = dm(a.rule.publishedCn, '29 Sep'), liveOn = dm(a.rule.deployedCn, '9 Oct');
    let text: (string | Node)[] = [];
    switch (st.phase) {
      // Without the versions' dates (none came with the data), the clock says what it knows instead of guessing a phase.
      case 'before': text = a.rule.publishedFr
        ? [`As of ${date}, CMS hasn't published the FY2027 weights. Discharges from 1 October 2026 will group under MS-DRG v44.`]
        : [`As of ${date}, `, h('b', null, `${fmtNum(n)} claims`), ` priced on ${a.rule.reproduce || 'the weights then in use'}.`];
        break;
      case 'published': text = [`As of ${date}, the August final rule (`, h('b', null, a.rule.reproduce), ') holds the FY2027 weights. They take effect for discharges from 1 October.']; break;
      case 'corrected': text = [`On ${corrected} CMS corrected the FY2027 weights (`, h('b', null, a.rule.reprice), '), two days before they take effect. This system\'s pricer still holds the August ones.']; break;
      case 'pricing': text = n
        ? [`As of ${date}, `, h('b', null, `${fmtNum(n)} FY2027 claims`), ` have been priced on the August weights. The corrected weights reach the pricer on ${liveOn}.`]
        : [`FY2027 begins on ${date.replace(/ \d{4}$/, '')}. Its claims price on the August weights, because the correction isn't in the pricer yet.`];
        break;
      case 'deployed': text = [`The corrected weights went live in the pricer on ${liveOn}. `, h('b', null, `${fmtNum(n)} claims`),
        ' priced before then reproduce on the August weights; repriced, they move ', h('b', { class: diff >= 0 ? 't-blue' : 't-accent' }, `${diff >= 0 ? '+' : '−'}${fmtNum(Math.abs(diff), 'usd_cents')}`), ' in total.'];
        break;
    }
    const v1 = h('span', { class: 'v' }), v2 = h('span', { class: `v${st.phase === 'deployed' ? ' cn' : ''}` });
    const pair = n ? h('div', { class: 'sr-pair' },
      h('div', null, h('div', { class: 'k' }, 'Reproduce, as priced then'), v1, h('div', { class: 'd' }, a.rule.reproduce)),
      h('div', null, h('div', { class: 'k' }, 'Reprice, with the correction'), v2, h('div', { class: 'd' }, `${a.rule.reprice}${st.phase === 'deployed' ? ' · live' : ' · not live yet'}`))) : null;
    const prev = this.clockBody.querySelectorAll<HTMLElement>('.sr-pair .v');
    const from1 = Number(prev[0]?.dataset.to ?? 0), from2 = Number(prev[1]?.dataset.to ?? 0);
    this.clockBody.replaceChildren(h('p', null, ...text), pair ?? '', h('div', { class: 'sr-tiers' }, 'Drag the playhead to see the rules in force on any date; it snaps to the days that matter.'));
    if (!pair) return;
    v1.dataset.to = String(st.reproduce);
    v2.dataset.to = String(st.reprice);
    // Cents, as the difference is: the two sides and their difference round the same way.
    if (animate) {
      void countUp(v1, st.reproduce, { from: from1, format: 'usd_cents', ms: 380 });
      void countUp(v2, st.reprice, { from: from2, format: 'usd_cents', ms: 380 });
    } else {
      v1.textContent = fmtNum(st.reproduce, 'usd_cents');
      v2.textContent = fmtNum(st.reprice, 'usd_cents');
    }
  }

  /** Each headline number names its receipts; pointing at it lists them with their amounts. */
  bindReceipts(parts: HeadlinePart[], pool: Receipt[] | undefined): void {
    const rail = this.ctx.shell.rail.el;
    const byKey = new Map<string, NumPart>();
    parts.forEach((p, i) => { if (isNum(p)) byKey.set(p.key ?? `#${i}`, p); });
    const over = (e: Event) => {
      const el = (e.target as Element | null)?.closest<HTMLElement>('.hl .hn[data-receipts]');
      const p = el ? byKey.get(el.dataset.key ?? '') : undefined;
      if (!el || !p) return;
      // Beside the rail, level with the number, so the sentence it belongs to stays readable.
      const r = el.getBoundingClientRect();
      tip.show(receiptTable(p, pool, (id) => this.model.hospitals.get(id) ?? leakById(this.model, id)?.label), { x: rail.getBoundingClientRect().right - 2, y: r.top - 28 });
    };
    const out = (e: Event) => { if ((e.target as Element | null)?.closest('.hl .hn[data-receipts]')) tip.hide(80); };
    rail.addEventListener('pointerover', over);
    rail.addEventListener('pointerout', out);
    this.ctx.cleanup(() => { rail.removeEventListener('pointerover', over); rail.removeEventListener('pointerout', out); });
  }

  // River ------------------------------------------------------------------------------------------------------------------

  updateHead(): void {
    const m = this.measure;
    this.legendHost.replaceChildren(legend(LEGEND[m]));
    const from = fmtDate(this.model.window.from), to = fmtDate(this.model.window.to || this.nowMs);
    // What the settings' figures and the end of the center line mean, so the two explain each other (P0's definitions).
    const text: Record<Measure, string> = {
      dollars: 'Width: dollars, each encounter repriced once with all its changes. Each setting flows in as billed, plus what coding '
        + 'missed; the center line ends at the expected payment where billing and the record agree. The difference is the gap.',
      count: 'Width: encounters, each counted once at its first leak. The center line carries the encounters with no finding.',
      quality: 'Width: quality measure entries the findings move. Every encounter keeps one record of its own along the center line.',
    };
    this.river.setCaption(`${text[m]} Discharges ${from} to ${to}.`);
  }

  setMeasure(m: Measure): void {
    if (m === this.measure) return;
    const go = () => {
      this.measure = m;
      this.seg.set(m);
      this.river.setMeasure(m);
      this.updateHead();
      this.updateSpine();
      this.renderRows();
      this.setMeta('leaks', this.leaksMeta());
      if (this.selected) this.openPanel(this.selected);
    };
    if (this.model.measures.has(m)) { go(); return; }
    this.seg.set(m);
    void this.ctx.api.river(m).then((r) => { merge(this.model, r); this.river.setModel(this.model, this.measure); go(); }).catch(() => this.seg.set(this.measure));
  }

  onHover(id: string | null): void {
    for (const b of this.railRows.querySelectorAll<HTMLElement>('.sr-row')) b.classList.toggle('on', b.dataset.leak === id || b.dataset.leak === this.selected);
  }

  selectLeak(id: string | null): void {
    this.selected = id;
    this.river.select(id);
    this.onHover(null);
    if (!id) { this.ctx.shell.panel.close(); return; }
    this.openPanel(id);
    this.ctx.shell.rail.open('leaks');
  }

  openPanel(id: string): void {
    const L = leakById(this.model, id);
    if (!L) return;
    this.ctx.shell.panel.open(leakPanel(this.model, L, this.measure, { encounter: (e) => void this.openEncounter(e) }));
    if (!L.encounters.length) void this.fetchEncounters(id);
    else void this.leadRows(L);
  }

  /** The listed rows lead with what matters most in their encounters, with plain names beside the codes, once each
   * encounter's details arrive. */
  private async leadRows(L: LeakM): Promise<void> {
    const list = [...L.encounters.filter((x) => x.reference), ...L.encounters.filter((x) => !x.reference)].slice(0, 8);
    await Promise.all(list.map(async (e) => {
      const d = await this.ctx.api.encounter(e.csn).catch(() => null);
      const lead = d && d.csn === e.csn ? cardLead(d, L.types) : null;
      const row = document.querySelector<HTMLElement>(`.side .sp-enc[data-csn="${e.csn}"]`);
      if (lead && row && this.selected === L.id) leadRow(row, lead);
    }));
  }

  /** A river without encounter lists asks the encounters endpoint, once for each of the leak's finding types. */
  async fetchEncounters(id: string): Promise<void> {
    const L = leakById(this.model, id);
    if (!L) return;
    const lists = await Promise.all(L.types.map((type) => this.ctx.api.encounters({ type, limit: 12, ...(this.model.hospital ? { hospital: this.model.hospital } : {}) } as never).catch(() => [])));
    const byCsn = new Map<string, (typeof lists)[number][number]>();
    for (const r of lists.flat()) if (!byCsn.has(r.csn)) byCsn.set(r.csn, r);
    const size = (r: { dollars_delta?: unknown }) => Math.abs(Number(r.dollars_delta ?? 0));
    const rows = [...byCsn.values()].sort((a, b) => Number(!!b.case_id) - Number(!!a.case_id) || size(b) - size(a));
    if (!rows.length || this.selected !== id) return;
    L.encounters = rows.slice(0, 12).map((r) => ({
      csn: r.csn, caseId: r.case_id ?? null, reference: !!r.case_id, leak: id, dir: L.dominant, setting: r.setting ?? '', hospitalId: r.hospital_id ?? '',
      hospital: this.model.hospitals.get(r.hospital_id ?? '') ?? r.hospital_id ?? '', payerId: r.payer_id ?? '', discharge: r.discharge_ts ?? '',
      summary: String(r.summary ?? `${r.findings ?? 1} findings`), change: null, v: { count: 1, dollars: Number(r.dollars_delta ?? 0), quality: 0 },
      atRisk: typeof r.dollars_at_risk === 'number' ? r.dollars_at_risk : null, defense: null, attribution: [],
    }));
    this.openPanel(id);
  }

  /** The board as the server has it, after a demo has played its presses here. */
  async resync(): Promise<void> {
    const board = await this.ctx.api.actionBoard().catch(() => null);
    if (!board) return;
    this.strips.set(board.items as StripAction[], board);
    this.renderAgent();
    void this.loadVetoCount();
  }

  /** How many tier 1 drafts the board holds (the veto windows in Auto): the server's total for that filter. */
  async loadVetoCount(): Promise<void> {
    if (this.ctx.api.state.mode !== 'live' || !this.actionsLive) return;
    const b = await this.ctx.api.actionBoard({ state: 'drafted', tier: 'auto', limit: 1, events: 0 } as never).catch(() => null);
    if (b) { this.strips.setAutoDrafted(b.total); this.renderAgent(); }
  }

  /** The registry's rule titles and citations, for the receipts (no registry in fixture mode: the citations stand alone). */
  async loadRules(): Promise<void> {
    const rules = await this.ctx.api.rules().catch(() => []);
    for (const r of rules) this.rules.set(r.rule_id, { title: r.title, citation: r.citation });
  }

  // Cross-lighting: a strip pointed at lights its leak, its setting and its hospital ----------------------------------------

  focusAction(a: StripAction | null): void {
    if (this.flying) return;
    if (!a) {
      this.river.setHover(null);
      this.river.lightSetting(null);
      this.spine.light(null);
      return;
    }
    const w = this.where(a);
    this.river.setHover(w.leak);
    this.river.lightSetting(w.setting);
    this.spine.light(a.hospital_id ?? null);
    if (!this.whereOf.has(a.action_id) && a.csn && this.ctx.api.state.mode === 'live') {
      // The encounter's own findings say which leak the action closes; once known, the light moves there.
      this.whereOf.set(a.action_id, w);
      void this.ctx.api.encounter(a.csn).then((d) => {
        const types = new Map(d.findings.map((f) => [f.finding_id, f.type]));
        const leak = ((a.finding_ids as string[] | undefined) ?? []).map((id) => LEAK_OF_TYPE[types.get(id) ?? '']).find(Boolean) ?? w.leak;
        const setting = SETTING_OF[d.setting] ?? (d.template === 'births' ? 'births' : d.setting) ?? w.setting;
        this.whereOf.set(a.action_id, { leak, setting });
        const el = this.strips.stripEl(a.action_id);
        if (el?.matches(':hover')) { this.river.setHover(leak); this.river.lightSetting(setting); }
      }).catch(() => undefined);
    }
  }

  /** An action's leak and setting: from its encounter's details when fetched, from a listed encounter, else from its kind. */
  private where(a: StripAction): { leak: string | null; setting: string | null } {
    const known = this.whereOf.get(a.action_id);
    if (known) return known;
    const listed = this.model.leaks.flatMap((l) => l.encounters).find((e) => e.csn === a.csn);
    const setting = a.setting ?? (listed ? SETTING_OF[listed.setting] ?? listed.setting : null) ?? MODULE_SETTING[a.module ?? ''] ?? null;
    if (a.leak) return { leak: a.leak, setting };
    if (listed) return { leak: listed.leak, setting };
    const p = (a.payload ?? {}) as { add?: unknown[]; remove?: unknown[] };
    const leak = a.kind === 'cdi_query' ? 'no_doc'
      : a.kind === 'charge_correction' ? (a.module === 'profee' || a.module === 'emergency' ? 'level' : 'invalid')
        : a.kind === 'claim_hold' || a.kind === 'void_claim' ? (a.module === 'status' ? 'status' : 'not_coded')
          : a.kind === 'problem_list_add' || a.kind === 'birth_certificate_correction' || a.kind === 'quality_fix' ? 'mismatch'
            : a.kind === 'appeal' ? 'unsupported'
              : Array.isArray(p.remove) && p.remove.length && !(Array.isArray(p.add) && p.add.length) ? 'unsupported'
                : a.module === 'quality' ? 'poa' : 'not_coded';
    return { leak, setting };
  }

  // The hospital spine -----------------------------------------------------------------------------------------------------

  updateSpine(): void {
    const m = this.measure;
    const by = new Map<string, number>();
    for (const l of this.system.leaks) for (const [id, v] of Object.entries(l.byHospital[m] ?? {})) by.set(id, (by.get(id) ?? 0) + Math.abs(v));
    const items: SpineItem[] = [...by.entries()].map(([id, v]) => ({ id, v, name: this.system.hospitals.get(id) ?? id }));
    this.spine.set(items, m);
  }

  /** One hospital's river: from the server (hospital=), or, when the data can't filter (fixtures), the system's leaks
   * scaled to that hospital's receipts. */
  private hospitalRiver(id: string): Promise<RiverModel | null> {
    let p = this.byHospital.get(id);
    if (!p) {
      p = this.ctx.api.river('dollars', { hospital: id } as never).then((r) => {
        const m = fromRiver(r, this.names());
        if (m.hospital === id) {
          if (m.asOf) fillAsOfDates(m.asOf, this.versions);
          return m;
        }
        return scaledToHospital(this.system, id);
      }).catch(() => scaledToHospital(this.system, id));
      this.byHospital.set(id, p);
    }
    return p;
  }

  /** Pointing at a hospital eases the river to its leaks (after a short dwell); leaving goes back to the kept one. */
  previewHospital(id: string | null): void {
    clearTimeout(this.hoverTimer);
    this.hoverTimer = window.setTimeout(() => void this.showRiver(id ?? this.spine.pickedId), id ? 140 : 260);
  }

  private async showRiver(id: string | null): Promise<void> {
    const next = id ? await this.hospitalRiver(id) : this.system;
    if (!next || next === this.model) return;
    if ((id ?? this.spine.pickedId) !== (next.hospital ?? null) && id !== null && next.hospital !== id && next !== this.system) return;
    this.model = next;
    this.river.swapModel(next, 700);
    this.renderRows();
    this.setMeta('leaks', this.leaksMeta());
    this.renderClock(false);
    if (this.selected && !leakById(next, this.selected)) this.selectLeak(null);
    else if (this.selected) this.openPanel(this.selected);
  }

  /** A click keeps a hospital: the river, the rail's leaks and the strips are that hospital's until it is let go. */
  async pickHospital(id: string | null): Promise<void> {
    this.spine.setPicked(id);
    this.ctx.setScope({ hospital: id, encounter: null });
    await this.showRiver(id);
    const board = id && this.ctx.api.state.mode === 'live' && this.actionsLive
      ? await this.ctx.api.actionBoard({ hospital: id } as never).catch(() => null) : null;
    this.strips.setFilter(id, board);
  }

  // The camera -------------------------------------------------------------------------------------------------------------

  /** The corner the river shrinks into while an encounter takes the stage: the stage's top-right corner, in stage pixels
   * from the top and right. */
  minimapSpot() {
    const gut = rem(16 / 15);
    return { top: gut, right: gut, width: rem(18.67), height: rem(11.2) };
  }

  /** Fly into an encounter: the river shrinks into its corner as a mini-map, the encounter's leak band rings once, and the
   * encounter's replay takes the stage. */
  async openEncounter(e: EncounterM): Promise<void> {
    await this.flyInto(e);
    await this.enterReplay(e);
  }

  /** The first half of the camera move. A still copy of the river shrinks into the stage's top-right corner while
   * everything else fades; the copy sits on the stage itself, outside the view, so the route can change under it and
   * the encounter's replay comes in while the river is still on its way. In the corner the copy rings once on the
   * encounter's leak band and fades (the encounter view keeps that corner for its rules control). Resolves when the
   * route can change. */
  async flyInto(e: EncounterM): Promise<void> {
    if (this.flying) return;
    this.flying = true;
    this.warmEncounter(e.csn);
    this.ctx.shell.panel.close();
    tip.hide();
    this.river.setHover(null);
    const spot = this.minimapSpot();
    const st = this.ctx.shell.stage.getBoundingClientRect();
    const r = this.drawEl.getBoundingClientRect();
    const k = Math.min(spot.width / r.width, (spot.height - 21) / r.height);
    const tx = st.right - spot.right - spot.width - r.left + (spot.width - r.width * k) / 2;
    const ty = st.top + spot.top - r.top;
    const band = this.river.bandPoint(e.leak);
    const ghost = this.ghost(r, st);
    this.drawEl.style.visibility = 'hidden';
    for (const el of this.camOut()) el.classList.add('cam-out');
    this.ctx.setScope({ hospital: e.hospitalId || null, encounter: { csn: e.csn, label: `Encounter ${e.csn}` } });
    // The way back grows the river out of the same corner, with the leak lit.
    sceneMinimap.remember(new DOMRect(st.right - spot.right - spot.width, st.top + spot.top, spot.width, spot.height), e.csn, e.leak);
    // In the corner it is a small card: a hairline and a radius that stay 1 px and 4 px at its scale, its words gone.
    ghost.style.outlineWidth = `${1 / k}px`;
    ghost.style.borderRadius = `${4 / k}px`;
    void ghost.offsetWidth;
    ghost.classList.add('small');
    ghost.style.transform = `translate(${tx}px, ${ty}px) scale(${k})`;
    const ring = band ? { x: r.left + tx + band.x * k, y: r.top + ty + band.y * k } : null;
    void this.land(ghost, ring, e.dir === 'down' ? 'accent' : 'blue');
    // The strips and the river's header have faded and the river is most of the way into its corner.
    await wait(340);
  }

  /** What fades while the camera moves. */
  private camOut(): HTMLElement[] {
    return [this.strips.el, this.spine.el, this.riverEl.querySelector<HTMLElement>('.sc-head')].filter((x): x is HTMLElement => !!x);
  }

  /** A still copy of the river as it is now, laid over it on the stage itself. Canvases clone blank: their pixels are
   * copied. */
  private ghost(r: DOMRect, st: DOMRect): HTMLElement {
    const g = this.drawEl.cloneNode(true) as HTMLElement;
    const from = this.drawEl.querySelectorAll('canvas'), to = g.querySelectorAll('canvas');
    from.forEach((c, i) => {
      const d = to[i];
      if (!d || !c.width || !c.height) return;
      d.width = c.width;
      d.height = c.height;
      d.getContext('2d')?.drawImage(c, 0, 0);
    });
    g.classList.remove('cam');
    g.classList.add('sc-ghost');
    g.setAttribute('aria-hidden', 'true');
    g.inert = true;
    Object.assign(g.style, { left: `${r.left - st.left}px`, top: `${r.top - st.top}px`, width: `${r.width}px`, height: `${r.height}px`, transform: '', opacity: '', visibility: '' });
    this.ctx.shell.stage.append(g);
    this.ghostEl = g;
    return g;
  }

  /** The copy lands in its corner. Once the encounter view is on the stage (a first replay can take a moment; the copy
   * holds the corner meanwhile), the leak band rings once and the copy fades. It outlives the scene, so it keeps its
   * own clock. */
  private async land(ghost: HTMLElement, ring: { x: number; y: number } | null, color: 'accent' | 'blue'): Promise<void> {
    const shell = this.ctx.shell;
    const arrived = () => !ghost.isConnected || !this.flying
      || (location.hash.startsWith('#/encounter/') && shell.host.childElementCount + shell.body.childElementCount > 0);
    await wait(760);
    for (let i = 0; i < 40 && !arrived(); i++) await wait(100);
    if (!ghost.isConnected) return;
    if (ring) void ringOnce(ring, { color, ms: 1100 });
    await wait(450);
    ghost.style.opacity = '0';
    await wait(520);
    ghost.remove();
  }

  /** The way back when no encounter view took the stage: the river grows out of its corner again. */
  comeBack(): void {
    if (!this.flying) return;
    this.flying = false;
    this.ghostEl?.remove();
    this.ghostEl = null;
    for (const el of this.camOut()) el.classList.remove('cam-out');
    this.ctx.setScope({ hospital: this.spine.pickedId, encounter: null });
    this.drawEl.style.visibility = '';
    this.adoptMinimap();
  }

  /** While the camera moves, ask the server for what the encounter view asks for first (the encounter, then its replay
   * under the rules of its day), so the replay is computed by the time the view lands and the stage never waits empty. */
  private warmEncounter(csn: string): void {
    if (this.ctx.api.state.mode !== 'live') return;
    void this.ctx.api.encounter(csn)
      .then((d) => {
        const day = String((d as { versions?: { as_of?: string } }).versions?.as_of ?? '').slice(0, 10);
        return day ? this.ctx.api.replay(csn, { mode: 'reproduce', as_of: day }) : null;
      })
      .catch(() => undefined);
  }

  async enterReplay(e: EncounterM): Promise<void> {
    await this.ctx.navigate(`#/encounter/${encodeURIComponent(e.csn)}`);
  }

  /** Coming back from an encounter: start small in the corner the river went into and grow into the full river. */
  adoptMinimap(): void {
    const mr = sceneMinimap.lastRect;
    const lit = sceneMinimap.leak;
    sceneMinimap.forget();
    const r = this.drawEl.getBoundingClientRect();
    if (!mr || r.width < 10) { void this.river.settle(1200); return; }
    const k = Math.min(mr.width / r.width, (mr.height - 21) / r.height);
    this.drawEl.style.transform = `translate(${mr.left - r.left + (mr.width - r.width * k) / 2}px, ${mr.top - r.top}px) scale(${k})`;
    this.drawEl.style.opacity = '0.9';
    void this.drawEl.offsetWidth;
    this.drawEl.classList.add('cam');
    requestAnimationFrame(() => {
      this.drawEl.style.transform = '';
      this.drawEl.style.opacity = '';
      if (lit) { this.river.select(lit); setTimeout(() => { if (!this.selected) this.river.select(null); }, 1800); }
    });
  }

  // The horizon and the as-of playhead -------------------------------------------------------------------------------------

  setupStrip(changes: CwItem[]): void {
    const a = this.model.asOf;
    const detents = new Set<string>();
    for (const it of changes) if (it.effective_on) detents.add(it.effective_on);
    for (const k of this.keyIds.list) if (k.item.published_on) detents.add(k.item.published_on);
    if (a) for (const d of [a.rule.publishedFr, a.rule.publishedCn, a.rule.effective, a.rule.deployedCn]) if (d) detents.add(d);
    const layer = horizonLayer(changes, this.keyIds.list, this.hstate, this.piles);
    const note = h('span', { class: 'sc-note' }, 'Drag the playhead to see the rules in force on any date');
    this.axis = this.ctx.shell.strip.set({
      tags: [tag('sim')],
      note,
      legend: [
        { label: 'Effective · stem marks publication', swatch: 'tick', color: 'text' },
        { label: 'Other', swatch: 'solid', color: 'ink' },
        { label: 'Needs review', swatch: 'solid', color: 'accent' },
        { label: 'Proposed', swatch: 'hatch', color: 'blue', hatch: 'proposed' },
        { label: 'Expected', swatch: 'dash', color: 'ink' },
        { label: 'Live here', swatch: 'solid', color: 'blue' },
      ],
      axis: {
        domain: DOMAIN, future: 'forecast', minimap: false, playhead: this.nowMs, layers: [layer],
        detents: [...detents, this.nowMs],
        label: `Rule changes from ${fmtDate(DOMAIN[0])} to ${fmtDate(DOMAIN[1])}; the playhead is the as-of date`,
        onPlayhead: (t) => this.setAsOf(t, true),
        onView: (v) => {
          const all = v.t1 - v.t0 < 200 * DAY, names = v.t1 - v.t0 <= 184 * DAY;
          if (all !== this.hstate.allStems || names !== this.hstate.names) { this.hstate.allStems = all; this.hstate.names = names; this.axis?.redraw(); }
        },
      },
    });
    // The note shows whole or not at all: a narrow strip (the panel open) has no room for it.
    const wrap = note.parentElement;
    if (wrap) {
      const fit = () => { wrap.style.visibility = ''; if (wrap.scrollWidth > wrap.clientWidth + 1) wrap.style.visibility = 'hidden'; };
      const ro = new ResizeObserver(fit);
      ro.observe(wrap);
      this.ctx.cleanup(() => ro.disconnect());
    }
    const canvas = this.axis?.el;
    if (!canvas) return;
    canvas.addEventListener('pointermove', (e) => {
      const r = canvas.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      const p = this.piles.piles.find((q) => Math.abs(q.x - x) < 7 && y >= q.y0 - 14 && y <= q.y1 + 4);
      if (!p) { tip.hide(60); return; }
      tip.show(pileTip(p), this.aboveStrip(r.left + p.x));
    });
    canvas.addEventListener('pointerleave', () => tip.hide(60));
  }

  /** A popover's anchor over the strip: centred on x, its foot on the strip's top edge, inside the stage. */
  aboveStrip(x: number): DOMRect {
    const st = this.ctx.shell.strip.el.getBoundingClientRect();
    const stage = this.ctx.shell.stage.getBoundingClientRect();
    const cx = Math.max(stage.left + 160, Math.min(stage.right - 160, x));
    return new DOMRect(cx - 1, st.top, 2, 0);
  }

  setAsOf(t: number, fromAxis: boolean): void {
    if (t > this.nowMs) {
      t = this.nowMs;
      if (fromAxis) void this.axis?.setPlayhead(t, { emit: false });
    }
    this.asOfT = t;
    this.asOfActive = t < this.nowMs - DAY;
    this.asOfTag.hidden = !this.asOfActive;
    this.asOfTag.textContent = this.asOfActive ? `As of ${fmtDate(t)}` : '';
    const a = this.model.asOf;
    if (a) {
      const st = asOfState(a, t);
      const mark: AsOfMark = {
        count: st.claims.length, dollars: Math.round((st.reprice - st.reproduce) * 100) / 100, phase: st.phase,
        label: st.phase === 'deployed' ? `repriced on ${a.rule.reprice}` : `priced on ${a.rule.reproduce}`, active: this.asOfActive,
      };
      this.river.setAsOf(mark, 0);
    }
    this.renderClock(true);
  }

  /** Drag the as-of playhead from one moment to another, with the demo's pointer on it. */
  async dragAsOf(from: number, to: number, ms: number): Promise<void> {
    const ax = this.axis;
    if (!ax) return;
    const cursor = document.querySelector<HTMLElement>('.demo-cursor');
    const r = ax.el.getBoundingClientRect();
    const xAt = (t: number) => { const v = ax.view; return r.left + 14 + ((t - v.t0) / (v.t1 - v.t0)) * (r.width - 28); };
    if (cursor) cursor.style.transition = 'opacity .3s ease';
    await tween(ms, (u) => {
      // The axis tells the strip's title and this scene (onPlayhead), as a hand on the playhead would.
      const t = from + (to - from) * u;
      void ax.setPlayhead(t);
      if (cursor) cursor.style.transform = `translate(${Math.round(xAt(t))}px, ${Math.round(r.top + 10)}px)`;
    }, ease.inOut).done;
    if (cursor) cursor.style.transition = '';
  }

  /** An invisible point on the page for the demo's pointer to glide to. */
  anchor(id: string, at: { x: number; y: number } | null): HTMLElement | null {
    if (!at) return null;
    let el = this.anchors.get(id);
    if (!el) {
      el = h('div', { class: 'sc-anchor', 'aria-hidden': 'true', style: 'position:fixed;width:2px;height:2px;pointer-events:none;' });
      document.body.append(el);
      this.anchors.set(id, el);
    }
    el.style.left = `${Math.round(at.x - 1)}px`;
    el.style.top = `${Math.round(at.y - 1)}px`;
    return el;
  }

  pilePoint(itemId: string | undefined): { x: number; y: number } | null {
    const ax = this.axis;
    const p = this.piles.piles.find((q) => q.items.some((i) => i.item_id === itemId));
    if (!ax || !p) return null;
    const r = ax.el.getBoundingClientRect();
    return { x: r.left + p.x, y: r.top + p.y0 + (p.y1 - p.y0) / 2 };
  }

  playheadPoint(): { x: number; y: number } | null {
    const ax = this.axis;
    if (!ax || ax.playhead == null) return null;
    const r = ax.el.getBoundingClientRect();
    const v = ax.view;
    return { x: r.left + 14 + ((ax.playhead - v.t0) / (v.t1 - v.t0)) * (r.width - 28), y: r.top + 12 };
  }
}

/** The system's leaks scaled to one hospital's receipts, for data that can't filter by hospital (fixture mode). */
function scaledToHospital(sys: RiverModel, id: string): RiverModel {
  const m: RiverModel = { ...sys, hospital: id, settings: sys.settings.map((s) => ({ ...s, total: { ...s.total }, atRisk: { count: 0, dollars: 0, quality: 0 } })), leaks: [], stages: sys.stages.map((s) => ({ ...s, v: { ...s.v } })) };
  const share: Record<Measure, number> = { count: 0, dollars: 0, quality: 0 };
  for (const k of MEASURES) {
    const all = gapOf(sys, k) || 1;
    share[k] = sys.leaks.reduce((a, l) => a + Math.abs(l.byHospital[k]?.[id] ?? 0), 0) / all;
  }
  m.leaks = sys.leaks.map((l) => {
    const r = (k: Measure) => (l.total[k] ? Math.abs(l.byHospital[k]?.[id] ?? 0) / l.total[k] : 0);
    const parts = l.parts.map((p) => ({
      ...p, v: { count: p.v.count * r('count'), dollars: p.v.dollars * r('dollars'), quality: p.v.quality * r('quality') },
      bySetting: Object.fromEntries(MEASURES.map((k) => [k, Object.fromEntries(Object.entries(p.bySetting[k]).map(([s, v]) => [s, v * r(k)]))])) as typeof p.bySetting,
    }));
    const total = { count: 0, dollars: 0, quality: 0 };
    for (const p of parts) for (const k of MEASURES) total[k] += p.v[k];
    return { ...l, parts, total, encounters: l.encounters.filter((e) => e.hospitalId === id), more: null, ifAnswered: l.ifAnswered ? { ...l.ifAnswered, amount: l.ifAnswered.receipts.find((x) => x.id === id)?.amount ?? l.ifAnswered.amount * share.dollars } : null };
  });
  for (const s of m.settings) for (const k of MEASURES) s.atRisk[k] = m.leaks.reduce((a, l) => a + l.parts.reduce((b, p) => b + (p.bySetting[k][s.id] ?? 0), 0), 0);
  for (const s of m.settings) for (const k of MEASURES) s.total[k] *= share[k] || 0;
  for (const st of m.stages) for (const k of MEASURES) st.v[k] *= share[k] || 0;
  m.encounters = sys.encounters != null ? Math.round(sys.encounters * share.count) : null;
  return m;
}

function receiptTable(p: NumPart, pool: Receipt[] | undefined, name: (id: string) => string | undefined): HTMLElement {
  const rows = receiptRows(p.receipts, pool, name);
  const money = p.format === 'dollars' || p.format === 'usd' || p.format === 'usd_compact' || p.format === 'signed_usd';
  const f = (v: number | undefined) => (v == null ? '–' : money ? fmtNum(v, 'usd_cents') : fmtNum(v));
  const total = rows.reduce((a, r) => a + Math.round((r.amount ?? 0) * 100), 0) / 100;
  const conditional = !!(p as NumPart & { conditional?: boolean }).conditional;
  return h('div', null,
    h('span', { class: 'h' }, `${money ? fmtNum(p.value, 'usd_cents') : fmtNum(p.value)} adds up from`),
    h('div', { class: 'rcpt' },
      rows.map((r) => [h('span', { class: 'r' }, String(r.label ?? r.id)), h('span', { class: 'a' }, f(r.amount))]),
      h('span', { class: 'r tot' }, total === p.value && money ? 'Total, to the cent' : 'Total'), h('span', { class: 'a tot' }, f(total))),
    conditional ? h('div', { class: 'faint' }, 'Conditional on each provider\'s answer; never added to missed dollars or a gate.') : null);
}

function pileTip(p: Pile): HTMLElement {
  const list = p.items.slice(0, 6);
  return h('div', null,
    h('span', { class: 'h' }, `${fmtDate(p.t)} · ${p.items.length} change${p.items.length === 1 ? '' : 's'}`),
    list.map((i) => h('div', null, h('b', null, i.title), i.published_on ? ` · published ${fmtDate(i.published_on)}` : '',
      i.kind === 'proposed' ? ' · proposed' : i.kind === 'expected' ? ' · expected' : '', i.status === 'needs_review' ? ' · needs review' : '')),
    p.items.length > list.length ? h('div', { class: 'faint' }, `and ${p.items.length - list.length} more in the change watch`) : null);
}

/** Whether the server has the actions' verb routes. Until it does, the strips play their buttons locally rather than post to a missing route. */
function actionVerbsLive(health: Health | null): boolean {
  const list = health?.paths ?? health?.routes;
  if (!Array.isArray(list)) return true;
  return list.some((x: unknown) => {
    const r = (typeof x === 'string' ? { path: x } : x ?? {}) as { method?: unknown; path?: unknown };
    return typeof r.path === 'string' && /\/actions\/\{[^}]+\}\/./.test(r.path) && (r.method == null || r.method === 'POST');
  });
}

/** As many whole sentences as fit in max characters (at least the first). */
function sentences(text: string, max: number): string {
  const all = text.split(/(?<=[.!?])\s+/);
  let out = '';
  for (const s of all) {
    if (out && out.length + s.length + 1 > max) break;
    out += (out ? ' ' : '') + s;
  }
  return out;
}

/** The encounter view says it draws the encounter (and keeps the mini-map) by exporting sceneCamera. */
async function encounterReady(): Promise<boolean> {
  try {
    const mod = (await import('../encounter/index')) as unknown as Record<string, unknown>;
    return mod.sceneCamera === true;
  } catch {
    return false;
  }
}

// The demo ----------------------------------------------------------------------------------------------------------------

function demo(ctx: ViewContext, into: boolean): Step[] {
  const S = step;
  const sc = () => live;
  let startMode = ctx.mode();
  const modeButton = (m: 'auto' | 'approval') =>
    [...document.querySelectorAll<HTMLButtonElement>('.topbar [aria-label="Mode"] button')].find((x) => x.textContent?.trim().toLowerCase() === m) ?? null;
  const biggest = () => { const s = sc(); return s ? biggestLeak(s.model, s.measure) ?? null : null; };
  // The story follows the reference case c1 (9100000001) and its coding change. When the data on screen doesn't have them
  // (a live population where c1's leaks carry nothing in the measure), it opens the biggest leak, goes into that leak's
  // first reference encounter and approves a strip of that encounter's that waits for approval.
  let csn = DEMO_CSN;
  let actionId = DEMO_ACTION;
  const storyLeak = () => {
    const s = sc();
    if (!s) return null;
    const k = s.measure;
    const mine = s.model.leaks.filter((l) => l.total[k] > 0 && l.encounters.some((e) => e.csn === DEMO_CSN)).sort((a, b) => b.total[k] - a.total[k]);
    return mine[0] ?? biggest();
  };
  const pickEncounter = (): EncounterM | undefined => {
    const s = sc();
    const open = s ? leakById(s.model, s.selected)?.encounters ?? [] : [];
    return open.find((x) => x.csn === DEMO_CSN) ?? open.find((x) => x.reference) ?? open[0];
  };
  const pickAction = (): string => {
    const list = sc()?.strips.list ?? [];
    const ok = (a: StripAction) => a.state === 'drafted' && a.tier !== 'auto' && a.tier !== 'escalate' && !(a.payload as { kept_ready?: boolean })?.kept_ready;
    const mine = list.filter((a) => ok(a) && a.csn === csn).sort((a, b) => Number(b.kind === 'coding_change') - Number(a.kind === 'coding_change'));
    return list.find((a) => a.action_id === DEMO_ACTION && ok(a) && a.csn === csn)?.action_id ?? mine[0]?.action_id
      ?? list.find((a) => ok(a) && a.kind === 'coding_change')?.action_id ?? list.find(ok)?.action_id ?? DEMO_ACTION;
  };
  const goInto = S.goto(`#/encounter/${DEMO_CSN}`);
  const encounter: Step[] = into
    ? [goInto, S.wait(5600), S.goto('#/scene'), S.wait(1600)]
    : [
      // The encounter view isn't drawing encounters yet: the camera stops in the corner, then comes back out.
      S.wait(2600),
      S.act(() => sc()?.comeBack()),
      S.wait(1600),
    ];
  return [
    S.act(() => {
      demoRunning = true;
      startMode = ctx.mode();
      const s = sc();
      if (!s) return;
      s.selectLeak(null);
      s.setMeasure('dollars');
      s.river.hold();
      ctx.shell.rail.open('leaks');
    }, 'headline'),
    S.wait(500),
    // 1. The system headline: its numbers count up while the river runs in and settles.
    S.act(() => Promise.all([ctx.shell.rail.play(), sc()?.river.settle(2600)])),
    S.wait(700),
    S.highlight('.rail .hl .hn[data-receipts]', { ring: 'blue', hold: 200, mark: 'receipts' }),
    S.act(() => { document.querySelector('.rail .hl .hn[data-receipts]')?.dispatchEvent(new PointerEvent('pointerover', { bubbles: true })); }),
    S.wait(3200),
    S.act(() => tip.hide()),
    // 2. The leak opens (c1's, the biggest in the fixture); the measure switch moves every width.
    S.highlight(() => { const s = sc(), b = storyLeak(); return s && b ? s.anchor('leak', s.river.leakPoint(b.id)) : null; }, { ring: false, hold: 100, mark: 'leak' }),
    S.act(() => { const b = storyLeak(); if (b) sc()?.river.setHover(b.id); }),
    S.wait(2000),
    S.highlight('.sc-head .seg button:nth-child(1)', { click: true, ring: false, hold: 2000 }),
    S.highlight('.sc-head .seg button:nth-child(3)', { click: true, ring: false, hold: 2000 }),
    S.highlight('.sc-head .seg button:nth-child(2)', { click: true, ring: false, hold: 1200 }),
    // 3. Its encounters appear in the panel, the reference case first.
    S.highlight(() => { const b = storyLeak(); return b ? sc()?.river.cardFor(b.id) ?? null : null; }, { click: true, ring: false, hold: 2400, mark: 'encounters' }),
    S.act(() => {
      csn = pickEncounter()?.csn ?? DEMO_CSN;
      (goInto as { route: string }).route = `#/encounter/${csn}`;
    }),
    S.highlight(() => document.querySelector(`.side .sp-enc[data-csn="${csn}"]`), { ring: false, hold: 2400 }),
    // 4. Into the reference case's encounter: the river shrinks into the mini-map, its leak band rings, the replay opens.
    S.act(async () => {
      const s = sc();
      const open = s ? leakById(s.model, s.selected)?.encounters ?? [] : [];
      const e = open.find((x) => x.csn === csn) ?? s?.model.leaks.flatMap((l) => l.encounters).find((x) => x.csn === csn);
      if (s && e) await s.flyInto(e);
    }, 'encounter'),
    ...encounter,
    // 5. Approve the correction in its strip, in Auto so the claim holds run their veto windows alongside.
    S.act(() => { actionId = pickAction(); ctx.shell.rail.open('agent'); }, 'approve'),
    S.highlight(() => modeButton('auto'), { click: true, ring: 'blue', hold: 1500 }),
    S.highlight(() => document.querySelector(`.sc-fs[data-action="${actionId}"] [data-verb="receipt"]`), { click: true, ring: false, hold: 3200 }),
    S.highlight(() => document.querySelector(`.sc-fs[data-action="${actionId}"] [data-verb="approve"]`), { click: true, ring: 'blue', hold: 4600 }),
    // 6. Drag the as-of across the FY2027 weight correction.
    S.act(async () => {
      const s = sc();
      if (!s) return;
      s.strips.toggleReceipt(actionId, false);
      s.strips.scrollToTop();
      ctx.shell.rail.open('clock');
      s.setMeasure('count');
      await s.axis?.zoomRange('2026-07-20', '2026-11-20', 700);
      await s.axis?.setPlayhead('2026-09-21', { animate: true });
    }, 'asof'),
    S.highlight(() => { const s = sc(); return s ? s.anchor('play', s.playheadPoint()) : null; }, { ring: false, hold: 200 }),
    S.act(() => sc()?.dragAsOf(toMs('2026-09-21'), toMs('2026-10-01T12:00:00'), 1800)),
    S.wait(1600),
    S.act(() => sc()?.dragAsOf(toMs('2026-10-01T12:00:00'), toMs('2026-10-08T12:00:00'), 3600)),
    S.wait(1000),
    S.act(async () => {
      const s = sc();
      if (!s) return;
      await s.dragAsOf(toMs('2026-10-08T12:00:00'), toMs('2026-10-09T12:00:00'), 1100);
      const card = s.river.cardFor('reported');
      if (card) void ringOnce(card, { color: 'blue' });
      s.hstate.lit = 'deployed';
      s.axis?.redraw();
    }),
    S.wait(4400),
    // 7. The January 2027 maternity change, ahead on the horizon.
    S.act(async () => {
      const s = sc();
      if (!s) return;
      s.hstate.lit = s.keyIds.cpt?.item_id ?? null;
      s.setMeasure('dollars');
      await s.axis?.zoomRange('2026-11-01', '2027-03-01', 800);
      await s.dragAsOf(s.asOfT, s.nowMs, 1300);
    }, 'january'),
    S.highlight(() => { const s = sc(); return s ? s.anchor('jan', s.pilePoint(s.keyIds.cpt?.item_id)) : null; }, { ring: 'accent', hold: 300 }),
    S.act(() => {
      const s = sc();
      const it = s?.keyIds.cpt;
      const pt = s?.pilePoint(it?.item_id);
      if (!s || !it || !pt) return;
      tip.show(h('div', null,
        h('span', { class: 'h' }, `${fmtDate(it.effective_on ?? '2027-01-01')} · ${it.title}`),
        h('div', null, sentences(it.summary ?? '', 220)),
        s.forecast ? h('div', { class: 'tags' }, h('b', null, `${fmtNum(s.forecast.episodes)} ${s.forecast.label}`), tag('forecast')) : null),
      s.aboveStrip(pt.x));
      const births = document.querySelector<HTMLElement>('.sc-set[data-setting="births"]');
      if (births) void ringOnce(births, { color: 'accent' });
    }),
    S.wait(5400),
    S.act(async () => {
      tip.hide();
      const s = sc();
      if (s) { s.hstate.lit = null; await s.axis?.reset(700); }
      if (ctx.mode() !== startMode) modeButton(startMode)?.click();
      demoRunning = false;
      // Live, the demo played its presses here: the board goes back to what the server has.
      if (s?.actionsLive && ctx.api.state.mode === 'live') await s.resync();
    }),
    S.wait(800, 'end'),
  ];
}

export default defineView({
  id: 'scene',
  title: 'System',
  async mount(ctx): Promise<ViewInstance> {
    const autoplay = new URLSearchParams(location.search).has('autoplay');
    ctx.setScope({ hospital: null, serviceLine: null, encounter: null });
    const [hl, river, board, changes, versions, into, health] = await Promise.all([
      ctx.api.headline('system').catch(() => null),
      ctx.api.river('dollars').catch(() => null),
      ctx.api.actionBoard().catch(() => null),
      ctx.api.changes().catch(() => null),
      ctx.api.versions('msdrg_weights').catch(() => [] as Version[]),
      encounterReady(),
      ctx.api.state.mode === 'fixture' ? Promise.resolve(null) : ctx.api.health().catch(() => null),
    ]);
    if (!river) {
      await ctx.shell.rail.set({ eyebrow: 'The system', headline: ['The gap river has no data yet.'], lede: 'Start the app server, or open the app with ?data=fixtures.' });
      return {};
    }
    const scene = new Scene(ctx, river, hl, board, changes?.items ?? [], versions, actionVerbsLive(health));
    live = scene;
    const rail = scene.railContent();
    const ready = ctx.shell.rail.set(rail.content, { animate: !autoplay && !demoRunning });
    void ready.then(() => { void rail.cond?.play(); });
    scene.bindReceipts(rail.all, hl?.receipts);
    ctx.on('action', (msg: ActionEventMessage) => { scene.strips.apply(msg); scene.renderAgent(); });
    void scene.loadVetoCount();
    void scene.loadRules();
    ctx.onMode((m) => { scene.strips.setMode(m); scene.renderAgent(); });
    ctx.keys([
      { key: '1', label: 'Width by encounters', run: () => scene.setMeasure('count') },
      { key: '2', label: 'Width by dollars, each encounter repriced once', run: () => scene.setMeasure('dollars') },
      { key: '3', label: 'Width by quality measure entries', run: () => scene.setMeasure('quality') },
      { key: 'Escape', label: 'Let go of the hospital kept on the spine', run: () => { if (scene.spine.pickedId) void scene.pickHospital(null); } },
    ]);
    // Measures the payload doesn't carry arrive one at a time.
    for (const m of MEASURES) if (!scene.model.measures.has(m)) void ctx.api.river(m).then((r) => merge(scene.model, r)).catch(() => undefined);
    ctx.demo(demo(ctx, into));
    if (sceneMinimap.lastRect) requestAnimationFrame(() => scene.adoptMinimap());
    else if (autoplay && !demoRunning) scene.river.hold();
    else void scene.river.settle(1600);
    ctx.cleanup(() => { if (!location.hash.startsWith('#/encounter/')) sceneMinimap.forget(); });
    await ready;
    return { unmount() { scene.destroy(); } };
  },
});

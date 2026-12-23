// The ladder: what the claim comes to. The rungs are the DRGs of one family (or the levels of a visit), set at their
// weights; the billed claim sits on its rung, and one reprice with every change applied slides to the rung the evidence
// supports. The move happens when the replay reaches the evidence that causes it.

import { countUp, fmtNum, h, ringOnce, s, swatch, tween, ease, type Child } from '../../kit';
import { codeText, drgTitle, MODIFIER_WORDS, money, ruleCite, shortExclusion, type Ladder, type ProClaim } from './model';

interface Placed { id: string; y: number }

export class LadderView {
  readonly el: HTMLElement;
  private markers: { rec: SVGGElement; bill: SVGGElement } | null = null;
  private ys = new Map<string, number>();
  private moved = false;
  private deltaEl: HTMLElement;
  private stateEl: HTMLElement;
  private recY = 0;
  private tw: { cancel(): void } | null = null;
  /** The recomputed rung's words, which light up once the evidence moves the claim there. */
  private recEls: SVGElement[] = [];
  private rungEls = new Map<string, SVGElement>();

  constructor(readonly l: Ladder) {
    // A DRG the evidence leaves where it is reads as one line (the rung it holds on), so a what-if beside it has the room
    if (l.kind === 'drg' && !l.scenario && l.billed === l.recomputed) {
      const r = l.rungs.find((x) => x.id === l.billed) ?? l.rungs[0]!;
      this.deltaEl = h('b', { class: 'dv same' }, 'Same DRG');
      this.stateEl = h('span', { class: 'st' });
      this.el = h('div', { class: 'ladder k-drg held', 'data-ladder': l.id },
        h('div', { class: 'lad-h' }, h('span', { class: 'lt' }, l.title)),
        l.sub ? h('div', { class: 'lad-sub', title: l.subTitle ?? l.sub }, l.sub) : null,
        h('div', { class: 'lad-one' }, swatch('solid', 'text'), h('span', { class: 'drg' }, r.label), h('span', { class: 't' }, r.title,
          r.weight != null ? h('span', { class: 'w' }, ` · weight ${fmtNum(r.weight, 'weight')}`) : null),
          h('span', { class: 'p' }, money(r.amount, l.cents)), h('span', { class: 'k' }, 'holds')));
      return;
    }
    const W = 396, rowMin = 27, padT = 9, padB = 6;
    const vals = l.rungs.map((r) => (l.unit === 'weight' ? r.weight ?? r.amount ?? 0 : r.amount ?? 0));
    const hiV = Math.max(...vals), loV = Math.min(...vals);
    const n = l.rungs.length;
    const span = Math.max(rowMin * (n - 1), n > 1 ? 44 : 0);
    // Proportional to weight, with room for each rung's words
    const order = l.rungs.map((r, i) => ({ id: r.id, v: vals[i]! })).sort((a, b) => b.v - a.v);
    const placed: Placed[] = order.map((o) => ({ id: o.id, y: padT + (hiV === loV ? 0 : ((hiV - o.v) / (hiV - loV)) * span) }));
    for (let i = 1; i < placed.length; i++) placed[i]!.y = Math.max(placed[i]!.y, placed[i - 1]!.y + rowMin);
    for (const p of placed) this.ys.set(p.id, p.y);
    const H = (placed[placed.length - 1]?.y ?? padT) + padB + 12;
    const svg = s('svg', { class: 'ladder-svg', viewBox: `0 0 ${W} ${H}`, width: '100%', height: H, 'aria-hidden': 'true' });
    const U1 = 4, U2 = 32;
    svg.append(s('line', { x1: U1, y1: 2, x2: U1, y2: H - 4, class: 'upr' }), s('line', { x1: U2, y1: 2, x2: U2, y2: H - 4, class: 'upr' }));
    for (const r of l.rungs) {
      const y = this.ys.get(r.id)!;
      const bad = l.billedBad && r.id === l.billed;
      svg.append(s('line', { x1: U1, y1: y, x2: U2, y2: y, class: 'rung' }));
      const rl = s('text', { x: 42, y: y + 5, class: `rl${bad ? ' bad' : ''}` }, r.label);
      svg.append(rl);
      const tx = Math.max(104, 42 + r.label.length * 8.4 + 10);
      const room = Math.floor((W - (l.cents ? 92 : 80) - tx) / 6.1);
      const words = r.title.length > room ? `${r.title.slice(0, Math.max(8, room - 1)).trimEnd()}…` : r.title;
      svg.append(s('text', { x: tx, y: y + 5, class: 'rt' }, words));
      if (r.weight != null && l.unit === 'weight') svg.append(s('text', { x: tx, y: y + 18, class: 'rw' }, `weight ${fmtNum(r.weight, 'weight')}`));
      const rp = s('text', { x: W - 2, y: y + 5, class: 'rp', 'text-anchor': 'end' }, money(r.amount, l.cents));
      svg.append(rp);
      if (r.id === l.recomputed && l.recomputed !== l.billed) this.recEls.push(rl, rp);
      this.rungEls.set(r.id, rl);
    }
    const by = this.ys.get(l.billed) ?? padT;
    this.recY = by;
    const bill = s('g', { class: `mk bill${l.billedBad ? ' bad' : ''}`, transform: `translate(0 ${by})` },
      s('rect', { x: U1 + 2, y: -6, width: 12, height: 12, rx: 1 }));
    const rec = s('g', { class: 'mk rec', transform: `translate(0 ${by})` },
      s('rect', { x: U2 - 14, y: -6, width: 12, height: 12, rx: 1, fill: 'url(#ccc-hatch-blue)' }));
    svg.append(bill, rec);
    this.markers = { rec, bill };
    this.deltaEl = h('b', { class: 'dv' }, money(0));
    const deltaBox = h('span', { class: 'dvb' }, l.risk ? h('span', { class: 'dk' }, 'at risk') : l.ifYes ? h('span', { class: 'dk' }, 'if documented') : null, this.deltaEl);
    this.stateEl = h('span', { class: 'st' });
    const head = h('div', { class: 'lad-h' },
      h('span', { class: 'lt' }, l.title),
      l.scenario ? h('span', { class: 'tag proposed', title: 'A what-if on the same codes' }, 'What-if') : null);
    const keys = h('div', { class: 'lad-k' },
      h('span', { class: 'k', title: l.risk ? 'The codes as billed' : '' }, l.billedBad ? swatch('outline', 'accent') : swatch('solid', 'text'), l.risk ? 'Billed' : l.ifYes ? 'Every change' : 'Billed'),
      h('span', { class: 'k', title: l.risk ? 'With every documented code' : l.ifYes ? 'If the physician\'s answer documents it' : '' }, swatch('hatch', 'blue', 'proposed'),
        l.risk ? 'Documented' : l.ifYes ? `If ${l.ifWhat ? lowerFirst(l.ifWhat) : 'the condition'} is documented` : 'One reprice, every change'),
      h('span', { class: 'spacer' }), deltaBox);
    const state = h('div', { class: 'lad-s' }, this.stateEl);
    // The codes that take no step on the ladder, each with the reason: no CC or MCC, or one that doesn't count beside
    // this principal diagnosis (the server's exclusion note), else the server's words for its effect
    const still = l.attribution.filter((a) => a.from_drg === a.to_drg);
    const why = (a: (typeof still)[number]) => shortExclusion(l.ccNotes?.[a.code] ?? '') || a.effect;
    const steps = l.attribution.length ? h('div', { class: 'lad-still', title: [...still.map((a) => `${codeText(a.code)}: ${l.ccNotes?.[a.code] || a.effect}`), l.attributionNote].filter(Boolean).join('\n') },
      still.length ? [h('span', { class: 'k' }, 'No DRG step'), still.map((a) => h('span', { class: 'sc' }, h('span', { class: 'mono' }, codeText(a.code)), ` ${why(a)}`))] : null) : null;
    this.el = h('div', { class: `ladder k-${l.kind}${l.scenario ? ' scenario' : ''}`, 'data-ladder': l.id },
      head, l.sub ? h('div', { class: 'lad-sub', title: l.subTitle ?? l.sub }, l.sub) : null, svg, keys, state, steps,
      !l.attribution.length && l.note ? h('div', { class: 'lad-note' }, l.note) : null);
    this.render(false);
  }

  /** Where the evidence stands at playhead time t. */
  at(t: number, animate = true): void {
    const moved = this.l.billed !== this.l.recomputed && (this.l.moveAt == null || t >= this.l.moveAt);
    if (moved === this.moved) return;
    this.moved = moved;
    this.render(animate);
  }

  /** The same with every change applied now (after the replay, or when the ladder is shown alone). */
  settle(animate = true): void { this.at(Infinity, animate); }

  get isMoved(): boolean { return this.moved; }

  /** A ring on the rung a finding moves the claim to: its step in a what-if, else the recomputed rung of the ladder
   *  the finding prices. */
  pulse(findingId: string): void {
    const step = this.l.attribution.find((a) => a.finding_id === findingId && a.from_drg !== a.to_drg);
    const id = step?.to_drg ?? (this.l.findingId === findingId && this.l.billed !== this.l.recomputed ? this.l.recomputed : null);
    const el = id ? this.rungEls.get(id) : null;
    if (el && el.isConnected && el.getBoundingClientRect().height) void ringOnce(el, { color: 'blue', spread: 8 });
  }

  private render(animate: boolean): void {
    const l = this.l;
    if (!this.markers) return;
    const markers = this.markers;
    const to = this.ys.get(this.moved ? l.recomputed : l.billed) ?? this.recY;
    const from = this.recY;
    this.tw?.cancel();
    const set = (y: number) => markers.rec.setAttribute('transform', `translate(0 ${y})`);
    if (animate && from !== to) this.tw = tween(900, (u) => set(from + (to - from) * u), ease.app);
    else set(to);
    this.recY = to;
    const delta = this.moved ? l.delta : 0;
    this.el.classList.toggle('moved', this.moved);
    for (const x of this.recEls) x.classList.toggle('rec', this.moved);
    const stepped = l.attribution.some((a) => a.from_drg !== a.to_drg);
    this.stateEl.textContent = l.billed === l.recomputed ? '' : this.moved
      ? (l.risk ? (stepped ? '' : `DRG ${l.billed} without them, DRG ${l.recomputed} with them`) : l.ifYes ? `DRG ${l.billed} now, DRG ${l.recomputed} if the answer documents it` : `${l.kind === 'drg' ? 'DRG ' : ''}${l.billed} → ${l.recomputed}`)
      : 'Waiting for the evidence on the strip';
    this.stateEl.parentElement?.toggleAttribute('hidden', !this.stateEl.textContent);
    if (l.billed === l.recomputed) {
      this.deltaEl.textContent = l.kind === 'drg' ? 'Same DRG' : l.kind === 'pair' ? 'Same lines' : 'Same level';
      this.deltaEl.classList.add('same');
      return;
    }
    // Before the evidence there is no difference yet: a dash, never a $0 beside a rung marked as documented
    void countUp(this.deltaEl, delta, { ms: animate ? 1000 : 0, render: (v) => (Math.abs(v) < 0.005 ? (this.moved ? money(0) : '–') : l.risk ? money(Math.abs(v), true) : `${v > 0 ? '+' : '−'}${money(Math.abs(v), true)}`) });
    this.deltaEl.classList.toggle('neg', delta < 0);
    this.deltaEl.classList.toggle('pos', delta > 0);
  }
}

type ProLine = { date: string; code: string; modifiers?: string[]; units?: number; what: string; amount: number; forecast?: boolean };

/** Lines that differ only by their numbers (prenatal visits on the same code and price) read as one: the words they
 *  share, with the first and last of what varies ("Prenatal visit at 23w4d to 36w3d as an E/M visit with TH"). */
function groupLines(lines: ProLine[]): (ProLine & { n: number })[] {
  const out: (ProLine & { n: number; key: string; whats: string[] })[] = [];
  for (const ln of lines) {
    const key = `${ln.code}|${(ln.modifiers ?? []).join('-')}|${ln.amount}|${ln.what.replace(/\d+/g, '#')}|${!!ln.forecast}`;
    const prev = out[out.length - 1];
    if (prev && prev.key === key) { prev.n++; prev.whats.push(ln.what); prev.amount = Math.round((prev.amount + ln.amount) * 100) / 100; continue; }
    out.push({ ...ln, n: 1, key, whats: [ln.what] });
  }
  return out.map(({ key: _k, whats, ...ln }) => (ln.n < 2 ? ln : { ...ln, what: spanWords(whats) }));
}

export function spanWords(ws: string[]): string {
  // Clause by clause: the first clause that varies reads as a range of its first and last values ("at 23w4d to
  // 36w3d"); a later clause that varies (minutes of each visit) is detail the single lines keep, so it drops
  const clauses = ws.map((w) => w.split(', '));
  const n = clauses[0]!.length;
  if (!clauses.every((c) => c.length === n)) return ws[0]!;
  let ranged = false;
  const out: string[] = [];
  for (let i = 0; i < n; i++) {
    const vals = clauses.map((c) => c[i]!);
    if (vals.every((v) => v === vals[0])) { out.push(plural(vals[0]!)); continue; }
    if (ranged) continue;
    ranged = true;
    const a = vals[0]!.split(' '), b = vals[vals.length - 1]!.split(' ');
    if (a.length !== b.length) { out.push(vals[0]!); continue; }
    out.push(plural(a.map((t, k) => (t === b[k] ? t : `${t} to ${b[k]}`)).join(' ')));
  }
  return out.join(', ');
}

/** The words of several lines read as one in the plural ("Prenatal visit at … as an E/M visit" → "Prenatal visits at …
 *  as E/M visits"). */
const plural = (t: string): string => t.replace(/\ban (E\/M visit)\b/g, '$1').replace(/\bvisit\b/g, 'visits');

const lowerFirst = (t: string) => (/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);

/** The professional claim's lines as billed, and repriced under another year's codes when a version is chosen: the
 *  claim's status, the other year's total beside its own, the global package it waits on (as billed), and how the
 *  next year's codes apply (repriced). */
export function proClaimBlock(p: ProClaim, repriced = false): HTMLElement {
  const rows: Child[] = groupLines(p.lines).map((ln) => h('div', { class: `pl${ln.forecast ? ' fc' : ''}` },
    h('span', { class: 'c mono' }, ln.code, ln.modifiers?.length ? `-${ln.modifiers.join('-')}` : '', ln.n > 1 ? ` ×${ln.n}` : ''),
    h('span', { class: 'w' }, ln.what, ln.forecast ? h('span', { class: 'tag forecast' }, 'Forecast · Simulated') : null),
    h('span', { class: 'a' }, money(ln.amount, true))));
  const total = h('b', null, money(0, true));
  void countUp(total, p.total, { from: repriced ? p.compare?.total ?? 0 : 0, ms: repriced ? 1100 : 0, render: (v) => money(v, true) });
  // The later year's claim against the earlier one, beside whichever total is the later year's
  const d = p.difference ?? null;
  const dEl = () => (d ? h('span', { class: `d ${d > 0 ? 'pos' : 'neg'}` }, `${d > 0 ? '+' : '−'}${money(Math.abs(d), true)}`) : null);
  // The other year: the claim as billed (repriced), or what next year's codes would bill (as billed)
  const other = p.compare ? h('div', { class: 'po' },
    h('span', null, `${repriced ? 'As billed under' : 'Under'} CPT ${p.compare.year.replace(/^CY/, '')}`,
      !repriced && p.compare.shift_days ? `, the stay ${p.compare.shift_days} days later` : ''),
    h('span', { class: 'spacer' }), repriced ? null : dEl(), h('span', { class: 'a' }, money(p.compare.total, true))) : null;
  const pk = !repriced && p.package ? p.package : null;
  const tr = repriced ? p.transition_2027 : null;
  const status = p.status ?? pk?.status;
  const mods = [...new Set(p.lines.flatMap((ln) => ln.modifiers ?? []))].filter((m) => MODIFIER_WORDS[m] && m !== 'RT' && m !== 'LT');
  return h('div', { class: 'proclaim' },
    h('div', { class: 'lad-h' }, h('span', { class: 'lt' }, p.label), h('span', { class: 'tag' }, `CPT ${p.year.replace('CY', '')}`),
      status ? h('span', { class: 'tag plain', title: pk?.summary ?? '' }, capital(status)) : null),
    h('div', { class: 'pls' }, rows),
    h('div', { class: 'pt' }, h('span', null, 'Total'), h('span', { class: 'spacer' }), repriced ? dEl() : null, total),
    other,
    pk ? h('div', { class: 'pk' },
      pk.bill_after ? h('div', null, h('span', { class: 'k' }, 'Bills after'), h('span', null, pk.bill_after)) : null,
      Object.keys(pk.f_codes ?? {}).length ? h('div', null, h('span', { class: 'k' }, 'Quality codes'),
        h('span', null, Object.entries(pk.f_codes!).map(([code, when], i) => [i ? ' · ' : '', h('b', { class: 'mono' }, code), ` ${when}`]))) : null) : null,
    tr ? h('ul', { class: 'ptr' }, [tr.shift_basis, tr.transition, tr.patient_status, tr.not_continuous].filter((x): x is string => !!x).map((x) => h('li', null, x))) : null,
    mods.length ? h('div', { class: 'cpt' }, mods.map((m) => `Modifier ${m}: ${MODIFIER_WORDS[m]}.`).join(' ')) : null,
    p.cpt_notice ? h('div', { class: 'cpt' }, p.cpt_notice) : null);
}

const capital = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

/** Emergency and observation: how the same words would code at an inpatient discharge, and what that DRG pays under
 *  the weights in force (the version control can swap the final rule's weights for the correction notice's). */
export function contrastCard(e: import('./model').EncX, base?: import('./model').EncX): HTMLElement | null {
  const sc = e.setting_contrast;
  if (!sc || e.drg.as_billed?.drg) return null;
  const ip = sc.if_inpatient;
  const ipSetting = (ip as { setting?: string }).setting ?? 'inpatient';
  const was = base?.setting_contrast?.if_inpatient;
  const v = e.versions.selected.find((x) => x.family === 'msdrg_weights');
  return h('div', { class: 'contrast-card', 'data-ladder': 'setting' },
    h('div', { class: 'lad-h' }, h('span', { class: 'lt' }, `The same words at an ${ipSetting} discharge`), h('span', { class: 'tag proposed' }, 'What-if')),
    h('div', { class: 'cr' }, h('span', { class: 'drg' }, `DRG ${ip.drg}`), h('span', { class: 't' }, drgTitle(ip.title)), h('span', { class: 'p' }, money(ip.price, true))),
    h('div', { class: 'w' }, 'weight ', was && was.weight !== ip.weight ? [h('s', null, fmtNum(was.weight, 'weight')), ' → ', h('b', null, fmtNum(ip.weight, 'weight'))] : fmtNum(ip.weight, 'weight'),
      ` · ${v?.label ?? ip.version_id}`, was && was.price !== ip.price ? [' · ', h('s', null, money(was.price, true)), ' → ', h('b', null, money(ip.price, true))] : ''),
    h('p', { class: 'q' }, h('q', null, sc.words)),
    // Each setting's codes and the rule it follows, and the server's note on the what-if
    h('div', { class: 'cc' }, h('span', { class: 'k' }, `Here, ${sc.as_coded_here.setting}`), h('span', { class: 'mono', title: sc.as_coded_here.codes.map((c) => codeText(c)).join(', ') }, dots(sc.as_coded_here.codes)),
      h('span', { class: 'ct', title: ruleCite(sc.as_coded_here.rule_versions) }, ruleCite(sc.as_coded_here.rule_versions))),
    h('div', { class: 'cc' }, h('span', { class: 'k' }, `At an ${ipSetting} discharge`), h('span', { class: 'mono', title: ip.codes.map((c) => codeText(c)).join(', ') }, dots(ip.codes)),
      h('span', { class: 'ct', title: [ip.note ?? '', ruleCite(ip.rule_versions)].filter(Boolean).join(' · ') }, [ip.note ?? '', ruleCite(ip.rule_versions)].filter(Boolean).join(' · '))));
}

/** Codes in the dotted form, the first three and a count of the rest (all of them in the tooltip). */
const dots = (cs: string[]) => `${cs.slice(0, 3).map((c) => codeText(c)).join(', ')}${cs.length > 3 ? ` +${cs.length - 3}` : ''}`;

type OutAmount = { amount: number; apc?: string | null; lines?: { code: string; paid_apc?: string | null; status?: string }[] };

/** An outpatient stay's facility claim above the professional ladder: the APC it is paid on, its amount as billed against
 *  recomputed, and the server's check of the facility lines (modifier 25 beside the infusions), in its words. */
export function facilityBlock(e: import('./model').EncX): HTMLElement | null {
  const o = (e.drg as { outpatient?: { as_billed?: OutAmount; recomputed?: OutAmount } }).outpatient;
  if (!o?.as_billed || e.drg.as_billed?.drg) return null;
  const apc = o.as_billed.lines?.find((l) => l.paid_apc)?.paid_apc ?? o.as_billed.apc ?? null;
  const a = o.as_billed.amount, b = o.recomputed?.amount ?? a;
  const same = Math.abs(a - b) < 0.005;
  const check = (e.checks ?? []).find((k) => k.kind === 'facility_lines');
  return h('div', { class: 'facility', 'data-ladder': 'facility' },
    h('div', { class: 'lad-h' }, h('span', { class: 'lt' }, `The hospital's claim${apc ? `, paid on APC ${apc}` : ''}`), h('span', { class: 'spacer' }), h('b', { class: 'fa' }, money(a, true))),
    h('div', { class: 'fs' }, same ? 'Unchanged by the findings' : [h('s', null, money(a, true)), ' → ', h('b', null, money(b, true))]),
    check?.summary ? h('p', { class: 'fn', title: check.summary }, check.summary) : null);
}

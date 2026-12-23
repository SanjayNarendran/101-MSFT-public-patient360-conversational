// #/rules: code and rule history with two clocks. Code sets, tables and rules from FY2024 to the FY2028 proposals, each
// version a bar along valid time with its record beneath it (recorded, superseded; published, approved and deployed as
// marks). The worked example is the FY2027 MS-DRG weight correction: the final rule (4 Aug 2026), the correction
// (29 Sep), both valid from 1 Oct, the correction deployed here on 9 Oct, and the accounts priced in between. Every
// figure about those accounts is the app server's (ccc.reconcile.impact.fy2027_correction through GET /api/rules/impact
// and GET /api/river); without a server, correction.json holds the same routes' answers.

import '../changes/changes.css';
import './rules.css';
import { api, type CwItem, type Rule } from '../../api';
import { fmtDate, h, legend, ringOnce, s as svg, seg, sourceTag, step, tag, wallNow, type Step } from '../../kit';
import { defineView } from '../types';
import { closedLags, GapBand, gapOf, type GapHit, type VersionDates } from '../changes/gap';
import { HELD_BACK, plain, shown, startOfDay, toChange } from '../changes/model';
import { serverWindows, type ServerWindow } from '../changes/readiness';
import { fitRail } from '../changes/railfit';
import { correctionEncounters, groupPanel, proposalPanel, rulePanel, signedUsd, versionPanel, CASES } from './detail';
import { History, type Weights } from './history';
import { viewSnapshot } from '../snapshots';
import {
  bars as buildBars, DAY, GUIDELINES, impact, LANES, liveJson, loadCorrection, loadRegistry, ruleDetail, ruleDiff, storyDates,
  type Bar, type Correction,
} from './model';

const toDay = (iso: string): number => { const [y, m, d] = iso.split('-').map(Number) as [number, number, number]; return new Date(y, m - 1, d).getTime(); };
/** The fiscal year that starts on this day (1 October), give or take half a day; null on any other day. */
const fyStarting = (t: number): number | null => {
  const y = new Date(t + DAY / 2).getFullYear();
  return Math.abs(t - new Date(y, 9, 1).getTime()) < DAY / 2 ? y + 1 : null;
};
/** The default window: the fiscal year before this one to the end of the FY2028 proposals. */
const RECENT: [string, string] = ['2025-10-01', '2028-10-01'];
const GUIDE_LANES = LANES.filter((l) => l.expand === 'guidelines').map((l) => l.id);

/** A legend mark drawn as the canvas draws it on a version's record line. */
function mark(kind: 'P' | 'R' | 'A' | 'D', label: string): HTMLElement {
  const sw = svg('svg', { class: 'sw', width: 16, height: 10, viewBox: '0 0 16 10', 'aria-hidden': 'true' });
  sw.append(svg('line', { x1: 0, y1: 5, x2: 16, y2: 5, style: 'stroke: var(--text-2); stroke-width: 1.5; opacity: .85' }));
  if (kind === 'P') sw.append(svg('rect', { x: 7, y: 1, width: 2, height: 8, style: 'fill: var(--text)' }));
  if (kind === 'R') sw.append(svg('rect', { x: 6, y: 3, width: 4, height: 4, style: 'fill: var(--text-2)' }));
  if (kind === 'A') sw.append(svg('rect', { x: 4.5, y: 1.5, width: 7, height: 7, style: 'fill: var(--panel); stroke: var(--text); stroke-width: 1.2' }));
  if (kind === 'D') sw.append(svg('rect', { x: 4.5, y: 1.5, width: 7, height: 7, style: 'fill: var(--blue)' }));
  return h('span', { class: 'li' }, sw, label);
}

export default defineView({
  id: 'rules',
  title: 'Rules',
  async mount(ctx) {
    const { shell } = ctx;
    const W = await viewSnapshot('rules/weights') as Weights;
    const autoplay = new URLSearchParams(location.search).has('autoplay');
    const now = wallNow().getTime();  // today on the axis, in the frame of the rules' dates
    const domain: [number, number] = [toDay('2023-10-01'), toDay('2028-10-01')];

    const live = api.state.mode === 'live';
    const corrP = loadCorrection();
    // The change watch's readiness windows come with its list; the band shows the same figures as #/changes
    let wins: ServerWindow[] | null = null;
    const [reg, changes] = await Promise.all([
      loadRegistry(),
      (live ? liveJson<{ items?: CwItem[] }>('changes').then((c) => { wins = serverWindows(c); return c; })
        : viewSnapshot('changes/snapshot').then((m) => (m as { changes: { items?: CwItem[] } }).changes))
        .then((c) => c.items ?? []).catch(() => [] as CwItem[]),
    ]);
    // The correction's accounts usually answer at once; when the server is still counting, the view comes up without
    // them and they arrive in place.
    let corr: Correction | null = await Promise.race([corrP, new Promise<null>((r) => setTimeout(() => r(null), 4000))]);
    const story = storyDates(reg, corr);
    const all = buildBars(reg, changes, domain);
    const byRule = new Map(reg.rules.map((r) => [r.rule_id, r]));
    // The versions drawn in the code-set and table lanes; the rules' own versions are counted with the rules.
    const laneFamilies = new Set(LANES.flatMap((l) => l.families ?? []));
    const versionsN = reg.versions.filter((v) => laneFamilies.has(v.family)).length;
    const proposals = all.filter((b) => b.kind === 'proposal');
    const cn = all.find((b) => b.id === 'v:CMS-1849-CN') ?? null;
    const payerRules = reg.rules.filter((r) => r.kind === 'payer_policy');

    // Stage --------------------------------------------------------------------------------------------------------------
    shell.layout({ strip: false });
    const titleEl = h('h2', { class: 'cw-title' }, 'Code sets and rules, FY2026 to FY2028');
    const subEl = h('div', { class: 'cw-sub' }, `${versionsN} code-set versions · ${reg.rules.length} rules · ${proposals.length} proposals ahead`);
    const mode = seg([
      { value: 'recent', label: 'FY2026 to FY2028', title: 'Every lane, from FY2026 to the FY2028 proposals (A)' },
      { value: 'weights', label: 'The weight correction', title: 'The FY2027 DRG weights, final rule and correction (W)' },
      { value: 'guidelines', label: 'Guideline rules', title: 'The guideline rules, one lane each (G)' },
      { value: 'all', label: '5 years', title: 'Every lane, FY2024 to FY2028 (Y)' },
    ], 'recent', (v) => void goMode(v), { label: 'View', small: true });
    const zoomOut = h('button', { type: 'button', title: 'Zoom out' }, '−');
    const zoomIn = h('button', { type: 'button', title: 'Zoom in' }, '+');
    const spanBtn = h('button', { type: 'button', class: 'span', title: 'The stretch on screen; press for all five years' });
    const zoom = h('div', { class: 'seg zoom small', role: 'group', 'aria-label': 'Zoom' }, zoomOut, spanBtn, zoomIn);
    const legendEl = legend([
      { label: 'In force', swatch: 'solid', color: 'ink' },
      { label: 'Applies later', swatch: 'outline', color: 'ink' },
      { label: 'Superseded', swatch: 'hatch', color: 'ink', hatch: 'forecast' },
      { label: 'Proposed', swatch: 'hatch', color: 'blue', hatch: 'proposed' },
      { label: 'Expected', swatch: 'dash', color: 'ink' },
      { label: 'Used here, correction not yet live', swatch: 'solid', color: 'accent' },
    ], { tail: h('span', { class: 'rh-marks' }, h('span', { class: 'lt' }, 'Record'),
      mark('P', 'Published'), mark('R', 'Recorded'), mark('A', 'Approved'), mark('D', 'Deployed here')) });
    const head = h('header', { class: 'cw-head' }, h('div', { class: 'cw-head-l' }, titleEl, subEl), h('div', { class: 'cw-head-r' }, h('div', { class: 'cw-ctl' }, mode.el, zoom)));
    const main = h('div', { class: 'rh-main' });
    const stage = h('div', { class: 'cw-stage rh-stage' }, head, h('div', { class: 'cw-legend' }, legendEl), main);
    shell.body.append(stage);

    // The deployment gap, as on #/changes: in effect or due within 30 days and not ready here, and the registry's own lags.
    const today = startOfDay(now);
    const band = new GapBand();
    const gapItems = changes.filter((c) => shown(c) && (live || !HELD_BACK.test(c.item_id))).map((c) => toChange(c, new Map()));
    const lags = closedLags(reg.versions as unknown as VersionDates[]);
    const setBand = () => band.set(gapOf(gapItems, lags, today, today - 183 * DAY, 30, wins));
    setBand();
    const history = new History(main, {
      domain, now, weights: W, story, correction: corr,
      band: {
        height: band.height, label: band.label,
        draw: (f, y, hh) => band.draw(f, y, hh),
        hitAt: (x, y) => band.hitAt(x, y),
        tip: (hit) => band.tip(hit as GapHit),
        click: (hit) => openGap(hit as GapHit),
      },
      onSelect: (b) => openBar(b),
      onLane: (id) => void toggleLane(id),
      onFold: (key, open) => void setFold(key, open),
      onStory: () => { if (cn) openBar(cn); },
      onView: (v) => {
        spanBtn.textContent = v.span;
        spanBtn.disabled = v.f1 - v.f0 > 0.999;
        const a = fyStarting(v.t0), b = fyStarting(v.t1);
        titleEl.textContent = v.f1 - v.f0 > 0.97 ? 'Code sets and rules, FY2024 to FY2028'
          : a && b ? `Code sets and rules, FY${a} to FY${b - 1}` : `${fmtDate(v.t0)} to ${fmtDate(v.t1)}`;
      },
    });
    history.setData(all);
    const axis = history.axis;
    // A readiness change elsewhere brings the windows with it; any other change, the band asks for them again.
    let winTimer = 0;
    ctx.on('change', (data) => {
      const w2 = serverWindows(data);
      if (w2) { wins = w2; setBand(); axis.redraw(); return; }
      if (!live) return;
      clearTimeout(winTimer);
      winTimer = window.setTimeout(() => void liveJson<unknown>('changes/readiness').then((r) => {
        const w3 = serverWindows(r);
        if (w3 && !ctx.signal.aborted) { wins = w3; setBand(); axis.redraw(); }
      }).catch(() => undefined), 250);
    });
    ctx.cleanup(() => clearTimeout(winTimer));
    void axis.zoomRange(toDay(RECENT[0]), toDay(RECENT[1]), 0);
    zoomIn.addEventListener('click', () => void axis.zoomIn());
    zoomOut.addEventListener('click', () => void axis.zoomOut());
    spanBtn.addEventListener('click', () => void goMode('all'));
    spanBtn.textContent = axis.spanLabel();
    ctx.cleanup(() => history.destroy());
    ctx.cleanup(fitRail(shell.rail.el));

    // Rail ---------------------------------------------------------------------------------------------------------------
    const span = (a: string | null, b: string | null) => (a && b ? Math.round((toDay(b.slice(0, 10)) - toDay(a.slice(0, 10))) / DAY) : null);
    const late = span(story.effective, story.deployed);
    const early = span(story.correction, story.effective);
    const steps = [
      { key: 'final', date: story.final, text: 'Final rule published with Table 5', sub: 'CMS-1849-FR' },
      { key: 'correction', date: story.correction, text: `Correction published, ${W.counts.changed} weights changed`, sub: 'CMS-1849-CN' },
      { key: 'effective', date: story.effective, text: 'Both valid from the first day of FY2027', sub: 'MS-DRG v44' },
      { key: 'deployed', date: story.deployed, text: 'Correction deployed in our pricer', sub: 'Simulated' },
    ].filter((st): st is typeof st & { date: string } => !!st.date);
    const stepList = h('ol', { class: 'rh-steps' }, steps.map((st) => {
      const li = h('li', { 'data-step': st.key }, h('i', { class: 'sq' }), h('span', { class: 'd' }, fmtDate(st.date)), h('span', { class: 't' }, st.text, h('small', null, st.sub)));
      li.addEventListener('click', () => void goMode('weights').then(() => history.ringStory(st.key, st.key === 'deployed' ? 'blue' : 'text')));
      return li;
    }));
    const guideList = h('div', { class: 'rh-glist' }, GUIDELINES.map((gl) => {
      const r = byRule.get(gl.rule);
      if (!r) return null;
      const pages = r.citation.match(/p\.(\d+)/)?.[1];
      const b = h('button', { type: 'button', class: 'rh-g', 'data-rule': gl.rule },
        h('span', { class: 'sec mono' }, gl.section), h('span', { class: 't' }, r.title, h('small', null, `${r.citation.split(',')[0]?.replace(/ICD-10-CM Official Guidelines for Coding and Reporting/, 'ICD-10-CM guidelines') ?? ''}${pages ? ` · p.${pages}` : ''}`)));
      b.addEventListener('click', () => void openRule(gl.rule));
      return b;
    }));
    const payerList = h('div', { class: 'rh-glist' }, payerRules.slice().sort((a, b) => a.title.localeCompare(b.title)).map((r) => {
      const v = (r.versions ?? [])[0] as { valid_from?: string } | undefined;
      const b = h('button', { type: 'button', class: 'rh-g', 'data-rule': r.rule_id },
        h('span', { class: 'sec mono' }, v?.valid_from ? fmtDate(v.valid_from).replace(/^\d+ /, '') : ''), h('span', { class: 't' }, r.title));
      b.addEventListener('click', () => void openRule(r.rule_id));
      return b;
    }));
    const firstVersion = reg.versions.map((v) => v.valid_from).filter((x): x is string => !!x).sort()[0] ?? null;
    const firstFy = firstVersion ? `FY${Number(firstVersion.slice(0, 4)) + (firstVersion.slice(5, 7) >= '10' ? 1 : 0)}` : null;
    const has = (c: Correction | null): boolean => !!c && c.available;
    const railContent = (c: Correction | null) => ({
      eyebrow: 'Rules and history · two clocks',
      headline: [
        'CMS corrected ', { value: W.counts.changed, tone: 'accent' as const, key: 'c' }, ' of ', { value: W.counts.drgs, key: 'n' }, ' FY2027 DRG weights ',
        ...(early != null ? [{ value: early, key: 'e' }, ' days before they took effect.'] : ['before they took effect.']),
        ...(late != null ? [' Our pricer got the correction ', { value: late, tone: 'accent' as const, key: 'l' }, has(c) ? ' days late, so ' : ' days late.'] : []),
        ...(late != null && has(c) ? [{ value: c!.count, tone: 'accent' as const, key: 'f' }, ' accounts were priced on the August table.'] : []),
      ],
      tags: [sourceTag('CMS-1849-CN Table 5', story.correction ?? '2026-09-29'), tag('sim'), reg.live ? tag('live', 'Live registry') : tag('fixture')],
      lede: has(c)
        ? `Repriced under the correction they move ${signedUsd(c!.amount)} in all. The record has to show which table priced each account, so every version keeps two clocks.`
        : c ? `${plain(c.message)} The record still has to show which table priced each account, so every version here keeps two clocks.`
        : 'The app server is counting the accounts priced on the August table. The record has to show which table priced each one, so every version here keeps two clocks.',
      kpis: [
        { key: 'c', label: 'Weights corrected', value: W.counts.changed, note: `of ${W.counts.drgs} in Table 5` },
        { key: 'f', label: 'Priced on August', value: has(c) ? c!.count : null, tone: 'accent' as const, note: has(c) && c!.window ? `accounts, ${c!.window.from.slice(8, 10).replace(/^0/, '')} to ${fmtDate(c!.window.to).replace(/ \d{4}$/, '')} · Simulated` : 'accounts · waiting for the server' },
        { key: 'd', label: 'Repricing moves', value: has(c) ? c!.amount : null, format: 'signed_usd' as const, tone: 'blue' as const, note: has(c) ? `${signedUsd(c!.amount)} · Simulated` : 'once per account · Simulated' },
      ],
      sections: [
        { id: 'weights', title: 'The weight correction', meta: 'CMS-1849 · Aug to Oct 2026', open: true, body: stepList },
        { id: 'clocks', title: 'Two clocks', meta: 'valid · recorded', body: h('div', null,
          h('p', null, 'Valid time says when a version applies; recorded time says when we knew it. An account is reproduced with the version that was recorded, and deployed here, on the day it was priced. It is repriced with the version chosen now.'),
          h('p', null, 'For an account discharged on 5 October and priced on 6 October, reproduction gives the August weights; repricing gives the corrected ones.')) },
        { id: 'guidelines', title: 'Guideline rules', meta: `${GUIDELINES.length} rules`, body: guideList },
        { id: 'payers', title: 'Payer policies', meta: `${payerRules.length}`, body: payerList },
        { id: 'span', title: 'From FY2024 to FY2028', meta: `${versionsN} versions`, body: h('div', null,
          h('p', null, `The registry holds ${versionsN} versions of ${new Set(reg.versions.filter((v) => laneFamilies.has(v.family)).map((v) => v.family)).size} code sets and tables, and ${reg.rules.length} rules with their own versions.${firstFy ? ` Its code sets and tables start with ${firstFy}; before that their lanes stay hatched.` : ''}`),
          h('p', null, `Ahead are ${proposals.length} proposals the change watch has found, in ${[...new Set(proposals.map((p) => LANES.find((l) => l.id === p.lane)?.label ?? p.lane))].slice(0, 5).join(', ')}. They stay hatched until their final files arrive.`),
          h('p', { class: 'faint' }, 'FY is the federal fiscal year, 1 October to 30 September (FY2027 starts 1 Oct 2026); CY the calendar year; PY the payment year of a risk model.')) },
      ],
      foot: `CMS Table 5 of CMS-1849-FR${story.final ? ` (${fmtDate(story.final)})` : ''} and CMS-1849-CN${story.correction ? ` (${fmtDate(story.correction)})` : ''}. Accounts and dollars ${reg.live ? 'from the app server\'s count of the correction' : 'from a snapshot of the app server\'s count'}, Simulated.`,
    });
    await shell.rail.set(railContent(corr), { animate: !autoplay });
    if (!corr) {
      void corrP.then((c) => {
        if (ctx.signal.aborted) return;
        corr = c;
        history.setCorrection(c);
        void shell.rail.set(railContent(c), { animate: false });
        if (panelFor) refreshPanel();
      });
    }

    // Panels ---------------------------------------------------------------------------------------------------------------
    let panelFor: string | null = null;
    shell.panel.onClose(() => { panelFor = null; history.select(null); history.selectRule(null); });

    /** For the weights: the accounts the correction moves most (the app server's list), each to reproduce as of its pricing
     *  day or reprice under the correction; the reference encounters only when the server has no accounts yet. */
    function weightEncounters(): { list: { csn: string; label: string; asOf: string }[]; note: string } {
      const list = correctionEncounters(corr);
      if (list.length) {
        return { list, note: 'Accounts discharged in the window, largest moves first. Reproduction as of the pricing day gives the August weights; repricing gives the correction.' };
      }
      return {
        list: Object.values(CASES).map((c) => ({ csn: c.csn, label: c.label, asOf: c.date })),
        note: 'The app server has no accounts for the window yet, so the reference encounters stand in; they open under the same two clocks.',
      };
    }

    async function openBar(b: Bar): Promise<void> {
      if (b.id.startsWith('s:')) { setFold(b.id.slice(2), true); return; }
      panelFor = b.id;
      history.select(b);
      history.selectRule(null);
      if (b.kind === 'proposal') {
        shell.panel.open(proposalPanel(b, () => void ctx.navigate(`#/watch/${encodeURIComponent(b.change!.item_id)}`)));
        return;
      }
      if (b.kind === 'group') { shell.panel.open(groupPanel(b, (id, v) => void openRule(id, v))); return; }
      if (b.kind === 'rule' && b.rule) { await openRule(b.rule.rule_id, b.rv?.version); return; }
      const enc = weightEncounters();
      const cwId = b.clocks?.version_id === 'CMS-1849-CN' ? changes.find((c) => /2026-19946|CMS-1849-CN|ipps-fy27-cn/i.test(`${c.item_id} ${c.title}`))?.item_id : undefined;
      const onChanges = cwId ? () => void ctx.navigate(`#/watch/${encodeURIComponent(cwId)}`) : undefined;
      const weights = /^CMS-1849-(FR|CN)$/.test(b.clocks?.version_id ?? '');
      shell.panel.open(versionPanel(b, W, { impact: null, corr, encounters: enc.list, encNote: enc.note, onChanges }));
      if (weights) return;
      const im = await impact(reg, { version_id: b.clocks?.version_id });
      if (im && panelFor === b.id) shell.panel.open(versionPanel(b, W, { impact: im, corr, encounters: enc.list, encNote: enc.note, onChanges }));
    }

    function refreshPanel(): void {
      const b = all.find((x) => x.id === panelFor);
      if (b && shell.panel.isOpen) void openBar(b);
    }

    async function openRule(id: string, version?: string): Promise<void> {
      panelFor = `rule:${id}`;
      const rule = (await ruleDetail(reg, id)) ?? byRule.get(id) ?? null;
      if (!rule || panelFor !== `rule:${id}`) return;
      const versions = (rule.versions ?? []) as { version: string; version_id: string }[];
      const v = versions.find((x) => x.version === version) ?? versions[versions.length - 1];
      const [diff, im] = await Promise.all([
        versions.length > 1 ? ruleDiff(reg, id) : Promise.resolve(null),
        v ? impact(reg, { rule_id: id, version: v.version }) : Promise.resolve(null),
      ]);
      if (panelFor !== `rule:${id}`) return;
      const bar = all.find((b) => b.kind === 'rule' && b.rule?.rule_id === id && (!version || b.rv?.version === version));
      const home = bar ?? all.find((b) => !b.id.startsWith('s:') && b.members?.some((m) => m.rule?.rule_id === id));
      const fold = LANES.find((l) => l.id === home?.lane)?.expand;
      if (fold) history.fold(fold, true);
      history.select(bar ?? null);
      history.selectRule(id);
      shell.panel.open(rulePanel(rule as Rule, { version, diff, impact: im, reg }));
    }

    // Modes ----------------------------------------------------------------------------------------------------------------
    // The weight correction framed from the final rule to just after the deployment, and the days on the August table.
    const at = (iso: string | null, fallback: string) => toDay((iso ?? fallback).slice(0, 10));
    const weightsView = (): [number, number] => [at(story.final, '2026-08-04') - 17 * DAY, at(story.deployed, '2026-10-09') + 15 * DAY];
    const eightDays = (): [number, number] => [at(story.correction, '2026-09-29') - 5 * DAY, at(story.deployed, '2026-10-09') + 12 * DAY];
    // The guideline lanes opened by the Guideline rules view fold again when another view is chosen.
    let modeOpened = false;
    async function goMode(v: string): Promise<void> {
      mode.set(v as 'recent');
      if (v !== 'guidelines' && modeOpened) { history.fold('guidelines', false); modeOpened = false; }
      const unfocus = () => (history.focused ? history.focus(null, 700) : Promise.resolve());
      if (v === 'weights') {
        await Promise.all([history.focus('msdrg_weights', 800), axis.zoomRange(...weightsView(), 800)]);
      } else if (v === 'guidelines') {
        if (!history.isOpen('guidelines')) { history.fold('guidelines', true); modeOpened = true; }
        await Promise.all([history.focus(GUIDE_LANES, 700), axis.zoomRange(toDay('2025-06-01'), toDay('2028-01-01'), 800)]);
        shell.rail.open('guidelines');
      } else if (v === 'all') {
        await Promise.all([unfocus(), axis.reset(700)]);
      } else {
        await Promise.all([unfocus(), axis.zoomRange(toDay(RECENT[0]), toDay(RECENT[1]), 700)]);
      }
    }

    async function toggleLane(id: string): Promise<void> {
      if (history.focused === id) { await goMode('recent'); return; }
      if (id === 'msdrg_weights') { await goMode('weights'); return; }
      mode.set('recent');
      await history.focus(id, 700);
    }

    /** Open a folded group in place, or fold it again (sharing the room out if its lanes had it). */
    function setFold(key: string, open: boolean): void {
      if (!open && mode.value === 'guidelines' && key === 'guidelines') { void goMode('recent'); return; }
      const lanes = new Set(LANES.filter((l) => l.expand === key).map((l) => l.id));
      if (!open && history.focused && lanes.has(history.focused)) void history.focus(null, 500);
      history.fold(key, open);
      if (key === 'guidelines') modeOpened = false;
    }

    /** The gap band: the weights' closed lag opens their story; a date's group brings that stretch close. */
    function openGap(hit: GapHit): void {
      if (hit.kind === 'closed') { void goMode('weights'); return; }
      const t = hit.group.eff;
      mode.set('recent');
      void axis.zoomRange(t - 45 * DAY, t + 45 * DAY, 700);
    }

    ctx.keys([
      { key: 'a', label: 'Every lane, FY2026 to FY2028', run: () => void goMode('recent') },
      { key: 'w', label: 'The FY2027 weight correction', run: () => void goMode('weights') },
      { key: 'g', label: 'The guideline rules', run: () => void goMode('guidelines') },
      { key: 'y', label: 'Every lane, five years', run: () => void goMode('all') },
    ]);

    // Route: #/rules/{rule_id or version_id}
    const openRoute = (id?: string) => {
      if (!id) return;
      if (byRule.has(id)) { void openRule(id); return; }
      const b = all.find((x) => x.clocks?.version_id === id);
      if (b) { if (id.startsWith('CMS-1849')) void goMode('weights'); void openBar(b); }
    };
    openRoute(ctx.route.params.id);

    // The demo: the weight correction, then a guideline rule with its citation ------------------------------------------------
    const spot = (id: string): HTMLElement | null => {
      const r = history.rectOf(id);
      if (!r) return null;
      const host = main.getBoundingClientRect();
      const el = h('button', { type: 'button', class: 'cw-spot', 'aria-label': id, style: `left:${r.left - host.left - 3}px;top:${r.top - host.top - 3}px;width:${r.width + 6}px;height:${r.height + 6}px` });
      el.addEventListener('click', () => { const b = all.find((x) => x.id === id); if (b) void openBar(b); el.remove(); });
      main.append(el);
      return el;
    };
    const ringBars = async (ids: string[]) => {
      for (const id of ids) { const r = history.rectOf(id); if (r) void ringOnce(r.width > 60 ? { x: r.left + 30, y: r.top + r.height / 2 } : { x: r.left + r.width / 2, y: r.top + r.height / 2 }, { color: 'blue', spread: 16 }); }
      await new Promise((r) => setTimeout(r, 900));
    };
    const ringBand = (kind: 'closed' | 'overdue' | 'due') => {
      const r = band.spot(kind);
      if (!r) return Promise.resolve();
      const at = history.axis.el.getBoundingClientRect();
      return ringOnce({ x: at.left + r.x + Math.min(r.w, 40) / 2, y: at.top + r.y + r.h / 2 }, { color: 'accent', spread: 18, ms: 1100 });
    };
    const demo: Step[] = [
      step.wait(400, 'headline'),
      step.act(() => shell.rail.play()),
      step.wait(3000),
      step.act(() => ringBand('overdue'), 'not ready here'),
      step.wait(500),
      step.act(() => ringBand('closed')),
      step.act(() => history.ringStory('callout', 'accent')),
      step.wait(900),
      step.act(() => ringBars(proposals.slice(0, 6).map((p) => p.id)), 'FY2028 proposals'),
      step.wait(800),
      step.act(() => goMode('weights'), 'the weight correction'),
      step.wait(1300),
      step.act(() => history.ringStory('final', 'text')),
      step.wait(900),
      step.act(() => history.ringStory('correction', 'text')),
      step.wait(900),
      step.act(() => history.ringStory('effective', 'text')),
      step.wait(700),
      step.act(() => history.ringStory('deployed', 'blue')),
      step.wait(1100),
      step.act(() => history.ringStory('claims', 'accent')),
      step.wait(1300),
      step.act(() => axis.zoomRange(...eightDays(), 900), 'the eight days'),
      step.wait(3000),
      step.highlight(() => spot('v:CMS-1849-CN'), { click: true, hold: 1600, mark: 'the corrected version' }),
      step.wait(600),
      step.highlight('.side .rh-clocks', { ring: 'text', hold: 1500 }),
      step.highlight('.side .rh-wbox', { ring: 'blue', hold: 1700 }),
      step.highlight('.side .rh-net', { ring: 'text', hold: 1600 }),
      step.highlight('.side .rh-enc', { ring: 'text', hold: 1500 }),
      step.act(() => shell.panel.close()),
      step.act(() => shell.rail.open('clocks'), 'two clocks'),
      step.wait(2400),
      step.act(() => goMode('guidelines'), 'guideline rules'),
      step.wait(1200),
      step.highlight('.rail .rh-g[data-rule="GL-UNCERTAIN-INPATIENT"]', { click: true, hold: 1500 }),
      step.wait(500),
      step.highlight('.side .rh-cite', { ring: 'text', hold: 1400 }),
      step.highlight('.side .rh-diff, .side .rh-body', { ring: 'blue', hold: 1400 }),
      step.highlight('.side .rh-tests', { ring: 'text', hold: 1400 }),
      step.act(() => shell.panel.close()),
      step.act(() => goMode('recent')),
      step.wait(1600, 'end'),
    ];
    ctx.demo(demo);

    return {
      update(route) { openRoute(route.params.id); },
      unmount() { stage.remove(); },
    };
  },
});

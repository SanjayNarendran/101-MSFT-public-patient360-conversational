// The demo scripts: about 45 seconds a case under ?autoplay=1 (Space plays them by hand). Each replays its stay to the
// moment the case is about and stops there: c1 the encephalopathy statement against the missed code and the value at
// risk on the payer's review; c2 the setting rule; c3 the edit and the replacement claim; c4 the patient's words, no code,
// and the compliant question; c5 the labor curve, the hemorrhage, the wrong code coming down and the 2027 repricing.
// Every caption and label they show comes from the payload.

import { step, toMs, type Step } from '../../kit';
import type { ActionStore } from './panel';
import type { Conversation } from './conversation';
import type { EncStrip } from './strip';
import type { Finding } from '../../api';
import { money, type ActionX, type CodeRow, type EncX } from './model';
import type { VersionState } from './versions';

export interface DemoApi {
  e(): EncX; rows(): CodeRow[]; strip: EncStrip; store: ActionStore;
  play(until: number, seconds: number): Promise<void>;
  seek(t: number, animate?: boolean): Promise<void>;
  zoom(a: number, b: number, ms?: number): Promise<void>;
  resetZoom(ms?: number): Promise<void>;
  openFinding(id: string): void; openNote(id: string): void; closePanel(): void;
  anchor(kind: string, id: string): HTMLElement | null;
  ladder(id: string): HTMLElement | null;
  record(group: string): HTMLElement | null;
  actionButton(actionId: string, text: string): HTMLButtonElement | null;
  actionEl(actionId: string): HTMLElement | null;
  setVersion(st: Partial<VersionState>): Promise<void>;
  versionEl(): HTMLElement;
  conversation(): Conversation | null;
  caption(text: string, ts?: number): void;
  /** The version control's alternatives (version ids), the version in force first. */
  alts(): { key: string; short: string }[];
  /** The action's state as the store holds it (the fixture connector's or the server's). */
  stateOf(actionId: string): string | null;
  /** Resolves when the action reaches one of the states, or after ms. */
  waitState(actionId: string, states: string[], ms: number): Promise<void>;
  /** Resolves when the predicate holds, or after ms. */
  waitUntil(pred: () => boolean, ms: number): Promise<void>;
  /** What the action waits for now (the server's key, else its state's). */
  waitingOf(actionId: string): string | null;
  /** Every action on the stay, with the drafts the agent made since it opened. */
  actions(): ActionX[];
  linkChip(): HTMLElement | null;
  railSection(id: string): HTMLElement | null;
  /** Open a rail section, folding others until it fits; resolves once the rail has settled. */
  openRail(id: string): Promise<void>;
  navigate(r: string): Promise<void>;
  /** Scroll the side panel to its actions, so the section above ends cleanly. */
  revealActions(): void;
}

const T = (s: string) => toMs(s);

/** c1's moment: the documented codes change nothing today; on a payer's review the what-if the server sends prices them
 *  together (each finding's share is in its panel, as the server attributes it). Every clause comes from the payload. */
function defense(e: EncX): string {
  const s = (e.drg as { scenarios?: { id: string; label?: string; as_billed: { drg: string }; recomputed: { drg: string }; delta: number }[] }).scenarios
    ?.find((x) => !x.id.startsWith('if_answered'));
  const today = `DRG ${e.drg.as_billed.drg} ${e.drg.as_billed.drg === e.drg.recomputed.drg ? 'holds today' : `becomes DRG ${e.drg.recomputed.drg}`}.`;
  if (!s) return today;
  return `${today} ${s.label ?? 'On review'}: DRG ${s.as_billed.drg} as billed, DRG ${s.recomputed.drg} with the documented codes, ${money(s.delta)} at risk.`;
}

export function demoFor(e: EncX, d: DemoApi): Step[] {
  const [T0, T1] = d.strip.domain;
  const rowId = (code: string, billed?: boolean) => () => d.rows().find((x) => x.code === code && (billed == null || x.billed === billed))?.id ?? null;
  // A mark on the strip: the pointer goes to it (and presses it), then its ring goes out inside the strip once the
  // stage has settled from the side panel opening, so no ring ever lands on the panel
  const pick = (kind: string, id: () => string | null, o: { click?: boolean; ring?: 'accent' | 'blue' | 'text'; hold?: number; mark?: string }): Step[] => {
    const settle = o.click ? 480 : 0;
    return [
      step.highlight(() => { const i = id(); return i ? d.anchor(kind, i) : null; }, { click: o.click, ring: false, hold: 0, mark: o.mark }),
      step.act(() => new Promise<void>((res) => window.setTimeout(() => { const i = id(); if (i) d.strip.ring(kind, i, o.ring ?? 'accent'); res(); }, settle))),
      step.wait(Math.max(0, (o.hold ?? 700) - settle)),
    ];
  };
  // Ids differ between the fixtures and the engines' findings, so the scripts find things by what they are
  const finding = (pred: (f: Finding) => boolean) => e.findings.find(pred) ?? null;
  const noteOf = (f: Finding | null) => {
    const ev = f?.evidence.filter((x) => (x.kind === 'provider_statement' || x.kind === 'unsigned_draft') && x.note_id) ?? [];
    const id = (ev.find((x) => x.assertion === 'present') ?? ev[0])?.note_id;
    return id ? String(id) : null;
  };
  const actionFor = (kind: string, f?: Finding | null) => e.actions.find((a) => a.kind === kind
    && (!f || f.action_ids.includes(a.action_id) || ((a as { finding_ids?: string[] }).finding_ids ?? []).includes(f.finding_id)))?.action_id ?? null;
  const ladderOf = (pred: (l: NonNullable<EncX['levels']>[number]) => boolean) => {
    const l = (e.levels ?? []).find(pred);
    return l ? `level:${l.id}` : '';
  };
  // Approve, and where the server holds the approval for its veto window, send it; then wait for the target's answer
  const approveAndWait = (id: string | null, until: string[], mark: string): Step[] => !id ? [] : [
    step.act(() => d.revealActions()),
    step.highlight(() => d.actionButton(id, 'Approve'), { click: true, hold: 900, mark: 'approve' }),
    step.act(() => d.waitState(id, ['submitted', 'rejected', 'acknowledged', 'done'], 1800)),
    step.act(() => { if (d.stateOf(id) === 'approved') d.actionButton(id, 'Send')?.click(); }),
    step.act(() => d.waitState(id, until, 16000)),
    step.wait(1800, mark),
  ];
  const rewind: Step[] = [step.wait(500, 'headline'), step.act(() => d.seek(T0, true), 'rewind'), step.wait(300)];
  const end: Step[] = [step.wait(700, 'end')];
  switch (e.case_id) {
    case 'c1-medicine': {
      const enc = finding((f) => f.code_to === 'G9341');
      const note = noteOf(enc);
      const change = actionFor('coding_change', enc);
      return [
        ...rewind,
        step.act(() => d.play(T('2026-11-23T20:30:00'), 7), 'arrival'),
        step.wait(500),
        step.act(() => d.play(T('2026-11-24T12:40:00'), 6), 'encephalopathy'),
        ...(note ? pick('note', () => note, { click: true, ring: 'blue', hold: 2600, mark: 'statement' }) : []),
        // The finding's thread: the mental-status readings, the notes that state it, the code, and the rung it reaches
        ...pick('code', rowId('G9341', false), { click: true, ring: 'blue', hold: 3600, mark: 'missed-code' }),
        step.act(() => d.closePanel()),
        step.act(() => d.caption(defense(e))),
        step.highlight(() => d.ladder('scenario:payer_policy'), { ring: 'blue', hold: 3200, mark: 'defense' }),
        step.act(() => d.play(T1, 6), 'rest-of-stay'),
        step.highlight(() => d.record('facility'), { ring: 'accent', hold: 1800, mark: 'records' }),
        ...(enc ? [step.act(() => d.openFinding(enc.finding_id)), step.wait(900)] : []),
        ...(change ? [step.act(() => d.revealActions()), step.highlight(() => d.actionButton(change, 'Approve'), { click: true, hold: 2200, mark: 'approve' })] : []),
        step.act(() => d.closePanel()),
        ...end,
      ];
    }
    case 'c2-emergency': {
      const note = noteOf(finding((f) => f.type === 'invalid_for_setting'));
      const level = ladderOf((l) => l.billed !== l.recomputed);
      const fr = d.alts().find((a) => /-FR$/.test(a.key))?.key;
      return [
        ...rewind,
        step.act(() => d.play(T('2026-12-02T12:30:00'), 8), 'ed'),
        ...(note ? pick('note', () => note, { click: true, ring: 'blue', hold: 2600, mark: 'suspected' }) : []),
        ...pick('code', rowId('J189', true), { click: true, ring: 'accent', hold: 3000, mark: 'setting-rule' }),
        step.act(() => d.closePanel()),
        step.act(() => d.openRail('setting')),
        step.highlight(() => d.ladder('setting'), { ring: 'blue', hold: 3000, mark: 'two-settings' }),
        step.act(() => d.play(T1, 6), 'midnight'),
        step.act(() => d.openRail('claim')),
        step.highlight(() => (level ? d.ladder(level) : null), { ring: 'accent', hold: 1600, mark: 'level' }),
        ...(fr ? [
          step.act(() => d.setVersion({ mode: 'reprice', version: fr }), 'reprice-fr'),
          step.highlight(() => d.versionEl(), { ring: 'blue', hold: 1200 }),
          // The card shows the final rule's weights when the replay recomputes it
          step.act(() => d.openRail('setting')),
          step.highlight(() => (d.e().setting_contrast?.if_inpatient.version_id === fr ? d.ladder('setting') : null), { ring: 'blue', hold: 2000, mark: 'fr-weights' }),
          step.act(() => d.setVersion({ mode: 'reproduce' }), 'reproduce'),
        ] : []),
        ...end,
      ];
    }
    case 'c3-surgery': {
      const claim = actionFor('replacement_claim');
      const pair = ladderOf((l) => l.kind === 'pair');
      return [
        ...rewind,
        step.act(() => d.play(T('2026-11-12T09:20:00'), 9), 'operation'),
        ...pick('code', rowId('29877', true), { click: true, ring: 'accent', hold: 2400, mark: 'bundle' }),
        ...approveAndWait(claim, ['rejected', 'acknowledged', 'done'], 'rejected'),
        ...(claim ? [
          step.highlight(() => d.actionButton(claim, 'Fix and resend'), { click: true, hold: 900, mark: 'retry' }),
          step.act(() => d.waitState(claim, ['acknowledged', 'done'], 16000)),
          step.wait(1200, 'accepted'),
          step.highlight(() => d.actionEl(claim), { ring: 'blue', hold: 1600 }),
        ] : []),
        step.act(() => d.closePanel()),
        step.act(() => d.play(T1, 6), 'recovery'),
        step.highlight(() => (pair ? d.ladder(pair) : null), { ring: 'accent', hold: 3000, mark: 'allowed' }),
        ...end,
      ];
    }
    case 'c4-clinic': {
      const q = (e.queries ?? [])[0];
      const qf = q ? e.findings.find((f) => (f.action_ids ?? []).some((id) => (e.actions.find((a) => a.action_id === id)?.payload as { query_id?: string } | undefined)?.query_id === q.query_id)) ?? null : null;
      const qa = actionFor('cdi_query', qf);
      // The coding change the agent drafts from the signed answer (a new action on the same finding)
      const follow = () => d.actions().find((a) => a.kind === 'coding_change' && !e.actions.some((x) => x.action_id === a.action_id)
        && (a.finding_ids ?? []).some((id) => id === qf?.finding_id)) ?? null;
      return [
        ...rewind,
        step.act(() => d.play(T('2026-12-14T09:21:00'), 3), 'check-in'),
        step.act(() => d.zoom(T('2026-12-14T09:18:00'), T('2026-12-14T09:34:00'), 800), 'zoom'),
        step.act(() => d.play(T('2026-12-14T09:26:40'), 15), 'conversation'),
        step.highlight(() => d.conversation()?.keyTurn() ?? null, { ring: 'accent', hold: 3000, mark: 'kidneys' }),
        step.act(() => d.resetZoom(700)),
        step.act(() => d.play(T1, 5), 'questions'),
        step.highlight(() => d.conversation()?.question(0) ?? null, { click: true, ring: 'blue', hold: 3000, mark: q ? 'compliant-question' : 'question' }),
        // Send the question while the note is open; the answer comes back in the note, and is coded once it is signed
        ...(qa ? [step.act(() => d.revealActions()), step.highlight(() => d.actionButton(qa, 'Approve'), { click: true, hold: 900, mark: 'send-question' })] : []),
        step.act(() => d.closePanel()),
        step.highlight(() => d.record('hcc')?.querySelector('button') ?? null, { click: true, ring: 'text', hold: 3000, mark: 'compliance' }),
        step.act(() => { d.closePanel(); d.record('hcc')?.closest<HTMLElement>('.rec-slips')?.scrollTo({ left: 0, behavior: 'smooth' }); }),
        ...(qa && qf ? [
          step.act(() => d.openFinding(qf.finding_id)),
          step.act(() => d.waitUntil(() => d.waitingOf(qa) === 'signature' || d.stateOf(qa) === 'done', 26000)),
          step.highlight(() => d.actionEl(qa), { ring: 'blue', hold: 2600, mark: 'answered' }),
          step.act(() => d.waitUntil(() => !!follow(), 14000)),
          step.highlight(() => { const f = follow(); return f ? d.actionEl(f.action_id) : null; }, { ring: 'blue', hold: 3000, mark: 'coded-from-answer' }),
          step.act(() => d.closePanel()),
        ] : []),
        ...end,
      ];
    }
    case 'c5-births': {
      if (e.links.mother_csn) break;
      const cpt27 = d.alts().find((a) => a.key.endsWith('2027'))?.key;
      // The question on the hemoglobin goes out after the hemorrhage; its answer brings a coding change on top of the
      // recode, with the DRG and price it moves to
      const laborOf = () => d.e().lanes.labor as ({ labor_start_ts?: string; delivery_ts: string } | null);
      const anemia = finding((f) => f.type === 'missing_documentation');
      const anemiaQ = actionFor('cdi_query', anemia);
      const followUp = () => d.actions().find((a) => a.kind === 'coding_change' && !e.actions.some((x) => x.action_id === a.action_id)
        && (a.finding_ids ?? []).includes(anemia?.finding_id ?? '')) ?? null;
      return [
        ...rewind,
        step.act(() => d.play(T('2026-12-08T19:40:00'), 3), 'triage'),
        ...pick('pc08', () => 'pc08', { ring: 'blue', hold: 1300, mark: 'treated' }),
        step.act(() => d.play(T('2026-12-09T10:20:00'), 6), 'labor-curve'),
        step.act(() => d.zoom(T('2026-12-09T09:00:00'), T('2026-12-09T13:20:00'), 800), 'zoom'),
        step.act(() => d.play(T('2026-12-09T12:45:00'), 7), 'hemorrhage'),
        step.highlight(() => d.ladder('drg'), { ring: 'accent', hold: 1800, mark: 'drg-down' }),
        ...(anemiaQ ? [
          step.act(() => d.openFinding(anemia!.finding_id)),
          step.act(() => d.revealActions()),
          step.highlight(() => d.actionButton(anemiaQ, 'Approve'), { click: true, hold: 900, mark: 'send-question' }),
          step.act(() => d.closePanel()),
        ] : []),
        step.act(() => d.resetZoom(700)),
        step.act(() => d.play(T1, 4), 'anemia'),
        ...pick('code', rowId('O1413', true), { click: true, ring: 'accent', hold: 2600, mark: 'antepartum-code' }),
        step.act(() => d.closePanel()),
        ...(cpt27 ? [
          step.act(() => d.setVersion({ mode: 'reprice', version: cpt27 }), 'cpt-2027'),
          step.act(() => {
            const L = laborOf();
            return L ? d.zoom(toMs(L.labor_start_ts ?? L.delivery_ts) - 3 * 3600e3, toMs(L.delivery_ts) + 3 * 3600e3, 700) : undefined;
          }),
          ...pick('day', () => (laborOf()?.labor_start_ts ?? '2027-01-01').slice(0, 10), { ring: 'blue', hold: 1800, mark: 'labor-days' }),
          step.act(() => d.openRail('pro')),
          step.highlight(() => d.railSection('pro')?.querySelector('.proclaim') ?? null, { ring: 'blue', hold: 2200, mark: 'repriced' }),
          step.act(() => d.setVersion({ mode: 'reproduce' }), 'cpt-2026'),
          step.act(() => d.resetZoom(600)),
        ] : []),
        ...(anemiaQ ? [
          step.act(() => d.waitUntil(() => !!followUp(), 12000)),
          step.act(() => { if (followUp()) d.openFinding(anemia!.finding_id); }),
          step.highlight(() => { const f = followUp(); return f ? d.actionEl(f.action_id) : null; }, { ring: 'blue', hold: 3000, mark: 'if-answered' }),
          step.act(() => d.closePanel()),
        ] : []),
        step.highlight(() => d.linkChip(), { ring: 'text', hold: 1400, mark: 'newborn' }),
        ...end,
      ];
    }
    default:
      break;
  }
  if (e.links.mother_csn) {
    return [
      ...rewind,
      step.act(() => d.play(T1, 8), 'stay'),
      ...pick('code', rowId('Z3800', true), { click: true, ring: 'accent', hold: 2600, mark: 'newborn-code' }),
      step.act(() => d.closePanel()),
      step.highlight(() => d.linkChip(), { ring: 'text', hold: 1400, mark: 'mother' }),
      ...end,
    ];
  }
  const first = e.findings[0];
  return [
    ...rewind,
    step.act(() => d.play(T1, 12), 'stay'),
    ...(first ? [step.act(() => d.openFinding(first.finding_id), 'finding'), step.wait(2400), step.act(() => d.closePanel())] : []),
    ...end,
  ];
}

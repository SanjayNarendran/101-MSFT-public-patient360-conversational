// The right panel's contents: a finding with its receipts and its actions inline, a note with path A's spans highlighted
// in its text, a conversation, a signal, a code, the compliance note. Actions show their state and the buttons that
// move it; state changes arrive over the event stream (or the fixture connector) and ring once.

import { button, fmtClock, fmtDate, fmtNum, fmtTime, h, ringOnce, tag, toMs, wallNow, type Child } from '../../kit';
import type { ActionEventMessage, EncounterDetail, Finding, Note, Signal, Transcript } from '../../api';
import type { PanelContent } from '../../shell/panel';
import {
  ACTION_WORDS, changeText, codeText, conflictFindings, editMessage, humanize, money, NOTE_KIND, RECORD_WORDS, refWords, sentence, spanClass, STATE_WORDS, targetWords,
  TIER_WORDS, turnsOf, TYPE_WORDS, verbsFor, WAIT_WORDS, waitingOf, words, X,
  type ActionX, type Attribution, type CodeRow, type Query,
} from './model';
import { lagText, signalRule } from './lanes';

// Actions --------------------------------------------------------------------------------------------------------------

export type ActionChange = 'event' | 'refresh' | 'new';

export class ActionStore {
  private map = new Map<string, ActionX>();
  private fns = new Set<(a: ActionX, how: ActionChange) => void>();
  constructor(list: EncounterDetail['actions']) { for (const a of list) this.map.set(a.action_id, structuredClone(a) as ActionX); }
  get(id: string): ActionX | undefined { return this.map.get(id); }
  all(): ActionX[] { return [...this.map.values()]; }
  has(id: string): boolean { return this.map.has(id); }
  on(fn: (a: ActionX, how: ActionChange) => void): () => void { this.fns.add(fn); return () => { this.fns.delete(fn); }; }
  private emit(a: ActionX, how: ActionChange): void { for (const fn of this.fns) fn(a, how); }
  apply(m: ActionEventMessage): void {
    const a = this.map.get(m.action_id);
    if (!a) return;
    if (a.events.some((e) => e.ts === m.ts && e.state === m.state)) return;
    a.state = m.state;
    a.events = [...a.events, { ts: m.ts, state: m.state, detail: m.detail ?? {} }];
    // The server's waiting words were for the state before; the block works them out from the event until a refresh
    a.next_step = null;
    a.waiting_on = null;
    this.emit(a, 'event');
  }
  /** A draft the agent just made for this stay (a follow-up to an answer). */
  add(a: ActionX): void {
    if (this.map.has(a.action_id)) { this.refresh(a); return; }
    this.map.set(a.action_id, structuredClone(a));
    this.emit(this.map.get(a.action_id)!, 'new');
  }
  /** The server's whole action after an event: its waiting words, payload and receipt. An answer older than what the
   *  stream already brought is ignored. */
  refresh(a: ActionX): void {
    const cur = this.map.get(a.action_id);
    if (!cur || (a.events?.length ?? 0) < cur.events.length) return;
    this.map.set(a.action_id, structuredClone(a));
    this.emit(this.map.get(a.action_id)!, 'refresh');
  }
}

const STATE_TONE: Record<string, string> = {
  drafted: 'idle', approved: 'info', submitted: 'info', acknowledged: 'ok', done: 'ok', rejected: 'fail', retrying: 'warn', withdrawn: 'idle', reversed: 'idle',
};

// X12 fields by what they mean on a claim
const DETAIL_KEYS: Record<string, string> = {
  clm05_3: 'claim frequency', ref_f8: 'REF*F8 original claim', stc: 'status', reversal_of: 'reverses', original_paid: 'first paid', new_paid: 'now paid',
};

/** An event in words, then its transaction codes muted: "Rejected: no original claim number" · 277CA · A7:21. */
function detailEl(e: EncounterDetail, d: Record<string, unknown>): Child {
  const text = detailText(d);
  // A leading transaction name ("277CA rejected: ...", "999: ...") moves behind the words
  const m = /^((?:\d{3}[A-Z]{0,2}|[A-Z]{2,5}\d{0,3})(?: (?:accepted|rejected|acknowledged))?):\s+(.+)$/i.exec(text);
  const resp = (d?.response && typeof d.response === 'object' ? d.response : {}) as { code?: unknown };
  const code = d?.code ?? resp.code;
  const words = humanize(e, (m ? m[2]! : text).replace(/ · code [^·]+$/, ''));
  const codes = [m?.[1], code ? String(code) : ''].filter(Boolean);
  return [sentence(words), codes.length ? h('span', { class: 'mono faint' }, ` · ${codes.join(' · ')}`) : null];
}

function detailText(d: Record<string, unknown>): string {
  // The target system's own message (or its response's), an answer as who answered what, else the fields in words;
  // raw X12 segments, keys and bookkeeping stay in the action's record
  const resp = (d?.response && typeof d.response === 'object' ? d.response : {}) as { message?: unknown; code?: unknown };
  if (typeof d?.answer === 'string' && typeof d.message !== 'string') {
    return `${typeof d.answered_by === 'string' ? `${d.answered_by} answered` : 'Answered'}: ${d.answer}${typeof d.documented_in === 'string' ? ` · ${d.documented_in}` : ''}`;
  }
  const msg = typeof d?.message === 'string' ? d.message : typeof resp.message === 'string' ? resp.message : null;
  if (msg) {
    const more = (v: unknown) => (typeof v === 'string' && !msg.toLowerCase().includes(v.toLowerCase()) ? v : '');
    return [msg, more(d.fix), more(d.reason)].filter(Boolean).join(' · ');
  }
  const skip = new Set(['simulated', 'scripted', 'scripted_date', 'x12_codes', 'by', 'role', 'tier', 'idempotency_key', 'attempt',
    'x12_999', 'x12_277', 'x12_835', 'ack_999', 'response', 'proposed_fix', 'patient_share_before', 'patient_share_after', 'coinsurance']);
  const parts: string[] = [];
  for (const [k, v] of Object.entries(d ?? {})) {
    if (skip.has(k) || v == null || typeof v === 'object') continue;
    const key = DETAIL_KEYS[k] ?? k.replace(/_/g, ' ');
    parts.push(k === 'reason' || k === 'fix' || k === 'note' ? String(v) : `${key} ${typeof v === 'number' ? fmtNum(v, Math.abs(v) < 10000 && !Number.isInteger(v) ? 'usd_cents' : 'int') : v}`);
  }
  if (d?.by) parts.unshift(`by ${d.by}`);
  return parts.join(' · ');
}

/** An action's times: the clock on the day the view stands on (the encounter's now), the date as well on another day
 *  (a remittance a week later). */
const when = (ts: string, today: string): string => {
  const t = toMs(ts);
  return ts.slice(0, 10) === today.slice(0, 10) ? fmtTime(t) : fmtClock(t);
};

/** The wall clock's today, in the frame server times are in. */
/** Today's date on the health system's wall clock (YYYY-MM-DD). */
export const wallDay = (): string => { const d = wallNow(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

export function actionBlock(e: EncounterDetail, a: ActionX, store: ActionStore, act: (a: ActionX, verb: string) => void): HTMLElement {
  const el = h('div', { class: 'act', 'data-action': a.action_id });
  // "Today" is the newest of the encounter's now and the action's events before its final answer (a live server's clock
  // may be ahead of the stay's now; a remittance can be dated a week later and keeps its date)
  const today = () => [e.now_ts, ...(store.get(a.action_id) ?? a).events.filter((x) => x.state !== 'done').map((x) => x.ts)].sort().pop() ?? e.now_ts;
  const render = () => {
    const cur = store.get(a.action_id) ?? a;
    const seq = cur.expected_sequence?.length ? cur.expected_sequence : ['drafted', 'approved', 'submitted', 'acknowledged', 'done'];
    const reached = new Set<string>(cur.events.map((x) => x.state));
    const track = h('div', { class: 'act-track' }, seq.filter((s, i) => seq.indexOf(s) === i).map((s) =>
      h('span', { class: `stp${reached.has(s) ? ' on' : ''}${cur.state === s ? ' cur' : ''}${s === 'rejected' ? ' rej' : ''}` }, STATE_WORDS[s] ?? words(s))));
    const q = cur.kind === 'cdi_query' ? (X(e).queries ?? []).find((x) => x.query_id === (cur.payload as { query_id?: string }).query_id) : null;
    const last = cur.events[cur.events.length - 1];
    // What it waits for, in the server's words when it has sent them
    const wk = SETTLED.has(cur.state) ? null : waitingOf(cur);
    // Who approves it (E2 names the role), and the action's own short title when it has one
    const role = typeof cur.approver_role === 'string' ? cur.approver_role : typeof (cur.receipt as { approver_role?: unknown })?.approver_role === 'string' ? (cur.receipt as { approver_role: string }).approver_role : null;
    const wait = wk ? cur.next_step || (wk === 'approval' && role && cur.tier !== 'auto' ? `Waits for approval: ${role}` : WAIT_WORDS[wk] ?? words(wk)) || null : null;
    const isToday = !!last && last.ts.slice(0, 10) === wallDay();
    const answer = [...cur.events].reverse().map((x) => x.detail?.answer).find((x): x is string => typeof x === 'string') ?? null;
    const parts: (HTMLElement | null)[] = [
      h('div', { class: 'act-h' },
        h('span', { class: 'act-t mono', title: isToday ? "Today's clock: actions run now, after the stay" : '' }, last ? `${isToday ? 'today ' : ''}${when(last.ts, today())}` : ''),
        h('span', { class: 'act-k' }, ACTION_WORDS[cur.kind] ?? words(cur.kind)),
        h('span', { class: 'act-tier', title: role && cur.tier !== 'auto' ? `Approver: ${role}` : '' }, TIER_WORDS[cur.tier] ?? words(cur.tier)),
        h('span', { class: 'spacer' }),
        h('span', { class: `act-state st-${STATE_TONE[cur.state] ?? 'idle'}${wk === 'signature' ? ' sig' : ''}` }, wk === 'signature' ? 'Answered' : STATE_WORDS[cur.state] ?? words(cur.state))),
      // E2's short title, when it has one, names the action on a line of its own; the summary gives the detail
      typeof cur.title === 'string' && cur.title ? h('div', { class: 'act-ti' }, cur.title) : null,
      h('div', { class: 'act-sum' }, humanize(e, cur.summary, store.all())),
      wait ? h('div', { class: `act-wait w-${wk}` }, h('i', { 'aria-hidden': 'true' }), humanize(e, wait, store.all())) : null,
      actFacts(cur, store),
      track,
      q ? queryBlock(q, (cur.payload as { timing?: Timing }).timing ?? null, answer) : null,
      cur.events.length > 1 ? h('ol', { class: 'act-ev' }, cur.events.slice(1).map((ev) =>
        h('li', { class: `ev st-${STATE_TONE[ev.state] ?? 'idle'}` }, h('span', { class: 'mono' }, when(ev.ts, today())), h('b', null, STATE_WORDS[ev.state] ?? words(ev.state)), h('span', null, detailEl(e, ev.detail))))) : null,
      h('div', { class: 'act-f' }, h('span', { class: 'mono faint', title: cur.target_system }, targetWords(cur as ActionX & { target_label?: unknown })), h('span', { class: 'spacer' }),
        verbsFor(cur).map((v) => button(v.label, { kind: v.kind, onClick: () => act(cur, v.verb) })))];
    el.replaceChildren(...parts.filter((p): p is HTMLElement => !!p));
  };
  render();
  const off = store.on((x, how) => {
    if (x.action_id !== a.action_id) return;
    render();
    if (!el.isConnected || how === 'refresh') return;
    void ringOnce(el.querySelector('.act-state') ?? el, { color: x.state === 'rejected' ? 'fail' : 'blue' });
    // Keep the newest step in view while the person watches the answer come in (the panel scrolls, never the stage)
    requestAnimationFrame(() => {
      const sc = scroller(el);
      if (!sc) return;
      const r = el.getBoundingClientRect(), b = sc.getBoundingClientRect();
      if (r.bottom > b.bottom && r.top < b.bottom) sc.scrollTop += Math.min(r.bottom - b.bottom + 12, r.top - b.top - 8);
    });
  });
  const mo = new MutationObserver(() => { if (!el.isConnected) { off(); mo.disconnect(); } });
  queueMicrotask(() => { if (el.parentNode) mo.observe(el.ownerDocument.body, { childList: true, subtree: true }); });
  return el;
}

interface Timing { kind?: string; label?: string; house_rule?: string }

const SETTLED = new Set(['done', 'withdrawn', 'reversed']);

/** An action's numbers and terms as the server drafted them: the DRG and price a coding change moves (and the change it
 *  goes on top of), the measure a quality fix touches, the visits a charge leaves for later. */
function actFacts(a: ActionX, store: ActionStore): HTMLElement | null {
  const p = a.payload as Record<string, any>;
  const rows: [string, Child][] = [];
  if (p.drg_before && p.drg_after) {
    const priced = typeof p.price_before === 'number' && typeof p.price_after === 'number';
    const d = typeof a.dollars === 'number' ? a.dollars : priced ? Math.round((p.price_after - p.price_before) * 100) / 100 : null;
    // A change that leaves the DRG where it was says so once
    rows.push(['DRG', p.drg_before === p.drg_after && !d ? [h('b', null, String(p.drg_after)), ' stays', priced ? ` · ${money(p.price_after, true)}` : '']
      : [`${p.drg_before} → `, h('b', null, String(p.drg_after)),
        priced ? ` · ${money(p.price_before, true)} → ${money(p.price_after, true)}` : '',
        d ? h('span', { class: `dd ${d > 0 ? 'pos' : 'neg'}` }, ` ${d > 0 ? '+' : '−'}${money(Math.abs(d), true)}`) : '']]);
  }
  if (typeof p.base_action === 'string') {
    const b = store.get(p.base_action);
    rows.push(['On top of', h('span', null, b ? `the ${(ACTION_WORDS[b.kind] ?? words(b.kind)).toLowerCase()} (${(STATE_WORDS[b.state] ?? words(b.state)).toLowerCase()})` : 'the earlier coding change')]);
  }
  if (typeof p.measure_effect === 'string') rows.push(['Measure effect', `${typeof p.measure === 'string' ? `${p.measure} · ` : ''}${p.measure_effect}`]);
  const ahead = Array.isArray(p.forecast) ? p.forecast as { code: string; modifiers?: string[]; dos?: string; amount?: number | null; note?: string }[] : [];
  if (ahead.length) {
    rows.push(['Later visits', [ahead.map((ln) => `${ln.code}${ln.modifiers?.length ? `-${ln.modifiers.join('-')}` : ''}${ln.dos ? ` ${fmtDate(ln.dos)}` : ''}`).join(', '),
      ahead[0]!.note ? `: ${ahead[0]!.note}` : '', typeof p.forecast_amount === 'number' ? ` · ${money(p.forecast_amount, true)}` : '', ' ', tag('plain', 'Forecast')]]);
  }
  return rows.length ? h('dl', { class: 'act-facts' }, rows.map(([k, v]) => [h('dt', null, k), h('dd', null, v)])) : null;
}

function queryBlock(q: Query, timing: Timing | null = null, answer: string | null = null): HTMLElement {
  const other = q.options.some((o) => /^other/i.test(o)), und = q.options.some((o) => /undetermined/i.test(o));
  const checks = [
    q.format === 'multiple_choice' ? 'Multiple choice' : 'Open-ended',
    'with the clinical indicators',
    other ? '"Other" offered' : null,
    und ? '"Clinically undetermined" offered' : null,
    'no payment or quality effect in the text',
  ].filter(Boolean).join(' · ');
  return h('div', { class: 'qry' },
    h('div', { class: 'qry-h' }, q.title),
    h('p', { class: 'qry-q' }, q.question),
    h('ul', { class: 'qry-o' }, q.options.map((o) => {
      const picked = !!answer && answer.trim().toLowerCase() === o.trim().toLowerCase();
      return h('li', { class: picked ? 'on' : '' }, h('i', { class: `box${picked ? ' on' : ''}`, 'aria-hidden': 'true' }, picked ? h('span', { class: 'ck' }) : ''), o, picked ? h('span', { class: 'faint' }, ' · the answer') : null);
    })),
    h('div', { class: 'qry-i' }, h('span', { class: 'eyebrow' }, 'Clinical indicators in the question'),
      h('ul', null, q.indicators.map((i) => h('li', null, i.text, h('span', { class: 'faint' }, ` · ${i.source}`))))),
    h('div', { class: 'qry-c' }, checks),
    timing?.label ? h('div', { class: 'qry-t' }, h('b', null, timing.label), timing.house_rule ? h('span', null, timing.house_rule) : null) : null);
}

// Text with spans --------------------------------------------------------------------------------------------------------

interface Sp { start: number; end: number; cls: string; title: string; id: string; findings: string[] }

/** Text with its spans marked; overlapping spans take the strongest style. */
export function markedText(text: string, spans: Sp[], focus?: string | null): HTMLElement {
  const cuts = new Set<number>([0, text.length]);
  for (const s of spans) { cuts.add(s.start); cuts.add(s.end); }
  const pts = [...cuts].sort((a, b) => a - b);
  const rank = (c: string) => (c.includes('conf') ? 3 : c.includes('a') ? 2 : 1);
  const out = h('div', { class: 'marked' });
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i]!, b = pts[i + 1]!;
    const seg = text.slice(a, b);
    const cover = spans.filter((s) => s.start <= a && s.end >= b);
    if (!cover.length) { out.append(seg); continue; }
    const top = cover.reduce((m, s) => (rank(s.cls) > rank(m.cls) ? s : m));
    const isFocus = !!focus && cover.some((s) => s.findings.includes(focus));
    out.append(h('mark', { class: `${top.cls}${isFocus ? ' focus' : ''}`, title: top.title, 'data-span': top.id }, seg));
  }
  return out;
}


function scroller(el: HTMLElement): HTMLElement | null {
  for (let p = el.parentElement; p; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY;
    if ((o === 'auto' || o === 'scroll') && p.scrollHeight > p.clientHeight) return p;
  }
  return null;
}

/** A note's text with its 80-column line breaks joined (each break becomes a space, so offsets hold); headings, list
 *  items, "Label:" lines and blank lines keep their breaks. */
export function unwrap(text: string): string {
  const lines = text.split('\n');
  const keep = (a: string, b: string) => !a.trim() || !b.trim() || /^[A-Z][A-Z &/]{3,}:?$/.test(a.trim()) || /^[A-Z][A-Z &/]{3,}:?$/.test(b.trim())
    || /^\s*([-•*]|\d+[.)])\s/.test(b) || /^[A-Z][A-Za-z /&]{1,30}:\s/.test(b) || /[:]$/.test(a.trim());
  let out = lines[0] ?? '';
  for (let i = 1; i < lines.length; i++) out += (keep(lines[i - 1]!, lines[i]!) ? '\n' : ' ') + lines[i];
  return out;
}

export function notePanel(e: EncounterDetail, n: Note, focus: string | null, back?: () => void): PanelContent {
  const conflicts = conflictFindings(e);
  const spans: Sp[] = n.spans.map((s) => {
    const sx = s as typeof s & { kind?: string; code?: string };
    const cls = spanClass(conflicts, { kind: sx.kind, assertion: s.assertion, finding_ids: s.finding_ids });
    return { start: s.start, end: s.end, id: s.span_id, findings: s.finding_ids, cls,
      title: `${cls === 'sp conf' ? 'Disagrees with the recording' : cls === 'sp neg' ? 'Pertinent negative' : cls === 'sp i' ? 'Indicator' : 'Provider statement'}${sx.code ? ` · ${codeText(sx.code)}` : ''}` };
  });
  const lag = n.signed_ts ? toMs(n.signed_ts) - toMs(n.service_from) : null;
  const body = markedText(unwrap(n.text), spans, focus);
  body.classList.add('note-text');
  requestAnimationFrame(() => requestAnimationFrame(() => {
    // Scroll the panel alone (scrollIntoView would also move the stage and the rail behind it)
    const m = body.querySelector<HTMLElement>('mark.focus') ?? body.querySelector<HTMLElement>('mark.sp.a, mark.sp.conf');
    const sc = m ? scroller(m) : null;
    if (!m || !sc) return;
    const r = m.getBoundingClientRect(), b = sc.getBoundingClientRect();
    sc.scrollTop += r.top - b.top - (sc.clientHeight - r.height) / 2;
  }));
  return {
    eyebrow: `${NOTE_KIND[n.kind] ?? words(n.kind)} note · ${n.signed_ts ? 'signed' : 'not signed'}`,
    title: sentence(n.title), width: '46rem',
    sub: h('span', null, n.author, ' · care from ', fmtClock(toMs(n.service_from)),
      n.signed_ts ? [', signed ', fmtClock(toMs(n.signed_ts)), h('b', null, `, ${lagText(lag!)} later`)] : ', not signed yet'),
    tags: ['Simulated'],
    body: [
      h('div', { class: 'note-key' },
        spans.some((x) => x.cls === 'sp a') ? h('span', null, h('mark', { class: 'sp a' }, 'Provider statement'), ' can support a code') : null,
        spans.some((x) => x.cls === 'sp i') ? h('span', null, h('mark', { class: 'sp i' }, 'Indicator'), ' starts a question, never a code') : null,
        spans.some((x) => x.cls === 'sp neg') ? h('span', null, h('mark', { class: 'sp neg' }, 'Pertinent negative'), ' as written') : null,
        spans.some((x) => x.cls === 'sp conf') ? h('span', null, h('mark', { class: 'sp conf' }, 'Disagrees'), ' with the recording') : null),
      body],
    foot: back ? button('Back to the finding', { kind: 'ghost', onClick: back }) : undefined,
  };
}

export function transcriptPanel(e: EncounterDetail, t: Transcript, focus: string | null): PanelContent {
  const conflicts = conflictFindings(e);
  const tx = t as Transcript & { title?: string; speakers?: { name: string; role: string }[] };
  return {
    eyebrow: 'Recorded conversation · ambient, synthetic', title: tx.title ?? 'Conversation', width: '44rem',
    sub: `${fmtClock(toMs(t.ts_start))} to ${fmtTime(toMs(t.ts_end))} · ${(tx.speakers ?? []).map((s) => `${s.name} (${s.role})`).join(', ')}`,
    tags: ['Simulated'],
    body: [
      h('p', { class: 'muted small' }, 'A transcript is a clinical indicator: it can start a question to the provider and never produces a code.'),
      h('ol', { class: 'turns' }, turnsOf(t).map((u) => {
        const spans: Sp[] = (u.spans ?? []).map((s) => ({ start: s.start, end: s.end, id: s.span_id, findings: s.finding_ids,
          cls: s.finding_ids.some((f) => conflicts.has(f)) ? 'sp conf' : 'sp i', title: s.finding_ids.some((f) => conflicts.has(f)) ? 'Disagrees with the draft note' : 'Cited by a finding' }));
        const key = spans.length > 0;
        return h('li', { class: `turn r-${u.role}${key ? ' kt' : ''}` },
          h('span', { class: 'mono t' }, fmtTime(toMs(u.ts))), h('span', { class: 'who' }, u.speaker),
          markedText(u.text, spans, focus));
      })),
    ],
  };
}

export function signalPanel(e: EncounterDetail, s: Signal, openFinding: (id: string) => void): PanelContent {
  const refs = new Set(s.indicators.map((i) => i.ref));
  const linked = e.findings.filter((f) => f.evidence.some((ev) => refs.has(String(ev.ref))));
  const pb = e.codes.path_b.find((p) => p.signal_ids.includes(s.signal_id));
  return {
    eyebrow: `Clinical indicator · ${signalRule(s)}`, title: s.label, sub: `${fmtClock(toMs(s.ts))} · from the structured data`,
    tags: ['Simulated'],
    body: [
      h('p', { class: 'muted' }, 'Clinical indicators come from vitals, labs and the medication record, read by versioned criteria. They can start a question to the provider; they never produce a code.'),
      h('table', { class: 'tbl dense' }, h('tbody', null, s.indicators.map((i) => h('tr', null,
        h('td', null, refWords(e, i.ref), i.ref.includes('@') ? h('span', { class: 'faint' }, ` ${fmtTime(toMs(i.ref.split('@')[1]!))}`) : null),
        h('td', { class: 'r' }, i.value))))),
      pb ? h('p', null, h('b', null, 'Indicator: '), pb.label) : null,
      linked.length ? [h('div', { class: 'eyebrow pad' }, 'Findings that cite it'), ...linked.map((f) => findingRow(f, () => openFinding(f.finding_id)))] : null,
    ],
  };
}

const atRisk = (f: Finding): number => Number((f as Finding & { dollars_at_risk?: number | null }).dollars_at_risk ?? 0);

function priceWord(f: Finding): string {
  const d = f.dollars_delta ?? null;
  if (d != null && d > 0) return 'Pays more';
  if (d != null && d < 0) return 'Pays less';
  if (atRisk(f)) return 'At risk on review';
  if (d === 0) return 'No price change';
  return f.direction === 'up' ? 'Pays more' : f.direction === 'down' ? 'Pays less' : 'No price change';
}

export function findingRow(f: Finding, open: () => void): HTMLElement {
  const b = h('button', { type: 'button', class: `frow d-${f.direction}`, 'data-finding': f.finding_id },
    h('span', { class: 'fr-c' }, changeText(f)),
    h('span', { class: 'fr-t' }, TYPE_WORDS[f.type] ?? words(f.type), ' · ', RECORD_WORDS[f.record] ?? words(f.record)),
    h('span', { class: `fr-d${(f.dollars_delta ?? 0) < 0 ? ' neg' : (f.dollars_delta ?? 0) > 0 ? ' pos' : ''}${atRisk(f) ? ' risk' : ''}` },
      f.dollars_delta ? `${f.dollars_delta > 0 ? '+' : '−'}${money(Math.abs(f.dollars_delta), true)}` : atRisk(f) ? `$0 · ${money(atRisk(f), false)} at risk` : f.dollars_delta === 0 ? '$0' : '–'));
  b.addEventListener('click', open);
  return b;
}

// A finding with its receipts ---------------------------------------------------------------------------------------

/** A rule in a line: its title, the version in force by its registry name, the citation without its address, and the
 *  address as a short link. */
function ruleItem(r: { rule_id: string; version_id: string; title: string; citation: string; section?: string }, e: EncounterDetail): HTMLElement {
  const url = /https?:\/\/\S+/.exec(r.citation)?.[0]?.replace(/[.,;)]+$/, '') ?? null;
  const said = r.citation.replace(/\s*https?:\/\/\S+/g, '').replace(/[.\s]+$/, '');
  // The section the server names, where the citation doesn't already
  const cite = r.section && !said.includes(r.section) ? `${said}${said ? ', ' : ''}${r.section}` : said;
  const v = e.versions.selected.find((x) => x.version_id === r.version_id);
  const host = url ? (/cms\.gov/.test(url) ? 'CMS source' : /ahima|acdis/.test(url) ? 'AHIMA source' : 'Source') : '';
  return h('li', null,
    h('b', null, r.title || r.rule_id),
    h('span', null, cite, v ? h('span', { class: 'faint' }, ` · ${v.label}`) : null,
      url ? [' · ', h('a', { href: url, target: '_blank', rel: 'noopener', class: 'src' }, `${host} ↗`)] : null));
}

export interface FindingPanelDeps {
  /** A rule's title from the rules registry, when the server's rule carries none. */
  ruleTitle?(ruleId: string): string | undefined;
  store: ActionStore;
  act(a: ActionX, verb: string): void;
  openNote(noteId: string, findingId: string): void;
  openTranscript(id: string, findingId: string): void;
}

const EV_KIND: Record<string, string> = {
  provider_statement: 'Provider statement', indicator: 'Indicator', transcript: 'Recording', record: 'Record',
  unsigned_draft: 'Draft note, not signed', provider_statement_other_encounter: 'Provider statement, another visit',
};

export function findingPanel(e: EncounterDetail, f: Finding, d: FindingPanelDeps): PanelContent {
  const fx = f as Finding & { rule?: { citation?: string; decides?: string }; cc_mcc?: { level?: string; pdx_excluded?: boolean; table?: string; note?: string }; poa_from?: string; poa_to?: string; appears_ts?: string; quality?: Record<string, unknown> | null; dollars_note?: string; scenario?: string | null };
  const notes = new Map(e.lanes.notes.map((n) => [n.note_id, n]));
  const sigRefs = new Map<string, Signal>();
  for (const s of e.lanes.signals) for (const i of s.indicators) sigRefs.set(i.ref, s);
  // The three paths
  const aSpans = f.evidence.filter((ev) => ev.kind === 'provider_statement' || ev.kind === 'unsigned_draft');
  const bSigs = [...new Set(f.evidence.map((ev) => sigRefs.get(String(ev.ref))).filter((s): s is Signal => !!s))];
  const finalCodes = new Set(e.codes.final.map((c) => c.code));
  const target = f.code_to ?? f.code_from;
  const inFinal = target ? finalCodes.has(target) : false;
  const paths = h('div', { class: 'paths' },
    pathRow('A', 'Provider statements, verbatim', aSpans.length ? `${aSpans.length} statement${aSpans.length === 1 ? '' : 's'} in ${new Set(aSpans.map((x) => x.note_id)).size} note${new Set(aSpans.map((x) => x.note_id)).size === 1 ? '' : 's'}` : 'No provider statement', aSpans.length ? 'yes' : 'no'),
    pathRow('B', 'Clinical indicators, structured data', bSigs.length ? bSigs.map((s) => s.label).join('; ') : f.evidence.some((x) => x.kind === 'indicator') ? 'Indicators in the record' : 'No signal', bSigs.length || f.evidence.some((x) => x.kind === 'indicator') ? 'yes' : 'no'),
    pathRow('C', 'Final codes', target ? `${codeText(target)} ${inFinal ? 'is on the claim' : 'is not on the claim'}` : 'No code', f.type === 'documented_not_coded' ? (inFinal ? 'yes' : 'no') : inFinal ? 'bad' : 'no'));
  // Each piece of evidence once: the same words from the same note, or the same reading, read once
  const seenEv = new Set<string>();
  const uniqueEv = f.evidence.filter((ev) => {
    const k = `${String(ev.note_id ?? ev.transcript_id ?? '')}|${String(ev.quote ?? ev.ref ?? '').toLowerCase().replace(/\W+/g, ' ').trim()}`;
    if (seenEv.has(k)) return false;
    seenEv.add(k);
    return true;
  });
  const evidence = h('ol', { class: 'ev-list' }, uniqueEv.map((ev) => {
    const kind = String(ev.kind ?? 'record');
    const n = ev.note_id ? notes.get(String(ev.note_id)) : null;
    const src: Child[] = [];
    // Where it comes from, in words: the note and who signed it when, the recording, or the reading with its date
    if (n) src.push(`${sentence(n.title)} · ${n.author.replace(/,.*$/, '')} · ${n.signed_ts ? `signed ${fmtClock(toMs(n.signed_ts))}` : 'not signed'}`);
    else if (ev.transcript_id) src.push(`Recording · ${String(ev.label ?? ev.role ?? '')} · ${ev.ts ? fmtClock(toMs(String(ev.ts))) : ''}`);
    else if (ev.ref) src.push(refWords(e, String(ev.ref)));
    else if (ev.label) src.push(String(ev.label));
    // A reading in the server's words with its date ("eGFR 48 on 20 Oct 2025"), else its value
    const quote = ev.quote ? h('q', null, String(ev.quote).replace(/\s+/g, ' ')) : h('span', { class: 'val' }, String(ev.text ?? ev.value ?? ''));
    if (ev.text && !n && !ev.transcript_id) src.splice(0, src.length, String(ev.label ?? '') ? sentence(String(ev.label)) : '');
    const li = h('li', { class: `ev k-${kind}` }, h('span', { class: 'ek' }, EV_KIND[kind] ?? words(kind)), quote, h('span', { class: 'es', title: ev.ref ? refWords(e, String(ev.ref)) : '' }, src));
    if (n) { li.classList.add('click'); li.addEventListener('click', () => d.openNote(n.note_id, f.finding_id)); }
    else if (ev.transcript_id) { li.classList.add('click'); li.addEventListener('click', () => d.openTranscript(String(ev.transcript_id), f.finding_id)); }
    return li;
  }));
  const change: Child[] = [];
  if (f.code_from || f.code_to) change.push(h('div', { class: 'chg' },
    f.code_from ? h('s', { class: 'from mono' }, codeText(f.code_from)) : h('span', { class: 'faint' }, 'not on the claim'),
    h('span', { class: 'arr' }, '→'), f.code_to ? h('b', { class: 'to mono' }, codeText(f.code_to)) : h('span', { class: 'faint' }, 'off the claim')));
  const facts: [string, Child][] = [];
  // The severity, and when it doesn't count beside this principal diagnosis, the server's note on the exclusion
  if (fx.cc_mcc?.level) facts.push(['Severity', fx.cc_mcc.pdx_excluded && fx.cc_mcc.note ? fx.cc_mcc.note : `${fx.cc_mcc.level}${fx.cc_mcc.pdx_excluded ? ', excluded with this principal diagnosis' : ''}${fx.cc_mcc.table ? ` (${fx.cc_mcc.table})` : ''}`]);
  // An edit in its own words ("29877 isn't reported with 29881 on the same knee")
  if (editMessage(f)) facts.push(['Edit', editMessage(f)]);
  if (fx.poa_from !== fx.poa_to && (fx.poa_from || fx.poa_to)) facts.push(['Present on admission', `${fx.poa_from ?? '–'} → ${fx.poa_to ?? '–'}`]);
  facts.push(['Price effect', f.dollars_delta == null ? 'None priced' : `${f.dollars_delta > 0 ? '+' : f.dollars_delta < 0 ? '−' : ''}${money(Math.abs(f.dollars_delta), true)}`]);
  if (fx.dollars_note) facts.push(['', fx.dollars_note]);
  // A payer-review what-if, as the server attributes it to this finding: the DRG step it takes on the ladder and the
  // rungs' prices, with the difference every documented code makes together (a per-code amount would depend on the order
  // the codes are added), then the server's own sentence about it
  type Sc = { label?: string; delta?: number; attribution?: Attribution[]; family?: { drg: string; price: number }[] };
  const share = ((e.drg as { scenarios?: Sc[] }).scenarios ?? [])
    .flatMap((sc) => (sc.attribution ?? []).filter((a) => a.finding_id === f.finding_id).map((a) => ({ sc, a })))[0];
  if (share) {
    const price = new Map((share.sc.family ?? []).map((r) => [r.drg, r.price]));
    const { a, sc } = share;
    const together = typeof sc.delta === 'number' ? `; ${money(sc.delta, true)} with every documented code` : '';
    facts.push(['At risk on review', a.from_drg !== a.to_drg
      ? `DRG ${a.from_drg} → ${a.to_drg} with ${codeText(a.code)}${price.has(a.from_drg) && price.has(a.to_drg) ? ` (${money(price.get(a.from_drg)!, true)} → ${money(price.get(a.to_drg)!, true)})` : ''}${together}`
      : `No DRG step: ${a.effect}${together}`]);
  } else if (atRisk(f)) facts.push(['At risk on review', money(atRisk(f), true)]);
  if (fx.scenario) facts.push([share || atRisk(f) ? '' : 'At risk on review', fx.scenario]);
  if (fx.quality) {
    // Each measure's effect in words; a measure's own record (its truth and as-recorded flags) stays out of the fact
    const said = Object.entries(fx.quality).map(([k, v]) => typeof v === 'string' ? v : (v as { effect?: string } | null)?.effect ? `${k.toUpperCase().replace(/^PC(\d)/, 'PC-$1')}: ${(v as { effect: string }).effect}` : null).filter(Boolean);
    if (said.length) facts.push(['Quality', said.join('; ')]);
  }
  if (fx.appears_ts) facts.push(['Evidence sufficient', fmtClock(toMs(fx.appears_ts))]);
  // Each rule once (by rule and version), by its title, with its source as a short link
  const ruleRows = [
    ...(fx.rule?.citation ? [{ rule_id: (fx.rule as { rule_id?: string }).rule_id ?? '', version_id: (fx.rule as { version_id?: string }).version_id ?? '', title: fx.rule.decides ?? '', citation: fx.rule.citation }] : []),
    ...f.rule_versions.map((r) => ({ rule_id: r.rule_id, version_id: r.version_id, title: (r as { title?: string }).title ?? d.ruleTitle?.(r.rule_id) ?? '', citation: r.citation, section: (r as { section?: string }).section })),
  ];
  const seenRule = new Set<string>();
  // The finding's own rule and its version list name the same rule: once, with the version when one carries it
  const versioned = new Set(ruleRows.filter((r) => r.version_id).map((r) => r.rule_id));
  const rules = h('ul', { class: 'rules' }, ruleRows.filter((r) => !(r.rule_id && !r.version_id && versioned.has(r.rule_id))).filter((r) => {
    const k = r.rule_id ? `${r.rule_id}|${r.version_id}` : r.citation;
    if (seenRule.has(k)) return false;
    seenRule.add(k);
    return true;
  }).map((r) => ruleItem(r, e)));
  // The finding's actions, then any the agent drafted for it since (a coding change for a question's answer)
  const listed = (f.action_ids ?? []).map((id) => d.store.get(id)).filter((a): a is ActionX => !!a);
  const acts = [...listed, ...d.store.all().filter((a) => !listed.includes(a) && (a.finding_ids ?? []).includes(f.finding_id))];
  const actsHead = h('div', { class: 'eyebrow pad acts-head', hidden: !acts.length }, `Actions · ${acts.length}`);
  const actsHost = h('div', { class: 'acts' }, acts.map((a) => actionBlock(e, a, d.store, d.act)));
  const off = d.store.on((a, how) => {
    if (how !== 'new') return;
    if (!actsHost.isConnected) { off(); return; }
    if (!(a.finding_ids ?? []).includes(f.finding_id) || actsHost.querySelector(`[data-action="${CSS.escape(a.action_id)}"]`)) return;
    const blk = actionBlock(e, a, d.store, d.act);
    actsHost.append(blk);
    actsHead.textContent = `Actions · ${actsHost.children.length}`;
    actsHead.hidden = false;
    // Bring the new draft into view in the panel (never the stage), then ring it
    requestAnimationFrame(() => {
      const sc = scroller(blk);
      if (sc) {
        const r = blk.getBoundingClientRect(), b = sc.getBoundingClientRect();
        if (r.bottom > b.bottom) sc.scrollTop += Math.min(r.bottom - b.bottom + 12, r.top - b.top - 8);
      }
      void ringOnce(blk, { color: 'blue' });
    });
  });
  return {
    eyebrow: `Finding · ${TYPE_WORDS[f.type] ?? words(f.type)} · ${RECORD_WORDS[f.record] ?? words(f.record)}`,
    title: changeText(f), width: '42rem',
    sub: f.summary,
    tags: [tag('sim'), tag('plain', `${f.confidence} confidence`), tag('plain', priceWord(f))],
    body: [
      change,
      h('dl', { class: 'facts' }, facts.map(([k, v]) => [h('dt', null, k), h('dd', null, v)])),
      h('div', { class: 'eyebrow pad' }, 'Three readings of the same stay'), paths,
      h('div', { class: 'eyebrow pad' }, `Receipts · ${f.evidence.length} pieces of evidence`), evidence,
      h('div', { class: 'eyebrow pad' }, 'Rules in force on the date'), rules,
      actsHead, actsHost,
    ],
  };
}

function pathRow(k: string, title: string, text: string, state: 'yes' | 'no' | 'bad'): HTMLElement {
  return h('div', { class: `path p-${state}` }, h('span', { class: 'pk' }, k), h('span', { class: 'pt' }, title), h('span', { class: 'pv' }, text),
    h('span', { class: 'ps' }, state === 'yes' ? 'Present' : state === 'bad' ? 'On the claim' : 'Absent'));
}

// A code without a finding --------------------------------------------------------------------------------------------

export function codePanel(e: EncounterDetail, r: CodeRow, openNote: (id: string) => void): PanelContent {
  const spans = e.lanes.notes.flatMap((n) => n.spans.filter((s) => r.spanIds.includes(s.span_id)).map((s) => ({ n, s })));
  return {
    eyebrow: `${r.billed ? 'On the claim' : 'Proposed'} · ${r.fam.toUpperCase().replace('ICD10', 'ICD-10-')}`,
    title: `${codeText(r.code, r.fam)} ${r.label}`,
    sub: `Documented and coded. The evidence holds from ${fmtClock(r.from)}${r.poa ? `, present on admission ${r.poa}` : ''}${r.cc ? `, ${r.cc}` : ''}.`,
    tags: ['Simulated'],
    body: [
      h('div', { class: 'eyebrow pad' }, `Provider statements · ${spans.length} verbatim`),
      h('ol', { class: 'ev-list' }, spans.map(({ n, s }) => {
        const li = h('li', { class: 'ev k-provider_statement click' }, h('span', { class: 'ek' }, NOTE_KIND[n.kind] ?? words(n.kind)), h('q', null, s.text.replace(/\s+/g, ' ')),
          h('span', { class: 'es' }, `${n.title} · ${n.signed_ts ? `signed ${fmtClock(toMs(n.signed_ts))}` : 'not signed'}`));
        li.addEventListener('click', () => openNote(n.note_id));
        return li;
      })),
    ],
  };
}

// Compliance note (risk adjustment, kept out of the question) --------------------------------------------------------

export function compliancePanel(e: EncounterDetail): PanelContent {
  const c = X(e).compliance as Record<string, any>;
  // Each scored set the server sends (as drafted, and each "if ..." answer), under its own name
  const scenarios = Object.entries(c).filter(([, v]) => v && typeof v === 'object' && !Array.isArray(v) && 'codes' in v) as [string, Record<string, any>][];
  const a = scenarios[0]?.[1] ?? {}, b = scenarios.find(([k]) => k.startsWith('if_'))?.[1] ?? {};
  // The number under the name the server gives it (a disease-factor subtotal is not a risk score), else the raw score
  // The name alone in the column ("Disease-factor subtotal"); the server's whole definition on hover and in the note below
  const label = typeof c.score_label === 'string' && c.score_label ? c.score_label.split(':')[0]!.split(' (')[0]!.trim() : 'Raw score';
  const val = (x: Record<string, any>): number | null => (typeof x.disease_factor_subtotal === 'number' ? x.disease_factor_subtotal : typeof x.raw_score === 'number' ? x.raw_score : null);
  const change = typeof c.disease_factor_change === 'number' ? c.disease_factor_change : typeof c.raw_score_change === 'number' ? c.raw_score_change : null;
  return {
    eyebrow: 'Compliance view only', title: 'What a documented diagnosis would do to the HCCs', width: '42rem',
    sub: String(c.statement ?? ''),
    tags: ['Simulated', ...(a.model ? [`CMS-HCC ${a.model}`] : [])],
    body: [
      h('table', { class: 'tbl dense' },
        h('thead', null, h('tr', null, h('th', null, ''), h('th', null, 'Codes'), h('th', null, 'HCCs'), h('th', { class: 'r', title: String(c.score_label ?? '') }, label))),
        h('tbody', null,
          scenarios.map(([key, x]) => h('tr', null, h('td', null, words(key)), h('td', { class: 'mono' }, (x.codes ?? []).map((y: string) => codeText(y)).join(', ')),
            h('td', { class: 'mono' }, (x.hccs ?? []).join(', ')), h('td', { class: 'r' }, val(x) == null ? '–' : fmtNum(val(x)!, 'weight').replace(/0$/, '')))))),
      change != null ? h('p', null, h('b', null, `Change in the ${label.charAt(0).toLowerCase()}${label.slice(1)}: `), `${change < 0 ? '−' : '+'}${fmtNum(Math.abs(change), 'weight').replace(/0$/, '')}. `, String(a.note ?? c.normalization_note ?? '')) : null,
      h('p', null, String(b.coding_note ?? '')),
      h('p', null, String(c.prior_capture ?? '')),
      h('p', null, String(c.rules_2027 ?? '')),
      h('div', { class: 'eyebrow pad' }, 'Safeguards'),
      h('ul', { class: 'rules' }, (c.safeguards ?? []).map((s: string) => h('li', null, h('span', null, s)))),
      h('p', { class: 'faint small' }, String(c.model ?? ''), ' · ', String(c.source ?? '')),
    ],
  };
}

// All findings -------------------------------------------------------------------------------------------------------

export function findingsListPanel(e: EncounterDetail, open: (id: string) => void): PanelContent {
  const own = e.findings;
  return {
    eyebrow: `Findings · ${own.length}`, title: 'What differs, with receipts', width: '42rem',
    sub: 'Accuracy runs both ways: codes the notes support and the claim leaves out, and codes on the claim the evidence doesn\'t support, priced the same way.',
    tags: ['Simulated'],
    body: own.map((f) => findingRow(f, () => open(f.finding_id))),
  };
}

/** Scroll the side panel so its actions start at the top, where the previous section ends cleanly above them. */
export function revealActions(): void {
  const head = document.querySelector<HTMLElement>('.side .acts-head');
  const sc = head ? scroller(head) : null;
  if (!head || !sc) return;
  const r = head.getBoundingClientRect(), b = sc.getBoundingClientRect();
  sc.scrollTo({ top: sc.scrollTop + r.top - b.top - 4, behavior: 'smooth' });
}

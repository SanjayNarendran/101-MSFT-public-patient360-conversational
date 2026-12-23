// The agent's flight strips, beside the river (after the hospital command center's m6-agent). Each action the agent drafts
// or sends is a strip with its time, tier, the encounter it touches, a short title in plain clinical words, and a link
// that opens its checks (before it is sent) or its receipt (after): the full summary, the inputs, the checks, the rules
// by title and section, the model and its tokens, and what the target system answered. The receipt opens in a sheet at
// the foot of the column that always fits, with a Close control. Approval and Auto follow the top bar: in Auto, actions
// the rules let the agent take alone wait out a veto window that counts down; in Approval, every action waits for the
// person its rules name. Buttons say what they do. A state change from the event stream moves the strip once.

import { button, countUp, dotted, fmtDate, fmtNum, fmtTime, h, tag, wallMs, wallNow, weekday, type Child } from '../../kit';
import { ApiError, type Action, type ActionBoard, type ActionEventMessage, type ActionState, type ActionVerb, type Api } from '../../api';
import type { Mode } from '../../shell/topbar';

/** A scripted step of an action's future (SPEC 5.2: actions may carry lifecycle for the demo; c3 is rejected once). */
export interface LifeStep { ts: string; offset_s: number | null; state: ActionState; detail: Record<string, unknown> }
export interface StripAction extends Action {
  csn?: string; case_id?: string | null; hospital?: string; hospital_id?: string; payer_id?: string; model?: string; tokens?: number;
  drafted_ts?: string; submitted_ts?: string | null; veto_seconds?: number; veto_until?: string | null; held?: boolean; expected_sequence?: ActionState[];
  retry_with?: string; leak?: string; setting?: string; module?: string; dollars?: number | null; lifecycle?: LifeStep[];
  waiting_on?: string | null; next_step?: string | null; title?: string; approver_role?: string;
}
/** A rule as the registry (GET /api/rules) names it: its plain title and its citation. */
export interface RuleRef { title: string; citation: string }

type Group = 'decide' | 'veto' | 'mine' | 'flight' | 'done';
/** The most strips a group draws. */
const CAP: Record<Group, number> = { veto: 4, mine: 6, flight: 12, decide: 40, done: 10 };

const KIND: Record<string, { label: string; one: string; many?: string; short: string }> = {
  coding_change: { label: 'Coding', one: 'coding change', many: 'coding changes', short: 'change' },
  cdi_query: { label: 'Query', one: 'query', short: 'query' },
  claim_hold: { label: 'Claim hold', one: 'hold', short: 'hold' },
  replacement_claim: { label: 'Replacement claim', one: 'replacement claim', short: 'claim' },
  void_claim: { label: 'Void', one: 'void', short: 'void' },
  appeal: { label: 'Appeal', one: 'appeal', short: 'appeal' },
  charge_correction: { label: 'Charge', one: 'charge correction', short: 'correction' },
  quality_fix: { label: 'Quality data', one: 'correction', short: 'correction' },
  birth_certificate_correction: { label: 'Birth certificate', one: 'worksheet change', short: 'change' },
  problem_list_add: { label: 'Problem list', one: 'problem list entry', short: 'entry' },
};
const STATE_TEXT: Record<ActionState, string> = {
  drafted: 'Waits for approval', approved: 'Approved', submitted: 'Sent', acknowledged: 'Acknowledged', rejected: 'Rejected',
  retrying: 'Retrying', done: 'Done', withdrawn: 'Withdrawn', reversed: 'Reversed',
};
const STATE_CLASS: Record<ActionState, string> = {
  drafted: 'idle', approved: 'info', submitted: 'info', acknowledged: 'ok', rejected: 'fail', retrying: 'info', done: 'ok',
  withdrawn: 'idle', reversed: 'idle',
};
/** What an action waits on once it has left the agent's hands (the server's waiting_on), in a few words; the
 * server's next_step says it in full. */
const WAIT_TEXT: Record<string, string> = {
  signature: 'Answered · awaits signature', answer: 'Waits for the answer', release: 'Held until its work is done',
  payer: 'Waits for a payer number', review: 'Held for status review', dependency: 'Waits for another action',
  condition: 'Kept ready',
};
const TIER: Record<string, string> = { auto: 'Tier 1', approve: 'Tier 2', escalate: 'Tier 3' };
const TIER_TITLE: Record<string, string> = {
  auto: 'Tier 1: the agent may act alone in Auto, after a veto window', approve: 'Tier 2: a person approves it',
  escalate: 'Tier 3: it goes to a physician advisor or a manager',
};
/** States after which something went to the target system: the link says Receipt from then on, Checks before. */
const SENT: ActionState[] = ['submitted', 'retrying', 'acknowledged', 'done', 'rejected', 'reversed'];
/** What the target systems answer, played locally when there is no app server (fixture mode). */
const FOLLOW: Partial<Record<ActionState, { next: ActionState; ms: number }[]>> = {
  approved: [{ next: 'submitted', ms: 900 }, { next: 'acknowledged', ms: 2300 }, { next: 'done', ms: 3600 }],
  retrying: [{ next: 'submitted', ms: 900 }, { next: 'acknowledged', ms: 2400 }, { next: 'done', ms: 3700 }],
  submitted: [{ next: 'acknowledged', ms: 1300 }, { next: 'done', ms: 2600 }],
};

/** An appeal drafted before any denial: the packet is kept ready and goes only if the plan denies. */
const keptReady = (a: StripAction) => a.kind === 'appeal' && !!(a.payload as Payload | undefined)?.kept_ready;

/** "Approve 3 coding changes", "Send the query", "Keep the packet ready", "Retry with the original claim number". */
export function verbLabel(a: StripAction, verb: ActionVerb, inVeto = false): string {
  const k = KIND[a.kind] ?? { label: a.kind, one: 'action', short: 'action' };
  const n = Array.isArray(a.payload?.add) ? (a.payload.add as unknown[]).length + (Array.isArray(a.payload?.remove) ? (a.payload.remove as unknown[]).length : 0) : 1;
  const noun = n > 1 && k.many ? `${n} ${k.many}` : `the ${k.one}`;
  switch (verb) {
    case 'approve':
      if (a.kind === 'cdi_query') return 'Send the query';
      if (a.kind === 'replacement_claim') return 'Send the replacement claim';
      if (keptReady(a)) return 'Keep the packet ready';
      if (a.kind === 'appeal') return 'Send the appeal';
      return `Approve ${noun}`;
    case 'withdraw':
      if (inVeto) return 'Stop';
      return keptReady(a) ? 'Drop the packet' : `Withdraw ${n > 1 && k.many ? 'them' : `the ${k.short}`}`;
    case 'retry': return /original claim/i.test(a.retry_with ?? String(a.receipt?.response && (a.receipt.response as Record<string, unknown>).message)) ? 'Retry with the original claim number' : `Retry the ${k.one}`;
    case 'reverse': return `Reverse the ${k.one}`;
    case 'submit': return `Send the ${k.one}`;
  }
}

/** "Revenue integrity analyst approves"; tier 1 drafts in Approval wait for a person, whoever the policy names. */
function approverText(a: StripAction): string {
  const role = String(a.approver_role ?? (a.receipt as Record<string, unknown> | undefined)?.approver_role ?? '').trim();
  if (!role || /^agent$/i.test(role)) return 'A person approves';
  return `${role} ${a.tier === 'escalate' ? 'decides' : 'approves'}`;
}

/** A strip's time: "3:58 PM" today, "Mon 3:58 PM" on an earlier day. */
function stripTime(ts: string): { day: string | null; hm: string; ap: string } {
  const d = new Date(wallMs(ts));
  const now = wallNow();
  const today = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  const [hm = '', ap = ''] = fmtTime(d).split(' ');
  return { day: today ? null : weekday(d), hm, ap };
}

/** "ICD-10-CM Official Guidelines FY2027, I.A.19" from "ICD-10-CM Official Guidelines for Coding and Reporting FY2027,
 * Section I.A.19 (p.12), …"; a citation without sections keeps its first two parts. */
export function shortCitation(c: string): string {
  const text = c.replace(/\s*https?:\/\/\S+/g, '').replace(/\.\s*$/, '').trim();
  const sec = /^(.*?),\s*Sections?\s+([A-Z0-9][\w.]*)/.exec(text);
  const doc = (sec ? sec[1]! : text.split(',').slice(0, 2).join(',')).replace(/\s+for Coding and Reporting\s+/i, ' ').trim();
  return sec ? `${doc}, ${sec[2]!.replace(/\.$/, '')}` : doc;
}

export interface StripsOptions {
  api: Api;
  mode: Mode;
  /** Play the target systems' answers here when there is no server to send them. */
  simulate: () => boolean;
  emit(msg: ActionEventMessage): void;
  /** A strip pointed at: the scene lights its encounter's leak, setting and hospital on the river. */
  focus?(a: StripAction | null): void;
  /** The board's counts changed after an action arrived from the server (the rail's sentence follows). */
  changed?(): void;
  /** Payer names by id, for an appeal kept ready ("sends only if Carolina Complete Health denies"). */
  payer?(id: string): string | undefined;
  /** The registry's rule titles and citations by rule_id (GET /api/rules). */
  rule?(id: string): RuleRef | undefined;
}

export class Strips {
  readonly el: HTMLElement;
  private body: HTMLElement;
  private meta: HTMLElement;
  private cue: HTMLElement;
  private sheet: HTMLElement;
  private actions: StripAction[] = [];
  private els = new Map<string, HTMLElement>();
  private vetoEnd = new Map<string, number>();
  private timers: number[] = [];
  private tick = 0;
  /** The veto bars, drained each frame (a CSS transition on them would keep the column moving at every tick). */
  private bars: { el: HTMLElement; end: number; total: number }[] = [];
  private barRaf = 0;
  private mode: Mode;
  private o: StripsOptions;
  private counts = new Map<Group, HTMLElement>();
  /** The strip whose checks or receipt the sheet shows. */
  private openId: string | null = null;
  /** Actions played here because the server has no route for them yet. */
  private local = new Set<string>();
  /** Actions sent while this screen watched (by a person or, in Auto, by the agent when a veto window closed): they stay
   * near the top until the target's last answer, and a moment after. */
  private landing = new Set<string>();
  private landTimers = new Map<string, number>();
  private arriving = new Set<string>();
  /** The whole board's total and counts by state, from the server's summary and kept current by events; autoDrafted
   * counts the tier 1 drafts (the ones in veto windows in Auto), which the summary doesn't separate. */
  private board: { total: number; byState: Partial<Record<ActionState, number>>; autoDrafted?: number } | null = null;
  /** Strips a person just pressed: the column keeps each in sight once it moves. */
  private watched = new Set<string>();
  /** Strips of one hospital only (the hospital spine's pick), with that hospital's board counts when the server has them. */
  private only: { hospital: string; board: { total: number; byState: Partial<Record<ActionState, number>> } | null } | null = null;
  private offs: (() => void)[] = [];

  constructor(o: StripsOptions) {
    this.o = o;
    this.mode = o.mode;
    this.meta = h('div', { class: 'meta' });
    this.body = h('div', { class: 'sc-strips-body' });
    this.cue = h('div', { class: 'sc-more', 'aria-hidden': 'true' });
    this.sheet = h('div', { class: 'sc-rx-sheet', role: 'dialog', 'aria-label': 'Receipt', hidden: true });
    this.el = h('section', { class: 'sc-strips', 'aria-label': "The agent's actions" },
      h('header', { class: 'sc-strips-head' },
        h('h2', null, 'The agent', tag('sim')),
        this.meta),
      this.body, this.cue, this.sheet);
    this.tick = window.setInterval(() => this.countdown(), 250);
    this.body.addEventListener('scroll', () => this.updateCue(), { passive: true });
    const ro = new ResizeObserver(() => this.fit());
    ro.observe(this.el);
    this.offs.push(() => ro.disconnect());
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape' && this.openId) { e.stopPropagation(); this.toggleReceipt(this.openId, false); } };
    window.addEventListener('keydown', esc, true);
    this.offs.push(() => window.removeEventListener('keydown', esc, true));
  }

  /** The whole board as this screen's rows; the server's counts replace the rows' when the rows are a page of it. */
  set(actions: StripAction[], board?: ActionBoard | null): void {
    this.actions = actions.map((a) => ({ ...a, events: [...(a.events ?? [])] }));
    this.board = board ? { total: board.total, byState: { ...board.summary.by_state } } : null;
    this.local.clear();
    this.landing.clear();
    this.vetoEnd.clear();
    this.timers.forEach((t) => clearTimeout(t));
    this.timers = [];
    this.landTimers.forEach((t) => clearTimeout(t));
    this.landTimers.clear();
    this.render(false);
  }

  get list(): StripAction[] { return this.actions; }
  get filter(): string | null { return this.only?.hospital ?? null; }
  /** How many tier 1 drafts the whole board has (GET /api/actions?state=drafted&tier=auto, its total). */
  setAutoDrafted(n: number): void {
    if (!this.board) return;
    this.board.autoDrafted = n;
    this.render(false);
  }
  /** The whole board: its total and counts by state (the server's when it sent them, else the rows'). */
  boardCounts(): { total: number; byState: Partial<Record<ActionState, number>> } {
    if (this.board) return this.board;
    const byState: Partial<Record<ActionState, number>> = {};
    for (const a of this.actions) byState[a.state] = (byState[a.state] ?? 0) + 1;
    return { total: this.actions.length, byState };
  }
  find(id: string): StripAction | undefined { return this.actions.find((a) => a.action_id === id); }
  stripEl(id: string): HTMLElement | undefined { return this.els.get(id); }

  setMode(m: Mode): void {
    if (m === this.mode) return;
    this.mode = m;
    this.vetoEnd.clear();
    this.render(true);
  }

  /** Show one hospital's strips (null shows every hospital's). board: that hospital's counts from the server, if any. */
  setFilter(hospital: string | null, board?: ActionBoard | null): void {
    this.only = hospital ? { hospital, board: board ? { total: board.total, byState: { ...board.summary.by_state } } : null } : null;
    if (hospital && board) {
      // The hospital's page may hold strips the system's first page doesn't: they join the rows.
      for (const a of board.items as StripAction[]) if (!this.find(a.action_id)) this.actions.push({ ...a, events: [...(a.events ?? [])] });
    }
    this.body.scrollTop = 0;
    this.render(false);
  }

  /** A state change from the event stream (or played here). The strip moves once to its new place. */
  apply(msg: ActionEventMessage): void {
    const a = this.find(msg.action_id);
    if (!a) { void this.arrive(msg); return; }
    // The server opened or cleared a veto window without a change of state.
    if ('veto_until' in msg && (msg.veto_until ?? null) !== (a.veto_until ?? null)) {
      a.veto_until = msg.veto_until ?? null;
      this.vetoEnd.delete(a.action_id);
      if (a.state === msg.state) { this.render(false); return; }
    }
    if (a.state === msg.state) return;
    if (this.board) {
      const s = this.board.byState;
      s[a.state] = Math.max(0, (s[a.state] ?? 0) - 1);
      s[msg.state] = (s[msg.state] ?? 0) + 1;
      if (a.tier === 'auto' && this.board.autoDrafted != null && (a.state === 'drafted') !== (msg.state === 'drafted')) {
        this.board.autoDrafted = Math.max(0, this.board.autoDrafted + (msg.state === 'drafted' ? 1 : -1));
      }
    }
    const ob = this.only?.board;
    if (ob && a.hospital_id === this.only!.hospital) {
      ob.byState[a.state] = Math.max(0, (ob.byState[a.state] ?? 0) - 1);
      ob.byState[msg.state] = (ob.byState[msg.state] ?? 0) + 1;
    }
    a.state = msg.state;
    a.events.push({ ts: msg.ts, state: msg.state, detail: msg.detail ?? {} });
    if (SENT.includes(msg.state) && !a.submitted_ts) a.submitted_ts = msg.ts;
    if (msg.state === 'approved' || msg.state === 'submitted' || msg.state === 'retrying') this.landing.add(a.action_id);
    if (msg.detail && typeof msg.detail === 'object' && 'response' in msg.detail) a.receipt = { ...a.receipt, response: msg.detail.response };
    this.render(true, msg.action_id);
    if (this.openId === a.action_id) this.fillSheet(a);
    const el = this.els.get(msg.action_id);
    const st = el?.querySelector<HTMLElement>('.st');
    if (el && st) {
      // The new state lights once inside its strip, after the strip has glided to its new place.
      const pulse = () => { st.classList.remove('pulse'); void st.offsetWidth; st.classList.add('pulse'); };
      // After a person's press, the column brings the strip into sight once (the agent's own moves never scroll it).
      const reveal = this.watched.delete(a.action_id);
      const after = () => {
        const r = el.getBoundingClientRect(), b = this.visibleBox();
        if (reveal && el.isConnected && (r.top < b.top + 24 || r.bottom > b.bottom - 8)) {
          // The strip shows whole, or from its top when it is taller than the column.
          const delta = r.top < b.top + 24 ? r.top - b.top - 36 : Math.min(r.bottom - b.bottom + 12, r.top - b.top - 36);
          this.body.scrollBy({ top: delta, behavior: 'smooth' });
          this.timers.push(window.setTimeout(pulse, 450));
        } else pulse();
      };
      if (el.style.transform) this.timers.push(window.setTimeout(after, 640)); else after();
    }
    if (this.landing.has(a.action_id)) {
      if (this.landed(a)) this.land(a.action_id, 1600);
      else if (a.state === 'acknowledged') this.land(a.action_id, 8000);
    }
    const chained = !!(msg.detail && (msg.detail as Record<string, unknown>).chain);
    if ((this.o.simulate() || this.local.has(a.action_id)) && !chained) this.follow(a, msg.state);
  }

  /** An action this screen hasn't seen: the agent just drafted it (`new: true`), or it moved while the list was loading.
   * It comes from the event when the event carries it, else from the server; it enters at the top of its group. */
  private async arrive(msg: ActionEventMessage): Promise<void> {
    if (this.arriving.has(msg.action_id)) return;
    this.arriving.add(msg.action_id);
    try {
      const a = msg.action ?? (this.o.simulate() ? null : await this.o.api.action(msg.action_id));
      if (!a || this.find(a.action_id)) return;
      this.actions.unshift({ ...(a as StripAction), events: [...(a.events ?? [])] });
      if (this.board) {
        // A new draft adds to the board. An action from beyond the first page was counted already: it moves from the
        // state it had before this event (the last different one in its history) to the one it has now.
        const s = this.board.byState;
        const hist = (a.events ?? []).map((e) => e.state);
        let i = hist.length - 1;
        while (i >= 0 && hist[i] === a.state) i--;
        const prev = i >= 0 ? hist[i] : null;
        if (msg.new) {
          this.board.total += 1;
          s[a.state] = (s[a.state] ?? 0) + 1;
          if (a.tier === 'auto' && a.state === 'drafted' && this.board.autoDrafted != null) this.board.autoDrafted += 1;
        } else if (prev) {
          s[prev] = Math.max(0, (s[prev] ?? 0) - 1);
          s[a.state] = (s[a.state] ?? 0) + 1;
        }
      }
      this.render(true);
      this.els.get(a.action_id)?.classList.add('arrive');
      this.o.changed?.();
    } catch {
      // The server has no route for it yet.
    } finally {
      this.arriving.delete(msg.action_id);
    }
  }

  /** Press a strip's button: the API in live mode, played locally when the route isn't built or there is no server. */
  async act(id: string, verb: ActionVerb): Promise<void> {
    const a = this.find(id);
    if (!a) return;
    if (verb !== 'withdraw') {
      this.landing.add(id);
      this.watched.add(id);
      clearTimeout(this.landTimers.get(id));
    }
    if (!this.o.simulate()) {
      try {
        const res = await this.o.api.act(id, verb);
        // The server's answer carries the whole action: take its veto window and receipt before the strip moves.
        if (res?.action) {
          const { state: _state, events: _events, ...rest } = res.action;
          Object.assign(a, rest);
          this.vetoEnd.delete(id);
        }
        if (res?.state) this.apply({ action_id: id, state: res.state, ts: res.ts ?? localTs(), detail: res.detail ?? {} });
        return;
      } catch (err) {
        const e = err as ApiError;
        if (!(e.offline || [404, 405, 501, 503].includes(e.status))) { console.warn(e.message); return; }
      }
    } else if (this.o.api.state.mode === 'fixture') {
      // No server: the client plays the next state and streams it back.
      await this.o.api.act(id, verb);
      return;
    }
    const next: Record<ActionVerb, ActionState> = { approve: 'approved', withdraw: 'withdrawn', submit: 'submitted', retry: 'retrying', reverse: 'reversed' };
    this.local.add(id);
    this.apply({ action_id: id, state: next[verb], ts: localTs(), detail: { by: 'you', simulated: true } });
  }

  /** Open (or close) a strip's checks or receipt in the sheet at the foot of the column. */
  toggleReceipt(id: string, show?: boolean): void {
    const on = show ?? this.openId !== id;
    const prev = this.openId;
    this.openId = on ? id : null;
    if (prev) this.els.get(prev)?.classList.remove('rx-open');
    const a = on ? this.find(id) : undefined;
    if (!a) {
      this.sheet.hidden = true;
      this.el.classList.remove('rx-on');
      this.fit();
      return;
    }
    this.fillSheet(a);
    this.sheet.hidden = false;
    this.el.classList.add('rx-on');
    const el = this.els.get(id);
    el?.classList.add('rx-open');
    // The strip stays in sight above the sheet.
    requestAnimationFrame(() => {
      this.fit();
      if (el) this.keepInView(el);
    });
  }

  /** Back to the top of the column, where the veto windows and the just-sent strips are. */
  scrollToTop(): void {
    this.body.scrollTo({ top: 0, behavior: 'smooth' });
  }

  destroy(): void {
    clearInterval(this.tick);
    cancelAnimationFrame(this.barRaf);
    this.bars = [];
    this.timers.forEach((t) => clearTimeout(t));
    this.landTimers.forEach((t) => clearTimeout(t));
    this.offs.forEach((f) => f());
    this.el.remove();
  }

  // Internals ---------------------------------------------------------------------------------------------------------------

  /** The part of the column the list shows: the body, above the sheet when the sheet is open. */
  private visibleBox(): { top: number; bottom: number } {
    const b = this.body.getBoundingClientRect();
    // From layout, not the sheet's box: its entrance slides it up from below.
    const bottom = this.sheet.hidden ? b.bottom : Math.min(b.bottom, this.el.getBoundingClientRect().top + this.el.clientTop + this.sheet.offsetTop);
    return { top: b.top, bottom };
  }

  /** Scroll the column so a strip shows whole above the sheet, led by its group's header when both fit, so the list never
   * starts on a stray row of the group above. */
  private keepInView(el: HTMLElement): void {
    const r = el.getBoundingClientRect(), b = this.visibleBox();
    if (r.top >= b.top + 4 && r.bottom <= b.bottom - 4) return;
    let head = el.previousElementSibling as HTMLElement | null;
    while (head && !head.classList.contains('sc-gh')) head = head.previousElementSibling as HTMLElement | null;
    const lead = head && el.offsetTop + el.offsetHeight - head.offsetTop <= b.bottom - b.top - 8 ? head : el;
    this.body.scrollTo({ top: Math.max(0, lead.offsetTop - 4), behavior: 'smooth' });
  }

  /** At rest the list ends on a strip's edge, and a line at the foot says how many strips are further down. */
  private fit(): void {
    const body = this.body;
    body.style.flex = '';
    body.style.height = '';
    const full = body.clientHeight;
    if (!full) return;
    const cueH = this.cue.offsetHeight || 26;
    if (body.scrollHeight > full + 2 && this.sheet.hidden) {
      const room = full - cueH;
      let end = 0;
      for (const el of body.children as HTMLCollectionOf<HTMLElement>) {
        const bottom = el.offsetTop + el.offsetHeight - body.scrollTop;
        if (bottom <= room) end = Math.max(end, bottom); else if (el.offsetTop - body.scrollTop > room) break;
      }
      if (end > 0) body.style.flex = `0 0 ${Math.round(end + 6)}px`;
    }
    this.updateCue();
  }

  private updateCue(): void {
    const body = this.body;
    const bottom = body.scrollTop + body.clientHeight;
    let n = 0;
    for (const el of body.querySelectorAll<HTMLElement>('.sc-fs')) if (el.offsetTop + el.offsetHeight / 2 > bottom) n++;
    this.cue.textContent = n ? `${fmtNum(n)} more strip${n === 1 ? '' : 's'} below ↓` : '';
    this.cue.classList.toggle('on', n > 0 && this.sheet.hidden === true);
  }

  private group(a: StripAction): Group {
    if (this.landing.has(a.action_id) && a.state !== 'drafted' && a.state !== 'rejected') return 'mine';
    if (a.state === 'drafted') return a.tier === 'auto' && this.mode === 'auto' ? 'veto' : 'decide';
    if (a.state === 'rejected') return 'decide';
    if (a.state === 'approved' || a.state === 'submitted' || a.state === 'retrying') return 'flight';
    return 'done';
  }

  /** The target's last answer: nothing more will come for this action until someone acts again. */
  private landed(a: StripAction): boolean {
    if (a.state === 'done' || a.state === 'withdrawn' || a.state === 'reversed' || a.state === 'rejected') return true;
    if (a.state !== 'acknowledged') return false;
    const life = a.lifecycle;
    if (life) return !life.slice(a.events.length).some((s) => s.state === 'done');
    return !!a.expected_sequence && !a.expected_sequence.includes('done');
  }

  /** After ms, the strip leaves the flight group for where its state puts it. */
  private land(id: string, ms: number): void {
    clearTimeout(this.landTimers.get(id));
    this.landTimers.set(id, window.setTimeout(() => {
      this.landTimers.delete(id);
      if (this.landing.delete(id)) this.render(true, id);
    }, ms));
  }

  /** Play the steps a person's press sets off: the action's own lifecycle when it has one, else the usual answers. */
  private follow(a: StripAction, state: ActionState): void {
    const life = a.lifecycle;
    const at = life ? a.events.length - 1 : -1;
    if (life && life[at]?.state === state) {
      let t = 0;
      for (let i = at + 1; i < life.length; i++) {
        const st = life[i]!, prev = life[i - 1]!;
        t += Math.min(1600, Math.max(700, ((st.offset_s ?? (prev.offset_s ?? 0) + 90) - (prev.offset_s ?? 0)) * 8));
        this.timers.push(window.setTimeout(() => {
          if (a.state === 'withdrawn' || a.state === 'reversed') return;
          const d = st.detail ?? {};
          const response = st.state === 'acknowledged' || st.state === 'rejected' || st.state === 'done'
            ? { system: a.target_system, status: st.state, code: String(d.stc ?? d.transaction ?? ''), message: String(d.reason ?? d.note ?? ''), ts: localTs() }
            : undefined;
          this.o.emit({ action_id: a.action_id, state: st.state, ts: localTs(), detail: { ...d, simulated: true, chain: true, ...(response ? { response } : {}) } });
        }, t));
      }
      return;
    }
    const seq = FOLLOW[state];
    if (!seq) return;
    const want = a.expected_sequence;
    for (const step of seq) {
      if (step.next === 'done' && want && !want.includes('done')) continue;
      if (step.next === 'acknowledged' && want && !want.includes('acknowledged')) continue;
      this.timers.push(window.setTimeout(() => {
        if (a.state === 'withdrawn' || a.state === 'reversed') return;
        const response = step.next === 'acknowledged' ? { system: a.target_system, status: 'acknowledged', code: a.target_system.startsWith('clearinghouse') ? '277CA A2' : '200', message: 'Received and applied (Simulated).', ts: localTs() } : undefined;
        this.o.emit({ action_id: a.action_id, state: step.next, ts: localTs(), detail: { simulated: true, chain: true, ...(response ? { response } : {}) } });
      }, step.ms));
    }
  }

  /** Strips that show a veto window: drafts in the veto group, and approved actions the server holds for theirs (Auto). */
  private vetoShown(a: StripAction, group: Group): boolean {
    return group === 'veto' || (a.state === 'approved' && !!a.veto_until);
  }

  /** The counts the headers use: one hospital's board when the spine picked one, else the whole board. */
  private counted(): { total: number; byState: Partial<Record<ActionState, number>>; autoDrafted?: number } | null {
    if (!this.only) return this.board;
    return this.only.board;
  }

  /** A group's size on the board. When the rows are a page of a bigger board, it comes from the counts by state (the veto
   * windows, which those counts don't separate from the other drafts, from the rows). */
  private groupCount(id: Group, listed: number, vetoListed: number, mine: StripAction[], rows: number): number {
    const board = this.counted();
    if (id === 'mine' || !board || board.total <= rows) return listed;
    const s = board.byState;
    // In Auto the veto windows hold every tier 1 draft on the board, when the server has said how many there are.
    const veto = this.mode === 'auto' && !this.only && board.autoDrafted != null ? Math.max(vetoListed, board.autoDrafted) : vetoListed;
    if (id === 'veto') return veto;
    // States counted on the board, less the strips "Just sent" shows in those states.
    const c = (...k: ActionState[]) => k.reduce((t, x) => t + (s[x] ?? 0), 0) - mine.filter((a) => k.includes(a.state)).length;
    const n = id === 'decide' ? c('drafted', 'rejected') - veto
      : id === 'flight' ? c('approved', 'submitted', 'retrying')
        : c('done', 'acknowledged', 'withdrawn', 'reversed');
    return Math.max(listed, n);
  }

  private countdown(): void {
    // veto_until is the server's wall-clock time, so now is the system zone's wall clock too.
    const now = wallNow().getTime();
    const bars: { el: HTMLElement; end: number; total: number }[] = [];
    for (const a of this.actions) {
      if (!this.vetoShown(a, this.group(a))) continue;
      // Played here (no server for it, or a demo), this screen runs the window. Live, it is the server's window, once the
      // server has opened one; the server sends the action when it closes.
      const played = this.o.simulate() || this.local.has(a.action_id);
      let end = this.vetoEnd.get(a.action_id);
      if (end == null) {
        const until = a.veto_until ? wallMs(a.veto_until) : NaN;
        if (Number.isFinite(until) && (until > now || !played)) end = until;
        else if (played) end = now + (a.veto_seconds ?? 20) * 1000 + this.vetoEnd.size * 6000;
        else continue;
        this.vetoEnd.set(a.action_id, end);
      }
      const left = Math.max(0, end - now);
      const el = this.els.get(a.action_id);
      const sec = el?.querySelector<HTMLElement>('.veto b');
      const bar = el?.querySelector<HTMLElement>('.veto i');
      const total = (a.veto_seconds ?? 20) * 1000;
      if (sec) sec.textContent = left > 0 ? `sends in ${Math.ceil(left / 1000)} s` : 'sending';
      if (bar) bars.push({ el: bar, end, total });
      if (left <= 0 && played && a.state === 'drafted' && !el?.dataset.fired) {
        if (el) el.dataset.fired = '1';
        this.local.add(a.action_id);
        this.o.emit({ action_id: a.action_id, state: 'submitted', ts: localTs(), detail: { by: 'agent', veto: 'expired', simulated: true } });
      }
    }
    this.bars = bars;
    if (bars.length && !this.barRaf) this.barRaf = requestAnimationFrame(() => this.paintBars());
  }

  /** Each veto bar drains with the clock, frame by frame, while any is on screen. */
  private paintBars(): void {
    this.barRaf = 0;
    const now = wallNow().getTime();
    for (const b of this.bars) b.el.style.transform = `scaleX(${Math.min(1, Math.max(0, b.end - now) / b.total).toFixed(4)})`;
    if (this.bars.length && this.el.isConnected) this.barRaf = requestAnimationFrame(() => this.paintBars());
  }

  private render(animate: boolean, moved?: string): void {
    const before = new Map<string, DOMRect>();
    if (animate) for (const [id, el] of this.els) before.set(id, el.getBoundingClientRect());
    this.els.clear();
    const veto = { id: 'veto' as Group, title: 'Veto window', note: 'sent as each window closes', list: [] as StripAction[] };
    const groups: { id: Group; title: string; note: string; list: StripAction[] }[] = [
      // In Auto the veto windows come first: they are the ones running out. Then what this screen just sent, so a strip
      // a person approves stays in view while the target system answers; then the board in the server's order.
      ...(this.mode === 'auto' ? [veto] : []),
      { id: 'mine', title: 'Just sent', note: 'until the target answers', list: [] },
      { id: 'decide', title: 'Needs a decision', note: this.mode === 'auto' ? 'tier 2 and 3' : 'every tier in Approval', list: [] },
      { id: 'flight', title: 'In flight', note: 'approved or sent, not answered yet', list: [] },
      { id: 'done', title: 'Done by the agent', note: 'reverse while the target allows', list: [] },
    ];
    const rows = this.only ? this.actions.filter((a) => a.hospital_id === this.only!.hospital) : this.actions;
    for (const a of rows) groups.find((g) => g.id === this.group(a))?.list.push(a);
    const decide = groups.find((g) => g.id === 'decide')!;
    const held = decide.list.filter((a) => a.held || a.waiting_on === 'dependency');
    decide.list = decide.list.filter((a) => !held.includes(a));
    const vetoListed = groups.find((g) => g.id === 'veto')?.list.length ?? 0;
    const mine = groups.find((g) => g.id === 'mine')!.list;
    const scroll = this.body.scrollTop;
    this.body.replaceChildren();
    const old = new Map(this.counts);
    this.counts.clear();
    for (const g of groups) {
      // The header counts the group on the whole board; the rows are the server's first page of it.
      const total = this.groupCount(g.id, g.list.length + (g.id === 'decide' ? held.length : 0), vetoListed, mine, rows.length);
      if (!total && g.id !== 'decide') continue;
      const n = h('span', { class: 'n', 'data-v': String(total) }, fmtNum(total));
      this.counts.set(g.id, n);
      this.body.append(h('div', { class: 'sc-gh' }, h('span', { class: 'eyebrow' }, g.title), n, h('span', { class: 'note' }, g.note)));
      if (!total) this.body.append(h('p', { class: 'sc-empty' }, 'Nothing waits for a decision.'));
      // A long board keeps each group to what a person can scan; the count says how many there are.
      const shown = g.list.slice(0, CAP[g.id]);
      for (const a of shown) this.body.append(this.strip(a, g.id));
      const more = total - shown.length - (g.id === 'decide' ? held.length : 0);
      if (more > 0) this.body.append(h('p', { class: 'sc-held' }, `and ${fmtNum(more)} more`));
      if (g.id === 'decide' && held.length) {
        this.body.append(h('p', { class: 'sc-held' }, `${held.length} more held until something happens: `,
          held.map((a, i) => [i ? '; ' : '', h('span', { title: a.summary }, `${KIND[a.kind]?.label ?? a.kind} for ${a.csn ?? ''}`)])));
      }
      const prev = old.get(g.id);
      if (animate && prev && prev.dataset.v !== String(total)) void countUp(n, total, { from: Number(prev.dataset.v), ms: 500 });
    }
    this.body.scrollTop = scroll;
    // The veto windows show their time at once, not a placeholder until the next tick.
    this.countdown();
    const tokens = this.actions.reduce((s, a) => s + (a.tokens ?? 0), 0);
    const model = this.actions.find((a) => a.model)?.model;
    this.meta.textContent = tokens || model
      ? `${model ?? 'Model'} · ${fmtNum(tokens)} tokens on today's drafts · answers from the cache are marked`
      : 'Drafted by rules today; no model calls';
    const openEl = this.openId ? this.els.get(this.openId) : undefined;
    openEl?.classList.add('rx-open');
    this.fit();
    // The strip whose receipt is open stays in sight above the sheet while others move around it.
    if (openEl) requestAnimationFrame(() => { if (openEl.isConnected) this.keepInView(openEl); });
    if (!animate) return;
    // Each strip glides from where it was to where it is now. A strip that wasn't in view before and won't be after
    // doesn't move at all (gliding across the column from far outside it is noise), and neither do strips when the
    // column is rebuilt at a scroll position that moves everything: only the ones that changed place glide.
    const body = this.body.getBoundingClientRect();
    const seen = (top: number, bottom: number) => bottom > body.top && top < body.bottom;
    for (const [id, el] of this.els) {
      const b = before.get(id);
      if (!b) continue;
      const r = el.getBoundingClientRect();
      const dy = b.top - r.top;
      if (Math.abs(dy) < 1) continue;
      if (!seen(b.top, b.bottom) && !seen(r.top, r.bottom)) continue;
      // From outside the column, a strip enters from its nearest edge instead of crossing the whole column.
      const from = seen(b.top, b.bottom) ? dy : Math.sign(dy) * Math.min(Math.abs(dy), 48);
      el.style.transition = 'none';
      el.style.transform = `translateY(${from}px)`;
      requestAnimationFrame(() => {
        el.style.transition = '';
        el.style.transform = '';
      });
    }
    if (moved) this.els.get(moved)?.classList.add('just');
  }

  private strip(a: StripAction, group: Group): HTMLElement {
    const k = KIND[a.kind] ?? { label: a.kind, one: 'action', short: 'action' };
    const t = a.events?.[a.events.length - 1]?.ts ?? a.drafted_ts ?? '';
    const tm = t ? stripTime(t) : null;
    const actions: HTMLElement[] = [];
    const go = (verb: ActionVerb, kind: 'primary' | 'outline' | 'ghost' | 'hot' = 'outline') => {
      const b = button(verbLabel(a, verb, group === 'veto' || (verb === 'withdraw' && a.state === 'approved' && !!a.veto_until)), { kind, onClick: (e) => { e.stopPropagation(); void this.act(a.action_id, verb); } });
      b.dataset.verb = verb;
      actions.push(b);
    };
    if (a.state === 'drafted' && group === 'decide' && a.tier !== 'escalate') { go('approve', 'primary'); go('withdraw', 'ghost'); }
    if (a.state === 'drafted' && group === 'decide' && a.tier === 'escalate') { go('approve', 'outline'); go('withdraw', 'ghost'); }
    if (a.state === 'drafted' && group === 'veto') go('withdraw', 'hot');
    if (a.state === 'approved') go('withdraw', 'ghost');
    if (a.state === 'rejected') go('retry', 'primary');
    if (a.state === 'acknowledged' || a.state === 'done') go('reverse', 'outline');
    const sent = SENT.includes(a.state) || !!a.submitted_ts;
    const rx = button(sent ? 'Receipt' : 'Checks', { kind: 'ghost', onClick: (e) => { e.stopPropagation(); this.toggleReceipt(a.action_id); } });
    rx.classList.add('rx-btn');
    rx.dataset.verb = 'receipt';
    const waits = a.state !== 'drafted' || a.waiting_on === 'dependency' ? WAIT_TEXT[a.waiting_on ?? ''] : undefined;
    // A draft in its veto window says nothing here: its countdown does.
    const stateText = a.state === 'drafted' && group === 'veto' ? ''
      : waits ?? (a.state === 'drafted' ? (keptReady(a) ? 'Kept ready' : approverText(a)) : STATE_TEXT[a.state]);
    const payer = keptReady(a) && a.state === 'drafted' ? this.o.payer?.(a.payer_id ?? '') ?? 'the plan' : null;
    const fx = facts(a);
    const el = h('article', {
      class: `sc-fs s-${waits ? 'warn' : STATE_CLASS[a.state]} g-${group}${this.openId === a.action_id ? ' rx-open' : ''}`, 'data-action': a.action_id,
      'data-state': a.state, 'data-csn': a.csn ?? '', 'data-waiting': a.waiting_on ?? '', 'data-hospital': a.hospital_id ?? '',
    },
      h('div', { class: 'l' },
        h('span', { class: 'tm' }, tm?.day ? h('span', { class: 'dy' }, tm.day) : null, h('span', { class: 'hm' }, tm?.hm ?? '', tm?.ap ? h('small', null, tm.ap) : null)),
        h('span', { class: 'tier', title: TIER_TITLE[a.tier] ?? '' }, TIER[a.tier] ?? a.tier), rx),
      h('div', { class: 'm' },
        h('div', { class: 'ent' }, a.csn ? h('span', { class: 'csn' }, a.csn) : null, h('span', { class: 'kind' }, k.label),
          stateText ? h('span', { class: 'st', title: a.next_step ?? '' }, stateText) : null),
        h('div', { class: 'sum', title: a.summary }, a.title || a.summary),
        h('div', { class: 'fx' }, a.hospital ? h('span', { class: 'f hosp' }, a.hospital) : null,
          fx.map((f) => [h('span', { class: 'sep' }, ' · '), f])),
        this.vetoShown(a, group) ? h('div', { class: 'veto' }, h('span', { class: 'track' }, h('i')), h('b', null, '–')) : null,
        actions.length ? h('div', { class: 'acts' }, actions, payer ? h('span', { class: 'cond' }, `sends only if ${payer} denies`) : null) : null));
    el.addEventListener('pointerenter', () => this.o.focus?.(a));
    el.addEventListener('pointerleave', () => this.o.focus?.(null));
    this.els.set(a.action_id, el);
    return el;
  }

  /** The sheet: a strip's checks (before it is sent) or its receipt (after), whole, with a Close control. */
  private fillSheet(a: StripAction): void {
    const sent = SENT.includes(a.state) || !!a.submitted_ts;
    const k = KIND[a.kind] ?? { label: a.kind };
    const t = a.events?.[a.events.length - 1]?.ts ?? a.drafted_ts ?? '';
    const tm = t ? stripTime(t) : null;
    const close = button('Close', { kind: 'ghost', key: 'Esc', onClick: () => this.toggleReceipt(a.action_id, false) });
    close.classList.add('rx-close');
    this.sheet.setAttribute('aria-label', sent ? 'Receipt' : 'Checks');
    this.sheet.replaceChildren(
      h('div', { class: 'rx-h' },
        h('div', { class: 'eyebrow' }, [sent ? 'Receipt' : 'Checks', tm ? `${tm.day ? `${tm.day} ` : ''}${tm.hm} ${tm.ap}` : '', k.label, TIER[a.tier] ?? a.tier, a.csn ?? ''].filter(Boolean).join(' · ')),
        h('div', { class: 'rx-t' }, a.title || a.summary),
        close),
      h('div', { class: 'rx-b' }, this.receipt(a)));
    this.sheet.scrollTop = 0;
  }

  private receipt(a: StripAction): Child[] {
    const r = (a.receipt ?? {}) as Record<string, unknown>;
    const rows: Child[] = [];
    const row = (label: string, body: Child) => rows.push(h('div', { class: 'rr' }, h('span', { class: 'rl eyebrow' }, label), h('div', { class: 'rv' }, body)));
    if (a.title && a.summary && a.summary !== a.title) row('What', a.summary);
    if (a.payload && typeof a.payload === 'object' && Array.isArray(a.payload.add)) {
      const add = (a.payload.add as { code: string; poa?: string; label?: string }[]).map((x) => `${dotted(x.code)}${x.label ? ` ${x.label}` : ''}${x.poa ? ` (POA ${x.poa})` : ''}`);
      if (add.length) row('Adds', add.map((x) => h('div', null, x)));
    }
    const inputs = (r.inputs as { label?: string; quote?: string | null }[] | undefined) ?? [];
    if (inputs.length) row('Inputs', inputs.map((x) => h('div', null, x.label ?? '', x.quote ? [': ', h('q', null, x.quote)] : null)));
    const checks = (r.checks as { label: string; result: string }[] | undefined) ?? [];
    if (checks.length) row('Checks', checks.map((x) => h('div', { class: 'chk' }, h('span', null, x.label), h('span', { class: `res ${x.result === 'passed' ? 'ok' : x.result === 'failed' ? 'fail' : ''}` }, x.result))));
    // Rules by the registry's plain title, with the source and its first section.
    const rv = (r.rule_versions as { rule_id: string; version_id?: string; version?: string; citation?: string }[] | undefined) ?? [];
    if (rv.length) {
      row('Rules', rv.slice(0, 5).map((x) => {
        const ref = this.o.rule?.(x.rule_id);
        const cite = shortCitation(ref?.citation || x.citation || '') || `${x.version_id ?? x.version ?? ''}`;
        return h('div', { class: 'rule', title: `${x.rule_id} · ${x.version_id ?? x.version ?? ''}` }, ref?.title ? h('div', null, ref.title) : null, h('div', { class: 'cite' }, cite));
      }));
    }
    if (r.decided) row('Decided', String(r.decided));
    const model = (r.model as string | undefined) ?? a.model;
    const tokens = (r.tokens as number | undefined) ?? a.tokens;
    row('Model', model ? `${model}${tokens ? ` · ${fmtNum(tokens)} tokens` : ''}${r.cached ? ' · from the cache' : ''}` : 'Drafted by rules; no model call');
    // E2's kind-specific fields, in full.
    const p = (a.payload ?? {}) as Payload;
    if (p.timing?.label) row('Timing', [p.timing.label, p.timing.house_rule ? h('div', { class: 'faint' }, p.timing.house_rule) : null]);
    if (p.drg_after) {
      row('Regroup', [p.drg_before === p.drg_after ? `DRG ${p.drg_after} holds` : `DRG ${p.drg_before ?? '?'} → ${p.drg_after}`,
        p.price_after != null ? ` · ${fmtNum(p.price_before ?? 0, 'usd_cents')} → ${fmtNum(p.price_after, 'usd_cents')}` : '',
        p.repriced_by ? h('div', { class: 'faint' }, `${p.base_action ? `After ${p.base_action}; ` : ''}regrouped with ${p.repriced_by}`) : null]);
    } else if (p.base_action) row('Follows', h('span', { class: 'mono' }, p.base_action));
    if (Array.isArray(p.forecast) && p.forecast.length) {
      row('Forecast', [p.forecast.map((ln) => h('div', { class: 'mono' }, `${ln.code}${ln.modifiers?.length ? `-${ln.modifiers.join('-')}` : ''} · ${ln.dos ? fmtDate(ln.dos) : ''}${ln.note ? ` · ${ln.note}` : ''}`)),
        p.forecast_amount != null ? h('div', null, `${fmtNum(p.forecast_amount, 'usd_cents')} if they happen`) : null, tag('forecast')]);
    }
    if (p.measure_effect) row('Measure', `${p.measure ?? ''}${p.measure ? ': ' : ''}${effectWords(p.measure_effect)}`);
    const ra = riskAdjustment(p);
    if (ra) row('Risk adj.', [`≈ ${fmtNum(ra.amount, 'usd')} a year, illustrative; the claim pays the same`, ra.basis ? h('div', { class: 'faint' }, ra.basis) : null]);
    if (keptReady(a)) row('Sends', `Only if ${this.o.payer?.(a.payer_id ?? '') ?? 'the plan'} denies the claim. ${String(p.send_when ?? '')}`.trim());
    const resp = r.response as { system?: string; status?: string; code?: string; message?: string; ts?: string } | null | undefined;
    row('Response', resp ? `${resp.system ?? a.target_system} · ${resp.status ?? ''}${resp.code ? ` · ${resp.code}` : ''}${resp.message ? ` · ${resp.message}` : ''}` : `${a.target_system} · nothing sent yet`);
    return rows;
  }
}

/** The payload fields the strips read (E2's action payloads; everything optional). */
interface Payload {
  timing?: { kind?: string; label?: string; house_rule?: string };
  base_action?: string; drg_before?: string | null; drg_after?: string; price_before?: number | null; price_after?: number | null; repriced_by?: string;
  forecast?: { code: string; modifiers?: string[]; dos?: string; note?: string }[]; forecast_amount?: number | null;
  measure?: string; measure_effect?: string; kept_ready?: boolean; send_when?: string;
  risk_adjustment?: { amount?: number; annual_value?: number; period?: string; basis?: string };
  [k: string]: unknown;
}

/** Risk adjustment on an HCC action: a yearly, illustrative value that is never claim money (the claim pays the same). */
function riskAdjustment(p: Payload): { amount: number; basis: string } | null {
  const ra = p.risk_adjustment;
  const amount = Number(ra?.amount ?? ra?.annual_value);
  return ra && Number.isFinite(amount) && amount > 0 ? { amount, basis: String(ra.basis ?? '') } : null;
}

/** "none: X" and "changes: X", as a measure's effect reads in a sentence. */
function effectWords(e: string): string {
  return e.replace(/^none:\s*/i, 'no change; ').replace(/^changes:\s*/i, 'changes: ');
}

/** A query's timing in plain words: "After discharge, after coding, before the bill", from "Retrospective: after …". */
function timingWords(label: string): string {
  const plain = (label.split(':')[1] ?? label).trim();
  return plain ? plain[0]!.toUpperCase() + plain.slice(1) : label;
}

/** The facts under a strip's title: a query's timing, a follow-up's regroup, a forecast, a measure's effect, and risk
 * adjustment (yearly and illustrative, never claim dollars). The receipt has each in full. */
function facts(a: StripAction): Child[] {
  const p = (a.payload ?? {}) as Payload;
  const out: Child[] = [];
  // Each fact is one inline piece (the line wraps between facts, never inside one).
  const add = (...c: Child[]) => { out.push(h('span', { class: 'f' }, c)); };
  if (p.timing?.label) add(h('span', { title: p.timing.house_rule ?? p.timing.label }, timingWords(p.timing.label)));
  if (p.drg_after) {
    const d = p.price_after != null && p.price_before != null ? Math.round((p.price_after - p.price_before) * 100) / 100 : null;
    add(p.drg_before === p.drg_after ? `DRG ${p.drg_after} holds` : `DRG ${p.drg_before ? `${p.drg_before} → ` : ''}${p.drg_after}`,
      d ? h('b', { class: d > 0 ? 't-blue' : 't-accent' }, ` ${d > 0 ? '+' : '−'}${fmtNum(Math.abs(d), 'usd_cents')}`) : null);
  }
  if (p.base_action) add(h('span', { class: 'mono' }, `after ${p.base_action}`));
  if (Array.isArray(p.forecast) && p.forecast.length) {
    add(`${p.forecast.length} later visit${p.forecast.length === 1 ? '' : 's'}${p.forecast_amount != null ? `, ${fmtNum(p.forecast_amount, 'usd_cents')}` : ''} `, tag('forecast'));
  }
  if (p.measure_effect) add(`${(p.measure ?? 'Measure').split(' (')[0]}: ${effectWords(p.measure_effect).split(';')[0]}`);
  const ra = riskAdjustment(p);
  if (ra) add(`≈ ${fmtNum(ra.amount, 'usd')} a year in risk adjustment `, tag('plain', 'Illustrative'));
  return out;
}

function localTs(d = wallNow()): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

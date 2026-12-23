// The top bar: brand, system picker, breadcrumb (System > Hospital > Service line > Encounter), view switcher,
// Approval/Auto, the clock, the data tag and Light/Dark.

import { fmtClock, fmtDateLong, fmtTime, h, onTheme, popover, s, seg, setTheme, systemZone, tag, theme, wallNow, zoneLabel, type SegHandle, type Theme } from '../kit';

/** The small disclosure caret beside a picker. */
const caret = () => s('svg', { class: 'c', width: 8, height: 5, viewBox: '0 0 8 5', 'aria-hidden': 'true' }, s('path', { d: 'M0.5 0.5 L4 4 L7.5 0.5', style: 'fill:none;stroke:currentColor;stroke-width:1.2' }));
import type { ApiState, Hospital, Profile } from '../api';

export type Mode = 'approval' | 'auto';
export type ViewId = 'overview' | 'changes' | 'worklist' | 'about' | 'library'
  | 'scene' | 'encounter' | 'module' | 'operations' | 'rules' | 'watch' | 'accuracy' | 'briefing' | 'ask' | 'kit';

export const VIEWS: { id: Exclude<ViewId, 'kit'>; label: string; title: string }[] = [
  { id: 'scene', label: 'System', title: 'The gap river across the system' },
  { id: 'encounter', label: 'Encounter', title: 'One encounter replayed' },
  { id: 'module', label: 'Modules', title: "Each module's findings" },
  { id: 'operations', label: 'Operations', title: "The agent's actions and the work queues" },
  { id: 'rules', label: 'Rules', title: 'Code sets and rules with both clocks' },
  { id: 'watch', label: 'Changes', title: 'Changes ahead, from the publishers' },
  { id: 'accuracy', label: 'Accuracy', title: 'The methods scored side by side' },
  { id: 'briefing', label: 'Briefing', title: 'The presenter story' },
  { id: 'ask', label: 'Ask', title: 'Questions about the data and the rules' },
];

export interface Scope { hospital: string | null; serviceLine: string | null; encounter: { csn: string; label?: string } | null }

const MODE_KEY = 'ccc.mode';

export class Topbar {
  readonly el: HTMLElement;
  private profile: Profile | null = null;
  private scope: Scope = { hospital: null, serviceLine: null, encounter: null };
  private crumbs: HTMLElement;
  private sysName: HTMLElement;
  private sysBtn: HTMLButtonElement;
  private views: SegHandle<string>;
  private modeSeg: SegHandle<Mode>;
  private themeSeg: SegHandle<Theme>;
  private clock: HTMLElement;
  private dataTag: HTMLElement;
  private modeFns = new Set<(m: Mode) => void>();
  private pickFns = new Set<(m: Mode) => void>();
  private scopeFns = new Set<(s: Scope) => void>();
  private timer = 0;

  constructor(private navigate: (route: string) => void, private routeFor: (id: ViewId) => string) {
    this.sysName = h('b', null, 'Health system');
    this.sysBtn = h('button', { type: 'button', class: 'syspick', title: 'The health system shown' }, h('span', { class: 'k' }, 'System'), this.sysName, caret());
    popover(this.sysBtn, () => this.systemList(), { label: 'Health systems', width: '27rem' });
    this.crumbs = h('nav', { class: 'crumbs', 'aria-label': 'Breadcrumb' });
    this.views = seg(VIEWS.map((v) => ({ value: v.id, label: v.label, title: v.title })), 'scene', (id) => this.navigate(this.routeFor(id as ViewId)), { label: 'Views' });
    this.views.el.classList.add('views');
    let mode: Mode = 'approval';
    try { mode = localStorage.getItem(MODE_KEY) === 'auto' ? 'auto' : 'approval'; } catch { /* private mode */ }
    this.modeSeg = seg<Mode>([
      { value: 'approval', label: 'Approval', title: 'A person approves every action before it goes out' },
      { value: 'auto', label: 'Auto', tone: 'blue', title: 'The agent sends actions its rules allow; each can be stopped in its veto window' },
    ], mode, (m) => { this.setMode(m); for (const fn of this.pickFns) fn(m); }, { label: 'Mode' });
    this.clock = h('span', { class: 'clock', 'aria-live': 'off' });
    this.dataTag = tag('fixture');
    this.dataTag.classList.add('data-tag');
    this.dataTag.hidden = true;
    this.themeSeg = seg<Theme>([{ value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }], theme(), (t) => setTheme(t), { label: 'Theme' });
    onTheme((t) => this.themeSeg.set(t));
    this.el = h('header', { class: 'topbar' },
      h('a', { class: 'brand', href: '#/scene', title: 'Coding command center' }, 'Coding command center'),
      this.sysBtn, this.crumbs, h('span', { class: 'spacer-sm' }), this.views.el, this.modeSeg.el, this.dataTag, this.clock, this.themeSeg.el);
    this.renderCrumbs();
    this.tick();
  }

  get mode(): Mode { return this.modeSeg.value; }
  onMode(fn: (m: Mode) => void): () => void { this.modeFns.add(fn); return () => { this.modeFns.delete(fn); }; }
  /** A person (or a demo's pointer) picked a mode in the top bar; onMode also hears the server's changes. */
  onPick(fn: (m: Mode) => void): () => void { this.pickFns.add(fn); return () => { this.pickFns.delete(fn); }; }
  onScope(fn: (s: Scope) => void): () => void { this.scopeFns.add(fn); return () => { this.scopeFns.delete(fn); }; }
  getScope(): Scope { return { ...this.scope }; }

  setMode(m: Mode): void {
    this.modeSeg.set(m);
    try { localStorage.setItem(MODE_KEY, m); } catch { /* private mode */ }
    window.dispatchEvent(new CustomEvent<Mode>('modechange', { detail: m }));
    for (const fn of this.modeFns) fn(m);
  }

  setProfile(p: Profile | null): void {
    this.profile = p;
    this.sysName.textContent = p?.system.name ?? 'Health system';
    this.renderCrumbs();
    clearTimeout(this.timer);
    this.tick();
  }

  setActive(id: ViewId): void { this.views.set(id === 'kit' ? ('' as string) : id); }

  /** Views say where they are; the picks a person makes in the breadcrumb come back through onScope. */
  setScope(next: Partial<Scope>, emit = false): void {
    this.scope = { ...this.scope, ...next };
    this.renderCrumbs();
    if (emit) for (const fn of this.scopeFns) fn({ ...this.scope });
  }

  setData(s: ApiState): void {
    this.dataTag.hidden = !(s.mode === 'fixture' || s.fixtureUsed);
    this.dataTag.title = s.mode === 'fixture'
      ? `${s.detail || 'The app server is not reachable'}: every view shows the built-in fixture data`
      : 'Some of this view comes from built-in fixture data because the app server has no route for it yet';
  }

  destroy(): void { clearTimeout(this.timer); }

  private tick(): void {
    // The system's wall clock, not this machine's: server times are that zone's, and the clock sits beside them.
    const real = new Date(), now = wallNow();
    this.clock.replaceChildren(fmtClock(now), ' ', h('span', { class: 'tz' }, zoneLabel()));
    this.clock.title = `${fmtDateLong(now)}, ${fmtTime(now)}, ${systemZone().replace(/_/g, ' ')} time`;
    this.timer = window.setTimeout(() => this.tick(), 60_000 - (real.getSeconds() * 1000 + real.getMilliseconds()) + 20);
  }

  private hospital(id: string | null): Hospital | undefined {
    return id ? this.profile?.hospitals.find((x) => x.hospital_id === id) : undefined;
  }

  private renderCrumbs(): void {
    const p = this.profile, sc = this.scope;
    const sep = () => h('i', { 'aria-hidden': 'true' }, '›');
    const parts: HTMLElement[] = [];
    const sys = h('button', { type: 'button', title: 'The whole system' }, p?.system.name ?? 'Health system');
    sys.addEventListener('click', () => { this.setScope({ hospital: null, serviceLine: null, encounter: null }, true); this.navigate('#/scene'); });
    parts.push(sys);
    const hosp = this.hospital(sc.hospital);
    const hb = h('button', { type: 'button', class: hosp ? '' : 'open', title: hosp ? hosp.name : 'Choose a hospital' }, hosp ? (hosp.short || hosp.name) : `All ${p?.hospitals.length ?? ''} hospitals`.replace('  ', ' '));
    popover(hb, (close) => this.hospitalList(close), { label: 'Hospitals', width: '30rem' });
    parts.push(sep(), hb);
    if (sc.serviceLine || (hosp && !sc.encounter)) {
      const sb = h('button', { type: 'button', class: sc.serviceLine ? '' : 'open', title: 'Choose a service line' }, sc.serviceLine ?? 'All service lines');
      popover(sb, (close) => this.serviceList(close), { label: 'Service lines', width: '20rem' });
      parts.push(sep(), sb);
    }
    if (sc.encounter) {
      const eb = h('button', { type: 'button', class: 'mono', title: sc.encounter.label ?? `Encounter ${sc.encounter.csn}` }, sc.encounter.csn);
      eb.addEventListener('click', () => this.navigate(`#/encounter/${encodeURIComponent(sc.encounter!.csn)}`));
      parts.push(sep(), eb);
    }
    const last = [...parts].reverse().find((x) => x.tagName === 'BUTTON' && !x.classList.contains('open'));
    last?.classList.add('last');
    this.crumbs.replaceChildren(...parts);
  }

  private systemList(): HTMLElement {
    const p = this.profile;
    const name = p?.system.name ?? 'Health system';
    const states = p?.system.states?.join(' and ') ?? '';
    const rows: HTMLElement[] = [
      h('div', { class: 'row', role: 'option', 'aria-selected': 'true' }, name, h('span', null, `${p?.hospitals.length ?? 0} hospitals${states ? ` · ${states}` : ''}`)),
    ];
    for (const other of p?.profiles ?? []) {
      if (other.name === name) continue;
      rows.push(h('div', { class: 'row', role: 'option', 'aria-selected': 'false', title: 'Switching systems needs the app server' }, other.name, h('span', null, other.profile_id)));
    }
    return h('div', null,
      h('div', { class: 'pop-h eyebrow' }, 'Health system'), ...rows,
      h('div', { class: 'note' }, 'Contoso hospitals, patients and activity are simulated. Public payment rates serve as benchmarks.'));
  }

  private hospitalList(close: () => void): HTMLElement {
    const p = this.profile;
    const out = h('div', { role: 'listbox' });
    const pick = (id: string | null) => { this.setScope({ hospital: id, serviceLine: null, encounter: null }, true); close(); };
    const all = h('button', { type: 'button', class: 'row', role: 'option', 'aria-selected': String(!this.scope.hospital) }, `All ${p?.hospitals.length ?? 0} hospitals`, h('span', null, p?.system.states?.join(', ') ?? ''));
    all.addEventListener('click', () => pick(null));
    out.append(all);
    const groups = new Map<string, Hospital[]>();
    for (const x of p?.hospitals ?? []) {
      const g = x.region ?? x.state;
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g)!.push(x);
    }
    for (const [g, list] of groups) {
      out.append(h('div', { class: 'grp eyebrow' }, g));
      for (const x of list) {
        const b = h('button', { type: 'button', class: 'row', role: 'option', title: x.name, 'aria-selected': String(this.scope.hospital === x.hospital_id) }, x.short || x.name, h('span', null, `${x.city}, ${x.state} · CCN ${x.ccn}`));
        b.addEventListener('click', () => pick(x.hospital_id));
        out.append(b);
      }
    }
    out.append(h('div', { class: 'note' }, 'CMS certification numbers and places from CMS provider data.'));
    return out;
  }

  private serviceList(close: () => void): HTMLElement {
    const lines = this.profile?.service_lines ?? [];
    const out = h('div', { role: 'listbox' });
    const pick = (v: string | null) => { this.setScope({ serviceLine: v, encounter: null }, true); close(); };
    const all = h('button', { type: 'button', class: 'row', role: 'option', 'aria-selected': String(!this.scope.serviceLine) }, 'All service lines', h('span', null, ''));
    all.addEventListener('click', () => pick(null));
    out.append(all);
    for (const l of lines) {
      const b = h('button', { type: 'button', class: 'row', role: 'option', 'aria-selected': String(this.scope.serviceLine === l) }, l, h('span', null, ''));
      b.addEventListener('click', () => pick(l));
      out.append(b);
    }
    return out;
  }
}

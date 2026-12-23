// Typed fetchers for the app server (SPEC section 5), with a fixture mode.
//
// At start the client asks GET /api/health. If the server answers, the app is live. If it can't be reached (or the page is
// on a static host with no /api, or ?data=fixtures, or a build made with VITE_DATA=fixtures), every call is answered from
// web/src/fixtures/*.json and the top bar shows "Fixture data". While live, a route the server doesn't have yet falls back
// to its fixture too, so views can be built before their backend; that marks the app the same way. A route counts as not
// built when /api/health lists the server's paths and it isn't among them (no request is made), or when the server answers
// 404 "No API route", 501 or 503 (database not built or busy).
//
// Fixture names follow the path: /api/profile is profile.json, /api/changes/sources is changes.sources.json, and a
// parameter can pick a more specific file first (river.count.json before river.json, encounter.<csn>.json before
// encounter.json).

import { stream } from './sse';
import { wallNow } from '../kit/format';
import type {
  Accuracy, ActionBoard, ActionEventMessage, ActionState, ActionVerb, Action, AgentMode, Briefing, Changes, CwItem, CwSource, EncounterDetail, EncounterRow,
  Filters, Finding, Headline, Health, ModeInfo, ModuleKey, ModulePage, Profile, ReplayOptions, River, RiverMeasure, Rule, RuleDiff, RuleImpact, Version,
} from './types';

export type DataMode = 'live' | 'fixture';
export interface ApiState { mode: DataMode; fixtureUsed: boolean; base: string; checked: boolean; detail: string }

export class ApiError extends Error {
  status: number;
  url: string;
  offline: boolean;
  constructor(message: string, status: number, url: string, offline = false) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.url = url;
    this.offline = offline;
  }
}

const FIXTURES = import.meta.glob<{ default: unknown }>('../fixtures/*.json');

const params = new URLSearchParams(location.search);
const forced = (import.meta.env.VITE_DATA as string | undefined) ?? params.get('data');

function base(): string {
  const q = params.get('api');
  if (q) return q.replace(/\/?$/, '/');
  return new URL('api/', document.baseURI).href;
}

const state: ApiState = { mode: forced === 'fixtures' ? 'fixture' : 'live', fixtureUsed: false, base: base(), checked: false, detail: '' };
/** The server's API paths from /api/health ("/api/rules/{rule_id}"), as patterns; null when it doesn't list them. */
let known: RegExp[] | null = null;

function learnPaths(health: unknown): void {
  const h = (health ?? {}) as Record<string, unknown>;
  const list = [h.paths, h.routes, (h.server as Record<string, unknown> | undefined)?.paths].find(Array.isArray) as unknown[] | undefined;
  if (!list) return;
  // Paths come as strings or as { method, path, module } rows.
  const paths = list.map((x) => (typeof x === 'string' ? x : (x as { path?: unknown } | null)?.path)).filter((x): x is string => typeof x === 'string');
  known = paths.map((p) =>
    new RegExp(`^${p.replace(/^\/?(api\/)?/, '').replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\\?\{[^}]+\\?\}/g, '[^/]+')}$`));
}
const isKnown = (path: string): boolean => known == null || known.some((re) => re.test(path.split('?')[0]!));
const stateFns = new Set<(s: ApiState) => void>();
const notify = () => { for (const fn of stateFns) fn({ ...state }); };

function markFixture(detail?: string): void {
  if (state.fixtureUsed && !detail) return;
  state.fixtureUsed = true;
  if (detail) state.detail = detail;
  notify();
}

type Query = Record<string, string | number | boolean | null | undefined>;

function url(path: string, q?: Query): string {
  const u = new URL(path, state.base);
  if (q) for (const [k, v] of Object.entries(q)) if (v != null && v !== '') u.searchParams.set(k, String(v));
  return u.href;
}

/** Marks an answer that came from the files bundled with the app rather than from the server. */
const FROM_FIXTURE = Symbol('fixture');
/** True when an answer is the bundled copy: in fixture mode, or a live call the server couldn't answer (a 503 while a
 *  build holds the database). A live page shows that it is the saved copy and reads the server again. */
export const isFixtureAnswer = (v: unknown): boolean => !!v && typeof v === 'object' && (v as Record<symbol, unknown>)[FROM_FIXTURE] === true;

async function fixture<T>(names: string[]): Promise<T> {
  for (const n of names) {
    const load = FIXTURES[`../fixtures/${n}.json`];
    if (!load) continue;
    const m = await load();
    markFixture();
    const copy = structuredClone(m.default) as T;
    if (copy && typeof copy === 'object') Object.defineProperty(copy, FROM_FIXTURE, { value: true });
    return copy;
  }
  throw new ApiError(`No fixture for ${names[0] ?? 'this call'}`, 404, '', true);
}

const isJson = (r: Response) => (r.headers.get('content-type') ?? '').includes('json');

async function get<T>(path: string, q: Query | undefined, fixtures: string[]): Promise<T> {
  if (state.mode === 'fixture') return fixture<T>(fixtures);
  if (!isKnown(path) && fixtures.length) return fixture<T>(fixtures);
  const u = url(path, q);
  let r: Response;
  try {
    r = await fetch(u, { headers: { accept: 'application/json' } });
  } catch (err) {
    if (fixtures.length) return fixture<T>(fixtures);
    throw new ApiError(`The app server didn't answer ${path}`, 0, u, true);
  }
  if (r.headers.get('x-ccc-offline')) {
    if (fixtures.length) return fixture<T>(fixtures);
    throw new ApiError('The app server is not running', 0, u, true);
  }
  if (!r.ok) {
    let body: { error?: unknown; message?: unknown; detail?: unknown } = {};
    if (isJson(r)) { try { body = ((await r.json()) ?? {}) as typeof body; } catch { /* keep the status */ } }
    const message = String(body.message ?? body.detail ?? `${r.status} ${r.statusText}`);
    // Not built yet: a route the server doesn't have, or data it can't serve yet. A JSON 404 for an id means "not found".
    const unbuilt = (r.status === 404 && (!isJson(r) || /no api route/i.test(message))) || r.status === 501 || r.status === 503;
    if (unbuilt && fixtures.length) return fixture<T>(fixtures);
    throw new ApiError(message, r.status, u);
  }
  return (await r.json()) as T;
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  const u = url(path);
  const r = await fetch(u, { method: 'POST', headers: { accept: 'application/json', 'content-type': 'application/json' }, body: body == null ? undefined : JSON.stringify(body) });
  if (r.headers.get('x-ccc-offline')) throw new ApiError('The app server is not running', 0, u, true);
  if (!r.ok) {
    // The server explains a refusal in a plain sentence (a 409: "Approve this action first…"); keep it.
    let message = `${r.status} ${r.statusText}`;
    if (isJson(r)) {
      try {
        const b = (await r.json()) as { message?: unknown; detail?: unknown; error?: unknown };
        message = String(b.message ?? b.detail ?? b.error ?? message);
      } catch { /* keep the status */ }
    }
    throw new ApiError(message, r.status, u);
  }
  return (await r.json()) as T;
}

/** Lists arrive as arrays or as { items: [...] }. */
function asList<T>(v: unknown): T[] {
  if (Array.isArray(v)) return v as T[];
  if (v && typeof v === 'object') {
    const o = v as Record<string, unknown>;
    for (const k of ['items', 'rows', 'data', 'results', 'rules', 'versions', 'sources', 'encounters']) if (Array.isArray(o[k])) return o[k] as T[];
  }
  return [];
}

/** Accept { system, hospitals, payers } or a flat profile { name, hospitals, payers }. */
function normalizeProfile(v: unknown): Profile {
  const o = (v ?? {}) as Record<string, unknown>;
  const sys = (o.system && typeof o.system === 'object' ? o.system : o) as Record<string, unknown>;
  const hospitals = asList<Profile['hospitals'][number]>(o.hospitals);
  const states = Array.isArray(sys.states) ? (sys.states as string[]) : [...new Set(hospitals.map((x) => x.state))].sort();
  return {
    ...o,
    system: { ...sys, system_id: String(sys.system_id ?? sys.id ?? sys.profile_id ?? ''), name: String(sys.name ?? sys.system_name ?? 'Health system'), states },
    hospitals,
    payers: asList(o.payers),
  } as Profile;
}

function normalizeChanges(v: unknown): Changes {
  if (Array.isArray(v)) return { from: null, to: null, items: v as CwItem[] };
  const o = (v ?? {}) as Record<string, unknown>;
  return { ...o, from: (o.from as string) ?? null, to: (o.to as string) ?? null, items: asList<CwItem>(o.items ?? o) };
}

const enc = encodeURIComponent;
const NEXT: Record<ActionVerb, ActionState> = { approve: 'approved', withdraw: 'withdrawn', submit: 'submitted', retry: 'retrying', reverse: 'reversed' };

/** Now as the server writes times: the system zone's wall clock, without a zone. */
function localTs(d = wallNow()): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

export const api = {
  get state(): ApiState { return { ...state }; },
  /** When the app fell back to fixture data because the server didn't answer at start (not ?data=fixtures or a fixture
   *  build), ask again every `ms` and call `back` once it answers: a page opened while the server restarted then comes
   *  back to the live data instead of keeping the saved copy. */
  watchForServer(back: () => void, ms = 10000): void {
    if (state.mode !== 'fixture' || forced === 'fixtures') return;
    const timer = setInterval(() => {
      fetch(url('health'), { headers: { accept: 'application/json' } }).then((r) => {
        if (r.ok && isJson(r) && !r.headers.get('x-ccc-offline')) { clearInterval(timer); back(); }
      }, () => undefined);
    }, ms);
  },
  onState(fn: (s: ApiState) => void): () => void { stateFns.add(fn); return () => { stateFns.delete(fn); }; },

  /** Decide live or fixture mode. Call once at start. */
  async init(timeoutMs = 1500): Promise<ApiState> {
    if (state.mode === 'fixture') { state.checked = true; markFixture('Fixture data, chosen at start'); return { ...state }; }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const r = await fetch(url('health'), { headers: { accept: 'application/json' }, signal: ctrl.signal });
      const live = !r.headers.get('x-ccc-offline') && ((r.ok && isJson(r)) || (r.status === 404 && (r.headers.get('server') ?? '').includes('uvicorn')));
      if (live && r.ok) learnPaths(await r.json().catch(() => null));
      state.mode = live ? 'live' : 'fixture';
      state.detail = live ? 'Live data from the app server' : 'The app server is not reachable';
    } catch {
      state.mode = 'fixture';
      state.detail = 'The app server is not reachable';
    } finally {
      clearTimeout(timer);
    }
    state.checked = true;
    if (state.mode === 'fixture') markFixture(state.detail); else notify();
    return { ...state };
  },

  /** Open the event stream when live. */
  startStream(): void {
    if (state.mode === 'live') stream.start(url('stream'));
  },

  health: () => get<Health>('health', undefined, ['health']),
  profile: () => get<unknown>('profile', undefined, ['profile']).then(normalizeProfile),
  headline: (module?: ModuleKey | 'system' | null, f?: Filters) =>
    get<Headline>('headline', { module: module === 'system' ? null : module, ...f }, module && module !== 'system' ? [`headline.${module}`] : ['headline']),
  river: (measure: RiverMeasure = 'dollars', f?: Filters) => get<River>('river', { measure, ...f }, [`river.${measure}`, 'river']),
  encounters: (f?: Filters) => get<unknown>('encounters', { ...f }, ['encounters']).then((v) => asList<EncounterRow>(v)),
  encounter: (csn: string) => get<EncounterDetail>(`encounter/${enc(csn)}`, undefined, [`encounter.${csn}`, 'encounter']),
  replay: (csn: string, o: ReplayOptions = {}) =>
    get<EncounterDetail>(`encounter/${enc(csn)}/replay`, { ...o }, [`encounter.${csn}.replay`, `encounter.${csn}`, 'encounter']),
  findings: (f?: Filters) => get<unknown>('findings', { ...f }, ['findings']).then((v) => asList<Finding>(v)),
  actions: (f?: Filters) => get<unknown>('actions', { ...f }, ['actions']).then((v) => asList<Action>(v)),
  /** The board: the rows to draw and the whole board's total and counts by state (from the rows, for a plain list). */
  actionBoard: (f?: Filters) => get<unknown>('actions', { ...f }, ['actions']).then((v): ActionBoard => {
    const items = asList<Action>(v);
    const o = (v && typeof v === 'object' && !Array.isArray(v) ? v : {}) as { total?: unknown; summary?: { by_state?: unknown } };
    const counted: Partial<Record<ActionState, number>> = {};
    for (const a of items) counted[a.state] = (counted[a.state] ?? 0) + 1;
    const byState = o.summary?.by_state && typeof o.summary.by_state === 'object' ? o.summary.by_state as Partial<Record<ActionState, number>> : counted;
    return { items, total: typeof o.total === 'number' ? o.total : items.length, summary: { ...(o.summary ?? {}), by_state: byState } };
  }),

  /** Approve, withdraw, submit, retry or reverse an action. In fixture mode the next state is simulated and streamed. */
  async act(actionId: string, verb: ActionVerb): Promise<ActionEventMessage> {
    if (state.mode === 'fixture') {
      const msg: ActionEventMessage = { action_id: actionId, state: NEXT[verb], ts: localTs(), detail: { by: 'you', simulated: true } };
      setTimeout(() => stream.emitLocal('action', msg), 250);
      return msg;
    }
    return post<ActionEventMessage>(`actions/${enc(actionId)}/${verb}`);
  },
  /** The demo patients' findings (E1's engine output, the same rows Patient 360's Coding tab shows). */
  demoFindings: () => get<unknown>('findings', { scope: 'demo' }, ['findings.demo']),
  /** The demo patients' actions (E2), with the Epic view: epic_action, who_acts, status_label, verbs, due. */
  demoActions: (f?: Record<string, string>) => get<unknown>('actions', { scope: 'demo', ...f }, ['actions.demo']),
  /** The changes in plain words (the change watch), for Overview and Changes. */
  changesPlain: (o: { from?: string; to?: string } = {}) => get<unknown>('changes/plain', { ...o }, ['changes.plain']),
  /** Approve, withdraw, submit, retry or reverse a demo action. Live, the answer carries the whole action; a refusal (409)
   *  rejects with the server's plain sentence. In fixture mode, null: the page moves the action on itself. */
  actDemo: (actionId: string, verb: ActionVerb, body?: { by: string; role?: string }): Promise<Record<string, unknown> | null> => (state.mode === 'fixture'
    ? Promise.resolve(null)
    : post<Record<string, unknown>>(`actions/${enc(actionId)}/${verb}`, body ?? { by: 'Coding command center' })),
  /** One action with its events. Rejects in fixture mode and before the server has the route. */
  action: (actionId: string): Promise<Action> => (state.mode === 'fixture' || !isKnown(`actions/${enc(actionId)}`)
    ? Promise.reject(new ApiError('No server for actions', 0, '', true))
    : get<Action>(`actions/${enc(actionId)}`, undefined, [])),

  /** The agent's mode on the server; null in fixture mode or before the server has the route (the mode stays in this browser). */
  mode: (): Promise<ModeInfo | null> => (state.mode === 'fixture' || !isKnown('mode') ? Promise.resolve(null) : get<ModeInfo>('mode', undefined, [])),
  /** Switch the server's mode; null when there is no server for it. */
  setMode: (mode: AgentMode, by?: string): Promise<ModeInfo | null> =>
    (state.mode === 'fixture' || !isKnown('mode') ? Promise.resolve(null) : post<ModeInfo>('mode', { mode, ...(by ? { by } : {}) })),

  rules: (f?: Filters & { kind?: string }) => get<unknown>('rules', { ...f }, ['rules']).then((v) => asList<Rule>(v)),
  rule: (ruleId: string) => get<Rule>(`rules/${enc(ruleId)}`, undefined, [`rules.${ruleId}`]),
  ruleDiff: (ruleId: string, a: string, b: string) => get<RuleDiff>(`rules/${enc(ruleId)}/diff`, { a, b }, [`rules.${ruleId}.diff`]),
  ruleImpact: (ruleId: string, version: string) => get<RuleImpact>('rules/impact', { rule_id: ruleId, version }, [`rules.impact.${ruleId}`]),
  versions: (family?: string) => get<unknown>('versions', { family }, family ? [`versions.${family}`, 'versions'] : ['versions']).then((v) => asList<Version>(v)),

  changes: (o: { from?: string; to?: string } = {}) => get<unknown>('changes', { ...o }, ['changes']).then(normalizeChanges),
  async change(itemId: string): Promise<CwItem> {
    if (state.mode === 'fixture') {
      const all = normalizeChanges(await fixture<unknown>(['changes']));
      const it = all.items.find((x) => x.item_id === itemId);
      if (it) return it;
      throw new ApiError(`No change ${itemId} in the fixture`, 404, '', true);
    }
    return get<CwItem>(`changes/${enc(itemId)}`, undefined, [`changes.${itemId}`]);
  },
  changeSources: () => get<unknown>('changes/sources', undefined, ['changes.sources']).then((v) => asList<CwSource>(v)),
  changesCheck: () => (state.mode === 'fixture' ? Promise.reject(new ApiError('Checks need the app server', 0, '', true)) : post<unknown>('changes/check')),

  accuracy: () => get<Accuracy>('accuracy', undefined, ['accuracy']),
  accuracyCase: (caseId: string) => get<Accuracy>(`accuracy/cases/${enc(caseId)}`, undefined, [`accuracy.${caseId}`]),
  module: (m: ModuleKey) => get<ModulePage>(`module/${enc(m)}`, undefined, [`module.${m}`]),
  briefing: () => get<Briefing>('briefing', undefined, ['briefing']),
};

export type Api = typeof api;

// Hash routes. The plain pages: #/overview (home), #/changes, #/worklist (?f=<finding id> opens a finding), #/about and
// #/library (rules and sources; ?rule=<rule id> or ?version=<version id> opens one, linked from citations), in the plain
// shell. The milestone 1 views keep the old stage shell and leave the navigation, reachable by their links:
// #/scene, #/encounter/{csn}, #/module/{module}, #/operations, #/rules, #/watch (the old change watch), #/accuracy,
// #/briefing, #/ask and #/kit for the component gallery. Each view loads on first use.

import { closePopovers, h, keys, tip, type Director } from './kit';
import type { Api, Profile, Stream } from './api';
import type { Shell } from './shell/shell';
import type { PlainShell } from './shell/plain';
import type { ViewId } from './shell/topbar';
import type { Route, ViewContext, ViewInstance, ViewModule } from './views/types';

type Loader = () => Promise<{ default: ViewModule }>;

// Found by glob, so a page whose folder isn't written yet shows a note instead of breaking the build.
const MODULES = import.meta.glob<{ default: ViewModule }>('./views/*/index.ts');

const FOLDER: Record<ViewId, string> = {
  overview: 'overview',
  changes: 'changesplain',
  worklist: 'worklist',
  about: 'about',
  library: 'library',
  scene: 'scene',
  encounter: 'encounter',
  module: 'module',
  operations: 'operations',
  rules: 'rules',
  watch: 'changes',
  accuracy: 'accuracy',
  briefing: 'briefing',
  ask: 'ask',
  kit: 'kit',
};

const PLAIN_IDS = new Set<ViewId>(['overview', 'changes', 'worklist', 'about', 'library']);

function loader(id: ViewId): Loader {
  const found = MODULES[`./views/${FOLDER[id]}/index.ts`];
  if (found) return found;
  return async () => ({
    default: {
      id, title: id[0]!.toUpperCase() + id.slice(1), plain: PLAIN_IDS.has(id),
      mount(ctx) { ctx.page.append(h('p', { class: 'pl-empty' }, 'This page is being written.')); },
    },
  });
}

const NAMED: Partial<Record<ViewId, string>> = { encounter: 'csn', module: 'module', rules: 'id', changes: 'id', watch: 'id', accuracy: 'id' };
const LAST = (id: ViewId) => `ccc.last.${id}`;

export const DEFAULT_ROUTE = '#/overview';

export function parseRoute(hash: string): Route | null {
  // No route (the bare address): null, so the router goes to the home page, #/overview, and the address shows it.
  const raw = hash.replace(/^#/, '');
  if (!raw || raw === '/') return null;
  const [path, qs = ''] = raw.split('?') as [string, string?];
  const segs = path.split('/').filter(Boolean).map((x) => decodeURIComponent(x));
  const id = segs[0] as ViewId | undefined;
  if (!id || !(id in FOLDER)) return null;
  const rest = segs.slice(1);
  const params: Record<string, string> = {};
  const name = NAMED[id];
  if (name && rest[0]) params[name] = rest[0];
  const query = new URLSearchParams(location.search);
  for (const [k, v] of new URLSearchParams(qs)) query.set(k, v);
  return { id, path: `/${segs.map(encodeURIComponent).join('/')}`, params, rest, query };
}

/** Where the view switcher goes: the last encounter or module visited, else a sensible first one. */
export function routeFor(id: ViewId): string {
  let last: string | null = null;
  try { last = sessionStorage.getItem(LAST(id)); } catch { last = null; }
  if (id === 'encounter') return last ? `#/encounter/${encodeURIComponent(last)}` : '#/encounter';
  if (id === 'module') return `#/module/${encodeURIComponent(last ?? 'inpatient')}`;
  return `#/${id}`;
}

interface Mounted { id: ViewId; route: Route; inst: ViewInstance | void; ctrl: AbortController; cleanups: (() => void)[] }

export class Router {
  private current: Mounted | null = null;
  private seq = 0;
  private waiters: (() => void)[] = [];
  private firstFns: (() => void)[] = [];
  private mounted = false;

  constructor(private deps: { shell: Shell; plain: PlainShell; api: Api; stream: Stream; director: Director; profile: () => Profile | null }) {}

  start(): void {
    window.addEventListener('hashchange', () => void this.resolve());
    void this.resolve();
  }

  /** Resolves once the first view is on screen. */
  ready(): Promise<void> {
    return this.mounted ? Promise.resolve() : new Promise((r) => this.firstFns.push(r));
  }

  get route(): Route | null { return this.current?.route ?? null; }

  /** Go to a route and resolve when its view has mounted. */
  navigate(route: string): Promise<void> {
    const target = route.startsWith('#') ? route : `#${route.startsWith('/') ? '' : '/'}${route}`;
    if (location.hash === target) return Promise.resolve();
    return new Promise((res) => { this.waiters.push(res); location.hash = target; });
  }

  private async resolve(): Promise<void> {
    const my = ++this.seq;
    const route = parseRoute(location.hash);
    if (!route) { location.replace(DEFAULT_ROUTE); return; }
    try {
      await this.mount(route, my);
    } catch (err) {
      console.error(err);
    }
    if (my !== this.seq) return;
    const w = this.waiters.splice(0);
    w.forEach((f) => f());
    if (!this.mounted) {
      this.mounted = true;
      this.firstFns.splice(0).forEach((f) => f());
    }
  }

  private async mount(route: Route, my: number): Promise<void> {
    const { shell, director } = this.deps;
    try { if (NAMED[route.id] && route.rest[0]) sessionStorage.setItem(LAST(route.id), route.rest[0]); } catch { /* private mode */ }

    const cur = this.current;
    if (cur && cur.id === route.id && cur.inst && cur.inst.update) {
      const r = await cur.inst.update(route);
      if (r !== false) { cur.route = route; return; }
    }

    this.unmount();
    const mod = (await loader(route.id)()).default;
    if (my !== this.seq) return;
    // A plain page shows the plain shell and hides the stage; an old view the other way round.
    const plain = !!mod.plain;
    this.deps.plain.show(plain);
    shell.root.hidden = plain;
    if (plain) this.deps.plain.setActive(route.id);
    else shell.topbar.setActive(route.id);

    const ctrl = new AbortController();
    const cleanups: (() => void)[] = [];
    const ctx: ViewContext = {
      route,
      page: plain ? this.deps.plain.page : h('div'),
      shell,
      api: this.deps.api,
      stream: this.deps.stream,
      profile: this.deps.profile(),
      signal: ctrl.signal,
      navigate: (r) => this.navigate(r),
      scope: () => shell.topbar.getScope(),
      setScope: (s) => shell.topbar.setScope(s),
      onScope: (fn) => { cleanups.push(shell.topbar.onScope(fn)); },
      mode: () => shell.topbar.mode,
      onMode: (fn) => { cleanups.push(shell.topbar.onMode(fn)); },
      on: ((name: never, fn: never) => { const off = this.deps.stream.on(name, fn); cleanups.push(off); return off; }) as Stream['on'],
      keys: (bs) => { cleanups.push(keys.view(bs)); },
      demo: (steps, camera) => director.load(steps, camera),
      cleanup: (fn) => { cleanups.push(fn); },
    };
    document.title = `${mod.title} · Coding command center`;
    const mounted: Mounted = { id: route.id, route, inst: undefined, ctrl, cleanups };
    this.current = mounted;
    try {
      mounted.inst = await mod.mount(ctx);
    } catch (err) {
      console.error(err);
      if (plain) this.deps.plain.page.append(h('p', { class: 'pl-empty' }, `This page stopped while loading: ${String((err as Error)?.message ?? err)}`));
      else void shell.rail.set({ eyebrow: mod.title, headline: [`This view stopped while loading.`], lede: String((err as Error)?.message ?? err) }, { animate: false });
    }
  }

  private unmount(): void {
    const { shell, director } = this.deps;
    const cur = this.current;
    this.current = null;
    director.clear();
    keys.clearView();
    closePopovers();
    tip.hide();
    if (cur) {
      cur.ctrl.abort();
      for (const fn of cur.cleanups.splice(0)) { try { fn(); } catch (err) { console.error(err); } }
      try { cur.inst?.unmount?.(); } catch (err) { console.error(err); }
    }
    shell.reset();
    this.deps.plain.reset();
  }
}

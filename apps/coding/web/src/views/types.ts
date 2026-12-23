// The contract between the shell and a view. Each folder in views/ has an index.ts whose default export is
// defineView({ id, title, mount(ctx) }).
//
// Plain views (plain: true: Overview, Changes, Worklist, About) get the plain shell, Patient 360's header over a page that
// scrolls, and fill ctx.page using the pl- classes of kit/plain.css. They use no rail, strip, side panel, scope or mode.
//
// The milestone 1 views (the scene, the encounter replay, the modules and the rest) keep the old stage shell: mount puts
// the view's story in ctx.shell.rail, draws on ctx.shell.host (the whole stage) or ctx.shell.body (the free part of it),
// sets the strip, and registers a demo script with ctx.demo(). They are reachable by their links only.
//
// Everything registered through ctx (listeners, keys, cleanups) goes away when the view leaves; ctx.signal is aborted then
// too.

import type { Api, Profile, Stream } from '../api';
import type { CameraFn, KeyBinding, Step } from '../kit';
import type { Shell } from '../shell/shell';
import type { Mode, Scope, ViewId } from '../shell/topbar';

export interface Route {
  id: ViewId;
  /** The path after #, without the query: "/encounter/9100009001". */
  path: string;
  /** Named parts: csn for #/encounter/{csn}, module for #/module/{module}, id for #/rules/{id}, #/changes/{id} and #/accuracy/{id}. */
  params: Record<string, string>;
  /** Every segment after the view's name. */
  rest: string[];
  /** The query after the route (#/scene?hospital=pinecrest), merged over the page's own query. */
  query: URLSearchParams;
}

export interface ViewContext {
  route: Route;
  /** The plain shell's page, emptied for each plain view (a detached element for the old views). */
  page: HTMLElement;
  shell: Shell;
  api: Api;
  stream: Stream;
  profile: Profile | null;
  /** Aborted when the view leaves. */
  signal: AbortSignal;
  navigate(route: string): Promise<void>;
  scope(): Scope;
  /** The breadcrumb as the view sees it; the view sets the levels it knows. */
  setScope(s: Partial<Scope>): void;
  onScope(fn: (s: Scope) => void): void;
  mode(): Mode;
  onMode(fn: (m: Mode) => void): void;
  /** Stream events while the view is on screen. */
  on: Stream['on'];
  /** Keys while the view is on screen (listed in the help sheet). */
  keys(bindings: KeyBinding[]): void;
  /** The view's demo: Space plays it and ?autoplay=1 plays it after mounting. */
  demo(steps: Step[], camera?: CameraFn): void;
  cleanup(fn: () => void): void;
}

export interface ViewInstance {
  /** The route changed inside this view (another csn, another module). Return false to be mounted afresh instead. */
  update?(route: Route): void | boolean | Promise<void | boolean>;
  unmount?(): void;
}

export interface ViewModule {
  id: ViewId;
  title: string;
  /** Shown in the plain shell (Patient 360's look) rather than the old stage. */
  plain?: boolean;
  mount(ctx: ViewContext): ViewInstance | void | Promise<ViewInstance | void>;
}

export const defineView = (m: ViewModule): ViewModule => m;

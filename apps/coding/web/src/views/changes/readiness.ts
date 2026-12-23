// Readiness by window, one definition for every place that counts it: the rail's "Ready for" section and the date panel
// (one effective date), and the deployment gap band on #/changes and #/rules (the next 30 days, and what is already in
// effect). A change counts in a window when it takes effect inside it: not dismissed, not an expected event a detected
// item has confirmed, not one of our own rule versions, and with an effective date. Each has four steps, so every place
// that shows a window's figures names the window too. With the app server up, the change watch counts the windows itself
// (GET /api/changes/readiness, and `readiness_windows` on GET /api/changes), by the same rule, and its figures are the
// ones shown; without it, they are counted here.

import { fmtDate, toMs } from '../../kit';
import { counts, DAY, dayKey, READINESS, readinessOf, type Change } from './model';

export interface ReadinessWindow {
  key: string;
  /** How the window is named wherever its figures show: "1 Jan", "Next 30 days". */
  label: string;
  from: number;
  to: number;
  /** The change watch's sentence naming its filter, when it counted the window. */
  scope?: string;
  /** How many changes take effect in it, and how many of them aren't ready. */
  n: number;
  notReadyN: number;
  done: number;
  total: number;
  byStep: Record<string, number>;
  /** The changes of the window found on this screen, to draw; and those not ready. */
  items: Change[];
  notReady: Change[];
}

/** A window as the change watch serves it. */
export interface ServerWindow {
  key: string; label: string; from: string; to: string; scope?: string;
  changes: number; not_ready: number; steps_done: number; steps_total: number;
  by_step?: Record<string, number>; item_ids?: string[];
  receipts?: { id: string; ready?: boolean; deployed_on?: string | null }[];
}

/** The change watch's window, with the changes it names that this screen holds. */
export function fromServer(w: ServerWindow, byId: Map<string, Change>): ReadinessWindow {
  const ids = w.item_ids ?? w.receipts?.map((r) => r.id) ?? [];
  const items = ids.map((id) => byId.get(id)).filter((c): c is Change => !!c);
  const ready = new Set((w.receipts ?? []).filter((r) => r.ready).map((r) => r.id));
  return {
    key: w.key, label: w.label, from: toMs(w.from.slice(0, 10)), to: toMs(w.to.slice(0, 10)), scope: w.scope,
    n: w.changes, notReadyN: w.not_ready, done: w.steps_done, total: w.steps_total,
    byStep: Object.fromEntries(READINESS.map(([k]) => [k, w.by_step?.[k] ?? 0])),
    items, notReady: items.filter((c) => !ready.has(c.item_id)),
  };
}

/** The windows of a GET /api/changes or /api/changes/readiness answer (or a change event), when it carries them. */
export function serverWindows(raw: unknown): ServerWindow[] | null {
  const o = raw as { windows?: unknown; readiness_windows?: unknown } | null;
  const list = (o?.readiness_windows ?? o?.windows) as ServerWindow[] | undefined;
  return Array.isArray(list) && list.every((w) => typeof w?.key === 'string' && typeof w.changes === 'number') ? list : null;
}

export const takesEffect = (c: Change, from: number, to: number): boolean =>
  counts(c) && !!c.effective_on && c.at != null && c.at >= from && c.at <= to;

export const stepsDone = (c: Change): number => Object.values(readinessOf(c)).filter(Boolean).length;

/** The changes taking effect from `from` to `to` (calendar days, both included) and their steps. */
export function windowOf(changes: Change[], key: string, label: string, from: number, to: number,
  opts: { keep?: (c: Change) => boolean; ready?: (c: Change) => boolean } = {}): ReadinessWindow {
  const items = changes.filter((c) => takesEffect(c, from, to) && (opts.keep?.(c) ?? true));
  const ready = opts.ready ?? ((c: Change) => stepsDone(c) === READINESS.length);
  const byStep = Object.fromEntries(READINESS.map(([k]) => [k, items.filter((c) => readinessOf(c)[k]).length]));
  const notReady = items.filter((c) => !ready(c));
  return {
    key, label, from, to, items, notReady, n: items.length, notReadyN: notReady.length,
    done: items.reduce((a, c) => a + stepsDone(c), 0),
    total: items.length * READINESS.length,
    byStep,
  };
}

/** The window of one effective date, named by its day ("1 Jan"). */
export const dayWindow = (changes: Change[], t: number, keep?: (c: Change) => boolean): ReadinessWindow =>
  windowOf(changes, dayKey(t), fmtDate(t).replace(/ \d{4}$/, ''), t, t, { keep });

/** The next `days` days from today, named "Next 30 days". */
export const nextWindow = (changes: Change[], today: number, days = 30, ready?: (c: Change) => boolean): ReadinessWindow =>
  windowOf(changes, `next${days}`, `Next ${days} days`, today, today + days * DAY, { ready });

/** "32 changes · 33 of 128 steps" */
export function stepsLine(w: ReadinessWindow): string {
  const open = w.notReadyN < w.n ? `, ${w.notReadyN} not ready` : '';
  return `${w.n} ${w.n === 1 ? 'change' : 'changes'}${open} · ${w.done} of ${w.total} steps`;
}

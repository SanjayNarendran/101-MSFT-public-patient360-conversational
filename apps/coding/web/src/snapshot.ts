// The published snapshot: the command center as a Fabric App with no app server. Built with VITE_DATA=fixtures and
// VITE_SNAPSHOT_LABEL (apps/coding/fabric-app), it reads the answers saved from the app server just before the build.
// The demo's steps (Approve, Approve as coding supervisor, Send, Withdraw) run in the reader's browser and are kept
// there, per browser and per snapshot, until "Reset the demo".

/** "15 Dec 2026 23:30 ET", when this build is the published snapshot; empty otherwise. */
export const SNAPSHOT_LABEL = String(import.meta.env.VITE_SNAPSHOT_LABEL ?? '');
export const isSnapshot = (): boolean => SNAPSHOT_LABEL !== '';

const KEY = `ccc.snapshot.steps.${SNAPSHOT_LABEL}`;

/** What a step changes on an action, kept between visits. */
export type SavedStep = Record<string, unknown>;

export function savedSteps(): Record<string, SavedStep> {
  if (!isSnapshot()) return {};
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? '{}') as unknown;
    return v && typeof v === 'object' ? (v as Record<string, SavedStep>) : {};
  } catch {
    return {};
  }
}

export function saveStep(id: string, step: SavedStep): void {
  if (!isSnapshot()) return;
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...savedSteps(), [id]: step }));
  } catch { /* storage full or blocked: the step still shows until the page reloads */ }
}

/** Forget this browser's steps and start the demo again from the snapshot. */
export function resetDemo(): void {
  try { localStorage.removeItem(KEY); } catch { /* nothing kept */ }
  location.reload();
}

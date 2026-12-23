// Keyboard shortcuts. The app's own: D switches the theme, Space plays the view's demo, ? opens help, Esc closes the
// panel. Views add theirs while they are on screen; the help sheet lists both. Letters never fire while typing.

import { typing } from './dom';

export interface KeyBinding {
  /** KeyboardEvent.key: 'd', ' ', '?', 'Escape', 'ArrowRight', 'L'. Letters match either case. */
  key: string;
  /** What it does, for the help sheet: "Switch Light and Dark". */
  label: string;
  /** Return false when there is nothing to do: the key goes on to the next binding. */
  run: (e: KeyboardEvent) => unknown;
}

const app: KeyBinding[] = [];
let view: KeyBinding[] = [];

const same = (b: KeyBinding, k: string) => b.key === k || (b.key.length === 1 && /[a-z]/i.test(b.key) && b.key.toLowerCase() === k.toLowerCase());

export const keys = {
  /** The app's own keys (the shell registers these once). */
  app(b: KeyBinding): void { app.push(b); },
  /** A view's keys, removed by the returned function or when the view goes. */
  view(bs: KeyBinding[]): () => void {
    view.push(...bs);
    return () => { view = view.filter((x) => !bs.includes(x)); };
  },
  clearView(): void { view = []; },
  list(): { app: KeyBinding[]; view: KeyBinding[] } { return { app: [...app], view: [...view] }; },
};

/** Label for a key in the help sheet. */
export function keyName(k: string): string {
  return k === ' ' ? 'Space' : k === 'Escape' ? 'Esc' : k === 'ArrowLeft' ? '←' : k === 'ArrowRight' ? '→' : k === 'ArrowUp' ? '↑' : k === 'ArrowDown' ? '↓' : k.length === 1 ? k.toUpperCase() : k;
}

export function installKeys(): () => void {
  const fn = (e: KeyboardEvent) => {
    if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || e.isComposing) return;
    if (typing(e)) { if (e.key === 'Escape') (e.target as HTMLElement).blur(); return; }
    // A view's keys come before the app's, except Esc, which closes what is on top first: the shell's popovers, help and
    // panel (the app's binding), then whatever the view keeps open.
    const order = e.key === 'Escape' ? [...app, ...view] : [...view, ...app];
    for (const b of order) {
      if (!same(b, e.key) || b.run(e) === false) continue;
      e.preventDefault();
      return;
    }
  };
  window.addEventListener('keydown', fn);
  return () => window.removeEventListener('keydown', fn);
}

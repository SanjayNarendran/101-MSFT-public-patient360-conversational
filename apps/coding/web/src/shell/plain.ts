// The plain shell: Patient 360's header (the wordmark, the four pages, a Simulated tag, Light and Dark) over a page that
// scrolls. The router shows it for views defined with plain: true and hands them ctx.page; the old stage shell stays for
// the retired milestone 1 views, reachable by their links only.

import { h, setTheme, theme, onTheme, syn, plainSeg, type Theme } from '../kit';
import type { ApiState } from '../api';
import { isSnapshot, resetDemo, SNAPSHOT_LABEL } from '../snapshot';

export const PLAIN_TABS = [
  { id: 'overview', label: 'Overview', title: 'Where things stand' },
  { id: 'changes', label: 'Changes', title: 'Every source that changes codes and rules, and how ready we are' },
  { id: 'worklist', label: 'Worklist', title: 'The code mismatches on the demo patients, as a work queue' },
  { id: 'about', label: 'About', title: 'What this application is and where its data comes from' },
] as const;

export class PlainShell {
  readonly root: HTMLElement;
  /** The page a plain view fills; emptied between views. */
  readonly page: HTMLElement;
  private scroller: HTMLElement;
  private tabs = new Map<string, HTMLAnchorElement>();
  private dataNote: HTMLElement;

  constructor() {
    const nav = h('nav', { class: 'pl-nav', 'aria-label': 'Pages' }, PLAIN_TABS.map((t) => {
      const a = h('a', { class: 'pl-tab', href: `#/${t.id}`, title: t.title, 'data-id': t.id }, t.label);
      this.tabs.set(t.id, a);
      return a;
    }));
    const themes = plainSeg<Theme>([{ value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }], theme(), (t) => setTheme(t), 'Colour theme');
    onTheme((t) => themes.set(t));
    this.dataNote = h('span', { class: 'pl-mono pl-faint' });
    // The published snapshot: when it was taken, and a way to start the demo's steps again in this browser.
    const reset = isSnapshot()
      ? h('a', { class: 'pl-link pl-reset', href: '#', title: 'Undo the approvals and sends made in this browser' }, 'Reset the demo')
      : null;
    reset?.addEventListener('click', (e) => { e.preventDefault(); resetDemo(); });
    this.page = h('main', { class: 'pl-page' });
    this.scroller = h('div', { class: 'pl-scroll' }, this.page);
    this.root = h('div', { class: 'pl-app', hidden: true },
      h('header', { class: 'pl-head' },
        h('a', { class: 'pl-word', href: '#/overview' }, 'Coding command center'),
        nav,
        h('div', { class: 'pl-head-end' }, this.dataNote, reset, syn('Simulated patients and claims'), themes.el)),
      this.scroller);
    document.body.append(this.root);
  }

  /** Show this shell (a plain view is mounting) or hide it (an old view is). */
  show(on: boolean): void {
    this.root.hidden = !on;
    document.documentElement.classList.toggle('plain', on);
  }

  get shown(): boolean { return !this.root.hidden; }

  setActive(id: string): void {
    for (const [k, a] of this.tabs) {
      if (k === id) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    }
  }

  /** Where the data comes from, in the header's corner. */
  setData(s: ApiState): void {
    this.dataNote.textContent = isSnapshot() ? `Snapshot ${SNAPSHOT_LABEL}`
      : s.mode !== 'live' ? 'fixture data' : s.fixtureUsed ? `live · ${location.host} · some fixtures` : `live · ${location.host}`;
    this.dataNote.title = isSnapshot() ? 'The command center as it stood at this time. Every action is simulated.' : s.detail ?? '';
  }

  reset(): void {
    this.page.replaceChildren();
    this.scroller.scrollTop = 0;
  }

  /** Scroll the page so an element shows near the top. */
  reveal(el: HTMLElement): void {
    const top = el.getBoundingClientRect().top - this.scroller.getBoundingClientRect().top + this.scroller.scrollTop - 72;
    this.scroller.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
  }
}

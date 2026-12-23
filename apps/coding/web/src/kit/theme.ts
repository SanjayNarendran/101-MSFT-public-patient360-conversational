// Light and Dark. Light is the default (Patient 360's); ?theme=light|dark wins over the saved choice; D toggles.

export type Theme = 'dark' | 'light';
const KEY = 'ccc.theme';

export function theme(): Theme {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

export function initTheme(): Theme {
  const q = new URLSearchParams(location.search).get('theme');
  let saved: string | null = null;
  try { saved = localStorage.getItem(KEY); } catch { saved = null; }
  const t: Theme = q === 'light' || q === 'dark' ? q : saved === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = t;
  return t;
}

export function setTheme(t: Theme, persist = true): void {
  if (theme() === t && document.documentElement.dataset.theme) return;
  document.documentElement.dataset.theme = t;
  if (persist) { try { localStorage.setItem(KEY, t); } catch { /* private mode */ } }
  window.dispatchEvent(new CustomEvent<Theme>('themechange', { detail: t }));
}

export function toggleTheme(): Theme {
  const t: Theme = theme() === 'dark' ? 'light' : 'dark';
  setTheme(t);
  return t;
}

export function onTheme(fn: (t: Theme) => void): () => void {
  const h = (e: Event) => fn((e as CustomEvent<Theme>).detail);
  window.addEventListener('themechange', h);
  return () => window.removeEventListener('themechange', h);
}

/** A CSS custom property as resolved on an element (the element's own theme applies, so nested themes work). */
export function css(name: string, el: Element = document.documentElement): string {
  return getComputedStyle(el).getPropertyValue(name).trim();
}

export interface Palette {
  bg: string; surface2: string; surface3: string; text: string; text2: string; muted: string; faint: string;
  border: string; borderStrong: string; grid: string; accent: string; accentSoft: string; blue: string; blueSoft: string;
  neutral: string; neutralMid: string; ok: string; warn: string; fail: string; info: string; idle: string; panel: string;
}

/** Every colour a canvas needs, resolved for the theme that applies at `el`. Call again after a theme change. */
export function palette(el: Element = document.documentElement): Palette {
  const cs = getComputedStyle(el);
  const c = (n: string) => cs.getPropertyValue(n).trim();
  return {
    bg: c('--bg'), surface2: c('--surface-2'), surface3: c('--surface-3'), text: c('--text'), text2: c('--text-2'), muted: c('--muted'),
    faint: c('--faint'), border: c('--border'), borderStrong: c('--border-strong'), grid: c('--grid'), accent: c('--accent'),
    accentSoft: c('--accent-soft'), blue: c('--blue'), blueSoft: c('--blue-soft'), neutral: c('--neutral'), neutralMid: c('--neutral-mid'),
    ok: c('--st-ok'), warn: c('--st-warn'), fail: c('--st-fail'), info: c('--st-info'), idle: c('--st-idle'), panel: c('--panel'),
  };
}

/** Pixels for n root ems (the root scales with the screen: 15 px at 1920 px wide). */
export function rem(n = 1): number {
  return n * (parseFloat(getComputedStyle(document.documentElement).fontSize) || 15);
}

/** Canvas font strings at the type scale, in pixels for the current root size. */
export function fonts() {
  const r = rem(1) / 15;
  const px = (v: number) => `${(v * r).toFixed(2)}px`;
  return {
    label: `400 ${px(11)} "Fira Mono"`,
    labelSans: `400 ${px(12)} "Fira Sans"`,
    small: `400 ${px(13)} "Fira Sans"`,
    smallMedium: `500 ${px(13)} "Fira Sans"`,
    body: `400 ${px(15)} "Fira Sans"`,
    title: `600 ${px(18)} "Fira Sans Condensed"`,
    pill: `400 ${px(11.5)} "Fira Mono"`,
    figure: `600 ${px(45)} "Fira Sans Condensed"`,
    scale: r,
  };
}

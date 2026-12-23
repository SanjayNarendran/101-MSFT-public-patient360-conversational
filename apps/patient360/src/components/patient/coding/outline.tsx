/**
 * The Coding tab's outline: episodes (cards with a header bar), their numbered sections (1 to 4, header bands), and
 * open and closed state for everything in them (rows, issue rows, technical details). Headers are buttons with
 * aria-expanded; a closed body stays in the page, hidden, so links into it still find their place. Open and closed are
 * remembered per patient in localStorage, with Expand all and Collapse all for the patient's whole outline.
 */
import { ChevronRight } from 'lucide-react';
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

const STORE = 'p360.coding.outline';

type Bulk = 'open' | 'closed';

interface Saved {
  /** `<patient>|<key>`: open or closed as the person left it. */
  map: Record<string, boolean>;
  /** The patient's last Expand all or Collapse all, for everything not set since. */
  bulk: Record<string, Bulk>;
}

function load(): Saved {
  try {
    const s = JSON.parse(localStorage.getItem(STORE) ?? 'null') as Partial<Saved> | null;
    if (s && typeof s === 'object') return { map: s.map ?? {}, bulk: s.bulk ?? {} };
  } catch {
    // A value that doesn't parse starts over.
  }
  return { map: {}, bulk: {} };
}

interface Outline {
  isOpen: (key: string, def: boolean, bulkable: boolean) => boolean;
  set: (key: string, open: boolean) => void;
  /** Opens these keys (the path to a linked issue or encounter). */
  reveal: (keys: string[]) => void;
  all: (open: boolean) => void;
}

const OutlineContext = createContext<Outline | null>(null);

/** One patient's outline state. */
export function OutlineProvider({ scope, children }: { scope: string; children: ReactNode }) {
  const [saved, setSaved] = useState<Saved>(load);
  useEffect(() => {
    try {
      localStorage.setItem(STORE, JSON.stringify(saved));
    } catch {
      // Private windows may refuse; the outline still works for the visit.
    }
  }, [saved]);
  const value = useMemo<Outline>(() => {
    const k = (key: string) => `${scope}|${key}`;
    return {
      isOpen: (key, def, bulkable) => {
        const v = saved.map[k(key)];
        if (v !== undefined) return v;
        const bulk = saved.bulk[scope];
        return bulkable && bulk ? bulk === 'open' : def;
      },
      set: (key, open) => setSaved((s) => ({ ...s, map: { ...s.map, [k(key)]: open } })),
      reveal: (keys) => setSaved((s) => (keys.every((key) => s.map[k(key)] === true) ? s : { ...s, map: { ...s.map, ...Object.fromEntries(keys.map((key) => [k(key), true])) } })),
      all: (open) =>
        setSaved((s) => ({
          map: Object.fromEntries(Object.entries(s.map).filter(([key]) => !key.startsWith(`${scope}|`))),
          bulk: { ...s.bulk, [scope]: open ? 'open' : 'closed' },
        })),
    };
  }, [saved, scope]);
  return <OutlineContext.Provider value={value}>{children}</OutlineContext.Provider>;
}

export function useOutline(): Outline | null {
  return useContext(OutlineContext);
}

/** Open or closed, as remembered; `bulkable` parts follow Expand all and Collapse all (technical details don't). */
export function useOpen(key: string, def: boolean, bulkable = true): [boolean, (open: boolean) => void] {
  const outline = useContext(OutlineContext);
  const [local, setLocal] = useState(def);
  const set = useCallback((open: boolean) => (outline ? outline.set(key, open) : setLocal(open)), [outline, key]);
  return [outline ? outline.isOpen(key, def, bulkable) : local, set];
}

/** Several parts opened and closed together (a code row's issues), each remembered on its own. */
export function useOpenAll(keys: string[], def: boolean): [boolean[], (open: boolean) => void] {
  const outline = useContext(OutlineContext);
  const [local, setLocal] = useState<Record<string, boolean>>({});
  const id = keys.join('\n');
  const set = useCallback(
    (open: boolean) => {
      const list = id.split('\n');
      if (outline) list.forEach((key) => outline.set(key, open));
      else setLocal((m) => ({ ...m, ...Object.fromEntries(list.map((key) => [key, open])) }));
    },
    [outline, id]
  );
  return [keys.map((key) => (outline ? outline.isOpen(key, def, true) : (local[key] ?? def))), set];
}

const domId = (key: string) => `cd-o-${key.replace(/[^A-Za-z0-9_-]/g, '-')}`;

function Chevron({ open, size = 15 }: { open: boolean; size?: number }) {
  return <ChevronRight size={size} strokeWidth={2} className={`cd-o-chev${open ? ' open' : ''}`} aria-hidden />;
}

/**
 * An episode: a bordered panel whose header bar names it and counts its issues; `extra` sits under the bar's toggle
 * (a link to the linked record), outside the button.
 */
export function EpisodePanel({ id, head, extra, def = true, anchor, children }: { id: string; head: ReactNode; extra?: ReactNode; def?: boolean; anchor?: string; children: ReactNode }) {
  const [open, setOpen] = useOpen(id, def);
  const body = domId(id);
  return (
    <section className={`cd-ep${open ? ' open' : ''}`} id={anchor} aria-label="Episode">
      <div className="cd-ep-bar">
        <button type="button" className="cd-ep-toggle" aria-expanded={open} aria-controls={body} onClick={() => setOpen(!open)}>
          <Chevron open={open} size={18} />
          <span className="cd-ep-main">{head}</span>
          <span className="cd-ep-act">{open ? 'Hide' : 'Show'}</span>
        </button>
        {extra && <div className="cd-ep-extra">{extra}</div>}
      </div>
      <div id={body} className="cd-ep-body" role="region" aria-label="Episode details" hidden={!open}>
        {children}
      </div>
    </section>
  );
}

/** A numbered section of an episode: a header band with its number, title, count and Hide or Show. */
export function Section({ id, n, title, note, def = true, children }: { id: string; n: string; title: string; note?: ReactNode; def?: boolean; children: ReactNode }) {
  const [open, setOpen] = useOpen(id, def);
  const body = domId(id);
  return (
    <section className={`cd-sec2${open ? ' open' : ''}`} aria-label={title}>
      <button type="button" className="cd-sec2-head" aria-expanded={open} aria-controls={body} onClick={() => setOpen(!open)}>
        <span className="cd-sec2-n">{n}</span>
        <span className="cd-sec2-title">{title}</span>
        {note && <span className="cd-sec2-note">{note}</span>}
        <span className="cd-sec2-act">
          {open ? 'Hide' : 'Show'}
          <Chevron open={open} size={14} />
        </span>
      </button>
      <div id={body} className="cd-sec2-body" role="region" aria-label={title} hidden={!open}>
        {children}
      </div>
    </section>
  );
}

/** Expand all and Collapse all, for the patient's whole outline. */
export function ExpandCollapse() {
  const outline = useOutline();
  if (!outline) return null;
  return (
    <span className="cd-o-all">
      <button type="button" className="chap-act" onClick={() => outline.all(true)}>
        Expand all
      </button>
      <span className="t-faint" aria-hidden>
        ·
      </span>
      <button type="button" className="chap-act" onClick={() => outline.all(false)}>
        Collapse all
      </button>
    </span>
  );
}

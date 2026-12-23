// The clinic visit, transcript first: what was said in the room against what the draft note says. Turns appear as the
// playhead reaches them; lines join each quote to the note statement it contradicts or that leaves it out. The questions
// to the physician wait at the foot until their time comes. No code ever comes from the recording.

import { fmtTime, h, ringOnce, s, toMs } from '../../kit';
import type { EncounterDetail, Note } from '../../api';
import { markedText, unwrap, wallDay } from './panel';
import { conflictFindings, spanClass, TYPE_WORDS, turnsOf, words, X, type TurnX } from './model';

interface Pair { finding: string; turn: HTMLElement; from: HTMLElement | null; marks: HTMLElement[] }

/** The numbered problems under a note's assessment heading, by their first words ("1. Essential hypertension."). */
export function assessmentItems(text: string): string[] {
  const at = text.search(/^\s*assessment\b.*$/im);
  if (at < 0) return [];
  const out: string[] = [];
  for (const line of text.slice(at).split('\n').slice(1)) {
    const m = /^\s*\d+\.\s+([^.\n]+)/.exec(line);
    if (m) out.push(m[1]!.trim().replace(/^\w/, (c) => c.toLowerCase()));
  }
  return out;
}

// What a recorded quote's question is about, as the server's query names it ("missing", "conflict")
const QUERY_KIND: Record<string, string> = { missing: 'Not in the draft note', conflict: 'The draft note says otherwise' };

function spanTitle(e: EncounterDetail, findingIds: string[]): string {
  const qs = (X(e).queries ?? []) as { finding_id?: string; query_id: string; kind?: string }[];
  for (const fid of findingIds) {
    const f = e.findings.find((x) => x.finding_id === fid);
    const viaAction = e.actions.find((a) => f?.action_ids?.includes(a.action_id) && (a.payload as { query_id?: string })?.query_id);
    const q = qs.find((x) => x.finding_id === fid || x.query_id === (viaAction?.payload as { query_id?: string } | undefined)?.query_id);
    if (q?.kind && QUERY_KIND[q.kind]) return QUERY_KIND[q.kind]!;
    if (f) return TYPE_WORDS[f.type] ?? words(f.type);
  }
  return '';
}

export class Conversation {
  readonly el: HTMLElement;
  private turns: { t: number; el: HTMLElement; key: boolean }[] = [];
  private svg: SVGSVGElement;
  private pairs: Pair[] = [];
  private qs: { t: number; el: HTMLElement }[] = [];
  private shownKey = new Set<HTMLElement>();
  private raf = 0;
  private ro: ResizeObserver;

  private right: HTMLElement;
  private left: HTMLElement;

  constructor(e: EncounterDetail, private opts: { onFinding(id: string): void; onTurn(): void; answers?: Map<string, string> }) {
    const t = e.lanes.transcripts[0]!;
    const conflicts = conflictFindings(e);
    const nx = (n: Note) => n as Note & { status?: string; csn?: string };
    const draft = e.lanes.notes.find((n) => nx(n).status === 'unsigned') ?? e.lanes.notes.find((n) => nx(n).csn === e.csn && n.kind === 'clinic');
    const key = (u: TurnX) => (u.spans ?? []).some((x) => x.finding_ids.length);
    const all = turnsOf(t);
    // The turns that matter and the one before each, so a quote keeps its question
    const keep = new Set<number>();
    all.forEach((u, i) => { if (key(u)) { keep.add(i); if (i > 0) keep.add(i - 1); } });
    const left = h('ol', { class: 'cv-turns' });
    let gap = false;
    all.forEach((u, i) => {
      if (!keep.has(i)) { if (!gap) { left.append(h('li', { class: 'cv-gap' }, '…')); gap = true; } return; }
      gap = false;
      // A quote the note contradicts reads as a conflict; one the note leaves out is an indicator for a question
      const spans = (u.spans ?? []).map((x) => ({ start: x.start, end: x.end, id: x.span_id, findings: x.finding_ids,
        cls: x.finding_ids.some((f) => conflicts.has(f)) ? 'sp conf' : 'sp i', title: spanTitle(e, x.finding_ids) }));
      const li = h('li', { class: `cv-turn r-${u.role}${key(u) ? ' kt' : ''}` },
        h('span', { class: 'mono t' }, fmtTime(toMs(u.ts))), h('span', { class: 'who' }, u.role === 'physician' ? 'Physician' : u.role === 'patient' ? 'Patient' : u.speaker),
        markedText(u.text, spans));
      left.append(li);
      this.turns.push({ t: toMs(u.ts), el: li, key: key(u) });
      for (const sp of u.spans ?? []) for (const f of sp.finding_ids) {
        if (!conflicts.has(f)) continue;
        this.pairs.push({ finding: f, turn: li, from: li.querySelector<HTMLElement>(`mark[data-span="${CSS.escape(sp.span_id)}"]`), marks: [] });
      }
    });
    const right = h('div', { class: 'cv-note' });
    if (draft) {
      // A draft the physician signed with her answers today (the visit was earlier) says so; else when it was signed
      const signed = !draft.signed_ts ? ' · not signed' : draft.signed_ts.slice(0, 10) === wallDay() && draft.signed_ts.slice(0, 10) !== e.admit_ts.slice(0, 10)
        ? ' · signed today, with the answers' : ` · signed ${fmtTime(toMs(draft.signed_ts))}`;
      right.append(h('div', { class: 'cv-nh' }, h('b', null, draft.title), h('span', { class: 'faint' }, signed)));
      for (const block of noteBlocks(draft, conflicts)) right.append(block);
    }
    for (const p of this.pairs) p.marks = [...right.querySelectorAll<HTMLElement>(`mark[data-f~="${p.finding}"]`)];
    const queries = X(e).queries ?? [];
    const foot = h('div', { class: 'cv-q' }, queries.map((q) => {
      const el = h('button', { type: 'button', class: 'cv-qc', 'data-query': q.query_id },
        h('span', { class: 'eyebrow' }, `Question · ${q.format === 'multiple_choice' ? 'multiple choice' : 'open-ended'} · ${q.drafted_ts ? fmtTime(toMs(q.drafted_ts)) : ''}`),
        h('b', null, ((t) => t.charAt(0).toUpperCase() + t.slice(1))(q.title.replace(/^(CDI )?provider query - /i, ''))),
        // Once answered, the option the physician chose is checked
        q.options.length ? h('span', { class: 'o' }, q.options.slice(0, 6).flatMap((o, i) => {
          const on = opts.answers?.get(q.query_id) === o;
          return [i ? ' · ' : '', on ? h('b', { class: 'on', title: 'The answer' }, h('span', { class: 'ck', 'aria-hidden': 'true' }), o) : o];
        })) : h('span', { class: 'o ask' }, opts.answers?.get(q.query_id) ?? q.question));
      const f = e.findings.find((x) => (x.action_ids ?? []).some((a) => (e.actions.find((y) => y.action_id === a)?.payload as { query_id?: string } | undefined)?.query_id === q.query_id));
      el.addEventListener('click', () => { if (f) opts.onFinding(f.finding_id); });
      this.qs.push({ t: q.drafted_ts ? toMs(q.drafted_ts) : Infinity, el });
      return el;
    }));
    // The draft's assessment in its own words, and when the questions are due, as the actions carry it
    const listed = draft ? assessmentItems(draft.text) : [];
    const before = (e.actions.find((a) => a.kind === 'cdi_query')?.payload as { deliver_before?: string } | undefined)?.deliver_before ?? '';
    this.svg = s('svg', { class: 'cv-lines', 'aria-hidden': 'true' });
    this.el = h('section', { class: 'cv', 'aria-label': 'The conversation against the draft note' },
      h('div', { class: 'cv-head' },
        h('div', null, h('span', { class: 'cv-t' }, 'In the room'), h('span', { class: 'faint' }, ` · recorded ${fmtTime(toMs(t.ts_start))} to ${fmtTime(toMs(t.ts_end))}`)),
        h('div', null, h('span', { class: 'cv-t' }, 'In the draft note'), h('span', { class: 'faint' }, listed.length ? ` · the assessment lists ${listed.join(' and ')}` : ''))),
      h('div', { class: 'cv-cols' }, left, right, this.svg), foot,
      h('div', { class: 'cv-rule' }, `The recording never becomes a code by itself; it can start a question to the physician${before ? `, before ${before}` : ''}.`));
    this.left = left;
    this.right = right;
    this.ro = new ResizeObserver(() => this.lines());
    this.ro.observe(this.el);
    left.addEventListener('scroll', () => this.lines(), { passive: true });
    right.addEventListener('scroll', () => this.lines(), { passive: true });
  }

  at(tp: number, ring = false): void {
    let latest: HTMLElement | null = null;
    for (const x of this.turns) {
      const on = x.t <= tp;
      x.el.classList.toggle('future', !on);
      if (on) latest = x.el;
      if (on && x.key && !this.shownKey.has(x.el)) {
        this.shownKey.add(x.el);
        if (ring) void ringOnce(x.el, { color: 'accent', spread: 8 });
        this.showMarkFor(x.el);
      }
      if (!on) this.shownKey.delete(x.el);
    }
    for (const q of this.qs) {
      const on = q.t <= tp;
      if (on && q.el.classList.contains('future') && ring) void ringOnce(q.el, { color: 'blue', spread: 8 });
      q.el.classList.toggle('future', !on);
    }
    if (latest && ring) {
      const list = latest.parentElement!;
      const r = latest.getBoundingClientRect(), lr = list.getBoundingClientRect();
      if (r.bottom > lr.bottom || r.top < lr.top) list.scrollTo({ top: latest.offsetTop - list.clientHeight * 0.45, behavior: 'smooth' });
      this.opts.onTurn();
    }
    this.lines();
  }

  /** Bring the note statement a quote is set against into view in the note column (the note scrolls, never the stage). */
  private showMarkFor(turn: HTMLElement): void {
    const m = this.pairs.find((p) => p.turn === turn)?.marks[0];
    if (!m) return;
    const r = m.getBoundingClientRect(), b = this.right.getBoundingClientRect();
    if (r.top >= b.top + 8 && r.bottom <= b.bottom - 8) return;
    // The block the statement sits in starts at the top of the column (its heading whole, no line cut in half)
    const blk = m.closest<HTMLElement>('.cv-blk');
    const top = blk ? blk.getBoundingClientRect().top - b.top + this.right.scrollTop - 4 : this.right.scrollTop + r.top - b.top - this.right.clientHeight * 0.4;
    this.right.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
  }

  question(i = 0): HTMLElement | null { return this.qs[i]?.el ?? null; }
  keyTurn(): HTMLElement | null { return this.turns.find((x) => x.key)?.el ?? null; }

  /** Lines through the gap between the columns: from the quote's line at the transcript's edge to the statement's line
   *  at the note's edge, never across either text; the layer clips them to the columns. */
  private lines(): void {
    cancelAnimationFrame(this.raf);
    this.raf = requestAnimationFrame(() => {
      const box = this.svg.getBoundingClientRect();
      const lb = this.left.getBoundingClientRect(), rb = this.right.getBoundingClientRect();
      this.svg.replaceChildren();
      const xl = lb.right - box.left + 6, xr = rb.left - box.left - 6;
      if (xr - xl < 24) return;
      for (const p of this.pairs) {
        if (p.turn.classList.contains('future')) continue;
        const a = (p.from ?? p.turn).getBoundingClientRect();
        for (const m of p.marks) {
          const b = m.getBoundingClientRect();
          if (b.bottom < rb.top || b.top > rb.bottom || a.bottom < lb.top || a.top > lb.bottom) continue;
          const y1 = a.top + a.height / 2 - box.top, y2 = b.top + b.height / 2 - box.top;
          const mx = (xl + xr) / 2;
          this.svg.append(s('path', { d: `M${xl} ${y1} C${mx} ${y1} ${mx} ${y2} ${xr} ${y2}`, class: 'cv-l' }));
          this.svg.append(s('circle', { cx: xl, cy: y1, r: 2.5, class: 'cv-d' }), s('circle', { cx: xr, cy: y2, r: 2.5, class: 'cv-d' }));
        }
      }
    });
  }

  destroy(): void { this.ro.disconnect(); cancelAnimationFrame(this.raf); }
}

/** The draft note's lines that carry spans, in note order, with a little context; a section heading shows once. */
function noteBlocks(n: Note, conflicts: Set<string>): HTMLElement[] {
  const text = unwrap(n.text);
  let lastHead: string | undefined;
  const spans = [...n.spans].sort((a, b) => a.start - b.start);
  const out: HTMLElement[] = [];
  const seen = new Set<number>();
  for (const sp of spans) {
    const a = text.lastIndexOf('\n', sp.start - 1) + 1;
    let b = text.indexOf('\n', sp.end);
    if (b < 0) b = text.length;
    if (seen.has(a)) continue;
    seen.add(a);
    const inLine = spans.filter((x) => x.start >= a && x.end <= b + 1);
    const el = markedText(text.slice(a, b), inLine.map((x) => {
      const cls = spanClass(conflicts, { kind: (x as { kind?: string }).kind, assertion: x.assertion, finding_ids: x.finding_ids });
      return { start: x.start - a, end: Math.min(x.end, b) - a, id: x.span_id, findings: x.finding_ids, cls,
        title: cls === 'sp conf' ? 'Disagrees with the recording' : cls === 'sp neg' ? 'Pertinent negative' : 'Provider statement' };
    }));
    el.classList.add('cv-line');
    for (const m of el.querySelectorAll<HTMLElement>('mark')) {
      const sp2 = inLine.find((x) => x.span_id === m.dataset.span);
      if (sp2) m.dataset.f = sp2.finding_ids.join(' ');
    }
    // The section heading the line sits under: the last all-capitals line above it
    const heads = [...text.slice(0, a).matchAll(/^([A-Z][A-Z &/]{3,})$/gm)];
    const head = heads[heads.length - 1]?.[1];
    const showHead = !!head && head !== lastHead;
    lastHead = head;
    out.push(h('div', { class: 'cv-blk' }, showHead ? h('span', { class: 'eyebrow' }, head!.toLowerCase()) : null, el));
  }
  return out;
}

import { useLayoutEffect, useMemo, useRef, type ReactNode } from 'react';

import type { CodingBundle, CodingEpisode, CodingFinding, CodingNote, CodingResult, CodingTranscript } from '@/components/patient/coding/types';
import { citationFocus, fmtRange, fmtWhen, LANES, quoteRange, resultName, resultUnit, sameMed, softWrap, turnQuote, wall, type Focus, type Lane } from '@/lib/codingView';

/** What the episode's findings cite, to mark in the readers: note spans, transcript turns and result rows. */
export interface Cited {
  spans: Map<string, { start: number | null; end: number | null; quote: string | null }[]>;
  turns: Map<string, Map<number, string[]>>;
  ids: Set<string>;
}

export function citedIndex(findings: CodingFinding[]): Cited {
  const spans = new Map<string, { start: number | null; end: number | null; quote: string | null }[]>();
  const turns = new Map<string, Map<number, string[]>>();
  const ids = new Set<string>();
  for (const f of findings) {
    for (const cit of f.citations) {
      const r = citationFocus(cit);
      if (!r || !('focus' in r)) continue;
      const fo = r.focus;
      if (!fo.id) continue;
      ids.add(fo.id);
      if (fo.lane === 'notes') spans.set(fo.id, [...(spans.get(fo.id) ?? []), { start: fo.start ?? null, end: fo.end ?? null, quote: fo.quote ?? null }]);
      if (fo.lane === 'transcripts' && typeof fo.turn === 'number') {
        const m = turns.get(fo.id) ?? new Map<number, string[]>();
        m.set(fo.turn, [...(m.get(fo.turn) ?? []), fo.quote ?? '']);
        turns.set(fo.id, m);
      }
    }
  }
  return { spans, turns, ids };
}

const ROLE: Record<string, string> = { physician: 'physician', clinician: 'clinician', patient: 'patient', family: 'family', nurse: 'nurse', midwife: 'midwife' };

/** Marks ranges in a text: faint for every cited span, strong for the one opened. */
function Marked({ text, ranges, strong }: { text: string; ranges: [number, number][]; strong: [number, number] | null }) {
  const all = [...ranges.map((r) => ({ r, on: false })), ...(strong ? [{ r: strong, on: true }] : [])]
    .filter(({ r }) => r[1] > r[0])
    .sort((a, z) => a.r[0] - z.r[0] || Number(z.on) - Number(a.on));
  const out: ReactNode[] = [];
  let at = 0;
  for (const { r, on } of all) {
    const s = Math.max(r[0], at);
    if (s >= r[1]) {
      // Overlaps a span already drawn; draw the strong one over it when it starts inside.
      continue;
    }
    if (s > at) out.push(text.slice(at, s));
    out.push(
      <mark key={`${r[0]}-${r[1]}-${on}`} className={on ? 'on' : undefined} data-on={on ? '1' : undefined}>
        {text.slice(s, r[1])}
      </mark>
    );
    at = r[1];
  }
  out.push(text.slice(at));
  return <>{out}</>;
}

function NoteView({ note, cited, focus, episodeCsns }: { note: CodingNote; cited: Cited; focus: Focus | null; episodeCsns: Set<string> }) {
  const ranges = (cited.spans.get(note.note_id) ?? [])
    .map((s) => quoteRange(note.text, s.start, s.end, s.quote))
    .filter((r): r is [number, number] => !!r);
  const strong = focus && focus.lane === 'notes' && focus.id === note.note_id ? quoteRange(note.text, focus.start, focus.end, focus.quote) : null;
  return (
    <div>
      <div className="cd-doc-meta">
        <div className="text-[14px] font-medium" style={{ color: 'var(--ink)' }}>
          {note.title}
        </div>
        {[note.author, note.author_role].filter(Boolean).join(', ')}
        {' · '}
        {note.signed ? `signed ${fmtWhen(note.signed, true)}` : 'draft, not signed'}
        {' · '}
        <span className="cd-id">CSN {note.csn}</span>
        {!episodeCsns.has(note.csn) && <span> · from an earlier encounter</span>}
        {!note.signed && <div className="mt-1">A draft is a clinical indicator only: codes come from signed provider notes.</div>}
      </div>
      <div className="cd-doc">
        <Marked text={softWrap(note.text)} ranges={ranges} strong={strong} />
      </div>
    </div>
  );
}

function TranscriptView({ t, cited, focus }: { t: CodingTranscript; cited: Cited; focus: Focus | null }) {
  const citedTurns = cited.turns.get(t.transcript_id);
  const open = focus && focus.lane === 'transcripts' && focus.id === t.transcript_id ? focus : null;
  return (
    <div>
      <div className="cd-doc-meta">
        <div className="text-[14px] font-medium" style={{ color: 'var(--ink)' }}>
          {t.title}
        </div>
        {fmtRange(t.start, t.end)}, {fmtWhen(t.start).split(' ').pop()} to {fmtWhen(t.end).split(' ').pop()} · {t.turns.length} turns ·{' '}
        <span className="cd-id">CSN {t.csn}</span>
        <div>{t.speakers.map((s) => `${s.name}${s.role ? ` (${s.role})` : ''}`).join(', ')}</div>
        <div className="mt-1">
          Ambient recording, Simulated. A recording is a clinical indicator: it can start a question to the physician, and
          codes come only from the signed note.
        </div>
      </div>
      <div className="cd-turns">
        {t.turns.map((u, i) => {
          const quotes = citedTurns?.get(u.turn) ?? [];
          const isOn = !!open && open.turn === u.turn;
          const ranges = quotes.map((q) => turnQuote(u.text, q)).filter((r): r is [number, number] => !!r);
          const strong = isOn ? turnQuote(u.text, open!.quote) : null;
          const pt = u.role === 'patient';
          const same = i > 0 && t.turns[i - 1].speaker === u.speaker;
          const cls = `cd-turn${pt ? ' pt' : ''}${same ? ' same' : ''}${quotes.length ? ' cited' : ''}${isOn ? ' on' : ''}`;
          return (
            <div key={u.turn} className={cls} data-on={isOn ? '1' : undefined}>
              {!same && (
                <div className={`cd-turn-who ${ROLE[u.role] ?? ''}`}>
                  {u.speaker}
                  {u.role ? <span className="t-faint font-normal">, {u.role}</span> : null}
                </div>
              )}
              <div className="cd-bub">
                <Marked text={u.text} ranges={ranges} strong={strong} />
              </div>
              <div className="cd-turn-when">
                {u.turn}
                {u.ts ? ` · ${fmtWhen(u.ts).split(' ').pop()}` : ''}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Where a row comes from, when it isn't this episode's encounters on this record: "mother's record, CSN ...". */
export type Whose = (row: { pat_id?: string | null; csn: string }) => string | null;

function groupsOf(rows: CodingResult[], focusId: string | null, cited: Cited): [string, CodingResult[]][] {
  const m = new Map<string, CodingResult[]>();
  for (const r of [...rows].sort((a, z) => (wall(a.ts) || 0) - (wall(z.ts) || 0))) m.set(resultName(r.name), [...(m.get(resultName(r.name)) ?? []), r]);
  // Groups with a cited or opened result come first.
  const hot = (list: CodingResult[]) => Number(list.some((r) => r.result_id === focusId || cited.ids.has(r.result_id)));
  return [...m.entries()].sort(([, a], [, z]) => hot(z) - hot(a));
}

function ResultTable({ rows, other, focusId, cited, whose, unitCol = true }: { rows: CodingResult[]; other: CodingResult[]; focusId: string | null; cited: Cited; whose: Whose; unitCol?: boolean }) {
  const own = useMemo(() => groupsOf(rows, focusId, cited), [rows, focusId, cited]);
  const elsewhere = useMemo(() => byPlace(other, whose).map(([label, list]) => [label, groupsOf(list, focusId, cited)] as const), [other, whose, focusId, cited]);
  return (
    <table className="tbl cd-res">
      <thead>
        <tr>
          <th>When</th>
          <th>Result</th>
          {unitCol && <th>Reference</th>}
          <th>Encounter</th>
        </tr>
      </thead>
      <tbody>
        {own.map(([name, list]) => (
          <GroupRows key={name} name={name} list={list} focusId={focusId} cited={cited} whose={whose} unitCol={unitCol} />
        ))}
        {elsewhere.map(([label, groups]) => [
          <ElsewhereRow key={label} cols={unitCol ? 4 : 3} label={label} />,
          ...groups.map(([name, list]) => <GroupRows key={`${label}:${name}`} name={name} list={list} focusId={focusId} cited={cited} whose={whose} unitCol={unitCol} />),
        ])}
      </tbody>
    </table>
  );
}

/** "Cited from an earlier encounter" or "Cited from the mother's record", over the rows that aren't this episode's. */
function elsewhereLabel(from: string | null): string {
  if (!from) return 'Cited from elsewhere';
  const where = from.split(',')[0];
  return where.startsWith('earlier') ? `Cited from an ${where}` : `Cited from the ${where}`;
}

/** Rows from elsewhere, grouped by where they come from, in order of first appearance. */
function byPlace<T extends { csn: string; pat_id?: string | null }>(rows: T[], whose: Whose): [string, T[]][] {
  const m = new Map<string, T[]>();
  for (const r of rows) {
    const label = elsewhereLabel(whose(r));
    m.set(label, [...(m.get(label) ?? []), r]);
  }
  return [...m.entries()];
}

/** The heading for row i of a list whose rows from `own` on come from elsewhere: set where a run from one place starts. */
function headAt<T extends { csn: string; pat_id?: string | null }>(rows: T[], own: number, i: number, whose: Whose): string | null {
  if (i < own) return null;
  const label = elsewhereLabel(whose(rows[i]));
  return i === own || elsewhereLabel(whose(rows[i - 1])) !== label ? label : null;
}

function ElsewhereRow({ cols, label }: { cols: number; label: string }) {
  return (
    <tr className="cd-elsewhere">
      <td colSpan={cols}>{label}</td>
    </tr>
  );
}

function GroupRows({ name, list, focusId, cited, whose, unitCol }: { name: string; list: CodingResult[]; focusId: string | null; cited: Cited; whose: Whose; unitCol: boolean }) {
  return (
    <>
      <tr className="grp">
        <td colSpan={unitCol ? 4 : 3}>
          {name}
          <span className="t-faint font-normal"> · {list.length}</span>
        </td>
      </tr>
      {list.map((r) => {
        const on = r.result_id === focusId;
        return (
          <tr key={r.result_id} className={`${on ? 'on' : ''}${cited.ids.has(r.result_id) ? ' cited' : ''}`} data-on={on ? '1' : undefined}>
            <td className="num whitespace-nowrap">{fmtWhen(r.ts)}</td>
            <td className="num">
              <span className={r.flag ? 'cd-flag' : undefined}>
                {r.value ?? '–'} {resultUnit(r.unit)}
              </span>
              {r.flag ? <span className="cd-flag"> {r.flag}</span> : null}
            </td>
            {unitCol && <td className="t-faint num">{r.ref_range ?? ''}</td>}
            <td className="t-faint whitespace-nowrap">{whose(r) ?? <span className="cd-id">CSN {r.csn}</span>}</td>
          </tr>
        );
      })}
    </>
  );
}

/**
 * The episode's evidence, readable in full: transcripts, notes, labs, vitals, medications and orders. A citation
 * opens its item here with the quote, turn or result marked and scrolled into view.
 */
export function EvidenceReader({
  c,
  ep,
  csns,
  cited,
  focus,
  onFocus,
  whose,
}: {
  c: CodingBundle;
  ep: CodingEpisode;
  /** The episode's encounters on this record. */
  csns: Set<string>;
  cited: Cited;
  focus: Focus | null;
  onFocus: (f: Focus) => void;
  whose: Whose;
}) {
  const bodyRef = useRef<HTMLDivElement>(null);
  // The episode's own evidence (what the timeline counts), then anything its findings cite from elsewhere: an earlier
  // encounter (a clinic note from last year) or the other record of a birth (the mother's transfusion).
  const ev = useMemo(() => {
    const keep = (csn: string, id: string) => csns.has(csn) || cited.ids.has(id);
    // A cited prescription (a bare ORDER_MED_ID) keeps its lines too.
    const keepMed = (csn: string, id: string) => keep(csn, id) || cited.ids.has(id.replace(/-\d+$/, ''));
    const byTs = <T extends { ts: string | null }>(xs: T[]) => xs.sort((a, z) => (wall(a.ts) || 0) - (wall(z.ts) || 0));
    const split = <T extends { csn: string; pat_id?: string | null }>(xs: T[]) => ({ own: xs.filter((x) => !whose(x)), other: xs.filter((x) => !!whose(x)) });
    return {
      notes: split(c.notes.filter((n) => keep(n.csn, n.note_id)).sort((a, z) => (wall(a.signed ?? a.service_from) || 0) - (wall(z.signed ?? z.service_from) || 0))),
      transcripts: split(c.transcripts.filter((x) => keep(x.csn, x.transcript_id)).sort((a, z) => (wall(a.start) || 0) - (wall(z.start) || 0))),
      labs: split(c.labs.filter((r) => keep(r.csn, r.result_id))),
      vitals: split(c.vitals.filter((r) => keep(r.csn, r.result_id))),
      meds: split(byTs(c.meds.filter((r) => keepMed(r.csn, r.result_id)))),
      orders: split(byTs(c.orders.filter((r) => keep(r.csn, r.result_id)))),
    };
  }, [c, csns, cited, whose]);
  const notes = [...ev.notes.own, ...ev.notes.other];
  const transcripts = [...ev.transcripts.own, ...ev.transcripts.other];
  const total = (l: Lane) => ev[l].own.length + ev[l].other.length;
  const lanes = LANES.filter((l) => total(l.id) > 0);
  const lane: Lane = focus && total(focus.lane) > 0 ? focus.lane : (lanes[0]?.id ?? 'notes');
  /** "+1 earlier" or "+1 mother's" after a tab's own count. */
  const extra = (l: Lane) => {
    const other = ev[l].other as { csn: string; pat_id?: string | null }[];
    if (!other.length) return null;
    const from = whose(other[0]) ?? '';
    return `+${other.length} ${from.startsWith('earlier') ? 'earlier' : from.split(' ')[0]}`;
  };
  const id = focus && focus.lane === lane ? focus.id : null;

  const note = lane === 'notes' ? notes.find((n) => n.note_id === id) ?? notes.find((n) => cited.spans.has(n.note_id)) ?? notes[0] : null;
  const transcript = lane === 'transcripts' ? transcripts.find((t) => t.transcript_id === id) ?? transcripts[0] : null;

  // Bring the marked words, turn or row into view inside the reader, without moving the page.
  useLayoutEffect(() => {
    const body = bodyRef.current;
    if (!body) return;
    const el = body.querySelector<HTMLElement>('[data-on="1"]');
    if (!el) {
      body.scrollTop = 0;
      return;
    }
    const top = el.getBoundingClientRect().top - body.getBoundingClientRect().top + body.scrollTop;
    // Near the top, the reader stays at the top, so the document's heading isn't cut through.
    const want = top - body.clientHeight * 0.3;
    body.scrollTop = want < 120 ? 0 : want;
  }, [focus, lane, note, transcript]);

  const choose = (l: Lane, itemId: string | null) => onFocus({ lane: l, id: itemId });

  return (
    <div className="cd-reader" aria-label="Evidence">
      <div className="cd-reader-head">
        <div className="flex items-baseline gap-3">
          <span className="text-[15px] font-medium">Evidence</span>
          <span className="t-faint text-[12px]">{ep.title}: everything recorded at its encounters</span>
        </div>
        <div className="cd-reader-tabs" role="tablist" aria-label="Evidence">
          {lanes.map((l) => (
            <button key={l.id} role="tab" aria-selected={lane === l.id} className="cd-reader-tab" onClick={() => choose(l.id, null)}>
              {l.label}
              <span className="n">{ev[l.id].own.length}</span>
              {extra(l.id) && <span className="n">{extra(l.id)}</span>}
            </button>
          ))}
        </div>
      </div>
      {lane === 'notes' && notes.length > 1 && (
        <div className="cd-reader-pick">
          <select className="field" aria-label="Note" value={note?.note_id ?? ''} onChange={(e) => choose('notes', e.target.value)}>
            {ev.notes.own.map((n) => (
              <option key={n.note_id} value={n.note_id}>
                {fmtWhen(n.signed ?? n.service_from)} · {n.title}
                {n.author ? ` · ${n.author}` : ''}
                {cited.spans.has(n.note_id) ? ' · cited' : ''}
                {n.signed ? '' : ' · draft'}
              </option>
            ))}
            {byPlace(ev.notes.other, whose).map(([label, list]) => (
              <optgroup key={label} label={label}>
                {list.map((n) => (
                  <option key={n.note_id} value={n.note_id}>
                    {fmtWhen(n.signed ?? n.service_from, true)} · {n.title}
                    {n.author ? ` · ${n.author}` : ''}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>
      )}
      {lane === 'transcripts' && transcripts.length > 1 && (
        <div className="cd-reader-pick">
          <select className="field" aria-label="Transcript" value={transcript?.transcript_id ?? ''} onChange={(e) => choose('transcripts', e.target.value)}>
            {transcripts.map((t) => (
              <option key={t.transcript_id} value={t.transcript_id}>
                {fmtWhen(t.start)} · {t.title}
              </option>
            ))}
          </select>
        </div>
      )}
      <div ref={bodyRef} className="cd-reader-body">
        {lane === 'notes' && note && <NoteView note={note} cited={cited} focus={focus} episodeCsns={csns} />}
        {lane === 'transcripts' && transcript && <TranscriptView t={transcript} cited={cited} focus={focus} />}
        {lane === 'labs' && <ResultTable rows={ev.labs.own} other={ev.labs.other} focusId={id} cited={cited} whose={whose} />}
        {lane === 'vitals' && <ResultTable rows={ev.vitals.own} other={ev.vitals.other} focusId={id} cited={cited} whose={whose} unitCol={false} />}
        {lane === 'meds' && (
          <table className="tbl cd-res">
            <thead>
              <tr>
                <th>When</th>
                <th>Medication</th>
                <th>Dose and route</th>
                <th>Given</th>
              </tr>
            </thead>
            <tbody>
              {[...ev.meds.own, ...byPlace(ev.meds.other, whose).flatMap(([, list]) => list)].map((m, i, all) => [
                headAt(all, ev.meds.own.length, i, whose) ? <ElsewhereRow key={`at:${m.result_id}`} cols={4} label={headAt(all, ev.meds.own.length, i, whose)!} /> : null,
                <tr
                  key={m.result_id}
                  className={`${sameMed(m.result_id, id) ? 'on' : ''}${cited.ids.has(m.result_id) || cited.ids.has(m.result_id.replace(/-\d+$/, '')) ? ' cited' : ''}`}
                  data-on={sameMed(m.result_id, id) ? '1' : undefined}
                >
                  <td className="num whitespace-nowrap">{fmtWhen(m.ts)}</td>
                  <td>
                    {m.name}
                    {m.reason ? <div className="t-faint text-[12px]">for {m.reason}</div> : null}
                    {whose(m) ? <div className="t-faint text-[12px]">{whose(m)}</div> : null}
                  </td>
                  <td className="t-muted">{[m.dose, m.route].filter(Boolean).join(', ')}</td>
                  <td className="t-faint">{m.action ?? ''}</td>
                </tr>,
              ])}
            </tbody>
          </table>
        )}
        {lane === 'orders' && (
          <table className="tbl cd-res">
            <thead>
              <tr>
                <th>When</th>
                <th>Order</th>
                <th>Kind</th>
              </tr>
            </thead>
            <tbody>
              {[...ev.orders.own, ...byPlace(ev.orders.other, whose).flatMap(([, list]) => list)].map((o, i, all) => [
                headAt(all, ev.orders.own.length, i, whose) ? <ElsewhereRow key={`at:${o.result_id}`} cols={3} label={headAt(all, ev.orders.own.length, i, whose)!} /> : null,
                <tr key={o.result_id} className={`${o.result_id === id ? 'on' : ''}${cited.ids.has(o.result_id) ? ' cited' : ''}`} data-on={o.result_id === id ? '1' : undefined}>
                  <td className="num whitespace-nowrap">{fmtWhen(o.ts)}</td>
                  <td>
                    {o.name}
                    {o.code ? <span className="cd-id"> {o.code}</span> : null}
                    {whose(o) ? <div className="t-faint text-[12px]">{whose(o)}</div> : null}
                  </td>
                  <td className="t-faint">{o.kind}</td>
                </tr>,
              ])}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

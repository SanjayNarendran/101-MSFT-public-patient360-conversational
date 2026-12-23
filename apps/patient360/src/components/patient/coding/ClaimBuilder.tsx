/**
 * Claim work on an episode (Simulated: the coding command center does it, and Epic is simulated). This file holds the
 * lines selected for a claim in each encounter, the plain bar at the foot of the encounter that says what they do to
 * a claim, and the per-line "Add to claim" and "Accept change" buttons. It also holds the claim builder: a panel under
 * the encounter with the lines before and after, the corrections that come with the selection, the expected payment,
 * the edits it ran, anything blocked and why, whether it needs a second review, and the claim document as a form and
 * as 837 text, with Save draft claim. A saved draft shows in section 3, where it is reviewed when it raises the
 * expected payment, then submitted.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { lowerFirst, plural, Sim } from '@/components/patient/coding/bits';
import { ApiError, type Blocker, type ClaimWork } from '@/components/patient/coding/claimApi';
import { SnapshotMissing } from '@/components/patient/coding/snapshot';
import type { CodingBundle } from '@/components/patient/coding/types';
import {
  builderNote,
  builderTitle,
  editResult,
  lineCode,
  needsReview,
  plainIds,
  spansDays,
  pickEffect,
  pickWording,
  targetClaim,
  type ClaimLine,
  type ClaimPreview,
  type ClaimRequest,
  type LinePick,
} from '@/lib/codingClaims';
import { acceptedClaim, fmtDay, fmtDeltaCents, fmtUsdCents, lineId } from '@/lib/codingView';

interface Builder {
  csn: string;
  record: 'hospital' | 'professional';
  picks: LinePick[];
  /** Counts the times it was opened, so opening it again for the same lines asks again. */
  n: number;
}

interface Saved {
  csn: string;
  claimId: string;
  text: string;
}

export interface EpisodeWork {
  /** The command center answers, or the snapshot stands in for it, so claims can be previewed and saved. */
  live: boolean;
  work: ClaimWork | null;
  patId: string;
  picked: (csn: string) => LinePick[];
  isPicked: (p: LinePick) => boolean;
  toggle: (p: LinePick) => void;
  clear: (csn: string) => void;
  builder: Builder | null;
  open: (picks: LinePick[]) => void;
  close: () => void;
  saved: Saved | null;
  /** After a save: the notice for the encounter, and the saved lines out of the selection. */
  markSaved: (s: Saved, keys: string[]) => void;
  /** Opens a claim's row in section 3, and with `go` brings it into view. */
  toClaim: (claimId: string, go?: boolean) => void;
  /** Brings an encounter line into view. */
  toLine: (id: string) => void;
}

const Ctx = createContext<EpisodeWork | null>(null);

export const EpisodeWorkProvider = Ctx.Provider;

export function useEpisodeWork(): EpisodeWork | null {
  return useContext(Ctx);
}

/** The episode's selections and builder, for EpisodeWorkProvider. */
export function useEpisodeWorkState(
  work: ClaimWork | null,
  patId: string,
  toClaim: (claimId: string, go?: boolean) => void,
  toLine: (id: string) => void,
  reveal: (csn: string) => void
): EpisodeWork {
  const [picks, setPicks] = useState<Map<string, LinePick>>(new Map());
  const [builder, setBuilder] = useState<Builder | null>(null);
  const [saved, setSaved] = useState<Saved | null>(null);
  const open = useCallback(
    (list: LinePick[]) => {
      if (!list.length) return;
      setBuilder((b) => ({ csn: list[0].csn, record: list[0].record, picks: list, n: (b?.n ?? 0) + 1 }));
      setSaved(null);
      reveal(list[0].csn);
      window.setTimeout(() => document.getElementById(`cd-builder-${list[0].csn}`)?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }), 120);
    },
    [reveal]
  );
  return useMemo<EpisodeWork>(
    () => ({
      live: work?.mode === 'live' || work?.mode === 'snapshot',
      work,
      patId,
      picked: (csn) => [...picks.values()].filter((p) => p.csn === csn),
      isPicked: (p) => picks.has(p.key),
      toggle: (p) =>
        setPicks((m) => {
          const next = new Map(m);
          if (next.has(p.key)) next.delete(p.key);
          else next.set(p.key, p);
          return next;
        }),
      clear: (csn) => setPicks((m) => new Map([...m].filter(([, p]) => p.csn !== csn))),
      builder,
      open,
      close: () => setBuilder(null),
      saved,
      markSaved: (s, keys) => {
        setSaved(s);
        setPicks((m) => new Map([...m].filter(([k]) => !keys.includes(k))));
      },
      toClaim,
      toLine,
    }),
    [work, patId, picks, builder, open, saved, toClaim, toLine]
  );
}

/** The picks on one claim: one group for the hospital account, one per physician claim. */
function groupPicks(picks: LinePick[]): { record: 'hospital' | 'professional'; claimId: string | null; picks: LinePick[] }[] {
  const out = new Map<string, { record: 'hospital' | 'professional'; claimId: string | null; picks: LinePick[] }>();
  for (const p of picks) {
    const k = p.record === 'hospital' ? 'hospital' : `professional|${p.claimId ?? ''}`;
    const g = out.get(k) ?? { record: p.record, claimId: p.record === 'hospital' ? null : p.claimId, picks: [] };
    g.picks.push(p);
    out.set(k, g);
  }
  return [...out.values()].sort((a, z) => (a.record === z.record ? 0 : a.record === 'hospital' ? -1 : 1));
}

const NOT_LIVE = 'Start the coding command center (port 8774) to build claims.';

/**
 * The bar at the foot of an encounter while lines are selected: how many and which, and for each claim they go to,
 * what it does ("Add to claim C1-837I-01 (not sent yet)", "Create a replacement for C3-837P-01 (paid)", "Create a
 * claim"), which opens the builder.
 */
export function SelectionBar({ c, csn }: { c: CodingBundle; csn: string }) {
  const w = useEpisodeWork();
  const picks = w?.picked(csn) ?? [];
  if (!w || !picks.length) return null;
  return (
    <div className="cd-selbar" role="region" aria-label="Selected lines">
      <span>
        <b>{picks.length} selected</b>
        <span className="t-muted"> · {picks.map((p) => p.n).join(', ')}</span>
      </span>
      {groupPicks(picks).map((g) => {
        const cl = targetClaim(c, csn, g.record, g.claimId);
        return (
          <button key={`${g.record}:${g.claimId ?? ''}`} type="button" className="btn" disabled={!w.live} onClick={() => w.open(g.picks)}>
            {pickWording(g.picks, cl).label}
          </button>
        );
      })}
      <button type="button" className="link cd-selbar-clear" onClick={() => w.clear(csn)}>
        Clear
      </button>
      {!w.live && <span className="cd-note-fine">{NOT_LIVE}</span>}
    </div>
  );
}

/** What a line's own button does, or why it can't now. */
export function lineActNote(c: CodingBundle, pick: LinePick, live: boolean): string {
  return pick.blocked ?? (live ? pickEffect([pick], targetClaim(c, pick.csn, pick.record, pick.claimId)) : NOT_LIVE);
}

/** A line's own button, in its details: "Add to claim" for a code that isn't on one, "Accept change" for an issue;
 * what it does beside it, unless `compact` (an Epic action's row says it under the action). */
export function LineAction({ c, pick, compact }: { c: CodingBundle; pick: LinePick; compact?: boolean }) {
  const w = useEpisodeWork();
  if (!w) return null;
  const note = lineActNote(c, pick, w.live);
  const button = (
    <button type="button" className="btn" disabled={!w.live || !!pick.blocked} title={compact ? note : undefined} onClick={() => w.open([pick])}>
      {pick.add ? 'Add to claim' : 'Accept change'}
    </button>
  );
  if (compact) return button;
  return (
    <span className="cd-line-act">
      {button}
      <span className="cd-note-fine">{note}</span>
    </span>
  );
}

const KIND_HEAD: Record<string, string> = { dx: 'Diagnoses', px: 'Procedures', service: 'Service lines' };

function mods(m: ClaimLine['modifiers']): string {
  const list = Array.isArray(m) ? m : (m ?? '').split(',').map((x) => x.trim());
  return list.filter(Boolean).map((x) => `-${x}`).join('');
}

/** One claim's lines, grouped (diagnoses, procedures, service lines), with removals struck and additions marked. */
function LineList({
  title,
  lines,
  side,
  other,
  lineNo,
  toLine,
  taken,
}: {
  title: ReactNode;
  lines: ClaimLine[];
  side: 'before' | 'after';
  /** The other side, to mark what this side drops or adds. */
  other: ClaimLine[];
  lineNo: Map<string, string>;
  toLine: (id: string) => void;
  /** Lines whose issue a draft already took, with where ("on draft C3-837P-01-R1"). */
  taken: Map<string, string>;
}) {
  const key = (l: ClaimLine) => `${l.code_row_id ?? l.kind}|${l.code}`;
  const others = new Map(other.map((l) => [key(l), l]));
  const shown = side === 'after' ? lines.filter((l) => l.change !== 'removed') : lines;
  const change = (l: ClaimLine): 'added' | 'removed' | 'changed' | null => {
    if (side === 'after') return l.change ?? (others.has(key(l)) ? null : 'added');
    const after = others.get(key(l));
    return !after || after.change === 'removed' ? 'removed' : after.change === 'changed' ? 'changed' : null;
  };
  const kinds = ['dx', 'px', 'service'].filter((k) => shown.some((l) => l.kind === k));
  const days = spansDays(lines);
  return (
    <div className="cd-bl">
      <div className="cd-bl-h">{title}</div>
      {kinds.map((k) => (
        <div key={k}>
          <div className="cd-bl-k">{KIND_HEAD[k] ?? k}</div>
          <ol className="cd-bl-list">
            {shown
              .filter((l) => l.kind === k)
              .map((l, i) => {
                const ch = change(l);
                const from = l.code_row_id ? lineNo.get(l.code_row_id) : undefined;
                return (
                  <li key={`${key(l)}:${i}`} className={ch ? `chg ${ch}` : undefined}>
                    <span className="cd-bl-seq">{l.seq ?? ''}</span>
                    <span className="cd-bl-code">
                      <span className="cd-code">
                        {lineCode(l)}
                        {mods(l.modifiers)}
                      </span>{' '}
                      <span className="cd-bl-label">{l.label}</span>
                      {l.code && l.revenue_code && <span className="t-faint"> · rev {l.revenue_code}</span>}
                      {days && l.kind === 'service' && l.dos && <span className="t-faint"> · {fmtDay(l.dos)}</span>}
                      {l.poa && <span className="t-faint"> · POA {l.poa}</span>}
                      {l.minutes ? <span className="t-faint"> · {l.minutes} min</span> : l.units && l.units > 1 ? <span className="t-faint"> · {l.units} units</span> : null}
                      {l.note && ch && l.note.trim().toLowerCase() !== ch && <span className="cd-bl-note">{l.note}</span>}
                    </span>
                    <span className="cd-bl-side">
                      {l.charge !== null && l.charge !== undefined && <span className="num">{fmtUsdCents(l.charge)}</span>}
                      {ch && <span className={`cd-chg ${ch}`}>{ch === 'added' ? 'Added' : ch === 'removed' ? 'Removed' : 'Changed'}</span>}
                      {from && (
                        <button type="button" className="link cd-bl-from" onClick={() => toLine(l.code_row_id!)} title="The encounter line it comes from">
                          {from}
                        </button>
                      )}
                      {l.code_row_id && taken.has(l.code_row_id) && <span className="cd-bl-taken">accepted {taken.get(l.code_row_id)}</span>}
                    </span>
                  </li>
                );
              })}
          </ol>
        </div>
      ))}
      {!shown.length && <p className="t-faint">No lines.</p>}
    </div>
  );
}

function BSec({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="cd-box-sec">
      <h4 className="cd-box-h">{title}</h4>
      <div className="cd-box-c">{children}</div>
    </div>
  );
}

export const errOf = (e: unknown) => ({
  message: e instanceof Error ? e.message : String(e),
  reasons: e instanceof ApiError ? e.reasons : [],
  blockers: e instanceof ApiError ? e.blockers : [],
  /** A selection the snapshot doesn't have: said plainly, not as an error. */
  missing: e instanceof SnapshotMissing,
});

/**
 * The command center's refusal: its message, then each reason on a line of its own. On submit, each thing that holds
 * the claim back says which issue it is about; ids left in a sentence read as issue numbers.
 */
export function Refusal({
  message,
  reasons,
  blockers = [],
  className,
  numbers,
}: {
  message: string;
  reasons: string[];
  blockers?: Blocker[];
  className?: string;
  numbers?: Map<string, string>;
}) {
  const items = (
    blockers.length
      ? blockers.map((b) => ({ text: b.text, ids: [b.finding_id, ...(b.finding_ids ?? [])] }))
      : reasons.map((r) => ({ text: r, ids: [] as (string | null | undefined)[] }))
  ).map((x) => {
    const text = plainIds(x.text, numbers);
    // An issue number the sentence already gives isn't repeated after it.
    const nos = [...new Set(x.ids.flatMap((id) => (id && numbers?.get(id) ? [numbers.get(id)!] : [])))].filter((n) => !text.includes(`issue ${n}`));
    return { text, nos };
  });
  // A message that repeats its reasons ("Claim X can't go out yet: <reason>") keeps only its own words before the list.
  let head = plainIds(message, numbers);
  const full = head;
  for (const x of items) if (x.text && head.includes(x.text)) head = head.replace(x.text, '');
  head = head === full ? head : `${head.replace(/[\s:;,.]+$/, '').trim()}:`;
  return (
    <div className={`cd-refusal${className ? ` ${className}` : ''}`} role="alert">
      <p>{head === ':' ? "It can't go yet:" : head}</p>
      {items.length > 0 && (
        <ul>
          {items.map((x, i) => (
            <li key={i}>
              {x.text}
              {x.nos.length > 0 && (
                <span className="t-faint">
                  {' '}
                  · {x.nos.length === 1 ? 'issue' : 'issues'} {x.nos.join(', ')}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * The claim builder, under the encounter whose lines it was opened for: a dry run first, saved only by Save draft
 * claim. Its heading says what saving does: update a claim that hasn't gone out, draft a replacement
 * for one that has, or create a claim.
 */
export function ClaimBuilder({ c, csn, lineNo, numbers }: { c: CodingBundle; csn: string; lineNo: Map<string, string>; numbers: Map<string, string> }) {
  const w = useEpisodeWork();
  const b = w?.builder?.csn === csn ? w.builder : null;
  const [preview, setPreview] = useState<ClaimPreview | null>(null);
  const [error, setError] = useState<ReturnType<typeof errOf> | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<'form' | 'x12'>('form');
  const req = useMemo<ClaimRequest | null>(() => {
    if (!b || !w) return null;
    const cl = b.record === 'professional' ? targetClaim(c, csn, b.record, b.picks.find((p) => p.claimId)?.claimId ?? null) : null;
    return {
      pat_id: w.patId,
      csn,
      record: b.record,
      add: b.picks.flatMap((p) => (p.add ? [p.add] : [])),
      apply: [...new Set(b.picks.flatMap((p) => p.apply))],
      ...(cl ? { claim_id: cl.claim_id } : {}),
    };
  }, [b, w, c, csn]);
  const reqKey = req ? `${JSON.stringify(req)}#${b?.n}` : '';
  useEffect(() => {
    if (!req || !w?.work) return;
    let off = false;
    setPreview(null);
    setError(null);
    setTab('form');
    w.work
      .preview(req)
      .then((p) => !off && setPreview(p))
      .catch((e) => !off && setError(errOf(e)));
    return () => {
      off = true;
    };
  }, [reqKey]);
  if (!b || !w) return null;
  const save = async () => {
    if (!req || !w.work) return;
    setBusy(true);
    setError(null);
    try {
      const r = await w.work.save(req);
      const accepted = r.accepted?.length ? `; ${plural(r.accepted.length, 'issue')} accepted onto it` : '';
      const version = r.claim.version && r.claim.version > 1 ? `, version ${r.claim.version}` : '';
      const review = needsReview(r.claim) ? ' It needs a second review before it can be submitted.' : '';
      const text =
        w.work.mode === 'snapshot'
          ? `Draft claim ${r.claim.claim_id}${version} saved in Epic (simulated)${accepted}.${review}`
          : `Saved as draft claim ${r.claim.claim_id}${version}${accepted}.${review}`;
      w.markSaved({ csn, claimId: r.claim.claim_id, text }, b.picks.map((x) => x.key));
      w.close();
      w.toClaim(r.claim.claim_id);
    } catch (e) {
      setError(errOf(e));
    } finally {
      setBusy(false);
    }
  };
  const p = preview;
  const review = p?.second_review?.required ? p.second_review : null;
  const incomplete = p?.document?.complete === false;
  // An issue a draft already took says so where the builder names its line.
  const findingOf = (id: string | null | undefined) => (id ? c.findings.find((f) => f.finding_id === id) : undefined);
  const takenText = (id: string | null | undefined) => {
    const f = findingOf(id);
    return f ? (acceptedClaim(f)?.text ?? null) : null;
  };
  const taken = new Map<string, string>();
  for (const x of c.codes) {
    const t = [x.finding_id, ...(x.finding_ids ?? [])].map(takenText).find(Boolean);
    if (t) taken.set(lineId(x), t);
  }
  const fromText = (ch: { finding_id?: string | null; code_row_id?: string | null }) => {
    const n = ch.finding_id && numbers.get(ch.finding_id) ? numbers.get(ch.finding_id)! : ch.code_row_id ? (lineNo.get(ch.code_row_id) ?? null) : null;
    const t = takenText(ch.finding_id) ?? (ch.code_row_id ? (taken.get(ch.code_row_id) ?? null) : null);
    return n && t ? `${n}, accepted ${t}` : n;
  };
  const target = p?.target;
  const after = p?.claim?.claim_id ?? target?.claim_id ?? 'New claim';
  return (
    <section className="cd-builder" id={`cd-builder-${csn}`} aria-label="Claim builder">
      <div className="cd-builder-head">
        <span className="cd-builder-t">Claim builder</span>
        <Sim />
        <span className="cd-builder-mode">
          {p ? builderTitle(p, b.picks.every((x) => (!!x.add && !x.apply.length) || x.kind === 'add')) : `${plural(b.picks.length, 'line')}: ${b.picks.map((x) => x.n).join(', ')}`}
        </span>
        <button type="button" className="link cd-builder-close" onClick={w.close}>
          Close
        </button>
      </div>
      {!w.live && <p className="cd-note-fine">{NOT_LIVE}</p>}
      {error && (error.missing ? <p className="cd-builder-note cd-builder-err">{error.message}</p> : <Refusal className="cd-builder-err" numbers={numbers} {...error} />)}
      {!p && !error && w.live && <p className="t-faint cd-builder-wait">Building the claim from {b.picks.map((x) => x.n).join(', ')}</p>}
      {p && (
        <div className="cd-builder-body">
          <p className="cd-builder-note">{builderNote(p)}</p>
          {p.mode_help && <p className="cd-note-fine cd-builder-help">{p.mode_help}</p>}
          {p.ok === false && <p className="cd-builder-reason">{p.reason ? plainIds(p.reason, numbers) : 'Every line selected waits for something before it can go on the claim.'}</p>}
          <BSec title="What changes">
            {p.changes.length ? (
              <ul className="cd-builder-changes">
                {p.changes.map((ch, i) => {
                  const from = fromText(ch);
                  return (
                    <li key={`${ch.text}:${i}`}>
                      {ch.text}
                      {from && <span className="t-faint"> · from {from}</span>}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="t-faint">The claim stays as it is.</p>
            )}
          </BSec>
          {(p.pulled_in ?? []).length > 0 && (
            <BSec title="Comes with the selection">
              <ul className="cd-builder-changes">
                {(p.pulled_in ?? []).map((x, i) => {
                  const from = fromText({ finding_id: x.finding_id });
                  return (
                    <li key={`${x.finding_id}:${i}`}>
                      {plainIds(x.text, numbers)}
                      {from && <span className="t-faint"> · from {from}</span>}
                    </li>
                  );
                })}
              </ul>
            </BSec>
          )}
          <div className="cd-builder-cols">
            <LineList
              title={
                <>
                  Before · <span className="cd-id">{target?.claim_id ?? 'no claim yet'}</span>
                  {target?.status_label || target?.status ? <span className="t-faint"> ({(target.status_label ?? target.status).toLowerCase()})</span> : null}
                </>
              }
              lines={p.lines_before}
              side="before"
              other={p.lines_after}
              lineNo={lineNo}
              toLine={w.toLine}
              taken={taken}
            />
            <LineList
              title={
                <>
                  After · <span className="cd-id">{after}</span>
                  <span className="t-faint"> (draft{p.mode === 'replacement' ? ' replacement' : ''})</span>
                </>
              }
              lines={p.lines_after}
              side="after"
              other={p.lines_before}
              lineNo={lineNo}
              toLine={w.toLine}
              taken={taken}
            />
          </div>
          <BSec title="Expected payment">
            {p.payment ? (
              <p className="cd-part-p">
                <b className="num">{fmtUsdCents(p.payment.before)}</b> before, <b className="num">{fmtUsdCents(p.payment.after)}</b> after ·{' '}
                <b className={`num ${p.payment.delta && p.payment.delta < 0 ? 'cd-neg' : p.payment.delta ? 'cd-pos' : ''}`}>{fmtDeltaCents(p.payment.delta)}</b>
                {p.payment.basis && <span className="t-faint"> · {p.payment.basis}</span>}
              </p>
            ) : (
              <p className="t-faint">Not priced.</p>
            )}
          </BSec>
          <BSec title="Edits it ran">
            <ul className="cd-builder-edits">
              {p.edits.map((e) => (
                <li key={e.name}>
                  <span className={`cd-edit ${editResult(e).cls}`}>{editResult(e).label}</span>
                  <span>
                    <b>{e.name}</b>
                    {e.note && <span className="t-muted"> · {plainIds(e.note, numbers)}</span>}
                    {(e.finding_ids ?? []).some((id) => numbers.has(id)) && (
                      <span className="t-faint">
                        {' '}
                        · {(e.finding_ids ?? []).filter((id) => numbers.has(id)).length === 1 ? 'issue' : 'issues'}{' '}
                        {(e.finding_ids ?? []).flatMap((id) => (numbers.has(id) ? [numbers.get(id)!] : [])).join(', ')}
                      </span>
                    )}
                    {(e.rules ?? []).length > 0 && (
                      <span className="t-faint">
                        {' '}
                        · {(e.rules ?? []).map((r) => `${r.rule_id}${r.version ? ` (${r.version})` : ''}`).join(', ')}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </BSec>
          {p.blocked.length > 0 && (
            <BSec title="Can't go on yet">
              <ul className="cd-builder-changes">
                {p.blocked.map((x, i) => {
                  const from = fromText(x);
                  return (
                    <li key={`${x.code_row_id ?? x.finding_id ?? i}`}>
                      {x.code && <span className="cd-code">{x.code}</span>}
                      {from && <span className="t-faint"> ({from})</span>}
                      {x.code || from ? ': ' : ''}
                      {plainIds(x.reason, numbers)}
                    </li>
                  );
                })}
              </ul>
            </BSec>
          )}
          {(p.timing ?? []).length > 0 && (
            <BSec title="Timing">
              <ul className="cd-builder-changes">
                {(p.timing ?? []).map((t, i) => (
                  <li key={i}>
                    {t.text}
                    {t.source && <span className="t-faint"> · {t.source}</span>}
                  </li>
                ))}
              </ul>
            </BSec>
          )}
          {review && (
            <BSec title="Second review">
              <p className="cd-part-p">
                {/* The command center's reason says who reviews it, and why; without one, the role says who. */}
                {review.reason && /review/i.test(review.reason)
                  ? review.reason
                  : `A ${(review.role ?? 'coding supervisor').toLowerCase()} reviews this draft before it can be submitted${review.reason ? `: ${lowerFirst(review.reason)}` : '.'}`}
              </p>
            </BSec>
          )}
          <BSec title="Claim document">
            {incomplete && (
              <p className="cd-builder-reason">
                Incomplete: the account has no itemized charges yet. The draft can be saved, and it can't be submitted until they arrive.
              </p>
            )}
            <div className="cd-doc-tabs" role="tablist" aria-label="Claim document">
              <button type="button" role="tab" aria-selected={tab === 'form'} className={tab === 'form' ? 'on' : undefined} onClick={() => setTab('form')}>
                Claim form ({b.record === 'hospital' ? 'UB-04' : 'CMS-1500'})
              </button>
              <button type="button" role="tab" aria-selected={tab === 'x12'} className={tab === 'x12' ? 'on' : undefined} onClick={() => setTab('x12')}>
                837 text
              </button>
            </div>
            {tab === 'form' ? (
              p.document?.html ? (
                <iframe className="cd-doc-frame" title={`Claim form for ${after}`} sandbox="" srcDoc={p.document.html} />
              ) : (
                <p className="t-faint">{w.work?.mode === 'snapshot' ? "The claim form is prepared in Epic's claim edit work queue." : 'The command center sent no form.'}</p>
              )
            ) : p.document?.x12 ? (
              <pre className="cd-doc-x12">{p.document.x12.replace(/~/g, '~\n')}</pre>
            ) : (
              <p className="t-faint">{w.work?.mode === 'snapshot' ? "The 837 text is prepared in Epic's claim edit work queue." : 'The command center sent no 837 text.'}</p>
            )}
          </BSec>
          <div className="cd-builder-foot">
            <button type="button" className="btn btn-primary" disabled={busy || p.ok === false} onClick={() => void save()}>
              {busy ? 'Saving' : 'Save draft claim'}
            </button>
            <button type="button" className="link" onClick={w.close}>
              Cancel
            </button>
            <span className="cd-note-fine">
              {p.ok === false
                ? 'Nothing to save: see the reason at the top.'
                : review
                  ? 'Saves a draft for its second review. It goes to the payer only when it is submitted from section 3.'
                  : 'Saves a draft. It goes to the payer only when it is submitted from section 3.'}
            </span>
          </div>
        </div>
      )}
    </section>
  );
}

/** The note an encounter shows after a save: the draft, with a link to it in section 3. */
export function SavedNote({ csn }: { csn: string }) {
  const w = useEpisodeWork();
  if (!w?.saved || w.saved.csn !== csn) return null;
  const s = w.saved;
  return (
    <p className="cd-saved" role="status">
      {s.text}{' '}
      <button type="button" className="link" onClick={() => w.toClaim(s.claimId, true)}>
        Open it in section 3
      </button>
    </p>
  );
}

/**
 * The simulated Epic actions on the Coding tab: their state from the coding command center when it answers (through
 * the dev server's /ccc-api proxy to port 8774), Approve and Send, and the full physician query before it is approved.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';

import { cap, lowerFirst, plural, Sim } from '@/components/patient/coding/bits';
import type { CodingAction, CodingSecondReview } from '@/components/patient/coding/types';
import { inBasketOf } from '@/components/patient/coding/snapshot';
import { fmtWhen, nextVerb, stateLabel } from '@/lib/codingView';

export interface LiveAction {
  action_id: string;
  state: string;
  /** The command center's words for it ("Needs second review" while its claim waits for that review). */
  status_label?: string | null;
  second_review?: CodingSecondReview | null;
}

/** A payment-raising correction's two approvals in words: what it takes, then where it stands. */
export function reviewText(sr: CodingSecondReview | null | undefined): string | null {
  if (!sr?.required) return null;
  const label = sr.label || (sr.done ? 'Second review done' : sr.first_approval ? 'Needs second review' : `Takes two approvals; a ${(sr.role ?? 'coding supervisor').toLowerCase()} approves second`);
  return sr.reason && !sr.done ? `${label}: ${lowerFirst(sr.reason)}` : `${label}.`;
}

export type LiveMode = 'checking' | 'live' | 'exported' | 'snapshot';

/** The actions' status: the command center's, or in snapshot mode the export's with what was done in this browser. */
export interface Live {
  live: Map<string, LiveAction> | null;
  mode: LiveMode;
  act: (actionId: string, verb: string) => Promise<void>;
  busy: string | null;
  error: string | null;
}

/**
 * The actions' state from the command center, when it answers and lists these actions; otherwise the state exported
 * with the record. Approve and send go to the command center, which drives the simulated Epic connectors.
 */
export function useLiveActions(patientIds: string[], actionIds: string[], on = true): Live {
  const [live, setLive] = useState<Map<string, LiveAction> | null>(null);
  const [mode, setMode] = useState<LiveMode>('checking');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const key = patientIds.join(',');
  const ids = actionIds.join(',');
  const refresh = useCallback(async () => {
    try {
      const lists = await Promise.all(
        key.split(',').filter(Boolean).map(async (p) => {
          const r = await fetch(`/ccc-api/actions?patient=${encodeURIComponent(p)}&limit=200`, { headers: { Accept: 'application/json' } });
          // The dev server answers unknown paths with the app's page, so only JSON counts as an answer.
          if (!r.ok || !(r.headers.get('content-type') ?? '').includes('json')) throw new Error(`status ${r.status}`);
          const j = (await r.json()) as { items?: LiveAction[] };
          return j.items ?? [];
        })
      );
      const map = new Map(lists.flat().map((a) => [a.action_id, a]));
      const known = ids.split(',').some((id) => map.has(id));
      setLive(known ? map : null);
      setMode(known ? 'live' : 'exported');
    } catch {
      setLive(null);
      setMode('exported');
    }
  }, [key, ids]);
  useEffect(() => {
    if (on) void refresh();
  }, [refresh, on]);
  // Checked again every 10 s, so the status follows the command center, and a command center started later is found.
  // Snapshot mode skips these checks.
  useEffect(() => {
    if (!on) return;
    const t = window.setInterval(() => void refresh(), 10_000);
    return () => window.clearInterval(t);
  }, [refresh, on]);
  const act = useCallback(
    async (actionId: string, verb: string) => {
      setBusy(actionId);
      setError(null);
      try {
        const r = await fetch(`/ccc-api/actions/${encodeURIComponent(actionId)}/${verb}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `p360-${actionId}-${verb}-${Date.now()}` },
          body: JSON.stringify({ by: 'Patient 360', role: 'Coding lead' }),
        });
        if (!r.ok) {
          const j = (await r.json().catch(() => null)) as { message?: string } | null;
          setError(j?.message ?? `The command center answered ${r.status}.`);
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        setBusy(null);
        void refresh();
      }
    },
    [refresh]
  );
  return { live, mode, act, busy, error };
}

/** Where the status comes from: the running command center, the snapshot, or the export. All are simulated. */
export function LiveBadge({ live, asOf }: { live: Live; asOf: string | null }) {
  if (live.mode === 'live') return <span className="cd-chip live">Live from the command center · Simulated</span>;
  if (live.mode === 'checking') return null;
  if (live.mode === 'snapshot') return <span className="cd-sec-note">Snapshot of {asOf ? fmtWhen(asOf, true) : 'the review'} · Simulated</span>;
  return <span className="cd-sec-note">Status as exported{asOf ? ` ${fmtWhen(asOf, true)}` : ''} · Simulated</span>;
}

const TARGET: Record<string, string> = {
  'epic:coding': 'Epic coding work queue',
  'epic:inbasket': 'Epic In Basket',
  'epic:claims': 'Epic claim edit',
  'epic:claim': 'Epic claim edit',
  'epic:problem_list': 'Epic problem list',
  'epic:quality': 'Epic quality registry',
  'epic:birth_certificate': 'Birth certificate worksheet',
};

function targetText(t: string | null): string | null {
  if (!t) return null;
  if (TARGET[t]) return TARGET[t];
  if (t.startsWith('payer:')) return 'Payer portal';
  if (t.startsWith('state:')) return 'State registry';
  return t.includes(':') ? null : t;
}

function stateClass(state: string): string {
  if (state === 'done' || state === 'acknowledged') return 'done';
  if (state === 'rejected') return 'bad';
  if (state === 'drafted' || state === 'approved') return 'waiting';
  return '';
}

/** The physician query as the command center wrote it: the export's copy, or E2's payload.query. */
export interface QueryText {
  title?: string | null;
  question: string | null;
  format?: string | null;
  options?: string[] | null;
  indicators?: { text: string; source?: string | null }[] | null;
  /** The physician: a name in the export, an object in E2's API. */
  to?: string | { name?: string | null } | null;
  text?: string | null;
}

type ActionX = CodingAction;

/** What a person can do next with an action: in snapshot mode one Approve, which sends it on (simulated). */
export function nextStep(live: Pick<Live, 'mode'>, state: string | null): { verb: 'approve' | 'send'; label: string } | null {
  if (!state) return null;
  if (live.mode === 'snapshot') return state === 'drafted' || state === 'approved' ? { verb: 'approve', label: 'Approve' } : null;
  return live.mode === 'live' ? nextVerb(state) : null;
}

/** A coding change or a claim correction: on an issue that changes a claim, Accept change does it through the claim
 * builder, in place of Approve. */
export const isClaimAction = (a: CodingAction) => a.kind === 'coding_change' || a.kind === 'replacement_claim';

/** Accept change on the actions it takes: the button, and a line under the action saying what it does. */
export interface Accept {
  can: (a: CodingAction) => boolean;
  node: (a: CodingAction) => ReactNode;
  note?: (a: CodingAction) => string | null;
}

export const isQuery = (a: CodingAction) => a.kind === 'cdi_query' || a.kind === 'inbasket_query' || /query/i.test(a.kind_label ?? '');

/** The query's text: from the export when it carries it, otherwise from the command center (never in snapshot mode). */
function useQueryText(a: ActionX, open: boolean, ask: boolean) {
  const [q, setQ] = useState<QueryText | null>(a.query?.question || a.query?.text ? a.query : null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open || q) return;
    if (!ask) {
      setError("The query's text is in Epic's In Basket.");
      return;
    }
    let off = false;
    fetch(`/ccc-api/actions/${encodeURIComponent(a.action_id)}`, { headers: { Accept: 'application/json' } })
      .then(async (r) => {
        if (!r.ok || !(r.headers.get('content-type') ?? '').includes('json')) throw new Error(String(r.status));
        const j = (await r.json()) as { action?: { payload?: { query?: QueryText } }; payload?: { query?: QueryText } };
        const query = (j.action ?? j).payload?.query;
        if (!off) query ? setQ(query) : setError('This action carries no query text.');
      })
      .catch(() => !off && setError('The query text comes from the coding command center, which is not answering.'));
    return () => {
      off = true;
    };
  }, [open, q, a.action_id, ask]);
  return { q, error };
}

/**
 * The physician query as the physician reads it in In Basket: who it goes to, the question and its answer choices,
 * then the clinical indicators sent with it, listed, or behind a link when `fold` is set (the issue's details show
 * the evidence beside it).
 */
export function QueryCard({ q, fold, children }: { q: QueryText; fold?: boolean; children?: ReactNode }) {
  const [shown, setShown] = useState(!fold);
  const to = typeof q.to === 'string' ? q.to : (q.to?.name ?? null);
  const ind = q.indicators ?? [];
  return (
    <div className="cd-query" aria-label="The physician query">
      <div className="t-label">
        {to ? `To ${to}` : 'To the physician'} · Epic In Basket{q.format === 'multiple_choice' || q.options?.length ? ' · multiple choice' : ''} · <Sim />
      </div>
      {q.question ? <p className="cd-query-q">{q.question}</p> : q.text ? <p className="cd-query-q whitespace-pre-wrap">{q.text}</p> : null}
      {q.options && q.options.length > 0 && (
        <ol className="cd-query-opts">
          {q.options.map((o) => (
            <li key={o}>{o}</li>
          ))}
        </ol>
      )}
      {ind.length > 0 && fold && (
        <button type="button" className="link cd-query-more" aria-expanded={shown} onClick={() => setShown(!shown)}>
          {shown ? 'Hide the clinical indicators sent with it' : `Show the ${plural(ind.length, 'clinical indicator')} sent with it`}
        </button>
      )}
      {ind.length > 0 && shown && (
        <>
          {!fold && <div className="t-label mt-3">Clinical indicators sent with it</div>}
          <ul className="cd-query-ind">
            {ind.map((i) => (
              <li key={i.text}>
                {i.text}
                {i.source && <span className="t-faint"> · {i.source}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="cd-note-fine mt-2">
        Written to the 2026 AHIMA/ACDIS query guidance: answer choices that include other and clinically undetermined,
        the clinical indicators, and no payment or quality effect.
      </p>
      {children}
    </div>
  );
}

/** Send query's own line: where the query goes when it is sent. */
function sendNote(a: ActionX, live: Live): string {
  return live.mode === 'snapshot' ? `It goes to ${inBasketOf(a)} (simulated).` : "The command center sends it to the physician's In Basket (Simulated).";
}

function QueryPreview({ a, live }: { a: ActionX; live: Live }) {
  const { q, error } = useQueryText(a, true, live.mode !== 'snapshot');
  const state = live.live?.get(a.action_id)?.state ?? null;
  const next = nextStep(live, state);
  if (error) return <p className="cd-note-fine mt-2">{error}</p>;
  if (!q) return <p className="cd-note-fine mt-2">Reading the query</p>;
  return (
    <QueryCard q={q}>
      {next && (
        <div className="mt-2 flex items-center gap-3">
          <button className="btn" disabled={live.busy === a.action_id} onClick={() => void live.act(a.action_id, next.verb)}>
            {live.busy === a.action_id ? 'Sending' : 'Send query'}
          </button>
          <span className="cd-note-fine">{sendNote(a, live)}</span>
        </div>
      )}
    </QueryCard>
  );
}

/** "QRDA I file due in 76 days", "due today". */
function dueText(a: CodingAction): string | null {
  const d = a.due_days_left;
  if (d === null || d === undefined) return null;
  const label = a.due_label || 'Due';
  const when = d === 0 ? 'today' : d > 0 ? `in ${d} ${d === 1 ? 'day' : 'days'}` : `${-d} ${d === -1 ? 'day' : 'days'} ago`;
  return `${label} ${when}`;
}

/** What the action does in Epic, what it follows, when it is due and who it waits for, on one quiet line. */
function StepLine({ a, all, liveState, onDraft }: { a: CodingAction; all: CodingAction[]; liveState: string | null; onDraft?: boolean }) {
  const after = (a.depends_on ?? []).map((id) => all.find((x) => x.action_id === id)).filter((x): x is CodingAction => !!x);
  const parts = [
    a.epic_step ? `In Epic: ${lowerFirst(a.epic_step.replace(/\.$/, ''))}` : null,
    after.length ? `after the ${after.map((x) => (/^In Basket/.test(x.kind_label) ? x.kind_label : lowerFirst(x.kind_label))).join(' and the ')}` : null,
    dueText(a),
    // The export's next step holds until the command center moves the action on; one naming other actions by their
    // ids is said by "after the …" already.
    // On a draft claim, the next step is the claim's (its second review, Submit), not the action's own approver.
    !onDraft && (!liveState || liveState === a.state) && a.next_step && !/\b[a-z]\d+-[a-z]\d+\b/i.test(a.next_step) ? a.next_step : null,
  ].filter(Boolean);
  if (!parts.length) return null;
  return <div className="cd-step">{parts.join(' · ')}</div>;
}

/** The actions, one row each; with `prefix` they are numbered ("4.1", "4.2"). `accept` puts Accept change in place
 * of Approve on the actions it takes, until the action is done. With `queryShown` (the query reads in full above
 * them), a query's own button is Send query. */
export function ActionRows({
  actions,
  live,
  compact,
  prefix,
  accept,
  noteFor,
  onClaim,
  queryShown,
}: {
  actions: CodingAction[];
  live: Live;
  compact?: boolean;
  prefix?: string;
  accept?: Accept;
  /** A line under an action, such as the draft claim its issues were accepted onto. */
  noteFor?: (a: CodingAction) => ReactNode;
  /** A claim correction whose issues are all on a draft claim: its next step (a second review, Submit) is the claim's. */
  onClaim?: (a: CodingAction) => boolean;
  queryShown?: boolean;
}) {
  const [open, setOpen] = useState<string | null>(null);
  if (!actions.length) return null;
  return (
    <div className="cd-actions">
      {actions.map((a, i) => {
        const state = live.live?.get(a.action_id)?.state ?? null;
        const shown = state ?? a.state;
        const next = nextStep(live, state);
        const where = targetText(a.target);
        const query = isQuery(a);
        const drafted = !!onClaim?.(a);
        const taken = !drafted && !!accept?.can(a) && !['done', 'acknowledged', 'accepted'].includes(shown);
        const note = (taken ? (accept?.note?.(a) ?? null) : null) ?? noteFor?.(a) ?? null;
        const mine = live.mode === 'live' || live.mode === 'snapshot' ? live.live?.get(a.action_id) : undefined;
        const label = mine?.status_label || stateLabel(a, state);
        // A correction that raises expected payment takes a coding supervisor's approval after the first.
        const review = reviewText(mine?.second_review ?? a.second_review);
        const button = drafted ? null : query && !queryShown ? (
          <button className="btn" aria-expanded={open === a.action_id} onClick={() => setOpen((o) => (o === a.action_id ? null : a.action_id))}>
            {open === a.action_id ? 'Hide the query' : 'Preview the query'}
          </button>
        ) : taken ? (
          accept!.node(a)
        ) : next ? (
          <button className="btn" disabled={live.busy === a.action_id} onClick={() => void live.act(a.action_id, next.verb)}>
            {live.busy === a.action_id ? 'Sending' : query ? 'Send query' : next.label}
          </button>
        ) : null;
        return (
          <div key={a.action_id} className={`cd-action-wrap${prefix ? ' numbered' : ''}`} onClick={(e) => e.stopPropagation()}>
            <div className="cd-action">
              {prefix && <span className="cd-o2-n">{`${prefix}.${i + 1}`}</span>}
              <div className="cd-action-what">
                <div className="text-[12.5px]">
                  <span style={{ color: 'var(--ink-2)', fontWeight: 500 }}>{cap(a.kind_label)}</span>
                  {where && <span className="t-faint"> · {where}</span>}
                  {!compact && a.who && <span className="t-faint"> · {a.who}</span>}
                </div>
                <div>{a.summary || a.title}</div>
                {review && !review.startsWith(label) && <div className="cd-step">{review}</div>}
                {note && <div className="cd-step">{note}</div>}
                {!compact && <StepLine a={a} all={actions} liveState={state} onDraft={drafted} />}
              </div>
              <div className="cd-action-side">
                <Sim />
                {/* With no button beside it, the state takes the button's room too. */}
                <span className={`cd-state ${stateClass(shown)}${button ? '' : ' wide'}`}>{label}</span>
                {button}
              </div>
            </div>
            {query && !queryShown && open === a.action_id && <QueryPreview a={a} live={live} />}
          </div>
        );
      })}
    </div>
  );
}

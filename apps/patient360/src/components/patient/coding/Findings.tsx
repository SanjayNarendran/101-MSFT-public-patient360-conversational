/**
 * An issue's details, shown under the code row it is about when that row is opened: in plain words first (the summary,
 * the change, what's wrong and why, why it matters, the evidence, how it was found, the Epic action), with identifiers
 * and rule keys under its technical details.
 */
import { ChevronDown } from 'lucide-react';
import type { ReactNode } from 'react';

import { ActionRows, isClaimAction, isQuery, QueryCard, type Live } from '@/components/patient/coding/Actions';
import { lowerFirst, plural, surname, T } from '@/components/patient/coding/bits';
import { useOpen } from '@/components/patient/coding/outline';
import type { CodingAction, CodingBundle, CodingCitation, CodingCode, CodingFinding } from '@/components/patient/coding/types';
import {
  acceptedClaim,
  changeText,
  citationFocus,
  citationGroups,
  completeQuote,
  daysBetween,
  dedupeCitations,
  findingActions,
  fmtDay,
  fmtDeltaCents,
  fmtUsdCents,
  fmtTime,
  fmtWhen,
  foundByText,
  isOpen,
  isQuestion,
  isRule,
  isUrgent,
  libraryUrl,
  lineId,
  qualityText,
  resultName,
  resultUnit,
  ruleName,
  sameMed,
  stateLabel,
  visitCompare,
  withoutKeys,
  worklistUrl,
  type Focus,
  type VisitCompare,
} from '@/lib/codingView';

export type Whose = (row: { pat_id?: string | null; csn: string }) => string | null;

const CITE_KIND: Record<string, string> = {
  guideline: 'Coding guideline',
  coding_guideline: 'Coding guideline',
  payer_policy: 'Payer policy',
  cms_rule: 'CMS rule',
  vital_records: 'Vital records',
  note: 'Note',
  transcript: 'Transcript',
  lab: 'Lab',
  vital: 'Vital sign',
  med: 'Medication',
  medication: 'Medication',
  order: 'Order',
  claim: 'Claim',
  record: 'Record',
  other: 'Record',
};

function sameFocus(a: Focus | null, b: Focus): boolean {
  return !!a && a.lane === b.lane && a.id === b.id && (a.turn ?? null) === (b.turn ?? null) && (a.start ?? null) === (b.start ?? null);
}

/** The evidence an issue or a line rests on, grouped by kind and numbered through the groups; each opens in the reader. */
export function Citations({ c, cits, focus, onOpen, whose }: { c: CodingBundle; cits: CodingCitation[]; focus: Focus | null; onOpen: (fo: Focus) => void; whose: Whose }) {
  const groups = citationGroups(dedupeCitations(cits));
  const row = (cit: CodingCitation, i: number) => {
    const k = (cit.kind ?? '').toLowerCase();
    const kind = CITE_KIND[k] ?? 'Record';
    const r = citationFocus(cit);
    // The cited row itself: a result's value, unit and flag, a turn's speaker, a note's author and text.
    const result = k === 'lab' || k === 'vital' ? (k === 'lab' ? c.labs : c.vitals).find((x) => x.result_id === cit.result_id) : undefined;
    const transcript = k === 'transcript' ? c.transcripts.find((x) => x.transcript_id === cit.transcript_id) : undefined;
    const turn = transcript?.turns.find((u) => u.turn === cit.turn);
    const note = k === 'note' ? c.notes.find((x) => x.note_id === cit.note_id) : undefined;
    const source = cit.result_id ? ([...c.labs, ...c.vitals, ...c.orders].find((x) => x.result_id === cit.result_id) ?? c.meds.find((x) => sameMed(x.result_id, cit.result_id))) : undefined;
    const from = source ? whose(source) : note ? whose(note) : transcript ? whose(transcript) : null;
    const quote = cit.quote ? completeQuote(turn?.text ?? note?.text ?? null, cit.quote) : null;
    const label = (
      <>
        {result ? (
          <>
            {cit.label && !/^\d/.test(cit.label) ? cit.label : resultName(result.name)}{' '}
            <span className={result.flag ? 'cd-flag' : undefined}>
              {result.value ?? cit.value} {resultUnit(result.unit)}
              {result.flag ? ` (${result.flag})` : ''}
            </span>
          </>
        ) : transcript ? (
          <>
            {transcript.title}, turn {cit.turn}
            {turn && <span className="t-muted">, {turn.speaker}{turn.role ? ` (${turn.role})` : ''}</span>}
          </>
        ) : (
          withoutKeys(cit.label)
        )}
        {cit.rule_version && <span className="t-faint"> ({cit.rule_version})</span>}
        {cit.value && !quote && !result && <span className="t-muted">: {cit.value}</span>}
        {note?.author && !cit.label.includes(surname(note.author)) && <span className="t-faint">, {note.author}</span>}
        {cit.ts && ['lab', 'vital', 'order', 'med', 'medication'].includes(k) && <span className="t-faint"> · {fmtWhen(cit.ts)}</span>}
        {quote && (
          <>
            {' '}
            <q>{quote}</q>
          </>
        )}
        {cit.detail && !quote && <span className="t-faint"> · {withoutKeys(cit.detail)}</span>}
        {from && <span className="t-faint"> · {from}</span>}
      </>
    );
    let body: ReactNode;
    if (isRule(cit) && cit.rule_id) {
      body = (
        <a className="cd-cite" href={libraryUrl(c, cit.rule_id)} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} title="Opens the rule in the coding command center's Rules and sources">
          {label} <span className="go">Rules and sources ↗</span>
        </a>
      );
    } else if (r && 'focus' in r) {
      const on = sameFocus(focus, r.focus);
      body = (
        <button
          className={`cd-cite${on ? ' on' : ''}`}
          onClick={(e) => {
            e.stopPropagation();
            onOpen(r.focus);
          }}
          title="Open it in the evidence reader"
        >
          {label} <span className="go">{on ? 'In the reader' : 'Read'}</span>
        </button>
      );
    } else if (r && 'url' in r) {
      body = (
        <a className="cd-cite" href={r.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
          {label} <span className="go">source ↗</span>
        </a>
      );
    } else {
      body = <span className="cd-cite">{label}</span>;
    }
    return (
      <li key={`${cit.kind}:${i}`} value={i + 1} title={kind}>
        {body}
      </li>
    );
  };
  // Numbered through the groups: 1 to 3 the rules, 4 to 7 the notes, and so on.
  const starts = groups.map((_, gi) => groups.slice(0, gi).reduce((n, g) => n + g.items.length, 0));
  return (
    <div className="cd-cites">
      {groups.map((g, gi) => (
        <div key={g.label} className="cd-cite-group">
          <div className="cd-cite-group-h">{g.label}</div>
          <ol className="cd-cite-list">{g.items.map((x, i) => row(x, starts[gi] + i))}</ol>
        </div>
      ))}
    </div>
  );
}

function codesText(list: { code: string; label: string; poa?: string | null }[], value: string | null | undefined): ReactNode {
  if (!list.length && value) {
    // "G1P1 (delivery summary at admission)": the value, then where it comes from. A sentence ("Answer pending")
    // reads as it is.
    const [, v, from] = /^(\S+)\s*(.*)$/.exec(value.trim()) ?? [null, value, ''];
    if (!/\d/.test(v)) return <span>{value.trim()}</span>;
    return (
      <span>
        <span className="cd-code">{v}</span>
        {from && <span className="t-muted"> {from}</span>}
      </span>
    );
  }
  if (!list.length) return <span className="t-faint">None</span>;
  // Each code is an item of the flex row; the separator ends the item before, so a wrapped line starts with a code.
  return list.map((x, i) => (
    <span key={`${x.code}:${i}`}>
      <span className="cd-code">{x.code}</span> {x.label}
      {x.poa ? <span className="t-faint"> (POA {x.poa})</span> : null}
      {i < list.length - 1 && ';'}
    </span>
  ));
}

/**
 * For a line bundled into another (flagged "Included in 29881; not separately payable"): the procedure was performed
 * and documented, and is paid as part of the other code.
 */
function bundledText(c: CodingBundle, f: CodingFinding): string | null {
  if (f.supported.length) return null;
  const line = c.codes.find((x) => x.finding_id === f.finding_id && x.line_status === 'flagged' && /included in/i.test(x.line_note ?? ''));
  const into = /included in [^;.,]+/i.exec(line?.line_note ?? '')?.[0];
  return into ? `Performed and documented; ${into.charAt(0).toLowerCase()}${into.slice(1)}, so no separate line` : null;
}

/** The why without the summary sentence it often starts with, and without rule keys. */
function whyText(f: CodingFinding): string {
  const s = f.summary.trim();
  const w = f.why.trim();
  return withoutKeys(w.startsWith(s) ? w.slice(s.length).trim() : w);
}

function deadlineText(deadline: string, asOf: string | null): string {
  const days = daysBetween(asOf ?? deadline, deadline);
  const when = fmtDay(deadline, true);
  if (days === null) return when;
  if (days < 0) return `${when}, ${plural(-days, 'day')} ago`;
  if (days === 0) return `${when}, today`;
  return `${when}, ${plural(days, 'day')} from now`;
}

/** How many of the finding's Epic actions are in which state: "Coding work queue item: waiting for approval". One
 * action done in snapshot mode says where it went ("sent to Dr. Okoro's In Basket (simulated)"). */
function actionState(actions: CodingAction[], live: Live): string | null {
  if (!actions.length) return null;
  const states = actions.map((a) => lowerFirst(stateLabel(a, live.live?.get(a.action_id)?.state ?? null)));
  const sent = live.mode === 'snapshot' && actions.length === 1 ? live.live?.get(actions[0].action_id) : undefined;
  if (sent?.state === 'done' && sent.status_label) return `${actions[0].kind_label}: ${lowerFirst(sent.status_label.replace(/^Query sent\b/, 'Sent'))}`;
  if (actions.length === 1) return `${actions[0].kind_label}: ${states[0]}`;
  const counts = [...states.reduce((m, s) => m.set(s, (m.get(s) ?? 0) + 1), new Map<string, number>())];
  return `${actions.length} Epic actions: ${counts.length === 1 ? counts[0][0] : counts.map(([s, n]) => `${n} ${s}`).join(', ')}`;
}

function paymentText(f: CodingFinding): string {
  if (f.kind === 'level_review' || f.review) return 'No payment change claimed';
  if (f.payment_delta === null || f.payment_delta === undefined) return isQuestion(f) ? "Payment depends on the physician's answer" : 'No payment change';
  return Math.abs(f.payment_delta) < 0.005 ? 'No payment change' : `${fmtDeltaCents(f.payment_delta)} when corrected`;
}

/** Critical, Urgent or Review: the issue's badge. */
export function Severity({ f }: { f: CodingFinding }) {
  const open = isOpen(f);
  const urgent = isUrgent(f);
  return (
    <>
      {f.critical && open && <span className="cd-sev crit">Critical</span>}
      {urgent && (
        <span className="cd-sev urgent" title={f.urgency ?? undefined}>
          Urgent
        </span>
      )}
      {!(f.critical && open) && !urgent && <span className="cd-sev review">{open ? 'Review' : f.status_label || 'Closed'}</span>}
    </>
  );
}

/** One tag for a table's Difference column: Critical, else Urgent, else Review. */
export function SevTag({ f }: { f: CodingFinding }) {
  const s = severity(f);
  return <span className={`cd-sev ${s === 'crit' ? 'crit' : s}`}>{s === 'crit' ? 'Critical' : s === 'urgent' ? 'Urgent' : isOpen(f) ? 'Review' : f.status_label || 'Closed'}</span>;
}

/** A labelled part of an issue's details: the label on the left, the content beside it. */
function BoxSec({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="cd-box-sec">
      <h4 className="cd-box-h">{title}</h4>
      <div className="cd-box-c">{children}</div>
    </div>
  );
}

/** The issue's severity as a word, for its left rule: critical, urgent or review. */
export function severity(f: CodingFinding): 'crit' | 'urgent' | 'review' {
  return f.critical && isOpen(f) ? 'crit' : isUrgent(f) ? 'urgent' : 'review';
}

/** A speaker as the visit block names them: "Bret Collier, the patient", "Dr. Okoro", "Melissa Brandt (daughter)". */
function speakerText(speaker: string, role: string | null | undefined): string {
  return (role ?? '').toLowerCase() === 'patient' && !/patient/i.test(speaker) ? `${speaker}, the patient` : speaker;
}

/** A plain line read as a sentence: "Memory deficit; no dementia diagnosis." */
const asSentence = (s: string) => (/[.?!]$/.test(s.trim()) ? s.trim() : `${s.trim()}.`);

/**
 * What was said in the visit beside what the signed notes say. The turns are grouped under their recording, and each
 * opens in the reader at that turn; each quote opens its note with the words marked. The notes' plain reading leads the
 * right-hand column, and a quote says its own only where it differs; the signed notes read for it are named, and when
 * none of them says it, the column says so.
 */
export function VisitSaid({ c, v, focus, onOpen, whose }: { c: CodingBundle; v: VisitCompare; focus: Focus | null; onOpen: (fo: Focus) => void; whose: Whose }) {
  const item = (cit: CodingCitation, key: string, words: string, src: ReactNode, title: string) => {
    const r = citationFocus(cit);
    const fo = r && 'focus' in r ? r.focus : null;
    const on = !!fo && sameFocus(focus, fo);
    return (
      <li key={key}>
        <button
          type="button"
          className={`cd-cite cd-vc-item${on ? ' on' : ''}`}
          title={title}
          onClick={(e) => {
            e.stopPropagation();
            if (fo) onOpen(fo);
          }}
        >
          <q>{words}</q>
          <span className="cd-vc-src">
            {src} <span className="go">{on ? 'In the reader' : 'Read'}</span>
          </span>
        </button>
      </li>
    );
  };
  // The turns under the recording they were said in.
  const recordings = [...new Set(v.said.map((x) => x.transcript_id))].map((id) => ({ t: c.transcripts.find((x) => x.transcript_id === id), turns: v.said.filter((x) => x.transcript_id === id) }));
  return (
    <div className="cd-vc">
      <div className="cd-vc-col">
        <h5 className="cd-vc-h">What was said in the visit</h5>
        {recordings.map(({ t, turns }) => {
          const from = t ? whose(t) : null;
          return (
            <div key={t?.transcript_id ?? turns[0].label} className="cd-vc-rec">
              <div className="cd-vc-rec-h">
                {t?.title ?? withoutKeys(turns[0].label)}
                {t?.start ? `, recorded ${fmtWhen(t.start)}` : ''}
                {from ? ` · ${from}` : ''}
              </div>
              <ul className="cd-vc-list">
                {turns.map((cit) => {
                  const u = t?.turns.find((x) => x.turn === cit.turn);
                  const words = cit.quote ? completeQuote(u?.text ?? null, cit.quote) : (u?.text ?? withoutKeys(cit.label));
                  const src = (
                    <>
                      {u ? speakerText(u.speaker, u.role) : 'Turn'} · turn {cit.turn}
                      {u?.ts ? `, ${fmtTime(u.ts)}` : ''}
                    </>
                  );
                  return item(cit, `t:${cit.transcript_id}:${cit.turn}`, words, src, 'Open the turn in the evidence reader');
                })}
              </ul>
            </div>
          );
        })}
      </div>
      <div className="cd-vc-col">
        <h5 className="cd-vc-h">What the signed note says</h5>
        {(v.noteSays || !v.notes.length) && <p className="cd-vc-says">{v.noteSays ? asSentence(v.noteSays) : 'Not mentioned in the signed notes.'}</p>}
        {v.notes.length > 0 && (
          <ul className="cd-vc-list">
            {v.notes.map((cit) => {
              const n = c.notes.find((x) => x.note_id === cit.note_id);
              const from = n ? whose(n) : null;
              const own = cit.detail?.trim() && cit.detail.trim() !== v.shared && cit.detail.trim() !== v.noteSays ? withoutKeys(cit.detail.trim()) : null;
              const src = (
                <>
                  {n?.title ?? withoutKeys(cit.label)}
                  {n?.author ? `, ${n.author}` : ''}
                  {n?.signed ? `, signed ${fmtWhen(n.signed)}` : ''}
                  {from ? ` · ${from}` : ''}
                  {own ? ` · ${own}` : ''}
                </>
              );
              return item(cit, `n:${cit.note_id}:${cit.start ?? cit.quote}`, completeQuote(n?.text ?? null, cit.quote ?? ''), src, 'Open the note in the evidence reader, with the words marked');
            })}
          </ul>
        )}
        {v.searched.length > 0 && (
          <p className="cd-vc-read">
            {v.notes.length || v.noteSays ? 'Signed notes read: ' : 'Signed notes searched: '}
            {v.searched.map((n, i) => (
              <span key={n.note_id}>
                {i > 0 && '; '}
                <button
                  type="button"
                  className="link"
                  title="Open the note in the evidence reader"
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpen({ lane: 'notes', id: n.note_id });
                  }}
                >
                  {n.title}
                </button>
                {n.author ? `, ${n.author}` : ''}
              </span>
            ))}
          </p>
        )}
      </div>
      <p className="cd-vc-foot">Codes come only from the signed note. What was said in the visit can start a question to the physician.</p>
    </div>
  );
}

/** A question's In Basket query when the export carries its text: it reads in full in the issue's details. */
function queryOf(f: CodingFinding, actions: CodingAction[]): CodingAction | null {
  if (!isQuestion(f)) return null;
  return actions.find((a) => isQuery(a) && !!(a.query?.question || a.query?.text)) ?? null;
}

/**
 * An issue's details, in the row under the code row (or the records row) it is about, shown while that row is open:
 * the plain summary, then the change (the codes, the payment, "Goes out tonight" when it is urgent, the state of its
 * Epic action), a small line with its account, its claim in section 3 and the coding worklist, then what's wrong and
 * why (for a question the visit's recording raised, what was said beside what the signed note says), a question's
 * query with its Send query, why it matters, the evidence, how it was found, the other Epic actions and, closed until
 * asked for, the technical details. The row carries the number; where a row has two issues, each names its own.
 */
export function IssueDetails({
  c,
  f,
  n,
  many,
  techKey,
  on,
  focus,
  live,
  onSelect,
  whose,
  claimId,
  onClaim,
  act,
}: {
  c: CodingBundle;
  f: CodingFinding;
  /** "2.1.3" */
  n: string;
  /** For an issue that changes a claim: its Accept change, in place of Approve on its claim action, and what it does. */
  act?: { button: ReactNode; note: string | null } | null;
  /** The row has more than one issue, so the details name theirs. */
  many: boolean;
  /** The outline key of its technical details. */
  techKey: string;
  /** The claim it is about, and a way to open its row in section 3. */
  claimId?: string | null;
  onClaim?: (id: string) => void;
  on: boolean;
  focus: Focus | null;
  live: Live;
  onSelect: (id: string, focus?: Focus) => void;
  whose: Whose;
}) {
  const [tech, setTech] = useOpen(techKey, false, false);
  const actions = findingActions(c, f);
  // A question's In Basket query reads in full under what's wrong, with its Send query; its other actions stay below.
  const query = queryOf(f, actions);
  const others = query ? actions.filter((a) => a.action_id !== query.action_id) : actions;
  const visit = visitCompare(c, f);
  const why = whyText(f);
  const found = withoutKeys(foundByText(f));
  const quality = qualityText(f.quality);
  const fb = f.found_by;
  const change = changeText(c, f);
  const state = actionState(actions, live);
  const panel = `cd-why-${f.finding_id}`;
  const rules = [
    ...(fb?.rules ?? []),
    ...f.citations.filter((x) => isRule(x) && x.rule_id && !(fb?.rules ?? []).some((r) => r.rule_id === x.rule_id)).map((x) => ({ rule_id: x.rule_id!, version: x.rule_version, title: x.label, url: x.url })),
  ];
  const meta = [
    change ? <span className="cd-code">{change}</span> : null,
    paymentText(f),
    isUrgent(f) && f.urgency_label ? <span className="cd-urgent-label">{f.urgency_label}</span> : null,
    isOpen(f) ? null : f.status_label || f.status,
    state,
  ].filter(Boolean);
  return (
    <div className="cd-idet" role="region" aria-label={`Details of issue ${n}`}>
      <p className="cd-idet-sum">
        {many && (
          <>
            <span className="cd-idet-n">{n}</span>
            <SevTag f={f} />{' '}
          </>
        )}
        {withoutKeys(f.summary)}
      </p>
      {meta.length > 0 && (
        <p className="cd-idet-meta">
          {meta.map((x, i) => (
            <span key={i}>
              {i > 0 && ' · '}
              {x}
            </span>
          ))}
        </p>
      )}
      <div className="cd-issue-ctx">
        <span>
          {f.account_label ?? [f.har ? `Hospital account ${f.har}` : null, f.claim_id ? `claim ${f.claim_id}` : null].filter(Boolean).join(', ')}
          {claimId && onClaim && (
            <>
              {' · '}
              <button type="button" className="link" onClick={() => onClaim(claimId)}>
                Claim {claimId} in section 3
              </button>
            </>
          )}
        </span>
        <a className="link" href={worklistUrl(c, f.finding_id)} target="_blank" rel="noreferrer">
          Open in the coding worklist ↗
        </a>
      </div>
      <BoxSec title="What's wrong and why">
        {visit && <VisitSaid c={c} v={visit} focus={on ? focus : null} onOpen={(fo) => onSelect(f.finding_id, fo)} whose={whose} />}
        <dl className="cd-kv">
          <dt>Coded</dt>
          <dd className="cd-change">{codesText(f.coded, f.value_coded)}</dd>
          <dt>Record supports</dt>
          <dd className="cd-change">
            {f.review ? (
              <span>
                Depends on the coder's review: <span className="cd-code">{f.review.if_high ?? '–'}</span> if the visit was high complexity,{' '}
                <span className="cd-code">{f.review.if_moderate ?? '–'}</span> if moderate
              </span>
            ) : (
              (bundledText(c, f) ?? codesText(f.supported, f.value_supported))
            )}
          </dd>
          {why && (
            <>
              <dt>Why</dt>
              <dd className="cd-finding-why">{why}</dd>
            </>
          )}
        </dl>
      </BoxSec>
      {query && (
        <BoxSec title="Question to the physician">
          <QueryCard q={query.query!} fold />
          <ActionRows actions={[query]} live={live} compact queryShown />
        </BoxSec>
      )}
      <BoxSec title="Why it matters">
        <dl className="cd-kv">
          {f.critical && (
            <>
              <dt>Critical because</dt>
              <dd style={{ color: 'var(--c-alert)' }}>
                {f.critical_reasons.length ? f.critical_reasons.map((r) => <div key={r}>{withoutKeys(r)}</div>) : 'Marked critical by the review'}
              </dd>
            </>
          )}
          {f.urgency && (
            <>
              <dt>Timing</dt>
              <dd className="t-muted">{f.urgency}</dd>
            </>
          )}
          <dt>Payment</dt>
          <dd>
            <span className={f.payment_delta ? 'num' : 't-muted'}>{paymentText(f)}</span>
            {f.from_drg && f.to_drg && f.from_drg !== f.to_drg && (
              <span>
                {' '}
                · <T k="DRG" /> {f.from_drg} to {f.to_drg}
              </span>
            )}
            {f.at_risk ? <span className="num"> · {fmtUsdCents(f.at_risk)} at risk if the payer denies it</span> : null}
            {f.payment_note && <div className="t-faint">{withoutKeys(f.payment_note)}</div>}
            {f.recovery_note && <div className="t-muted">{withoutKeys(f.recovery_note)}</div>}
          </dd>
          {quality && (
            <>
              <dt>Quality</dt>
              <dd>{quality}</dd>
            </>
          )}
          {f.deadline && (
            <>
              <dt>Deadline</dt>
              <dd className="num">{deadlineText(f.deadline, c.asOf)}</dd>
            </>
          )}
        </dl>
      </BoxSec>
      <BoxSec title={`Evidence it rests on (${dedupeCitations(f.citations).length})`}>
        <Citations c={c} cits={f.citations} focus={on ? focus : null} onOpen={(fo) => onSelect(f.finding_id, fo)} whose={whose} />
      </BoxSec>
      <BoxSec title="How this was found">
        <p className="cd-part-p">{found || <span className="t-faint">The engine's record of how it found this is not in the export yet.</span>}</p>
        {fb?.checks?.length ? <p className="cd-part-p t-faint">Checks passed: {fb.checks.join('; ')}.</p> : null}
      </BoxSec>
      {(!query || others.length > 0 || act) && (
        <BoxSec title={`${query ? 'Other Epic action' : 'Epic action'}${others.length > 1 ? 's' : ''}`}>
          {others.length ? (
            <ActionRows
              actions={others}
              live={live}
              compact
              accept={act ? { can: isClaimAction, node: () => act.button, note: () => act.note } : undefined}
              // Accepted onto a draft claim: the claim correction's next step is on that claim, in section 3.
              onClaim={(a) => isClaimAction(a) && !!acceptedClaim(f)}
              noteFor={(a) => (isClaimAction(a) && acceptedClaim(f) ? `Accepted ${acceptedClaim(f)!.text}. Its next step is on the claim, in section 3.` : null)}
            />
          ) : (
            <p className="cd-part-p t-muted">{f.epic_action ?? 'None drafted yet'}</p>
          )}
          {act && !others.some(isClaimAction) && (
            <div className="cd-idet-act">
              {act.button}
              {act.note && <span className="cd-note-fine">{act.note}</span>}
            </div>
          )}
        </BoxSec>
      )}
      <div className="cd-box-sec">
        <h4 className="cd-box-h">
          <button type="button" className="cd-box-techbtn" aria-expanded={tech} aria-controls={`${panel}-tech`} onClick={() => setTech(!tech)}>
            <ChevronDown size={13} strokeWidth={2} className={`cd-why-chev${tech ? ' open' : ''}`} aria-hidden />
            Technical details
          </button>
        </h4>
        <div id={`${panel}-tech`} className="cd-box-c" hidden={!tech}>
          <dl className="cd-kv cd-tech-kv">
            <dt>Finding</dt>
            <dd>
              <span className="cd-id">{f.finding_id}</span> · {f.kind}
              {f.record ? ` · ${f.record}` : ''}
              {f.confidence ? ` · confidence ${f.confidence}` : ''}
            </dd>
            {rules.length > 0 && (
              <>
                <dt>Rules</dt>
                <dd>
                  {rules.map((r, i) => (
                    <span key={`${r.rule_id}:${i}`}>
                      {i > 0 && '; '}
                      <a className="link" href={libraryUrl(c, r.rule_id)} target="_blank" rel="noreferrer">
                        <span className="cd-id">{r.rule_id}</span>
                      </a>{' '}
                      {ruleName({ rule_id: '', version: r.version, title: withoutKeys(r.title) || r.rule_id })}
                    </span>
                  ))}
                </dd>
              </>
            )}
            {fb && (
              <>
                <dt>Path</dt>
                <dd>
                  {fb.path}
                  {fb.model ? ` · AI reader ${fb.model}` : ''}
                  {fb.prompt_version ? `, prompt version ${fb.prompt_version}` : ''}
                </dd>
              </>
            )}
            {actions.length > 0 && (
              <>
                <dt>Epic actions</dt>
                <dd>
                  {actions.map((a, i) => (
                    <span key={a.action_id}>
                      {i > 0 && ', '}
                      <span className="cd-id">{a.action_id}</span> {a.kind}
                    </span>
                  ))}
                </dd>
              </>
            )}
            <dt>Tables</dt>
            <dd className="cd-id">Patient360.p360_coding_finding, p360_coding_action; Bronze_Clarity HSP_ACCOUNT, HSP_ACCT_DX_LIST, ARPB_TRANSACTIONS, HNO_INFO</dd>
          </dl>
        </div>
      </div>
    </div>
  );
}

/**
 * A line's details when it has no issue of its own: one plain sentence on why the record supports it, where it sits on
 * its claim (linked to section 3) or why it isn't on one, the issue it is part of, the evidence it rests on (numbered,
 * opening in the reader, as an issue's) and how it was found; for a code that can go on a claim, its Add to claim.
 */
export function LineSupport({
  c,
  x,
  n,
  place,
  act,
  parts,
  numbers,
  techKey,
  focus,
  onOpen,
  whose,
  onClaim,
  onIssue,
}: {
  c: CodingBundle;
  x: CodingCode;
  /** "2.1.7" */
  n: string;
  place: { on: boolean; claims: string[]; ref: string | null };
  act: ReactNode;
  /** The issues it is part of, whose details are on another line. */
  parts: CodingFinding[];
  numbers: Map<string, string>;
  techKey: string;
  focus: Focus | null;
  onOpen: (fo: Focus) => void;
  whose: Whose;
  onClaim: (claimId: string) => void;
  onIssue: (id: string) => void;
}) {
  const [tech, setTech] = useOpen(techKey, false, false);
  const cits = dedupeCitations(x.citations ?? []);
  const fb = x.support_found_by ?? null;
  const found = withoutKeys(foundByText({ found_by: fb }));
  const panel = `cd-lt-${lineId(x)}`;
  const sentence = x.support_summary
    ? withoutKeys(x.support_summary)
    : x.blocked_by
      ? "It is what the query's answer would add; the record doesn't say it yet."
      : x.supported
        ? 'The record supports this code.'
        : "The record doesn't support this code as billed.";
  const query = x.blocked_by ? numbers.get(x.blocked_by) : undefined;
  return (
    <div className="cd-idet" role="region" aria-label={`Details of line ${n}`}>
      <p className="cd-idet-sum">{sentence}</p>
      <p className="cd-idet-meta">
        {place.on && place.claims.length ? (
          <>
            On claim{' '}
            {place.claims.map((id, i) => (
              <span key={id}>
                {i > 0 && ', '}
                <button type="button" className="link" onClick={() => onClaim(id)}>
                  {id}
                </button>
              </span>
            ))}
            {place.ref ? ` as ${lowerFirstWord(place.ref)}` : ''}
          </>
        ) : place.on ? (
          <>On the account{place.ref ? ` as ${lowerFirstWord(place.ref)}` : ''}</>
        ) : (
          <>
            Not on a claim{x.claim_state ? ` · ${x.claim_state}` : ''}
            {x.can_add === false && x.can_add_reason ? ` · ${x.can_add_reason}` : ''}
          </>
        )}
        {x.anesthesia_minutes ? ` · ${x.anesthesia_minutes} minutes of anesthesia` : ''}
        {query && x.blocked_by && (
          <>
            {' · '}
            <button type="button" className="link" onClick={() => onIssue(x.blocked_by!)}>
              Query {query}
            </button>
          </>
        )}
      </p>
      {parts.map((f) => (
        <p key={f.finding_id} className="cd-idet-meta">
          Part of{' '}
          <button type="button" className="link" onClick={() => onIssue(f.finding_id)}>
            {numbers.get(f.finding_id) ?? 'an issue'}
          </button>
          : {withoutKeys(f.summary)}
        </p>
      ))}
      {act && <div className="cd-idet-act">{act}</div>}
      <BoxSec title={`Evidence it rests on (${cits.length})`}>
        {cits.length ? (
          <Citations c={c} cits={cits} focus={focus} onOpen={onOpen} whose={whose} />
        ) : (
          <p className="cd-part-p t-faint">The export lists no evidence for this line yet.</p>
        )}
      </BoxSec>
      <BoxSec title="How this was found">
        <p className="cd-part-p">{found || <span className="t-faint">The export doesn't say how this line was checked yet.</span>}</p>
        {fb?.checks?.length ? <p className="cd-part-p t-faint">Checks passed: {fb.checks.join('; ')}.</p> : null}
      </BoxSec>
      <div className="cd-box-sec">
        <h4 className="cd-box-h">
          <button type="button" className="cd-box-techbtn" aria-expanded={tech} aria-controls={`${panel}-tech`} onClick={() => setTech(!tech)}>
            <ChevronDown size={13} strokeWidth={2} className={`cd-why-chev${tech ? ' open' : ''}`} aria-hidden />
            Technical details
          </button>
        </h4>
        <div id={`${panel}-tech`} className="cd-box-c" hidden={!tech}>
          <dl className="cd-kv cd-tech-kv">
            <dt>Line</dt>
            <dd>
              <span className="cd-id">{x.code_row_id ?? 'not in the export'}</span>
              {x.kind ? ` · ${x.kind}` : ''} · {x.record}
            </dd>
            {x.source_ref && (
              <>
                <dt>In Epic</dt>
                <dd className="cd-id">{x.source_ref}</dd>
              </>
            )}
            {(fb?.rules ?? []).length > 0 && (
              <>
                <dt>Rules</dt>
                <dd>
                  {(fb?.rules ?? []).map((r, i) => (
                    <span key={`${r.rule_id}:${i}`}>
                      {i > 0 && '; '}
                      <a className="link" href={libraryUrl(c, r.rule_id)} target="_blank" rel="noreferrer">
                        <span className="cd-id">{r.rule_id}</span>
                      </a>{' '}
                      {ruleName({ rule_id: '', version: r.version, title: withoutKeys(r.title) || r.rule_id })}
                    </span>
                  ))}
                </dd>
              </>
            )}
            {fb && (
              <>
                <dt>Path</dt>
                <dd>
                  {fb.path}
                  {fb.model ? ` · AI reader ${fb.model}` : ''}
                </dd>
              </>
            )}
            <dt>Tables</dt>
            <dd className="cd-id">Patient360.p360_coding_code, p360_coding_code_citation</dd>
          </dl>
        </div>
      </div>
    </div>
  );
}

/** "Diagnosis 2" as "diagnosis 2", "Line 3" as "line 3". */
const lowerFirstWord = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);

/**
 * Section 3: the episode's claims as a table, one row per claim, grouped by the encounter they bill under a tinted
 * header row (3.1, 3.2); claims and items billed for the episode as a whole have their own group. A row reads across:
 * the claim, its type, the payer, where it is (built, sent, accepted, paid), the charges, the expected payment as the
 * record supports with the difference, what was paid and its open issues. Opening a row shows, in an inset panel
 * under it, the claim's numbers and dates, the 835 remittance as a receipt, the history as a timeline and the codes on
 * the claim, each pointing back to its line in section 2. What hasn't happened yet says so ("Not submitted yet", "No
 * remittance yet"). A draft made in the coding command center says what it changes and where each change came from,
 * gets its second review when it raises the expected payment, and is submitted (Simulated) or discarded from here.
 */
import { ChevronRight } from 'lucide-react';
import { Fragment, useMemo, useState, type ReactNode } from 'react';

import { AcceptedCount, cap, lowerFirst, plural, Sim } from '@/components/patient/coding/bits';
import type { ClaimWork } from '@/components/patient/coding/claimApi';
import { errOf, Refusal } from '@/components/patient/coding/ClaimBuilder';
import { issueEdge } from '@/components/patient/coding/Codes';
import { useOpen } from '@/components/patient/coding/outline';
import type { CodingBundle, CodingCode, CodingEpisode, CodingFinding } from '@/components/patient/coding/types';
import { byNumber, claimLines, isDraftHere, isSent, lineCode, needsReview, spansDays, type ClaimLine, type ClaimX } from '@/lib/codingClaims';
import {
  acceptedClaim,
  claimGroups,
  claimProgress,
  claimSummary,
  episodeItems,
  fmtDay,
  fmtDeltaCents,
  fmtRange,
  fmtUsdCents,
  fmtWhen,
  isAccepted,
  isOpen,
  isQuestion,
  lineId,
  statusWord,
  type ClaimGroup,
  type ClaimProgress,
  type ClaimRow,
  type EpisodeItem,
} from '@/lib/codingView';

const COLS = 9;

/** Built, sent, accepted, paid: dots joined by a line, the current one marked, its date under it. */
export function Progress({ p }: { p: ClaimProgress }) {
  const said = p.steps.map((s) => `${s.label} ${s.state === 'todo' ? 'not yet' : s.state === 'bad' ? 'failed' : s.date ? fmtDay(s.date, true) : 'done'}`).join(', ');
  // Paid reads green; built and not sent yet (drafted, pending) reads as waiting.
  const at = p.steps.find((s) => s.state === 'current')?.key;
  const tone = at === 'paid' ? ' good' : at === 'built' || !at ? ' wait' : '';
  return (
    <div className={`cd-prog${p.bad ? '' : tone}`} role="img" aria-label={`Progress: ${said}`} title={said}>
      <div className="cd-prog-dots" aria-hidden>
        {p.steps.map((s, i) => (
          <Fragment key={s.key}>
            {i > 0 && <span className={`cd-prog-line${s.state === 'todo' ? '' : ' done'}`} />}
            <span className={`cd-prog-dot ${s.state}`} />
          </Fragment>
        ))}
      </div>
      <div className={`cd-prog-label${p.bad ? ' bad' : ''}`}>{p.label}</div>
    </div>
  );
}

function TypeBadge({ form, account }: { form: string | null; account: string }) {
  if (!form) return <span className="cd-type pro">Physician charges</span>;
  return form === '837I' ? <span className="cd-type fac">Facility · 837I</span> : <span className="cd-type pro">{account === 'hospital' ? 'Facility' : 'Physician'} · 837P</span>;
}

/** The issues on a claim: a chip with their count that opens the first one's row in section 2. */
function IssueChip({ issues, accepted, onIssue }: { issues: CodingFinding[]; accepted: CodingFinding[]; onIssue: (f: CodingFinding) => void }) {
  const done = <AcceptedCount accepted={accepted} onIssue={onIssue} />;
  if (!issues.length) return accepted.length ? done : <span className="t-faint">None</span>;
  const critical = issues.some((f) => f.critical);
  return (
    <>
      <button
        type="button"
        className={`cd-count${critical ? ' crit' : ' open'}`}
        onClick={(e) => {
          e.stopPropagation();
          onIssue(issues[0]);
        }}
        title={issues.map((f) => f.summary).join('\n')}
      >
        {plural(issues.length, 'issue')}
        {critical ? `, ${issues.filter((f) => f.critical).length} critical` : ''}
      </button>
      {accepted.length > 0 && <div className="cd-cell-sub">{done}</div>}
    </>
  );
}

/** A history note's plain message and the X12 code the export appends to it ("… for processing. · A2:20"). */
function splitCode(note: string | null): [string, string | null] {
  if (!note) return ['', null];
  const m = /^(.*?)\s+·\s+([^·]{1,16})$/.exec(note.trim());
  return m ? [m[1], m[2]] : [note, null];
}

function Dl({ rows }: { rows: [string, ReactNode, string?][] }) {
  return (
    <dl className="cd-dl">
      {rows.map(([k, v, none]) => (
        <Fragment key={k}>
          <dt>{k}</dt>
          <dd>{v === null || v === undefined || v === '' ? <span className="cd-placeholder">{none ?? '–'}</span> : v}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

/** Where a claim was highlighted from: a line's Claim column, naming the line. */
export type ClaimHl = { claim: string; line: string | null } | null;

const KIND_HEAD: Record<string, string> = { dx: 'Diagnoses', px: 'Procedures', service: 'Service lines' };

function modText(m: ClaimLine['modifiers']): string {
  const list = Array.isArray(m) ? m : (m ?? '').split(',').map((x) => x.trim());
  return list.filter(Boolean).map((x) => `-${x}`).join('');
}

/**
 * The codes on a claim: its diagnoses (sequence, POA on a facility claim, code, name), procedures and service lines,
 * each with the number of the encounter line it comes from (a link back) and its state there: agrees, or the issue on
 * it. A draft made here also marks what it adds, removes or changes.
 */
function ClaimCodes({
  c,
  cl,
  lineNo,
  numbers,
  hl,
  toLine,
  onIssue,
}: {
  c: CodingBundle;
  cl: ClaimX;
  lineNo: Map<string, string>;
  numbers: Map<string, string>;
  hl: ClaimHl;
  toLine: (id: string) => void;
  onIssue: (f: CodingFinding) => void;
}) {
  const lines = claimLines(c, cl);
  const codes = useMemo(() => new Map(c.codes.map((x) => [lineId(x), x])), [c.codes]);
  const findings = useMemo(() => new Map(c.findings.map((f) => [f.finding_id, f])), [c.findings]);
  // POA goes on an inpatient facility claim's diagnoses; an outpatient one, and a physician's, carry none.
  const facility = cl.form === '837I' && lines.some((l) => l.kind === 'dx' && !!l.poa);
  const issuesOf = (x: CodingCode | undefined) =>
    [...new Set([...(x?.finding_ids ?? []), x?.finding_id].filter((id): id is string => !!id))].map((id) => findings.get(id)).filter((f): f is CodingFinding => !!f && isOpen(f));
  const acceptedOf = (x: CodingCode | undefined) =>
    [...new Set([...(x?.finding_ids ?? []), x?.finding_id].filter((id): id is string => !!id))].map((id) => findings.get(id)).filter((f): f is CodingFinding => !!f && isAccepted(f));
  // A claim that bills several days or visits (a stay, a global obstetric package) dates each service line, with where
  // it was given when the claim says.
  const spans = spansDays(lines);
  const kinds = ['dx', 'px', 'service'].filter((k) => lines.some((l) => l.kind === k));
  const charged = lines.some((l) => l.charge !== null && l.charge !== undefined);
  if (!lines.length) return <p className="cd-placeholder">No codes are listed for this claim yet.</p>;
  return (
    <table className="cd-clines">
      <thead>
        <tr>
          <th className="w-[68px]">On claim</th>
          <th className="w-[112px]">Code</th>
          <th>What it means</th>
          {facility && <th className="w-[44px]">POA</th>}
          {charged && <th className="num w-[96px]">Charge</th>}
          <th className="w-[76px]">From</th>
          <th className="w-[200px]">State</th>
        </tr>
      </thead>
      {kinds.map((k) => (
        <tbody key={k}>
          <tr className="cd-clines-k">
            <td colSpan={5 + (facility ? 1 : 0) + (charged ? 1 : 0)}>{KIND_HEAD[k] ?? k}</td>
          </tr>
          {lines
            .filter((l) => l.kind === k)
            .map((l, i) => {
              const id = l.code_row_id;
              const x = id ? codes.get(id) : undefined;
              const from = id ? lineNo.get(id) : undefined;
              const issues = issuesOf(x);
              const on = !!hl && hl.claim === cl.claim_id && !!id && hl.line === id;
              return (
                <tr
                  key={`${id ?? l.code}:${i}`}
                  id={id ? `cd-cl-${cl.claim_id}-${id}` : undefined}
                  className={`${on ? 'on' : ''}${l.change === 'removed' ? ' removed' : ''}`}
                  aria-current={on ? 'true' : undefined}
                >
                  <td>{l.seq ?? ''}</td>
                  <td className="cd-code">
                    {lineCode(l)}
                    {modText(l.modifiers)}
                  </td>
                  <td>
                    {l.label ?? x?.label ?? ''}
                    {l.pointer_codes?.length ? <span className="t-faint"> · for {l.pointer_codes.join(', ')}</span> : null}
                    {l.minutes ? <span className="t-faint"> · {l.minutes} min</span> : l.units && l.units > 1 ? <span className="t-faint"> · {l.units} units</span> : null}
                    {l.code && l.revenue_code ? <span className="t-faint"> · rev {l.revenue_code}</span> : null}
                    {spans && l.kind === 'service' && l.dos && (
                      <div className="cd-cell-sub">
                        {fmtDay(l.dos)}
                        {l.place_of_service ? `, ${posText(l.place_of_service)}` : ''}
                      </div>
                    )}
                  </td>
                  {facility && <td>{l.poa ?? (k === 'dx' ? <span className="t-faint">–</span> : '')}</td>}
                  {charged && <td className="num">{l.charge !== null && l.charge !== undefined ? fmtUsdCents(l.charge) : <span className="t-faint">–</span>}</td>}
                  <td>
                    {from && id ? (
                      <button type="button" className="link cd-cl-from" onClick={() => toLine(id)} title="Open the line in section 2">
                        {from}
                      </button>
                    ) : (
                      <span className="t-faint">–</span>
                    )}
                  </td>
                  <td>
                    {l.change ? (
                      <span className={`cd-chg ${l.change}`}>{l.change === 'added' ? 'Added' : l.change === 'removed' ? 'Removed' : 'Changed'}</span>
                    ) : null}
                    {l.change && l.note && l.note.trim().toLowerCase() !== l.change && <span className="t-muted"> {l.note}</span>}
                    {!l.change &&
                      (issues.length ? (
                        issues.map((f, j) => (
                          <span key={f.finding_id}>
                            {j > 0 && ', '}
                            <button type="button" className="link" onClick={() => onIssue(f)} title={f.summary}>
                              {isQuestion(f) ? 'Query' : 'Issue'} {numbers.get(f.finding_id) ?? ''}
                            </button>
                          </span>
                        ))
                      ) : acceptedOf(x).length ? (
                        acceptedOf(x).map((f, j) => (
                          <span key={f.finding_id} className="cd-count-acc">
                            {j > 0 && ', '}
                            <button type="button" className="link" onClick={() => onIssue(f)} title={f.summary}>
                              Issue {numbers.get(f.finding_id) ?? ''}
                            </button>{' '}
                            accepted {acceptedClaim(f)?.text ?? ''}
                          </span>
                        ))
                      ) : x && !x.supported ? (
                        <span className="cd-neg">Not supported</span>
                      ) : (
                        <span className="t-muted">Agrees</span>
                      ))}
                  </td>
                </tr>
              );
            })}
        </tbody>
      ))}
    </table>
  );
}

/** CMS place of service codes on the demo's claims, in words. */
const POS: Record<string, string> = {
  '11': 'office',
  '19': 'outpatient hospital, off campus',
  '21': 'inpatient hospital',
  '22': 'outpatient hospital',
  '23': 'emergency department',
  '24': 'ambulatory surgical center',
  '25': 'birthing center',
};
const posText = (code: string) => (POS[code] ? `${POS[code]} (place of service ${code})` : `place of service ${code}`);

/** Another claim named in a row (the one a replacement replaces, or the one replacing it), opening that claim's row. */
function ClaimRef({ id, onClaim }: { id: string; onClaim: (id: string) => void }) {
  return (
    <button
      type="button"
      className="link whitespace-nowrap"
      onClick={(e) => {
        e.stopPropagation();
        onClaim(id);
      }}
    >
      {id}
    </button>
  );
}

/**
 * A draft made here: Submit (simulated) and Discard, with what they say back. A draft that raises the expected payment
 * needs a second review first, shown as the step before Submit with Approve as coding supervisor (simulated). Submit
 * waits for the review and for a facility claim's itemized charges; anything else the command center refuses when it
 * checks the claim again is listed reason by reason.
 */
function DraftBar({ cl, work, numbers }: { cl: ClaimX; work: ClaimWork | null; numbers: Map<string, string> }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [refused, setRefused] = useState<ReturnType<typeof errOf> | null>(null);
  const review = needsReview(cl);
  const approved = (cl.history ?? []).find((h) => /second review approved/i.test(h.event)) ?? null;
  const incomplete = cl.complete === false;
  const waits = review ? 'Waits for the second review.' : incomplete ? 'Waits for the itemized charges on the account.' : null;
  const run = async (verb: 'approve' | 'submit' | 'discard') => {
    if (!work) return;
    setBusy(verb);
    setSaid(null);
    setRefused(null);
    try {
      if (verb === 'approve') await work.approve(cl.claim_id);
      else if (verb === 'submit') await work.submit(cl.claim_id);
      else await work.discard(cl.claim_id);
      setSaid(
        verb === 'approve'
          ? 'Approved. It can be submitted now.'
          : verb === 'submit'
            ? work.mode === 'snapshot'
              ? 'Sent to the clearinghouse (simulated). The 999, 277CA and 835 follow in the history as they come in.'
              : 'Submitted. The clearinghouse and the payer answer in the history as they come in.'
            : 'Discarded. The issues it accepted are open again.'
      );
    } catch (e) {
      setRefused(errOf(e));
    } finally {
      setBusy(null);
    }
  };
  const submit = (
    <button type="button" className="btn btn-primary" disabled={!work || !!busy || !!waits} title={waits ?? undefined} onClick={() => void run('submit')}>
      {busy === 'submit' ? 'Submitting' : 'Submit (simulated)'}
    </button>
  );
  const steps = review || !!approved;
  return (
    <div className="cd-draft">
      <div className="cd-draftbar">
        <span>
          <b>{cl.frequency === '7' ? 'Draft replacement' : 'Draft claim'}</b>
          {cl.version && cl.version > 1 ? `, version ${cl.version}` : ''}, {work?.mode === 'snapshot' ? 'saved in Epic' : 'made in the coding command center'} · <Sim />
        </span>
        {!steps && submit}
        <button type="button" className="link" disabled={!work || !!busy} onClick={() => void run('discard')}>
          Discard draft
        </button>
        {!steps && waits && <span className="cd-note-fine">{waits}</span>}
      </div>
      {steps && (
        <ol className="cd-dsteps">
          <li className={review ? 'now' : 'done'}>
            <span className="cd-dsteps-n">1</span>
            <span className="cd-dsteps-t">
              <b>Second review</b>
              {review
                ? ': it raises the expected payment, so a coding supervisor checks it before it goes out.'
                : `: approved${approved?.ts ? ` ${fmtWhen(approved.ts, true)}` : ''}${approved?.source ? ` by ${approved.source}` : ''}.`}
            </span>
            {review && (
              <button type="button" className="btn btn-primary" disabled={!work || !!busy} onClick={() => void run('approve')}>
                {busy === 'approve' ? 'Approving' : 'Approve as coding supervisor (simulated)'}
              </button>
            )}
          </li>
          <li className={review ? 'todo' : 'now'}>
            <span className="cd-dsteps-n">2</span>
            <span className="cd-dsteps-t">
              <b>Submit</b>: {waits ? lowerFirst(waits) : 'sends it through the clearinghouse to the payer.'}
            </span>
            {submit}
          </li>
        </ol>
      )}
      {incomplete && <p className="cd-note-fine">Incomplete: the account has no itemized charges yet, so the 837 can't be built.</p>}
      {!work && <p className="cd-note-fine">Start the coding command center (port 8774) to submit it.</p>}
      {said && <p className="cd-note-fine">{said}</p>}
      {refused && <Refusal numbers={numbers} {...refused} />}
    </div>
  );
}

/** Under an open row: the claim's numbers and dates, the remittance as a receipt, the history as a timeline. */
function ClaimDetail({
  c,
  r,
  items,
  plan,
  numbers,
  lineNo,
  hl,
  work,
  toLine,
  onIssue,
}: {
  c: CodingBundle;
  r: ClaimRow;
  items: EpisodeItem[];
  plan: string | null;
  numbers: Map<string, string>;
  lineNo: Map<string, string>;
  hl: ClaimHl;
  work: ClaimWork | null;
  toLine: (id: string) => void;
  onIssue: (f: CodingFinding) => void;
}) {
  const cl = r.claim as ClaimX | null;
  const submitted = cl?.submitted ?? cl?.billed_on ?? null;
  const remits = cl?.remittances ?? [];
  const history = cl?.history ?? [];
  const freq = cl?.frequency === '7' ? `Replacement${cl.original_claim_id ? ` of ${cl.original_claim_id}` : ''}` : cl?.frequency === '8' ? 'Void' : cl ? 'Original' : null;
  const changes = cl?.changes ?? [];
  const fromText = (ch: { finding_id?: string | null; code_row_id?: string | null }) =>
    ch.finding_id && numbers.get(ch.finding_id) ? `issue ${numbers.get(ch.finding_id)}` : ch.code_row_id && lineNo.get(ch.code_row_id) ? `line ${lineNo.get(ch.code_row_id)}` : null;
  return (
    <div className="cd-inset cd-claim-detail">
      {cl && isDraftHere(cl) && <DraftBar cl={cl} work={work} numbers={numbers} />}
      {/* Sent from here, in snapshot mode: where it went, and what follows. */}
      {cl && work?.mode === 'snapshot' && cl.created_here && isSent(cl.status) && (
        <div className="cd-draft">
          <div className="cd-draftbar">
            <span>
              Sent to the clearinghouse (simulated)
              {cl.status.toLowerCase() === 'paid' ? '; the payer has paid it (835).' : '. The 999, 277CA and 835 follow in the history as they come in.'}
            </span>
          </div>
        </div>
      )}
      <div>
        <div className="cd-inset-h">Claim</div>
        <Dl
          rows={[
            ['Payer', cl?.payer ?? r.account.payer ?? (plan ? `${plan}, the plan on the episode's other claims` : null), 'Not on file'],
            ['Payer claim number', cl?.payer_claim_id ? <span className="cd-id">{cl.payer_claim_id}</span> : null, submitted ? 'No payer claim number yet' : 'Assigned when the payer receives it'],
            ['Submitted', submitted ? fmtDay(submitted, true) : null, 'Not submitted yet'],
            ['Accepted (277CA)', cl?.accepted ? fmtDay(cl.accepted, true) : cl?.rejection_reason ? <span className="cd-bad">Rejected: {cl.rejection_reason}</span> : null, submitted ? 'Not accepted yet' : 'Not sent yet'],
            [
              'Paid (835)',
              cl?.paid_on || cl?.paid_amount != null ? `${cl?.paid_on ? fmtDay(cl.paid_on, true) : 'Paid'}${cl?.paid_amount != null ? `, ${fmtUsdCents(cl.paid_amount)}` : ''}` : cl?.denial_reason ? <span className="cd-bad">Denied: {cl.denial_reason}</span> : null,
              'No remittance yet',
            ],
            ['Service dates', cl?.from ? fmtRange(cl.from, cl.to) : null],
            ['Claim', [freq, cl?.type_of_bill ? `type of bill ${cl.type_of_bill}` : null].filter(Boolean).join(', ') || null],
            ...(cl?.complete === false ? ([['Claim document', <span className="cd-warn">Incomplete: no itemized charges on the account yet</span>]] as [string, ReactNode][]) : []),
            [
              'Expected payment',
              r.expectedBilled !== null ? `${fmtUsdCents(r.expectedBilled)} as billed, ${fmtUsdCents(r.expected)} as the record supports` : r.expected !== null ? fmtUsdCents(r.expected) : null,
              'Not priced in this review',
            ],
            [
              'Issues',
              r.issues.length || r.accepted.length ? (
                <>
                  {r.issues.map((f, i) => (
                    <span key={f.finding_id}>
                      {i > 0 && ', '}
                      <button type="button" className="link" onClick={() => onIssue(f)} title={f.summary}>
                        {numbers.get(f.finding_id) ?? f.kind_label}
                      </button>
                      {f.critical ? <span className="cd-crit-dot" title="Critical" /> : null}
                    </span>
                  ))}
                  {!r.issues.length && 'None open'}
                  {r.accepted.length > 0 && (
                    <span className="cd-count-acc">
                      {' '}
                      · accepted:{' '}
                      {[...r.accepted].sort((a, z) => byNumber(numbers.get(a.finding_id), numbers.get(z.finding_id))).map((f, i) => (
                        <span key={f.finding_id}>
                          {i > 0 && ', '}
                          <button type="button" className="link" onClick={() => onIssue(f)} title={f.status_label ?? f.summary}>
                            {numbers.get(f.finding_id) ?? f.kind_label}
                          </button>
                        </span>
                      ))}{' '}
                      {acceptedClaim(r.accepted[0])?.text ?? ''}
                    </span>
                  )}
                </>
              ) : null,
              'None open',
            ],
          ]}
        />
      </div>
      <div>
        <div className="cd-inset-h">Remittance (835)</div>
        {remits.length ? (
          remits.map((x) => (
            <div key={x.remit_id} className="cd-receipt">
              <div className="cd-receipt-h">
                {x.paid_on ? fmtDay(x.paid_on, true) : 'Posted'}
                {x.payer_claim_number && <span className="cd-id"> · {x.payer_claim_number}</span>}
              </div>
              <table>
                <tbody>
                  {(
                    [
                      ['Charged', x.charged],
                      ['Allowed', x.allowed],
                      ['Paid by the plan', x.paid],
                      ['Patient share', x.patient_responsibility],
                    ] as [string, number | null][]
                  ).map(([k, v]) => (
                    <tr key={k} className={k === 'Paid by the plan' ? 'total' : undefined}>
                      <td>{k}</td>
                      <td className="num">{fmtUsdCents(v)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {x.adjustments && <p className="cd-receipt-note">{x.adjustments}</p>}
              {x.remarks && <p className="cd-receipt-note">{x.remarks}</p>}
            </div>
          ))
        ) : (
          <p className="cd-placeholder">{cl?.denial_reason ? 'Denied; see the history' : 'No remittance yet'}</p>
        )}
      </div>
      <div>
        <div className="cd-inset-h">History</div>
        {history.length ? (
          <ol className="cd-vtl">
            {history.map((h, i) => {
              const [msg, code] = splitCode(h.note);
              const bad = /rejected|denied/i.test(h.event);
              return (
                <li key={`${h.ts}:${h.event}:${i}`} className={bad ? 'bad' : undefined}>
                  <div className="cd-vtl-h">
                    <span className="num">{h.ts ? fmtDay(h.ts, true) : ''}</span> <b>{h.event}</b>
                    {h.source && <span className="t-faint"> · {h.source}</span>}
                  </div>
                  {msg && (
                    <div className="cd-vtl-msg">
                      {msg}
                      {code && <span className="cd-hist-code"> {code}</span>}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        ) : (
          <p className="cd-placeholder">{submitted ? 'No history yet' : 'Not submitted yet, so no history'}</p>
        )}
      </div>
      {cl && changes.length > 0 && (
        <div className="cd-claim-wide">
          <div className="cd-inset-h">{cl && isDraftHere(cl) ? 'What this draft changes' : 'What this claim changes'}</div>
          <ul className="cd-builder-changes">
            {changes.map((ch, i) => {
              const from = fromText(ch);
              return (
                <li key={`${ch.text}:${i}`}>
                  {ch.text}
                  {from && <span className="t-faint"> · from {from}</span>}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {cl && (
        <div className="cd-claim-wide">
          <div className="cd-inset-h">Codes on this claim</div>
          <ClaimCodes c={c} cl={cl} lineNo={lineNo} numbers={numbers} hl={hl} toLine={toLine} onIssue={onIssue} />
        </div>
      )}
      {items.map((it) => (
        <div key={it.code} className="cd-claim-item">
          <div className="cd-inset-h">
            Billed for the episode: <span className="cd-code">{it.code}</span> {it.label} · {cap(it.status)}
          </div>
          <p className="cd-part-p">
            {it.note ? `${cap(it.note)}${/[.!?]$/.test(it.note) ? '' : '.'}` : 'One code for the routine prenatal care, the delivery and the postpartum care, billed once.'}
            {it.source && (
              <>
                {' '}
                {it.source.url ? (
                  <a className="link" href={it.source.url} target="_blank" rel="noreferrer">
                    {it.source.label} ↗
                  </a>
                ) : (
                  <span>{it.source.label}</span>
                )}
              </>
            )}
          </p>
        </div>
      ))}
    </div>
  );
}

/** A claim's row, and its details under it when open. */
function ClaimTableRow({
  c,
  r,
  n,
  alt,
  epKey,
  plan,
  items,
  numbers,
  lineNo,
  hl,
  work,
  toLine,
  onIssue,
  onClaim,
}: {
  c: CodingBundle;
  r: ClaimRow;
  n: string;
  alt: boolean;
  epKey: string;
  plan: string | null;
  items: EpisodeItem[];
  numbers: Map<string, string>;
  lineNo: Map<string, string>;
  hl: ClaimHl;
  work: ClaimWork | null;
  toLine: (id: string) => void;
  onIssue: (f: CodingFinding) => void;
  onClaim: (id: string) => void;
}) {
  const id = r.claim?.claim_id ?? r.account.account_id;
  const [open, setOpen] = useOpen(`${epKey}:claim:${id}`, false);
  const cl = r.claim as ClaimX | null;
  const made = cl ? isDraftHere(cl) || !!cl.created_here : false;
  // A draft made here takes the issues it accepted off the list: it is what fixes them.
  const taken = new Set([...(cl?.changes ?? []).map((ch) => ch.finding_id), ...(cl?.lines ?? []).map((l) => l.finding_id)].filter(Boolean));
  const rr = made ? { ...r, issues: r.issues.filter((f) => !taken.has(f.finding_id)) } : r;
  const delta = r.expected !== null && r.expectedBilled !== null ? r.expected - r.expectedBilled : null;
  const detail = `cd-claim-d-${id}`;
  const payer = cl?.payer ?? r.account.payer ?? plan;
  return (
    <>
      <tr id={`cd-claim-${id}`} className={`cd-row${alt ? ' alt' : ''}${open ? ' open' : ''}${issueEdge(rr.issues)}`} onClick={() => setOpen(!open)}>
        <td className="cd-row-n">
          <button
            type="button"
            className="cd-row-btn"
            aria-expanded={open}
            aria-controls={detail}
            aria-label={`${open ? 'Hide' : 'Show'} claim ${cl?.claim_id ?? 'charges'} details`}
            onClick={(e) => {
              e.stopPropagation();
              setOpen(!open);
            }}
          >
            <ChevronRight size={14} strokeWidth={2} className={`cd-o-chev${open ? ' open' : ''}`} aria-hidden />
            <span>{n}</span>
          </button>
        </td>
        <td>
          {cl ? <span className="cd-claim-id">{cl.claim_id}</span> : <span className="font-medium whitespace-nowrap">Not on a claim yet</span>}
          {cl && made && (
            <div className="cd-cell-sub">
              {cl.frequency === '7' && cl.original_claim_id ? (
                <>
                  Replaces <ClaimRef id={cl.original_claim_id} onClaim={onClaim} />
                </>
              ) : work?.mode === 'snapshot' ? (
                'Saved in Epic'
              ) : (
                'Made here'
              )}
              {cl.version && cl.version > 1 ? (
                <>
                  {' · '}
                  <span className="whitespace-nowrap">version {cl.version}</span>
                </>
              ) : null}
            </div>
          )}
          {cl && !made && cl.replaced_by && (
            <div className="cd-cell-sub">
              Replaced by <ClaimRef id={cl.replaced_by} onClaim={onClaim} />
            </div>
          )}
          {cl && !made && !cl.replaced_by && cl.version && cl.version > 1 && <div className="cd-cell-sub">Version {cl.version}</div>}
          {items.length > 0 && <div className="cd-cell-sub">Global package {items.map((x) => x.code).join(', ')}</div>}
        </td>
        <td>
          <TypeBadge form={cl?.form ?? null} account={r.account.kind} />
        </td>
        <td className="cd-payer">
          {payer ? (
            <span className={!cl?.payer && !r.account.payer ? 't-muted' : undefined} title={!cl?.payer && !r.account.payer ? "The plan on the episode's other claims" : undefined}>
              {payer}
            </span>
          ) : (
            <span className="t-faint">Payer not on file</span>
          )}
        </td>
        <td>
          <Progress p={claimProgress(cl, r.account.billing_status)} />
        </td>
        <td className="num">{r.charges !== null ? fmtUsdCents(r.charges) : <span className="t-faint">–</span>}</td>
        <td className="num">
          {r.expected !== null ? fmtUsdCents(r.expected) : <span className="t-faint">Not priced</span>}
          {delta !== null && Math.abs(delta) >= 0.005 && <div className={`cd-cell-sub ${delta < 0 ? 'cd-neg' : 'cd-pos'}`}>{fmtDeltaCents(delta)}</div>}
        </td>
        <td className="num">{cl?.paid_amount != null ? fmtUsdCents(cl.paid_amount) : <span className="t-faint">–</span>}</td>
        <td>
          <IssueChip issues={rr.issues} accepted={rr.accepted} onIssue={onIssue} />
        </td>
      </tr>
      <tr id={detail} className={`cd-detail${issueEdge(rr.issues)}`} hidden={!open}>
        <td colSpan={COLS}>
          <ClaimDetail c={c} r={rr} items={items} plan={plan} numbers={numbers} lineNo={lineNo} hl={hl} work={work} toLine={toLine} onIssue={onIssue} />
        </td>
      </tr>
    </>
  );
}

function GroupRow({ g, n }: { g: ClaimGroup; n: string }) {
  const har = g.rows.find((r) => r.account.kind === 'hospital')?.account;
  const issues = new Set(g.rows.flatMap((r) => r.issues.map((f) => f.finding_id))).size;
  return (
    <tr className={`cd-grp${g.episodeLevel ? ' episode' : ''}`}>
      <td colSpan={COLS}>
        <span className="cd-grp-n">{n}</span>
        {g.episodeLevel ? (
          <>
            <span className="cd-grp-tag">Episode-level</span>
            <b>Billed for the episode as a whole</b>
            <span className="t-muted"> · covers {g.encs.map((e) => e.label.toLowerCase()).join(' and ')}</span>
          </>
        ) : (
          <>
            <b>{g.encs[0].label}</b>
            <span className="t-muted"> · {fmtRange(g.encs[0].start, g.encs[0].end)}</span>
          </>
        )}
        <span className="t-muted"> · </span>
        <span className="cd-id">CSN {g.encs.map((e) => e.csn).join(', ')}</span>
        <span className="t-muted"> · {har ? `Hospital account ${har.har ?? har.account_id}` : 'No hospital account'}</span>
        {issues > 0 && <span className="cd-grp-issues"> · {plural(issues, 'open issue')} on these claims</span>}
      </td>
    </tr>
  );
}

export function ClaimsSection({
  c,
  ep,
  epKey,
  numbers,
  lineNo,
  hl,
  work,
  onIssue,
  toLine,
  onClaim,
}: {
  c: CodingBundle;
  ep: CodingEpisode;
  epKey: string;
  /** Each open issue's number in section 2, and each line's. */
  numbers: Map<string, string>;
  lineNo: Map<string, string>;
  /** The claim and line a Claim column link opened. */
  hl: ClaimHl;
  /** The command center's claim work, when it answers. */
  work: ClaimWork | null;
  onIssue: (f: CodingFinding) => void;
  toLine: (id: string) => void;
  /** Opens another claim's row (a replacement's original). */
  onClaim: (id: string) => void;
}) {
  const groups = useMemo(() => claimGroups(c, ep), [c, ep]);
  const items = useMemo(() => episodeItems(c, ep), [c, ep]);
  const sum = useMemo(() => claimSummary(groups), [groups]);
  // The plan the episode's other claims go to, for charges that aren't on a claim yet.
  const plan = useMemo(() => {
    const payers = [...new Set(groups.flatMap((g) => g.rows.map((r) => r.claim?.payer ?? r.account.payer)).filter((x): x is string => !!x))];
    return payers.length === 1 ? payers[0] : null;
  }, [groups]);
  // Items whose claim is in the table go with that claim; any other one is a row of its own.
  const claimIds = new Set(groups.flatMap((g) => g.rows.map((r) => r.claim?.claim_id)).filter(Boolean));
  const loose = items.filter((it) => !it.claim_id || !claimIds.has(it.claim_id));
  if (!groups.length && !items.length) return <p className="t-faint">No claims on this episode yet.</p>;
  return (
    <div>
      <p className="cd-sum-line">
        <b>{plural(sum.claims, 'claim')}</b>
        {sum.byStatus.map(([s, n]) => (
          <span key={s}>
            {' '}
            · {n} {statusWord(s)}
          </span>
        ))}
        <span>
          {' '}
          · <b className="num">{fmtUsdCents(sum.charged)}</b> charged · <b className="num">{fmtUsdCents(sum.paid)}</b> paid
        </span>
        {sum.unbilled > 0 && <span> · {fmtUsdCents(sum.unbilled)} in charges not on a claim yet</span>}
      </p>
      <p className="cd-note-fine mb-2">
        Progress runs built, sent, accepted by the payer (277CA) and paid (835). A facility claim (837I) bills the hospital
        account; physician claims (837P) bill each physician's services. Open a row for its remittance, its history and
        the codes on it, each linked back to its line in section 2. Simulated.
      </p>
      <table className="cd-tbl cd-ctbl">
        <thead>
          <tr>
            <th className="w-[80px]">#</th>
            <th className="min-w-[124px]">Claim</th>
            <th className="w-[130px]">Type</th>
            <th className="w-[170px]">Payer</th>
            <th className="w-[130px]">Progress</th>
            <th className="num w-[104px]">Charges</th>
            <th className="num w-[124px]">Expected payment</th>
            <th className="num w-[90px]">Paid</th>
            <th className="w-[150px]">Issues</th>
          </tr>
        </thead>
        {groups.map((g, k) => (
          <tbody key={g.key}>
            <GroupRow g={g} n={`3.${k + 1}`} />
            {g.rows.map((r, i) => (
              <ClaimTableRow
                key={r.claim?.claim_id ?? r.account.account_id}
                c={c}
                r={r}
                n={`3.${k + 1}.${i + 1}`}
                alt={i % 2 === 1}
                epKey={epKey}
                plan={plan}
                items={items.filter((it) => it.claim_id && it.claim_id === r.claim?.claim_id)}
                numbers={numbers}
                lineNo={lineNo}
                hl={hl}
                work={work}
                toLine={toLine}
                onIssue={onIssue}
                onClaim={onClaim}
              />
            ))}
          </tbody>
        ))}
        {loose.length > 0 && (
          <tbody>
            <tr className="cd-grp episode">
              <td colSpan={COLS}>
                <span className="cd-grp-n">{`3.${groups.length + 1}`}</span>
                <span className="cd-grp-tag">Episode-level</span>
                <b>Items billed for the episode as a whole</b>
              </td>
            </tr>
            {loose.map((it, i) => (
              <tr key={it.code} className={`cd-row static${i % 2 ? ' alt' : ''}`}>
                <td className="cd-row-n">
                  <span className="cd-row-pad">{`3.${groups.length + 1}.${i + 1}`}</span>
                </td>
                <td>
                  <span className="cd-claim-id">{it.code}</span>
                  <div className="cd-cell-sub">{it.label}</div>
                </td>
                <td colSpan={7} className="t-muted">
                  {cap(it.status)}
                  {it.note ? ` · ${it.note}` : ''}
                </td>
              </tr>
            ))}
          </tbody>
        )}
      </table>
    </div>
  );
}

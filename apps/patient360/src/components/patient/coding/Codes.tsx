/**
 * Codes by encounter: for each encounter, every line on its hospital account and its professional claims next to what
 * the signed record supports, numbered in claim order (2.1.1, 2.1.2 …), then the records and questions. Every line
 * opens: an issue to what's wrong and why, any other line to why the record supports it and the evidence it rests on.
 * The Claim column says where each line is billed, linking to the claim in section 3. A line that can go on a claim,
 * or whose issue changes one, has a checkbox; what's selected goes to the claim builder from the bar at the foot of
 * the encounter (ClaimBuilder.tsx). The DRG for an inpatient stay, the payment for each encounter and the episode
 * total follow. Inpatient stays have a principal diagnosis, POA and the DRG roles; other encounters a first-listed
 * diagnosis.
 */
import { ChevronRight } from 'lucide-react';
import { Fragment, useMemo, type ReactNode } from 'react';

import { AcceptedCount, cap, plural, T } from '@/components/patient/coding/bits';
import { ClaimBuilder, SavedNote, SelectionBar, useEpisodeWork } from '@/components/patient/coding/ClaimBuilder';
import { kindOf } from '@/components/patient/coding/EpisodeTimeline';
import { severity, SevTag } from '@/components/patient/coding/Findings';
import { useOpen, useOpenAll } from '@/components/patient/coding/outline';
import type { CodingAccount, CodingBundle, CodingCode, CodingEncounter, CodingEpisode, CodingFinding } from '@/components/patient/coding/types';
import { changesClaim, isSent, linePick, type ClaimLine, type ClaimX, type LinePick } from '@/lib/codingClaims';
import {
  acceptedClaim,
  chargeGroup,
  CODE_STATE_LABEL,
  hospitalRows,
  codeState,
  isAccepted,
  isCharge,
  isRevenueOnly,
  onDraftClaim,
  codeWithModifiers,
  drgRole,
  emptyLayout,
  encounterType,
  episodeMoney,
  findingActions,
  isOpen,
  isQuestion,
  isUrgent,
  fmtDay,
  fmtDeltaCents,
  fmtRange,
  fmtUsdCents,
  hospitalCodes,
  isInpatient,
  lineClaims,
  lineId,
  lineState,
  onClaim,
  serviceCategory,
  serviceLines,
  termsForCodes,
  type EncBlock,
  type EncIssueLayout,
  type EncRow,
  type RowIssues,
  type Money,
  type ServiceLine,
  type Term,
} from '@/lib/codingView';

export const NO_HAR = 'Billed by the physician group on a professional claim; no hospital account';

function YesNo({ v }: { v: boolean }) {
  return v ? <span>Yes</span> : <span className="t-faint">No</span>;
}

/** What the record supports; for a level under review, the coder decides; a line pended for the note's signature
 * waits for it; a line an open query would add depends on the answer. */
function Supports({ x }: { x: CodingCode }) {
  if (isRevenueOnly(x)) return <span className="t-faint" title="A charge with no CPT or HCPCS code: there is no code to check">–</span>;
  if (x.blocked_by) return <span className="t-muted">Depends on the answer</span>;
  if (x.line_status === 'review') return <span className="t-muted">Coder decides</span>;
  if (x.line_status === 'pending' && /sign/i.test(`${x.claim_state ?? ''} ${x.line_note ?? ''}`)) return <span className="t-muted whitespace-nowrap">Pending signature</span>;
  return <YesNo v={x.supported} />;
}

/** A line's place on its claim, for the Claim column and the line's details. */
export interface LinePlace {
  on: boolean;
  claims: string[];
  /** "Diagnosis 2", "Line 3": the export's claim_ref, or counted from the claim's order. */
  ref: string | null;
}

export function linePlace(x: CodingCode, refs: Map<string, string>, fallback: string | null): LinePlace {
  const on = onClaim(x);
  const claims = lineClaims(x);
  return { on, claims: claims.length ? claims : on && fallback ? [fallback] : [], ref: x.claim_ref ?? refs.get(lineId(x)) ?? null };
}

/** What a line in the tables needs: the numbers, the details of its issues or of its support, the keys it is
 * remembered by, and ways to select an issue, to bring an issue or a claim into view, and the drafts made here. */
export interface IssueCtx {
  /** Each issue's number: its line's, with a letter when the line has two (2.3.1a). */
  numbers: Map<string, string>;
  /** Each line's number by its id. */
  lineNo: Map<string, string>;
  /** An issue's details, for the row under its line; `many` when the line has more than one; `act` its Accept change. */
  details: (f: CodingFinding, many: boolean, act: { button: ReactNode; note: string | null } | null) => ReactNode;
  /** A line's details when it has no issue of its own: why the record supports it, where it is billed, the evidence. */
  support: (x: CodingCode, n: string, place: LinePlace, act: ReactNode, parts: CodingFinding[]) => ReactNode;
  rowKey: (f: CodingFinding) => string;
  lineKey: (id: string) => string;
  /** The issue the record has selected (`?e=`). */
  selected: string | null;
  /** Opening a row selects its issue, which shows its first piece of evidence in the reader. */
  select: (id: string) => void;
  /** Opens an issue's row and brings it into view; `near` scrolls no further than needed. */
  jump: (id: string, near?: boolean) => void;
  /** Opens a claim in section 3, highlighting one of its lines. */
  toClaim: (claimId: string, line?: string | null) => void;
  /** What drafts made here do to lines, by line id, and the issues they accepted. */
  drafts: Map<string, { claim: ClaimX; line: ClaimLine }>;
  accepted: Map<string, ClaimX>;
  /** The line's own button ("Add to claim", "Accept change"), with what it does beside it unless `compact`, and that
   * on its own. */
  act: (pick: LinePick, compact?: boolean) => ReactNode;
  actNote: (pick: LinePick) => string | null;
}

const RANK = { crit: 0, urgent: 1, review: 2 } as const;
const worst = (list: CodingFinding[]) => list.map(severity).sort((a, z) => RANK[a] - RANK[z])[0] ?? 'review';

/** A row's issues: those it carries (their details open under it), those it is only part of, and open questions. */
function rowIssues(ri: RowIssues | undefined): { under: CodingFinding[]; parts: CodingFinding[]; questions: CodingFinding[] } {
  return { under: ri?.under ?? [], parts: (ri?.refs ?? []).filter((f) => !isQuestion(f)), questions: (ri?.refs ?? []).filter(isQuestion) };
}

/** The difference in a word: Missed, Not supported, POA differs, Bundled, Pending, Coder review, Principal order. */
function diffWord(x: CodingCode, f: CodingFinding): string {
  if (f.kind === 'level_review' || x.line_status === 'review') return 'Coder review';
  if (f.kind === 'sequencing') return 'Principal order';
  if (f.kind === 'poa') return 'POA differs';
  const s = codeState(x);
  // A claim-changing issue on a code the record doesn't support (or supports and the claim lacks) says so first.
  if (f.change_kind && f.change_kind !== 'none' && (s === 'unsupported' || s === 'missed')) return CODE_STATE_LABEL[s];
  if (x.line_status === 'flagged') return /included in/i.test(x.line_note ?? '') ? 'Bundled' : 'Flagged for review';
  if (x.line_status === 'pending') return 'Pending';
  return s !== 'agree' ? CODE_STATE_LABEL[s] : cap(f.kind_label || f.kind);
}

/** The code's own state, where no issue is on it: agrees, a difference, pending, or a coder's review. */
function PlainDifference({ x }: { x: CodingCode }) {
  if (isRevenueOnly(x)) return <span className="t-faint text-[12px]">No code to check</span>;
  const s = codeState(x);
  if (x.line_status === 'flagged') return <span className="cd-chip missed">Flagged for review</span>;
  if (x.line_status === 'review') return <span className="cd-chip review">Coder review</span>;
  if (x.line_status === 'pending') return <span className="cd-chip">Pending</span>;
  if (s === 'agree') return <span className="t-faint text-[12px]">Agrees</span>;
  return <span className={`cd-chip ${s}`}>{CODE_STATE_LABEL[s]}</span>;
}

/** A link in the Difference column to an issue's row elsewhere ("Part of 2.3.3", "Query open, 2.1.5"). */
function IssueLink({ id, ctx, near, children }: { id: string; ctx: IssueCtx; near?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      className="link cd-diff-q"
      onClick={(e) => {
        e.stopPropagation();
        ctx.jump(id, near);
      }}
    >
      {children}
    </button>
  );
}

/**
 * The difference column: each issue the line carries, as its tag and the difference in a word (with its letter when
 * there are two), and "Accepted, on draft claim X" once a draft made here takes it; the issue it is part of; for a
 * line an open query would add, the query it waits for; otherwise the code's own state.
 */
function DiffCell({ x, ri, ctx }: { x: CodingCode; ri: RowIssues | undefined; ctx: IssueCtx }) {
  const { under, parts, questions } = rowIssues(ri);
  const waits = x.blocked_by && !questions.some((f) => f.finding_id === x.blocked_by) ? x.blocked_by : null;
  return (
    <span className="cd-diff">
      {under.map((f, i) => {
        // Accepted onto a draft claim: where it went, as the command center says, or the draft that took it.
        const acc = acceptedClaim(f);
        const draft = ctx.accepted.get(f.finding_id);
        const claim = acc?.claim ?? (isOpen(f) ? null : draft?.claim_id) ?? null;
        return (
          <span key={f.finding_id} className="cd-diff-line">
            {under.length > 1 && <span className="cd-diff-letter">{String.fromCharCode(97 + i)}</span>}
            {claim ? (
              <>
                <span className="cd-accepted">Accepted</span>
                <button
                  type="button"
                  className="link cd-accepted-to"
                  title="Open the claim in section 3"
                  onClick={(e) => {
                    e.stopPropagation();
                    ctx.toClaim(claim, lineId(x));
                  }}
                >
                  {acc?.text ?? `on draft ${claim}`}
                </button>
              </>
            ) : (
              <>
                <SevTag f={f} />
                <span>{diffWord(x, f)}</span>
              </>
            )}
          </span>
        );
      })}
      {parts.map((f) => (
        <IssueLink key={f.finding_id} id={f.finding_id} ctx={ctx} near>
          Part of {ctx.numbers.get(f.finding_id) ?? 'another issue'}
        </IssueLink>
      ))}
      {waits ? (
        <IssueLink id={waits} ctx={ctx}>
          Waits for query {ctx.numbers.get(waits) ?? ''}
        </IssueLink>
      ) : (
        !under.length && !parts.length && !(x.blocked_by && questions.length) && <PlainDifference x={x} />
      )}
      {questions.map((f) => (
        <IssueLink key={f.finding_id} id={f.finding_id} ctx={ctx}>
          Query open, {ctx.numbers.get(f.finding_id)}
        </IssueLink>
      ))}
    </span>
  );
}

/** A row's class: its worst open issue's severity for the tint, untinted once its issues are accepted onto a draft,
 * part of another's, else its own difference. */
function rowCls(x: CodingCode, ri: RowIssues | undefined): string {
  const { under, parts } = rowIssues(ri);
  const open = under.filter(isOpen);
  if (open.length) return `diff sev-${worst(open)}`;
  if (under.length) return 'diff accepted';
  if (parts.length) return 'diff part';
  if (x.blocked_by) return 'waits';
  if (x.line_status === 'review') return 'review';
  if (x.line_status === 'pending') return '';
  if (x.line_status === 'flagged') return 'diff plain';
  return codeState(x) === 'agree' ? '' : 'diff plain';
}

/** Where the line is billed: its claim and place there, linked to section 3; or not on a claim, and why it can't go
 * on yet when it can't; and what a draft made here does to it. */
function ClaimCell({ x, place, ctx }: { x: CodingCode; place: LinePlace; ctx: IssueCtx }) {
  const id = lineId(x);
  const draft = ctx.drafts.get(id);
  const ref = place.ref?.replace(/\s*\((principal|first-listed)\)$/i, '') ?? null;
  // A diagnosis on two physician claims says its place on each ("C1-837P-01: Diagnosis 1, for Line 1; C1-837P-02: …").
  const each =
    place.claims.length > 1 && ref?.includes(':')
      ? new Map(
          ref.split(/;\s*/).flatMap((seg): [string, string][] => {
            const m = /^(\S+):\s*(.*)$/.exec(seg.trim());
            return m ? [[m[1], m[2]]] : [];
          })
        )
      : null;
  return (
    <span className="cd-claim-cell">
      {place.on && each?.size ? (
        place.claims.map((cid) => (
          <span key={cid} className="block">
            <button
              type="button"
              className="link cd-claim-link"
              title="Open the claim in section 3"
              onClick={(e) => {
                e.stopPropagation();
                ctx.toClaim(cid, id);
              }}
            >
              {cid}
            </button>
            {each.get(cid) && <span className="t-muted"> · {each.get(cid)}</span>}
          </span>
        ))
      ) : place.on && place.claims.length ? (
        <span>
          {place.claims.map((cid, i) => (
            <span key={cid}>
              {i > 0 && ', '}
              <button
                type="button"
                className="link cd-claim-link"
                title="Open the claim in section 3"
                onClick={(e) => {
                  e.stopPropagation();
                  ctx.toClaim(cid, id);
                }}
              >
                {cid}
              </button>
            </span>
          ))}
          {ref && <span className="t-muted"> · {ref}</span>}
        </span>
      ) : place.on ? (
        <span>On the account{ref ? ` · ${ref}` : ''}</span>
      ) : (
        <span className="t-muted">{x.claim_state ?? 'Not on a claim'}</span>
      )}
      {draft && (
        <span className="cd-cell-sub">
          {draft.line.change === 'removed' ? 'Removed on' : draft.line.change === 'added' ? 'Added to' : 'Changed on'} {isSent(draft.claim.status) ? '' : 'draft '}
          <button
            type="button"
            className="link"
            onClick={(e) => {
              e.stopPropagation();
              ctx.toClaim(draft.claim.claim_id, id);
            }}
          >
            {draft.claim.claim_id}
            {(draft.claim.version ?? 1) > 1 ? ` v${draft.claim.version}` : ''}
          </button>
        </span>
      )}
      {!place.on && x.can_add === false && x.can_add_reason && (
        <span id={`cd-cant-${id}`} className="cd-cell-sub">
          {x.can_add_reason}
        </span>
      )}
    </span>
  );
}

/**
 * A line of a code table (or the records table): a checkbox when it can go on a claim or its issue changes one, its
 * number with a chevron, then its cells. Clicking anywhere on it opens its details in a row beneath it, indented to its
 * first cell, and clicking again closes them; several can be open at once. A line with issues is tinted in its worst
 * issue's severity and opens to the issues; any other line opens to why the record supports it.
 */
function LineTr({
  id,
  n,
  ri,
  cls,
  cols,
  ctx,
  pick,
  support,
  hidden,
  children,
}: {
  id: string;
  n: string;
  ri: RowIssues | undefined;
  cls: string;
  /** Every column, the checkbox and number included. */
  cols: number;
  ctx: IssueCtx;
  pick: LinePick | null;
  /** The details of a line with no issue of its own, drawn when it opens. */
  support: () => ReactNode;
  /** Under a closed "Facility charges" row. */
  hidden?: boolean;
  children: ReactNode;
}) {
  const work = useEpisodeWork();
  const { under } = rowIssues(ri);
  const [states, setAll] = useOpenAll(under.map(ctx.rowKey), false);
  // A line's support stays closed on Expand all, which would open every line of every table.
  const [lineOpen, setLine] = useOpen(ctx.lineKey(id), false, false);
  const issues = under.length > 0;
  const open = issues ? states.some(Boolean) : lineOpen;
  const on = under.some((f) => f.finding_id === ctx.selected);
  const toggle = () => {
    if (!issues) return setLine(!lineOpen);
    setAll(!open);
    if (!open && !on) ctx.select(under[0].finding_id);
  };
  const panels = issues ? under.map((f) => `cd-why-${f.finding_id}`) : [`cd-ld-${id}`];
  const picked = !!pick && !!work?.isPicked(pick);
  // Each open issue that changes the claim accepts on its own from its details.
  const accept = (f: CodingFinding) => {
    if (!isOpen(f) || !pick || pick.add || (f.change_kind !== null && f.change_kind !== undefined && !changesClaim(f.change_kind))) return null;
    const one = { ...pick, apply: [f.finding_id] };
    return { button: ctx.act(one, true), note: ctx.actNote(one) };
  };
  return (
    <>
      <tr
        id={issues ? `cd-f-${under[0].finding_id}` : `cd-l-${id}`}
        className={`${cls} cd-line${issues ? ' cd-irow' : ''}${open ? ' open' : ''}${picked ? ' picked' : ''}`}
        aria-current={on ? 'true' : undefined}
        onClick={toggle}
        hidden={hidden}
      >
        <td className="cd-pick" onClick={(e) => e.stopPropagation()}>
          {pick && (
            <input
              type="checkbox"
              className="cd-check"
              checked={picked}
              disabled={!!pick.blocked}
              aria-label={`Select line ${n}`}
              aria-describedby={pick.blocked ? `cd-cant-${id}` : undefined}
              title={pick.blocked ?? (pick.add ? 'Select it to add to a claim' : 'Select it to accept the change')}
              onChange={() => work?.toggle(pick)}
            />
          )}
        </td>
        <td className="cd-no">
          {issues && <span id={`cd-l-${id}`} className="cd-anchor" />}
          {under.slice(1).map((f) => (
            <span key={f.finding_id} id={`cd-f-${f.finding_id}`} className="cd-anchor" />
          ))}
          <button
            type="button"
            className="cd-no-btn"
            aria-expanded={open}
            aria-controls={panels.join(' ')}
            aria-label={`Details of line ${n}`}
            onClick={(e) => {
              e.stopPropagation();
              toggle();
            }}
          >
            <ChevronRight size={13} strokeWidth={2.2} className={`cd-o-chev${open ? ' open' : ''}`} aria-hidden />
            <span>{n}</span>
          </button>
        </td>
        {children}
      </tr>
      {issues ? (
        under.map((f, i) => (
          <tr key={f.finding_id} id={`cd-why-${f.finding_id}`} className="cd-idetail" hidden={hidden || !states[i]}>
            <td colSpan={2} aria-hidden />
            <td colSpan={cols - 2}>{ctx.details(f, under.length > 1, accept(f))}</td>
          </tr>
        ))
      ) : (
        <tr id={`cd-ld-${id}`} className="cd-idetail" hidden={hidden || !open}>
          <td colSpan={2} aria-hidden />
          <td colSpan={cols - 2}>{open && support()}</td>
        </tr>
      )}
    </>
  );
}

function poaCell(x: CodingCode): ReactNode {
  if (x.family !== 'icd10cm' || (!x.poa && !x.poa_supported)) return <span className="t-faint">–</span>;
  if (x.poa && x.poa_supported && x.poa !== x.poa_supported) {
    return (
      <span className="whitespace-nowrap" style={{ color: 'var(--accent-ink)' }} title={`${x.poa} on the account, ${x.poa_supported} in the record`}>
        {x.poa} → {x.poa_supported}
        <span className="cd-cell-sub block">account → record</span>
      </span>
    );
  }
  return <span>{x.poa ?? x.poa_supported}</span>;
}

/**
 * The hospital account's codes, in claim order. Inpatient: POA and each diagnosis's role in the DRG. Outpatient:
 * neither. The account's itemized charges that need no look (`chargeGroup`) sit under one "Facility charges" row,
 * closed until it is opened, so a stay's fifty charge lines don't bury its codes; they keep their numbers.
 */
function HospitalTable({
  csn,
  layout,
  inpatient,
  fallback,
  ctx,
  total,
  claimId,
}: {
  csn: string;
  layout: EncIssueLayout;
  inpatient: boolean;
  fallback: string | null;
  ctx: IssueCtx;
  /** The account's charges, said on the facility charges row when every charge line is under it. */
  total: number | null;
  claimId: string | null;
}) {
  const codes = layout.codes;
  const group = chargeGroup(layout, inpatient);
  const [chargesOpen, setCharges] = useOpen(ctx.lineKey(`fc-${csn}`), false, false);
  const grouped = [...group].sort((a, z) => a - z);
  const allCharges = grouped.length === codes.filter(isCharge).length;
  const showHcc = codes.some((x) => x.hcc);
  // When the record puts a different diagnosis first than the account does, each says whose it is: the account's is
  // the one coded first (its role in the record follows), the record's the one the review puts first.
  const head = inpatient ? 'Principal' : 'First-listed';
  const isHead = (x: CodingCode) => drgRole(x, inpatient)?.label === head;
  const accountHeads = codes.filter((x) => x.family === 'icd10cm' && x.assigned && ['principal', 'first_listed'].includes((x.role ?? '').toLowerCase()));
  const split = new Set([...codes.filter(isHead), ...accountHeads]).size > 1;
  const roleOf = (x: CodingCode): { label: string; note: string | null; where: string | null } | null => {
    if (x.blocked_by) return null;
    const r = drgRole(x, inpatient);
    if (split && accountHeads.includes(x)) {
      const inRecord = r && r.label !== head ? r.label : !r && x.supported ? 'secondary' : null;
      return { label: head, where: 'on the account', note: inRecord ? `${inRecord} in the record` : null };
    }
    if (!r) return null;
    if (split && isHead(x)) return { ...r, where: 'in the record' };
    // A CC or MCC the record doesn't support counts only on the account (it set the billed DRG).
    if (x.assigned && !x.supported && (r.label === 'CC' || r.label === 'MCC')) return { ...r, where: 'on the account' };
    return { ...r, where: null };
  };
  const cols = 7 + (inpatient ? 2 : 0) + (showHcc ? 1 : 0);
  // The facility charges row takes one number; its lines are numbered under it (2.1.14.1).
  const chargesRow = grouped.length ? (
    <tr key="fc" className={`cd-fc${chargesOpen ? ' open' : ''}`} onClick={() => setCharges(!chargesOpen)}>
      <td className="cd-pick" aria-hidden />
      <td className="cd-no">
        <button
          type="button"
          className="cd-no-btn"
          aria-expanded={chargesOpen}
          aria-label={`${chargesOpen ? 'Hide' : 'Show'} the facility charges, ${layout.no.charges ?? ''}`}
          onClick={(e) => {
            e.stopPropagation();
            setCharges(!chargesOpen);
          }}
        >
          <ChevronRight size={13} strokeWidth={2.2} className={`cd-o-chev${chargesOpen ? ' open' : ''}`} aria-hidden />
          <span>{layout.no.charges}</span>
        </button>
      </td>
      <td colSpan={cols - 2}>
        <b>Facility charges</b> ({plural(grouped.length, 'line')})
        <span className="t-muted">
          {' '}
          ·{' '}
          {inpatient
            ? `the account's itemized charges${claimId ? ` on ${claimId}` : ''}, each under its revenue code${allCharges && total ? `: ${fmtUsdCents(total)} in all` : ''}. None has an issue.`
            : `charges with a revenue code and no CPT or HCPCS code${claimId ? `, on ${claimId}` : ''}: there is no code to check.`}
        </span>
        <span className="cd-fc-act">{chargesOpen ? 'Hide' : 'Show'}</span>
      </td>
    </tr>
  ) : null;
  return (
    <table className="tbl cd-codes">
      <thead>
        <tr>
          <th className="cd-pick">
            <span className="sr-only">Select</span>
          </th>
          <th className="cd-no">#</th>
          <th className="w-[84px]">Code</th>
          <th>What it means</th>
          {inpatient && (
            <th className="w-[66px]">
              <T k="POA" />
            </th>
          )}
          {inpatient && (
            <th className="w-[126px]">
              Role in the <T k="DRG" /> (<T k="CC/MCC" />)
            </th>
          )}
          {showHcc && (
            <th className="w-[64px]">
              <T k="HCC" />
            </th>
          )}
          <th className="w-[172px]">Claim</th>
          <th className="w-[88px]">Record supports</th>
          <th className="w-[162px]">Difference</th>
        </tr>
      </thead>
      <tbody>
        {hospitalRows(layout, inpatient).map((row) => {
          if (row === 'charges') return chargesRow;
          const i = row;
          const x = codes[i];
          const role = roleOf(x);
          const ri = layout.hospital.get(i);
          const n = layout.no.hospital[i];
          const id = lineId(x);
          const place = linePlace(x, layout.refs, fallback);
          const pick = linePick([x], ri?.under ?? [], n, rowIssues(ri).parts);
          const inGroup = group.has(i);
          const charge = isCharge(x) ? [fmtDay(x.date), x.units && x.units > 1 ? `${x.units} units` : null, x.revenue_code && !isRevenueOnly(x) ? `rev ${x.revenue_code}` : null].filter(Boolean).join(' · ') : '';
          return (
            <Fragment key={id}>
              <LineTr
                id={id}
                n={n}
                ri={ri}
                cls={`${rowCls(x, ri)}${inGroup ? ' cd-fc-line' : ''}`}
                cols={cols}
                ctx={ctx}
                pick={pick}
                hidden={inGroup && !chargesOpen}
                support={() => ctx.support(x, n, place, pick?.add ? ctx.act(pick) : null, rowIssues(ri).parts)}
              >
              <td className="cd-code">
                {isRevenueOnly(x) ? (
                  <>
                    <span className="t-faint">rev </span>
                    {x.code}
                  </>
                ) : x.family === 'cpt' || x.family === 'hcpcs' ? (
                  codeWithModifiers(x)
                ) : (
                  x.code
                )}
              </td>
              <td>
                {x.label && x.label !== x.code ? x.label : <span className="t-muted">{serviceCategory(x) ?? '–'}</span>}
                {x.family === 'icd10pcs' && <span className="t-faint"> · procedure</span>}
                {!inpatient && role && (
                  <span className={role.where ? 'cd-where' : 't-faint'}>
                    {' '}
                    · {role.label.toLowerCase()} diagnosis{role.where ? ` ${role.where}` : ''}
                    {role.note ? ` (${role.note})` : ''}
                  </span>
                )}
                {x.blocked_by && <div className="t-faint text-[12px]">What the query's answer would add</div>}
                {x.line_note && <div className="t-faint text-[12px]">{x.line_note}</div>}
                {charge && <div className="t-faint text-[12px]">{charge}</div>}
              </td>
              {inpatient && <td>{x.blocked_by ? <span className="t-faint">–</span> : poaCell(x)}</td>}
              {inpatient && (
                <td>
                  {role ? (
                    <>
                      <span className={role.label === 'Excluded' ? 't-muted' : role.where ? 'cd-where' : undefined}>
                        {role.label}
                        {role.where ? ` ${role.where}` : ''}
                      </span>
                      {role.note && <div className="t-faint text-[12px] leading-snug">{role.note}</div>}
                    </>
                  ) : (
                    <span className="t-faint">–</span>
                  )}
                </td>
              )}
              {showHcc && <td>{x.hcc ?? <span className="t-faint">–</span>}</td>}
              <td>
                <ClaimCell x={x} place={place} ctx={ctx} />
              </td>
              <td>
                <Supports x={x} />
              </td>
              <td>
                <DiffCell x={x} ri={ri} ctx={ctx} />
              </td>
              </LineTr>
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

/** The DRG once for the account: as billed, as the record supports, the difference, and any what-if the engine priced. */
function DrgBlock({ drg }: { drg: NonNullable<CodingAccount['drg']> }) {
  const { billed, supported } = drg;
  if (!billed && !supported) return null;
  const same = !!billed && !!supported && billed.drg === supported.drg;
  const delta = billed?.price !== null && billed?.price !== undefined && supported?.price !== null && supported?.price !== undefined ? supported.price - billed.price : null;
  const row = (label: string, d: NonNullable<typeof billed>, cls?: string) => (
    <tr className={cls}>
      <td className="t-muted">{label}</td>
      <td className="cd-code">{d.drg}</td>
      <td>
        {d.title}
        {d.weight ? <span className="t-faint"> · weight {d.weight}</span> : null}
      </td>
      <td className="num text-right">{fmtUsdCents(d.price)}</td>
    </tr>
  );
  return (
    <div className="cd-drg">
      <div className="cd-rec-head">
        <b>
          <T k="DRG" />
        </b>
        <span>the group that sets the payment for the stay</span>
        {drg.provisional && <span className="cd-chip">Provisional</span>}
        {drg.provisional && drg.note && <span className="t-muted">{cap(drg.note.replace(/^provisional:\s*/i, ''))}</span>}
      </div>
      <table className="tbl cd-codes">
        <tbody>
          {same ? (
            row('As billed and as the record supports', billed!)
          ) : (
            <>
              {billed && row('As billed', billed)}
              {supported && row('As the record supports', supported, 'diff')}
              <tr>
                <td className="t-muted">Difference</td>
                <td />
                <td className="t-faint">{billed && supported ? `DRG ${billed.drg} to ${supported.drg}` : ''}</td>
                <td className="num text-right" style={{ color: delta ? 'var(--accent-ink)' : undefined }}>
                  {fmtDeltaCents(delta)}
                </td>
              </tr>
            </>
          )}
          {(drg.what_if ?? []).map((w) => (
            <tr key={`${w.label}:${w.drg}`} className="cd-whatif">
              <td className="t-muted">What-if: {w.label.charAt(0).toLowerCase() + w.label.slice(1)}</td>
              <td className="cd-code">{w.drg}</td>
              <td>
                {w.title}
                {w.weight ? <span className="t-faint"> · weight {w.weight}</span> : null}
              </td>
              <td className="num text-right">{fmtUsdCents(w.price)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DxList({ dx }: { dx: CodingCode[] }) {
  return (
    <>
      {dx.map((d, j) => {
        const ds = codeState(d);
        return (
          <span key={`${d.code}:${j}`}>
            {j > 0 && ', '}
            <span className={`cd-code${ds === 'agree' ? '' : ' dx-diff'}`} title={`${d.code} ${d.label}${ds === 'agree' ? '' : ` · ${CODE_STATE_LABEL[ds]}`}`}>
              {d.code}
            </span>
          </span>
        );
      })}
    </>
  );
}

/**
 * An encounter's professional charge lines, one row each (the same visit code on two days is two rows), with their
 * modifiers and the diagnoses each line points to; diagnoses billed for the claim as a whole are listed under it.
 */
/**
 * The physician claims' diagnoses (box 21 of each CMS-1500), one row each: a diagnosis on two claims is one row, with
 * its place on each. Every row opens to why the record supports it, as the hospital account's codes do.
 */
function ProDiagnosisTable({ layout, ctx }: { layout: EncIssueLayout; ctx: IssueCtx }) {
  if (!layout.dx.length) return null;
  const cols = 7;
  return (
    <table className="tbl cd-codes">
      <thead>
        <tr>
          <th className="cd-pick">
            <span className="sr-only">Select</span>
          </th>
          <th className="cd-no">#</th>
          <th className="w-[84px]">Code</th>
          <th>What it means</th>
          <th className="w-[300px]">Claim</th>
          <th className="w-[88px]">Record supports</th>
          <th className="w-[162px]">Difference</th>
        </tr>
      </thead>
      <tbody>
        {layout.dx.map((x, i) => {
          const ri = layout.dxIssues.get(i);
          const n = layout.no.dx[i];
          const id = lineId(x);
          const place = linePlace(x, layout.refs, null);
          const pick = linePick([x], ri?.under ?? [], n, rowIssues(ri).parts);
          return (
            <LineTr
              key={id}
              id={id}
              n={n}
              ri={ri}
              cls={rowCls(x, ri)}
              cols={cols}
              ctx={ctx}
              pick={pick}
              support={() => ctx.support(x, n, place, pick?.add ? ctx.act(pick) : null, rowIssues(ri).parts)}
            >
              <td className="cd-code">{x.code}</td>
              <td>
                {x.label && x.label !== x.code ? x.label : <span className="t-muted">–</span>}
                {x.blocked_by && <div className="t-faint text-[12px]">What the query's answer would add</div>}
                {x.line_note && <div className="t-faint text-[12px]">{x.line_note}</div>}
              </td>
              <td>
                <ClaimCell x={x} place={place} ctx={ctx} />
              </td>
              <td>
                <Supports x={x} />
              </td>
              <td>
                <DiffCell x={x} ri={ri} ctx={ctx} />
              </td>
            </LineTr>
          );
        })}
      </tbody>
    </table>
  );
}

function ProfessionalTable({ c, csn, layout, ctx }: { c: CodingBundle; csn: string; layout: EncIssueLayout; ctx: IssueCtx }) {
  const all = serviceLines(c, csn);
  const lines = layout.lines;
  // Diagnoses no service line points to: listed under the lines, unless they have rows of their own.
  const claimDx = layout.dx.length ? [] : all.filter((l) => !l.service && l.dx.length);
  const perLine = lines.some((l) => l.dx.length);
  if (!all.length) return null;
  const cols = 7 + (perLine ? 1 : 0);
  return (
    <>
      {lines.length > 0 && (
        <table className="tbl cd-codes">
          <thead>
            <tr>
              <th className="cd-pick">
                <span className="sr-only">Select</span>
              </th>
              <th className="cd-no">#</th>
              <th className="w-[76px]">Date</th>
              <th>
                Service (<T k="CPT" />, visit level <T k="E/M" />)
              </th>
              {perLine && (
                <th>
                  Diagnoses on the line (<T k="ICD-10-CM" />)
                </th>
              )}
              <th className="w-[172px]">Claim</th>
              <th className="w-[88px]">Record supports</th>
              <th className="w-[162px]">Difference</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l: ServiceLine, i) => {
              const svc = l.service!;
              const ri = layout.pro.get(i);
              const n = layout.no.pro[i];
              const id = lineId(svc);
              // A line whose own code agrees shows the difference of a diagnosis on it.
              const diffDx = codeState(svc) === 'agree' && !svc.line_status ? l.dx.find((d) => codeState(d) !== 'agree') : undefined;
              const place = linePlace(svc, layout.refs, l.claimId);
              const pick = linePick([svc, ...l.dx], ri?.under ?? [], n, rowIssues(ri).parts);
              return (
                <LineTr
                  key={`${id}:${i}`}
                  id={id}
                  n={n}
                  ri={ri}
                  cls={rowCls(diffDx ?? svc, ri)}
                  cols={cols}
                  ctx={ctx}
                  pick={pick}
                  support={() => ctx.support(svc, n, place, pick?.add ? ctx.act(pick) : null, rowIssues(ri).parts)}
                >
                  <td className="whitespace-nowrap">{fmtDay(l.date)}</td>
                  <td>
                    <span className="cd-code">{codeWithModifiers(svc)}</span>{' '}
                    {svc.label && svc.label !== svc.code ? svc.label : <span className="t-muted">{serviceCategory(svc) ?? ''}</span>}
                    {svc.units && svc.units > 1 ? <span className="t-faint"> · {svc.units} units</span> : null}
                    {svc.line_note && <div className="t-faint text-[12px]">{svc.line_note}</div>}
                  </td>
                  {perLine && (
                    <td>
                      <DxList dx={l.dx} />
                    </td>
                  )}
                  <td>
                    <ClaimCell x={svc} place={place} ctx={ctx} />
                  </td>
                  <td>
                    <Supports x={svc} />
                  </td>
                  <td>
                    <DiffCell x={diffDx ?? svc} ri={ri} ctx={ctx} />
                  </td>
                </LineTr>
              );
            })}
          </tbody>
        </table>
      )}
      {claimDx.map((l, i) => (
        <div key={`${l.claimId}:dx:${i}`} className="cd-subtotal">
          <span>
            Diagnoses billed on {l.claimId ? <span className="cd-id">{l.claimId}</span> : 'the charges'} (<T k="ICD-10-CM" />): <DxList dx={l.dx} />
          </span>
        </div>
      ))}
    </>
  );
}

/** "Query: kidney function", "Problem list", "Birth certificate": the export's topic, else the query's or the kind. */
function recordWhat(c: CodingBundle, f: CodingFinding): string {
  // A topic that only names where the question came from ("transcript") reads as the query's subject instead.
  if (f.topic && !/^transcript$/i.test(f.topic.trim())) return f.topic;
  if (isQuestion(f)) {
    const title = findingActions(c, f).map((a) => a.query?.title ?? null).find(Boolean);
    const topic = title?.split(/\s+-\s+/).pop();
    return `Query: ${topic ?? 'question to the physician'}`;
  }
  return cap((f.kind_label || f.kind).replace(/\s+(disagrees|doesn't|does not)\b.*$/i, ''));
}

function recordValue(list: { code: string; label: string }[], value: string | null | undefined, none: string): ReactNode {
  if (value) return value;
  if (list.length)
    return list.map((x, i) => (
      <span key={x.code}>
        {i > 0 && '; '}
        <span className="cd-code">{x.code}</span> {x.label}
      </span>
    ));
  return <span className="t-faint">{none}</span>;
}

/**
 * Issues about the record itself (the problem list, a worksheet, a quality record) and questions to the physician:
 * a small table under the code tables, numbered after the code lines, each row opening like a code line.
 */
export function RecordsTable({ c, list, nos, ctx }: { c: CodingBundle; list: CodingFinding[]; nos: string[]; ctx: IssueCtx }) {
  if (!list.length) return null;
  return (
    <table className="tbl cd-codes cd-records">
      <caption className="cd-cap">Records and questions</caption>
      <thead>
        <tr>
          <th className="cd-pick">
            <span className="sr-only">Select</span>
          </th>
          <th className="cd-no">#</th>
          <th>What</th>
          <th>On the record</th>
          <th>What the record supports</th>
          <th className="w-[162px]">Difference</th>
        </tr>
      </thead>
      <tbody>
        {list.map((f, j) => (
          <LineTr key={f.finding_id} id={`r-${f.finding_id}`} n={nos[j] ?? ctx.numbers.get(f.finding_id) ?? ''} ri={{ under: [f], refs: [] }} cls={`diff sev-${severity(f)}`} cols={6} ctx={ctx} pick={null} support={() => null}>
            <td className="font-medium">{recordWhat(c, f)}</td>
            <td>{recordValue(f.coded, f.value_coded, isQuestion(f) ? 'Not documented' : '–')}</td>
            <td>{recordValue(f.supported, f.value_supported, isQuestion(f) ? "Depends on the physician's answer" : '–')}</td>
            <td>
              <span className="cd-diff">
                <span className="cd-diff-line">
                  <SevTag f={f} />
                  <span>{isQuestion(f) ? 'Query open' : 'Record differs'}</span>
                </span>
              </span>
            </td>
          </LineTr>
        ))}
      </tbody>
    </table>
  );
}

function MoneyLine({ m, label, pended, notes = [] }: { m: Money | null; label: string; pended?: boolean; notes?: string[] }) {
  if (!m) return <div className="cd-subtotal">{label}: {pended ? "no figures yet, because the charges aren't on a claim." : 'not priced in this review.'}</div>;
  return (
    <div className="cd-subtotal">
      {notes.map((n) => (
        <span key={n} className="order-last basis-full t-muted">
          {n}
        </span>
      ))}
      <span>
        {label}: <b className="num">{fmtUsdCents(m.billed)}</b> as billed
      </span>
      <span>
        <b className="num">{fmtUsdCents(m.supported)}</b> as the record supports
      </span>
      <span>
        Difference <b className="num" style={{ color: m.delta && Math.abs(m.delta) >= 0.005 ? 'var(--accent-ink)' : undefined }}>{fmtDeltaCents(m.delta)}</b>
      </span>
    </div>
  );
}

/** Codes as the section shows them: outpatient codes carry no POA and no CC/MCC role. */
function shownCodes(c: CodingBundle, enc: CodingEncounter): CodingCode[] {
  const inpatient = isInpatient(enc);
  return c.codes
    .filter((x) => x.csn === enc.csn)
    .map((x) => (inpatient && x.record === 'hospital' ? x : { ...x, poa: null, poa_supported: null, cc_mcc: null, drg_role: x.drg_role === 'first_listed' ? x.drg_role : null }));
}

/** The coding terms the codes section uses, in reading order, for its glossary line. */
export function codesSectionTerms(c: CodingBundle, ep: CodingEpisode, encs: CodingEncounter[]): Term[] {
  const codes = encs.flatMap((e) => shownCodes(c, e));
  const hasDrg = c.accounts.some((a) => a.drg && (a.drg.billed || a.drg.supported) && a.csns.some((x) => ep.csns.includes(x)));
  const terms = termsForCodes(codes, hasDrg);
  if (codes.some((x) => ['cc', 'mcc', 'excluded'].includes((x.drg_role ?? '').toLowerCase())) && !terms.includes('CC/MCC')) terms.splice(terms.indexOf('POA') + 1, 0, 'CC/MCC');
  return terms;
}

/**
 * An encounter's codes in full: its hospital account (and DRG), its professional charges and its records and
 * questions, then its payment; then, while lines are selected, the bar that sends them to a claim, and the claim
 * builder when it is open for this encounter.
 */
function EncounterBody({ c, enc, accounts, m, layout, ctx }: { c: CodingBundle; enc: CodingEncounter; accounts: CodingAccount[]; m: Money | null; layout: EncIssueLayout; ctx: IssueCtx }) {
  const inpatient = isInpatient(enc);
  const hosp = layout.codes;
  const account = accounts.find((a) => a.kind === 'hospital') ?? null;
  const pro = accounts.filter((a) => a.kind === 'professional');
  const proLines = serviceLines(c, enc.csn);
  const proClaims = [...new Map(pro.flatMap((a) => a.claims).map((cl) => [cl.claim_id, cl])).values()];
  const pending = proLines.flatMap((l) => (l.service ? [l.service] : [])).find((x) => x.claim_state)?.claim_state ?? (pro.some((a) => !a.claims.length) ? 'Pending signature' : null);
  // The facility claim a hospital line is on, when the export doesn't name it: the account's latest.
  const facility = account?.claims.filter((cl) => cl.form === '837I').at(-1)?.claim_id ?? null;
  return (
    <div className="cd-enc">
      <div className="cd-enc-head">
        <span className="t-faint">{[enc.provider, enc.department].filter(Boolean).join(' · ')}</span>
        <span className="t-faint">{inpatient ? 'inpatient' : 'outpatient'}</span>
      </div>
      {!account && !enc.har && (enc.account_label || proLines.length > 0) && <p className="t-muted mb-1 text-[13px]">{enc.account_label ?? NO_HAR}.</p>}
      {hosp.length > 0 && (
        <>
          <div className="cd-rec-head">
            <b>Hospital account</b>
            {account && <span className="cd-id">HAR {account.har ?? account.account_id}</span>}
            {account?.claims.map((cl) => (
              <span key={cl.claim_id}>
                facility claim <span className="cd-id">{cl.form} {cl.claim_id}</span>, {cl.status}
              </span>
            ))}
            {account?.payer && <span className="t-faint">{account.payer}</span>}
          </div>
          <HospitalTable
            csn={enc.csn}
            layout={layout}
            inpatient={inpatient}
            fallback={facility}
            ctx={ctx}
            total={account?.total_charges ?? null}
            claimId={account?.claims.find((cl) => cl.form === '837I')?.claim_id ?? null}
          />
          {account?.drg && <DrgBlock drg={account.drg} />}
        </>
      )}
      {proLines.length > 0 && (
        <>
          <div className="cd-rec-head">
            <b>Professional charges</b>
            {proClaims.map((cl) => (
              <span key={cl.claim_id}>
                claim <span className="cd-id">{cl.form} {cl.claim_id}</span>, {cl.status}
              </span>
            ))}
            {pending && <span className="cd-pending">{pending}</span>}
          </div>
          {layout.dx.length > 0 && <div className="cd-tbl-cap">Diagnoses</div>}
          <ProDiagnosisTable layout={layout} ctx={ctx} />
          {layout.dx.length > 0 && proLines.length > 0 && <div className="cd-tbl-cap">Service lines</div>}
          <ProfessionalTable c={c} csn={enc.csn} layout={layout} ctx={ctx} />
        </>
      )}
      {hosp.length === 0 && proLines.length === 0 && <p className="t-faint text-[13px]">No codes are on this encounter's claims yet.</p>}
      <RecordsTable c={c} list={layout.records} nos={layout.no.records} ctx={ctx} />
      <MoneyLine
        m={m}
        label="Expected payment for this encounter"
        pended={pro.length > 0 && pro.every((a) => !a.claims.length)}
        notes={accounts.map((a) => a.payment?.recovery_note).filter((n): n is string => !!n)}
      />
      <SavedNote csn={enc.csn} />
      <SelectionBar c={c} csn={enc.csn} />
      <ClaimBuilder c={c} csn={enc.csn} lineNo={ctx.lineNo} numbers={ctx.numbers} />
    </div>
  );
}

/** How an encounter's codes compare with the record: "4 differ, 1 on a draft claim, 1 pending", or "all codes agree". */
function encounterCompare(c: CodingBundle, csn: string) {
  const hosp = hospitalCodes(c, csn);
  const lines = serviceLines(c, csn).filter((l) => l.service);
  const status = (l: (typeof lines)[number]) => l.service?.line_status ?? '';
  const pending = lines.filter((l) => status(l) === 'pending').length;
  const review = lines.filter((l) => status(l) === 'review').length;
  // A line whose issues were accepted onto a draft claim is counted apart: the draft is what changes it.
  const drafted = (l: (typeof lines)[number]) => [l.service, ...l.dx].some((x) => onDraftClaim(c, x)) && ![l.service, ...l.dx].some((x) => x && rowFindings(c, x).some(isOpen));
  const onDraft = hosp.filter((x) => onDraftClaim(c, x)).length + lines.filter(drafted).length;
  const differ =
    hosp.filter((x) => !onDraftClaim(c, x) && (codeState(x) !== 'agree' || x.line_status === 'flagged')).length +
    lines.filter((l) => !drafted(l) && !['pending', 'review'].includes(status(l)) && (lineState(l) !== 'agree' || status(l) === 'flagged')).length;
  const text = [
    differ ? `${differ} ${differ === 1 ? 'differs' : 'differ'}` : null,
    onDraft ? `${onDraft} on a draft claim` : null,
    review ? `${review} for coder review` : null,
    pending ? `${pending} pending` : null,
  ]
    .filter(Boolean)
    .join(', ');
  return { hosp, lines, text: hosp.length + lines.length ? text || 'all codes agree' : 'no codes yet' };
}

/** The findings a code line carries. */
function rowFindings(c: CodingBundle, x: CodingCode): CodingFinding[] {
  const ids = new Set([x.finding_id, ...(x.finding_ids ?? [])].filter((id): id is string => !!id));
  return c.findings.filter((f) => ids.has(f.finding_id));
}

/** The encounter's type as a badge, with its colour on the timeline: Inpatient, ED and observation, Surgery, Clinic. */
export function EncType({ enc }: { enc: CodingEncounter }) {
  return (
    <span className="cd-type">
      <i style={{ background: kindOf(enc.kind).colour }} aria-hidden />
      {encounterType(enc)}
    </span>
  );
}

/** "5 open, 1 critical", or None; under it, how many were accepted onto a draft claim. */
function IssuesChip({ issues, accepted }: { issues: CodingFinding[]; accepted: CodingFinding[] }) {
  if (!issues.length) return accepted.length ? <AcceptedCount accepted={accepted} /> : <span className="t-faint">None</span>;
  const critical = issues.filter((f) => f.critical).length;
  return (
    <>
      <span className={`cd-count${critical ? ' crit' : ' open'}`}>
        {issues.length} open{critical ? `, ${critical} critical` : ''}
      </span>
      {accepted.length > 0 && (
        <div className="cd-cell-sub">
          <AcceptedCount accepted={accepted} />
        </div>
      )}
    </>
  );
}

function PaymentCell({ m }: { m: Money | null }) {
  if (!m || (m.billed === null && m.supported === null)) return <span className="t-faint">Not priced</span>;
  const d = m.delta ?? 0;
  return (
    <>
      {Math.abs(d) < 0.005 ? <span className="t-muted">No change</span> : <span className={d < 0 ? 'cd-neg' : 'cd-pos'}>{fmtDeltaCents(d)}</span>}
      <div className="cd-cell-sub">{fmtUsdCents(m.billed)} billed</div>
    </>
  );
}

/** An encounter's row in section 2, and under it when open: its code tables, each issue on the row it is about. */
function EncounterRow({
  c,
  row,
  n,
  alt,
  epKey,
  def,
  mine,
  accepted,
  layout,
  ctx,
}: {
  c: CodingBundle;
  row: EncRow;
  n: string;
  alt: boolean;
  epKey: string;
  def: boolean;
  mine: CodingFinding[];
  accepted: CodingFinding[];
  layout: EncIssueLayout;
  ctx: IssueCtx;
}) {
  const { enc, accounts, money: m } = row;
  const [open, setOpen] = useOpen(`${epKey}:e:${enc.csn}`, def);
  const { hosp, lines, text } = encounterCompare(c, enc.csn);
  const account = accounts.find((a) => a.kind === 'hospital') ?? null;
  const drg = account?.drg;
  const drgText = drg && (drg.billed || drg.supported) ? (drg.billed && drg.supported && drg.billed.drg !== drg.supported.drg ? `DRG ${drg.billed.drg} → ${drg.supported.drg}` : `DRG ${(drg.billed ?? drg.supported)!.drg}`) : null;
  const detail = `cd-enc-d-${enc.csn}`;
  const differs = /differ|review/.test(text);
  return (
    <>
      <tr id={`cd-enc-${enc.csn}`} className={`cd-row${alt ? ' alt' : ''}${open ? ' open' : ''}${issueEdge(mine)}`} onClick={() => setOpen(!open)}>
        <td className="cd-row-n">
          <button
            type="button"
            className="cd-row-btn"
            aria-expanded={open}
            aria-controls={detail}
            aria-label={`${open ? 'Hide' : 'Show'} ${enc.label}, encounter ${n}`}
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
          <span className="cd-enc-line">
            <span className="cd-enc-name">{enc.label}</span>
            <EncType enc={enc} />
          </span>
          {enc.provider && <div className="cd-cell-sub">{enc.provider}</div>}
        </td>
        <td className="whitespace-nowrap">{fmtRange(enc.start, enc.end)}</td>
        <td>
          <span className="cd-id">{enc.csn}</span>
        </td>
        <td title={[enc.account_label, account?.payer].filter(Boolean).join(' · ') || undefined}>
          {account ? <span className="cd-id">HAR {account.har ?? account.account_id}</span> : <span className="t-muted">No hospital account</span>}
          <div className="cd-cell-sub">{account?.payer ?? (lines.length ? 'billed on a physician claim' : '')}</div>
        </td>
        <td>
          {[
            hosp.some((x) => !isCharge(x)) ? plural(hosp.filter((x) => !isCharge(x)).length, 'code') : null,
            hosp.some(isCharge) ? plural(hosp.filter(isCharge).length, 'charge') : null,
            lines.length ? plural(lines.length, 'line') : null,
          ]
            .filter(Boolean)
            .join(', ') || <span className="t-faint">No codes yet</span>}
          <div className={`cd-cell-sub${differs ? ' cd-warn' : ''}`}>{[text, drgText].filter(Boolean).join(' · ')}</div>
        </td>
        <td>
          <IssuesChip issues={mine} accepted={accepted} />
        </td>
        <td className="num">
          <PaymentCell m={m} />
        </td>
      </tr>
      <tr id={detail} className={`cd-detail${issueEdge(mine)}`} hidden={!open}>
        <td colSpan={ENC_COLS}>
          <div className="cd-inset cd-enc-detail">
            <EncounterBody c={c} enc={enc} accounts={accounts} m={m} layout={layout} ctx={ctx} />
          </div>
        </td>
      </tr>
    </>
  );
}

const ENC_COLS = 8;

/** A row's edge for its open issues: red with a critical one, orange with an urgent one, grey with others. */
export function issueEdge(list: CodingFinding[]): string {
  const open = list.filter(isOpen);
  if (!open.length) return '';
  return open.some((f) => f.critical) ? ' has-crit' : open.some(isUrgent) ? ' has-urgent' : ' has-open';
}

/** Issues on the episode that name none of its encounters. */
function OtherRow({ c, n, epKey, issues, ctx, alt }: { c: CodingBundle; n: string; epKey: string; issues: CodingFinding[]; ctx: IssueCtx; alt: boolean }) {
  const [open, setOpen] = useOpen(`${epKey}:e:other`, true);
  return (
    <>
      <tr className={`cd-row${alt ? ' alt' : ''}${open ? ' open' : ''}${issueEdge(issues)}`} onClick={() => setOpen(!open)}>
        <td className="cd-row-n">
          <button type="button" className="cd-row-btn" aria-expanded={open} aria-label={`${open ? 'Hide' : 'Show'} other issues, ${n}`} onClick={(e) => (e.stopPropagation(), setOpen(!open))}>
            <ChevronRight size={14} strokeWidth={2} className={`cd-o-chev${open ? ' open' : ''}`} aria-hidden />
            <span>{n}</span>
          </button>
        </td>
        <td colSpan={5}>
          <span className="cd-enc-name">Other issues on this episode</span>
        </td>
        <td>
          <IssuesChip issues={issues} accepted={[]} />
        </td>
        <td />
      </tr>
      <tr className={`cd-detail${issueEdge(issues)}`} hidden={!open}>
        <td colSpan={ENC_COLS}>
          <div className="cd-inset cd-enc-detail">
            <RecordsTable c={c} list={issues} nos={issues.map((f) => ctx.numbers.get(f.finding_id) ?? '')} ctx={ctx} />
          </div>
        </td>
      </tr>
    </>
  );
}

/**
 * Section 2: the episode's encounters as a table, one row per encounter (2.1, 2.2) with its type, date, CSN, account,
 * codes, open issues and payment effect. Opening a row shows its code tables; each issue (2.1.1) is the highlighted
 * row of the code it is about, and opens for its details. Encounters with no codes of their own (prenatal visits
 * billed with the delivery) and planned ones are plain rows. The episode total follows.
 */
export function EncountersSection({
  c,
  ep,
  epKey,
  blocks,
  issues,
  layouts,
  ctx,
}: {
  c: CodingBundle;
  ep: CodingEpisode;
  /** The episode's outline key ("ep:91000001"). */
  epKey: string;
  blocks: EncBlock[];
  issues: { byCsn: Map<string, CodingFinding[]>; other: CodingFinding[]; placed: Map<string, CodingFinding[]> };
  /** Where each encounter's issues sit in its tables. */
  layouts: Map<string, EncIssueLayout>;
  ctx: IssueCtx;
}) {
  const money = useMemo(() => episodeMoney(c, ep), [c, ep]);
  // The encounter of the first issue to review starts open; the rest wait to be opened.
  const top = [...issues.byCsn.keys()][0] ?? null;
  return (
    <div aria-label="Encounters">
      <table className="cd-tbl cd-etbl">
        <thead>
          <tr>
            <th className="w-[66px]">#</th>
            <th>Encounter</th>
            <th className="w-[112px]">Date</th>
            <th className="w-[100px]">CSN</th>
            <th className="w-[168px]">Account</th>
            <th className="w-[150px]">Codes</th>
            <th className="w-[128px]">Open issues</th>
            <th className="num w-[118px]">Payment effect</th>
          </tr>
        </thead>
        <tbody>
          {blocks.map((blk, k) => {
            const n = `2.${k + 1}`;
            const alt = k % 2 === 1;
            if (blk.kind === 'coded') {
              const row = blk.rows[0];
              return (
                <EncounterRow
                  key={row.enc.csn}
                  c={c}
                  row={row}
                  n={n}
                  alt={alt}
                  epKey={epKey}
                  def={row.enc.csn === top}
                  mine={issues.byCsn.get(row.enc.csn) ?? []}
                  accepted={(issues.placed.get(row.enc.csn) ?? []).filter(isAccepted)}
                  layout={layouts.get(row.enc.csn) ?? emptyLayout()}
                  ctx={ctx}
                />
              );
            }
            const first = blk.rows[0].enc;
            const last = blk.rows[blk.rows.length - 1].enc;
            const many = blk.rows.length > 1;
            return (
              <tr key={`${blk.kind}-${first.csn}`} className={`cd-row static quiet${alt ? ' alt' : ''}`}>
                <td className="cd-row-n">
                  {blk.rows.map((r) => (
                    <span key={r.enc.csn} id={`cd-enc-${r.enc.csn}`} className="cd-anchor" />
                  ))}
                  <span className="cd-row-pad">{n}</span>
                </td>
                <td>
                  <span className="cd-enc-line">
                    <span className="cd-enc-name">{many ? `${blk.rows.length} ${first.label.toLowerCase()}s` : first.label}</span>
                    <EncType enc={first} />
                    {blk.kind === 'planned' && <span className="cd-planned">planned</span>}
                  </span>
                </td>
                <td className="whitespace-nowrap">{fmtRange(first.start, last.end ?? last.start)}</td>
                <td title={blk.rows.map((r) => r.enc.csn).join(', ')}>{many ? <span className="t-muted">{blk.rows.length} CSNs</span> : <span className="cd-id">{first.csn}</span>}</td>
                <td className="t-muted" title={first.account_label ?? undefined}>
                  No hospital account
                </td>
                <td className="t-muted">{blk.kind === 'planned' ? 'Planned; no codes yet' : 'No codes of their own'}</td>
                <td>
                  <span className="t-faint">None</span>
                </td>
                <td className="num">
                  <span className="t-faint">–</span>
                </td>
              </tr>
            );
          })}
          {issues.other.length > 0 && (
            <OtherRow c={c} n={`2.${blocks.length + 1}`} epKey={epKey} issues={issues.other} ctx={ctx} alt={blocks.length % 2 === 1} />
          )}
        </tbody>
      </table>
      <div className="cd-total-block">
        <div className="cd-enc-head">
          <span className="cd-enc-title">Episode total</span>
          <span className="t-faint">each encounter's claims repriced once with every change applied, then added up</span>
        </div>
        <table className="tbl cd-codes">
          <thead>
            <tr>
              <th>Encounter</th>
              <th className="num">As billed</th>
              <th className="num">As the record supports</th>
              <th className="num">Difference</th>
            </tr>
          </thead>
          <tbody>
            {money.rows
              .filter((r) => r.money)
              .map(({ enc, money: m }) => (
                <tr key={enc.csn}>
                  <td>
                    {enc.label} <span className="cd-id">CSN {enc.csn}</span>
                  </td>
                  <td className="num text-right">{fmtUsdCents(m?.billed)}</td>
                  <td className="num text-right">{fmtUsdCents(m?.supported)}</td>
                  <td className="num text-right">{fmtDeltaCents(m?.delta)}</td>
                </tr>
              ))}
            {money.rows.some((r) => !r.money) && (
              <tr>
                <td colSpan={4} className="t-faint">
                  {plural(money.rows.filter((r) => !r.money).length, 'encounter')} not priced in this review
                </td>
              </tr>
            )}
            <tr className="cd-total">
              <td>{ep.title}</td>
              <td className="num text-right">{fmtUsdCents(money.total?.billed)}</td>
              <td className="num text-right">{fmtUsdCents(money.total?.supported)}</td>
              <td className="num text-right">{fmtDeltaCents(money.total?.delta)}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

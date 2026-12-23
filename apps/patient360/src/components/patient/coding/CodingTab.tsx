/**
 * The Coding tab (Simulated). The patient's episodes, latest first, each a panel (the latest open) holding, in order:
 * 1. the timeline; 2. the encounters, each with its codes, an issue (2.1.1) being the highlighted row of the code it
 * is about, which opens for its details; 3. the claims, by the encounter they bill; 4. the Epic actions. The evidence
 * reader sits beside them. Sections are in Codes.tsx, Findings.tsx, Claims.tsx and Actions.tsx, the outline's parts
 * in outline.tsx, and the logic they share in src/lib/codingView.ts.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';

import { ActionRows, isClaimAction, LiveBadge, useLiveActions } from '@/components/patient/coding/Actions';
import { GlossLine, plural, Sim, T, Tech } from '@/components/patient/coding/bits';
import { useLiveClaims, type ClaimWork } from '@/components/patient/coding/claimApi';
import { resetDemo, useSnapshotActions, useSnapshotClaims } from '@/components/patient/coding/snapshot';
import { EpisodeWorkProvider, LineAction, lineActNote, useEpisodeWorkState } from '@/components/patient/coding/ClaimBuilder';
import { ClaimsSection } from '@/components/patient/coding/Claims';
import { codesSectionTerms, EncountersSection, type IssueCtx, type LinePlace } from '@/components/patient/coding/Codes';
import { citedIndex, EvidenceReader } from '@/components/patient/coding/EvidenceReader';
import { EpisodeTimeline } from '@/components/patient/coding/EpisodeTimeline';
import { IssueDetails, LineSupport } from '@/components/patient/coding/Findings';
import { EpisodePanel, ExpandCollapse, OutlineProvider, Section, useOutline } from '@/components/patient/coding/outline';
import type { CodingAction, CodingBundle, CodingCode, CodingEpisode, CodingFinding } from '@/components/patient/coding/types';
import { str, type PatientBundle } from '@/lib/api';
import { acceptedOn, byNumber, draftLines, linePick, mergeLiveClaims, mergeLiveFindings, needsReview, type ClaimX, type LinePick } from '@/lib/codingClaims';
import {
  acceptedClaim,
  chargeGroup,
  claimGroups,
  episodeDates,
  claimOf,
  encounterBlocks,
  episodeActions,
  episodeEncounters,
  episodeFindings,
  episodesInOrder,
  evidenceItems,
  firstEvidence,
  fmtWhen,
  isAccepted,
  isInpatient,
  isOpen,
  isUrgent,
  issueLayouts,
  issuesByEncounter,
  lineId,
  resolveSelection,
  termsInText,
  type Focus,
} from '@/lib/codingView';

import './coding.css';

/* ================================================================== the patient's line and the episode bar */

/** The accounts and claims behind a set of encounters. */
function accountsFor(c: CodingBundle, csns: Set<string>) {
  const accounts = c.accounts.filter((a) => a.csns.some((x) => csns.has(x)) || a.claims.some((cl) => cl.csn && csns.has(cl.csn)));
  const claims = [...new Map(accounts.flatMap((a) => a.claims).map((cl) => [cl.claim_id, cl])).values()];
  return { accounts, hospital: accounts.filter((a) => a.kind === 'hospital'), claims };
}

/** "8 open issues, 1 critical, 5 urgent": critical in red, urgent in the accent. */
function IssueCounts({ findings }: { findings: CodingFinding[] }) {
  const open = findings.filter(isOpen);
  const critical = open.filter((f) => f.critical).length;
  const urgent = open.filter(isUrgent).length;
  const accepted = findings.filter(isAccepted).length;
  return (
    <>
      <b>{plural(open.length, 'open issue')}</b>, <b style={{ color: critical ? 'var(--c-alert)' : undefined }}>{critical ? `${critical} critical` : 'none critical'}</b>
      {urgent ? (
        <>
          , <b style={{ color: 'var(--accent-ink)' }}>{urgent} urgent</b>
        </>
      ) : null}
      {accepted ? <span className="cd-count-acc">, {accepted} accepted onto a claim</span> : null}
    </>
  );
}

/** The patient's line above the episodes: the review, its date, where it comes from, Expand all and Collapse all, and in
 * snapshot mode Reset the demo, which forgets what was approved, saved and sent in this browser. */
function TopLine({ c, episodes, reset }: { c: CodingBundle; episodes: CodingEpisode[]; reset: (() => void) | null }) {
  const findings = episodes.flatMap((ep) => episodeFindings(c, ep));
  return (
    <div className="cd-top">
      <div className="t-label flex flex-wrap items-center gap-x-3 gap-y-1">
        <span>Coding review</span>
        <Sim />
        {c.asOf && <span>Reviewed {fmtWhen(c.asOf, true)}</span>}
        {episodes.length > 1 && (
          <span className="cd-top-counts">
            {plural(episodes.length, 'episode')}, latest first · <IssueCounts findings={findings} />
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
        <Tech label="Where this comes from">
          <div className="cd-id">Bronze_Clarity: EPISODE, PAT_ENC, HSP_ACCOUNT, HSP_ACCT_DX_LIST, HSP_ACCT_PX_LIST, HSP_CLAIM_PRINT, ARPB_TRANSACTIONS, HNO_INFO</div>
          <div className="cd-id">Patient360: p360_coding_finding, p360_coding_action, p360_coding_encounter, p360_coding_account</div>
          <div className="cd-note-fine">The coding command center's export, read in place; the review and its figures are Simulated.</div>
        </Tech>
        {reset && (
          <button type="button" className="link cd-top-reset" onClick={reset} title="Forgets what was approved, saved and sent in this browser">
            Reset the demo
          </button>
        )}
        <ExpandCollapse />
      </div>
    </div>
  );
}

function LinkedRecord({ ep }: { ep: CodingEpisode }) {
  if (!ep.linked) return null;
  return (
    <p className="mt-1.5 text-[13.5px]">
      The {ep.linked.relation}'s record:{' '}
      <Link className="link" to={`/p/${encodeURIComponent(ep.linked.pat_id)}?tab=coding&e=${encodeURIComponent(ep.linked.episode_id ?? ep.episode_id)}`}>
        {ep.linked.name ?? ep.linked.pat_id}
      </Link>{' '}
      <span className="cd-id">{ep.linked.pat_id}</span>
      {ep.linked.csns.length > 0 && (
        <span className="t-faint"> · {ep.linked.csns.length <= 3 ? `CSN ${ep.linked.csns.join(', ')}` : `${ep.linked.csns.length} encounters in that episode`}</span>
      )}
    </p>
  );
}

/** The episode bar: its id and title, its dates, encounters, accounts, claims and payer, its counts and its summary. */
function EpisodeHead({ c, ep, encs, findings }: { c: CodingBundle; ep: CodingEpisode; encs: ReturnType<typeof episodeEncounters>; findings: CodingFinding[] }) {
  const { accounts, hospital } = accountsFor(c, new Set(encs.map((e) => e.csn)));
  const claims = claimGroups(c, ep).flatMap((g) => g.rows).filter((r) => r.claim).length;
  const payers = [...new Set(accounts.map((a) => a.payer).filter(Boolean))];
  return (
    <>
      <span className="cd-ep-title">
        Episode <span className="cd-ep-id">{ep.episode_id}</span> · {ep.title}
        {/* The coding review's state, from the issues as they stand here: open while any is open, reviewed once none is. */}
        <span className="cd-ep-status" title="The coding review: open while any of its issues is open">
          {findings.some(isOpen) ? 'Open' : 'Reviewed'}
        </span>
      </span>
      <span className="cd-ep-facts">
        <span className="num">{episodeDates(ep)}</span> · {plural(encs.length, 'encounter')} · {plural(hospital.length, 'hospital account')} · {plural(claims, 'claim')}
        {payers.length ? ` · ${payers.join('; ')}` : ''} · <IssueCounts findings={findings} />
      </span>
      {ep.summary && !/^\d+ open findings?\b/i.test(ep.summary) && <span className="cd-ep-summary">{ep.summary}</span>}
    </>
  );
}

/* ================================================================== the episode */

type Linked = { finding: string | null; csn: string | null; episode: string | null; claim: string | null };

function EpisodeView({
  b,
  c,
  ep,
  first,
  findingId,
  linked,
  onSelect,
  work,
}: {
  b: PatientBundle;
  c: CodingBundle;
  ep: CodingEpisode;
  first: boolean;
  findingId: string | null;
  linked: Linked;
  onSelect: (e: string | null, push?: boolean) => void;
  work: ClaimWork;
}) {
  const outline = useOutline();
  const epKey = `ep:${ep.episode_id}`;
  const sec = useCallback((k: number) => `${epKey}:s:${k}`, [epKey]);
  const encs = useMemo(() => episodeEncounters(c, ep), [c, ep]);
  const findings = useMemo(() => episodeFindings(c, ep), [c, ep]);
  const blocks = useMemo(() => encounterBlocks(c, ep), [c, ep]);
  const issues = useMemo(() => issuesByEncounter(c, ep), [c, ep]);
  const { numbers, layouts, lines: lineNo } = useMemo(() => issueLayouts(c, blocks, issues.placed, issues.other), [c, blocks, issues]);
  const drafts = useMemo(() => draftLines(c), [c]);
  const accepted = useMemo(() => acceptedOn(c), [c]);
  // Each issue that changes a claim, as its line's pick: Accept change on a claim action in section 4 uses them.
  const findingPicks = useMemo(() => {
    const m = new Map<string, LinePick>();
    for (const l of layouts.values()) {
      const take = (ri: { under: CodingFinding[] }, codes: CodingCode[], n: string) => {
        const p = linePick(codes, ri.under, n);
        if (p && !p.add && !p.blocked) ri.under.filter(isOpen).forEach((f) => m.set(f.finding_id, { ...p, apply: [f.finding_id] }));
      };
      l.hospital.forEach((ri, i) => take(ri, [l.codes[i]], l.no.hospital[i]));
      l.dxIssues.forEach((ri, i) => take(ri, [l.dx[i]], l.no.dx[i]));
      l.pro.forEach((ri, i) => take(ri, [l.lines[i].service!, ...l.lines[i].dx], l.no.pro[i]));
    }
    return m;
  }, [layouts]);
  const items = useMemo(() => evidenceItems(c, ep), [c, ep]);
  const cited = useMemo(() => citedIndex(findings), [findings]);
  const csns = useMemo(() => new Set(encs.map((e) => e.csn)), [encs]);
  const { accounts } = useMemo(() => accountsFor(c, csns), [c, csns]);
  const claimCount = useMemo(() => claimGroups(c, ep).flatMap((g) => g.rows).filter((r) => r.claim).length, [c, ep]);
  const finding = findingId ? findings.find((f) => f.finding_id === findingId) ?? null : null;
  const [focus, setFocus] = useState<Focus | null>(() => (finding ? firstEvidence(finding) : null));
  const pending = useRef<Focus | null>(null);
  const patients = useMemo(() => [...new Set([str(b.patient.patient_id) ?? '', ...findings.map((f) => f.pat_id)].filter(Boolean))], [b, findings]);
  const actions = useMemo(() => episodeActions(c, findings), [c, findings]);
  const snapshot = work.mode === 'snapshot';
  const liveActions = useLiveActions(patients, actions.map((a) => a.action_id), !snapshot);
  const snapshotActions = useSnapshotActions(actions, str(b.patient.patient_id), snapshot);
  const live = snapshot ? snapshotActions : liveActions;
  const mismatches = useMemo(() => {
    const m = new Map<string, { open: number; critical: number }>();
    for (const f of findings) {
      if (!f.csn || !isOpen(f)) continue;
      const n = m.get(f.csn) ?? { open: 0, critical: 0 };
      m.set(f.csn, { open: n.open + 1, critical: n.critical + (f.critical ? 1 : 0) });
    }
    return m;
  }, [findings]);
  // The coding terms the encounters' codes and the issues use, glossed once at the top of section 2.
  const terms = useMemo(() => {
    const seen = codesSectionTerms(c, ep, encs);
    return [...seen, ...termsInText(findings.map((f) => `${f.summary} ${f.why}`).join(' ')).filter((t) => !seen.includes(t))];
  }, [c, ep, encs, findings]);

  // Issues that share a code row open and close together, as the row does.
  const rowMates = useMemo(() => {
    const m = new Map<string, string[]>();
    for (const l of layouts.values())
      for (const rows of [l.hospital, l.dxIssues, l.pro])
        for (const ri of rows.values()) if (ri.under.length > 1) for (const f of ri.under) m.set(f.finding_id, ri.under.map((x) => x.finding_id));
    return m;
  }, [layouts]);
  // The outline keys on the way to an issue (its row open) and to an encounter.
  const issuePath = useCallback(
    (f: CodingFinding) => [
      epKey,
      sec(2),
      `${epKey}:e:${f.csn && issues.placed.has(f.csn) ? f.csn : 'other'}`,
      ...(rowMates.get(f.finding_id) ?? [f.finding_id]).map((id) => `${epKey}:w:${id}`),
    ],
    [epKey, sec, issues, rowMates]
  );
  const encounterPath = useCallback(
    (csn: string) => {
      const blk = blocks.find((x) => x.rows.some((r) => r.enc.csn === csn));
      return [epKey, sec(2), `${epKey}:e:${blk ? blk.rows[0].enc.csn : csn}`];
    },
    [epKey, sec, blocks]
  );

  // A finding selected by a link or a click opens its first piece of the record in the reader; a citation click
  // opens that citation instead.
  useEffect(() => {
    if (pending.current) {
      setFocus(pending.current);
      pending.current = null;
    } else if (finding) setFocus(firstEvidence(finding));
  }, [finding]);

  // A newly selected issue opens the path to it, down to its row; closing it afterwards is the person's choice.
  useEffect(() => {
    if (finding) outline?.reveal(issuePath(finding));
  }, [finding?.finding_id]);

  // A link to an issue, an encounter or this episode scrolls to it once the outline has opened, after the record has
  // brought the top of the tab into view (its effect runs after this one).
  const scrolled = useRef(false);
  useEffect(() => {
    const claimHere = !!linked.claim && claimGroups(c, ep).some((g) => g.rows.some((r) => r.claim?.claim_id === linked.claim));
    const mine = linked.finding
      ? findings.some((f) => f.finding_id === linked.finding)
      : linked.claim
        ? claimHere
        : linked.csn
          ? csns.has(linked.csn)
          : linked.episode === ep.episode_id;
    if (scrolled.current || !mine) return;
    if (linked.claim) outline?.reveal([epKey, sec(3), `${epKey}:claim:${linked.claim}`]);
    else if (!linked.finding && linked.csn) outline?.reveal(encounterPath(linked.csn));
    else if (!linked.finding) outline?.reveal([epKey]);
    const target = linked.finding ? `cd-f-${linked.finding}` : linked.claim ? `cd-claim-${linked.claim}` : linked.csn ? `cd-enc-${linked.csn}` : `cd-ep-${ep.episode_id}`;
    const t = window.setTimeout(() => {
      const el = document.getElementById(target);
      if (!el) return;
      scrolled.current = true;
      const page = document.getElementById('patient-scroll');
      // An issue's row leaves room above it for the rows before it; the rest sit just under the tabs.
      const room = linked.finding ? 150 : 40;
      if (page) page.scrollTo({ top: el.getBoundingClientRect().top - page.getBoundingClientRect().top + page.scrollTop - room });
      else el.scrollIntoView?.({ block: 'start' });
    }, 140);
    return () => window.clearTimeout(t);
  }, [linked]);

  const selectFinding = useCallback(
    (id: string, fo?: Focus) => {
      if (fo) setFocus(fo);
      if (id === findingId) return;
      pending.current = fo ?? null;
      onSelect(id, true);
    },
    [findingId, onSelect]
  );
  const scrollTo = (id: string, block: ScrollLogicalPosition = 'start') =>
    window.setTimeout(() => document.getElementById(id)?.scrollIntoView?.({ block, behavior: 'smooth' }), 60);
  // A question named on a code line, a row that is part of another's issue, or an issue named on a claim opens that
  // issue's row and brings it into view.
  const why = useCallback(
    (id: string, near = false) => {
      const f = findings.find((x) => x.finding_id === id);
      if (f) outline?.reveal(issuePath(f));
      selectFinding(id);
      scrollTo(`cd-f-${id}`, near ? 'nearest' : 'start');
    },
    [findings, outline, issuePath, selectFinding]
  );
  // A claim opened from a line (its Claim column) highlights that line in the claim's codes.
  const [hl, setHl] = useState<{ claim: string; line: string | null } | null>(null);
  const toClaim = useCallback(
    (id: string, line: string | null = null) => {
      outline?.reveal([epKey, sec(3), `${epKey}:claim:${id}`]);
      setHl({ claim: id, line });
      // The line among the claim's codes when the claim lists it, else the claim's row.
      window.setTimeout(() => {
        const at = line ? document.getElementById(`cd-cl-${id}-${line}`) : null;
        (at ?? document.getElementById(`cd-claim-${id}`))?.scrollIntoView?.({ block: at ? 'center' : 'start', behavior: 'smooth' });
      }, 120);
    },
    [outline, epKey, sec]
  );
  // A claim line's link back: its encounter opened, the line brought into view.
  const toLine = useCallback(
    (id: string) => {
      const csn = [...layouts].find(
        ([, l]) => l.codes.some((x) => lineId(x) === id) || l.dx.some((x) => lineId(x) === id) || l.lines.some((sl) => [sl.service!, ...sl.dx].some((x) => lineId(x) === id))
      )?.[0];
      if (csn) {
        // A charge under the encounter's "Facility charges" row opens that row too.
        const l = layouts.get(csn)!;
        const enc = encs.find((e) => e.csn === csn);
        const i = l.codes.findIndex((x) => lineId(x) === id);
        const charges = i >= 0 && chargeGroup(l, !!enc && isInpatient(enc)).has(i) ? [`${epKey}:l:fc-${csn}`] : [];
        outline?.reveal([...encounterPath(csn), ...charges]);
      }
      scrollTo(`cd-l-${id}`, 'center');
    },
    [layouts, outline, encounterPath, encs, epKey]
  );
  const toEncounter = useCallback(
    (csn: string) => {
      outline?.reveal(encounterPath(csn));
      scrollTo(`cd-enc-${csn}`);
    },
    [outline, encounterPath]
  );
  // Opening evidence brings the reader into view when it is off screen (under the sections when the tab is too narrow
  // for the two columns).
  const asideRef = useRef<HTMLElement>(null);
  const reveal = useCallback(() => {
    const page = document.getElementById('patient-scroll');
    const el = asideRef.current?.querySelector('.cd-reader');
    if (!page || !el) return;
    const r = el.getBoundingClientRect();
    const box = page.getBoundingClientRect();
    if (r.top >= box.top + 30 && r.top < box.bottom - 160) return;
    page.scrollTo({ top: r.top - box.top + page.scrollTop - 50, behavior: 'smooth' });
  }, []);
  // Evidence from another record (the mother's, cited on her newborn's) or an encounter outside the episode says so.
  const patientId = str(b.patient.patient_id);
  const whose = useCallback(
    (row: { pat_id?: string | null; csn: string }) => {
      if (row.pat_id && patientId && row.pat_id !== patientId) {
        const rel = ep.linked && ep.linked.pat_id === row.pat_id ? `${ep.linked.relation}'s record` : `record ${row.pat_id}`;
        return `${rel}, CSN ${row.csn}`;
      }
      return csns.has(row.csn) ? null : `earlier encounter, CSN ${row.csn}`;
    },
    [patientId, ep, csns]
  );
  const openEvidence = useCallback(
    (fo: Focus) => {
      setFocus(fo);
      window.requestAnimationFrame(reveal);
    },
    [reveal]
  );
  const selectWithEvidence = useCallback(
    (id: string, fo?: Focus) => {
      selectFinding(id, fo);
      if (fo) window.requestAnimationFrame(reveal);
    },
    [selectFinding, reveal]
  );
  const details = (f: CodingFinding, many: boolean, act: { button: ReactNode; note: string | null } | null) => (
    <IssueDetails
      key={f.finding_id}
      c={c}
      f={f}
      n={numbers.get(f.finding_id) ?? ''}
      many={many}
      techKey={`${epKey}:w:${f.finding_id}:f`}
      on={f.finding_id === findingId}
      focus={focus}
      live={live}
      onSelect={selectWithEvidence}
      whose={whose}
      claimId={claimOf(c, f)}
      onClaim={toClaim}
      act={act}
    />
  );
  const support = (x: CodingCode, n: string, place: LinePlace, act: ReactNode, parts: CodingFinding[]) => (
    <LineSupport
      c={c}
      x={x}
      n={n}
      place={place}
      act={act}
      parts={parts}
      numbers={numbers}
      techKey={`${epKey}:l:${lineId(x)}:t`}
      focus={focus}
      onOpen={openEvidence}
      whose={whose}
      onClaim={(id) => toClaim(id, lineId(x))}
      onIssue={(id) => why(id)}
    />
  );
  const revealEncounter = useCallback((csn: string) => outline?.reveal(encounterPath(csn)), [outline, encounterPath]);
  // After a save the draft's row opens in section 3, and the encounter's note links to it.
  const openClaim = useCallback(
    (id: string, go?: boolean) => (go ? toClaim(id) : outline?.reveal([epKey, sec(3), `${epKey}:claim:${id}`])),
    [toClaim, outline, epKey, sec]
  );
  const episodeWork = useEpisodeWorkState(work, patientId ?? '', openClaim, toLine, revealEncounter);
  // Claims can be built: the command center answers, or the snapshot stands in for it.
  const liveClaims = work.mode === 'live' || work.mode === 'snapshot';
  // On a claim action in section 4, Accept change opens the builder for its issues on the first encounter and claim they change.
  const picksFor = (a: CodingAction) => {
    const list = (a.finding_ids?.length ? a.finding_ids : [a.finding_id]).map((id) => (id ? findingPicks.get(id) : undefined)).filter((x): x is LinePick => !!x);
    const first = list[0];
    if (!first) return [];
    const same = list.filter((p) => p.csn === first.csn && p.record === first.record);
    const byLine = new Map<string, LinePick>();
    for (const p of same) byLine.set(p.key, { ...p, apply: [...new Set([...(byLine.get(p.key)?.apply ?? []), ...p.apply])] });
    const order = (n: string) => n.split('.').map((x) => parseInt(x, 10) || 0);
    return [...byLine.values()].sort((a, z) => {
      const [x, y] = [order(a.n), order(z.n)];
      return x[0] - y[0] || x[1] - y[1] || x[2] - y[2];
    });
  };
  // An action whose issues were accepted onto a draft claim says which, and where; the claim goes out from section 3,
  // after its second review when it raises the expected payment.
  const actionFindings = (a: CodingAction) =>
    (a.finding_ids?.length ? a.finding_ids : [a.finding_id]).map((id) => findings.find((f) => f.finding_id === id)).filter((f): f is CodingFinding => !!f);
  const draftOf = (id: string) => (c.accounts.flatMap((x) => x.claims) as ClaimX[]).find((cl) => cl.claim_id === id) ?? null;
  const acceptedNote = (a: CodingAction) => {
    const done = actionFindings(a)
      .filter((f) => !!acceptedClaim(f))
      .sort((x, z) => byNumber(numbers.get(x.finding_id), numbers.get(z.finding_id)));
    if (!done.length) return null;
    const acc = acceptedClaim(done[0])!;
    const nos = done.map((f) => numbers.get(f.finding_id) ?? f.finding_id);
    const draft = draftOf(acc.claim);
    const next =
      draft && needsReview(draft)
        ? '. It raises the expected payment: a coding supervisor approves it in section 3, then it is submitted.'
        : /draft/.test(acc.text)
          ? '. Submit the draft in section 3 to send it.'
          : '.';
    return (
      <span className="cd-accepted">
        {nos.length === 1 ? 'Issue' : 'Issues'} {nos.join(', ')} accepted{' '}
        <button type="button" className="link" onClick={() => toClaim(acc.claim)}>
          {acc.text}
        </button>
        {next}
      </span>
    );
  };
  const onDraftClaimOnly = (a: CodingAction) => isClaimAction(a) && actionFindings(a).length > 0 && actionFindings(a).every((f) => !isOpen(f) && !!acceptedClaim(f));
  const ctx: IssueCtx = {
    numbers,
    lineNo,
    details,
    support,
    rowKey: (f) => `${epKey}:w:${f.finding_id}`,
    lineKey: (id) => `${epKey}:l:${id}`,
    selected: findingId,
    select: (id) => selectWithEvidence(id),
    jump: why,
    toClaim,
    drafts,
    accepted,
    act: (pick, compact) => <LineAction c={c} pick={pick} compact={compact} />,
    actNote: (pick) => lineActNote(c, pick, liveClaims),
  };
  const open = findings.filter(isOpen);
  const critical = open.filter((f) => f.critical).length;
  const urgent = open.filter(isUrgent).length;

  return (
    <EpisodePanel id={epKey} def={first} anchor={`cd-ep-${ep.episode_id}`} head={<EpisodeHead c={c} ep={ep} encs={encs} findings={findings} />} extra={ep.linked ? <LinkedRecord ep={ep} /> : undefined}>
      <EpisodeWorkProvider value={episodeWork}>
      <div className="cd-split">
        <div className="min-w-0">
          <Section id={sec(1)} n="1" title="Timeline" note="the hospital account, claims and encounters, and what was recorded at each, on one time axis">
            <EpisodeTimeline
              encounters={encs}
              accounts={accounts}
              items={items}
              cited={cited.ids}
              focus={focus}
              onOpen={openEvidence}
              onEncounter={toEncounter}
              selectedCsn={finding?.csn ?? null}
              mismatches={mismatches}
            />
          </Section>
          <Section
            id={sec(2)}
            n="2"
            title="Encounters"
            note={`${plural(encs.length, 'encounter')} · ${plural(open.length, 'open issue')}${critical ? `, ${critical} critical` : ''}${urgent ? `, ${urgent} urgent` : ''}`}
          >
            <div className="cd-intro">
              <p className="cd-note-fine">One row per encounter. Open one for its codes; an issue is the highlighted row of the code it is about, and opens for its details and evidence.</p>
              <details className="cd-more">
                <summary>Coding terms ({terms.length})</summary>
                <GlossLine terms={terms} />
              </details>
              <details className="cd-more">
                <summary>What makes an issue critical</summary>
                <p className="cd-note-fine">
                  It changes the payment, bills a code the record does not support, moves a quality measure or public
                  report, has a filing deadline within 7 days, or misses a diagnosis that counts toward a Medicare risk score
                  (<T k="HCC" />). Codes come only from signed provider notes; results, vital signs and recordings can only
                  start a question to the physician.
                </p>
              </details>
            </div>
            <EncountersSection c={c} ep={ep} epKey={epKey} blocks={blocks} issues={issues} layouts={layouts} ctx={ctx} />
          </Section>
          <Section id={sec(3)} n="3" title="Claims" note={`${plural(claimCount, 'claim')}, by the encounter they bill`}>
            <ClaimsSection
              c={c}
              ep={ep}
              epKey={epKey}
              numbers={numbers}
              lineNo={lineNo}
              hl={hl}
              work={liveClaims ? work : null}
              onIssue={(f) => why(f.finding_id)}
              toLine={toLine}
              onClaim={(id) => toClaim(id)}
            />
          </Section>
          <Section
            id={sec(4)}
            n="4"
            title="Epic actions"
            def={false}
            note={
              <>
                {plural(actions.length, 'action')} · <LiveBadge live={live} asOf={c.asOf} />
              </>
            }
          >
            <p className="cd-note-fine mb-2 max-w-[110ch]">
              Every simulated Epic action on this episode's issues: coding work queue items, In Basket queries to the physician
              and claim corrections. Each issue's details show its own.{' '}
              {live.mode === 'live'
                ? 'Approve or send them here; the command center carries them out. Preview a query to read it as the physician will.'
                : live.mode === 'snapshot'
                  ? "Approve them here: each goes on to its Epic work queue, the physician's In Basket or the clearinghouse (simulated). Preview a query to read it as the physician will."
                  : 'Start the coding command center (port 8774) to approve and send them from here.'}
            </p>
            {live.error && <p className="mb-2 text-[13px]" style={{ color: 'var(--c-alert)' }}>{live.error}</p>}
            <ActionRows
              actions={actions}
              live={live}
              prefix="4"
              noteFor={acceptedNote}
              onClaim={onDraftClaimOnly}
              accept={{
                can: (a) => isClaimAction(a) && picksFor(a).length > 0,
                node: (a) => (
                  <button type="button" className="btn" disabled={!liveClaims} title={liveClaims ? undefined : 'Start the coding command center (port 8774) to build claims.'} onClick={() => episodeWork.open(picksFor(a))}>
                    Accept change
                  </button>
                ),
                note: (a) => {
                  const ps = picksFor(a);
                  return ps.length ? `Accept change opens the claim builder with ${ps.length === 1 ? 'line' : 'lines'} ${ps.map((p) => p.n).join(', ')}` : null;
                },
              }}
            />
            {!actions.length && <p className="t-faint">No actions drafted for this episode.</p>}
          </Section>
        </div>
        <aside className="min-w-0" ref={asideRef}>
          <EvidenceReader c={c} ep={ep} csns={csns} cited={cited} focus={focus} onFocus={openEvidence} whose={whose} />
        </aside>
      </div>
      </EpisodeWorkProvider>
    </EpisodePanel>
  );
}

/**
 * The Coding tab: the patient's line, then the episodes, latest first. `sel` is the record's `?e=`: a finding id, an
 * episode id or an encounter (`v:<CSN>`); a link opens the path to it and scrolls there.
 */
export function CodingTab({ b, c: exported, sel, onSelect }: { b: PatientBundle; c: CodingBundle; sel: string | null; onSelect: (e: string | null, push?: boolean) => void }) {
  // The command center's claims (drafts and replacements made there included) over the exported ones; without it, the
  // snapshot's, with what was done in this browser.
  const liveWork = useLiveClaims(str(b.patient.patient_id));
  const snapshotWork = useSnapshotClaims(str(b.patient.patient_id), liveWork.mode === 'snapshot');
  const work = liveWork.mode === 'snapshot' ? snapshotWork : liveWork;
  // Reset the demo starts the episodes afresh (selections, builders and notes); what's open stays open.
  const [round, setRound] = useState(0);
  const reset = useCallback(() => {
    resetDemo();
    setRound((n) => n + 1);
  }, []);
  const c = useMemo(() => mergeLiveFindings(mergeLiveClaims(exported, work.claims), work.findings), [exported, work.claims, work.findings]);
  const episodes = useMemo(() => [...episodesInOrder(c)].reverse(), [c]);
  const { episodeId, findingId, csn, claimId } = useMemo(() => resolveSelection(c, sel), [c, sel]);
  // Only the link the tab opened with scrolls; clicks inside the tab leave the page where it is.
  const [linked] = useState<Linked>(() => ({
    finding: findingId,
    claim: claimId ?? null,
    csn: !findingId && sel?.startsWith('v:') ? csn : null,
    episode: !findingId && !claimId && sel && !sel.startsWith('v:') ? episodeId : null,
  }));
  if (!episodes.length) return null;
  return (
    <OutlineProvider scope={str(b.patient.patient_id) ?? 'patient'}>
      <div className="cd">
        <TopLine c={c} episodes={episodes} reset={work.mode === 'snapshot' ? reset : null} />
        {episodes.map((ep, k) => (
          <EpisodeView
            key={`${ep.episode_id}:${round}`}
            b={b}
            c={c}
            ep={ep}
            first={k === 0 || (!!claimId && ep.episode_id === episodeId)}
            findingId={findingId}
            linked={linked}
            onSelect={onSelect}
            work={work}
          />
        ))}
      </div>
    </OutlineProvider>
  );
}

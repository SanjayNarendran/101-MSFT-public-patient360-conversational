/**
 * The Coding tab's snapshot mode: what the tab shows and does when the coding command center can't be reached (in
 * Fabric always; here when port 8774 doesn't answer, or with ?ccc=off). The bundle's export gives the findings and the
 * Epic actions as they stood. The claims snapshot (public/coding/claims-snapshot/<PAT_ID>.json, written by the command
 * center's claims engine) gives Epic's claims as the command center lists them and, for each selection prepared there,
 * the claim builder's preview and claim document and what saving, the second review and submitting do. What a person
 * does here is kept in this browser (localStorage) and applied over the snapshot, worded as sent downstream to Epic,
 * the clearinghouse and the payer (simulated). Reset the demo clears it.
 */
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';

import type { Live, LiveAction } from '@/components/patient/coding/Actions';
import { ApiError, type Blocker, type ClaimWork } from '@/components/patient/coding/claimApi';
import type { CodingAction } from '@/components/patient/coding/types';
import type { ApiClaim, ClaimPreview, ClaimRequest, LiveFinding, SaveResult } from '@/lib/codingClaims';
import { statusWord } from '@/lib/codingView';

/* ------------------------------------------------------------------ the snapshot file */

/** One event after submit (submitted, 999, 277CA, 835), as the claims engine wrote it, and when it arrives. */
export interface SnapStep {
  after_s?: number | null;
  ts: string | null;
  event: string;
  text?: string | null;
  by?: string | null;
  edi?: string | null;
  paid?: number | null;
  allowed?: number | null;
  net?: number | null;
  payer_claim_number?: string | null;
}

export interface SnapRefusal {
  error?: string | null;
  message?: string | null;
  reasons?: string[] | null;
  blockers?: Blocker[] | null;
}

/** A selection prepared in the snapshot: the request, the builder's preview, and what saving, the second review and
 * submitting do. */
export interface SnapEntry {
  key?: string;
  request: ClaimRequest;
  preview: ClaimPreview;
  save?: SaveResult | { error: string; message?: string | null; reasons?: string[] | null } | null;
  approve?: { claim: Partial<ApiClaim> } | null;
  submit?: { claim?: Partial<ApiClaim> | null; steps?: SnapStep[] | null; refusal?: SnapRefusal | null } | null;
}

export interface SnapFile {
  pat_id: string;
  generated?: string | null;
  as_of?: string | null;
  claims?: ApiClaim[] | null;
  entries: SnapEntry[];
  objects?: Record<string, unknown>;
}

/** A value that is exactly {"$ref": key} stands for objects[key], which may hold refs itself. */
export function unref(x: unknown, o: Record<string, unknown>): unknown {
  if (Array.isArray(x)) return x.map((v) => unref(v, o));
  if (x && typeof x === 'object') {
    const r = x as Record<string, unknown>;
    if (typeof r.$ref === 'string' && Object.keys(r).length === 1) return unref(o[r.$ref], o);
    return Object.fromEntries(Object.entries(r).map(([k, v]) => [k, unref(v, o)]));
  }
  return x;
}

const files = new Map<string, Promise<SnapFile | null>>();

/** The patient's claims snapshot, read once per page (the Coding tab asks for it as it opens); null when there is none. */
export function loadSnapshot(patId: string): Promise<SnapFile | null> {
  let p = files.get(patId);
  if (!p) {
    p = fetch(`${import.meta.env.BASE_URL}coding/claims-snapshot/${encodeURIComponent(patId)}.json`, { headers: { Accept: 'application/json' } })
      .then(async (r) => {
        if (!r.ok) return null;
        const raw = (await r.json()) as SnapFile;
        if (!raw || !Array.isArray(raw.entries)) return null;
        const o = raw.objects ?? {};
        return { ...raw, claims: unref(raw.claims ?? null, o) as ApiClaim[] | null, entries: unref(raw.entries, o) as SnapEntry[], objects: undefined };
      })
      .catch(() => null);
    files.set(patId, p);
  }
  return p;
}

/** Forgets the snapshots read (for tests). */
export function forgetSnapshots(): void {
  files.clear();
}

const sorted = (v: string[] | null | undefined) => [...new Set(v ?? [])].sort().join(',');

/** The snapshot's key for a request: "<record>|<csn>|<sorted add>|<sorted apply>". */
export const requestKey = (r: Pick<ClaimRequest, 'record' | 'csn' | 'add' | 'apply'>) => `${r.record}|${r.csn}|${sorted(r.add)}|${sorted(r.apply)}`;

function entriesFor(file: SnapFile | null, key: string, claimId: string | null | undefined): SnapEntry | null {
  if (!file) return null;
  const same = file.entries.filter((e) => (e.key ?? requestKey(e.request)) === key);
  return same.find((e) => !!claimId && e.request.claim_id === claimId) ?? same.find((e) => !e.request.claim_id || !claimId) ?? null;
}

/** The entry prepared for a request: the same lines and issues on the same encounter and record, on the same claim
 * when both name one. */
export const findEntry = (file: SnapFile | null, req: ClaimRequest) => entriesFor(file, requestKey(req), req.claim_id);

/** A selection the snapshot has no preview for. */
export class SnapshotMissing extends Error {
  constructor() {
    super("This combination is prepared in Epic's claim edit work queue.");
  }
}

/* ------------------------------------------------------------------ what was done in this browser */

interface DraftRec {
  pat: string;
  /** The entry it was saved from: its key, and the claim its request named. */
  key: string;
  claim_id: string | null;
  stage: 'saved' | 'approved' | 'submitted';
  at: number;
  submitted_at?: number;
}

export interface DemoState {
  /** Drafts saved here, by claim id. */
  drafts: Record<string, DraftRec>;
  /** Epic actions approved here, by action id (when). */
  approved: Record<string, number>;
}

const STORE = 'p360.coding.demo';
const EMPTY: DemoState = { drafts: {}, approved: {} };
const listeners = new Set<() => void>();
let raw: string | null | undefined;
let cached: DemoState = EMPTY;

function readDemo(): DemoState {
  let r: string | null = null;
  try {
    r = localStorage.getItem(STORE);
  } catch {
    r = null;
  }
  if (r !== raw) {
    raw = r;
    try {
      const v = r ? (JSON.parse(r) as Partial<DemoState>) : null;
      cached = v ? { drafts: v.drafts ?? {}, approved: v.approved ?? {} } : EMPTY;
    } catch {
      cached = EMPTY;
    }
  }
  return cached;
}

function writeDemo(next: DemoState): void {
  try {
    localStorage.setItem(STORE, JSON.stringify(next));
  } catch {
    // Storage is off or full; the change goes unrecorded.
  }
  listeners.forEach((l) => l());
}

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
}

export function useDemoState(): DemoState {
  return useSyncExternalStore(subscribe, readDemo, readDemo);
}

/** Reset the demo: forgets everything approved, saved and sent in this browser. */
export function resetDemo(): void {
  try {
    localStorage.removeItem(STORE);
  } catch {
    // Nothing kept to clear.
  }
  listeners.forEach((l) => l());
}

/* ------------------------------------------------------------------ the snapshot with what was done here */

const UNSENT = new Set(['draft', 'drafted', 'needs_second_review']);
const STATUS_LABEL: Record<string, string> = { submitted: 'Sent', accepted: 'Accepted', paid: 'Paid', rejected: 'Rejected', denied: 'Denied' };

/** "Accepted, on draft claim C5-837I-01 v2", or once it has gone out "Accepted, on claim C3-837P-01-R1 (paid)". */
function acceptedLabel(cl: Pick<ApiClaim, 'claim_id' | 'version' | 'status'>): string {
  const v = cl.version && cl.version > 1 ? ` v${cl.version}` : '';
  return UNSENT.has(cl.status) ? `Accepted, on draft claim ${cl.claim_id}${v}` : `Accepted, on claim ${cl.claim_id}${v} (${statusWord(cl.status)})`;
}

/** Where a claim stands after the last event that has arrived. */
function stepStatus(s: SnapStep | undefined): string {
  if (!s) return 'submitted';
  if (/reject/i.test(s.text ?? '')) return 'rejected';
  if (/denied/i.test(s.text ?? '')) return 'denied';
  return s.event === '835' ? 'paid' : s.event === '277CA' ? 'accepted' : 'submitted';
}

const savedOf = (e: SnapEntry | null): SaveResult | null => (e?.save && !('error' in e.save && e.save.error) ? (e.save as SaveResult) : null);

interface Derived {
  claims: ApiClaim[] | null;
  findings: Map<string, LiveFinding>;
  /** Each claim saved here, as it stands, by the actions its save accepted. */
  byAction: Map<string, { claim: ApiClaim; stage: DraftRec['stage'] }>;
  /** When the last 999, 277CA or 835 still to come arrives (ms), or 0. */
  pendingUntil: number;
}

/** The snapshot's claims with the drafts saved here over them, and the issues those drafts accepted. */
export function deriveSnapshot(file: SnapFile | null, demo: DemoState, patId: string, now: number): Derived {
  const claims = new Map<string, ApiClaim>((file?.claims ?? []).map((cl) => [cl.claim_id, cl]));
  const findings = new Map<string, LiveFinding>();
  const byAction = new Map<string, { claim: ApiClaim; stage: DraftRec['stage'] }>();
  let pendingUntil = 0;
  const recs = Object.values(demo.drafts)
    .filter((d) => d.pat === patId)
    .sort((a, z) => a.at - z.at);
  for (const d of recs) {
    const e = entriesFor(file, d.key, d.claim_id);
    const saved = savedOf(e);
    if (!e || !saved) continue;
    let cl: ApiClaim = { ...saved.claim };
    if (d.stage !== 'saved' && e.approve?.claim) cl = { ...cl, ...e.approve.claim, claim_id: saved.claim.claim_id } as ApiClaim;
    if (d.stage === 'submitted' && e.submit && !e.submit.refusal) {
      const steps = e.submit.steps ?? [];
      const at = d.submitted_at ?? now;
      const since = (now - at) / 1000;
      const due = steps.filter((s) => (s.after_s ?? 0) <= since);
      const all = due.length === steps.length;
      if (!all) pendingUntil = Math.max(pendingUntil, at + Math.max(0, ...steps.map((s) => s.after_s ?? 0)) * 1000);
      const status = all && e.submit.claim?.status ? e.submit.claim.status : stepStatus(due[due.length - 1]);
      cl = {
        ...cl,
        ...(all ? (e.submit.claim ?? {}) : {}),
        claim_id: saved.claim.claim_id,
        status,
        status_label: STATUS_LABEL[status] ?? null,
        sent: true,
        history: [...(cl.history ?? []), ...due.map(({ after_s: _after, ...h }) => h)],
        payer_claim_number: due.find((s) => s.payer_claim_number)?.payer_claim_number ?? cl.payer_claim_number ?? null,
      };
    }
    // An event the engine didn't sign is the claim edit's.
    cl.history = (cl.history ?? []).map((h) => (h.by || ['999', '277CA', '835'].includes(h.event) ? h : { ...h, by: 'Epic claim edit (Simulated)' }));
    claims.set(cl.claim_id, cl);
    if (cl.original_claim_id && cl.original_claim_id !== cl.claim_id) {
      const orig = claims.get(cl.original_claim_id);
      if (orig) claims.set(orig.claim_id, { ...orig, replaced_by: cl.claim_id });
    }
    for (const a of saved.accepted ?? []) {
      findings.set(a.finding_id, { finding_id: a.finding_id, status: 'accepted', status_label: acceptedLabel(cl), is_open: false });
      if (a.action_id) byAction.set(a.action_id, { claim: cl, stage: d.stage });
    }
  }
  return { claims: file?.claims || recs.length ? [...claims.values()] : null, findings, byAction, pendingUntil };
}

/** "Dr. Raghavan" from "Meera Raghavan, MD". */
function doctor(name: string | null | undefined): string | null {
  const last = (name ?? '').split(',')[0].trim().split(/\s+/).pop();
  return last ? `Dr. ${last}` : null;
}

type Sendable = Pick<CodingAction, 'target' | 'kind'> & { query?: { to?: unknown } | null; title?: string | null; summary?: string | null };

/** "Dr. Raghavan's In Basket": the query's addressee, else the physician the action names. */
export function inBasketOf(a: Sendable): string {
  const to = typeof a.query?.to === 'string' ? a.query.to : null;
  const who = doctor(to) ?? /\bDr\. [A-Z][\w'-]+/.exec(`${a.title ?? ''} ${a.summary ?? ''}`)?.[0] ?? null;
  return who ? `${who}'s In Basket` : "the physician's In Basket";
}

/** Where an approved action goes, said as sent: "Sent to Epic's coding work queue (simulated)", "Query sent to
 * Dr. Raghavan's In Basket (simulated)". */
export function sentLabel(a: Sendable): string {
  const t = (a.target ?? '').toLowerCase();
  if (t.includes('in basket')) return `${/query/i.test(a.kind ?? '') ? 'Query sent' : 'Sent'} to ${inBasketOf(a)} (simulated)`;
  if (t.includes('coding')) return "Sent to Epic's coding work queue (simulated)";
  if (t.includes('claim edit')) return "Sent to Epic's claim edit work queue (simulated)";
  if (t.includes('clearinghouse')) return 'Sent to the clearinghouse (simulated)';
  if (t.includes('problem list')) return "Sent to Epic's problem list review (simulated)";
  return a.target ? `Sent to the ${a.target} (simulated)` : 'Sent to Epic (simulated)';
}

/** The actions as exported, with what was approved here, and the claim corrections the drafts saved here accepted. */
export function snapshotActions(actions: CodingAction[], demo: DemoState, d: Derived): Map<string, LiveAction> {
  const out = new Map<string, LiveAction>();
  for (const a of actions) {
    let x: LiveAction = { action_id: a.action_id, state: a.state, status_label: a.state_label ?? null, second_review: a.second_review ?? null };
    if (demo.approved[a.action_id]) x = { ...x, state: 'done', status_label: sentLabel(a) };
    const on = d.byAction.get(a.action_id);
    if (on) {
      const review = on.claim.status === 'needs_second_review';
      const sr = x.second_review;
      x = {
        ...x,
        state: review ? 'drafted' : 'done',
        status_label: review ? 'Needs second review' : on.stage === 'submitted' ? 'Sent to the clearinghouse (simulated)' : acceptedLabel(on.claim),
        second_review: sr?.required
          ? {
              ...sr,
              first_approval: sr.first_approval ?? { by: 'Coding analyst (Simulated)', ts: null, via: 'claim builder', claim_id: on.claim.claim_id },
              done: !review,
              label: review ? 'Needs second review' : 'Second review done',
            }
          : sr,
      };
    }
    out.set(a.action_id, x);
  }
  return out;
}

/** The patient's snapshot, once it has been read (null until then, or when there is none). */
export function useSnapshotFile(patId: string | null, on: boolean): SnapFile | null {
  const [file, setFile] = useState<SnapFile | null>(null);
  useEffect(() => {
    if (!on || !patId) return;
    let off = false;
    void loadSnapshot(patId).then((f) => !off && setFile(f));
    return () => {
      off = true;
    };
  }, [on, patId]);
  return file;
}

const refused = (r: SnapRefusal) => new ApiError(r.message ?? "It can't go out yet.", r.error ?? 'not_ready', r.reasons ?? [], r.blockers ?? []);

/** The claim work in snapshot mode, in the shape the command center's has: previews and documents from the snapshot,
 * and saving, the second review, submitting and discarding kept in this browser. */
export function useSnapshotClaims(patId: string | null, on: boolean): ClaimWork {
  const file = useSnapshotFile(patId, on);
  const demo = useDemoState();
  const [now, setNow] = useState(() => Date.now());
  const d = useMemo(() => deriveSnapshot(file, demo, patId ?? '', now), [file, demo, patId, now]);
  // While a submitted claim's 999, 277CA and 835 are still to come, the clock moves on so they arrive in turn.
  useEffect(() => {
    if (!on || d.pendingUntil <= Date.now()) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [on, d.pendingUntil]);
  const draft = (id: string) => readDemo().drafts[id] ?? null;
  const entryOf = useCallback(async (rec: DraftRec) => entriesFor(await loadSnapshot(rec.pat), rec.key, rec.claim_id), []);
  const preview = useCallback(async (req: ClaimRequest): Promise<ClaimPreview> => {
    const e = findEntry(await loadSnapshot(req.pat_id), req);
    if (!e) throw new SnapshotMissing();
    // A preview the claims engine refused keeps its {error, message}, as the command center would answer.
    const refusedPreview = e.preview as ClaimPreview & { error?: string; message?: string; reasons?: string[] };
    if (refusedPreview.error) throw new ApiError(refusedPreview.message ?? refusedPreview.error, refusedPreview.error, refusedPreview.reasons ?? []);
    return e.preview;
  }, []);
  const save = useCallback(async (req: ClaimRequest): Promise<SaveResult> => {
    const e = findEntry(await loadSnapshot(req.pat_id), req);
    if (!e?.save) throw new SnapshotMissing();
    if ('error' in e.save && e.save.error) throw new ApiError(e.save.message ?? e.save.error, e.save.error, e.save.reasons ?? []);
    const r = e.save as SaveResult;
    const cur = readDemo();
    if (cur.drafts[r.claim.claim_id]) {
      throw new ApiError(`${r.claim.claim_id} already has a draft saved in Epic (simulated). Submit or discard it in section 3 first.`, 'blocked', []);
    }
    const rec: DraftRec = { pat: req.pat_id, key: e.key ?? requestKey(e.request), claim_id: e.request.claim_id ?? null, stage: 'saved', at: Date.now() };
    writeDemo({ ...cur, drafts: { ...cur.drafts, [r.claim.claim_id]: rec } });
    return r;
  }, []);
  const approve = useCallback(
    async (id: string): Promise<{ claim: ApiClaim }> => {
      const rec = draft(id);
      const e = rec ? await entryOf(rec) : null;
      if (!rec || !e?.approve?.claim) throw new ApiError('This draft needs no second review.', 'conflict', []);
      const cur = readDemo();
      writeDemo({ ...cur, drafts: { ...cur.drafts, [id]: { ...rec, stage: 'approved' } } });
      return { claim: { ...savedOf(e)!.claim, ...e.approve.claim } as ApiClaim };
    },
    [entryOf]
  );
  const submit = useCallback(
    async (id: string): Promise<{ claim: ApiClaim }> => {
      const rec = draft(id);
      const e = rec ? await entryOf(rec) : null;
      if (!rec || !e?.submit) throw new ApiError("This draft isn't in the snapshot.", 'conflict', []);
      if (e.submit.refusal) throw refused(e.submit.refusal);
      const cur = readDemo();
      const at = Date.now();
      writeDemo({ ...cur, drafts: { ...cur.drafts, [id]: { ...rec, stage: 'submitted', submitted_at: at } } });
      setNow(at);
      return { claim: { ...savedOf(e)!.claim, status: 'submitted' } as ApiClaim };
    },
    [entryOf]
  );
  const discard = useCallback(async (id: string): Promise<{ claim_id: string }> => {
    const rec = draft(id);
    if (!rec) throw new ApiError("This draft isn't in the snapshot.", 'conflict', []);
    if (rec.stage === 'submitted') throw new ApiError("It has gone to the payer, so it can't be discarded.", 'conflict', []);
    const cur = readDemo();
    const drafts = { ...cur.drafts };
    delete drafts[id];
    writeDemo({ ...cur, drafts });
    return { claim_id: id };
  }, []);
  const refresh = useCallback(async () => undefined, []);
  return { claims: on ? d.claims : null, findings: on ? d.findings : null, mode: 'snapshot', refresh, preview, save, approve, submit, discard };
}

/** The Epic actions in snapshot mode, in the shape the command center's live status has: Approve sends one on
 * (simulated), kept in this browser. */
export function useSnapshotActions(actions: CodingAction[], patId: string | null, on: boolean): Live {
  const file = useSnapshotFile(patId, on);
  const demo = useDemoState();
  const live = useMemo(() => (on ? snapshotActions(actions, demo, deriveSnapshot(file, demo, patId ?? '', Date.now())) : null), [on, actions, demo, file, patId]);
  const act = useCallback(async (actionId: string) => {
    const cur = readDemo();
    writeDemo({ ...cur, approved: { ...cur.approved, [actionId]: Date.now() } });
  }, []);
  return { live, mode: 'snapshot', act, busy: null, error: null };
}

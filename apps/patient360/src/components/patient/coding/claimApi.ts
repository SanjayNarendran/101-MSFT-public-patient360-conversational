/**
 * The patient's claims from the coding command center (port 8774, through the dev server's /ccc-api proxy; Epic is
 * simulated), and the claim work it does: a dry run of adding codes or accepting changes, saving it as a draft, the
 * second review a draft that raises the expected payment needs, a simulated submission and discarding a draft made
 * here. Checked every 10 s, like the actions, and again after each save, approval, submit or discard.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { snapshotForced } from '@/components/patient/coding/cccMode';
import type { ApiClaim, ClaimPreview, ClaimRequest, LiveFinding, SaveResult } from '@/lib/codingClaims';

/** live: the command center answers; exported: it stopped answering; snapshot: it isn't there (snapshot.ts). */
export type Mode = 'checking' | 'live' | 'exported' | 'snapshot';

/** What holds a claim back when it is checked again at submit: a second review, a bill hold, a query, an unsigned note
 * or an edit, with the finding it is about. */
export interface Blocker {
  kind: string;
  text: string;
  finding_id?: string | null;
  finding_ids?: string[] | null;
  action_id?: string | null;
  waits_for?: string | null;
  edit?: string | null;
}

/** The command center's refusal: its message, its code (blocked, not_ready, conflict), each reason in a sentence and,
 * on submit, what holds the claim back. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string | null,
    readonly reasons: string[],
    readonly blockers: Blocker[] = []
  ) {
    super(message);
  }
}

async function json<T>(r: Response): Promise<T> {
  // The dev server answers unknown paths with the app's page, so only JSON counts as an answer.
  const isJson = (r.headers.get('content-type') ?? '').includes('json');
  const body = isJson ? ((await r.json()) as T & { message?: string; error?: string; reasons?: string[]; blockers?: Blocker[] }) : null;
  if (!r.ok || !body) {
    const reasons = (body?.reasons ?? []).filter((x) => x && x !== body?.message);
    throw new ApiError(body?.message ?? body?.error ?? `The command center answered ${r.status}.`, body?.error ?? null, reasons, body?.blockers ?? []);
  }
  return body;
}

/** Who gives a draft its second review here (simulated). The command center refuses the person who saved it. */
export const REVIEWER = { reviewer: 'Coding supervisor (Simulated)', role: 'Coding supervisor' };

async function post<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/ccc-api${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'Idempotency-Key': `p360-${path}-${Date.now()}` },
    body: JSON.stringify(body ?? {}),
  });
  return json<T>(r);
}

export function useLiveClaims(patientId: string | null) {
  // In Fabric there is no command center to ask; here, a first answer that doesn't come means snapshot mode for the
  // page, and the checks stop.
  const forced = useMemo(snapshotForced, []);
  const [claims, setClaims] = useState<ApiClaim[] | null>(null);
  const [findings, setFindings] = useState<Map<string, LiveFinding> | null>(null);
  const [mode, setMode] = useState<Mode>(forced ? 'snapshot' : 'checking');
  const answered = useRef(false);
  const refresh = useCallback(async () => {
    if (!patientId || forced) return;
    const get = (path: string) => fetch(`/ccc-api${path}`, { headers: { Accept: 'application/json' } });
    try {
      const j = await json<{ claims?: ApiClaim[] }>(await get(`/claims?pat=${encodeURIComponent(patientId)}`));
      setClaims(j.claims ?? []);
      setMode('live');
      answered.current = true;
    } catch {
      setClaims(null);
      setMode(answered.current ? 'exported' : 'snapshot');
      if (!answered.current) return;
    }
    // An issue accepted onto a draft claim, or open again after a discard: the findings' status follows the claims.
    try {
      const j = await json<{ findings?: LiveFinding[] }>(await get('/findings?scope=demo'));
      setFindings(new Map((j.findings ?? []).filter((f) => f.finding_id).map((f) => [f.finding_id, f])));
    } catch {
      setFindings(null);
    }
  }, [patientId]);
  const stop = forced || mode === 'snapshot';
  useEffect(() => {
    if (stop) return;
    void refresh();
    const t = window.setInterval(() => void refresh(), 10_000);
    return () => window.clearInterval(t);
  }, [refresh, stop]);
  const after = useCallback(
    async <T,>(work: Promise<T>): Promise<T> => {
      try {
        return await work;
      } finally {
        void refresh();
      }
    },
    [refresh]
  );
  const preview = useCallback((body: ClaimRequest) => post<ClaimPreview>('/claims/preview', body), []);
  const save = useCallback((body: ClaimRequest) => after(post<SaveResult>('/claims/save', body)), [after]);
  const approve = useCallback((id: string) => after(post<{ claim: ApiClaim }>(`/claims/${encodeURIComponent(id)}/approve`, REVIEWER)), [after]);
  const submit = useCallback((id: string) => after(post<{ claim: ApiClaim }>(`/claims/${encodeURIComponent(id)}/submit`)), [after]);
  const discard = useCallback((id: string) => after(post<{ claim_id: string }>(`/claims/${encodeURIComponent(id)}/discard`)), [after]);
  return { claims, findings, mode, refresh, preview, save, approve, submit, discard };
}

export type ClaimWork = ReturnType<typeof useLiveClaims>;

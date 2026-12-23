/** Small pieces the Coding tab's sections share: plain glosses, the Simulated tag, technical details. */
import type { ReactNode } from 'react';

import type { CodingEncounter, CodingFinding } from '@/components/patient/coding/types';
import { GLOSSARY, type Term } from '@/lib/codingView';

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export const cap = (s: string | null | undefined) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : '');
export const lowerFirst = (s: string) => (/^[A-Z][a-z]/.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s);
/** "Whitlock" from "Graham Whitlock, MD". */
export const surname = (name: string) => name.split(',')[0].trim().split(/\s+/).pop() ?? name;
/** Encounters grouped by their label, in order of first appearance: "Prenatal visit" with its 11 CSNs. */
export const byLabel = (encs: CodingEncounter[]) =>
  [...encs.reduce((m, e) => m.set(e.label, [...(m.get(e.label) ?? []), e]), new Map<string, CodingEncounter[]>())];

/** A coding term with its plain meaning on hover. */
export function T({ k, children }: { k: Term; children?: ReactNode }) {
  return (
    <abbr className="cd-term" title={`${k}: ${GLOSSARY[k]}`}>
      {children ?? k}
    </abbr>
  );
}

/** The plain meaning of each term, written where the term first appears. */
export function GlossLine({ terms }: { terms: Term[] }) {
  if (!terms.length) return null;
  return (
    <p className="cd-gloss" aria-label="What the coding terms mean">
      {terms.map((t) => (
        <span key={t}>
          <b>{t}</b> {GLOSSARY[t]}.
        </span>
      ))}
    </p>
  );
}

export function Sim() {
  return (
    <span className="syn-tag" title="Synthetic patients and figures; the Epic actions are simulated.">
      Simulated
    </span>
  );
}

/**
 * Identifiers and keys (database tables, finding and action ids, rule keys, the reader model and prompt) behind a
 * disclosure, so the plain account reads first.
 */
export function Tech({ children, label = 'Technical details' }: { children: ReactNode; label?: string }) {
  return (
    <details className="cd-tech" onClick={(e) => e.stopPropagation()}>
      <summary>{label}</summary>
      <div className="cd-tech-body">{children}</div>
    </details>
  );
}

/** "1 accepted": issues accepted onto a draft claim, which no longer count as open. Opens the first one's row. */
export function AcceptedCount({ accepted, onIssue }: { accepted: CodingFinding[]; onIssue?: (f: CodingFinding) => void }) {
  if (!accepted.length) return null;
  const title = accepted.map((f) => `${f.summary ?? f.finding_id}: ${f.status_label ?? 'accepted'}`).join('\n');
  if (!onIssue) return <span className="cd-count-acc" title={title}>{accepted.length} accepted</span>;
  return (
    <button
      type="button"
      className="link cd-count-acc"
      title={title}
      onClick={(e) => {
        e.stopPropagation();
        onIssue(accepted[0]);
      }}
    >
      {accepted.length} accepted
    </button>
  );
}

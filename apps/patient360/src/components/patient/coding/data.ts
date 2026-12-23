import type { CodingBundle } from '@/components/patient/coding/types';
import type { PatientBundle } from '@/lib/api';
import { hasCoding } from '@/lib/codingView';

/**
 * Fixtures for building the tab before a patient's coding data is loaded: in the dev server only, and only when
 * localStorage `p360.codingFixture` is '1'.
 */
const FIXTURES: Record<string, { default: CodingBundle }> = import.meta.env.DEV
  ? import.meta.glob<{ default: CodingBundle }>('../../../__tests__/fixtures/coding-*.json', { eager: true })
  : {};

function fixtureFor(patientId: string): CodingBundle | null {
  if (typeof localStorage === 'undefined' || localStorage.getItem('p360.codingFixture') !== '1') return null;
  const hit = Object.entries(FIXTURES).find(([path]) => path.endsWith(`coding-${patientId}.json`));
  return hit ? hit[1].default : null;
}

/** The patient's coding review, when there is one with at least one episode. */
export function codingOf(b: PatientBundle): CodingBundle | null {
  if (hasCoding(b.coding)) return b.coding;
  const f = import.meta.env.DEV ? fixtureFor(String(b.patient.patient_id ?? '')) : null;
  return hasCoding(f) ? f : null;
}

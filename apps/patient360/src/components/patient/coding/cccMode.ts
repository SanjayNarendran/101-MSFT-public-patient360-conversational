/**
 * Whether the Coding tab works with the coding command center (its claims engine and simulated Epic connectors,
 * reached through the dev server's /ccc-api proxy to port 8774) or reads a snapshot. A Fabric build has no command
 * center server, so it always reads the snapshot. VITE_CCC_OFF=1, or ?ccc=off (kept for the browser tab; ?ccc=on lifts
 * it), forces the snapshot here; otherwise the command center's first answer decides.
 */
import { LOCAL_DATA } from '@/lib/localMode';

const FLAG = 'p360.ccc';

export function snapshotForced(): boolean {
  if (import.meta.env.VITE_CCC_OFF === '1') return true;
  if (import.meta.env.PROD && !LOCAL_DATA) return true;
  try {
    const q = new URLSearchParams(window.location.search).get('ccc');
    if (q === 'off') sessionStorage.setItem(FLAG, 'off');
    else if (q === 'on') sessionStorage.removeItem(FLAG);
    return sessionStorage.getItem(FLAG) === 'off';
  } catch {
    return false;
  }
}

/**
 * Checks the coding demo in Fabric (scripts/33_patient360_coding.py --fabric runs it): for each coding patient it runs
 * record.ts's T-SQL queries on the Patient360 SQL endpoint as the Fabric function's getPatient and searchPatients do,
 * assembles the bundle the same way, and compares bundle.coding and the list's counts with the local API's
 * (npm run dev:local, port 5178). It lists every query the endpoint can't answer (a table or column it can't see).
 *
 *   P360_SQL_SERVER=<endpoint host> npx tsx local/check-fabric-coding.ts     (needs `az login`)
 */
import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import {
  DEFAULT_NAMES,
  assembleEpic,
  epicQueries,
  optional,
  searchSql,
  type Cell,
  type CodingBundle,
  type FileAccess,
  type Row,
} from '../rayfin/functions/src/record';

type Result = { recordset?: (Record<string, unknown>[] & { columns?: Record<string, { type: unknown }> }) | undefined };
type Request = { input(name: string, type: unknown, value: unknown): Request; query(text: string): Promise<Result> };
type Pool = { request(): Request; close(): Promise<void> };
type Mssql = {
  ConnectionPool: new (config: Record<string, unknown>) => { connect(): Promise<Pool> };
  BigInt: unknown;
  Float: unknown;
  NVarChar(length: number): unknown;
};

const sql = createRequire(new URL('../rayfin/functions/package.json', import.meta.url))('mssql') as Mssql;
const N = DEFAULT_NAMES;
const PATIENTS = (process.env.P360_PATIENTS ?? 'Z1001644,Z1002941,Z1003261,Z1009001,Z1009002').split(',');
const LOCAL = process.env.P360_LOCAL ?? 'http://127.0.0.1:5178';
const server = process.env.P360_SQL_SERVER;
if (!server) throw new Error('Set P360_SQL_SERVER to the Patient360 SQL endpoint host');

// As the Fabric function returns rows (function_app.ts normalise and toRows).
function normalise(value: unknown): Cell {
  if (value === null || value === undefined) return null;
  if (value instanceof Date) {
    const s = value.toISOString();
    return s.endsWith('T00:00:00.000Z') ? s.slice(0, 10) : s.slice(0, 19);
  }
  if (typeof value === 'bigint') return Number(value);
  if (typeof value === 'number' || typeof value === 'boolean') return value;
  return String(value);
}

const token = execFileSync('az', ['account', 'get-access-token', '--resource', 'https://database.windows.net/', '--query', 'accessToken', '-o', 'tsv'])
  .toString()
  .trim();
const pool = await new sql.ConnectionPool({
  server,
  port: 1433,
  database: N.p360,
  options: { encrypt: true, trustServerCertificate: false },
  authentication: { type: 'azure-active-directory-access-token', options: { token } },
  requestTimeout: 180_000,
}).connect();

async function run(text: string, params: Record<string, string | number> = {}): Promise<Row[]> {
  const request = pool.request();
  for (const [k, v] of Object.entries(params)) {
    if (!text.includes(`@${k}`)) continue;
    if (typeof v === 'number') request.input(k, Number.isInteger(v) ? sql.BigInt : sql.Float, v);
    else request.input(k, sql.NVarChar(400), v);
  }
  const recordset = (await request.query(text)).recordset ?? [];
  const bigint = new Set(
    Object.entries(recordset.columns ?? {})
      .filter(([, c]) => c.type === sql.BigInt)
      .map(([name]) => name)
  );
  return recordset.map((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, bigint.has(k) && v !== null ? Number(v) : normalise(v)])));
}

async function local<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`${LOCAL}/local-api/${path}`, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  if (!r.ok) throw new Error(`local ${path}: ${r.status}`);
  return (await r.json()) as T;
}

/** Paths where two values differ, at most `limit`. */
function diff(a: unknown, b: unknown, path = '', out: string[] = [], limit = 12): string[] {
  if (out.length >= limit) return out;
  if (Array.isArray(a) && Array.isArray(b)) {
    if (a.length !== b.length) out.push(`${path}: ${a.length} items in Fabric, ${b.length} locally`);
    for (let i = 0; i < Math.min(a.length, b.length); i++) diff(a[i], b[i], `${path}[${i}]`, out, limit);
    return out;
  }
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)]))
      diff((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k], path ? `${path}.${k}` : k, out, limit);
    return out;
  }
  const same = a === b || (a == null && b == null) || (typeof a === 'number' && typeof b === 'number' && Math.abs(a - b) < 1e-9);
  if (!same) out.push(`${path}: ${JSON.stringify(a)?.slice(0, 120)} in Fabric, ${JSON.stringify(b)?.slice(0, 120)} locally`);
  return out;
}

const counts = (c: CodingBundle | null | undefined) => {
  if (!c) return null;
  const lines = c.codes.filter((x) => x.code_row_id);
  return {
    open: c.findings.filter((f) => f.is_open).length,
    critical: c.findings.filter((f) => f.is_open && f.critical).length,
    lines: lines.length,
    citations: lines.reduce((t, x) => t + (x.citations?.length ?? 0), 0),
    episodes: c.episodes.length,
    claims: c.accounts.reduce((t, a) => t + a.claims.length, 0),
    actions: c.actions.length,
  };
};

const none: FileAccess = { baseUrl: '', query: '', expiresOn: '', scope: '', source: 'documents', error: 'not signed' };

// Snapshot mode (P360_SNAPSHOT=<file>): every record query's row count and a hash of its rows for P360_PATIENTS, written
// the first time and compared afterwards, so a change to the Bronze tables can be shown to leave other patients' records
// as they were. The coding queries are left out: they answer only once the coding demo is in.
if (process.env.P360_SNAPSHOT) {
  const { createHash } = await import('node:crypto');
  const { existsSync, readFileSync, writeFileSync } = await import('node:fs');
  const file = process.env.P360_SNAPSHOT;
  const snap: Record<string, Record<string, { rows: number; hash: string } | { error: string }>> = {};
  for (const id of PATIENTS) {
    const head = await run(`SELECT p.PAT_MRN_ID AS mrn FROM ${N.clarity}.dbo.PATIENT p WHERE p.PAT_ID = @id`, { id });
    const params = { id, mrn: String(head[0]?.mrn ?? '') };
    snap[id] = {};
    for (const q of epicQueries('tsql', N).filter((x) => !x.id.startsWith('coding'))) {
      try {
        const rows = (await run(q.sql, params)).map((r) => JSON.stringify(Object.entries(r).sort(([a], [b]) => a.localeCompare(b)))).sort();
        snap[id][q.id] = { rows: rows.length, hash: createHash('sha256').update(rows.join('\n')).digest('hex').slice(0, 16) };
      } catch (e) {
        snap[id][q.id] = { error: (e instanceof Error ? e.message : String(e)).slice(0, 160) };
      }
    }
    const n = (k: string) => (snap[id][k] && 'rows' in snap[id][k] ? (snap[id][k] as { rows: number }).rows : '-');
    console.log(`${id}  encounters ${n('encounters')}, labs ${n('labs')}, vitals ${n('vitals')}, medications ${n('medications')}, documents ${n('documents')}`);
  }
  await pool.close();
  if (!existsSync(file)) {
    writeFileSync(file, JSON.stringify(snap, null, 1));
    console.log(`Snapshot written to ${file}`);
    process.exit(0);
  }
  const before = JSON.parse(readFileSync(file, 'utf8')) as typeof snap;
  const changed = PATIENTS.flatMap((id) =>
    Object.keys({ ...before[id], ...snap[id] })
      .filter((k) => JSON.stringify(before[id]?.[k]) !== JSON.stringify(snap[id]?.[k]))
      .map((k) => `${id} ${k}: ${JSON.stringify(before[id]?.[k])} before, ${JSON.stringify(snap[id]?.[k])} now`)
  );
  console.log(changed.length ? `${changed.length} differences:\n  ${changed.join('\n  ')}` : 'Every record query answers as in the snapshot.');
  process.exit(changed.length ? 1 : 0);
}

const problems: string[] = [];
const totals = { open: 0, critical: 0, lines: 0, citations: 0 };
for (const id of PATIENTS) {
  const head = await run(`SELECT p.PAT_MRN_ID AS mrn FROM ${N.clarity}.dbo.PATIENT p WHERE p.PAT_ID = @id`, { id });
  if (!head.length) {
    problems.push(`${id}: not in ${N.clarity}.dbo.PATIENT`);
    continue;
  }
  const params = { id, mrn: String(head[0].mrn) };
  const rows: Record<string, Row[]> = {};
  for (const q of epicQueries('tsql', N)) {
    try {
      rows[q.id] = await run(q.sql, params);
    } catch (e) {
      rows[q.id] = [];
      // The function shows the record without an optional query; a coding query must answer for the coding tab.
      if (q.id.startsWith('coding') || !optional(q.id)) problems.push(`${id} ${q.id}: ${e instanceof Error ? e.message : String(e)}`);
    }
  }
  const fabric = assembleEpic(rows, { slide: none, radiology: none, report: none, documents: none, archive: none }, {
    workspace: '', endpoint: server, database: N.p360, queries: [], totalMs: 0, showcaseSql: '', servedAt: '',
  }).coding;
  const mine = (await local<{ coding?: CodingBundle | null }>(`getPatient?patientId=${id}`)).coding ?? null;
  const [f, l] = [counts(fabric), counts(mine)];
  console.log(`${id}  Fabric ${JSON.stringify(f)}`);
  if (JSON.stringify(f) !== JSON.stringify(l)) problems.push(`${id}: counts differ; locally ${JSON.stringify(l)}`);
  const d = diff(fabric, mine);
  if (d.length) problems.push(`${id}: bundle.coding differs from local mode:\n    ${d.join('\n    ')}`);
  if (f) for (const k of Object.keys(totals) as (keyof typeof totals)[]) totals[k] += f[k];
}

// The list's two numbers, as searchPatients returns them for these patients.
const s = searchSql('tsql', N, { ids: PATIENTS });
const listed = await run(s.list, s.params).catch((e) => {
  problems.push(`patient list: ${e instanceof Error ? e.message : String(e)}`);
  return [] as Row[];
});
type Listed = { patient_id: string; code_mismatches?: number; critical_mismatches?: number };
const mineList = await local<Listed[] | { patients?: Listed[] }>('searchPatients', { ids: PATIENTS });
const mineRows = Array.isArray(mineList) ? mineList : mineList.patients ?? [];
for (const id of PATIENTS) {
  const f = listed.find((r) => r.patient_id === id);
  const l = mineRows.find((r) => r.patient_id === id);
  const fc = f ? `${f.code_mismatches}/${f.critical_mismatches}` : 'missing';
  const lc = l ? `${l.code_mismatches}/${l.critical_mismatches}` : 'missing';
  console.log(`${id}  list ${fc} (open/critical)`);
  if (fc !== lc) problems.push(`${id}: the list shows ${fc} in Fabric, ${lc} locally`);
}
console.log(`Total: ${totals.open} open, ${totals.critical} critical, ${totals.lines} lines, ${totals.citations} code citations`);
await pool.close();
if (problems.length) {
  console.log(`\n${problems.length} problems:\n  ${problems.join('\n  ')}`);
  process.exit(1);
}
console.log('Fabric matches local mode for every coding patient.');

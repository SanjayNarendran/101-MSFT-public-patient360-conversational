// Builds the Coding command center (apps/coding/web) as the read-only snapshot Fabric App in dist/: fixture mode
// (VITE_DATA=fixtures, no app server), the time the snapshot was taken (VITE_SNAPSHOT_LABEL) and Patient 360's Fabric
// address for its links (VITE_P360_BASE), both from snapshot.json, which `deploy_fabric.py build` writes after it has
// saved the app server's answers into the fixtures. `rayfin up` runs this again before it uploads; it reads the same
// files, so it builds the same snapshot.
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const app = join(dirname(fileURLToPath(import.meta.url)), '..');
const web = join(app, '..', 'web');
const out = join(app, 'dist');
const snapFile = join(app, 'snapshot.json');
if (!existsSync(snapFile)) {
  console.error('No snapshot.json: run `.venv/bin/python apps/coding/deploy_fabric.py build` first.');
  process.exit(1);
}
const snap = JSON.parse(readFileSync(snapFile, 'utf8'));
const vite = join(web, 'node_modules', 'vite', 'bin', 'vite.js');
if (!existsSync(vite)) {
  console.error('No Vite in apps/coding/web: run `npm install` there (Node 22 or 24).');
  process.exit(1);
}
const env = { ...process.env, VITE_DATA: 'fixtures', VITE_SNAPSHOT_LABEL: snap.label, VITE_P360_BASE: snap.p360_base || '' };
const r = spawnSync(process.execPath, [vite, 'build', '--outDir', out, '--emptyOutDir', '--sourcemap', 'false', '--logLevel', 'warn'],
  { cwd: web, env, stdio: 'inherit' });
if (r.status !== 0) process.exit(r.status ?? 1);

const walk = (d) => readdirSync(d).flatMap((n) => (statSync(join(d, n)).isDirectory() ? walk(join(d, n)) : [join(d, n)]));
const files = walk(out);
const bytes = files.reduce((s, f) => s + statSync(f).size, 0);
console.log(`Built the snapshot of ${snap.label} (${files.length} files, ${(bytes / 1024 / 1024).toFixed(1)} MB) → ${relative(app, out)}/`);
console.log(`Patient 360 links: ${snap.p360_base || 'http://127.0.0.1:5178 (no Fabric address in the state file)'}`);

// Builds the Rayfin static site in apps/rcm/fabric-app/dist/ from apps/rcm/index.html and apps/rcm/assets/.
// Adds content hashes to every asset URL in index.html so browsers never mix stale cached files after a redeploy.
import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import { build } from 'esbuild';

const app = join(dirname(fileURLToPath(import.meta.url)), '..');
const site = join(app, '..');
const out = join(app, 'dist');

if (existsSync(out)) rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
cpSync(join(site, 'index.html'), join(out, 'index.html'));
cpSync(join(site, 'assets'), join(out, 'assets'), {
  recursive: true,
  filter: (p) => !/(^|\/)\.|\.new$/.test(relative(site, p)),
});
cpSync(join(site, '..', '..', 'LICENSE'), join(out, 'LICENSE.txt'));
cpSync(join(app, 'node_modules/@microsoft/rayfin-client/LICENSE'), join(out, 'assets/vendor/LICENSE-rayfin.txt'));
cpSync(join(app, 'node_modules/pluralize/LICENSE'), join(out, 'assets/vendor/LICENSE-pluralize.txt'));

// Bundle the Rayfin bridge and load it before assets/js/chat.js in the Fabric build only
await build({
  entryPoints: [join(app, 'src', 'rayfin-bridge.js')],
  outfile: join(out, 'assets', 'rayfin-bridge.js'),
  bundle: true,
  format: 'iife',
  platform: 'browser',
  target: 'es2020',
  minify: true,
  legalComments: 'linked',
  logLevel: 'warning',
});

const indexPath = join(out, 'index.html');
const chatTag = '<script src="assets/js/chat.js"></script>';
const rawHtml = readFileSync(indexPath, 'utf8');
if (!rawHtml.includes(chatTag)) throw new Error('index.html is missing the chat.js script tag');
writeFileSync(indexPath, rawHtml.replace(chatTag, `<script src="assets/rayfin-bridge.js"></script>\n  ${chatTag}`));

const required = [
  'index.html', 'assets/rayfin-bridge.js', 'assets/data.js', 'assets/accounts.js', 'assets/styles.css', 'assets/chat.css',
  'assets/icons/fluent/LICENSE', 'assets/vendor/LICENSE-d3.txt',
  'assets/rcm.css', 'assets/vendor/d3.min.js', 'assets/js/core.js', 'assets/js/charts.js', 'assets/js/findings.js', 'assets/js/drawer.js',
  'assets/js/overview.js', 'assets/js/insights.js', 'assets/js/operations.js', 'assets/js/intelligence.js', 'assets/js/chat.js',
  'assets/explore.js', 'assets/js/xlsx.js', 'assets/js/glossary.js', 'assets/js/explore.js', 'assets/js/reports.js', 'assets/glossary.css',
  'assets/tab-explore.css', 'assets/tab-reports.css', 'assets/overview.css', 'assets/pipeline.css', 'assets/actions.css',
  'assets/tab-briefing.css', 'assets/js/pipeline.js', 'assets/js/actions.js', 'assets/js/briefing.js',
  'assets/deck.css', 'assets/js/deck.js', 'assets/js/icons.js', 'assets/js/strip.js', 'assets/layout.css',
  'assets/worklist.css', 'assets/js/worklist.js',
];
for (const f of required) {
  if (!existsSync(join(out, f))) throw new Error(`Build output is missing ${f}`);
}

const hashOf = (path) => createHash('sha256').update(readFileSync(join(out, path))).digest('hex').slice(0, 10);
let versioned = 0;
const html = readFileSync(indexPath, 'utf8').replace(/\b(src|href)="(assets\/[^"?#]+)"/g, (m, attr, path) => {
  if (!existsSync(join(out, path))) throw new Error(`index.html references missing file ${path}`);
  versioned += 1;
  return `${attr}="${path}?v=${hashOf(path)}"`;
});
writeFileSync(indexPath, html);

const walk = (d) => readdirSync(d).flatMap((n) => (statSync(join(d, n)).isDirectory() ? walk(join(d, n)) : [join(d, n)]));
const files = walk(out);
const bytes = files.reduce((s, f) => s + statSync(f).size, 0);
console.log(`Built ${files.length} files (${(bytes / 1024).toFixed(0)} KB), ${versioned} asset URLs versioned -> ${relative(app, out)}/`);

// Builds the isolated Rayfin static site in apps/dqm/fabric-app/dist/ from apps/dqm/index.html and apps/dqm/assets/.
// Adds content hashes to every asset URL in index.html so browsers never mix stale cached files after redeploy.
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

// Bundle Rayfin bridge and inject it before assets/js/chat.js in the Fabric build only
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
if (!rawHtml.includes(chatTag)) throw new Error('index.html missing chat.js script tag');
writeFileSync(indexPath, rawHtml.replace(chatTag, `<script src="assets/rayfin-bridge.js"></script>\n  ${chatTag}`));

const required = [
  'index.html',
  'assets/rayfin-bridge.js',
  'assets/data.js',
  'assets/vendor/LICENSE-d3.txt',
  'assets/styles.css',
  'assets/chat.css',
  'assets/vendor/d3.min.js',
  'assets/js/core.js',
  'assets/js/charts.js',
  'assets/js/chat.js',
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

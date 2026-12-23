import type { IncomingMessage, ServerResponse } from 'node:http';
import { defineConfig } from 'vite';

// The app server (apps/coding/server/server.py). CODING_API points the dev proxy somewhere else, e.g. a test stub.
const API = process.env.CODING_API || 'http://127.0.0.1:8774';

/** When the app server is down, answer /api calls with 200 and an x-ccc-offline header instead of a 500, so the browser
 *  logs no failed request and the client switches to its fixtures. The event stream gets one 'offline' event and asks
 *  the browser to wait 10 seconds before it tries again. */
function offline(req: IncomingMessage, res: ServerResponse) {
  if (res.headersSent || res.writableEnded) return;
  const sse = (req.url || '').startsWith('/api/stream') || String(req.headers.accept || '').includes('text/event-stream');
  if (sse) {
    res.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-cache', 'x-ccc-offline': '1' });
    res.end('retry: 10000\nevent: offline\ndata: {}\n\n');
    return;
  }
  res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store', 'x-ccc-offline': '1' });
  res.end(JSON.stringify({ status: 'offline', detail: `No app server at ${API}` }));
}

export default defineConfig({
  // Relative asset paths: the same build works at / on the Python server and under any path on a static host.
  base: './',
  server: {
    host: '127.0.0.1',
    port: 5179,
    strictPort: true,
    proxy: {
      '/api': {
        target: API,
        changeOrigin: true,
        configure(proxy) {
          // Server-sent events: keep the stream unbuffered through the proxy.
          proxy.on('proxyRes', (proxyRes, _req, res) => {
            if (String(proxyRes.headers['content-type'] || '').includes('text/event-stream')) {
              res.setHeader('cache-control', 'no-cache, no-transform');
              res.setHeader('x-accel-buffering', 'no');
            }
          });
          proxy.on('error', (_err, req, res) => {
            if (res && 'writeHead' in res) offline(req, res as ServerResponse);
          });
        },
      },
    },
  },
  preview: { host: '127.0.0.1', port: 5179, strictPort: true },
  build: {
    target: 'es2022',
    outDir: 'dist',
    assetsDir: 'assets',
    sourcemap: true,
    chunkSizeWarningLimit: 900,
  },
});

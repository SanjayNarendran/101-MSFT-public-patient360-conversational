// The event stream (GET /api/stream): action, change, source, finding, mode and heartbeat events. The browser's EventSource
// reconnects by itself after a dropped connection; when it gives up (an error status, a wrong content type) this client
// reopens it with a growing delay (1 s doubling to 30 s), and reopens it too when nothing, not even a heartbeat (the
// server sends one on connecting and every 15 seconds), has arrived for 35 seconds: a proxy can leave a dead stream open.
// The stream counts as open from its first event, so the dev proxy's offline answer (an 'offline' event) never does. When the server says events may have been lost (a heartbeat with gap: true), subscribers of
// 'gap' hear it and should reload their state. In fixture mode views get the same events from emitLocal.

import type { StreamEventName, StreamEvents } from './types';

export type StreamStatus = 'off' | 'connecting' | 'open' | 'retrying';
const NAMES: StreamEventName[] = ['action', 'change', 'source', 'finding', 'mode', 'heartbeat'];
const WATCHDOG_MS = 35_000;

type Fn = (data: unknown, ev?: MessageEvent) => void;

export class Stream {
  private es: EventSource | null = null;
  private url = '';
  private handlers = new Map<string, Set<Fn>>();
  private statusFns = new Set<(s: StreamStatus) => void>();
  private retries = 0;
  private retryTimer = 0;
  private watchdog = 0;
  private lastId: string | null = null;
  private _status: StreamStatus = 'off';

  get status(): StreamStatus { return this._status; }

  on<K extends StreamEventName>(name: K, fn: (data: StreamEvents[K], ev?: MessageEvent) => void): () => void {
    let set = this.handlers.get(name);
    if (!set) this.handlers.set(name, (set = new Set()));
    set.add(fn as Fn);
    return () => { set!.delete(fn as Fn); };
  }

  onStatus(fn: (s: StreamStatus) => void): () => void {
    this.statusFns.add(fn);
    return () => { this.statusFns.delete(fn); };
  }

  /** Open the stream at an absolute URL. */
  start(url: string): void {
    this.stop();
    this.url = url;
    this.connect();
  }

  stop(): void {
    clearTimeout(this.retryTimer);
    clearTimeout(this.watchdog);
    this.es?.close();
    this.es = null;
    this.setStatus('off');
  }

  /** Deliver an event as if it came from the server (fixture mode, and the views' own optimistic updates). */
  emitLocal<K extends StreamEventName>(name: K, data: StreamEvents[K]): void {
    this.deliver(name, data);
  }

  private setStatus(s: StreamStatus): void {
    if (s === this._status) return;
    this._status = s;
    for (const fn of this.statusFns) fn(s);
  }

  private connect(): void {
    clearTimeout(this.retryTimer);
    this.setStatus(this.retries ? 'retrying' : 'connecting');
    const u = new URL(this.url, location.href);
    if (this.lastId) u.searchParams.set('last_event_id', this.lastId);
    const es = new EventSource(u.href);
    this.es = es;
    es.onopen = () => { this.kick(); };
    es.onerror = () => {
      if (es !== this.es) return;
      if (es.readyState === EventSource.CLOSED) this.reopen();
      else this.setStatus('retrying');
    };
    for (const name of NAMES) es.addEventListener(name, (ev) => this.receive(name, ev as MessageEvent));
    es.addEventListener('offline', () => { if (es === this.es) this.setStatus('retrying'); });
    es.onmessage = (ev) => this.receive('message', ev);
  }

  private reopen(): void {
    this.es?.close();
    this.es = null;
    clearTimeout(this.watchdog);
    const delay = Math.min(30_000, 1000 * 2 ** this.retries) * (0.8 + Math.random() * 0.4);
    this.retries++;
    this.setStatus('retrying');
    this.retryTimer = window.setTimeout(() => this.connect(), delay);
  }

  private kick(): void {
    clearTimeout(this.watchdog);
    this.watchdog = window.setTimeout(() => this.reopen(), WATCHDOG_MS);
  }

  private receive(name: string, ev: MessageEvent): void {
    if (ev.lastEventId) this.lastId = ev.lastEventId;
    this.retries = 0;
    this.setStatus('open');
    this.kick();
    let data: unknown = ev.data;
    if (typeof ev.data === 'string' && ev.data.length) {
      try { data = JSON.parse(ev.data); } catch { data = ev.data; }
    }
    this.deliver(name, data, ev);
    if (name === 'heartbeat' && data && typeof data === 'object' && (data as { gap?: unknown }).gap) this.deliver('gap', data, ev);
  }

  /** Called when the server may have dropped events while this client was away: reload what the view shows. */
  onGap(fn: () => void): () => void {
    let set = this.handlers.get('gap');
    if (!set) this.handlers.set('gap', (set = new Set()));
    const f: Fn = () => fn();
    set.add(f);
    return () => { set!.delete(f); };
  }

  private deliver(name: string, data: unknown, ev?: MessageEvent): void {
    for (const fn of this.handlers.get(name) ?? []) {
      try { fn(data, ev); } catch (err) { console.error(err); }
    }
    for (const fn of this.handlers.get('*') ?? []) {
      try { fn({ name, data }, ev); } catch (err) { console.error(err); }
    }
  }
}

export const stream = new Stream();

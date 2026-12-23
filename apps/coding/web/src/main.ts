// Start: theme, hatch patterns, fonts, the data mode (live or fixtures), the shell, keys, the router, then the demo when
// the page is opened with ?autoplay=1.

import {
  bindTips, closePopovers, Director, initTheme, installHatchDefs, installKeys, keys, setSystemZone, toggleTheme, tweensRunning, wait, wallNow,
} from './kit';
import { api, stream, type Profile } from './api';
import { Shell } from './shell/shell';
import { PlainShell } from './shell/plain';
import { Router, routeFor } from './router';

const FACES = [
  '400 15px "Fira Sans"', 'italic 400 15px "Fira Sans"', '500 15px "Fira Sans"', '600 15px "Fira Sans"',
  '500 15px "Fira Sans Condensed"', '600 15px "Fira Sans Condensed"', '400 15px "Fira Mono"',
];

function loadFonts(): Promise<unknown> {
  if (!document.fonts) return Promise.resolve();
  return Promise.race([Promise.all(FACES.map((f) => document.fonts.load(f))), wait(4000)]).then(() => document.fonts.ready);
}

declare global {
  /** For the console, tests and tools/record.py: the API client, the event stream, the director, the shell; now on the
   *  system's wall clock (ms in the frame of the app's times, which is Date.now() only when this machine is in the system's
   *  zone); and busy, the kit tweens still running (count-ups, rings, camera moves). */
  interface Window { __ccc?: { api: typeof api; stream: typeof stream; director: Director; shell: Shell; plain: PlainShell; now: () => number; busy: () => number } }
}

async function boot(): Promise<void> {
  initTheme();
  installHatchDefs();
  const fonts = loadFonts();
  const data = api.init();

  let profile: Profile | null = null;
  let router!: Router;
  const director = new Director((r) => router.navigate(r));
  const shell = new Shell({ navigate: (r) => void router.navigate(r), routeFor, data: () => api.state });
  const plain = new PlainShell();
  router = new Router({ shell, plain, api, stream, director, profile: () => profile });

  api.onState((s) => { shell.topbar.setData(s); plain.setData(s); });
  await data;
  shell.topbar.setData(api.state);
  plain.setData(api.state);
  // Opened while the server was away (a restart): load again once it answers, so the page shows the live data.
  api.watchForServer(() => location.reload());
  try {
    profile = await api.profile();
  } catch (err) {
    console.warn('No system profile:', (err as Error).message);
  }
  // Every clock on screen runs on the system's zone (server times are its wall clock), whatever zone this machine is in.
  setSystemZone(profile?.system?.timezone ?? (typeof profile?.timezone === 'string' ? profile.timezone : null));
  shell.topbar.setProfile(profile);

  // Approval or Auto lives on the server once it has /api/mode: read it now, follow its `mode` events and send it the
  // switches a person makes. The switch shows at once; the server's own events correct it (a POST's answer isn't ordered
  // with the stream, so it isn't applied). A demo's switch stays in this browser, like the demo's approvals.
  const follow = (info: { mode?: unknown } | null | undefined) => {
    if ((info?.mode === 'auto' || info?.mode === 'approval') && info.mode !== shell.topbar.mode) shell.topbar.setMode(info.mode);
  };
  void api.mode().then(follow, () => undefined);
  stream.on('mode', follow);
  shell.topbar.onPick((m) => {
    if (director.playing) return;
    api.setMode(m).catch((err: Error) => {
      console.warn("The server didn't take the mode:", err.message);
      void api.mode().then(follow, () => undefined);
    });
  });

  keys.app({ key: 'd', label: 'Switch between Light and Dark', run: () => toggleTheme() });
  keys.app({ key: ' ', label: "Play this view's demo", run: () => void director.play() });
  // The help sheet belongs to the old stage; the plain pages have no keys to list but D.
  keys.app({ key: '?', label: 'Open or close this help', run: () => { if (plain.shown) return false; shell.help.toggle(); return true; } });
  keys.app({
    key: 'Escape', label: 'Close the panel',
    run: () => {
      if (closePopovers() || shell.help.close()) return true;
      if (shell.panel.isOpen) { shell.panel.close(); return true; }
      if (!director.playing) return false;
      director.stop();
      return true;
    },
  });
  installKeys();
  bindTips();

  await fonts;
  router.start();
  await router.ready();
  window.__ccc = { api, stream, director, shell, plain, now: () => wallNow().getTime(), busy: tweensRunning };
  window.__appReady = true;
  api.startStream();

  if (new URLSearchParams(location.search).has('autoplay')) {
    await wait(700);
    await director.play();
  }
}

void boot();

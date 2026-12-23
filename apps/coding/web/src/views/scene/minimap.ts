// Where the river went. When the camera moves from the river into an encounter, a still copy of the river shrinks into
// the stage's top-right corner, rings once on the encounter's leak band and fades: the encounter view keeps that corner
// for its rules control. This remembers the corner, the encounter and the leak outside the view, so going back to
// #/scene grows the river out of that corner with the leak lit. Going anywhere else forgets it.

import { on } from '../../kit';

class SceneMinimap {
  /** The encounter and leak the camera went into. */
  csn: string | null = null;
  leak: string | null = null;
  /** The corner the river went into, in page coordinates, until the scene has used it. */
  lastRect: DOMRect | null = null;
  private off: (() => void) | null = null;

  remember(rect: DOMRect, csn: string, leak: string | null): void {
    this.lastRect = rect;
    this.csn = csn;
    this.leak = leak;
    this.off?.();
    this.off = on(window, 'hashchange', () => {
      const hash = location.hash;
      if (!hash.startsWith('#/encounter/') && !hash.startsWith('#/scene')) this.forget();
    });
  }

  /** The way back has been taken (or isn't wanted): the next scene settles in from the left. */
  forget(): void {
    this.lastRect = null;
    this.csn = null;
    this.leak = null;
    this.off?.();
    this.off = null;
  }

  /** The encounter view calls this on arrival (the camera used to leave a mini-map in its corner); nothing stays there now. */
  hide(): void { /* nothing to hide */ }
}

export const sceneMinimap = new SceneMinimap();

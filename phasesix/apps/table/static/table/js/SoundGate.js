// @ts-check
import { Emitter } from "./Emitter.js";

/**
 * Browsers block audible playback until the user interacted with the page. Media that failed to
 * start reports here; the next pointer or key press (a user gesture) retries all of them.
 *
 * @extends {Emitter<{change: boolean}>}
 */
export class SoundGate extends Emitter {
  constructor() {
    super();
    this.blocked = false;
    /** @type {Set<() => void>} */
    this._retries = new Set();
    this._installed = false;
  }

  /** Listen for the first user gesture on the window. */
  install() {
    if (this._installed) return;
    this._installed = true;
    const onGesture = () => {
      if (this.blocked) this.unlock();
    };
    window.addEventListener("pointerdown", onGesture, true);
    window.addEventListener("keydown", onGesture, true);
  }

  /**
   * Playback was refused; `retry` runs on the next user gesture.
   * @param {() => void} retry
   */
  report(retry) {
    this._retries.add(retry);
    if (!this.blocked) {
      this.blocked = true;
      this.emit("change", true);
    }
  }

  /** Must run inside a user gesture handler, so the retried `play()` calls are allowed. */
  unlock() {
    const retries = [...this._retries];
    this._retries.clear();
    this.blocked = false;
    this.emit("change", false);
    for (const retry of retries) retry();
  }
}

/** The page-wide gate shared by all media objects. */
export const soundGate = new SoundGate();

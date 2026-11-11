// @ts-check

/** One personal MP3 master per browser and signed-in user (visitors have their own key). */
export class AudioMasterVolume {
  constructor() {
    /** @type {number | null | undefined} */
    this.userId = undefined;
    this.volume = 1;
    /** @type {Set<(volume: number) => void>} */
    this.listeners = new Set();
    if (typeof window !== "undefined") {
      window.addEventListener("storage", (event) => {
        if (event.key !== this._key()) return;
        this._change(this._read());
      });
    }
  }

  /** @param {number | null} userId */
  setUser(userId) {
    if (this.userId === userId) return;
    this.userId = userId;
    this._change(this._read());
  }

  /**
   * @param {number} volume
   * @param {boolean} [final]  false while the slider moves: heard at once, saved on release
   */
  set(volume, final = true) {
    const next = Number.isFinite(volume) ? Math.min(1, Math.max(0, volume)) : 1;
    this._change(next);
    if (!final) return;
    try {
      localStorage.setItem(this._key(), String(next));
    } catch {
      // Playback still works when browser storage is unavailable.
    }
  }

  /** @param {(volume: number) => void} listener */
  subscribe(listener) {
    this.listeners.add(listener);
    listener(this.volume);
    return () => this.listeners.delete(listener);
  }

  _key() {
    return `table.audioMasterVolume.${this.userId ?? "visitor"}`;
  }

  _read() {
    try {
      const raw = localStorage.getItem(this._key());
      if (raw === null) return 1;
      const value = Number(raw);
      return Number.isFinite(value) && value >= 0 && value <= 1 ? value : 1;
    } catch {
      return 1;
    }
  }

  /** @param {number} volume */
  _change(volume) {
    if (volume === this.volume) return;
    this.volume = volume;
    for (const listener of this.listeners) listener(volume);
  }
}

export const audioMasterVolume = new AudioMasterVolume();

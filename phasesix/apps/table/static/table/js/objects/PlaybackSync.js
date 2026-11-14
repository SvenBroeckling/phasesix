// @ts-check
import { serverClock } from "../ServerClock.js";
import { soundGate } from "../SoundGate.js";

/**
 * Shared playback state in `data.playback`. `updated_at` is the server's ms epoch of the GM's last
 * change; while playing, the current position is `position + elapsed`, measured on the server's
 * clock (`serverClock`), so a client clock that is off does not shift playback.
 * @typedef {Object} Playback
 * @property {boolean} playing
 * @property {boolean} loop
 * @property {number} volume  0..1
 * @property {number} position  seconds
 * @property {number} updated_at
 */

/** Allowed drift in seconds before a playing element is re-seeked. */
const MAX_DRIFT = 1;

/**
 * @param {unknown} raw
 * @returns {Playback}
 */
export function readPlayback(raw) {
  const value = /** @type {Record<string, any>} */ (raw && typeof raw === "object" ? raw : {});
  const number = (/** @type {unknown} */ v, /** @type {number} */ fallback) =>
    Number.isFinite(Number(v)) ? Number(v) : fallback;
  return {
    playing: value.playing === true,
    loop: value.loop === true,
    volume: Math.min(1, Math.max(0, number(value.volume, 0.8))),
    position: Math.max(0, number(value.position, 0)),
    updated_at: number(value.updated_at, 0),
  };
}

/**
 * Keeps one media element in line with the shared playback state, plus this client's own
 * volume and mute. For MP3s, localVolume is the user's master and effective
 * volume is shared playback.volume times that master; videos keep their own local value.
 */
export class PlaybackSync {
  /**
   * @param {HTMLMediaElement} media
   * @param {() => void} onTick  called when the displayed position or state changes
   */
  constructor(media, onTick) {
    this.media = media;
    this.onTick = onTick;
    /** @type {Playback} */
    this.playback = readPlayback(null);
    /** Local preferences, never shared. */
    this.localVolume = 1;
    this.muted = false;
    this._waitingForGesture = false;

    media.addEventListener("loadedmetadata", () => this.sync());
    media.addEventListener("timeupdate", () => {
      if (this.playback.playing && !media.seeking) this._correctDrift();
      onTick();
    });
    for (const type of ["play", "pause", "ended", "durationchange"]) {
      media.addEventListener(type, () => onTick());
    }
  }

  /** @param {Playback} playback */
  apply(playback) {
    this.playback = playback;
    this.sync();
  }

  get duration() {
    const duration = this.media.duration;
    return Number.isFinite(duration) ? duration : 0;
  }

  /** Position the shared state expects right now, in seconds. */
  expectedPosition() {
    const { playing, loop, position, updated_at: updatedAt } = this.playback;
    let expected = position;
    if (playing && updatedAt) expected += Math.max(0, serverClock.now() - updatedAt) / 1000;
    const duration = this.duration;
    if (duration) expected = loop ? expected % duration : Math.min(expected, duration);
    return expected;
  }

  /** Whether the shared state says "playing" and the media has not run past its end. */
  get shouldPlay() {
    if (!this.playback.playing) return false;
    const duration = this.duration;
    return this.playback.loop || !duration || this.expectedPosition() < duration - 0.05;
  }

  /** Bring the element in line with the shared state. */
  sync() {
    const media = this.media;
    media.loop = this.playback.loop;
    media.volume = Math.min(1, this.playback.volume * this.localVolume);
    media.muted = this.muted;
    // A stopped track holds its metadata only (`MediaObject`). One that plays is loaded whole,
    // so it does not stall. Seeking ahead (a late joiner, a jump) still needs a server that
    // answers Range requests: nginx does, Django's dev server does not, and there the
    // element stays at 0.
    if (this.shouldPlay && media.preload !== "auto") media.preload = "auto";
    if (media.readyState < HTMLMediaElement.HAVE_METADATA) {
      // Nothing to play or seek yet (`loadedmetadata` comes back here), but the controls show
      // the state already: whether it plays, and whether this user may press play.
      this.onTick();
      return;
    }
    const expected = this.expectedPosition();
    if (this.shouldPlay) {
      if (this._drift(expected) > MAX_DRIFT) media.currentTime = expected;
      if (media.paused) this._play();
    } else {
      if (!media.paused) media.pause();
      if (Math.abs(media.currentTime - expected) > 0.25) media.currentTime = expected;
    }
    this.onTick();
  }

  /**
   * The user pressed play here, before the metadata arrived: start the element at once, in
   * the press's own gesture. Some devices load nothing, not even the metadata, until `play()`
   * is called (iOS in Low Data or Low Power Mode), and there the track would stay silent on
   * the device that started it. A refused start goes to the sound gate like any other. Once
   * the metadata is there, `sync()` puts the element where the shared state says, or pauses
   * it again if the change did not go through.
   */
  prime() {
    const media = this.media;
    if (media.readyState >= HTMLMediaElement.HAVE_METADATA || !media.paused) return;
    media.preload = "auto";
    this._play();
  }

  /** @param {number} volume */
  setLocalVolume(volume) {
    this.localVolume = Math.min(1, Math.max(0, volume));
    this.sync();
  }

  /** @param {boolean} muted */
  setMuted(muted) {
    this.muted = muted;
    this.sync();
  }

  stop() {
    this.media.pause();
  }

  _play() {
    this.media.play().catch((error) => {
      if (error && error.name === "NotAllowedError") {
        if (this._waitingForGesture) return;
        this._waitingForGesture = true;
        soundGate.report(() => {
          this._waitingForGesture = false;
          this.sync();
        });
      } else if (!(error && error.name === "AbortError")) {
        console.warn("[table] playback failed", error);
      }
    });
  }

  _correctDrift() {
    if (!this.shouldPlay) {
      this.sync();
      return;
    }
    const expected = this.expectedPosition();
    if (this._drift(expected) > MAX_DRIFT) this.media.currentTime = expected;
  }

  /**
   * Distance between the element's position and the expected one; wraps around when looping.
   * @param {number} expected
   */
  _drift(expected) {
    const diff = Math.abs(this.media.currentTime - expected);
    const duration = this.duration;
    return this.playback.loop && duration ? Math.min(diff, duration - diff) : diff;
  }
}

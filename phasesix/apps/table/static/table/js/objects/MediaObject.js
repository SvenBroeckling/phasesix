// @ts-check
import { serverClock } from "../ServerClock.js";
import { MediaControls } from "./MediaControls.js";
import { PlaybackSync, readPlayback } from "./PlaybackSync.js";
import { TableObject } from "./TableObject.js";

/** @typedef {import("./PlaybackSync.js").Playback} Playback */

/**
 * Base of audio and video objects: a media element kept in sync with `data.playback`, and a
 * control bar. Only the GM (`viewer.mayManage`) changes the shared playback; volume (for everyone
 * else) and mute are local.
 */
export class MediaObject extends TableObject {
  /**
   * The media element of this kind; called once.
   * @returns {HTMLMediaElement}
   * @abstract
   */
  createMedia() {
    throw new Error("createMedia() not implemented");
  }

  /**
   * Arrange the media element and the controls inside `this.content`; called once.
   * @param {HTMLMediaElement} _media
   * @param {HTMLElement} _controls
   */
  layout(_media, _controls) {}

  renderContent() {
    // Built lazily: the base constructor renders before subclass constructors run.
    if (!this.sync) this._build();
    const media = /** @type {HTMLMediaElement} */ (this.media);
    const url = this.data.url;
    if (url && media.getAttribute("src") !== url) media.src = url;
    if (!url) media.removeAttribute("src");
    /** @type {PlaybackSync} */ (this.sync).apply(readPlayback(this.data.data.playback));
  }

  _build() {
    const media = this.createMedia();
    // A stopped track costs its metadata only (length, and for a video its size). The rest
    // loads once it plays (`PlaybackSync.sync` switches to "auto" then), also for someone who
    // joins while it is running and seeks to where the others are.
    media.preload = "metadata";
    this.media = media;
    this.controls = new MediaControls({
      onPlayPause: () => this._togglePlay(),
      onStop: () => this._share({ playing: false, position: 0 }),
      onLoop: () => this._share({ loop: !this._playback.loop }),
      onSeek: (position) => this._share({ position }),
      onVolume: (volume, final) => this._changeVolume(volume, final),
      onMute: () => {
        const sync = /** @type {PlaybackSync} */ (this.sync);
        sync.setMuted(!sync.muted);
      },
    });
    this.sync = new PlaybackSync(media, () => this._updateControls());
    this.layout(media, this.controls.element);
  }

  get _playback() {
    return /** @type {PlaybackSync} */ (this.sync).playback;
  }

  _togglePlay() {
    const sync = /** @type {PlaybackSync} */ (this.sync);
    if (this._playback.playing && sync.shouldPlay) {
      this._share({ playing: false });
      return;
    }
    if (!this.viewer.mayManage) return;
    // In the press itself: a device that loads nothing before `play()` starts loading now.
    sync.prime();
    const atEnd = !this._playback.loop && sync.duration && sync.expectedPosition() >= sync.duration - 0.05;
    this._share({ playing: true, position: atEnd ? 0 : sync.expectedPosition() });
  }

  /**
   * @param {number} volume
   * @param {boolean} final
   */
  _changeVolume(volume, final) {
    const sync = /** @type {PlaybackSync} */ (this.sync);
    if (!this.viewer.mayManage) {
      sync.setLocalVolume(volume);
      return;
    }
    if (final) this._share({ volume });
    else sync.media.volume = Math.min(1, volume * sync.localVolume);
  }

  /**
   * Send a new shared playback state (GM only). The position is re-based to now, so every
   * client can compute where playback is.
   * @param {Partial<Playback>} change
   */
  _share(change) {
    if (!this.viewer.mayManage) return;
    const sync = /** @type {PlaybackSync} */ (this.sync);
    /** @type {Playback} */
    const playback = {
      ...this._playback,
      position: Math.round(sync.expectedPosition() * 1000) / 1000,
      ...change,
      // The server stamps it again; this keeps the local preview on the same clock.
      updated_at: serverClock.now(),
    };
    this.emitEdit({ data: { playback } });
  }

  _updateControls() {
    const sync = this.sync;
    if (!sync || !this.controls) return;
    const playing = sync.shouldPlay;
    this.element.classList.toggle("is-playing", playing);
    this.controls.update({
      playing,
      loop: sync.playback.loop,
      position: sync.media.readyState ? sync.media.currentTime : sync.expectedPosition(),
      duration: sync.duration,
      volume: this.kind === "audio" ? sync.localVolume : this.viewer.mayManage ? sync.playback.volume : sync.localVolume,
      syncVolume: this.kind === "audio",
      muted: sync.muted,
      shared: this.viewer.mayManage,
    });
  }

  /** @param {boolean} [fade] */
  destroy(fade = false) {
    const media = this.media;
    if (media) {
      media.pause();
      media.removeAttribute("src");
      media.load();
    }
    super.destroy(fade);
  }
}

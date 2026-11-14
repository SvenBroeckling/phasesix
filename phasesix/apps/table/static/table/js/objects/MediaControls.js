// @ts-check
import { t } from "../i18n.js";
import { icon } from "./icons.js";

/**
 * @typedef {Object} MediaControlsState
 * @property {boolean} playing
 * @property {boolean} loop
 * @property {number} position  seconds
 * @property {number} duration  seconds, 0 while unknown
 * @property {number} volume  value of the volume slider, 0..1
 * @property {boolean} [syncVolume]  keep the MP3 master slider current even while focused
 * @property {boolean} muted
 * @property {boolean} shared  the user changes the shared playback (the GM only)
 */

/**
 * @typedef {Object} MediaControlsActions
 * @property {() => void} onPlayPause
 * @property {() => void} onStop
 * @property {() => void} onLoop
 * @property {(position: number) => void} onSeek
 * @property {(volume: number, final: boolean) => void} onVolume
 * @property {() => void} onMute
 */

/** Play / stop / loop / progress / volume / mute bar shared by audio and video objects. */
export class MediaControls {
  /** @param {MediaControlsActions} actions */
  constructor(actions) {
    this.element = document.createElement("div");
    this.element.className = "table-media-controls";

    this.playButton = iconButton("play", t("media.play"), actions.onPlayPause);
    this.stopButton = iconButton("stop", t("media.stop"), actions.onStop);
    this.loopButton = iconButton("loop", t("media.loop"), actions.onLoop);
    this.muteButton = iconButton("volume", t("media.mute"), actions.onMute);

    this.progress = range(t("media.seek"), 1000);
    this.progress.classList.add("table-media-controls__progress");
    this._seeking = false;
    this.progress.addEventListener("input", () => {
      this._seeking = true;
    });
    this.progress.addEventListener("change", () => {
      this._seeking = false;
      if (this._duration) actions.onSeek((Number(this.progress.value) / 1000) * this._duration);
    });
    this._duration = 0;

    this.time = document.createElement("span");
    this.time.className = "table-media-controls__time";

    this.volume = range(t("media.volume"), 100);
    this.volume.classList.add("table-media-controls__volume");
    this.volume.addEventListener("input", () => actions.onVolume(Number(this.volume.value) / 100, false));
    this.volume.addEventListener("change", () => actions.onVolume(Number(this.volume.value) / 100, true));

    const row = document.createElement("div");
    row.className = "table-media-controls__row";
    row.append(this.playButton, this.stopButton, this.loopButton, this.time, this.muteButton, this.volume);
    this.element.append(this.progress, row);
  }

  /** @param {MediaControlsState} state */
  update(state) {
    const { playing, loop, position, duration, volume, muted, shared } = state;
    this._duration = duration;
    setIcon(this.playButton, playing ? "pause" : "play", t(playing ? "media.pause" : "media.play"));
    this.loopButton.classList.toggle("is-active", loop);
    this.loopButton.setAttribute("aria-pressed", String(loop));
    for (const button of [this.playButton, this.stopButton, this.loopButton]) button.disabled = !shared;
    this.progress.disabled = !shared || !duration;
    if (!this._seeking) this.progress.value = String(duration ? Math.round((position / duration) * 1000) : 0);
    this.progress.style.setProperty("--progress", `${duration ? (position / duration) * 100 : 0}%`);
    this.time.textContent = duration ? `${formatTime(position)} / ${formatTime(duration)}` : formatTime(position);
    if (state.syncVolume || document.activeElement !== this.volume) this.volume.value = String(Math.round(volume * 100));
    setIcon(this.muteButton, muted ? "mute" : "volume", t(muted ? "media.unmute" : "media.mute"));
    this.muteButton.classList.toggle("is-active", muted);
  }
}

/**
 * @param {import("./icons.js").IconName} name
 * @param {string} label
 * @param {() => void} onClick
 */
function iconButton(name, label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "table-media-controls__button";
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    onClick();
  });
  setIcon(button, name, label);
  return button;
}

/**
 * @param {HTMLButtonElement} button
 * @param {import("./icons.js").IconName} name
 * @param {string} label
 */
function setIcon(button, name, label) {
  if (button.dataset.icon !== name) {
    button.dataset.icon = name;
    button.replaceChildren(icon(name));
  }
  button.title = label;
  button.setAttribute("aria-label", label);
}

/**
 * @param {string} label
 * @param {number} max
 */
function range(label, max) {
  const input = document.createElement("input");
  input.type = "range";
  input.min = "0";
  input.max = String(max);
  input.step = "1";
  input.setAttribute("aria-label", label);
  input.title = label;
  return input;
}

/** @param {number} seconds */
function formatTime(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

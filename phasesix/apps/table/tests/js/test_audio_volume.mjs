import assert from "node:assert/strict";
import test from "node:test";

import { AudioMasterVolume, audioMasterVolume } from "../../static/table/js/objects/AudioMasterVolume.js";
import { AudioObject } from "../../static/table/js/objects/AudioObject.js";
import { MediaObject } from "../../static/table/js/objects/MediaObject.js";
import { PlaybackSync, readPlayback } from "../../static/table/js/objects/PlaybackSync.js";

function media() {
  return {
    readyState: 0,
    paused: true,
    seeking: false,
    duration: NaN,
    currentTime: 0,
    volume: 1,
    muted: false,
    addEventListener() {},
    pause() {},
  };
}

test("MP3 master synchronizes tracks, persists per user, and leaves video independent", () => {
  const saved = new Map();
  const handlers = new Map();
  globalThis.localStorage = {
    getItem: (key) => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
  };
  globalThis.window = { addEventListener: (type, handler) => handlers.set(type, handler) };
  globalThis.HTMLMediaElement = { HAVE_METADATA: 1 };

  const master = new AudioMasterVolume();
  master.setUser(11);
  const first = new PlaybackSync(media(), () => {});
  const second = new PlaybackSync(media(), () => {});
  const video = new PlaybackSync(media(), () => {});
  first.apply(readPlayback({ volume: 0.8 }));
  second.apply(readPlayback({ volume: 0.4 }));
  video.apply(readPlayback({ volume: 0.6 }));
  master.subscribe((volume) => first.setLocalVolume(volume));
  master.subscribe((volume) => second.setLocalVolume(volume));

  // While the slider moves it is heard at once but saved only on release.
  master.set(0.3, false);
  assert.equal(first.media.volume, 0.24);
  assert.equal(saved.has("table.audioMasterVolume.11"), false);
  master.set(0.5);
  assert.equal(first.media.volume, 0.4);
  assert.equal(second.media.volume, 0.2);
  assert.equal(video.media.volume, 0.6);
  assert.equal(saved.get("table.audioMasterVolume.11"), "0.5");

  const later = new PlaybackSync(media(), () => {});
  later.apply(readPlayback({ volume: 0.2 }));
  master.subscribe((volume) => later.setLocalVolume(volume));
  assert.equal(later.media.volume, 0.1);

  master.setUser(12);
  assert.equal(first.media.volume, 0.8);
  assert.equal(second.media.volume, 0.4);
  assert.equal(later.media.volume, 0.2);
  master.set(0.25);
  assert.equal(saved.get("table.audioMasterVolume.12"), "0.25");

  const reloaded = new AudioMasterVolume();
  reloaded.setUser(11);
  assert.equal(reloaded.volume, 0.5);
  saved.set("table.audioMasterVolume.11", "0.75");
  reloaded.subscribe((volume) => first.setLocalVolume(volume));
  handlers.get("storage")({ key: "table.audioMasterVolume.11" });
  assert.equal(reloaded.volume, 0.75);
  assert.ok(Math.abs(first.media.volume - 0.6) < 1e-10);
  assert.equal(video.media.volume, 0.6);
});

test("MP3 slider stays personal while the GM's inspector mix shares only its final value", () => {
  const saved = new Map();
  globalThis.localStorage = {
    getItem: (key) => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
  };
  audioMasterVolume.setUser(21);
  const shared = [];
  const audio = {
    viewer: { mayManage: true },
    media: { volume: 0 },
    sync: { localVolume: 0.5 },
    _share: (change) => shared.push(change),
  };
  AudioObject.prototype._changeVolume.call(audio, 0.3, true);
  assert.equal(audioMasterVolume.volume, 0.3);
  assert.deepEqual(shared, []);

  AudioObject.prototype.setSharedVolume.call(audio, 0.6, false);
  assert.equal(audio.media.volume, 0.3);
  assert.deepEqual(shared, []);
  AudioObject.prototype.setSharedVolume.call(audio, 0.6, true);
  assert.deepEqual(shared, [{ volume: 0.6 }]);

  const video = {
    viewer: { mayManage: true },
    sync: { media: { volume: 0 }, localVolume: 0.8 },
    _share: (change) => shared.push(change),
  };
  MediaObject.prototype._changeVolume.call(video, 0.4, true);
  assert.deepEqual(shared[1], { volume: 0.4 });
  assert.equal(audioMasterVolume.volume, 0.3);
});

test("a track loads its metadata only, and plays from where the others are once it has it", () => {
  globalThis.HTMLMediaElement = { HAVE_METADATA: 1 };
  /** A media element that records what is asked of it. */
  const element = () => {
    const listeners = new Map();
    const calls = [];
    return {
      ...media(),
      calls,
      addEventListener: (type, handler) => listeners.set(type, handler),
      play() { calls.push("play"); this.paused = false; return Promise.resolve(); },
      pause() { calls.push("pause"); this.paused = true; },
      /** The metadata arrived. */
      load(duration) { this.readyState = 1; this.duration = duration; listeners.get("loadedmetadata")(); },
    };
  };

  // The object asks the browser for the metadata, not the whole file. (Its control bar builds
  // a few elements: stand-ins that take whatever is set on them.)
  const node = () => ({
    dataset: {}, style: { setProperty() {} }, classList: { add() {}, toggle() {} },
    append() {}, replaceChildren() {}, setAttribute() {}, addEventListener() {},
  });
  const hadDocument = "document" in globalThis;
  const previous = globalThis.document;
  globalThis.document = { createElement: node, createElementNS: node, activeElement: null };
  const object = { createMedia: element, layout() {}, _updateControls() {} };
  MediaObject.prototype._build.call(object);
  assert.equal(object.media.preload, "metadata");
  if (hadDocument) globalThis.document = previous;
  else delete globalThis.document;

  // Before the metadata is there the controls are told the state anyway (a game master's
  // play button is enabled from the start), and nothing is played or sought.
  let ticks = 0;
  const stopped = new PlaybackSync(element(), () => { ticks += 1; });
  stopped.apply(readPlayback({ playing: false, position: 0 }));
  assert.equal(ticks, 1);
  assert.deepEqual(stopped.media.calls, []);
  stopped.media.load(185);
  assert.deepEqual(stopped.media.calls, []);
  assert.equal(stopped.media.currentTime, 0);
  // Stopped, it stays at what the object asked for.
  stopped.media.preload = "metadata";
  stopped.apply(readPlayback({ playing: false, position: 0 }));
  assert.equal(stopped.media.preload, "metadata");

  // Someone joins while the track runs: it waits for the metadata, then seeks to where the
  // others are and plays.
  const startedAgo = 40;
  const joining = new PlaybackSync(element(), () => {});
  joining.apply(readPlayback({ playing: true, loop: false, position: 10, updated_at: Date.now() - startedAgo * 1000 }));
  assert.deepEqual(joining.media.calls, []);
  // A running track is loaded whole, so it plays through and seeks without Range requests.
  assert.equal(joining.media.preload, "auto");
  joining.media.load(185);
  assert.deepEqual(joining.media.calls, ["play"]);
  assert.ok(Math.abs(joining.media.currentTime - (10 + startedAgo)) < 1, String(joining.media.currentTime));

  // The game master seeks a stopped track: the position follows without playing.
  stopped.apply(readPlayback({ playing: false, position: 90 }));
  assert.equal(stopped.media.currentTime, 90);
  assert.deepEqual(stopped.media.calls, []);
});

test("the game master's press starts the element before its metadata is there", async () => {
  globalThis.HTMLMediaElement = { HAVE_METADATA: 1 };
  const element = (refuse = false) => {
    const listeners = new Map();
    const calls = [];
    return {
      ...media(),
      calls,
      addEventListener: (type, handler) => listeners.set(type, handler),
      play() {
        calls.push("play");
        if (refuse) return Promise.reject(Object.assign(new Error("blocked"), { name: "NotAllowedError" }));
        this.paused = false;
        return Promise.resolve();
      },
      pause() { calls.push("pause"); this.paused = true; },
      load(duration) { this.readyState = 1; this.duration = duration; listeners.get("loadedmetadata")(); },
    };
  };

  // The press: `MediaObject._togglePlay` primes the element, then shares the new state. Only
  // who manages the table gets that far.
  const pressed = { viewer: { mayManage: true }, sync: null, _playback: readPlayback({ playing: false, position: 30 }), shared: [], _share(change) { this.shared.push(change); } };
  pressed.sync = new PlaybackSync(element(), () => {});
  pressed.sync.apply(pressed._playback);
  MediaObject.prototype._togglePlay.call(pressed);
  assert.deepEqual(pressed.sync.media.calls, ["play"]);
  assert.equal(pressed.sync.media.preload, "auto");
  assert.deepEqual(pressed.shared, [{ playing: true, position: 30 }]);
  // The shared state comes back and the metadata arrives: it goes to the shared position and
  // is not started a second time.
  pressed.sync.apply(readPlayback({ playing: true, loop: false, position: 30, updated_at: Date.now() }));
  pressed.sync.media.load(185);
  assert.deepEqual(pressed.sync.media.calls, ["play"]);
  assert.ok(Math.abs(pressed.sync.media.currentTime - 30) < 1);

  const watching = { ...pressed, viewer: { mayManage: false }, sync: new PlaybackSync(element(), () => {}), shared: [] };
  MediaObject.prototype._togglePlay.call(watching);
  assert.deepEqual([watching.sync.media.calls, watching.shared], [[], []]);

  // With the metadata there the press leaves the start to the shared state, as before.
  const loaded = new PlaybackSync(element(), () => {});
  loaded.media.load(185);
  loaded.prime();
  assert.deepEqual(loaded.media.calls, []);

  // The change does not go through (the server refuses it): the element stops again once it
  // knows its length.
  const refused = new PlaybackSync(element(), () => {});
  refused.apply(readPlayback({ playing: false, position: 0 }));
  refused.prime();
  refused.media.load(185);
  assert.deepEqual(refused.media.calls, ["play", "pause"]);

  // A browser that blocks the start reports to the sound gate instead of throwing, and the
  // next gesture tries again.
  const { soundGate } = await import("../../static/table/js/SoundGate.js");
  const blocked = new PlaybackSync(element(true), () => {});
  blocked.apply(readPlayback({ playing: true, loop: true, position: 0, updated_at: Date.now() }));
  blocked.prime();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(soundGate.blocked, true);
  assert.deepEqual(blocked.media.calls, ["play"]);
  soundGate.unlock();
  assert.equal(soundGate.blocked, false);
});

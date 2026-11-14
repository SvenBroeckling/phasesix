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

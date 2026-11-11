// @ts-check
import { effectEnabled, EFFECTS_EVENT } from "./effectSettings.js";
import { MAGIC } from "./tableEffects/magic.js";
import { SEA } from "./tableEffects/sea.js";
import { WATER } from "./tableEffects/water.js";
import { WEATHER } from "./tableEffects/weather.js";
import { WONDERS } from "./tableEffects/wonders.js";

/** @typedef {import("./tableEffects/common.js").EffectDef} EffectDef */
/** @typedef {import("./tableEffects/common.js").EffectView} EffectView */
/** @typedef {import("./tableEffects/common.js").TableEffect} TableEffect */
/** @typedef {import("./types.js").TableEffectSetting} TableEffectSetting */

/**
 * Every animated effect by its key; `none` has none. The server accepts the same keys
 * (`EFFECT_KINDS` in `apps/table/table_settings.py`).
 * @type {Record<string, EffectDef>}
 */
export const TABLE_EFFECTS = { ...WEATHER, ...MAGIC, ...WATER, ...WONDERS, ...SEA };
export const EFFECT_KINDS = [
  "none",
  "rain",
  "thunderstorm",
  "snow",
  "fog",
  "glow",
  "embers",
  "leaves",
  "fireflies",
  "sandstorm",
  "starfield",
  "ocean",
  "ocean_storm",
  "aurora",
  "blossoms",
  "underwater",
  "seagulls",
  "bioluminescence",
  "shallows",
  "tradewinds",
  "arcane",
  "hologram",
];
/** The effect pickers group the effects by their `group`, in this order (i18n `effect.group.*`). */
export const EFFECT_GROUPS = ["weather", "nature", "water", "sky", "magic", "tech"];
export const EFFECT_LAYERS = /** @type {const} */ (["below", "above"]);
export const DEFAULT_EFFECT = /** @type {TableEffectSetting} */ ({ kind: "none", layer: "below", intensity: 0.6 });
/**
 * The canvas never renders finer than one pixel per CSS px: the particles are soft or thin
 * anyway, and on a high-DPI screen a canvas at device resolution costs four times the raster
 * and upload work (see apps/table/tools/effects_perf.mjs).
 */
const MAX_PIXEL_RATIO = 1;
/** From this device pixel ratio on, the canvas renders at HIGH_DPI_RESOLUTION of that. */
const HIGH_DPI = 1.75;
const HIGH_DPI_RESOLUTION = 0.75;
/**
 * Frames longer than this (a stalled tab) are treated as this long; for an effect with a frame
 * rate cap, at least two of its slots, since a capped draw may come two page frames apart.
 */
const MAX_DT = 0.05;
/**
 * An effect with a frame rate cap (`EffectDef.fps`) draws on the first animation frame at most
 * this many ms before its slot is due, so display rates that don't divide the cap still reach it.
 */
const FRAME_SLACK_MS = 5;

/**
 * The table's animated effect (`table.effect`, set in the GM's settings): one canvas in screen
 * space, either between the cloth and the objects or above everything on the table (below the
 * HUD). It never takes pointer input. The animation loop runs only while an effect is on and the
 * tab is visible; with reduced motion (the system's or the device's "reduce effects") or its
 * switch in the Performance tab it draws one still frame instead, without lightning.
 */
export class TableEffects {
  /**
   * @param {{viewport: HTMLElement, world: HTMLElement, camera: {x: number, y: number, scale?: number}}} options
   *   the canvas goes before `world` (below the objects) or after it (above)
   */
  constructor({ viewport, world, camera }) {
    this.viewport = viewport;
    this.world = world;
    this.camera = camera;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "table-effects";
    this.canvas.setAttribute("aria-hidden", "true");
    this.canvas.hidden = true;
    this.ctx = /** @type {CanvasRenderingContext2D} */ (this.canvas.getContext("2d"));
    /** @type {TableEffectSetting} */
    this.setting = { ...DEFAULT_EFFECT };
    /** @type {TableEffect | null} */
    this.effect = null;
    /** @type {EffectDef | null} */
    this.def = null;
    this.width = 0;
    this.height = 0;
    this.pixelRatio = 1;
    this._frame = 0;
    this._last = 0;
    this._start = 0;
    /** When an effect with a frame rate cap draws next (`performance.now()` ms). */
    this._due = 0;
    /**
     * Whether the effect stands still (reduced motion or its Performance switch, `effectEnabled`),
     * kept current by the listeners below: asking every frame cost a media query and a
     * localStorage read.
     */
    this.reduced = !effectEnabled("table-effect");
    /** Time spent drawing, for the performance test (`resetStats` / `stats`). */
    this.stats = { frames: 0, drawMs: 0, maxMs: 0, samples: /** @type {number[]} */ ([]) };
    this._tick = this._tick.bind(this);

    viewport.insertBefore(this.canvas, world);
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => this._resize()).observe(viewport);
    document.addEventListener("visibilitychange", () => this._schedule());
    const refresh = () => {
      this.reduced = !effectEnabled("table-effect");
      this._restart();
    };
    window.matchMedia?.("(prefers-reduced-motion: reduce)").addEventListener?.("change", refresh);
    window.addEventListener(EFFECTS_EVENT, refresh);
    window.addEventListener("storage", refresh);
  }

  /**
   * Show the table's effect setting (state or `table.updated`).
   * @param {Partial<TableEffectSetting> | null | undefined} setting
   */
  apply(setting) {
    const next = readEffect(setting);
    const changed = next.kind !== this.setting.kind || next.intensity !== this.setting.intensity;
    this.setting = next;
    const above = next.layer === "above";
    this.canvas.classList.toggle("is-above", above);
    const anchor = above ? this.world.nextSibling : this.world;
    if (this.canvas.nextSibling !== anchor) this.viewport.insertBefore(this.canvas, anchor);
    this._tint();
    if (changed || !this.effect !== (next.kind === "none")) this._restart();
  }

  resetStats() {
    this.stats = { frames: 0, drawMs: 0, maxMs: 0, samples: [] };
  }

  /** Build the effect for the current setting and size, then animate or draw it once. */
  _restart() {
    const def = this.setting.kind === "none" ? null : TABLE_EFFECTS[this.setting.kind] || null;
    this.def = def;
    this.effect = def ? def.create() : null;
    this.canvas.hidden = !def;
    this._tint();
    this._start = performance.now();
    this._last = 0;
    this._resize();
  }

  /** The effect's still colour veil, which may differ above and below the objects. */
  _tint() {
    this.canvas.style.backgroundColor = this.def?.tint ? this.def.tint(this.setting.intensity, this.setting.layer) : "";
  }

  _resize() {
    const rect = this.viewport.getBoundingClientRect();
    this.width = Math.max(1, Math.round(rect.width));
    this.height = Math.max(1, Math.round(rect.height));
    if (!this.effect || !this.def) {
      this._schedule();
      return;
    }
    // A high-DPI screen composites the canvas at four times the pixels: render it smaller there.
    const highDpi = (window.devicePixelRatio || 1) >= HIGH_DPI;
    this.pixelRatio = Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO) * (this.def.resolution ?? 1) * (highDpi ? HIGH_DPI_RESOLUTION : 1);
    // A new size clears the canvas: draw again on the next frame, even within a capped rate.
    this._due = 0;
    this.canvas.width = Math.max(1, Math.round(this.width * this.pixelRatio));
    this.canvas.height = Math.max(1, Math.round(this.height * this.pixelRatio));
    this.effect.resize(this._view());
    this._schedule();
  }

  /** @returns {EffectView} */
  _view() {
    return {
      width: this.width,
      height: this.height,
      intensity: this.setting.intensity,
      camX: this.camera.x,
      camY: this.camera.y,
      zoom: this.camera.scale ?? 1,
      layer: this.setting.layer,
    };
  }

  /** Run the loop while it is needed; draw a still frame when motion is reduced. */
  _schedule() {
    const animate = !!this.effect && !document.hidden && !this.reduced;
    if (!animate) {
      cancelAnimationFrame(this._frame);
      this._frame = 0;
      if (this.effect && this.reduced) this._draw((ctx, view) => this.effect?.still(ctx, view));
      return;
    }
    if (!this._frame) this._frame = requestAnimationFrame(this._tick);
  }

  /** @param {number} now */
  _tick(now) {
    this._frame = 0;
    if (!this.effect || document.hidden || this.reduced) {
      this._schedule();
      return;
    }
    const fps = this.def?.fps;
    if (fps) {
      // Slots on a fixed grid, so the average rate stays at the cap; after a stall it starts anew.
      if (now < this._due - FRAME_SLACK_MS) {
        this._frame = requestAnimationFrame(this._tick);
        return;
      }
      const interval = 1000 / fps;
      this._due = this._due + interval > now ? this._due + interval : now + interval;
    }
    const maxDt = fps ? Math.max(MAX_DT, 2 / fps) : MAX_DT;
    const dt = this._last ? Math.min(maxDt, (now - this._last) / 1000) : 1 / 60;
    this._last = now;
    const time = (now - this._start) / 1000;
    const effect = this.effect;
    const started = performance.now();
    this._draw((ctx, view) => effect.frame(ctx, time, dt, view));
    const spent = performance.now() - started;
    const stats = this.stats;
    stats.frames += 1;
    stats.drawMs += spent;
    stats.maxMs = Math.max(stats.maxMs, spent);
    if (stats.samples.length < 2000) stats.samples.push(spent);
    this._frame = requestAnimationFrame(this._tick);
  }

  /** @param {(ctx: CanvasRenderingContext2D, view: EffectView) => void} paint */
  _draw(paint) {
    const ctx = this.ctx;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.setTransform(this.pixelRatio, 0, 0, this.pixelRatio, 0, 0);
    paint(ctx, this._view());
  }
}

/**
 * Fill an effect picker: "none" first, then every effect under its group's heading.
 * @param {HTMLSelectElement} select
 * @param {(key: string) => string} translate
 */
export function appendEffectOptions(select, translate) {
  select.append(new Option(translate("effect.none"), "none"));
  for (const group of EFFECT_GROUPS) {
    const optgroup = document.createElement("optgroup");
    optgroup.label = translate(`effect.group.${group}`);
    for (const kind of EFFECT_KINDS) {
      const def = TABLE_EFFECTS[kind];
      if (def?.group === group) optgroup.append(new Option(translate(def.label), kind));
    }
    select.append(optgroup);
  }
}

/**
 * A complete, valid effect setting.
 * @param {Partial<TableEffectSetting> | null | undefined} setting
 * @returns {TableEffectSetting}
 */
export function readEffect(setting) {
  const value = setting && typeof setting === "object" ? setting : {};
  const kind = typeof value.kind === "string" && EFFECT_KINDS.includes(value.kind) ? value.kind : DEFAULT_EFFECT.kind;
  const layer = value.layer === "above" ? "above" : "below";
  const intensity =
    typeof value.intensity === "number" && Number.isFinite(value.intensity)
      ? Math.min(1, Math.max(0.1, value.intensity))
      : DEFAULT_EFFECT.intensity;
  return { kind, layer, intensity };
}

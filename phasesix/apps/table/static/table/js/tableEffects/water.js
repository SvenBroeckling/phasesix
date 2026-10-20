// @ts-check
/**
 * The open sea seen from above: a calm ocean and a stormy one.
 *
 * The surface is a few small tileable textures (swell bands and a caustic web) computed once and
 * filled over the view as patterns: each layer slides along its own direction, so their overlap
 * keeps changing like moving water. The patterns are anchored to the table (camera offset and
 * zoom), so panning moves over the sea. Glints, foam, wind streaks and rain are pre-rendered
 * sprites on top.
 */
import { between, particleCount, softSprite, streakSprite, wrap } from "./common.js";

/** @typedef {import("./common.js").TableEffect} TableEffect */
/** @typedef {import("./common.js").EffectView} EffectView */

/** Texture tiles are this many texels square; one tile covers TILE_WORLD table px at zoom 1. */
const TILE = 256;
/** The zoom the textures follow; beyond it they stop shrinking or growing with the table. */
const ZOOM_RANGE = [0.4, 2.5];
/** Margin around the view in which particles live, so they do not pop in at the edges. */
const PAD = 120;

/**
 * A seeded random generator, so a texture looks the same every time.
 * @param {number} seed
 */
function seeded(seed) {
  let state = (seed * 7919 + 17) % 2147483647;
  return () => {
    state = (state * 16807) % 2147483647;
    return state / 2147483647;
  };
}

/**
 * A water surface lit from one side: a height field of plane waves (whole wave counts per tile,
 * so it repeats seamlessly), shaded by its slope towards the light. Faces turned to the light are
 * light, the others dark.
 * @param {{count: number, reach: [number, number], spread: number, light: string, dark: string,
 *   alpha: number, seed: number}} options
 *   reach: shortest and longest wave count per tile; spread: how far (radians) wave directions
 *   stray from the tile's x axis
 */
function surfaceTexture({ count, reach, spread, light, dark, alpha, seed }) {
  const random = seeded(seed);
  /** @type {{kx: number, ky: number, amp: number, phase: number}[]} */
  const waves = [];
  while (waves.length < count) {
    const angle = (random() * 2 - 1) * spread;
    const length = reach[0] + random() * (reach[1] - reach[0]);
    const kx = Math.round(Math.cos(angle) * length);
    const ky = Math.round(Math.sin(angle) * length);
    // Longer waves are higher, but their slopes (amplitude times wave number) are alike.
    if (kx || ky) waves.push({ kx, ky, amp: 1 / Math.hypot(kx, ky), phase: random() * Math.PI * 2 });
  }
  // The light comes from the upper left of the tile. cos(kx·x + ky·y + phase) is split into
  // per-column and per-row tables, so the texel loop only multiplies and adds.
  const [lx, ly] = [-0.6, -0.8];
  const step = (Math.PI * 2) / TILE;
  const tables = waves.map((wave) => {
    const cosX = new Float32Array(TILE);
    const sinX = new Float32Array(TILE);
    const cosY = new Float32Array(TILE);
    const sinY = new Float32Array(TILE);
    const weight = wave.amp * (wave.kx * lx + wave.ky * ly);
    for (let i = 0; i < TILE; i++) {
      cosX[i] = Math.cos(wave.kx * i * step) * weight;
      sinX[i] = Math.sin(wave.kx * i * step) * weight;
      cosY[i] = Math.cos(wave.ky * i * step + wave.phase);
      sinY[i] = Math.sin(wave.ky * i * step + wave.phase);
    }
    return { cosX, sinX, cosY, sinY };
  });
  const slopes = new Float32Array(TILE * TILE);
  let peak = 0;
  for (let y = 0; y < TILE; y++) {
    for (let x = 0; x < TILE; x++) {
      let slope = 0;
      for (const table of tables) slope += table.cosX[x] * table.cosY[y] - table.sinX[x] * table.sinY[y];
      slopes[y * TILE + x] = slope;
      peak = Math.max(peak, Math.abs(slope));
    }
  }
  const top = light.split(",").map(Number);
  const low = dark.split(",").map(Number);
  const canvas = document.createElement("canvas");
  canvas.width = TILE;
  canvas.height = TILE;
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const image = ctx.createImageData(TILE, TILE);
  const data = image.data;
  for (let i = 0; i < slopes.length; i++) {
    const v = slopes[i] / peak;
    const color = v > 0 ? top : low;
    data[i * 4] = color[0];
    data[i * 4 + 1] = color[1];
    data[i * 4 + 2] = color[2];
    data[i * 4 + 3] = Math.round(255 * alpha * Math.min(1, Math.abs(v) * 1.5));
  }
  ctx.putImageData(image, 0, 0);
  return canvas;
}

/**
 * A sun glint: a small bright dot with a short cross of light.
 * @param {string} rgb
 */
function glintSprite(rgb) {
  const size = 24;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const half = size / 2;
  ctx.drawImage(softSprite(5, rgb, 0.35), half - 5, half - 5);
  for (const [dx, dy] of [[1, 0], [0, 1]]) {
    const gradient = ctx.createLinearGradient(half - dx * half, half - dy * half, half + dx * half, half + dy * half);
    gradient.addColorStop(0, `rgba(${rgb}, 0)`);
    gradient.addColorStop(0.5, `rgba(${rgb}, 0.8)`);
    gradient.addColorStop(1, `rgba(${rgb}, 0)`);
    ctx.fillStyle = gradient;
    if (dx) ctx.fillRect(0, half - 0.6, size, 1.2);
    else ctx.fillRect(half - 0.6, 0, 1.2, size);
  }
  return canvas;
}

/** Whitecap sprites are this many CSS px square at scale 1. */
const FOAM_SIZE = 150;

/**
 * A whitecap: a ragged band of foam along a breaking crest (across the wind) with a bright
 * front edge, and a softer trail of foam blown downwind.
 * @param {number} angle  wind direction in radians
 */
function foamSprite(angle) {
  const size = FOAM_SIZE;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  ctx.translate(size / 2, size / 2);
  // x runs downwind, y along the crest; the crest bows downwind at its middle.
  ctx.rotate(angle);
  const blob = softSprite(16, "225, 238, 242", 0.4);
  const bow = (/** @type {number} */ along) => -along * along * 0.01;
  // The trail: foam torn off the crest and blown downwind.
  for (let i = 0; i < 10; i++) {
    const along = between(-30, 30);
    ctx.globalAlpha = 0.14 * (1 - Math.abs(along) / 40);
    ctx.drawImage(blob, bow(along), along - 6, between(40, 64), 12);
  }
  // The breaking crest itself.
  for (let i = 0; i < 18; i++) {
    const along = between(-42, 42);
    const fade = 1 - Math.abs(along) / 50;
    ctx.globalAlpha = 0.55 * fade;
    const width = between(12, 22) * fade + 6;
    ctx.drawImage(blob, bow(along) - width / 2, along - 8, width, 16);
  }
  const speck = softSprite(3, "255, 255, 255", 0.55);
  for (let i = 0; i < 50; i++) {
    const along = between(-40, 40);
    const fade = 1 - Math.abs(along) / 48;
    const radius = between(1.5, 4) * fade;
    ctx.globalAlpha = between(0.5, 1) * fade;
    const x = bow(along) + Math.abs(between(-1, 1)) ** 2 * between(0, 20) - 4;
    ctx.drawImage(speck, x - radius, along - radius, radius * 2, radius * 2);
  }
  return canvas;
}

/**
 * One sliding pattern layer.
 * @typedef {Object} Layer
 * @property {HTMLCanvasElement} tile
 * @property {number} size  table px one tile covers at zoom 1
 * @property {number} angle  direction the waves travel in (across their bands), radians
 * @property {number} speed  table px per second along `angle`
 * @property {number} alpha
 */

/**
 * @param {{layers: Layer[], glints: {base: number, rgb: string, life: [number, number]},
 *   foam: {base: number, life: [number, number], speed: number, alpha: number}, wind: number,
 *   streaks?: {base: number, speed: [number, number]}, rain?: {base: number, gusts: number}}} options
 * @returns {TableEffect}
 */
function ocean({ layers, glints, foam, wind, streaks, rain }) {
  /** @type {(CanvasPattern | null)[]} */
  let patterns = [];
  /** @type {CanvasRenderingContext2D | null} */
  let patternsFor = null;
  const glint = glintSprite(glints.rgb);
  const foamPatch = foamSprite(wind);
  const windDx = Math.cos(wind);
  const windDy = Math.sin(wind);
  const streak = streaks ? streakSprite(90, 1, "220, 235, 240", Math.tan(wind), true) : null;
  const rainSlant = 0.2;
  const drop = rain ? streakSprite(22, 1.2, "190, 210, 225", rainSlant) : null;

  /** @type {{x: number, y: number, age: number, life: number}[]} */
  const sparkles = [];
  /** @type {{x: number, y: number, age: number, life: number, scale: number}[]} */
  const caps = [];
  /** @type {{x: number, y: number, speed: number, alpha: number}[]} */
  const lines = [];
  /** @type {{x: number, y: number, speed: number}[]} */
  const drops = [];
  /** How much of the rain falls now (gusts come and go). */
  let gust = 0;

  /** @param {EffectView} view */
  const span = (view) => [view.width + PAD * 2, view.height + PAD * 2];

  /**
   * A particle position anchored to the table, wrapped into the padded view.
   * @param {{x: number, y: number}} item
   * @param {EffectView} view
   */
  const place = (item, view) => {
    const [width, height] = span(view);
    return [wrap(item.x + view.camX, width) - PAD, wrap(item.y + view.camY, height) - PAD];
  };

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const drawSurface = (ctx, time, view) => {
    if (patternsFor !== ctx) {
      patterns = layers.map((layer) => ctx.createPattern(layer.tile, "repeat"));
      patternsFor = ctx;
    }
    const zoom = Math.min(ZOOM_RANGE[1], Math.max(ZOOM_RANGE[0], view.zoom ?? 1));
    // A translucent sea: the cloth shows through it below the objects, the map through the veil
    // above them; both thicken a little with the intensity.
    const strength = view.layer === "above" ? 0.08 + view.intensity * 0.3 : 0.25 + view.intensity * 0.35;
    for (let i = 0; i < layers.length; i++) {
      const layer = layers[i];
      const pattern = patterns[i];
      if (!pattern) continue;
      const scale = (layer.size / TILE) * zoom;
      // Slide across the bands, in texels; a whole tile later the pattern is the same again.
      const shift = wrap((time * layer.speed * TILE) / layer.size, TILE);
      pattern.setTransform(
        new DOMMatrix()
          .translateSelf(view.camX, view.camY)
          .scaleSelf(scale, scale)
          .rotateSelf((layer.angle * 180) / Math.PI)
          .translateSelf(shift, 0),
      );
      ctx.globalAlpha = layer.alpha * strength;
      ctx.fillStyle = pattern;
      ctx.fillRect(0, 0, view.width, view.height);
    }
    ctx.globalAlpha = 1;
  };

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {EffectView} view
   * @param {boolean} still
   */
  const drawParticles = (ctx, view, still) => {
    for (const cap of caps) {
      const t = still ? 0.3 : cap.age / cap.life;
      // Breaks quickly, then fades slowly.
      const alpha = t < 0.15 ? t / 0.15 : (1 - t) / 0.85;
      if (alpha <= 0) continue;
      const [x, y] = place(cap, view);
      const size = FOAM_SIZE * cap.scale * (0.75 + t * 0.4);
      ctx.globalAlpha = foam.alpha * alpha * (0.5 + view.intensity * 0.5);
      ctx.drawImage(foamPatch, x - size / 2, y - size / 2, size, size);
    }
    if (streak) {
      for (const line of lines) {
        const [x, y] = place(line, view);
        ctx.globalAlpha = line.alpha * (0.4 + view.intensity * 0.6);
        ctx.drawImage(streak, x, y);
      }
    }
    for (const sparkle of sparkles) {
      const t = still ? 0.5 : sparkle.age / sparkle.life;
      const alpha = Math.sin(Math.PI * Math.min(1, t));
      if (alpha <= 0.02) continue;
      const [x, y] = place(sparkle, view);
      const size = 12 + alpha * 18;
      ctx.globalAlpha = alpha * (0.55 + view.intensity * 0.45);
      ctx.drawImage(glint, x - size / 2, y - size / 2, size, size);
    }
    if (drop) {
      const shown = Math.round(drops.length * (still ? 0 : gust));
      ctx.globalAlpha = 0.6;
      for (let i = 0; i < shown; i++) ctx.drawImage(drop, drops[i].x, drops[i].y);
    }
    ctx.globalAlpha = 1;
  };

  /** @param {EffectView} view */
  const spawnSparkle = (view) => {
    const [width, height] = span(view);
    return { x: between(0, width), y: between(0, height), age: 0, life: between(glints.life[0], glints.life[1]) };
  };
  /** @param {EffectView} view */
  const spawnCap = (view) => {
    const [width, height] = span(view);
    return { x: between(0, width), y: between(0, height), age: 0, life: between(foam.life[0], foam.life[1]), scale: between(0.8, 1.7) };
  };

  /**
   * @template T
   * @param {T[]} items
   * @param {number} count
   * @param {() => T} make
   */
  const fill = (items, count, make) => {
    items.length = Math.min(items.length, count);
    while (items.length < count) items.push(make());
  };

  return {
    resize(view) {
      const [width, height] = span(view);
      fill(sparkles, particleCount(glints.base, view, 6), () => {
        const sparkle = spawnSparkle(view);
        sparkle.age = between(0, sparkle.life);
        return sparkle;
      });
      fill(caps, particleCount(foam.base, view, 3), () => {
        const cap = spawnCap(view);
        cap.age = between(0, cap.life);
        return cap;
      });
      if (streaks) {
        fill(lines, particleCount(streaks.base, view, 4), () => ({
          x: between(0, width),
          y: between(0, height),
          speed: between(streaks.speed[0], streaks.speed[1]),
          alpha: between(0.12, 0.3),
        }));
      }
      if (rain) {
        fill(drops, particleCount(rain.base, view, 10), () => ({
          x: between(0, view.width + view.height * rainSlant),
          y: between(-view.height, view.height),
          speed: between(900, 1300),
        }));
      }
    },
    frame(ctx, time, dt, view) {
      for (let i = 0; i < sparkles.length; i++) {
        sparkles[i].age += dt;
        if (sparkles[i].age >= sparkles[i].life) sparkles[i] = spawnSparkle(view);
      }
      for (let i = 0; i < caps.length; i++) {
        const cap = caps[i];
        cap.age += dt;
        cap.x += windDx * foam.speed * dt;
        cap.y += windDy * foam.speed * dt;
        if (cap.age >= cap.life) caps[i] = spawnCap(view);
      }
      for (const line of lines) {
        line.x += windDx * line.speed * dt;
        line.y += windDy * line.speed * dt;
      }
      if (rain) {
        // Showers now and then: a slow swell of the share of drops that fall.
        gust = Math.max(0, Math.sin(time * rain.gusts) * 1.4 - 0.4) * view.intensity;
        const width = view.width + view.height * rainSlant;
        for (const item of drops) {
          item.y += item.speed * dt;
          item.x -= item.speed * dt * rainSlant;
          if (item.y > view.height) {
            item.y = between(-60, -30);
            item.x = between(0, width);
          } else if (item.x < -30) {
            item.x += width;
          }
        }
      }
      drawSurface(ctx, time, view);
      drawParticles(ctx, view, false);
    },
    still(ctx, view) {
      drawSurface(ctx, 0, view);
      drawParticles(ctx, view, true);
    },
  };
}

/**
 * Build something the first time it is needed and keep it: the textures take a while to compute,
 * and an effect is created again for every change of its intensity.
 * @template T
 * @param {() => T} make
 * @returns {() => T}
 */
function once(make) {
  /** @type {T | undefined} */
  let value;
  return () => (value ??= make());
}

const CALM_WIND = 0.5;
const STORM_WIND = 0.25;

/** @type {() => Layer[]} */
const calmLayers = once(() => {
  const angle = CALM_WIND;
  return [
    {
      // The long swell, in groups: close directions drift in and out of step.
      tile: surfaceTexture({ count: 7, reach: [2, 4], spread: 0.5, light: "150, 196, 206", dark: "28, 62, 76", alpha: 0.5, seed: 1 }),
      size: 1400,
      angle,
      speed: 18,
      alpha: 0.8,
    },
    {
      // Wind ripples on the swell, in two layers drifting apart so they never settle.
      tile: surfaceTexture({ count: 22, reach: [6, 14], spread: 1.2, light: "178, 214, 220", dark: "34, 68, 80", alpha: 0.45, seed: 2 }),
      size: 520,
      angle: angle + 0.3,
      speed: 14,
      alpha: 0.6,
    },
    {
      tile: surfaceTexture({ count: 22, reach: [7, 16], spread: 1.4, light: "186, 220, 226", dark: "36, 70, 82", alpha: 0.4, seed: 3 }),
      size: 610,
      angle: angle - 0.9,
      speed: 10,
      alpha: 0.5,
    },
  ];
});

/** @type {() => Layer[]} */
const stormLayers = once(() => {
  const angle = STORM_WIND;
  return [
    {
      tile: surfaceTexture({ count: 9, reach: [2, 5], spread: 0.6, light: "150, 168, 176", dark: "14, 24, 30", alpha: 0.65, seed: 4 }),
      size: 1000,
      angle,
      speed: 75,
      alpha: 0.9,
    },
    {
      tile: surfaceTexture({ count: 22, reach: [6, 14], spread: 0.9, light: "170, 186, 192", dark: "18, 28, 34", alpha: 0.55, seed: 5 }),
      size: 420,
      angle: angle + 0.2,
      speed: 60,
      alpha: 0.65,
    },
    {
      tile: surfaceTexture({ count: 22, reach: [8, 18], spread: 1.4, light: "180, 194, 200", dark: "20, 30, 36", alpha: 0.45, seed: 6 }),
      size: 360,
      angle: angle - 0.8,
      speed: 40,
      alpha: 0.5,
    },
  ];
});

/** @returns {TableEffect} */
function calm() {
  return ocean({
    wind: CALM_WIND,
    layers: calmLayers(),
    glints: { base: 110, rgb: "255, 250, 228", life: [0.9, 2.2] },
    foam: { base: 6, life: [4, 7], speed: 8, alpha: 0.16 },
  });
}

/** @returns {TableEffect} */
function storm() {
  return ocean({
    wind: STORM_WIND,
    layers: stormLayers(),
    glints: { base: 20, rgb: "225, 235, 240", life: [0.3, 0.8] },
    foam: { base: 40, life: [1.6, 3.4], speed: 60, alpha: 0.6 },
    streaks: { base: 60, speed: [320, 520] },
    rain: { base: 300, gusts: 0.12 },
  });
}

/** @type {Record<string, import("./common.js").EffectDef>} */
export const WATER = {
  // The tint is a thin wash of sea colour: the cloth below the objects and the map under the veil
  // above them stay clearly visible. The storm is greyer and a little denser, never opaque.
  ocean: {
    label: "effect.ocean",
    group: "water",
    resolution: 0.5,
    tint: (intensity, layer) => `rgba(58, 118, 138, ${(layer === "above" ? 0.04 + intensity * 0.12 : 0.1 + intensity * 0.2).toFixed(3)})`,
    create: calm,
  },
  ocean_storm: {
    label: "effect.ocean_storm",
    group: "water",
    resolution: 0.5,
    tint: (intensity, layer) => `rgba(36, 54, 64, ${(layer === "above" ? 0.06 + intensity * 0.16 : 0.14 + intensity * 0.24).toFixed(3)})`,
    create: storm,
  },
};

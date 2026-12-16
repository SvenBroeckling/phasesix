// @ts-check
/**
 * The table effects: neon rain, searchlights, burning pages, smog and a data stream. Every shape
 * is a small sprite or tile drawn once and then stamped, glowing parts add up with the "lighter"
 * blend, and what lies on the ground (reflections, pools of light) is anchored to the table, so
 * panning moves over it. Nothing flashes: light swells and fades over seconds.
 */
import { effects } from "@taflor/api";

import { noise, paintNoise } from "./fog/textures.js";

const { between, driftingPatterns, once, particleCount, seeded, softSprite, sprite, stamp, streakSprite, wrap } = effects;

/** @typedef {import("@taflor/api").TableEffect} TableEffect */
/** @typedef {import("@taflor/api").EffectView} EffectView */

/** Margin around the view in which things live, so they do not pop in at the edges. */
const PAD = 180;

/**
 * A position anchored to the table, wrapped into the padded view.
 * @param {number} x
 * @param {number} y
 * @param {EffectView} view
 * @returns {[number, number]}
 */
function anchored(x, y, view) {
  return [wrap(x + view.camX, view.width + PAD * 2) - PAD, wrap(y + view.camY, view.height + PAD * 2) - PAD];
}

/**
 * Keep `list` at `count` items: drop what is too many, make what is missing.
 * @template T
 * @param {T[]} list
 * @param {number} count
 * @param {(index: number) => T} make
 */
function fill(list, count, make) {
  list.length = Math.min(list.length, count);
  while (list.length < count) list.push(make(list.length));
}

// ---- Neon rain -----------------------------------------------------------------------------

/** The signs' colours: magenta, cyan, violet, a little amber. */
const NEON_RGB = ["255, 46, 160", "40, 226, 255", "150, 84, 255", "255, 46, 160", "40, 226, 255", "255, 170, 60"];
const SMEAR = { width: 120, height: 300, slices: 10 };

/**
 * A neon sign's reflection on wet asphalt: a glowing bar smeared towards the viewer, broken into
 * ragged bands where the ground is uneven.
 * @param {string} rgb
 * @param {number} seed
 */
function smearSprite(rgb, seed) {
  return sprite(SMEAR.width, SMEAR.height, (ctx) => {
    const random = seeded(seed);
    const middle = SMEAR.width / 2;
    for (let y = 6; y < SMEAR.height - 6; y += 3) {
      const along = y / SMEAR.height;
      // Brightest a third of the way down, fading out towards both ends.
      const strength = Math.min(1, along / 0.22) * (1 - along) ** 1.1;
      if (random() < 0.06 + along * 0.22) continue;
      const half = (12 + random() * 16) * (0.7 + along * 0.9);
      const shift = (random() - 0.5) * 16 * along;
      const band = ctx.createLinearGradient(middle + shift - half, 0, middle + shift + half, 0);
      band.addColorStop(0, `rgba(${rgb}, 0)`);
      band.addColorStop(0.5, `rgba(${rgb}, ${(0.75 * strength).toFixed(3)})`);
      band.addColorStop(1, `rgba(${rgb}, 0)`);
      ctx.fillStyle = band;
      ctx.fillRect(middle + shift - half, y, half * 2, 2.6);
    }
    // The soft halo around it.
    const halo = ctx.createRadialGradient(middle, SMEAR.height * 0.36, 0, middle, SMEAR.height * 0.36, SMEAR.height * 0.36);
    halo.addColorStop(0, `rgba(${rgb}, 0.34)`);
    halo.addColorStop(1, `rgba(${rgb}, 0)`);
    ctx.globalCompositeOperation = "lighter";
    ctx.setTransform(0.5, 0, 0, 1, middle / 2, 0);
    ctx.fillStyle = halo;
    ctx.fillRect(-middle, 0, SMEAR.width * 2, SMEAR.height);
  });
}

/**
 * A ripple where a drop strikes: a thin ring with its light on one side.
 * @param {string} rgb
 */
function ringSprite(rgb) {
  return sprite(48, 48, (ctx) => {
    ctx.lineWidth = 2.4;
    const light = ctx.createLinearGradient(0, 0, 48, 48);
    light.addColorStop(0, `rgba(${rgb}, 1)`);
    light.addColorStop(1, `rgba(${rgb}, 0.25)`);
    ctx.strokeStyle = light;
    ctx.beginPath();
    ctx.arc(24, 24, 21, 0, Math.PI * 2);
    ctx.stroke();
  });
}

const neonSprites = once(() => ({
  smears: NEON_RGB.map((rgb, index) => smearSprite(rgb, 11 + index)),
  rings: ["190, 214, 255", "255, 120, 196", "120, 236, 255"].map(ringSprite),
  drops: ["176, 196, 236", "255, 132, 204", "132, 236, 255"].map((rgb) => streakSprite(30, 1.3, rgb, 0.1)),
}));

/**
 * Rain at night between neon signs: their reflections lie smeared on the wet ground and shimmer,
 * drops strike rings into them, and some of the falling drops catch a sign's colour.
 * @returns {TableEffect}
 */
function neonrain() {
  const { smears, rings, drops: streaks } = neonSprites();
  const slant = 0.1;
  /** @type {{x: number, y: number, tone: number, scale: number, phase: number}[]} */
  const signs = [];
  /** @type {{x: number, y: number, tone: number, age: number, life: number, reach: number}[]} */
  const ripples = [];
  /** @type {{x: number, y: number, speed: number, tone: number}[]} */
  const drops = [];

  /** Mostly plain drops, some tinted. */
  const tone = () => (Math.random() < 0.62 ? 0 : Math.random() < 0.5 ? 1 : 2);

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const strength = 0.45 + view.intensity * 0.55;
    ctx.globalCompositeOperation = "lighter";
    const slice = SMEAR.height / SMEAR.slices;
    for (const sign of signs) {
      const [x, y] = anchored(sign.x, sign.y, view);
      ctx.globalAlpha = strength * (0.62 + 0.2 * Math.sin(time * 0.7 + sign.phase));
      const width = SMEAR.width * sign.scale;
      const height = slice * sign.scale;
      for (let i = 0; i < SMEAR.slices; i++) {
        // The water moves: every slice sways a little, the further from the sign the more.
        const sway = Math.sin(time * 1.6 + i * 1.3 + sign.phase) * (1 + i * 0.5);
        ctx.drawImage(smears[sign.tone], 0, i * slice, SMEAR.width, slice, x - width / 2 + sway, y + i * height, width, height + 0.5);
      }
    }
    for (const ripple of ripples) {
      const t = ripple.age / ripple.life;
      const [x, y] = anchored(ripple.x, ripple.y, view);
      const radius = 2 + ripple.reach * Math.sqrt(t);
      ctx.globalAlpha = strength * 0.8 * (1 - t);
      stamp(ctx, rings[ripple.tone], x, y, radius);
    }
    ctx.globalCompositeOperation = "source-over";
    for (const drop of drops) {
      ctx.globalAlpha = strength * (drop.tone ? 0.62 : 0.42);
      ctx.drawImage(streaks[drop.tone], drop.x, drop.y);
    }
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      const width = view.width + PAD * 2;
      const height = view.height + PAD * 2;
      const count = particleCount(26, view, 6);
      signs.length = 0;
      fill(signs, count, (i) => ({
        // Spread over the width, so no corner stays without a sign.
        x: ((i + between(0.1, 0.9)) / count) * width,
        y: between(0, height),
        tone: i % NEON_RGB.length,
        scale: between(0.7, 1.35),
        phase: between(0, Math.PI * 2),
      }));
      fill(ripples, particleCount(110, view, 14), () => {
        const life = between(0.5, 0.9);
        return { x: between(0, width), y: between(0, height), tone: tone(), age: between(0, life), life, reach: between(5, 13) };
      });
      fill(drops, particleCount(420, view, 30), () => ({
        x: between(0, view.width + view.height * slant),
        y: between(-40, view.height),
        speed: between(820, 1250),
        tone: tone(),
      }));
    },
    frame(ctx, time, dt, view) {
      for (const ripple of ripples) {
        ripple.age += dt;
        if (ripple.age < ripple.life) continue;
        ripple.age = 0;
        ripple.x = between(0, view.width + PAD * 2);
        ripple.y = between(0, view.height + PAD * 2);
      }
      for (const drop of drops) {
        drop.y += drop.speed * dt;
        drop.x -= drop.speed * dt * slant;
        if (drop.y > view.height) {
          drop.y = between(-70, -34);
          drop.x = between(0, view.width + view.height * slant);
        }
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

// ---- Searchlights --------------------------------------------------------------------------

const BEAM = { length: 512, width: 160 };

const beamSprites = once(() => ({
  // The beam through the haze, from the lamp (left, narrow) to the ground (right, wide).
  beam: sprite(BEAM.length, BEAM.width, (ctx) => {
    const along = ctx.createLinearGradient(0, 0, BEAM.length, 0);
    along.addColorStop(0, "rgba(206, 222, 255, 0.5)");
    along.addColorStop(0.45, "rgba(206, 222, 255, 0.26)");
    along.addColorStop(0.72, "rgba(206, 222, 255, 0.14)");
    // Gone before its end, which lies in the middle of the pool.
    along.addColorStop(0.97, "rgba(206, 222, 255, 0)");
    ctx.fillStyle = along;
    const middle = BEAM.width / 2;
    // Nested cones: soft at the edge, brighter along the axis.
    ctx.globalAlpha = 0.2;
    for (let i = 0; i < 9; i++) {
      const half = middle * (1 - i / 10);
      ctx.beginPath();
      ctx.moveTo(0, middle - half * 0.08);
      ctx.lineTo(BEAM.length, middle - half);
      ctx.lineTo(BEAM.length, middle + half);
      ctx.lineTo(0, middle + half * 0.08);
      ctx.closePath();
      ctx.fill();
    }
  }),
  // The pool of light on the ground: even inside, a slightly brighter rim, a soft edge.
  pool: sprite(256, 256, (ctx) => {
    const light = ctx.createRadialGradient(128, 128, 0, 128, 128, 128);
    light.addColorStop(0, "rgba(236, 242, 255, 0.5)");
    light.addColorStop(0.62, "rgba(226, 236, 255, 0.42)");
    light.addColorStop(0.74, "rgba(236, 244, 255, 0.5)");
    light.addColorStop(0.82, "rgba(206, 222, 255, 0.2)");
    light.addColorStop(1, "rgba(190, 210, 255, 0)");
    ctx.fillStyle = light;
    ctx.fillRect(0, 0, 256, 256);
  }),
}));

/**
 * Searchlights from above on a dark quarter: a few pools of light wander over the ground, stop
 * now and then as if they had seen something, and move on. Their beams come in from outside.
 * @returns {TableEffect}
 */
function searchlights() {
  const { beam, pool } = beamSprites();
  /**
   * `x`, `y` and the reaches are shares of the view, so a lamp keeps its beat at every size.
   * @type {{lampX: number, lampY: number, x: number, y: number, reachX: number, reachY: number,
   *   rateX: number, rateY: number, phase: number, radius: number}[]}
   */
  const lamps = [];
  const random = seeded(5);

  /**
   * A slow swing with rests at its turns.
   * @param {number} angle
   */
  const swing = (angle) => Math.sin(angle + Math.sin(angle * 2) * 0.42);

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const base = ctx.getTransform();
    const strength = 0.5 + view.intensity * 0.5;
    ctx.globalCompositeOperation = "lighter";
    for (const lamp of lamps) {
      const x = (lamp.x + swing(time * lamp.rateX + lamp.phase) * lamp.reachX) * view.width;
      const y = (lamp.y + swing(time * lamp.rateY + lamp.phase * 1.7) * lamp.reachY) * view.height;
      const fromX = lamp.lampX * view.width;
      const fromY = lamp.lampY * view.height;
      const length = Math.hypot(x - fromX, y - fromY);
      ctx.setTransform(base);
      ctx.translate(fromX, fromY);
      ctx.rotate(Math.atan2(y - fromY, x - fromX));
      ctx.globalAlpha = strength;
      ctx.drawImage(beam, 0, -lamp.radius, length, lamp.radius * 2);
      // The pool is longer along the beam the flatter the light falls.
      ctx.translate(length, 0);
      const stretch = 1 + Math.min(0.5, length / 3200);
      ctx.drawImage(pool, -lamp.radius * 1.2 * stretch, -lamp.radius * 1.2, lamp.radius * 2.4 * stretch, lamp.radius * 2.4);
    }
    ctx.setTransform(base);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
  };

  return {
    resize(view) {
      const count = Math.round(2 + view.intensity * 2 + (view.width > 900 ? 1 : 0));
      const size = Math.min(view.width, view.height);
      lamps.length = 0;
      fill(lamps, count, (i) => {
        // The lamps stand outside, by turns beyond the top and the bottom.
        const top = i % 2 === 0;
        const x = (i + 0.5) / count;
        return {
          lampX: x + (random() - 0.5) * 0.5,
          lampY: top ? -0.35 : 1.35,
          x,
          y: top ? 0.42 : 0.6,
          reachX: 0.24 + random() * 0.16,
          reachY: 0.22 + random() * 0.14,
          rateX: 0.11 + random() * 0.07,
          rateY: 0.08 + random() * 0.06,
          phase: random() * Math.PI * 2,
          radius: size * (0.1 + random() * 0.05),
        };
      });
    },
    frame(ctx, time, _dt, view) {
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

// ---- Burning pages -------------------------------------------------------------------------

const PAGE_SIZE = 96;
const PAGE_SHAPES = 6;

/**
 * A torn scrap of a printed page: its outline, the page with its lines and charred edge, and the
 * glow of the edge as a sprite of its own.
 * @param {number} seed
 */
function pageSprites(seed) {
  const random = seeded(seed);
  const middle = PAGE_SIZE / 2;
  /** @type {[number, number][]} */
  const outline = [];
  const points = 40;
  // Half the sheet's height over its width, and how far one torn corner is missing.
  const wide = 0.7 + random() * 0.22;
  const torn = random() * Math.PI * 2;
  const turn = random() * 0.6 - 0.3;
  for (let i = 0; i < points; i++) {
    const angle = (i / points) * Math.PI * 2;
    // A rectangle gnawed by the fire, one corner of it torn off.
    const square = 1 / Math.max(Math.abs(Math.cos(angle)), Math.abs(Math.sin(angle)) / wide);
    const bite = 0.4 * Math.max(0, Math.cos(angle - torn)) ** 6;
    const radius = 32 * Math.min(1.32, square) * (0.9 - bite + (random() - 0.5) * 0.17);
    const x = Math.cos(angle) * radius;
    const y = Math.sin(angle) * radius;
    outline.push([middle + x * Math.cos(turn) - y * Math.sin(turn), middle + x * Math.sin(turn) + y * Math.cos(turn)]);
  }
  /** @param {CanvasRenderingContext2D} ctx */
  const trace = (ctx) => {
    ctx.beginPath();
    outline.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
  };
  const page = sprite(PAGE_SIZE, PAGE_SIZE, (ctx) => {
    ctx.lineJoin = "round";
    trace(ctx);
    ctx.fillStyle = "#e4d3ab";
    ctx.fill();
    ctx.save();
    trace(ctx);
    ctx.clip();
    // Lines of print, too small to read.
    ctx.translate(middle, middle);
    ctx.rotate(turn);
    ctx.fillStyle = "rgba(52, 40, 30, 0.72)";
    for (let y = -30; y < 30; y += 5) {
      for (let x = -32; x < 30; ) {
        const word = 3 + random() * 9;
        ctx.fillRect(x, y, word, 1.7);
        x += word + 2.4;
      }
    }
    ctx.restore();
    // Scorched brown, then black towards the edge.
    ctx.save();
    trace(ctx);
    ctx.clip();
    for (const [width, colour] of /** @type {[number, string][]} */ ([[18, "rgba(140, 84, 32, 0.35)"], [10, "rgba(62, 32, 14, 0.55)"], [5, "rgba(16, 10, 8, 0.95)"]])) {
      ctx.strokeStyle = colour;
      ctx.lineWidth = width;
      trace(ctx);
      ctx.stroke();
    }
    ctx.restore();
  });
  const glow = sprite(PAGE_SIZE, PAGE_SIZE, (ctx) => {
    ctx.lineJoin = "round";
    ctx.shadowColor = "rgba(255, 110, 20, 1)";
    ctx.shadowBlur = 9;
    ctx.strokeStyle = "rgba(255, 106, 22, 0.9)";
    ctx.lineWidth = 2.6;
    // Not all of the edge burns.
    ctx.setLineDash([26, 8, 14, 12]);
    trace(ctx);
    ctx.stroke();
    ctx.shadowBlur = 0;
    ctx.strokeStyle = "rgba(255, 222, 140, 0.95)";
    ctx.lineWidth = 1;
    trace(ctx);
    ctx.stroke();
  });
  return { page, glow };
}

const burningSprites = once(() => ({
  pages: Array.from({ length: PAGE_SHAPES }, (_, i) => pageSprites(31 + i)),
  spark: softSprite(8, "255, 150, 54", 0.35),
  flake: sprite(14, 14, (ctx) => {
    ctx.fillStyle = "rgba(58, 54, 54, 0.95)";
    ctx.beginPath();
    for (const [x, y] of [[2, 6], [6, 2], [11, 4], [12, 9], [7, 12], [4, 10]]) ctx.lineTo(x, y);
    ctx.fill();
    ctx.fillStyle = "rgba(150, 146, 144, 0.6)";
    ctx.fillRect(5, 5, 4, 1.6);
  }),
}));

/**
 * Scraps of burning print in the updraught: they tumble across the table with glowing edges,
 * shrink as they burn and go out, among ash and a few sparks.
 * @returns {TableEffect}
 */
function burningpages() {
  const { pages, spark, flake } = burningSprites();
  /**
   * @typedef {{x: number, y: number, vx: number, vy: number, age: number, life: number, size: number,
   *   shape: number, turn: number, spin: number, flip: number, phase: number}} Scrap
   */
  /** @type {Scrap[]} */
  const scraps = [];
  /** @type {{x: number, y: number, speed: number, size: number, phase: number}[]} */
  const ash = [];
  /** @type {{x: number, y: number, speed: number, size: number, phase: number}[]} */
  const sparks = [];

  /** @param {EffectView} view @returns {Scrap} */
  const createScrap = (view) => {
    const life = between(9, 16);
    return {
      x: between(-60, view.width),
      y: between(0, view.height + 80),
      vx: between(14, 46),
      vy: between(-44, -16),
      age: 0,
      life,
      size: between(44, 84),
      shape: Math.floor(Math.random() * PAGE_SHAPES),
      turn: between(0, Math.PI * 2),
      spin: between(-0.5, 0.5),
      flip: between(0.35, 0.8),
      phase: between(0, Math.PI * 2),
    };
  };

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const base = ctx.getTransform();
    const strength = 0.6 + view.intensity * 0.4;
    for (const item of ash) {
      ctx.setTransform(base);
      ctx.translate(item.x + Math.sin(time * 0.7 + item.phase) * 16, item.y);
      ctx.rotate(time * 0.5 + item.phase);
      ctx.globalAlpha = strength * 0.7;
      ctx.drawImage(flake, -item.size / 2, -item.size / 2, item.size, item.size * 0.8);
    }
    for (const scrap of scraps) {
      const t = scrap.age / scrap.life;
      const fade = Math.min(1, t / 0.08, (1 - t) / 0.18);
      if (fade <= 0) continue;
      const size = scrap.size * (1 - t * 0.45) * 1.6;
      ctx.setTransform(base);
      ctx.translate(scrap.x + Math.sin(time * 0.9 + scrap.phase) * 14, scrap.y);
      ctx.rotate(scrap.turn);
      // Tumbling: seen from above a turning page gets narrow, never quite edge-on.
      const tilt = Math.cos(time * scrap.flip * 2 + scrap.phase);
      ctx.scale(1, 0.32 + 0.68 * Math.abs(tilt));
      ctx.globalAlpha = strength * fade;
      ctx.drawImage(pages[scrap.shape].page, -size / 2, -size / 2, size, size);
      ctx.globalCompositeOperation = "lighter";
      ctx.globalAlpha = strength * fade * (0.72 + 0.28 * Math.sin(time * 2.1 + scrap.phase * 3));
      ctx.drawImage(pages[scrap.shape].glow, -size / 2, -size / 2, size, size);
      ctx.globalCompositeOperation = "source-over";
    }
    ctx.setTransform(base);
    ctx.globalCompositeOperation = "lighter";
    for (const item of sparks) {
      ctx.globalAlpha = strength * (0.45 + 0.4 * Math.sin(time * 2.4 + item.phase));
      stamp(ctx, spark, item.x + Math.sin(time * 1.4 + item.phase) * 12, item.y, item.size);
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      fill(scraps, particleCount(40, view, 7), () => {
        const scrap = createScrap(view);
        // Already under way, at every stage of burning.
        scrap.age = between(0.1, 0.75) * scrap.life;
        return scrap;
      });
      fill(ash, particleCount(170, view, 16), () => ({ x: between(0, view.width), y: between(0, view.height), speed: between(8, 26), size: between(4, 11), phase: between(0, Math.PI * 2) }));
      fill(sparks, particleCount(110, view, 12), () => ({ x: between(0, view.width), y: between(0, view.height), speed: between(34, 90), size: between(2, 4.5), phase: between(0, Math.PI * 2) }));
    },
    frame(ctx, time, dt, view) {
      for (const scrap of scraps) {
        scrap.age += dt;
        scrap.x += scrap.vx * dt;
        scrap.y += scrap.vy * dt;
        scrap.turn += scrap.spin * dt;
        if (scrap.age >= scrap.life || scrap.y < -80 || scrap.x > view.width + 80) Object.assign(scrap, createScrap(view));
      }
      for (const item of ash) {
        item.y = wrap(item.y + item.speed * dt + 12, view.height + 24) - 12;
        item.x = wrap(item.x + item.speed * 0.6 * dt, view.width);
      }
      for (const item of sparks) {
        item.y = wrap(item.y - item.speed * dt + 10, view.height + 20) - 10;
        item.x = wrap(item.x + item.speed * 0.45 * dt, view.width);
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

// ---- Smog ----------------------------------------------------------------------------------

/**
 * A bank of smog as a seamless tile: opaque yellow-brown lumps with clear air between them.
 * @param {number} seed
 * @param {[number, number, number]} dark
 * @param {[number, number, number]} light
 */
const smogTile = (seed, dark, light) =>
  sprite(256, 256, (ctx) =>
    paintNoise(ctx, 256, noise(256, { seed, period: 2, octaves: 5, persistence: 0.55 }), (v) => {
      const t = Math.min(1, Math.max(0, (v - 0.34) / 0.46));
      const body = t * t * (3 - 2 * t);
      const mix = (/** @type {number} */ i) => Math.round(dark[i] + (light[i] - dark[i]) * body);
      return [mix(0), mix(1), mix(2), Math.round(body * 235)];
    }),
  );

const smogTiles = once(() => [smogTile(301, [84, 74, 30], [178, 160, 74]), smogTile(302, [98, 78, 28], [206, 186, 96])]);

/**
 * Yellow smog that has settled over the street: two banks slide over each other, a fine dirty
 * drizzle falls through them and soot floats in it.
 * @returns {TableEffect}
 */
function smog() {
  const [low, high] = smogTiles();
  const drift = driftingPatterns(
    [
      { tile: low, size: 1500, angle: 0.25, speed: 13, alpha: 0.72 },
      { tile: high, size: 940, angle: -0.5, speed: 21, alpha: 0.44 },
    ],
    0.18,
  );
  const drizzle = streakSprite(11, 1, "226, 214, 150", 0.05);
  const soot = softSprite(3, "40, 36, 22", 0.5);
  /** @type {{x: number, y: number, speed: number}[]} */
  const drops = [];
  /** @type {{x: number, y: number, phase: number, size: number}[]} */
  const specks = [];

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const strength = 0.4 + view.intensity * 0.6;
    drift(ctx, time, view, strength);
    ctx.globalAlpha = 0.5 * strength;
    for (const drop of drops) ctx.drawImage(drizzle, drop.x, drop.y);
    ctx.globalAlpha = 0.6 * strength;
    for (const speck of specks) {
      const [x, y] = anchored(speck.x + time * 9, speck.y + Math.sin(time * 0.5 + speck.phase) * 18, view);
      stamp(ctx, soot, x, y, speck.size);
    }
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      fill(drops, particleCount(240, view, 15), () => ({ x: between(0, view.width), y: between(0, view.height), speed: between(240, 380) }));
      fill(specks, particleCount(70, view, 8), () => ({ x: between(0, view.width + PAD * 2), y: between(0, view.height + PAD * 2), phase: between(0, Math.PI * 2), size: between(1.4, 3) }));
    },
    frame(ctx, time, dt, view) {
      for (const drop of drops) {
        drop.y += drop.speed * dt;
        drop.x = wrap(drop.x - drop.speed * 0.05 * dt, view.width);
        if (drop.y > view.height) {
          drop.y = between(-24, -12);
          drop.x = between(0, view.width);
        }
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

// ---- Data stream ---------------------------------------------------------------------------

/** One glyph's cell in the atlas and on the table, in px. */
const GLYPH = { width: 14, height: 20, count: 28 };
/** The stream's colours and their bright heads. */
const STREAM_RGB = [["64, 240, 150", "214, 255, 232"], ["70, 214, 255", "220, 248, 255"], ["172, 120, 255", "238, 226, 255"]];
/** How many glyphs a column leaves glowing behind its head. */
const TAIL = 15;

/**
 * The glyphs of an invented machine script: ticks, corners and dots on a grid of 3 × 5 points,
 * one row of them in `rgb`.
 * @param {string} rgb
 */
function glyphAtlas(rgb) {
  return sprite(GLYPH.width * GLYPH.count, GLYPH.height, (ctx) => {
    const random = seeded(77);
    ctx.strokeStyle = `rgb(${rgb})`;
    ctx.fillStyle = `rgb(${rgb})`;
    ctx.lineWidth = 1.7;
    ctx.lineCap = "square";
    for (let glyph = 0; glyph < GLYPH.count; glyph++) {
      const px = (/** @type {number} */ column) => glyph * GLYPH.width + 3 + column * 4;
      const py = (/** @type {number} */ row) => 3.5 + row * 3.25;
      const strokes = 2 + Math.floor(random() * 3);
      for (let i = 0; i < strokes; i++) {
        const column = Math.floor(random() * 3);
        const row = Math.floor(random() * 5);
        ctx.beginPath();
        ctx.moveTo(px(column), py(row));
        // Level or upright, one or two points long, with a hook now and then.
        if (random() < 0.5) {
          const to = column ? 0 : 2;
          ctx.lineTo(px(to), py(row));
          if (random() < 0.4) ctx.lineTo(px(to), py(row < 3 ? row + 1 : row - 1));
        } else {
          ctx.lineTo(px(column), py(row < 2 ? row + 3 : row - 2));
        }
        ctx.stroke();
      }
      if (random() < 0.5) ctx.fillRect(px(Math.floor(random() * 3)) - 1, py(Math.floor(random() * 5)) - 1, 2.2, 2.2);
    }
  });
}

const streamAtlases = once(() => STREAM_RGB.map(([body, head]) => ({ body: glyphAtlas(body), head: glyphAtlas(head) })));

/**
 * Columns of glyphs run down the table: a bright head writes one glyph after the other, and each
 * stays where it is and fades. So a glyph lights up once per pass and nothing flickers.
 * @returns {TableEffect}
 */
function datastream() {
  const atlases = streamAtlases();
  /** @type {{x: number, head: number, speed: number, tone: number, seed: number, scale: number, rows: number}[]} */
  const columns = [];

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {EffectView} view
   */
  const draw = (ctx, view) => {
    const strength = 0.45 + view.intensity * 0.55;
    ctx.globalCompositeOperation = "lighter";
    for (const column of columns) {
      const { body, head } = atlases[column.tone];
      const width = GLYPH.width * column.scale;
      const height = GLYPH.height * column.scale;
      const row = Math.floor(column.head);
      const between01 = column.head - row;
      for (let back = 0; back <= TAIL; back++) {
        const at = row - back;
        if (at < 0 || at >= column.rows) continue;
        // The newest glyph comes up as the one before it settles.
        const level = back === 0 ? between01 : Math.max(0, 1 - (back - 1 + between01) / TAIL) ** 1.5;
        if (level < 0.03) continue;
        // A glyph belongs to its place in the column, so it stays the same while it fades.
        const glyph = Math.abs(Math.imul(at + 1, 73856093) ^ Math.imul(column.seed, 19349663)) % GLYPH.count;
        ctx.globalAlpha = strength * level * (column.scale < 0.9 ? 0.55 : 0.9);
        ctx.drawImage(back < 2 ? head : body, glyph * GLYPH.width, 0, GLYPH.width, GLYPH.height, column.x, at * height, width, height);
      }
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      const count = particleCount(90, view, 14);
      const lanes = Math.max(1, Math.floor(view.width / GLYPH.width));
      columns.length = 0;
      fill(columns, count, (i) => {
        const scale = [0.8, 1, 1.25][i % 3];
        const rows = Math.ceil(view.height / (GLYPH.height * scale));
        return {
          x: Math.floor(((i + between(0.1, 0.9)) / count) * lanes) * GLYPH.width,
          head: between(0, rows + TAIL),
          speed: between(5, 12),
          tone: i % 7 === 0 ? 2 : i % 3 === 0 ? 1 : 0,
          seed: 1 + Math.floor(Math.random() * 9973),
          scale,
          rows,
        };
      });
    },
    frame(ctx, _time, dt, view) {
      for (const column of columns) {
        column.head += column.speed * dt;
        if (column.head - TAIL > column.rows) {
          column.head = between(-14, 0);
          column.seed = 1 + Math.floor(Math.random() * 9973);
        }
      }
      draw(ctx, view);
    },
    still(ctx, view) {
      draw(ctx, view);
    },
  };
}

/**
 * The effects by name; `main.js` adds the label and the Performance switch.
 * @type {Record<string, Omit<import("@taflor/api").EffectDef, "label" | "perfKey">>}
 */
export const EFFECTS = {
  neonrain: {
    group: "effect-weather",
    tint: (intensity, layer) => `rgba(8, 6, 26, ${((layer === "above" ? 0.08 : 0.16) + intensity * 0.14).toFixed(3)})`,
    create: neonrain,
  },
  searchlights: {
    group: "effect-sky",
    resolution: 0.5,
    fps: 30,
    tint: (intensity, layer) => `rgba(3, 6, 16, ${((layer === "above" ? 0.14 : 0.24) + intensity * 0.26).toFixed(3)})`,
    create: searchlights,
  },
  burningpages: {
    group: "effect-magic",
    tint: (intensity) => `rgba(48, 16, 4, ${(0.06 + intensity * 0.12).toFixed(3)})`,
    create: burningpages,
  },
  smog: {
    group: "effect-weather",
    resolution: 0.6,
    fps: 30,
    tint: (intensity) => `rgba(118, 102, 32, ${(0.08 + intensity * 0.12).toFixed(3)})`,
    create: smog,
  },
  datastream: {
    group: "effect-tech",
    fps: 24,
    tint: (intensity, layer) => `rgba(0, 12, 12, ${((layer === "above" ? 0.08 : 0.18) + intensity * 0.16).toFixed(3)})`,
    create: datastream,
  },
};

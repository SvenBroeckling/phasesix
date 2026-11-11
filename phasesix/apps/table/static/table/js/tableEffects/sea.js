// @ts-check
/**
 * Life at sea: gulls over the water, glowing plankton in a dark sea, sunlit shallows and the
 * trade winds. Like the other effects, every shape is a small sprite or tile drawn once and then
 * stamped or filled as a pattern; glowing parts add up with the "lighter" blend. Sea-level parts
 * (shadows, the shallows' light, the plankton) are anchored to the table, so panning moves over
 * them.
 */
import { between, particleCount, softSprite, stamp, wrap } from "./common.js";

/** @typedef {import("./common.js").TableEffect} TableEffect */
/** @typedef {import("./common.js").EffectView} EffectView */

/** Margin around the view in which things live, so they do not pop in at the edges. */
const PAD = 160;

/**
 * A small canvas painted once.
 * @param {number} width
 * @param {number} height
 * @param {(ctx: CanvasRenderingContext2D) => void} paint
 */
function sprite(width, height, paint) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  paint(/** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d")));
  return canvas;
}

/**
 * Build something the first time it is needed and keep it: an effect is created again for every
 * change of its intensity.
 * @template T
 * @param {() => T} make
 * @returns {() => T}
 */
function once(make) {
  /** @type {T | undefined} */
  let value;
  return () => (value ??= make());
}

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
 * A position anchored to the table, wrapped into the padded view.
 * @param {number} x
 * @param {number} y
 * @param {EffectView} view
 * @returns {[number, number]}
 */
function anchored(x, y, view) {
  return [wrap(x + view.camX, view.width + PAD * 2) - PAD, wrap(y + view.camY, view.height + PAD * 2) - PAD];
}

// ---- Seagulls ------------------------------------------------------------------------------

/** Wing positions of a flap, drawn once each; 0 is the glide (wings spread). */
const FLAP_FRAMES = 10;
/** A gull sprite is this many px square; the gull's wingspan is a little less. */
const GULL_SIZE = 104;

/**
 * A gull seen from above, flying towards +x, with its wings at `beat` (0 spread, 0.5 raised
 * highest, so seen from above shortest): a white body, pale grey wings with black tips and a
 * white trailing edge, a yellow bill. `shadow` draws its dark, soft silhouette instead.
 * @param {number} beat  0..1
 * @param {boolean} shadow
 */
function gullSprite(beat, shadow) {
  return sprite(GULL_SIZE, GULL_SIZE, (ctx) => {
    ctx.translate(GULL_SIZE / 2, GULL_SIZE / 2);
    // Drawn at 1.45 times its 72 px design size.
    ctx.scale(1.45, 1.45);
    if (shadow) ctx.filter = "blur(2px)";
    // Raised wings look shorter from above and swing forward a little.
    const lift = Math.sin(beat * Math.PI);
    const span = 31 * (1 - lift * 0.42);
    const sweep = lift * 3;
    const body = shadow ? "rgba(12, 22, 30, 0.9)" : "#f4f2ec";
    for (const side of [-1, 1]) {
      const y = (/** @type {number} */ v) => v * side;
      // The wing: an M-shape, the elbow forward, the hand swept back.
      const wing = new Path2D();
      wing.moveTo(5, y(2.5));
      wing.quadraticCurveTo(9 + sweep, y(span * 0.3), 7 + sweep, y(span * 0.5));
      wing.quadraticCurveTo(3 + sweep, y(span * 0.78), -7 + sweep * 0.5, y(span));
      wing.quadraticCurveTo(-8, y(span * 0.8), -6, y(span * 0.56));
      wing.quadraticCurveTo(-10, y(span * 0.3), -7, y(2.5));
      wing.closePath();
      if (shadow) {
        ctx.fillStyle = body;
        ctx.fill(wing);
        continue;
      }
      const shade = ctx.createLinearGradient(0, 0, 0, y(span));
      shade.addColorStop(0, "#c9d0d6");
      shade.addColorStop(0.62, "#a9b3bc");
      shade.addColorStop(0.78, "#2b2d31");
      shade.addColorStop(1, "#141518");
      ctx.fillStyle = shade;
      ctx.fill(wing);
      // The white trailing edge and two white mirrors on the black tip.
      ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
      ctx.lineWidth = 1.1;
      ctx.beginPath();
      ctx.moveTo(-7, y(3));
      ctx.quadraticCurveTo(-10, y(span * 0.3), -6, y(span * 0.56));
      ctx.stroke();
      ctx.fillStyle = "rgba(255, 255, 255, 0.9)";
      ctx.beginPath();
      ctx.arc(-3.5 + sweep * 0.5, y(span * 0.9), 1, 0, Math.PI * 2);
      ctx.fill();
    }
    // The body, the head and the tail.
    ctx.fillStyle = body;
    ctx.beginPath();
    ctx.ellipse(0, 0, 11, 3.6, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.ellipse(10, 0, 3.4, 2.9, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(-9, -3);
    ctx.lineTo(-16, -4.2);
    ctx.lineTo(-16, 4.2);
    ctx.lineTo(-9, 3);
    ctx.closePath();
    ctx.fill();
    if (shadow) return;
    ctx.fillStyle = "#e9b43a";
    ctx.beginPath();
    ctx.moveTo(13, -0.9);
    ctx.lineTo(17, 0);
    ctx.lineTo(13, 0.9);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "rgba(160, 168, 176, 0.45)";
    ctx.beginPath();
    ctx.ellipse(-2, 0, 7, 1.4, 0, 0, Math.PI * 2);
    ctx.fill();
  });
}

const gullSprites = once(() => ({
  bird: Array.from({ length: FLAP_FRAMES }, (_, i) => gullSprite(i / FLAP_FRAMES, false)),
  shadow: Array.from({ length: FLAP_FRAMES }, (_, i) => gullSprite(i / FLAP_FRAMES, true)),
}));

/**
 * @typedef {Object} Gull
 * @property {number} dx  place in its flock, along and across the heading
 * @property {number} dy
 * @property {number} scale
 * @property {number} phase  of its wingbeat and of its glides
 * @property {number} rate  wingbeats per second
 *
 * @typedef {Object} Flock
 * @property {number} x  sea-level position (the gulls' shadow), in the padded view
 * @property {number} y
 * @property {number} heading  radians
 * @property {number} speed  px per second
 * @property {number} turn  how far its course swings
 * @property {number} phase
 * @property {number} circle  > 0: a gull that soars in circles of this radius
 * @property {Gull[]} gulls
 */

/** Where the light comes from: shadows fall to the lower right, further for higher gulls. */
const SHADOW_OFFSET = [46, 72];

/**
 * Gulls drifting over the sea in loose flocks, flapping and gliding in turns, now and then one
 * circling on the wind; their soft shadows pass over the water (and the map) below them.
 * @returns {TableEffect}
 */
function seagulls() {
  const { bird, shadow } = gullSprites();
  /** @type {Flock[]} */
  const flocks = [];

  /** @param {EffectView} view @param {boolean} circling */
  const createFlock = (view, circling) => {
    const width = view.width + PAD * 2;
    const height = view.height + PAD * 2;
    const size = circling ? 1 : Math.round(between(2, 6.4));
    /** @type {Gull[]} */
    const gulls = [];
    for (let i = 0; i < size; i++) {
      // A loose V: each further gull a little behind and to one side.
      const rank = Math.ceil(i / 2);
      const side = i % 2 ? 1 : -1;
      gulls.push({
        dx: -rank * between(44, 62),
        dy: side * rank * between(36, 52) + between(-8, 8),
        scale: between(0.85, 1.1),
        phase: between(0, 1),
        rate: between(2.4, 3.2),
      });
    }
    return {
      x: between(0, width),
      y: between(0, height),
      heading: between(-0.5, 0.35) + (Math.random() < 0.3 ? Math.PI : 0),
      speed: circling ? between(40, 55) : between(48, 78),
      turn: between(0.15, 0.4),
      phase: between(0, Math.PI * 2),
      circle: circling ? between(70, 130) : 0,
      gulls,
    };
  };

  /**
   * The flock's heading now: it swings slowly from side to side, a circler goes round.
   * @param {Flock} flock
   * @param {number} time
   */
  const headingAt = (flock, time) =>
    flock.circle ? flock.heading + (time * flock.speed) / flock.circle : flock.heading + Math.sin(time * 0.13 + flock.phase) * flock.turn;

  /**
   * Which sprite of the flap a gull shows: it beats its wings for a while, then glides.
   * @param {Gull} gull
   * @param {number} time
   * @param {boolean} still
   */
  const frameOf = (gull, time, still) => {
    if (still) return 0;
    // The first frame's time may be a hair below zero: wrap, never index below the sprites.
    if (wrap(time * 0.22 + gull.phase, 1) > 0.45) return 0;
    return Math.min(FLAP_FRAMES - 1, Math.floor(wrap(time * gull.rate + gull.phase, 1) * FLAP_FRAMES));
  };

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   * @param {boolean} still
   */
  const draw = (ctx, time, view, still) => {
    const base = ctx.getTransform();
    const above = view.layer === "above";
    const shadowAlpha = (above ? 0.16 : 0.26) * (0.6 + view.intensity * 0.4);
    // Shadows first, all of them, then the gulls above every shadow.
    for (const pass of [0, 1]) {
      for (const flock of flocks) {
        const heading = headingAt(flock, time);
        const cos = Math.cos(heading);
        const sin = Math.sin(heading);
        // The shadow lies at a fixed offset, so it stays with its gull while the table pans.
        const [fx, fy] = anchored(flock.x, flock.y, view);
        const [cx, cy] = pass ? [fx, fy] : [fx + SHADOW_OFFSET[0], fy + SHADOW_OFFSET[1]];
        // A circler's centre stays; the gull rides round it.
        const ox = flock.circle ? Math.cos(heading - Math.PI / 2) * flock.circle : 0;
        const oy = flock.circle ? Math.sin(heading - Math.PI / 2) * flock.circle : 0;
        for (const gull of flock.gulls) {
          const x = cx + ox + gull.dx * cos - gull.dy * sin;
          const y = cy + oy + gull.dx * sin + gull.dy * cos;
          const frame = frameOf(gull, time, still);
          const size = GULL_SIZE * gull.scale * (pass ? 1 : 0.92);
          ctx.setTransform(base);
          ctx.translate(x, y);
          // A circler banks into its turn: its wings tilt, so it looks a little narrower.
          ctx.rotate(heading);
          if (flock.circle) ctx.scale(1, 0.88);
          ctx.globalAlpha = pass ? 1 : shadowAlpha;
          ctx.drawImage(pass ? bird[frame] : shadow[frame], -size / 2, -size / 2, size, size);
        }
      }
    }
    ctx.setTransform(base);
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      const count = particleCount(7, view, 2);
      const circlers = Math.max(1, Math.round(count / 3));
      flocks.length = 0;
      for (let i = 0; i < count; i++) flocks.push(createFlock(view, i < circlers));
    },
    frame(ctx, time, dt, view) {
      const width = view.width + PAD * 2;
      const height = view.height + PAD * 2;
      for (const flock of flocks) {
        if (!flock.circle) {
          const heading = headingAt(flock, time);
          flock.x = wrap(flock.x + Math.cos(heading) * flock.speed * dt, width);
          flock.y = wrap(flock.y + Math.sin(heading) * flock.speed * dt, height);
        } else {
          // A circler drifts downwind slowly.
          flock.x = wrap(flock.x + 6 * dt, width);
        }
      }
      draw(ctx, time, view, false);
    },
    still(ctx, view) {
      draw(ctx, 0, view, true);
    },
  };
}

// ---- Bioluminescence -----------------------------------------------------------------------

/** Plankton colours: mostly sea green, some blue. */
const PLANKTON_RGB = ["110, 255, 214", "96, 196, 255"];
/** Waves roll in this far apart (px) and this fast (px per second). */
const CREST_GAP = 560;
const CREST_SPEED = 46;
/** The direction the waves roll in. */
const CREST_ANGLE = 0.42;
/** A crest is drawn in pieces this long (px). */
const CREST_STEP = 40;

/**
 * A repeatable pseudo-random number in [0, 1) for an integer: the same sparkle every frame.
 * @param {number} n
 */
function noise(n) {
  const x = Math.sin(n * 12.9898) * 43758.5453;
  return x - Math.floor(x);
}

/**
 * Glowing plankton in a dark sea: countless faint green-blue sparks drifting on the currents,
 * lighting up along the waves that roll through and in rings where a fish darts away.
 * @returns {TableEffect}
 */
function bioluminescence() {
  const dots = PLANKTON_RGB.map((rgb) => softSprite(10, rgb, 0.18));
  // A piece of a swell: a broad, soft glow across it, brightest a little behind the crest and
  // fading at both ends, so pieces overlapping by half join into an even band. Stamping these
  // costs far less than stroking a wide line. No bright core: the crest shows as sparkles.
  const piece = sprite(64, 96, (ctx) => {
    const across = ctx.createLinearGradient(0, 0, 0, 96);
    across.addColorStop(0, "rgba(70, 200, 190, 0)");
    across.addColorStop(0.45, "rgba(80, 220, 200, 0.45)");
    across.addColorStop(0.62, "rgba(96, 236, 214, 0.6)");
    across.addColorStop(0.7, "rgba(80, 220, 200, 0.25)");
    across.addColorStop(1, "rgba(70, 200, 190, 0)");
    ctx.fillStyle = across;
    ctx.fillRect(0, 0, 64, 96);
    ctx.globalCompositeOperation = "destination-in";
    const along = ctx.createLinearGradient(0, 0, 64, 0);
    along.addColorStop(0, "rgba(0, 0, 0, 0)");
    along.addColorStop(0.5, "rgba(0, 0, 0, 1)");
    along.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = along;
    ctx.fillRect(0, 0, 64, 96);
  });
  const dirX = Math.cos(CREST_ANGLE);
  const dirY = Math.sin(CREST_ANGLE);
  /** @type {{x: number, y: number, r: number, tone: number, phase: number, rate: number}[]} */
  const plankton = [];
  /** @type {{x: number, y: number, age: number, life: number, reach: number}[]} */
  const ripples = [];

  /** @param {EffectView} view */
  const createRipple = (view) => ({
    x: between(0, view.width + PAD * 2),
    y: between(0, view.height + PAD * 2),
    age: 0,
    life: between(2.6, 4),
    reach: between(90, 170),
  });

  /**
   * How far a crest wavers forwards at a point along it.
   * @param {number} s  px along the crest from the view's centre line
   * @param {number} crest  the crest's number
   * @param {number} time
   */
  const sway = (s, crest, time) => Math.sin(s * 0.009 + crest * 1.7 + time * 0.3) * 34 + Math.sin(s * 0.023 + crest) * 12;

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const strength = 0.55 + view.intensity * 0.45;
    const base = ctx.getTransform();
    ctx.globalCompositeOperation = "lighter";
    // The crests: soft, wavering lines of light across the view, anchored to the sea.
    const diagonal = Math.hypot(view.width, view.height);
    const offset = view.camX * dirX + view.camY * dirY;
    const centre = (view.width / 2) * dirX + (view.height / 2) * dirY;
    const crossX = -dirY;
    const crossY = dirX;
    const reach = Math.ceil(diagonal / CREST_GAP) + 1;
    const half = diagonal / 2 + 40;
    /** @type {number[]} */
    const sparks = [];
    for (let k = -reach; k <= reach; k++) {
      const along = wrap(time * CREST_SPEED + offset - centre, CREST_GAP) + k * CREST_GAP;
      if (Math.abs(along) > diagonal / 2 + 60) continue;
      // A crest's sea-fixed number, so its wavering stays its own as it rolls on.
      const crest = Math.round((time * CREST_SPEED + offset - centre - along) / CREST_GAP);
      let px = 0;
      let py = 0;
      for (let s = -half; s <= half; s += CREST_STEP) {
        const forward = sway(s, crest, time);
        const x = view.width / 2 + dirX * (along + forward) + crossX * s;
        const y = view.height / 2 + dirY * (along + forward) + crossY * s;
        if (s > -half) {
          // A piece centred between this point and the last, twice their distance long.
          ctx.setTransform(base);
          ctx.translate((x + px) / 2, (y + py) / 2);
          ctx.rotate(Math.atan2(y - py, x - px));
          ctx.globalAlpha = 0.2 * strength;
          ctx.drawImage(piece, -CREST_STEP, -60, CREST_STEP * 2, 96);
          // Sparkles where the wave breaks: a few per piece, each sea-fixed to its crest, strewn
          // just behind the crest and twinkling.
          for (let n = 0; n < 3; n++) {
            const seed = crest * 7919 + Math.round(s / CREST_STEP) * 31 + n * 7;
            const behind = noise(seed) ** 2 * 70;
            const sideways = (noise(seed + 1) - 0.5) * CREST_STEP;
            sparks.push(
              x - dirX * behind + crossX * sideways,
              y - dirY * behind + crossY * sideways,
              (0.45 + 0.55 * Math.sin(time * (1.5 + noise(seed + 2) * 2) + noise(seed + 3) * 6.28) ** 2) * (1 - behind / 90),
              noise(seed + 4) < 0.75 ? 0 : 1,
            );
          }
        }
        px = x;
        py = y;
      }
    }
    ctx.setTransform(base);
    for (let i = 0; i < sparks.length; i += 4) {
      const alpha = sparks[i + 2] * strength;
      if (alpha < 0.04) continue;
      ctx.globalAlpha = alpha;
      stamp(ctx, dots[sparks[i + 3]], sparks[i], sparks[i + 1], 2.4 + alpha * 3);
    }
    for (let i = 0; i < plankton.length; i++) {
      const item = plankton[i];
      const [x, y] = anchored(item.x, item.y, view);
      if (x < -12 || y < -12 || x > view.width + 12 || y > view.height + 12) continue;
      // Which crest rolls towards the point and how far behind it the point is, wavering included.
      const ahead = (time * CREST_SPEED + offset - (x * dirX + y * dirY)) / CREST_GAP;
      const crest = Math.floor(ahead);
      const behind = (ahead - crest) * CREST_GAP + sway((x - view.width / 2) * crossX + (y - view.height / 2) * crossY, crest, time);
      let glow = 0.16 + 0.12 * Math.sin(time * item.rate + item.phase);
      // Bright on the crest, fading over the next 260 px behind it.
      glow += behind >= 0 && behind < 260 ? (1 - behind / 260) ** 2 * 1.1 : 0;
      for (const ripple of ripples) {
        const t = ripple.age / ripple.life;
        const [rx, ry] = anchored(ripple.x, ripple.y, view);
        const distance = Math.abs(Math.hypot(x - rx, y - ry) - ripple.reach * Math.sqrt(t));
        if (distance < 26) glow += (1 - distance / 26) * (1 - t) * 0.9;
      }
      const alpha = Math.min(1, glow) * strength;
      if (alpha < 0.03) continue;
      ctx.globalAlpha = alpha;
      stamp(ctx, dots[item.tone], x, y, item.r * (0.8 + Math.min(1, glow) * 0.6));
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      const width = view.width + PAD * 2;
      const height = view.height + PAD * 2;
      const count = particleCount(380, view, 50);
      plankton.length = 0;
      for (let i = 0; i < count; i++) {
        plankton.push({
          x: between(0, width),
          y: between(0, height),
          r: between(2.2, 5.5),
          tone: Math.random() < 0.72 ? 0 : 1,
          phase: between(0, Math.PI * 2),
          rate: between(0.6, 1.8),
        });
      }
      ripples.length = 0;
      const rippleCount = Math.max(1, Math.round(view.intensity * 3));
      for (let i = 0; i < rippleCount; i++) {
        const ripple = createRipple(view);
        ripple.age = (i / rippleCount) * ripple.life;
        ripples.push(ripple);
      }
    },
    frame(ctx, time, dt, view) {
      const width = view.width + PAD * 2;
      const height = view.height + PAD * 2;
      // The currents: a slow field of swirls, the same everywhere for a moment.
      for (const item of plankton) {
        item.x = wrap(item.x + (6 + Math.sin(item.y * 0.006 + time * 0.21) * 9) * dt, width);
        item.y = wrap(item.y + Math.cos(item.x * 0.005 - time * 0.17) * 7 * dt, height);
      }
      for (let i = 0; i < ripples.length; i++) {
        ripples[i].age += dt;
        if (ripples[i].age >= ripples[i].life) ripples[i] = createRipple(view);
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      // Halfway through the ripples, so the still frame shows a few rings.
      for (const ripple of ripples) ripple.age = ripple.life * 0.35;
      draw(ctx, 2.5, view);
    },
  };
}

// ---- Shallows --------------------------------------------------------------------------------

/** Caustic tiles are this many texels square. */
const CAUSTIC_TILE = 256;
/** The zoom the light follows on the sea floor; beyond it it stops shrinking or growing. */
const ZOOM_RANGE = [0.4, 2.5];

/**
 * A tile of caustics, the web of light that ripples focus on a shallow floor: thin bright lines
 * where a field of waves (whole wave counts per tile, so it repeats) crosses zero, brighter where
 * lines meet.
 * @param {{seed: number, count: number, reach: [number, number], rgb: string, sharp: number}} options
 */
function causticTile({ seed, count, reach, rgb, sharp }) {
  const random = seeded(seed);
  /** @type {{kx: number, ky: number, phase: number}[]} */
  const waves = [];
  while (waves.length < count) {
    const angle = random() * Math.PI * 2;
    const length = reach[0] + random() * (reach[1] - reach[0]);
    const kx = Math.round(Math.cos(angle) * length);
    const ky = Math.round(Math.sin(angle) * length);
    if (kx || ky) waves.push({ kx, ky, phase: random() * Math.PI * 2 });
  }
  const step = (Math.PI * 2) / CAUSTIC_TILE;
  const field = new Float32Array(CAUSTIC_TILE * CAUSTIC_TILE);
  let peak = 0;
  for (let y = 0; y < CAUSTIC_TILE; y++) {
    for (let x = 0; x < CAUSTIC_TILE; x++) {
      let value = 0;
      for (const wave of waves) value += Math.cos((wave.kx * x + wave.ky * y) * step + wave.phase);
      field[y * CAUSTIC_TILE + x] = value;
      peak = Math.max(peak, Math.abs(value));
    }
  }
  const [r, g, b] = rgb.split(",").map(Number);
  return sprite(CAUSTIC_TILE, CAUSTIC_TILE, (ctx) => {
    const image = ctx.createImageData(CAUSTIC_TILE, CAUSTIC_TILE);
    const data = image.data;
    for (let i = 0; i < field.length; i++) {
      const line = Math.max(0, 1 - (Math.abs(field[i]) / peak) * sharp);
      data[i * 4] = r;
      data[i * 4 + 1] = g;
      data[i * 4 + 2] = b;
      data[i * 4 + 3] = Math.round(255 * line * line);
    }
    ctx.putImageData(image, 0, 0);
  });
}

const causticLayers = once(() => [
  { tile: causticTile({ seed: 11, count: 6, reach: [3, 6], rgb: "255, 252, 226", sharp: 3.2 }), size: 380, angle: 0.6, speed: 9, alpha: 0.55 },
  { tile: causticTile({ seed: 12, count: 6, reach: [3, 6], rgb: "214, 255, 246", sharp: 3.4 }), size: 430, angle: 2.4, speed: 7, alpha: 0.45 },
  { tile: causticTile({ seed: 13, count: 5, reach: [2, 4], rgb: "255, 246, 214", sharp: 2.4 }), size: 900, angle: 1.3, speed: 5, alpha: 0.3 },
]);

/**
 * A small fish seen from above, heading +x, for a school's shadows on the floor.
 */
function fishSprite() {
  return sprite(28, 12, (ctx) => {
    ctx.fillStyle = "rgba(14, 44, 52, 1)";
    ctx.beginPath();
    ctx.ellipse(15, 6, 9, 3.3, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(7, 6);
    ctx.lineTo(1, 2);
    ctx.lineTo(2.5, 6);
    ctx.lineTo(1, 10);
    ctx.closePath();
    ctx.fill();
  });
}

/**
 * Sunlit shallows: a turquoise wash with the shimmering web of caustics on the floor, glints of
 * sun on the surface and small schools of fish whose shadows dart over the sand.
 * @returns {TableEffect}
 */
function shallows() {
  const layers = causticLayers();
  /** @type {(CanvasPattern | null)[]} */
  let patterns = [];
  /** @type {CanvasRenderingContext2D | null} */
  let patternsFor = null;
  const fish = fishSprite();
  const glint = softSprite(6, "255, 253, 236", 0.4);
  /** @type {{x: number, y: number, heading: number, speed: number, phase: number, members: {dx: number, dy: number, phase: number}[]}[]} */
  const schools = [];
  /** @type {{x: number, y: number, age: number, life: number}[]} */
  const glints = [];

  /** @param {EffectView} view */
  const createGlint = (view) => ({ x: between(0, view.width + PAD * 2), y: between(0, view.height + PAD * 2), age: 0, life: between(0.8, 2) });

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   * @param {boolean} still
   */
  const draw = (ctx, time, view, still) => {
    if (patternsFor !== ctx) {
      patterns = layers.map((layer) => ctx.createPattern(layer.tile, "repeat"));
      patternsFor = ctx;
    }
    const zoom = Math.min(ZOOM_RANGE[1], Math.max(ZOOM_RANGE[0], view.zoom ?? 1));
    const above = view.layer === "above";
    const strength = (above ? 0.45 : 0.75) * (0.5 + view.intensity * 0.5);
    const base = ctx.getTransform();
    // The fish swim over the floor, under the light.
    ctx.globalAlpha = (above ? 0.22 : 0.32) * (0.6 + view.intensity * 0.4);
    for (const school of schools) {
      const heading = school.heading + Math.sin(time * 0.4 + school.phase) * 0.5;
      const [cx, cy] = anchored(school.x, school.y, view);
      const cos = Math.cos(heading);
      const sin = Math.sin(heading);
      for (const member of school.members) {
        // Each fish weaves a little within the school.
        const dx = member.dx + Math.sin(time * 1.7 + member.phase) * 4;
        const dy = member.dy + Math.cos(time * 1.3 + member.phase) * 3;
        ctx.setTransform(base);
        ctx.translate(cx + dx * cos - dy * sin, cy + dx * sin + dy * cos);
        ctx.rotate(heading + Math.sin(time * 6 + member.phase) * 0.12);
        ctx.drawImage(fish, -14, -6);
      }
    }
    ctx.setTransform(base);
    ctx.globalCompositeOperation = "lighter";
    for (let i = 0; i < layers.length; i++) {
      const layer = layers[i];
      const pattern = patterns[i];
      if (!pattern) continue;
      const scale = (layer.size / CAUSTIC_TILE) * zoom;
      // The light slides and its layers drift apart, so the web keeps changing.
      const shift = wrap((time * layer.speed * CAUSTIC_TILE) / layer.size, CAUSTIC_TILE);
      pattern.setTransform(
        new DOMMatrix()
          .translateSelf(view.camX, view.camY)
          .scaleSelf(scale, scale)
          .rotateSelf((layer.angle * 180) / Math.PI)
          .translateSelf(shift, shift * 0.35),
      );
      ctx.globalAlpha = layer.alpha * strength;
      ctx.fillStyle = pattern;
      ctx.fillRect(0, 0, view.width, view.height);
    }
    for (const item of glints) {
      const t = still ? 0.5 : item.age / item.life;
      const alpha = Math.sin(Math.PI * Math.min(1, t));
      if (alpha <= 0.02) continue;
      const [x, y] = anchored(item.x, item.y, view);
      ctx.globalAlpha = alpha * 0.8 * strength;
      stamp(ctx, glint, x, y, 3 + alpha * 5);
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      const width = view.width + PAD * 2;
      const height = view.height + PAD * 2;
      schools.length = 0;
      const schoolCount = particleCount(4, view, 1);
      for (let i = 0; i < schoolCount; i++) {
        const size = Math.round(between(5, 11));
        schools.push({
          x: between(0, width),
          y: between(0, height),
          heading: between(0, Math.PI * 2),
          speed: between(24, 40),
          phase: between(0, Math.PI * 2),
          members: Array.from({ length: size }, () => ({ dx: between(-34, 34), dy: between(-20, 20), phase: between(0, 6) })),
        });
      }
      glints.length = 0;
      const glintCount = particleCount(45, view, 6);
      for (let i = 0; i < glintCount; i++) {
        const item = createGlint(view);
        item.age = between(0, item.life);
        glints.push(item);
      }
    },
    frame(ctx, time, dt, view) {
      const width = view.width + PAD * 2;
      const height = view.height + PAD * 2;
      for (const school of schools) {
        const heading = school.heading + Math.sin(time * 0.4 + school.phase) * 0.5;
        // Now and then a school darts off: a short burst of speed.
        const dart = Math.max(0, Math.sin(time * 0.31 + school.phase * 3) - 0.85) * 18;
        school.x = wrap(school.x + Math.cos(heading) * school.speed * (1 + dart) * dt, width);
        school.y = wrap(school.y + Math.sin(heading) * school.speed * (1 + dart) * dt, height);
      }
      for (let i = 0; i < glints.length; i++) {
        glints[i].age += dt;
        if (glints[i].age >= glints[i].life) glints[i] = createGlint(view);
      }
      draw(ctx, time, view, false);
    },
    still(ctx, view) {
      draw(ctx, 0, view, true);
    },
  };
}

// ---- Trade winds -----------------------------------------------------------------------------

/** The direction the trade winds blow in (from the upper left). */
const TRADE_WIND = 0.32;

/**
 * The shadow of a cumulus cloud on the sea: overlapping soft lobes, darker at the heart.
 * @param {number} seed
 */
function cloudShadowSprite(seed) {
  const random = seeded(seed);
  return sprite(256, 256, (ctx) => {
    const lobe = softSprite(64, "16, 30, 44", 0.35);
    for (let i = 0; i < 14; i++) {
      const angle = random() * Math.PI * 2;
      const distance = random() ** 0.7 * 34;
      const radius = 26 + random() * 18;
      ctx.globalAlpha = 0.3 + random() * 0.25;
      // Stretched along the wind, as cumulus rows are.
      ctx.drawImage(lobe, 128 + Math.cos(angle) * distance * 1.3 - radius * 1.3, 128 + Math.sin(angle) * distance * 0.8 - radius, radius * 2.6, radius * 2);
    }
  });
}

/**
 * A gust line: a long, thin, slightly bent streak that fades at both ends, along +x.
 * @param {number} bend  sideways bow, px
 */
function gustSprite(bend) {
  return sprite(240, 24, (ctx) => {
    const gradient = ctx.createLinearGradient(0, 0, 240, 0);
    gradient.addColorStop(0, "rgba(245, 250, 252, 0)");
    gradient.addColorStop(0.35, "rgba(245, 250, 252, 0.75)");
    gradient.addColorStop(0.75, "rgba(245, 250, 252, 0.55)");
    gradient.addColorStop(1, "rgba(245, 250, 252, 0)");
    ctx.strokeStyle = gradient;
    ctx.lineCap = "round";
    ctx.lineWidth = 2.3;
    ctx.beginPath();
    ctx.moveTo(4, 12);
    ctx.bezierCurveTo(70, 12 - bend, 150, 12 + bend, 236, 12 - bend * 0.3);
    ctx.stroke();
    ctx.lineWidth = 0.7;
    ctx.globalAlpha = 0.6;
    ctx.beginPath();
    ctx.moveTo(40, 15);
    ctx.bezierCurveTo(90, 15 - bend * 0.6, 150, 15 + bend * 0.8, 200, 15);
    ctx.stroke();
  });
}

const tradeSprites = once(() => ({
  clouds: [1, 2, 3].map(cloudShadowSprite),
  gusts: [-6, 3, 8].map(gustSprite),
}));

/**
 * The trade winds: a steady breeze. Shadows of fair-weather clouds sail over the sea and the map,
 * gust lines streak past with the wind, and specks of spray blow along the surface.
 * @returns {TableEffect}
 */
function tradewinds() {
  const { clouds, gusts } = tradeSprites();
  const spray = softSprite(3, "240, 248, 250", 0.5);
  const windX = Math.cos(TRADE_WIND);
  const windY = Math.sin(TRADE_WIND);
  /** @type {{x: number, y: number, size: number, sprite: number, alpha: number}[]} */
  const shadows = [];
  /** @type {{x: number, y: number, age: number, life: number, speed: number, sprite: number, length: number}[]} */
  const lines = [];
  /** @type {{x: number, y: number, speed: number, phase: number}[]} */
  const specks = [];
  /** Clouds live in a larger space than the view: they are big. */
  const CLOUD_PAD = 520;

  /** @param {EffectView} view */
  const createLine = (view) => ({
    x: between(-PAD, view.width + PAD),
    y: between(-PAD, view.height + PAD),
    age: 0,
    life: between(1.4, 2.8),
    speed: between(260, 380),
    sprite: Math.floor(between(0, gusts.length)),
    length: between(160, 300),
  });

  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   * @param {boolean} still
   */
  const draw = (ctx, time, view, still) => {
    const above = view.layer === "above";
    const base = ctx.getTransform();
    const width = view.width + CLOUD_PAD * 2;
    const height = view.height + CLOUD_PAD * 2;
    for (const cloud of shadows) {
      const x = wrap(cloud.x + view.camX, width) - CLOUD_PAD;
      const y = wrap(cloud.y + view.camY, height) - CLOUD_PAD;
      ctx.globalAlpha = cloud.alpha * (above ? 0.6 : 1) * (0.55 + view.intensity * 0.45);
      ctx.drawImage(clouds[cloud.sprite], x - cloud.size / 2, y - cloud.size / 2, cloud.size, cloud.size * 0.78);
    }
    // The gusts come and go in waves.
    const gust = still ? 0.7 : 0.55 + 0.45 * Math.sin(time * 0.35);
    ctx.globalCompositeOperation = "lighter";
    for (const line of lines) {
      const t = still ? 0.5 : line.age / line.life;
      const alpha = Math.sin(Math.PI * Math.min(1, t)) * gust;
      if (alpha <= 0.02) continue;
      ctx.globalAlpha = alpha * (above ? 0.75 : 0.85) * (0.5 + view.intensity * 0.5);
      ctx.setTransform(base);
      ctx.translate(line.x, line.y);
      ctx.rotate(TRADE_WIND + Math.sin(time * 0.8 + line.length) * 0.04);
      ctx.drawImage(gusts[line.sprite], -line.length / 2, -12, line.length, 24);
    }
    ctx.setTransform(base);
    ctx.globalAlpha = 0.7 * (0.5 + view.intensity * 0.5);
    for (const speck of specks) {
      const [x, y] = anchored(speck.x, speck.y, view);
      stamp(ctx, spray, x, y + Math.sin(time * 3 + speck.phase) * 2, 2.2 + Math.sin(time * 2 + speck.phase));
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };

  return {
    resize(view) {
      const width = view.width + CLOUD_PAD * 2;
      const height = view.height + CLOUD_PAD * 2;
      shadows.length = 0;
      const cloudCount = Math.max(2, Math.round(((width * height) / (1920 * 1080)) * (2 + view.intensity * 3)));
      for (let i = 0; i < cloudCount; i++) {
        shadows.push({
          x: between(0, width),
          y: between(0, height),
          size: between(520, 980),
          sprite: i % clouds.length,
          alpha: between(0.42, 0.62),
        });
      }
      lines.length = 0;
      const lineCount = particleCount(44, view, 6);
      for (let i = 0; i < lineCount; i++) {
        const line = createLine(view);
        line.age = between(0, line.life);
        lines.push(line);
      }
      specks.length = 0;
      const speckCount = particleCount(90, view, 10);
      for (let i = 0; i < speckCount; i++) {
        specks.push({ x: between(0, view.width + PAD * 2), y: between(0, view.height + PAD * 2), speed: between(70, 130), phase: between(0, 6) });
      }
    },
    frame(ctx, time, dt, view) {
      const width = view.width + CLOUD_PAD * 2;
      const height = view.height + CLOUD_PAD * 2;
      for (const cloud of shadows) {
        cloud.x = wrap(cloud.x + windX * 22 * dt, width);
        cloud.y = wrap(cloud.y + windY * 22 * dt, height);
      }
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        line.age += dt;
        line.x += windX * line.speed * dt;
        line.y += windY * line.speed * dt;
        if (line.age >= line.life) lines[i] = createLine(view);
      }
      const spanX = view.width + PAD * 2;
      const spanY = view.height + PAD * 2;
      for (const speck of specks) {
        speck.x = wrap(speck.x + windX * speck.speed * dt, spanX);
        speck.y = wrap(speck.y + windY * speck.speed * dt, spanY);
      }
      draw(ctx, time, view, false);
    },
    still(ctx, view) {
      draw(ctx, 0, view, true);
    },
  };
}

/** @type {Record<string, import("./common.js").EffectDef>} */
export const SEA = {
  seagulls: {
    label: "effect.seagulls",
    group: "water",
    create: seagulls,
  },
  bioluminescence: {
    label: "effect.bioluminescence",
    group: "water",
    resolution: 0.5,
    fps: 30,
    // The night sea: dark enough below the objects for the glow to carry, and above them a veil
    // of dark water that makes any map read as sea at night.
    tint: (intensity, layer) => `rgba(3, 18, 32, ${(layer === "above" ? 0.2 + intensity * 0.26 : 0.4 + intensity * 0.3).toFixed(3)})`,
    create: bioluminescence,
  },
  shallows: {
    label: "effect.shallows",
    group: "water",
    resolution: 0.5,
    fps: 30,
    tint: (intensity, layer) => `rgba(46, 178, 182, ${(layer === "above" ? 0.04 + intensity * 0.1 : 0.1 + intensity * 0.18).toFixed(3)})`,
    create: shallows,
  },
  tradewinds: {
    label: "effect.tradewinds",
    group: "water",
    resolution: 0.75,
    create: tradewinds,
  },
};

// @ts-check
/**
 * Wonders over the table: an aurora, cherry blossoms, light under water, an arcane vortex and a
 * holographic grid. Like the other effects, everything is stamped from small sprites drawn once;
 * glowing parts add up with the "lighter" blend.
 */
import { between, particleCount, softSprite, stamp, wrap } from "./common.js";

/** @typedef {import("./common.js").TableEffect} TableEffect */
/** @typedef {import("./common.js").EffectView} EffectView */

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

/** @param {string} rgb "r, g, b" @returns {number[]} */
const channels = (rgb) => rgb.split(",").map(Number);

// ---- Aurora ------------------------------------------------------------------------------

/**
 * One ray of an aurora curtain: a sharp, bright lower edge in `low` fading upwards into `high`,
 * soft at the sides.
 * @param {string} low  "r, g, b"
 * @param {string} high
 */
function auroraRay(low, high) {
  const width = 24;
  const height = 128;
  return sprite(width, height, (ctx) => {
    const image = ctx.createImageData(width, height);
    const [lr, lg, lb] = channels(low);
    const [hr, hg, hb] = channels(high);
    for (let y = 0; y < height; y++) {
      const s = y / (height - 1);
      const vertical = s < 0.88 ? (s / 0.88) ** 2.4 : ((1 - s) / 0.12) ** 1.4;
      const mix = s ** 1.6;
      for (let x = 0; x < width; x++) {
        const d = (x + 0.5 - width / 2) / (width / 2);
        const index = (y * width + x) * 4;
        image.data[index] = hr + (lr - hr) * mix;
        image.data[index + 1] = hg + (lg - hg) * mix;
        image.data[index + 2] = hb + (lb - hb) * mix;
        image.data[index + 3] = 255 * vertical * Math.exp(-d * d * 2.5);
      }
    }
    ctx.putImageData(image, 0, 0);
  });
}

/**
 * Curtains: baseline (fraction of the height), ray height (fraction), drift of the bright
 * patches (radians per second), wave number along the curtain and colours.
 */
const CURTAINS = [
  { y: 0.32, height: 0.3, drift: 0.9, k: 0.0042, phase: 0, low: "110, 255, 170", high: "130, 90, 255" },
  { y: 0.62, height: 0.24, drift: -0.7, k: 0.0057, phase: 2.1, low: "70, 235, 215", high: "235, 95, 205" },
  { y: 0.86, height: 0.2, drift: 0.55, k: 0.0035, phase: 4.2, low: "160, 255, 140", high: "90, 150, 255" },
];
/** CSS px between two rays of a curtain. */
const RAY_SPACING = 14;

/**
 * Curtains of light rippling across a night sky: the lower edges sway in slow waves and bright
 * patches travel along them.
 * @returns {TableEffect}
 */
function aurora() {
  const rays = CURTAINS.map((curtain) => auroraRay(curtain.low, curtain.high));
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const shown = view.intensity >= 0.7 ? 3 : view.intensity >= 0.35 ? 2 : 1;
    const level = (0.35 + 0.55 * view.intensity) * (view.layer === "above" ? 0.7 : 1);
    const width = RAY_SPACING * 2.6;
    const count = Math.ceil(view.width / RAY_SPACING) + 4;
    // A slight parallax: the sky drifts a little with the camera.
    const offset = view.camX * 0.02;
    ctx.globalCompositeOperation = "lighter";
    for (let c = 0; c < shown; c++) {
      const curtain = CURTAINS[c];
      const ray = rays[c];
      const k = curtain.k;
      for (let i = 0; i < count; i++) {
        const x = (i - 2) * RAY_SPACING;
        const u = x - offset;
        const base =
          view.height * curtain.y +
          view.height * 0.07 * Math.sin(u * k + time * 0.22 + curtain.phase) +
          view.height * 0.025 * Math.sin(u * k * 2.9 - time * 0.37);
        const height = view.height * curtain.height * (0.72 + 0.28 * Math.sin(u * k * 1.7 + time * 0.3 + curtain.phase));
        const patch = 0.5 + 0.5 * Math.sin(u * k * 3.3 - time * curtain.drift + curtain.phase);
        const shimmer = 0.8 + 0.2 * Math.sin(i * 2.3 + time * 1.1);
        ctx.globalAlpha = Math.min(1, level * (0.22 + 0.78 * patch * patch * patch) * shimmer);
        ctx.drawImage(ray, x - width / 2, base - height, width, height);
      }
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };
  return {
    resize() {},
    frame(ctx, time, _dt, view) {
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 4, view);
    },
  };
}

// ---- Cherry blossoms -----------------------------------------------------------------------

/** Petal colours: base and tip. */
const PETAL_COLORS = [
  ["232, 128, 168", "255, 224, 234"],
  ["244, 162, 192", "255, 242, 246"],
  ["214, 104, 152", "252, 200, 220"],
];

/**
 * A cherry petal with the small notch at its tip, 28 x 20 px.
 * @param {string} base  "r, g, b"
 * @param {string} tip
 */
function petalSprite(base, tip) {
  return sprite(28, 20, (ctx) => {
    ctx.translate(14, 10);
    const gradient = ctx.createLinearGradient(-12, 0, 12, 0);
    gradient.addColorStop(0, `rgb(${base})`);
    gradient.addColorStop(1, `rgb(${tip})`);
    ctx.fillStyle = gradient;
    ctx.beginPath();
    ctx.moveTo(-12, 0);
    ctx.bezierCurveTo(-6, -9, 7, -9, 12, -3.5);
    ctx.lineTo(9, 0);
    ctx.lineTo(12, 3.5);
    ctx.bezierCurveTo(7, 9, -6, 9, -12, 0);
    ctx.fill();
    ctx.strokeStyle = `rgba(${base}, 0.45)`;
    ctx.lineWidth = 0.8;
    ctx.beginPath();
    ctx.moveTo(-11, 0);
    ctx.quadraticCurveTo(0, -1, 7, 0);
    ctx.stroke();
  });
}

/** A whole five-petalled blossom, 44 px across. */
function blossomSprite() {
  return sprite(44, 44, (ctx) => {
    ctx.translate(22, 22);
    const petal = petalSprite(PETAL_COLORS[1][1], PETAL_COLORS[0][0]);
    ctx.scale(0.78, 0.78);
    for (let i = 0; i < 5; i++) {
      ctx.save();
      ctx.rotate((i * Math.PI * 2) / 5);
      // The notched tips point outwards; the petal's base (left) sits at the centre.
      ctx.drawImage(petal, -2, -10);
      ctx.restore();
    }
    ctx.setTransform(1, 0, 0, 1, 22, 22);
    ctx.fillStyle = "rgb(250, 214, 120)";
    for (let i = 0; i < 7; i++) {
      const angle = (i * Math.PI * 2) / 7;
      ctx.beginPath();
      ctx.arc(Math.cos(angle) * 4.5, Math.sin(angle) * 4.5, 1.3, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = "rgb(200, 70, 120)";
    ctx.beginPath();
    ctx.arc(0, 0, 2.5, 0, Math.PI * 2);
    ctx.fill();
  });
}

/**
 * Pink petals and now and then a whole blossom drifting on gusts of a spring breeze, tumbling
 * and flipping; far petals are smaller, fainter and slower.
 * @returns {TableEffect}
 */
function blossoms() {
  const petals = PETAL_COLORS.map(([base, tip]) => petalSprite(base, tip));
  const flower = blossomSprite();
  /**
   * @typedef {{x: number, y: number, size: number, fall: number, depth: number, angle: number,
   *   spin: number, flip: number, phase: number, sprite: HTMLCanvasElement}} Petal
   */
  /** @type {Petal[]} */
  const items = [];
  let wind = 0;
  /**
   * @param {EffectView} view
   * @param {boolean} isFlower
   * @returns {Petal}
   */
  const create = (view, isFlower) => {
    const depth = isFlower ? between(0.8, 1) : between(0.35, 1);
    return {
      x: between(-40, view.width),
      y: between(-view.height, view.height),
      size: (isFlower ? between(0.65, 0.9) : between(0.55, 0.9)) * (0.55 + depth * 0.6),
      fall: between(22, 46) * (0.5 + depth * 0.6),
      depth,
      angle: between(0, Math.PI * 2),
      spin: between(-1.4, 1.4),
      flip: between(1, 2.6),
      phase: between(0, Math.PI * 2),
      sprite: isFlower ? flower : petals[Math.floor(Math.random() * petals.length)],
    };
  };
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   */
  const draw = (ctx, time) => {
    // The context's own transform carries the pixel ratio: each petal starts from it.
    const base = ctx.getTransform();
    for (const item of items) {
      const sway = Math.sin(time * 1.1 + item.phase) * 16 * item.depth;
      const flip = 0.2 + 0.8 * Math.abs(Math.cos(time * item.flip + item.phase));
      ctx.setTransform(base);
      ctx.translate(item.x + sway, item.y);
      ctx.rotate(item.angle);
      ctx.scale(item.size, item.size * flip);
      ctx.globalAlpha = 0.45 + 0.5 * item.depth;
      ctx.drawImage(item.sprite, -item.sprite.width / 2, -item.sprite.height / 2);
    }
    ctx.setTransform(base);
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(110, view, 10);
      const flowers = particleCount(9, view, 1);
      items.length = 0;
      for (let i = 0; i < count; i++) items.push(create(view, false));
      for (let i = 0; i < flowers; i++) items.push(create(view, true));
      // Far petals first, so near ones pass in front of them.
      items.sort((a, b) => a.depth - b.depth);
    },
    frame(ctx, time, dt, view) {
      // A steady breeze with slow gusts.
      wind = 26 + 22 * Math.sin(time * 0.21) + 16 * Math.max(0, Math.sin(time * 0.63 + 1));
      for (const item of items) {
        item.y += item.fall * dt;
        item.x += wind * item.depth * dt;
        item.angle += item.spin * dt * (0.6 + wind / 60);
        if (item.y > view.height + 24) {
          item.y = -24;
          item.x = between(-60, view.width);
        }
        if (item.x > view.width + 40) item.x -= view.width + 80;
      }
      draw(ctx, time);
    },
    still(ctx) {
      draw(ctx, 0);
    },
  };
}

// ---- Under water ---------------------------------------------------------------------------

/** A shaft of light from the surface: bright at the top, fading downwards, soft at the sides. */
function beamSprite() {
  return sprite(48, 192, (ctx) => {
    const image = ctx.createImageData(48, 192);
    for (let y = 0; y < 192; y++) {
      const fade = (1 - y / 191) ** 1.4;
      for (let x = 0; x < 48; x++) {
        const d = (x + 0.5 - 24) / 24;
        const index = (y * 48 + x) * 4;
        image.data[index] = 200;
        image.data[index + 1] = 245;
        image.data[index + 2] = 255;
        image.data[index + 3] = 255 * fade * Math.max(0, 1 - d * d) ** 1.5;
      }
    }
    ctx.putImageData(image, 0, 0);
  });
}

/** A bubble: a thin bright rim, a faint body and a highlight, 32 px across. */
function bubbleSprite() {
  return sprite(32, 32, (ctx) => {
    const body = ctx.createRadialGradient(16, 16, 6, 16, 16, 15);
    body.addColorStop(0, "rgba(200, 240, 255, 0.04)");
    body.addColorStop(0.8, "rgba(200, 240, 255, 0.16)");
    body.addColorStop(1, "rgba(220, 250, 255, 0.5)");
    ctx.fillStyle = body;
    ctx.beginPath();
    ctx.arc(16, 16, 14.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(225, 250, 255, 0.85)";
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.fillStyle = "rgba(255, 255, 255, 0.95)";
    ctx.beginPath();
    ctx.ellipse(11, 10, 3.2, 2, -0.7, 0, Math.PI * 2);
    ctx.fill();
  });
}

/**
 * The light under water: swaying shafts of light from the surface, streams of bubbles rising and
 * specks of sediment drifting in a blue-green deep.
 * @returns {TableEffect}
 */
function underwater() {
  const beam = beamSprite();
  const bubble = bubbleSprite();
  /** @type {{x: number, width: number, angle: number, phase: number}[]} */
  const beams = [];
  /** @type {number[]} */
  const sources = [];
  /** @type {{x: number, y: number, r: number, speed: number, wobble: number, phase: number, source: number}[]} */
  const bubbles = [];
  /** @type {{x: number, y: number, r: number, speed: number, phase: number}[]} */
  const specks = [];
  /**
   * @param {EffectView} view
   * @param {number} source  index into `sources`, or -1 for a lone bubble
   * @param {number} y
   */
  const createBubble = (view, source, y) => {
    const r = source >= 0 ? between(1.5, 4.5) : between(2, 7);
    return {
      x: source >= 0 ? between(-6, 6) : between(0, view.width),
      y,
      r,
      speed: 28 + r * between(9, 14),
      wobble: between(1.5, 4),
      phase: between(0, Math.PI * 2),
      source,
    };
  };
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const base = ctx.getTransform();
    const length = view.height * 1.05;
    ctx.globalCompositeOperation = "lighter";
    for (const shaft of beams) {
      const pulse = 0.5 + 0.5 * Math.sin(time * 0.37 + shaft.phase);
      ctx.globalAlpha = (0.12 + 0.18 * pulse) * (0.55 + view.intensity * 0.45) * (view.layer === "above" ? 0.75 : 1);
      ctx.setTransform(base);
      ctx.translate(shaft.x + Math.sin(time * 0.11 + shaft.phase) * 30, -10);
      ctx.rotate(shaft.angle + Math.sin(time * 0.17 + shaft.phase) * 0.035);
      ctx.drawImage(beam, -shaft.width / 2, 0, shaft.width, length);
    }
    ctx.setTransform(base);
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 0.4;
    ctx.fillStyle = "rgb(205, 230, 220)";
    ctx.beginPath();
    for (const speck of specks) ctx.rect(speck.x + Math.sin(time * 0.5 + speck.phase) * 8, speck.y, speck.r, speck.r);
    ctx.fill();
    for (const item of bubbles) {
      const x = (item.source >= 0 ? sources[item.source] : 0) + item.x + Math.sin(time * 3 + item.phase) * item.wobble;
      ctx.globalAlpha = 0.55 + 0.35 * Math.min(1, item.r / 5);
      stamp(ctx, bubble, x, item.y, item.r);
    }
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const scale = Math.min(1, Math.max(0.35, view.width / 1920));
      const beamCount = Math.max(2, Math.round((2 + view.intensity * 3) * Math.min(1, 0.4 + view.width / 1920)));
      beams.length = 0;
      for (let i = 0; i < beamCount; i++) {
        beams.push({
          x: ((i + between(0.15, 0.85)) / beamCount) * view.width * 1.15 - view.width * 0.1,
          width: between(80, 190) * scale,
          angle: between(-0.32, -0.18),
          phase: between(0, Math.PI * 2),
        });
      }
      sources.length = 0;
      const sourceCount = Math.max(2, Math.round((view.width / 1920) * 7));
      for (let i = 0; i < sourceCount; i++) sources.push(between(0, view.width));
      const count = particleCount(170, view, 14);
      bubbles.length = 0;
      for (let i = 0; i < count; i++) {
        const source = Math.random() < 0.7 ? i % sources.length : -1;
        bubbles.push(createBubble(view, source, between(0, view.height + 20)));
      }
      const speckCount = particleCount(110, view, 10);
      specks.length = 0;
      for (let i = 0; i < speckCount; i++) {
        specks.push({ x: between(0, view.width), y: between(0, view.height), r: between(1, 2.2), speed: between(4, 12), phase: between(0, 6) });
      }
    },
    frame(ctx, time, dt, view) {
      for (let i = 0; i < bubbles.length; i++) {
        const item = bubbles[i];
        item.y -= item.speed * dt;
        if (item.y < -10) {
          // Now and then a stream moves elsewhere on the sea floor.
          if (item.source >= 0 && Math.random() < 0.02) sources[item.source] = between(0, view.width);
          bubbles[i] = createBubble(view, item.source, view.height + between(5, 40));
        }
      }
      for (const speck of specks) {
        speck.y += speck.speed * dt;
        speck.x += 3 * dt;
        if (speck.y > view.height) {
          speck.y = -3;
          speck.x = between(0, view.width);
        }
        speck.x = wrap(speck.x, view.width);
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

// ---- Arcane vortex -------------------------------------------------------------------------

/** Spark colours of the vortices, two per vortex. */
const ARCANE_COLORS = ["255, 206, 110", "190, 130, 255", "120, 220, 255"];
const VORTEX_PALETTES = [
  [0, 1],
  [2, 1],
  [0, 2],
];
/** Where the vortices circle (fractions of the view) and their phase. */
const VORTEX_ANCHORS = [
  [0.27, 0.36, 0],
  [0.72, 0.62, 2.4],
  [0.5, 0.18, 4.1],
];
/** Ghosts drawn behind each spark, along its orbit. */
const TRAIL = 2;

/**
 * A ring of runes: two circles, rune strokes between them and an inscribed star, 256 px across.
 */
function sigilSprite() {
  return sprite(256, 256, (ctx) => {
    ctx.translate(128, 128);
    ctx.strokeStyle = "rgb(215, 190, 255)";
    ctx.lineCap = "round";
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    ctx.arc(0, 0, 122, 0, Math.PI * 2);
    ctx.stroke();
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.arc(0, 0, 98, 0, Math.PI * 2);
    ctx.stroke();
    // Runes: short strokes in a few shapes, repeating around the ring.
    for (let i = 0; i < 24; i++) {
      ctx.save();
      ctx.rotate((i * Math.PI * 2) / 24);
      ctx.translate(0, -110);
      ctx.beginPath();
      switch (i % 4) {
        case 0:
          ctx.moveTo(-4, -6);
          ctx.lineTo(0, 6);
          ctx.lineTo(4, -6);
          break;
        case 1:
          ctx.moveTo(0, -6);
          ctx.lineTo(0, 6);
          ctx.moveTo(-4, -2);
          ctx.lineTo(4, 2);
          break;
        case 2:
          ctx.arc(0, 0, 4, 0, Math.PI * 1.5);
          break;
        default:
          ctx.moveTo(-4, 6);
          ctx.lineTo(0, -6);
          ctx.lineTo(4, 6);
          ctx.moveTo(-2, 1);
          ctx.lineTo(2, 1);
      }
      ctx.stroke();
      ctx.restore();
    }
    // Two interlaced triangles inside the inner circle.
    ctx.lineWidth = 1.2;
    for (const turn of [0, Math.PI]) {
      ctx.beginPath();
      for (let i = 0; i < 3; i++) {
        const angle = turn - Math.PI / 2 + (i * Math.PI * 2) / 3;
        if (i) ctx.lineTo(Math.cos(angle) * 96, Math.sin(angle) * 96);
        else ctx.moveTo(Math.cos(angle) * 96, Math.sin(angle) * 96);
      }
      ctx.closePath();
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.arc(0, 0, 30, 0, Math.PI * 2);
    ctx.stroke();
  });
}

/**
 * Sparks of gold, violet and cyan spiralling into slowly wandering vortices, each with a faint
 * ring of runes turning beneath it.
 * @returns {TableEffect}
 */
function arcane() {
  const sprites = ARCANE_COLORS.map((rgb) => softSprite(12, rgb, 0.3));
  const sigil = sigilSprite();
  /** @type {{vortex: number, angle: number, r: number, size: number, life: number, age: number, sprite: number, dir: number}[]} */
  const sparks = [];
  let vortices = 1;
  /**
   * @param {number} vortex
   * @param {boolean} anywhere  start at any radius and age (a fresh effect) or at the rim
   */
  const createSpark = (vortex, anywhere) => {
    const palette = VORTEX_PALETTES[vortex];
    return {
      vortex,
      angle: between(0, Math.PI * 2),
      r: anywhere ? between(0.15, 1.1) : between(0.75, 1.15),
      size: between(3, 6.5),
      life: between(3, 7),
      age: anywhere ? between(0, 3) : 0,
      sprite: palette[Math.random() < 0.6 ? 0 : 1],
      dir: vortex === 1 ? -1 : 1,
    };
  };
  /**
   * The centre and radius of a vortex.
   * @param {number} index
   * @param {number} time
   * @param {EffectView} view
   */
  const centre = (index, time, view) => {
    const [ax, ay, phase] = VORTEX_ANCHORS[index];
    const single = vortices === 1;
    return [
      view.width * ((single ? 0.5 : ax) + 0.12 * Math.sin(time * 0.05 + phase)),
      view.height * ((single ? 0.5 : ay) + 0.1 * Math.cos(time * 0.043 + phase)),
      Math.max(60, Math.min(view.width, view.height) * (single ? 0.3 : 0.22)),
    ];
  };
  /** Angular speed: faster towards the centre. @param {number} r */
  const spin = (r) => 0.35 + 0.55 / (r + 0.3);
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const base = ctx.getTransform();
    const level = (0.55 + view.intensity * 0.45) * (view.layer === "above" ? 0.8 : 1);
    const centres = [];
    for (let v = 0; v < vortices; v++) centres.push(centre(v, time, view));
    ctx.globalCompositeOperation = "lighter";
    for (let v = 0; v < vortices; v++) {
      const [x, y, radius] = centres[v];
      const size = radius * 2.5;
      ctx.globalAlpha = (0.09 + 0.05 * Math.sin(time * 0.5 + v * 2)) * level;
      ctx.setTransform(base);
      ctx.translate(x, y);
      ctx.rotate(time * 0.06 * (v === 1 ? -1 : 1) + v);
      ctx.drawImage(sigil, -size / 2, -size / 2, size, size);
    }
    ctx.setTransform(base);
    for (const spark of sparks) {
      const [cx, cy, radius] = centres[spark.vortex];
      const t = spark.age / spark.life;
      const fade = Math.min(1, t * 4, (1 - t) * 3);
      if (fade <= 0) continue;
      const step = spark.dir * spin(spark.r) * 0.13;
      for (let k = TRAIL; k >= 0; k--) {
        const angle = spark.angle - step * k;
        const reach = spark.r * radius * (1 + 0.06 * Math.sin(angle * 3 + time));
        ctx.globalAlpha = fade * level * (k ? 0.5 * (1 - k / (TRAIL + 1)) : 1);
        stamp(ctx, sprites[spark.sprite], cx + Math.cos(angle) * reach, cy + Math.sin(angle) * reach, spark.size * (1 - k * 0.15));
      }
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      vortices = view.width * view.height < 700_000 ? 1 : view.intensity > 0.55 ? 3 : 2;
      const count = particleCount(130, view, 24);
      sparks.length = 0;
      for (let i = 0; i < count; i++) sparks.push(createSpark(i % vortices, true));
    },
    frame(ctx, time, dt, view) {
      for (let i = 0; i < sparks.length; i++) {
        const spark = sparks[i];
        spark.age += dt;
        spark.angle += spark.dir * spin(spark.r) * dt;
        spark.r -= dt * 0.07;
        if (spark.age >= spark.life || spark.r < 0.08) sparks[i] = createSpark(spark.vortex, false);
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

// ---- Holographic grid ----------------------------------------------------------------------

/** Half the width and half the height of a grid hexagon in texels (flat-topped). */
const HEX_SIDE = 32;
const HEX_HALF = 28;
/** Table px per texel at zoom 1 (a hexagon is 96 table px across). */
const HEX_SCALE = 1.5;
/** The zoom the grid follows; beyond it the hexagons stop shrinking or growing with the table. */
const HEX_ZOOM = [0.5, 2];
/** Seconds the scan line takes from the top to the bottom. */
const SCAN_PERIOD = 7;
const HOLO_CYAN = "110, 230, 255";
const HOLO_VIOLET = "175, 120, 255";

/** One repeating tile of the hexagon lattice, 96 x 56 texels. */
function hexTile() {
  return sprite(HEX_SIDE * 3, HEX_HALF * 2, (ctx) => {
    ctx.strokeStyle = `rgb(${HOLO_CYAN})`;
    ctx.lineWidth = 1.3;
    for (const [x, y] of [
      [0, 0],
      [HEX_SIDE * 3, 0],
      [0, HEX_HALF * 2],
      [HEX_SIDE * 3, HEX_HALF * 2],
      [HEX_SIDE * 1.5, HEX_HALF],
    ]) {
      ctx.beginPath();
      hexPath(ctx, x, y, 1);
      ctx.stroke();
    }
  });
}

/**
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} x
 * @param {number} y
 * @param {number} scale
 */
function hexPath(ctx, x, y, scale) {
  const s = HEX_SIDE * scale;
  const h = HEX_HALF * scale;
  ctx.moveTo(x - s, y);
  ctx.lineTo(x - s / 2, y - h);
  ctx.lineTo(x + s / 2, y - h);
  ctx.lineTo(x + s, y);
  ctx.lineTo(x + s / 2, y + h);
  ctx.lineTo(x - s / 2, y + h);
  ctx.closePath();
}

/**
 * A lit hexagon: a translucent fill, a bright rim and a soft glow around it.
 * @param {string} rgb
 */
function litHexSprite(rgb) {
  return sprite(96, 84, (ctx) => {
    ctx.shadowColor = `rgba(${rgb}, 0.9)`;
    ctx.shadowBlur = 10;
    ctx.beginPath();
    hexPath(ctx, 48, 42, 0.95);
    ctx.fillStyle = `rgba(${rgb}, 0.22)`;
    ctx.fill();
    ctx.strokeStyle = `rgba(${rgb}, 0.95)`;
    ctx.lineWidth = 2;
    ctx.stroke();
  });
}

/** The scan line: a bright edge with a glow trailing above it, 1 x 64 px. */
function scanSprite() {
  return sprite(1, 64, (ctx) => {
    const gradient = ctx.createLinearGradient(0, 0, 0, 64);
    gradient.addColorStop(0, `rgba(${HOLO_CYAN}, 0)`);
    gradient.addColorStop(0.85, `rgba(${HOLO_CYAN}, 0.22)`);
    gradient.addColorStop(0.97, `rgba(${HOLO_CYAN}, 0.9)`);
    gradient.addColorStop(1, `rgba(${HOLO_CYAN}, 0)`);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 1, 64);
  });
}

/**
 * A faint hexagon lattice laid on the table like a hologram. A scan line sweeps down the view
 * and lights the cells it passes; lit cells glow up and fade, data motes rise.
 * @returns {TableEffect}
 */
function hologram() {
  const tile = hexTile();
  const lit = [litHexSprite(HOLO_CYAN), litHexSprite(HOLO_VIOLET)];
  const scan = scanSprite();
  /** @type {CanvasPattern | null} */
  let pattern = null;
  /** @type {CanvasRenderingContext2D | null} */
  let patternFor = null;
  /** Lit cells by lattice column and row, so they stay on the table while it pans. */
  /** @type {{col: number, row: number, age: number, life: number, sprite: number}[]} */
  const cells = [];
  /** @type {{x: number, y: number, speed: number, phase: number, violet: boolean}[]} */
  const motes = [];
  let cap = 0;
  let spawnDebt = 0;

  /** @param {EffectView} view */
  const scaleOf = (view) => Math.min(HEX_ZOOM[1], Math.max(HEX_ZOOM[0], view.zoom ?? 1)) * HEX_SCALE;
  /**
   * Light the cell under a screen point.
   * @param {number} x
   * @param {number} y
   * @param {EffectView} view
   * @param {number} [age]
   */
  const light = (x, y, view, age = 0) => {
    if (cells.length >= cap) return;
    const scale = scaleOf(view);
    const col = Math.round((x - view.camX) / scale / (HEX_SIDE * 1.5));
    const row = Math.round(((y - view.camY) / scale - (col & 1 ? HEX_HALF : 0)) / (HEX_HALF * 2));
    if (cells.some((cell) => cell.col === col && cell.row === row)) return;
    cells.push({ col, row, age, life: between(1.6, 3.4), sprite: Math.random() < 0.22 ? 1 : 0 });
  };
  /** @param {number} time @param {EffectView} view */
  const scanY = (time, view) => ((time % SCAN_PERIOD) / SCAN_PERIOD) * (view.height + 120) - 20;
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    if (patternFor !== ctx) {
      pattern = ctx.createPattern(tile, "repeat");
      patternFor = ctx;
    }
    const scale = scaleOf(view);
    const level = (0.6 + view.intensity * 0.4) * (view.layer === "above" ? 0.75 : 1);
    if (pattern) {
      pattern.setTransform(new DOMMatrix().translateSelf(view.camX, view.camY).scaleSelf(scale, scale));
      ctx.globalAlpha = (0.06 + 0.06 * view.intensity) * (0.85 + 0.15 * Math.sin(time * 0.8)) * level;
      ctx.fillStyle = pattern;
      ctx.fillRect(0, 0, view.width, view.height);
    }
    ctx.globalCompositeOperation = "lighter";
    const width = HEX_SIDE * 3 * scale;
    const height = HEX_HALF * 3 * scale;
    for (const cell of cells) {
      const t = cell.age / cell.life;
      const alpha = t < 0.15 ? t / 0.15 : ((1 - t) / 0.85) ** 1.5;
      if (alpha <= 0) continue;
      const x = view.camX + cell.col * HEX_SIDE * 1.5 * scale;
      const y = view.camY + (cell.row * HEX_HALF * 2 + (cell.col & 1 ? HEX_HALF : 0)) * scale;
      ctx.globalAlpha = alpha * 0.6 * level;
      ctx.drawImage(lit[cell.sprite], x - width / 2, y - height / 2, width, height);
    }
    ctx.globalAlpha = 0.55 * level;
    ctx.drawImage(scan, 0, scanY(time, view) - 70, view.width, 70);
    for (const mote of motes) {
      ctx.globalAlpha = (0.35 + 0.35 * Math.sin(time * 2 + mote.phase)) * level;
      ctx.fillStyle = `rgb(${mote.violet ? HOLO_VIOLET : HOLO_CYAN})`;
      ctx.fillRect(mote.x, mote.y, 2, 2);
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      cap = particleCount(70, view, 8);
      cells.length = 0;
      // A fresh grid (and a still frame) starts with a few cells already glowing.
      for (let i = 0; i < cap / 2; i++) light(between(0, view.width), between(0, view.height), view, between(0.3, 1.2));
      const count = particleCount(80, view, 8);
      motes.length = 0;
      for (let i = 0; i < count; i++) {
        motes.push({ x: between(0, view.width), y: between(0, view.height), speed: between(10, 30), phase: between(0, 6), violet: Math.random() < 0.3 });
      }
    },
    frame(ctx, time, dt, view) {
      for (let i = cells.length - 1; i >= 0; i--) {
        cells[i].age += dt;
        if (cells[i].age >= cells[i].life) cells.splice(i, 1);
      }
      // The scan line lights cells as it passes, a few others light up anywhere.
      spawnDebt += dt * (4 + view.intensity * 10) * Math.min(1.6, view.width / 1920 + 0.2);
      const y = scanY(time, view);
      while (spawnDebt >= 1) {
        spawnDebt -= 1;
        if (Math.random() < 0.75) light(between(0, view.width), y - between(0, 20), view);
        else light(between(0, view.width), between(0, view.height), view);
      }
      for (const mote of motes) {
        mote.y -= mote.speed * dt;
        if (mote.y < -2) {
          mote.y = view.height + 2;
          mote.x = between(0, view.width);
        }
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, SCAN_PERIOD * 0.4, view);
    },
  };
}

/** @type {Record<string, import("./common.js").EffectDef>} */
export const WONDERS = {
  aurora: {
    label: "effect.aurora",
    group: "sky",
    resolution: 0.5,
    tint: (intensity, layer) => `rgba(6, 14, 32, ${(layer === "above" ? 0.04 + intensity * 0.08 : 0.1 + intensity * 0.14).toFixed(3)})`,
    create: aurora,
  },
  blossoms: {
    label: "effect.blossoms",
    group: "nature",
    create: blossoms,
  },
  underwater: {
    label: "effect.underwater",
    group: "water",
    resolution: 0.75,
    tint: (intensity, layer) => `rgba(8, 70, 96, ${(layer === "above" ? 0.06 + intensity * 0.12 : 0.14 + intensity * 0.18).toFixed(3)})`,
    create: underwater,
  },
  arcane: {
    label: "effect.arcane",
    group: "magic",
    create: arcane,
  },
  hologram: {
    label: "effect.hologram",
    group: "tech",
    resolution: 0.75,
    tint: (intensity) => `rgba(0, 24, 40, ${(0.04 + intensity * 0.08).toFixed(3)})`,
    create: hologram,
  },
};

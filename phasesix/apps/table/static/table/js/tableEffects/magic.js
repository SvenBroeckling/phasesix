// @ts-check
/**
 * Atmospheres over the table: mystic glow, embers and ash, falling leaves, fireflies and a
 * starfield. Glowing particles are stamped from small pre-rendered sprites, added up with
 * the "lighter" blend.
 */
import { between, particleCount, softSprite, stamp, wrap } from "./common.js";

/** @typedef {import("./common.js").TableEffect} TableEffect */
/** @typedef {import("./common.js").EffectView} EffectView */

/**
 * Pulsing coloured motes drifting upwards under a faint aurora.
 * @returns {TableEffect}
 */
function glow() {
  const sprites = ["168, 120, 255", "90, 220, 210", "120, 170, 255"].map((rgb) => softSprite(24, rgb, 0.15));
  /** @type {{x: number, y: number, r: number, speed: number, phase: number, sprite: number}[]} */
  const motes = [];
  /** @type {CanvasGradient | null} */
  let aurora = null;
  let auroraHeight = 0;
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    if (!aurora || auroraHeight !== view.height) {
      aurora = ctx.createLinearGradient(0, 0, 0, view.height * 0.6);
      aurora.addColorStop(0, "rgba(120, 80, 220, 1)");
      aurora.addColorStop(0.5, "rgba(60, 190, 190, 0.45)");
      aurora.addColorStop(1, "rgba(60, 190, 190, 0)");
      auroraHeight = view.height;
    }
    ctx.globalAlpha = (0.06 + 0.05 * Math.sin(time * 0.5)) * (0.5 + view.intensity / 2);
    ctx.fillStyle = aurora;
    ctx.fillRect(0, 0, view.width, view.height * 0.6);
    ctx.globalCompositeOperation = "lighter";
    for (const mote of motes) {
      ctx.globalAlpha = 0.25 + 0.35 * (0.5 + 0.5 * Math.sin(time * 1.3 + mote.phase));
      const x = mote.x + Math.sin(time * 0.4 + mote.phase) * 18 + view.camX * 0.02;
      stamp(ctx, sprites[mote.sprite], x, mote.y, mote.r);
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(90, view, 10);
      motes.length = Math.min(motes.length, count);
      while (motes.length < count) {
        motes.push({
          x: between(0, view.width),
          y: between(0, view.height),
          r: between(6, 18),
          speed: between(8, 24),
          phase: between(0, Math.PI * 2),
          sprite: Math.floor(Math.random() * sprites.length),
        });
      }
    },
    frame(ctx, time, dt, view) {
      for (const mote of motes) {
        mote.y -= mote.speed * dt;
        if (mote.y < -20) {
          mote.y = view.height + 20;
          mote.x = between(0, view.width);
        }
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

/**
 * Sparks rising and flickering out, grey ash drifting down.
 * @returns {TableEffect}
 */
function embers() {
  const spark = softSprite(12, "255, 140, 50", 0.25);
  /** @type {{x: number, y: number, r: number, speed: number, life: number, phase: number}[]} */
  const sparks = [];
  /** @type {{x: number, y: number, r: number, speed: number, phase: number}[]} */
  const ash = [];
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    ctx.fillStyle = "rgba(150, 145, 140, 0.55)";
    ctx.beginPath();
    for (const flake of ash) {
      const x = flake.x + Math.sin(time * 0.6 + flake.phase) * 14;
      ctx.rect(x, flake.y, flake.r, flake.r);
    }
    ctx.fill();
    ctx.globalCompositeOperation = "lighter";
    for (const ember of sparks) {
      const fade = Math.min(1, ember.life * 1.5) * (0.6 + 0.4 * Math.sin(time * 9 + ember.phase));
      ctx.globalAlpha = Math.max(0, fade);
      stamp(ctx, spark, ember.x + Math.sin(time * 1.7 + ember.phase) * 10, ember.y, ember.r);
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };
  /** @param {EffectView} view */
  const newSpark = (view) => ({
    x: between(0, view.width),
    y: between(view.height * 0.4, view.height + 20),
    r: between(2.5, 6),
    speed: between(40, 110),
    life: between(1.5, 4),
    phase: between(0, Math.PI * 2),
  });
  return {
    resize(view) {
      const count = particleCount(140, view, 12);
      sparks.length = Math.min(sparks.length, count);
      while (sparks.length < count) sparks.push(newSpark(view));
      const ashCount = particleCount(60, view, 6);
      ash.length = Math.min(ash.length, ashCount);
      while (ash.length < ashCount) {
        ash.push({ x: between(0, view.width), y: between(0, view.height), r: between(1, 2.5), speed: between(10, 30), phase: between(0, 6) });
      }
    },
    frame(ctx, time, dt, view) {
      for (let i = 0; i < sparks.length; i++) {
        const ember = sparks[i];
        ember.y -= ember.speed * dt;
        ember.life -= dt;
        if (ember.life <= 0 || ember.y < -10) sparks[i] = newSpark(view);
      }
      for (const flake of ash) {
        flake.y += flake.speed * dt;
        if (flake.y > view.height) {
          flake.y = -3;
          flake.x = between(0, view.width);
        }
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

const LEAF_COLORS = ["#b5651d", "#d2a03a", "#8f3b1b", "#a8742a", "#6f7d2c"];

/**
 * Autumn leaves tumbling down.
 * @returns {TableEffect}
 */
function leaves() {
  /** @type {{x: number, y: number, size: number, speed: number, spin: number, angle: number, phase: number, color: string}[]} */
  const items = [];
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   */
  const draw = (ctx, time) => {
    // The context's own transform carries the pixel ratio: each leaf starts from it.
    const base = ctx.getTransform();
    ctx.globalAlpha = 0.85;
    for (const leaf of items) {
      const x = leaf.x + Math.sin(time * 0.9 + leaf.phase) * 30;
      const flip = Math.cos(time * 1.6 + leaf.phase);
      ctx.setTransform(base);
      ctx.translate(x, leaf.y);
      ctx.rotate(leaf.angle);
      ctx.scale(1, 0.35 + 0.65 * Math.abs(flip));
      ctx.fillStyle = leaf.color;
      ctx.beginPath();
      ctx.moveTo(-leaf.size, 0);
      ctx.quadraticCurveTo(0, -leaf.size * 0.55, leaf.size, 0);
      ctx.quadraticCurveTo(0, leaf.size * 0.55, -leaf.size, 0);
      ctx.fill();
    }
    ctx.setTransform(base);
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(80, view, 8);
      items.length = Math.min(items.length, count);
      while (items.length < count) {
        items.push({
          x: between(0, view.width),
          y: between(-view.height, view.height),
          size: between(9, 17),
          speed: between(35, 80),
          spin: between(-1.5, 1.5),
          angle: between(0, Math.PI * 2),
          phase: between(0, Math.PI * 2),
          color: LEAF_COLORS[Math.floor(Math.random() * LEAF_COLORS.length)],
        });
      }
    },
    frame(ctx, time, dt, view) {
      for (const leaf of items) {
        leaf.y += leaf.speed * dt;
        leaf.x += 14 * dt;
        leaf.angle += leaf.spin * dt;
        if (leaf.y > view.height + 20) {
          leaf.y = -20;
          leaf.x = between(0, view.width);
        }
        leaf.x = wrap(leaf.x, view.width);
      }
      draw(ctx, time);
    },
    still(ctx) {
      draw(ctx, 0);
    },
  };
}

/**
 * Yellow-green lights wandering and blinking slowly.
 * @returns {TableEffect}
 */
function fireflies() {
  const light = softSprite(16, "200, 255, 110", 0.2);
  /** @type {{x: number, y: number, vx: number, vy: number, phase: number, rate: number}[]} */
  const flies = [];
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   */
  const draw = (ctx, time) => {
    ctx.globalCompositeOperation = "lighter";
    for (const fly of flies) {
      const blink = Math.max(0, Math.sin(time * fly.rate + fly.phase));
      if (blink < 0.05) continue;
      ctx.globalAlpha = blink;
      stamp(ctx, light, fly.x, fly.y, 6 + blink * 10);
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(100, view, 12);
      flies.length = Math.min(flies.length, count);
      while (flies.length < count) {
        flies.push({
          x: between(0, view.width),
          y: between(0, view.height),
          vx: between(-20, 20),
          vy: between(-12, 12),
          phase: between(0, Math.PI * 2),
          rate: between(0.6, 1.4),
        });
      }
    },
    frame(ctx, time, dt, view) {
      for (const fly of flies) {
        // A gentle random walk.
        fly.vx = Math.max(-28, Math.min(28, fly.vx + between(-30, 30) * dt));
        fly.vy = Math.max(-20, Math.min(20, fly.vy + between(-30, 30) * dt));
        fly.x = wrap(fly.x + fly.vx * dt, view.width);
        fly.y = wrap(fly.y + fly.vy * dt, view.height);
      }
      draw(ctx, time);
    },
    still(ctx) {
      draw(ctx, 0.9);
    },
  };
}

/**
 * A dark veil with twinkling stars and now and then a shooting star.
 * @returns {TableEffect}
 */
function starfield() {
  /** @type {{x: number, y: number, r: number, phase: number, rate: number}[]} */
  const stars = [];
  let nextShot = between(3, 6);
  /** @type {{x: number, y: number, vx: number, vy: number, start: number} | null} */
  let shot = null;
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    // Stars in three brightness groups twinkling in turn; small axis-aligned squares.
    ctx.fillStyle = "rgb(235, 240, 255)";
    for (let level = 0; level < 3; level++) {
      ctx.globalAlpha = 0.35 + 0.3 * (0.5 + 0.5 * Math.sin(time * (0.7 + level * 0.4) + level * 2));
      for (let i = level; i < stars.length; i += 3) {
        const star = stars[i];
        ctx.fillRect(wrap(star.x + view.camX * 0.03, view.width), wrap(star.y + view.camY * 0.03, view.height), star.r, star.r);
      }
    }
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(240, view, 30);
      stars.length = Math.min(stars.length, count);
      while (stars.length < count) {
        stars.push({ x: between(0, view.width), y: between(0, view.height), r: Math.random() < 0.15 ? 2 : 1.2, phase: between(0, 6), rate: between(0.5, 2) });
      }
    },
    frame(ctx, time, dt, view) {
      for (const star of stars) star.x = wrap(star.x + 3 * dt, view.width);
      draw(ctx, time, view);
      if (!shot && time >= nextShot) {
        shot = { x: between(view.width * 0.1, view.width * 0.7), y: between(0, view.height * 0.4), vx: between(500, 800), vy: between(180, 320), start: time };
        nextShot = time + between(6, 12);
      }
      if (shot) {
        const age = time - shot.start;
        if (age > 0.9) {
          shot = null;
          return;
        }
        const x = shot.x + shot.vx * age;
        const y = shot.y + shot.vy * age;
        const gradient = ctx.createLinearGradient(x, y, x - shot.vx * 0.12, y - shot.vy * 0.12);
        gradient.addColorStop(0, `rgba(255, 255, 255, ${(0.9 * (1 - age / 0.9)).toFixed(3)})`);
        gradient.addColorStop(1, "rgba(255, 255, 255, 0)");
        ctx.strokeStyle = gradient;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x - shot.vx * 0.12, y - shot.vy * 0.12);
        ctx.stroke();
      }
    },
    still(ctx, view) {
      draw(ctx, 1, view);
    },
  };
}

/** @type {Record<string, import("./common.js").EffectDef>} */
export const MAGIC = {
  glow: {
    label: "effect.glow",
    group: "magic",
    resolution: 0.75,
    create: glow,
  },
  embers: {
    label: "effect.embers",
    group: "magic",
    create: embers,
  },
  leaves: {
    label: "effect.leaves",
    group: "nature",
    create: leaves,
  },
  fireflies: {
    label: "effect.fireflies",
    group: "nature",
    create: fireflies,
  },
  starfield: {
    label: "effect.starfield",
    group: "sky",
    tint: (intensity) => `rgba(4, 6, 20, ${(0.12 + intensity * 0.14).toFixed(3)})`,
    create: starfield,
  },
};

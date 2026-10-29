// @ts-check
/**
 * Weather over the table: rain, thunderstorm, snowfall, fog and sandstorm.
 */
import { between, particleCount, softSprite, stamp, streakSprite, wrap } from "./common.js";

/** @typedef {import("./common.js").TableEffect} TableEffect */
/** @typedef {import("./common.js").EffectView} EffectView */

/**
 * Lightning: at most two short pulses, then at least four seconds of dark, so there are never
 * more than three flashes in any second (WCAG 2.3.1). Each pulse lifts the screen by at most
 * a quarter of white and fades over a fifth of a second.
 */
const FLASH_GAP = [4, 9];
const FLASH_PULSES = [0, 0.18];
const FLASH_FADE = 0.2;
const FLASH_ALPHA = 0.22;

/**
 * Slanted streaks falling fast; two depths (far ones shorter and dimmer). Each drop is a
 * pre-rendered streak: blitting it is far cheaper than stroking hundreds of lines.
 * @param {{base: number, rgb: string}} options
 * @returns {TableEffect}
 */
function rainField({ base, rgb }) {
  const slant = 0.2;
  const near = streakSprite(26, 1.4, rgb, slant);
  const far = streakSprite(14, 1, rgb, slant);
  /** @type {{x: number, y: number, speed: number, near: boolean}[]} */
  const drops = [];
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {EffectView} view
   */
  const draw = (ctx, view) => {
    for (const [sprite, isNear, alpha] of /** @type {const} */ ([[far, false, 0.32], [near, true, 0.6]])) {
      ctx.globalAlpha = alpha * (0.5 + view.intensity / 2);
      for (const drop of drops) {
        if (drop.near === isNear) ctx.drawImage(sprite, drop.x, drop.y);
      }
    }
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(base, view, 20);
      drops.length = Math.min(drops.length, count);
      while (drops.length < count) {
        const isNear = Math.random() < 0.35;
        drops.push({
          x: between(0, view.width + view.height * slant),
          y: between(-view.height, view.height),
          speed: isNear ? between(1100, 1400) : between(700, 950),
          near: isNear,
        });
      }
    },
    frame(ctx, _time, dt, view) {
      const span = view.width + view.height * slant;
      for (const drop of drops) {
        drop.y += drop.speed * dt;
        drop.x -= drop.speed * dt * slant;
        if (drop.y > view.height) {
          drop.y = between(-60, -30);
          drop.x = between(0, span);
        } else if (drop.x < -30) {
          drop.x += span;
        }
      }
      draw(ctx, view);
    },
    still: draw,
  };
}

/** @returns {TableEffect} */
function rain() {
  return rainField({ base: 420, rgb: "185, 205, 235" });
}

/**
 * Heavy rain under a dark sky with lightning.
 * @returns {TableEffect}
 */
function thunderstorm() {
  const field = rainField({ base: 560, rgb: "170, 190, 225" });
  let nextFlash = between(1.5, 3);
  let flashAt = -100;
  /** @type {number[][]} */
  let bolt = [];

  /** @param {EffectView} view */
  const makeBolt = (view) => {
    let x = between(view.width * 0.15, view.width * 0.85);
    let y = 0;
    const points = [[x, y]];
    const end = between(view.height * 0.35, view.height * 0.7);
    while (y < end) {
      y += between(18, 46);
      x += between(-28, 28);
      points.push([x, y]);
    }
    return points;
  };

  return {
    resize: field.resize,
    still: field.still,
    frame(ctx, time, dt, view) {
      field.frame(ctx, time, dt, view);
      if (time >= nextFlash) {
        flashAt = time;
        nextFlash = time + between(FLASH_GAP[0], FLASH_GAP[1]);
        bolt = makeBolt(view);
      }
      const since = time - flashAt;
      let light = 0;
      for (const start of FLASH_PULSES) {
        const t = since - start;
        if (t >= 0 && t < FLASH_FADE) light = Math.max(light, 1 - t / FLASH_FADE);
      }
      if (light <= 0) return;
      ctx.fillStyle = `rgba(215, 225, 255, ${(FLASH_ALPHA * light * (0.6 + view.intensity * 0.4)).toFixed(3)})`;
      ctx.fillRect(0, 0, view.width, view.height);
      ctx.beginPath();
      ctx.moveTo(bolt[0][0], bolt[0][1]);
      for (const [x, y] of bolt) ctx.lineTo(x, y);
      ctx.strokeStyle = `rgba(200, 215, 255, ${(0.35 * light).toFixed(3)})`;
      ctx.lineWidth = 7;
      ctx.stroke();
      ctx.strokeStyle = `rgba(250, 252, 255, ${(0.9 * light).toFixed(3)})`;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    },
  };
}

/** @returns {TableEffect} */
function snow() {
  // Three flake sizes, pre-rendered; a flake picks the nearest.
  const sizes = [1.2, 2, 3.2];
  const sprites = sizes.map((radius) => softSprite(radius * 2, "245, 248, 255", 0.45));
  /** @type {{x: number, y: number, size: number, speed: number, phase: number, sway: number}[]} */
  const flakes = [];
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    ctx.globalAlpha = 0.6 + view.intensity * 0.35;
    for (const flake of flakes) {
      const x = flake.x + Math.sin(time * 0.8 + flake.phase) * flake.sway;
      stamp(ctx, sprites[flake.size], x, flake.y, sizes[flake.size] * 2);
    }
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(260, view, 15);
      flakes.length = Math.min(flakes.length, count);
      while (flakes.length < count) {
        const size = Math.floor(Math.random() * sizes.length);
        flakes.push({
          x: between(0, view.width),
          y: between(0, view.height),
          size,
          speed: 18 + sizes[size] * 22,
          phase: between(0, Math.PI * 2),
          sway: between(6, 22),
        });
      }
    },
    frame(ctx, time, dt, view) {
      for (const flake of flakes) {
        flake.y += flake.speed * dt;
        flake.x += 8 * dt;
        if (flake.y > view.height + 8) {
          flake.y = -8;
          flake.x = between(0, view.width);
        }
        flake.x = wrap(flake.x, view.width);
      }
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

/**
 * Large soft puffs drifting sideways, slightly shifted against the camera.
 * @param {{rgb: string, base: number, speed: [number, number], alpha: [number, number]}} options
 * @returns {TableEffect}
 */
function puffs({ rgb, base, speed, alpha }) {
  const sprite = softSprite(64, rgb, 0.2);
  /** @type {{x: number, y: number, r: number, speed: number, alpha: number, phase: number}[]} */
  const items = [];
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} time
   * @param {EffectView} view
   */
  const draw = (ctx, time, view) => {
    const span = view.width + 800;
    for (const puff of items) {
      const x = wrap(puff.x + view.camX * 0.04, span) - 400;
      const y = puff.y + Math.sin(time * 0.15 + puff.phase) * 20 + view.camY * 0.04;
      ctx.globalAlpha = puff.alpha * (0.4 + view.intensity * 0.6);
      stamp(ctx, sprite, x, y, puff.r);
    }
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      const count = particleCount(base, view, 5);
      items.length = Math.min(items.length, count);
      while (items.length < count) {
        items.push({
          x: between(0, view.width + 800),
          y: between(-100, view.height + 100),
          r: between(260, 620),
          speed: between(speed[0], speed[1]),
          alpha: between(alpha[0], alpha[1]),
          phase: between(0, Math.PI * 2),
        });
      }
    },
    frame(ctx, time, dt, view) {
      for (const puff of items) puff.x += puff.speed * dt;
      draw(ctx, time, view);
    },
    still(ctx, view) {
      draw(ctx, 0, view);
    },
  };
}

/** @returns {TableEffect} */
function fog() {
  return puffs({ rgb: "200, 208, 218", base: 18, speed: [8, 22], alpha: [0.16, 0.32] });
}

/**
 * A dusty tint, driven dust clouds and fast grains.
 * @returns {TableEffect}
 */
function sandstorm() {
  const dust = puffs({ rgb: "196, 156, 98", base: 10, speed: [140, 220], alpha: [0.14, 0.26] });
  const grain = streakSprite(16, 1, "230, 200, 150", 0.06, true);
  /** @type {{x: number, y: number, len: number, speed: number}[]} */
  const grains = [];
  /**
   * @param {CanvasRenderingContext2D} ctx
   * @param {EffectView} view
   */
  const drawGrains = (ctx, view) => {
    ctx.globalAlpha = 0.4 + view.intensity * 0.2;
    for (const item of grains) ctx.drawImage(grain, item.x, item.y);
    ctx.globalAlpha = 1;
  };
  return {
    resize(view) {
      dust.resize(view);
      const count = particleCount(320, view, 20);
      grains.length = Math.min(grains.length, count);
      while (grains.length < count) {
        grains.push({ x: between(0, view.width), y: between(0, view.height), len: between(6, 22), speed: between(500, 900) });
      }
    },
    frame(ctx, time, dt, view) {
      dust.frame(ctx, time, dt, view);
      for (const grain of grains) {
        grain.x += grain.speed * dt;
        grain.y += grain.speed * dt * 0.06;
        if (grain.x > view.width) {
          grain.x = -grain.len;
          grain.y = between(0, view.height);
        }
      }
      drawGrains(ctx, view);
    },
    still(ctx, view) {
      dust.still(ctx, view);
      drawGrains(ctx, view);
    },
  };
}

/** @type {Record<string, import("./common.js").EffectDef>} */
export const WEATHER = {
  rain: {
    label: "effect.rain",
    group: "weather",
    create: rain,
  },
  thunderstorm: {
    label: "effect.thunderstorm",
    group: "weather",
    tint: (intensity) => `rgba(8, 12, 28, ${(0.12 + intensity * 0.12).toFixed(3)})`,
    create: thunderstorm,
  },
  snow: {
    label: "effect.snow",
    group: "weather",
    create: snow,
  },
  fog: {
    label: "effect.fog",
    group: "weather",
    resolution: 0.5,
    fps: 30,
    create: fog,
  },
  sandstorm: {
    label: "effect.sandstorm",
    group: "weather",
    resolution: 0.75,
    tint: (intensity) => `rgba(150, 110, 60, ${(0.08 + intensity * 0.1).toFixed(3)})`,
    create: sandstorm,
  },
};

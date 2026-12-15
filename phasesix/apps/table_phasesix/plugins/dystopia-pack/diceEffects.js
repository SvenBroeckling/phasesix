// @ts-check
/**
 * The pack's dice effects: a pulse that shorts everything out, pages going up in flames, a
 * searchlight, a lost signal and bursting neon tubes. Each plays within 1.5 s on small elements of
 * the dice layer that animate transform and opacity only, styled inline. With reduced effects each
 * shows a still picture of itself that fades in and out. Nothing flashes more than twice.
 */

/**
 * What the core hands an effect (`DiceEffects.js`).
 * @typedef {{event: string, layer: HTMLElement, shakeTarget: HTMLElement, x: number, y: number,
 *   size: number, color: string, tinted: boolean, reduced: boolean,
 *   glowDie: (intensity: number, ms: number) => void}} EffectContext
 */

/** Every effect is over by then, its delays included. */
const LIMIT_MS = 1500;

/**
 * An element of `width` × `height` px centred at an offset from the die's centre.
 * @param {EffectContext} context
 * @param {number} width
 * @param {number} height
 * @param {Partial<CSSStyleDeclaration>} [style]
 * @param {number} [dx]
 * @param {number} [dy]
 */
function part(context, width, height, style = {}, dx = 0, dy = 0) {
  const element = document.createElement("div");
  element.className = "dice-fx";
  element.dataset.event = context.event;
  Object.assign(element.style, {
    position: "absolute",
    pointerEvents: "none",
    left: `${(context.x + dx - width / 2).toFixed(1)}px`,
    top: `${(context.y + dy - height / 2).toFixed(1)}px`,
    width: `${width.toFixed(1)}px`,
    height: `${height.toFixed(1)}px`,
    ...style,
  });
  context.layer.append(element);
  return element;
}

/**
 * An SVG of `size` px round the die on a 100 × 100 grid.
 * @param {EffectContext} context
 * @param {number} size
 * @param {string} body
 * @param {number} [dx]
 * @param {number} [dy]
 */
function drawing(context, size, body, dx = 0, dy = 0) {
  const element = part(context, size, size, {}, dx, dy);
  element.innerHTML = `<svg viewBox="0 0 100 100" width="100%" height="100%" overflow="visible" aria-hidden="true">${body}</svg>`;
  return element;
}

/**
 * Play keyframes once and take the element away.
 * @param {Element} element
 * @param {Keyframe[]} keyframes
 * @param {number} duration  ms
 * @param {number} [delay]  ms
 * @param {string} [easing]
 */
function play(element, keyframes, duration, delay = 0, easing = "ease-out") {
  const gone = () => element.remove();
  element.animate(keyframes, { duration: Math.min(duration, LIMIT_MS - delay), delay, easing, fill: "backwards" }).finished.then(gone, gone);
}

/**
 * The still picture of reduced effects: fade in, hold, fade out.
 * @param {Element} element
 */
function still(element) {
  play(element, [{ opacity: 0 }, { opacity: 1, offset: 0.15 }, { opacity: 1, offset: 0.7 }, { opacity: 0 }], 1400);
}

/** @param {number} min @param {number} max */
function between(min, max) {
  return min + Math.random() * (max - min);
}

/** @param {number} value */
function px(value) {
  return `${value.toFixed(1)}px`;
}

/** Counts the SVG gradients, so that dice playing at once never share an id. */
let gradients = 0;

/* ---- EMP ------------------------------------------------------------------------------------ */

/**
 * A spark's jagged line from `from` to `to` (radii on the 100 grid) at `angle`.
 * @param {number} angle
 * @param {number} from
 * @param {number} to
 */
function arc(angle, from, to) {
  const steps = 6;
  let d = "";
  for (let step = 0; step <= steps; step++) {
    const radius = from + ((to - from) * step) / steps;
    const turn = angle + (step && step < steps ? between(-0.16, 0.16) : 0);
    d += `${step ? "L" : "M"}${(50 + Math.cos(turn) * radius).toFixed(1)} ${(50 + Math.sin(turn) * radius).toFixed(1)}`;
  }
  return d;
}

/** @param {EffectContext} context @param {number} count */
function arcs(context, count) {
  const hue = context.tinted ? context.color : "#6fd8ff";
  const d = Array.from({ length: count }, (_, index) => arc((index / count) * Math.PI * 2 + between(0, 0.4), 20, between(38, 48))).join("");
  return (
    `<path d="${d}" fill="none" stroke="${hue}" stroke-opacity="0.45" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>` +
    `<path d="${d}" fill="none" stroke="#f2fdff" stroke-width="1" stroke-linejoin="round"/>`
  );
}

/** @param {EffectContext} context */
function pulseRing(context) {
  const hue = context.tinted ? context.color : "#6fd8ff";
  return (
    `<circle cx="50" cy="50" r="46" fill="none" stroke="${hue}" stroke-opacity="0.35" stroke-width="7"/>` +
    '<circle cx="50" cy="50" r="46" fill="none" stroke="#eafcff" stroke-width="1.4"/>' +
    `<circle cx="50" cy="50" r="39" fill="none" stroke="${hue}" stroke-width="1" stroke-dasharray="7 4 1.5 4"/>`
  );
}

/** @param {EffectContext} context */
function emp(context) {
  const { size } = context;
  // The charge: rings drawn into the die.
  for (let index = 0; index < 2; index++) {
    play(drawing(context, size * 2.6, pulseRing(context)), [
      { opacity: 0, transform: "scale(1.1) rotate(0deg)" },
      { opacity: 0.8, offset: 0.5 },
      { opacity: 0, transform: "scale(0.25) rotate(-50deg)" },
    ], 360, index * 110, "ease-in");
  }
  // The pulse, a little flattened like a wave over the table, and a second one behind it.
  for (const [delay, reach] of [[440, 1.25], [560, 1]]) {
    play(drawing(context, size * 4.4, pulseRing(context)), [
      { opacity: 1, transform: "scale(0.14)" },
      { opacity: 0.9, offset: 0.4 },
      { opacity: 0, transform: `scale(${reach})` },
    ], 720, delay, "cubic-bezier(0.1, 0.7, 0.3, 1)");
  }
  // Sparks crawl over the die while the charge runs off: three sets, one after the other.
  for (let index = 0; index < 3; index++) {
    play(drawing(context, size * 2.7, arcs(context, 7)), [
      { opacity: 0, transform: `scale(0.8) rotate(${index * 20}deg)` },
      { opacity: 1, offset: 0.25 },
      { opacity: 0, transform: `scale(1.12) rotate(${index * 20 + 9}deg)` },
    ], 420, 440 + index * 260);
  }
  // Bits of whatever was switched on.
  for (let index = 0; index < 10; index++) {
    const angle = (index / 10) * Math.PI * 2 + between(0, 0.5);
    const reach = size * between(1, 1.8);
    const bit = part(context, size * 0.09, size * 0.045, { background: "#d9f6ff", boxShadow: `0 0 ${px(size * 0.08)} ${context.color}` });
    play(bit, [
      { opacity: 1, transform: "translate(0, 0)" },
      { opacity: 0, transform: `translate(${px(Math.cos(angle) * reach)}, ${px(Math.sin(angle) * reach)}) rotate(${Math.round(between(-200, 200))}deg)` },
    ], between(450, 750), 450);
  }
}

/** @param {EffectContext} context */
function empStill(context) {
  still(drawing(context, context.size * 2.9, pulseRing(context)));
  still(drawing(context, context.size * 2.5, arcs(context, 8)));
}

/* ---- Flashover ------------------------------------------------------------------------------ */

/**
 * A printed page whose lower edge is burning.
 * @param {number} burnt  0…1, how much of it is gone
 */
function page(burnt) {
  const id = `dp-fx-page-${(gradients += 1)}`;
  const edge = 92 - burnt * 46;
  const teeth = Array.from({ length: 8 }, (_, index) => `L${(82 - index * 9.1).toFixed(1)} ${(edge + (index % 2 ? -5 : 4) * between(0.5, 1.3)).toFixed(1)}`).join("");
  const lines = Array.from({ length: 6 }, (_, index) => `M26 ${18 + index * 8}H${Math.round(between(56, 75))}`).join("");
  return (
    `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f5ead0"/><stop offset="0.6" stop-color="#dcc08a"/>` +
    '<stop offset="0.86" stop-color="#6b3a16"/><stop offset="1" stop-color="#170c06"/></linearGradient></defs>' +
    `<path d="M18 6H82${teeth}L18 ${edge.toFixed(1)}Z" fill="url(#${id})" stroke="#ff8a2a" stroke-opacity="0.75" stroke-width="1.6"/>` +
    `<path d="${lines}" stroke="#4a3722" stroke-opacity="0.65" stroke-width="2.2"/>`
  );
}

/** @param {EffectContext} context */
function flame(context) {
  const id = `dp-fx-flame-${(gradients += 1)}`;
  const outer = context.tinted ? context.color : "#ff6a14";
  return (
    `<defs><linearGradient id="${id}" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#fff3bf"/><stop offset="0.35" stop-color="#ffc23c"/>` +
    `<stop offset="0.75" stop-color="${outer}"/><stop offset="1" stop-color="${outer}" stop-opacity="0"/></linearGradient></defs>` +
    `<path fill="url(#${id})" d="M50 98C26 98 18 80 26 62C31 51 42 45 40 24C54 33 58 45 57 54C62 50 63 43 62 36C76 50 82 64 78 78C74 91 64 98 50 98Z"/>`
  );
}

/** @param {EffectContext} context */
function flashover(context) {
  const { size } = context;
  const glow = context.tinted ? context.color : "#ff8a2a";
  const heat = part(context, size * 3.2, size * 3.2, { borderRadius: "50%", background: `radial-gradient(circle, ${glow} 0, transparent 66%)` });
  play(heat, [{ opacity: 0, transform: "scale(0.5)" }, { opacity: 0.6, transform: "scale(1)", offset: 0.35 }, { opacity: 0, transform: "scale(1.15)" }], 1100);
  // Tongues of fire round the die, rising one after another.
  for (let index = 0; index < 7; index++) {
    const dx = ((index - 3) / 3) * size * 0.75;
    const high = size * between(1.1, 1.6) * (1 - Math.abs(index - 3) * 0.1);
    const tongue = drawing(context, high, flame(context), dx, -high * 0.24);
    tongue.style.transformOrigin = "50% 98%";
    play(tongue, [
      { opacity: 0, transform: "scale(0.6, 0.15)" },
      { opacity: 0.95, transform: "scale(1, 1.05) skewX(-4deg)", offset: 0.3 },
      { opacity: 0.85, transform: "scale(0.9, 1.2) skewX(5deg)", offset: 0.6 },
      { opacity: 0, transform: "translateY(-18%) scale(0.5, 1.3)" },
    ], between(750, 950), Math.abs(index - 3) * 70);
  }
  // The pages the heat lifts, turning over as they burn.
  for (let index = 0; index < 7; index++) {
    const from = ((index - 3) / 3) * size * 0.5;
    const drift = from * between(1.4, 2.6) + between(-0.3, 0.3) * size;
    const rise = size * between(1.5, 2.5);
    const turn = between(-70, 70);
    const sheet = drawing(context, size * between(0.62, 0.8), page(between(0.1, 0.8)), from, 0);
    play(sheet, [
      { opacity: 0, transform: "translate(0, 0) rotate(0deg) scale(0.6, 0.4)" },
      { opacity: 1, transform: `translate(${px(drift * 0.4)}, ${px(-rise * 0.5)}) rotate(${(turn * 0.4).toFixed(0)}deg) scale(1, 0.75)`, offset: 0.3 },
      { opacity: 1, transform: `translate(${px(drift * 0.75)}, ${px(-rise * 0.85)}) rotate(${(turn * 0.8).toFixed(0)}deg) scale(0.85, -0.5)`, offset: 0.65 },
      { opacity: 0, transform: `translate(${px(drift)}, ${px(-rise)}) rotate(${turn.toFixed(0)}deg) scale(0.4, 0.35)` },
    ], between(1000, 1250), index * 35, "cubic-bezier(0.2, 0.6, 0.5, 1)");
  }
  // Ash and sparks.
  for (let index = 0; index < 14; index++) {
    const spark = index % 3 !== 0;
    const dot = size * between(0.035, 0.07);
    const fleck = part(context, dot, dot, spark
      ? { borderRadius: "50%", background: "#ffe08a", boxShadow: `0 0 ${px(dot * 1.6)} ${glow}` }
      : { background: "#3a332f", borderRadius: "30% 60%" }, between(-0.7, 0.7) * size, 0);
    play(fleck, [
      { opacity: 1, transform: "translate(0, 0)" },
      { opacity: 1, transform: `translate(${px(between(-0.4, 0.4) * size)}, ${px(-size * between(0.8, 1.3))}) rotate(120deg)`, offset: 0.55 },
      { opacity: 0, transform: `translate(${px(between(-0.8, 0.8) * size)}, ${px(-size * between(1.6, 2.4))}) rotate(260deg)` },
    ], between(800, 1150), between(80, 320));
  }
}

/** @param {EffectContext} context */
function flashoverStill(context) {
  const { size } = context;
  for (let index = 0; index < 5; index++) still(drawing(context, size * (1.35 - Math.abs(index - 2) * 0.12), flame(context), (index - 2) * size * 0.42, -size * 0.3));
  for (const [dx, dy, turn, burnt] of [[-1.1, -0.9, -24, 0.3], [0.2, -1.45, 10, 0.6], [1.15, -0.8, 32, 0.45]]) {
    const sheet = drawing(context, size * 0.7, page(burnt), dx * size, dy * size);
    sheet.style.transform = `rotate(${turn}deg)`;
    still(sheet);
  }
}

/* ---- Searchlight ---------------------------------------------------------------------------- */

/** The beam from above, its foot at the box's bottom centre. @param {string} tone */
function beam(tone) {
  const id = `dp-fx-beam-${(gradients += 1)}`;
  return (
    `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${tone}" stop-opacity="0"/>` +
    `<stop offset="0.35" stop-color="${tone}" stop-opacity="0.28"/><stop offset="1" stop-color="${tone}" stop-opacity="0.62"/></linearGradient></defs>` +
    `<path d="M47 0H53L72 94C64 99 36 99 28 94Z" fill="url(#${id})"/>`
  );
}

/** The pool of light on the table, with the lamp's rim. @param {EffectContext} context @param {string} tone */
function pool(context, tone) {
  return part(context, context.size * 2.1, context.size * 1.9, {
    borderRadius: "50%",
    background: `radial-gradient(closest-side, color-mix(in srgb, ${tone} 50%, transparent) 0, color-mix(in srgb, ${tone} 34%, transparent) 78%, ${tone} 90%, transparent 100%)`,
  });
}

/** The marks that close round what the light has found. @param {EffectContext} context */
function caught(context) {
  const corner = "M14 30V14H30M70 14H86V30M86 70V86H70M30 86H14V70";
  return drawing(context, context.size * 2.1,
    `<path d="${corner}" fill="none" stroke="rgba(0, 0, 0, 0.5)" stroke-width="6"/><path d="${corner}" fill="none" stroke="${context.color}" stroke-width="3.4"/>`);
}

/** @param {EffectContext} context */
function searchlight(context) {
  const { size } = context;
  const tone = context.tinted ? context.color : "#fff3c9";
  const high = size * 5;
  const side = Math.random() < 0.5 ? -1 : 1;
  // The beam swings over the table, passes the die, comes back and stays on it.
  const light = drawing(context, high, beam(tone), 0, -high * 0.46);
  light.style.transformOrigin = "50% 0";
  play(light, [
    { opacity: 0, transform: `rotate(${side * 30}deg)` },
    { opacity: 0.9, transform: `rotate(${side * 17}deg)`, offset: 0.16 },
    { opacity: 0.9, transform: `rotate(${side * -11}deg)`, offset: 0.42 },
    { opacity: 1, transform: "rotate(0deg)", offset: 0.6 },
    { opacity: 1, transform: "rotate(0deg)", offset: 0.84 },
    { opacity: 0, transform: "rotate(0deg)" },
  ], 1480, 0, "ease-in-out");
  const swing = high * 0.94;
  play(pool(context, tone), [
    { opacity: 0, transform: `translateX(${px(-side * swing * 0.5)})` },
    { opacity: 0.8, transform: `translateX(${px(-side * swing * 0.29)})`, offset: 0.16 },
    { opacity: 0.8, transform: `translateX(${px(side * swing * 0.19)})`, offset: 0.42 },
    { opacity: 1, transform: "translateX(0)", offset: 0.6 },
    { opacity: 1, transform: "translateX(0)", offset: 0.84 },
    { opacity: 0, transform: "translateX(0)" },
  ], 1480, 0, "ease-in-out");
  play(caught(context), [
    { opacity: 0, transform: "scale(1.7)" },
    { opacity: 1, transform: "scale(0.94)", offset: 0.4 },
    { opacity: 1, transform: "scale(1)", offset: 0.8 },
    { opacity: 0, transform: "scale(1)" },
  ], 640, 850);
}

/** @param {EffectContext} context */
function searchlightStill(context) {
  const tone = context.tinted ? context.color : "#fff3c9";
  const high = context.size * 5;
  still(drawing(context, high, beam(tone), 0, -high * 0.46));
  still(pool(context, tone));
  still(caught(context));
}

/* ---- Signal loss ---------------------------------------------------------------------------- */

/** The colours a picture falls apart into. */
const CHANNELS = ["#00e5ff", "#ff2bd0", "#f4ff5a"];

/**
 * Torn strips of a lost picture, each the width of the die or more.
 * @param {EffectContext} context
 * @returns {{element: HTMLElement, shift: number}[]}
 */
function strips(context) {
  const { size } = context;
  return Array.from({ length: 12 }, (_, index) => {
    const tone = context.tinted && index % 3 === 0 ? context.color : CHANNELS[index % 3];
    const high = size * between(0.04, 0.15);
    const wide = size * between(0.7, 1.7);
    const element = part(context, wide, high, {
      background: index % 4 === 3 ? `repeating-linear-gradient(90deg, ${tone} 0 3px, transparent 3px 7px)` : tone,
      mixBlendMode: "screen",
    }, between(-0.35, 0.35) * size, ((index - 5.5) / 5.5) * size * 0.85);
    return { element, shift: size * between(0.2, 0.6) * (index % 2 ? 1 : -1) };
  });
}

/**
 * Blocks of a broken picture round the die.
 * @param {EffectContext} context
 * @param {number} count
 */
function blocks(context, count) {
  const { size } = context;
  return Array.from({ length: count }, (_, index) => {
    const angle = (index / count) * Math.PI * 2 + between(0, 0.4);
    const reach = size * between(0.9, 1.5);
    const cell = size * 0.1 * (1 + (index % 3));
    return part(context, cell, size * 0.1, { background: index % 4 ? CHANNELS[index % 3] : "#f4f7ff" }, Math.cos(angle) * reach, Math.sin(angle) * reach);
  });
}

/** @param {EffectContext} context */
function glitchout(context) {
  // Every strip holds its place and jumps three times, about two and a half times a second.
  for (const { element, shift } of strips(context)) {
    const at = (/** @type {number} */ share) => `translateX(${px(shift * share)})`;
    play(element, [
      { opacity: 0, transform: at(0), easing: "steps(1, end)" },
      { opacity: 0.85, transform: at(1), offset: 0.05, easing: "steps(1, end)" },
      { opacity: 0.85, transform: at(-0.6), offset: 0.35, easing: "steps(1, end)" },
      { opacity: 0.6, transform: at(0.4), offset: 0.65 },
      { opacity: 0, transform: at(0.4) },
    ], between(1200, 1350), between(0, 120), "linear");
  }
  blocks(context, 14).forEach((block, index) => {
    const drop = context.size * between(0.1, 0.5);
    play(block, [
      { opacity: 0, transform: "translateY(0)", easing: "steps(1, end)" },
      { opacity: 1, transform: "translateY(0)", offset: 0.1, easing: "steps(3, end)" },
      { opacity: 0, transform: `translateY(${px(drop)})` },
    ], 900, 100 + (index % 5) * 100, "linear");
  });
  // A frame that loses its hold.
  const frame = drawing(context, context.size * 2.2,
    `<path d="M6 6H94V94H6Z" fill="none" stroke="${context.color}" stroke-width="2" stroke-dasharray="18 5 4 5"/><path d="M6 14H40M70 86H94" stroke="${context.color}" stroke-width="4"/>`);
  play(frame, [
    { opacity: 0, transform: "scale(0.9)" },
    { opacity: 0.9, transform: "scale(1)", offset: 0.15 },
    { opacity: 0.9, transform: "scale(1) skewX(0deg)", offset: 0.6 },
    { opacity: 0, transform: "scale(1.25, 0.04)" },
  ], 1300);
}

/** @param {EffectContext} context */
function glitchoutStill(context) {
  for (const { element, shift } of strips(context)) {
    element.style.transform = `translateX(${px(shift * 0.5)})`;
    still(element);
  }
  for (const block of blocks(context, 10)) still(block);
}

/* ---- Neon burst ----------------------------------------------------------------------------- */

/**
 * A shape bent from tube: its glow, the glass, the gas.
 * @param {string} d
 * @param {string} color
 * @param {number} [width]
 */
function tube(d, color, width = 2.6) {
  return (
    `<g fill="none" stroke-linejoin="round" stroke-linecap="round"><path d="${d}" stroke="${color}" stroke-opacity="0.28" stroke-width="${width * 3.4}"/>` +
    `<path d="${d}" stroke="${color}" stroke-width="${width}"/><path d="${d}" stroke="#ffffff" stroke-opacity="0.9" stroke-width="${width * 0.36}"/></g>`
  );
}

/** A star of `tips` points on the 100 grid. @param {number} tips @param {number} outer @param {number} inner */
function starPath(tips, outer, inner) {
  let d = "";
  for (let index = 0; index < tips * 2; index++) {
    const angle = -Math.PI / 2 + (index * Math.PI) / tips;
    const radius = index % 2 ? inner : outer;
    d += `${index ? "L" : "M"}${(50 + Math.cos(angle) * radius).toFixed(1)} ${(50 + Math.sin(angle) * radius).toFixed(1)}`;
  }
  return `${d}Z`;
}

/** The small signs that fly off. */
const SIGNS = ["M50 22L78 72H22Z", "M50 20V80M20 50H80", "M24 30L50 54L76 30M24 52L50 76L76 52", "M24 50a26 26 0 1 0 52 0a26 26 0 1 0-52 0Z", "M56 14L30 54H48L42 86L70 44H52Z"];

/** @param {EffectContext} context */
function burstColors(context) {
  return context.tinted ? [context.color, "#ffffff", context.color] : ["#ff2fb4", "#12d8f5", "#ffe14d"];
}

/** @param {EffectContext} context */
function neonburst(context) {
  const { size } = context;
  const colors = burstColors(context);
  // Three stars light up one inside the other and grow past each other.
  [[8, 46, 24], [8, 46, 30], [12, 46, 36]].forEach(([tips, outer, inner], index) => {
    play(drawing(context, size * (2 + index * 0.65), tube(starPath(tips, outer, inner), colors[index], 2.4 - index * 0.5)), [
      { opacity: 0, transform: `scale(0.25) rotate(${index * 11}deg)` },
      { opacity: 1, transform: `scale(0.95) rotate(${index * 11 + 6}deg)`, offset: 0.35 },
      { opacity: 1, transform: `scale(1.02) rotate(${index * 11 + 9}deg)`, offset: 0.65 },
      { opacity: 0, transform: `scale(1.3) rotate(${index * 11 + 14}deg)` },
    ], 1000, index * 130, "cubic-bezier(0.2, 0.7, 0.3, 1)");
  });
  // Signs thrown out of it.
  for (let index = 0; index < 10; index++) {
    const angle = (index / 10) * Math.PI * 2 + between(0, 0.4);
    const reach = size * between(1.3, 2.1);
    const sign = drawing(context, size * between(0.36, 0.52), tube(SIGNS[index % SIGNS.length], colors[index % 3], 6));
    const turn = Math.round(between(-50, 50));
    const to = `${px(Math.cos(angle) * reach)}, ${px(Math.sin(angle) * reach)}`;
    play(sign, [
      { opacity: 0, transform: "translate(0, 0) scale(0.2)" },
      { opacity: 1, transform: `translate(${px(Math.cos(angle) * reach * 0.8)}, ${px(Math.sin(angle) * reach * 0.8)}) rotate(${turn}deg) scale(1)`, offset: 0.45 },
      { opacity: 1, transform: `translate(${to}) rotate(${turn}deg) scale(1)`, offset: 0.75 },
      { opacity: 0, transform: `translate(${to}) rotate(${turn}deg) scale(0.85)` },
    ], 1100, 120 + index * 22, "cubic-bezier(0.15, 0.7, 0.3, 1)");
  }
}

/** @param {EffectContext} context */
function neonburstStill(context) {
  const colors = burstColors(context);
  still(drawing(context, context.size * 2.2, tube(starPath(8, 46, 30), colors[0], 2.4)));
  still(drawing(context, context.size * 2.9, tube(starPath(12, 46, 38), colors[1], 1.6)));
  for (let index = 0; index < 6; index++) {
    const angle = (index / 6) * Math.PI * 2 + 0.3;
    still(drawing(context, context.size * 0.42, tube(SIGNS[index % SIGNS.length], colors[index % 3], 6), Math.cos(angle) * context.size * 1.75, Math.sin(angle) * context.size * 1.75));
  }
}

/** @type {Record<string, (context: EffectContext) => void>} */
export const DICE_EFFECTS = {
  emp: (context) => {
    context.glowDie(1.3, 900);
    (context.reduced ? empStill : emp)(context);
  },
  flashover: (context) => {
    context.glowDie(1.3, 1000);
    (context.reduced ? flashoverStill : flashover)(context);
  },
  searchlight: (context) => {
    context.glowDie(0.9, 1400);
    (context.reduced ? searchlightStill : searchlight)(context);
  },
  glitchout: (context) => {
    context.glowDie(0.8, 900);
    (context.reduced ? glitchoutStill : glitchout)(context);
  },
  neonburst: (context) => {
    context.glowDie(1.3, 1000);
    (context.reduced ? neonburstStill : neonburst)(context);
  },
};

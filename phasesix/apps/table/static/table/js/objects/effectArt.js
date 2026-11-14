// @ts-check
import { SVG_NS } from "../svg.js";
import { MARKER_STYLES } from "./markerStyles.js";

/**
 * The art of an effect marker: an area effect that fills its parent box (`marker-effects.css`)
 * and scales with it. Each effect is a few layers of gradients or one small SVG; only their
 * `transform` and `opacity` animate (no per-frame JS, no animated filters). With reduced effects
 * the animations stop and every layer rests in a still pose that shows the whole effect.
 *
 * The marker's colour always comes from `--marker-color` on an ancestor (the marker object or a
 * picker swatch), never from the art itself: MarkerObject does not redraw on a colour change, it
 * only sets that variable. Fire, frost, poison, smoke, mist and clouds keep natural colours and
 * use it as a light accent only, and so do the whirlpool and the sea spray.
 */

/**
 * Per style: its layers as [class suffix, count]. Every layer gets `--i` (its index) and `--n`
 * (the count), which the stylesheet uses for delays and positions.
 * @type {Record<string, [string, number][]>}
 */
const LAYERS = {
  fire: [["glow", 1], ["flame", 5], ["core", 1], ["ember", 5]],
  light: [["halo", 1], ["core", 1], ["mote", 5]],
  smoke: [["haze", 1], ["puff", 6]],
  sparks: [["flash", 1], ["spark", 10]],
  "magic-circle": [["glow", 1]],
  mist: [["veil", 1], ["band", 4]],
  poison: [["pool", 1], ["haze", 1], ["bubble", 6]],
  frost: [["field", 1], ["glint", 6]],
  lightning: [["storm", 1], ["flash", 1]],
  portal: [["glow", 1], ["core", 1]],
  clouds: [["cloud", 4]],
  whirlpool: [["water", 1], ["eye", 1]],
  seaspray: [["surge", 1], ["foam", 3], ["drop", 9], ["mist", 1]],
};

/** Inline SVG drawn over the layers, in a 100×100 box that keeps its aspect ratio. */
const DRAWINGS = {
  "magic-circle": () => {
    const svg = svgRoot("table-effect__drawing", "xMidYMid meet");
    const outer = group("table-effect__ring table-effect__ring--outer");
    outer.append(
      circle(50, 50, 46, "table-effect__line table-effect__line--thick"),
      circle(50, 50, 41, "table-effect__line table-effect__line--runes"),
      circle(50, 50, 37, "table-effect__line"),
    );
    const inner = group("table-effect__ring table-effect__ring--inner");
    inner.append(
      // A six-pointed star: two triangles.
      polygon(triangle(50, 50, 34, 0), "table-effect__line"),
      polygon(triangle(50, 50, 34, 60), "table-effect__line"),
      circle(50, 50, 20, "table-effect__line table-effect__line--runes table-effect__line--small"),
      circle(50, 50, 14, "table-effect__line"),
    );
    svg.append(outer, inner);
    return svg;
  },
  frost: () => {
    const svg = svgRoot("table-effect__drawing", "xMidYMid meet");
    const crystals = group("table-effect__crystals");
    for (const [x, y, size, turn] of [[50, 50, 30, 0], [24, 30, 11, 15], [77, 34, 13, 40], [30, 74, 12, 25], [73, 72, 10, 5]]) {
      crystals.append(snowflake(x, y, size, turn));
    }
    svg.append(crystals);
    return svg;
  },
  whirlpool: () => {
    const svg = svgRoot("table-effect__drawing", "xMidYMid meet");
    // Streaks of foam curling into the eye, an outer and a faster inner set.
    for (const [className, arms, reach] of [["table-effect__swirl", 5, 47], ["table-effect__swirl table-effect__swirl--inner", 4, 30]]) {
      const swirl = group(className);
      for (let arm = 0; arm < arms; arm++) {
        const turn = (arm * 360) / arms + (className.includes("inner") ? 20 : 0);
        swirl.append(path(spiralArm(50, 50, reach, turn, 260), "table-effect__foam-line"));
      }
      svg.append(swirl);
    }
    return svg;
  },
  seaspray: () => {
    // A wave curling over and breaking against a low rock: the wave's body, its lighter face, the
    // foam lip along the crest and whitewater at the foot; the burst of spray is the layers.
    const svg = svgRoot("table-effect__drawing", "xMidYMax meet");
    svg.append(
      path("M0 92C16 90 28 84 37 73C45 63 50 47 60 40C68 34 79 37 80 46C80 52 74 55 70 51C65 47 61 53 63 61C65 70 72 77 82 82L86 92Z", "table-effect__wave"),
      path("M30 84C40 76 46 64 51 52C54 46 57 42 61 40C55 50 54 62 58 72C61 78 66 82 72 85Z", "table-effect__wave-face"),
      path("M40 70C47 58 52 46 60 40C68 34 79 37 80 46C80 52 74 55 70 51", "table-effect__lip"),
      path("M70 94C70 87 74 82 81 80C88 78 95 81 97 87C98 90 98 92 98 94Z", "table-effect__rock"),
      path("M73 86C76 82 80 81 84 81", "table-effect__rock-edge"),
      path("M2 93c6-3 11 0 17-2s10-2 16 0 11 1 17-1 10-2 16 0 9 1 14-1 8-2 14 1", "table-effect__lace"),
    );
    // Lifted off the bottom edge, so the scene ends in water, not in a cut.
    for (const part of svg.children) part.setAttribute("transform", "translate(0 -4)");
    return svg;
  },
  portal: () => {
    const svg = svgRoot("table-effect__drawing", "xMidYMid meet");
    // Two sets of spiral arms turning into the core, the inner one faster.
    for (const [className, arms, reach] of [["table-effect__spiral", 4, 44], ["table-effect__spiral table-effect__spiral--inner", 3, 28]]) {
      const spiral = group(className);
      for (let arm = 0; arm < arms; arm++) {
        const turn = (arm * 360) / arms;
        spiral.append(
          path(spiralArm(50, 50, reach, turn), "table-effect__arm table-effect__arm--soft"),
          path(spiralArm(50, 50, reach, turn), "table-effect__arm"),
        );
      }
      svg.append(spiral);
    }
    return svg;
  },
  lightning: () => {
    const svg = svgRoot("table-effect__drawing", "none");
    for (const [index, points] of [
      "52,2 44,30 56,34 40,62 50,66 36,98",
      "20,8 28,30 18,36 30,58 22,64 32,90",
      "82,6 72,28 84,34 68,56 78,62 64,94",
    ].entries()) {
      const bolt = group("table-effect__bolt");
      bolt.style.setProperty("--i", String(index));
      bolt.append(
        polyline(points, "table-effect__bolt-glow"),
        polyline(points, "table-effect__bolt-line"),
      );
      svg.append(bolt);
    }
    return svg;
  },
};

/** @type {Map<string, HTMLElement>} */
const templates = new Map();

/**
 * A new element for an effect style that fills its parent box. Unknown styles show a light.
 * @param {string} style  one of `MARKER_STYLES.effect`
 * @param {string} [_color]  the marker colour when the art is made; unused, the art tints itself
 *   through the inherited `--marker-color`
 * @returns {HTMLElement}
 */
export function effectArt(style, _color) {
  const id = MARKER_STYLES.effect.includes(style) ? style : "light";
  let template = templates.get(id);
  if (!template) {
    template = build(id);
    templates.set(id, template);
  }
  return /** @type {HTMLElement} */ (template.cloneNode(true));
}

/** @param {string} style */
function build(style) {
  const root = document.createElement("div");
  root.className = `table-effect table-effect--${style}`;
  root.dataset.effect = style;
  root.setAttribute("aria-hidden", "true");
  for (const [name, count] of LAYERS[style] || []) {
    for (let index = 0; index < count; index++) {
      const layer = document.createElement("span");
      layer.className = `table-effect__${name}`;
      layer.style.setProperty("--i", String(index));
      layer.style.setProperty("--n", String(count));
      root.append(layer);
    }
  }
  const drawing = DRAWINGS[/** @type {keyof typeof DRAWINGS} */ (style)];
  if (drawing) root.append(drawing());
  return root;
}

/** @param {string} className @param {string} aspect */
function svgRoot(className, aspect) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", aspect);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", className);
  return svg;
}

/** @param {string} className */
function group(className) {
  const element = document.createElementNS(SVG_NS, "g");
  element.setAttribute("class", className);
  return element;
}

/** @param {number} cx @param {number} cy @param {number} r @param {string} className */
function circle(cx, cy, r, className) {
  const element = document.createElementNS(SVG_NS, "circle");
  element.setAttribute("cx", String(cx));
  element.setAttribute("cy", String(cy));
  element.setAttribute("r", String(r));
  element.setAttribute("class", className);
  return element;
}

/** @param {string} points @param {string} className */
function polygon(points, className) {
  const element = document.createElementNS(SVG_NS, "polygon");
  element.setAttribute("points", points);
  element.setAttribute("class", className);
  return element;
}

/** @param {string} d @param {string} className */
function path(d, className) {
  const element = document.createElementNS(SVG_NS, "path");
  element.setAttribute("d", d);
  element.setAttribute("class", className);
  return element;
}

/**
 * One arm of a spiral: from `reach` out at angle `turn` (degrees) curling `sweep` degrees inward
 * to near the centre, as smooth line segments.
 * @param {number} cx @param {number} cy @param {number} reach @param {number} turn
 * @param {number} [sweep]
 */
function spiralArm(cx, cy, reach, turn, sweep = 200) {
  const steps = 12;
  let d = "";
  for (let step = 0; step <= steps; step++) {
    const along = step / steps;
    const radius = reach * (1 - along * 0.82);
    const angle = ((turn + along * sweep) * Math.PI) / 180;
    d += `${step ? "L" : "M"}${(cx + radius * Math.cos(angle)).toFixed(1)} ${(cy + radius * Math.sin(angle)).toFixed(1)}`;
  }
  return d;
}

/** @param {string} points @param {string} className */
function polyline(points, className) {
  const element = document.createElementNS(SVG_NS, "polyline");
  element.setAttribute("points", points);
  element.setAttribute("class", className);
  return element;
}

/**
 * The three corners of an equilateral triangle around (cx, cy), the first at `angle` degrees
 * (0: up), as SVG points.
 * @param {number} cx @param {number} cy @param {number} r @param {number} angle
 */
function triangle(cx, cy, r, angle) {
  return [0, 120, 240]
    .map((corner) => {
      const radians = ((angle + corner - 90) * Math.PI) / 180;
      return `${(cx + r * Math.cos(radians)).toFixed(1)},${(cy + r * Math.sin(radians)).toFixed(1)}`;
    })
    .join(" ");
}

/**
 * A six-armed ice crystal with side twigs.
 * @param {number} x @param {number} y @param {number} size @param {number} turn  degrees
 */
function snowflake(x, y, size, turn) {
  const flake = group("table-effect__flake");
  flake.setAttribute("transform", `translate(${x} ${y}) rotate(${turn})`);
  const arms = document.createElementNS(SVG_NS, "path");
  let d = "";
  for (let arm = 0; arm < 6; arm++) {
    const angle = (arm * Math.PI) / 3;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    const point = (/** @type {number} */ along, /** @type {number} */ across) =>
      `${(along * cos - across * sin).toFixed(2)} ${(along * sin + across * cos).toFixed(2)}`;
    d += `M0 0L${point(size, 0)}`;
    for (const at of [0.45, 0.7]) {
      const twig = size * (at === 0.45 ? 0.28 : 0.2);
      d += `M${point(size * at, 0)}L${point(size * at + twig * 0.7, twig)}`;
      d += `M${point(size * at, 0)}L${point(size * at + twig * 0.7, -twig)}`;
    }
  }
  arms.setAttribute("d", d);
  arms.setAttribute("class", "table-effect__flake-line");
  flake.append(arms);
  return flake;
}

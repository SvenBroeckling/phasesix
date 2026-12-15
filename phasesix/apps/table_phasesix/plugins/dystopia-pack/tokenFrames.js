// @ts-check
/**
 * The token frames: a neon sign, a tracking reticle, charred print, a barcode label and a chrome
 * implant. Each builder draws along the token's outline (`@taflor/api` `frames.token`), in a box
 * of 0 to 100 that the frame may leave by 14. The colours and the tempo are in `dystopia-a.css`.
 */
import { effects, frames } from "@taflor/api";

const { place, ring, trace } = frames.token;

/** @typedef {import("@taflor/api").TokenFrameOutline} Outline */
/** @typedef {import("@taflor/api").TokenFrameMarkup} FrameMarkup */

/**
 * Points round the whole outline, `[t, d]` each.
 * @param {number} count
 * @param {(index: number) => number} distance
 * @returns {[number, number][]}
 */
const round = (count, distance) => Array.from({ length: count }, (_, index) => [index / count, distance(index)]);

/** @param {string} cls @param {number} width @param {string} d @param {string} [extra] */
const line = (cls, width, d, extra = "") => `<path class="${cls}" fill="none" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" ${extra} d="${d}"/>`;

/**
 * A stretch of the outline as path data.
 * @param {Outline} o
 * @param {number} from  0..1, clockwise from the top middle; may run past 1
 * @param {number} to
 * @param {number} d
 */
function stretch(o, from, to, d) {
  const steps = Math.max(4, Math.ceil((to - from) * 120));
  return trace(o, Array.from({ length: steps + 1 }, (_, i) => /** @type {[number, number]} */ ([(from + ((to - from) * i) / steps + 1) % 1, d])));
}

/** @type {Record<string, (o: Outline) => FrameMarkup>} */
export const TOKEN_FRAMES = {
  neonsign(o) {
    // Like a bar's sign: a tube in three pieces round the token, a second one in scallops outside
    // it, black caps on the ends and clips on the backing board.
    const pieces = [[0.04, 0.3], [0.37, 0.63], [0.7, 0.96]];
    const tube = pieces.map(([from, to]) => stretch(o, from, to, 2.2)).join("");
    const scallops = o.count(11, 7, 12);
    const wave = `${trace(o, round(scallops * 8, (i) => 7.2 + Math.abs(Math.sin((i / 8) * Math.PI)) * 4.6))}Z`;
    const caps = pieces.flat().map((t) => o.at(t, 2.2));
    const base =
      ring(o, 4.6, "tf-sb", 11) +
      ring(o, 10.2, "tf-sd", 0.5, 'stroke-opacity="0.8"') +
      line("tf-se", 2, wave) +
      line("tf-sc", 0.7, wave) +
      line("tf-sa", 2.6, tube) +
      line("tf-sc", 0.9, tube) +
      place(caps, '<rect class="tf-fb tf-sd" stroke-width="0.35" x="-1.5" y="-1.9" width="3" height="3.8" rx="0.7"/>') +
      place(o.spots(scallops, 7), '<rect class="tf-fd" x="-0.5" y="-1.6" width="1" height="3.2" rx="0.4"/>');
    const anim = line("tf-se", 6.5, wave, 'stroke-opacity="0.34"') + line("tf-sa", 8, tube, 'stroke-opacity="0.38"');
    return { base, anim, motion: "pulse" };
  },

  tracked(o) {
    // A targeting reticle: a fine scale, four heavy brackets, pointers inwards and the number the
    // system has given the token, on top because the token's name lies below. The outer scale turns.
    const number = o.at(0, 5.2);
    const brackets = [0.125, 0.375, 0.625, 0.875].map((t) => stretch(o, t - 0.055, t + 0.055, 6.4)).join("");
    const length = o.length(3);
    const base =
      ring(o, 1, "tf-sb", 2.4) +
      ring(o, 1, "tf-sa", 0.9) +
      ring(o, 3.4, "tf-sa", 1.9, `stroke-dasharray="0.45 ${((length / 72) - 0.45).toFixed(3)}" stroke-opacity="0.75"`) +
      line("tf-sb", 4.2, brackets) +
      line("tf-sa", 2.4, brackets) +
      place([o.at(0.25, 5), o.at(0.5, 5), o.at(0.75, 5)], '<path class="tf-fa tf-sb" stroke-width="0.5" d="M0 5.6L-2.5-1.6H2.5Z"/>') +
      `<g transform="translate(${number.x} ${number.y})"><rect class="tf-fb tf-sa" stroke-width="0.7" x="-15" y="-4" width="30" height="8" rx="0.8"/>` +
      '<text class="tf-fa" font-family="ui-monospace, \'DejaVu Sans Mono\', \'Courier New\', monospace" font-weight="700" font-size="6" textLength="26" lengthAdjust="spacingAndGlyphs" text-anchor="middle" y="2.1">ID 40-17</text></g>';
    const anim =
      ring(o, 10.6, "tf-se", 1.1, 'pathLength="100" stroke-dasharray="11 14"') +
      ring(o, 12.4, "tf-se", 1, 'pathLength="100" stroke-dasharray="1 24" stroke-dashoffset="-5"');
    return { base, anim, motion: "spin" };
  },

  charred(o) {
    // A strip of printed page round the token, burnt off outside: paper, print, char, embers.
    const random = effects.seeded(19);
    const count = 84;
    const depth = Array.from({ length: count }, (_, i) => 6.6 + Math.sin(i * 0.45) * 1.5 + Math.sin(i * 1.3 + 2) * 1 + (random() - 0.5) * 2.6);
    /** @param {number} less */
    const edge = (less) => `${trace(o, round(count, (i) => Math.max(1.4, depth[i] - less)))}Z`;
    const inner = `${trace(o, round(count, () => -0.6))}Z`;
    const body = `<path class="tf-fb" fill-rule="evenodd" d="${edge(0)}${inner}"/><path class="tf-fd" fill-rule="evenodd" d="${edge(1.7)}${inner}"/><path class="tf-fa" fill-rule="evenodd" d="${edge(3)}${inner}"/>`;
    const print = [0.9, 2.5]
      .map((d, row) => ring(o, d, "tf-sb", 0.55, `stroke-dasharray="${row ? "3 0.8 1.6 0.9 4.2 0.8 2.2 1" : "2 0.8 3.6 0.9 1.4 0.8 2.8 0.9"}" stroke-opacity="0.65"`))
      .join("");
    const flake = '<path class="tf-fb" d="M-1.3 0L-0.2-1L1.3-0.4L0.5 0.9Z"/>';
    const base = body + print + place(o.spots(9, 11.4, 0.3), flake, (i) => i * 67);
    const embers = edge(0.6);
    const anim =
      line("tf-se", 3, embers, 'stroke-dasharray="17 8 6 22" stroke-opacity="0.35"') +
      line("tf-se", 1.2, embers, 'stroke-dasharray="17 8 6 22"') +
      line("tf-sc", 0.45, embers, 'stroke-dasharray="17 8 6 22"');
    return { base, anim, motion: "flicker" };
  },

  barcode(o) {
    // A sticker wound round the token: bars of four widths, broken by a strip with digits on top
    // (the token's name lies below), and the red line of a scanner that runs round.
    const random = effects.seeded(41);
    let bars = "";
    const length = o.length(5);
    for (let at = 0.085; at < 0.915; ) {
      const width = [0.7, 0.7, 1.4, 2.2, 2.9][Math.floor(random() * 5)];
      const spot = o.at(at + width / 2 / length, 5);
      bars += `<rect class="tf-fb" transform="translate(${spot.x.toFixed(2)} ${spot.y.toFixed(2)}) rotate(${spot.a.toFixed(2)})" x="${-width / 2}" y="-3.9" width="${width}" height="7.8"/>`;
      at += (width + 0.8 + random() * 1.5) / length;
    }
    const digits = [..."8306117"];
    const number = digits
      .map((digit, i) => {
        const spot = o.at((1 + (i - (digits.length - 1) / 2) * (4.9 / length)) % 1, 5);
        return `<text class="tf-fb" font-family="ui-monospace, 'DejaVu Sans Mono', 'Courier New', monospace" font-weight="700" font-size="7" text-anchor="middle" transform="translate(${spot.x.toFixed(2)} ${spot.y.toFixed(2)}) rotate(${spot.a.toFixed(2)})" y="2.4">${digit}</text>`;
      })
      .join("");
    const base = ring(o, 5, "tf-sb", 11.6) + ring(o, 5, "tf-sa", 10.6) + ring(o, -0.2, "tf-sd", 1) + ring(o, 10.6, "tf-sd", 0.7) + bars + number;
    const anim =
      ring(o, 5, "tf-se", 11.4, 'pathLength="200" stroke-dasharray="6 194" stroke-opacity="0.3"') +
      ring(o, 5, "tf-se", 11.4, 'pathLength="200" stroke-dasharray="1.2 198.8" stroke-dashoffset="-2.4"');
    return { base, anim, motion: "spin" };
  },

  implant(o) {
    // Chrome set into the skin: plates with a seam between them, screws, a data port and a row of
    // small lights that come and go.
    const plates = 6;
    // In shares of each ring's own length, so the seams of all rings line up.
    const dash = `pathLength="${plates * 100}" stroke-dasharray="98.6 1.4" stroke-dashoffset="-0.7"`;
    const screw = '<circle class="tf-fd tf-sb" stroke-width="0.35" r="1.5"/><path class="tf-sb" fill="none" stroke-width="0.5" d="M-0.9-0.6L0.9 0.6"/>';
    const port =
      '<rect class="tf-fb tf-sd" stroke-width="0.6" x="-5.4" y="-3" width="10.8" height="6" rx="1.4"/>' +
      [-3.2, 0, 3.2].map((x) => `<rect class="tf-fd" x="${x - 0.8}" y="-1.5" width="1.6" height="3" rx="0.3"/>`).join("");
    const led = (/** @type {boolean} */ lit) => (/** @type {number} */ index) =>
      lit ? `<circle class="tf-fe" r="3.2" fill-opacity="0.35"/><circle class="${index % 3 === 1 ? "tf-fc" : "tf-fe"}" r="1.55"/>` : '<circle class="tf-fb" r="2.1"/>';
    const lights = [0.295, 0.335, 0.375, 0.625, 0.665, 0.705].map((t) => o.at(t, 4.4));
    const base =
      ring(o, 4.2, "tf-sb", 10) +
      ring(o, 4.2, "tf-sd", 8.4, dash) +
      ring(o, 5.6, "tf-sa", 4.4, dash) +
      ring(o, 6.6, "tf-sc", 1.2, dash) +
      ring(o, 1.4, "tf-sc", 0.45, `${dash} stroke-opacity="0.7"`) +
      ring(o, -0.4, "tf-sb", 1) +
      place(o.spots(plates, 4.4, 0.5), screw, (i) => i * 47) +
      place(lights, led(false)) +
      place([o.at(0, 4.6)], port);
    return { base, anim: place(lights, led(true)), motion: "pulse" };
  },
};

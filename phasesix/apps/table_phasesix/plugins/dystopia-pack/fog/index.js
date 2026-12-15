// @ts-check
/**
 * The fog styles: city smog, a redacted file, ashfall, a city in a blackout and a firewall. A
 * style's base is painted at about one pixel per mask sample, too coarse for fine lines, so each
 * puts its drawing into a `still` layer as well and the base carries its colours.
 */
import { ashfall } from "./ashfall.js";
import { blackout } from "./blackout.js";
import { citysmog } from "./citysmog.js";
import { firewall } from "./firewall.js";
import { redacted } from "./redacted.js";
import { tile } from "./textures.js";

/** @typedef {import("./textures.js").FogStyle} FogStyle */
/** @typedef {import("./textures.js").FogLayer} FogLayer */

/**
 * A layer whose tile the core draws as a copy of the plugin's tile under the same key: a base
 * paints some of its layers' tiles too, so each is generated once. One key is one picture.
 * @param {FogLayer} layer
 * @returns {FogLayer}
 */
export const sharedTile = (layer) => ({
  ...layer,
  draw: (/** @type {CanvasRenderingContext2D} */ ctx, /** @type {number} */ size) => {
    const canvas = tile(layer.texture, size, layer.draw);
    if (canvas.width === size) ctx.drawImage(canvas, 0, 0, size, size);
    else layer.draw(ctx, size);
  },
});

/** The styles as their modules define them. @type {Record<string, FogStyle>} */
export const SOURCES = { citysmog, redacted, ashfall, blackout, firewall };

/** The styles by name; `main.js` adds the label. @type {Record<string, FogStyle>} */
export const FOG_STYLES = Object.fromEntries(
  Object.entries(SOURCES).map(([name, style]) => [name, { ...style, layers: style.layers?.map(sharedTile) }]),
);

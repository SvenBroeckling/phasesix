// @ts-check
import { markerArt } from "./markerStyles.js";

/**
 * The art of an effect marker: an element that fills its parent box (`MarkerObject` sizes the
 * box). This stub shows the old symbol; the area effects replace it.
 * @param {string} style  an effect style of `MARKER_STYLES.effect`
 * @param {string} _color  the marker's colour when the art is made; later colour changes only
 *   set `--marker-color` on the box (MarkerObject does not redraw), so live tints use that
 * @returns {Element}
 */
export function effectArt(style, _color) {
  return markerArt("effect", style);
}

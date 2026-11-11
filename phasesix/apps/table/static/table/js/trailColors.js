// @ts-check
/** Only the user-selectable hex and automatic `userColor()` HSL forms may reach CSS. */
const HEX = /^#[0-9a-f]{6}$/i;
// automaticColor() rounds a hue in [0, 360), so 360 itself can occur.
const AUTOMATIC_HSL = /^hsl\((?:[0-9]|[1-9][0-9]|[12][0-9][0-9]|3[0-5][0-9]|360) 85% 62%\)$/;

/** @param {unknown} color @returns {color is string} */
export function isTrailPlayerColor(color) {
  return typeof color === "string" && (HEX.test(color) || AUTOMATIC_HSL.test(color));
}

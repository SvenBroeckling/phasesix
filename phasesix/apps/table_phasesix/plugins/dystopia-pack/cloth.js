// @ts-check
/**
 * The pack's table cloths: seamless tiles in white with alpha, which the core fills with the cloth's
 * colour. `size` is the tile in world px, `detail` the size of its features, which decides when the
 * pattern fades as the table zooms out.
 */

/** @type {Record<string, {tile: string, size: [number, number], detail: number}>} */
export const CLOTH = {
  wetasphalt: { tile: "tiles/wetasphalt.svg", size: [384, 384], detail: 96 },
  floorplate: { tile: "tiles/floorplate.svg", size: [192, 192], detail: 32 },
  ministryconcrete: { tile: "tiles/ministryconcrete.svg", size: [320, 320], detail: 160 },
  arcology: { tile: "tiles/arcology.svg", size: [320, 320], detail: 64 },
  mainboard: { tile: "tiles/mainboard.svg", size: [256, 256], detail: 64 },
};

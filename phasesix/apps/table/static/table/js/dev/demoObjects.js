// @ts-check
/** Demo content for dev.html: inline SVG artwork, so the harness needs no files. */

/** @typedef {import("../types.js").ObjectData} ObjectData */

/** @param {string} svg */
function svgUrl(svg) {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

/** A small dungeon battlemap with a 64px grid. */
function battlemap() {
  const cell = 64;
  const rooms = [
    [1, 1, 6, 5],
    [9, 2, 5, 4],
    [3, 8, 8, 5],
    [6, 5, 2, 3],
    [12, 6, 2, 4],
  ];
  const floor = rooms
    .map(([x, y, w, h]) => `<rect x="${x * cell}" y="${y * cell}" width="${w * cell}" height="${h * cell}"/>`)
    .join("");
  const width = 16 * cell;
  const height = 14 * cell;
  return svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
  <defs>
    <pattern id="g" width="${cell}" height="${cell}" patternUnits="userSpaceOnUse">
      <path d="M${cell} 0H0V${cell}" fill="none" stroke="#000" stroke-opacity=".28"/>
    </pattern>
    <radialGradient id="l" cx="50%" cy="50%" r="60%">
      <stop offset="0" stop-color="#ffcf8a" stop-opacity=".22"/><stop offset="1" stop-color="#000" stop-opacity=".25"/>
    </radialGradient>
    <filter id="n"><feTurbulence baseFrequency=".9" numOctaves="2" seed="4"/><feColorMatrix values="0 0 0 0 .5 0 0 0 0 .45 0 0 0 0 .4 0 0 0 .18 0"/><feComposite in2="SourceGraphic" operator="in"/></filter>
  </defs>
  <rect width="100%" height="100%" fill="#1b1a19"/>
  <g fill="#6d655b" stroke="#2a2420" stroke-width="10">${floor}</g>
  <g fill="#6d655b">${floor}</g>
  <rect width="100%" height="100%" fill="#6d655b" filter="url(#n)"/>
  <rect width="100%" height="100%" fill="url(#g)"/>
  <rect width="100%" height="100%" fill="url(#l)"/>
  <circle cx="${7 * cell}" cy="${10.5 * cell}" r="26" fill="#2b5d7a" stroke="#1d3c4f" stroke-width="6"/>
  <rect x="${10 * cell}" y="${3 * cell}" width="${cell * 2}" height="${cell}" fill="#4a3424" stroke="#2a1d14" stroke-width="4"/>
</svg>`);
}

/**
 * A round portrait-ish token.
 * @param {string} hue
 * @param {string} glyph
 */
function portrait(hue, glyph) {
  return svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256">
  <defs><radialGradient id="b" cx="40%" cy="35%"><stop offset="0" stop-color="${hue}"/><stop offset="1" stop-color="#111"/></radialGradient></defs>
  <rect width="256" height="256" fill="url(#b)"/>
  <text x="128" y="160" font-size="120" text-anchor="middle" fill="#fff" fill-opacity=".85" font-family="serif">${glyph}</text>
</svg>`);
}

/** @returns {Partial<ObjectData>[]} */
export function demoObjects() {
  return [
    { kind: "map", name: "Crypt", layer: "map", locked: true, url: battlemap(), x: -512, y: -448, width: 1024, height: 896, z: 0 },
    { kind: "image", name: "The Warden", url: portrait("#7a4b2b", "W"), x: 600, y: -380, width: 220, height: 220, rotation: -6, z: 1 },
    { kind: "image", name: "Ashen Hound", url: portrait("#3b5b7a", "H"), x: 640, y: -90, width: 160, height: 160, rotation: 4, z: 2, controlled_by: [2] },
    {
      kind: "note",
      name: "Clue",
      x: -880,
      y: -300,
      width: 260,
      height: 200,
      rotation: -3,
      z: 3,
      data: { text: "The bell in the north hall rings only when someone lies.\n\n(double click to edit)" },
    },
    { kind: "note", name: "Secret", hidden: true, x: -860, y: 0, width: 220, height: 140, rotation: 2, z: 4, data: { text: "GM only: the warden is the bell." } },
    { kind: "token", name: "Unknown kind", layer: "tokens", x: 150, y: 150, width: 96, height: 96, z: 5 },
  ];
}

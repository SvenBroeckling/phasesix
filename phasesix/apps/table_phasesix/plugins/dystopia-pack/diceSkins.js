// @ts-check
/**
 * The pack's dice skins with their painters: a neon sign on a wet wall, poured concrete, a burnt
 * book, chrome, a two-coloured capsule and a phosphor display. Everything is drawn on the face's
 * canvas, so no picture files are needed. `main.js` adds each skin's label and group.
 */

/** @typedef {CanvasRenderingContext2D} Ctx */
/** @typedef {() => number} Random */

/** The faces of the numerals; every system has one of each list. */
const BOOK = 'Georgia, "Times New Roman", "DejaVu Serif", serif';
const BLOCK = '"Arial Black", "Helvetica Neue", Arial, "DejaVu Sans", sans-serif';

/**
 * @param {Ctx} context
 * @param {number} size
 * @param {string} family
 * @param {number} [scale]  of the face
 */
function numeralFont(context, size, family, scale = 0.56) {
  context.font = `bold ${Math.round(size * scale)}px ${family}`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.lineJoin = "round";
}

/**
 * @param {Ctx} context
 * @param {number} size
 * @param {string} from
 * @param {string} to
 */
function wash(context, size, from, to) {
  const base = context.createLinearGradient(0, 0, size, size);
  base.addColorStop(0, from);
  base.addColorStop(1, to);
  context.fillStyle = base;
  context.fillRect(0, 0, size, size);
}

/**
 * Soft round clouds of one colour.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 * @param {{count: number, rgb: string, alpha: [number, number], radius: [number, number]}} options
 */
function clouds(context, size, random, { count, rgb, alpha, radius }) {
  for (let i = 0; i < count; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (radius[0] + random() * (radius[1] - radius[0]));
    const cloud = context.createRadialGradient(x, y, 0, x, y, r);
    cloud.addColorStop(0, `rgba(${rgb}, ${alpha[0] + random() * (alpha[1] - alpha[0])})`);
    cloud.addColorStop(1, `rgba(${rgb}, 0)`);
    context.fillStyle = cloud;
    context.fillRect(0, 0, size, size);
  }
}

/**
 * Fine grain all over.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 * @param {string} rgb
 * @param {number} alpha  the strongest grain's
 * @param {number} [count]
 */
function grain(context, size, random, rgb, alpha, count = size * 3) {
  for (let i = 0; i < count; i++) {
    context.fillStyle = `rgba(${rgb}, ${(random() * alpha).toFixed(3)})`;
    context.fillRect(random() * size, random() * size, 1 + random() * 1.5, 1 + random() * 1.5);
  }
}

/**
 * A soft patch behind the numeral, so the material's pattern never crosses it.
 * @param {Ctx} context
 * @param {number} size
 * @param {string} rgb
 * @param {number} alpha
 */
function quietMiddle(context, size, rgb, alpha) {
  const patch = context.createRadialGradient(size / 2, size / 2, size * 0.12, size / 2, size / 2, size * 0.38);
  patch.addColorStop(0, `rgba(${rgb}, ${alpha})`);
  patch.addColorStop(1, `rgba(${rgb}, 0)`);
  context.fillStyle = patch;
  context.fillRect(0, 0, size, size);
}

/* ---- Neon sign ------------------------------------------------------------------------------ */

/**
 * A tube of light along the current path: its glow, the coloured glass and the white-hot gas.
 * @param {Ctx} context
 * @param {number} width
 * @param {string} color
 */
function strokeTube(context, width, color) {
  context.lineCap = "round";
  context.lineJoin = "round";
  context.save();
  context.shadowColor = color;
  context.shadowBlur = width * 3.2;
  context.strokeStyle = color;
  context.lineWidth = width;
  context.stroke();
  context.stroke();
  context.restore();
  context.strokeStyle = "rgba(255, 255, 255, 0.92)";
  context.lineWidth = width * 0.36;
  context.stroke();
}

/**
 * A wet brick wall at night with a bent tube running round it, cyan on one side and magenta on
 * the other, held by clips.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 */
function paintNeonSign(context, size, random) {
  wash(context, size, "#1a1430", "#0b0a1a");
  const rows = 9;
  const high = size / rows;
  const wide = size / 4;
  for (let row = 0; row < rows; row++) {
    for (let column = -1; column < 5; column++) {
      const x = column * wide + (row % 2 ? wide / 2 : 0);
      const tone = 26 + random() * 16;
      context.fillStyle = `rgb(${Math.round(tone * 1.15)}, ${Math.round(tone * 0.9)}, ${Math.round(tone * 1.7)})`;
      context.fillRect(x + size * 0.006, row * high + size * 0.006, wide - size * 0.012, high - size * 0.012);
      // Rain on the brick's upper edge.
      context.fillStyle = `rgba(150, 190, 255, ${(0.04 + random() * 0.1).toFixed(3)})`;
      context.fillRect(x + size * 0.01, row * high + size * 0.006, wide - size * 0.02, size * 0.006);
    }
  }
  // What the tubes throw on the wall.
  for (const [x, rgb] of /** @type {[number, string][]} */ ([[0, "0, 220, 255"], [size, "255, 40, 190"]])) {
    const light = context.createRadialGradient(x, size / 2, 0, x, size / 2, size * 0.75);
    light.addColorStop(0, `rgba(${rgb}, 0.42)`);
    light.addColorStop(1, `rgba(${rgb}, 0)`);
    context.fillStyle = light;
    context.fillRect(0, 0, size, size);
  }
  quietMiddle(context, size, "10, 8, 24", 0.75);
  const near = size * 0.095;
  const far = size - near;
  const bend = size * 0.1;
  const tube = size * 0.02;
  // Two bent tubes; their ends leave a gap at the top and the bottom.
  context.beginPath();
  context.moveTo(size * 0.44, near);
  context.lineTo(near + bend, near);
  context.quadraticCurveTo(near, near, near, near + bend);
  context.lineTo(near, far - bend);
  context.quadraticCurveTo(near, far, near + bend, far);
  context.lineTo(size * 0.6, far);
  strokeTube(context, tube, "#12d8f5");
  context.beginPath();
  context.moveTo(size * 0.54, near);
  context.lineTo(far - bend, near);
  context.quadraticCurveTo(far, near, far, near + bend);
  context.lineTo(far, far - bend);
  context.quadraticCurveTo(far, far, far - bend, far);
  context.lineTo(size * 0.7, far);
  strokeTube(context, tube, "#ff2fb4");
  // The clips that hold them.
  for (const [x, y] of [[near, size * 0.34], [near, size * 0.7], [far, size * 0.3], [far, size * 0.66]]) {
    context.fillStyle = "#3b3a4c";
    context.fillRect(x - size * 0.022, y - size * 0.01, size * 0.044, size * 0.02);
    context.fillStyle = "rgba(220, 230, 255, 0.5)";
    context.fillRect(x - size * 0.022, y - size * 0.01, size * 0.044, size * 0.005);
  }
}

/** The glow of each numeral colour. @type {Record<string, string>} */
const TUBE_GLOW = { "#ffd3f1": "#ff2fb4", "#ccfaff": "#12d8f5" };

/**
 * The numeral as a bent tube: an outline of light round a dark middle.
 * @param {Ctx} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function tubeNumeral(context, size, text, color) {
  numeralFont(context, size, BLOCK, 0.54);
  const x = size / 2;
  const y = size * 0.53;
  const glow = TUBE_GLOW[color] || color;
  context.shadowColor = glow;
  context.shadowBlur = size * 0.07;
  context.strokeStyle = glow;
  context.lineWidth = size * 0.05;
  context.strokeText(text, x, y);
  context.shadowBlur = size * 0.02;
  context.strokeStyle = color;
  context.lineWidth = size * 0.022;
  context.strokeText(text, x, y);
}

/* ---- Ministry: poured concrete -------------------------------------------------------------- */

/**
 * Board-marked concrete: the planks of the formwork, pores, plugged tie holes out at the corners,
 * water stains and a band of signal red along one edge with a serial plate's dots.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 */
function paintConcrete(context, size, random) {
  wash(context, size, "#c4c1b9", "#a8a59c");
  clouds(context, size, random, { count: 9, rgb: "112, 108, 98", alpha: [0.08, 0.2], radius: [0.12, 0.34] });
  clouds(context, size, random, { count: 5, rgb: "228, 226, 218", alpha: [0.1, 0.24], radius: [0.1, 0.26] });
  const planks = 6;
  for (let plank = 0; plank < planks; plank++) {
    const x = (plank * size) / planks;
    context.fillStyle = `rgba(80, 76, 68, ${(random() * 0.1).toFixed(3)})`;
    context.fillRect(x, 0, size / planks, size);
    context.fillStyle = "rgba(60, 57, 50, 0.4)";
    context.fillRect(x, 0, Math.max(1, size * 0.005), size);
    context.fillStyle = "rgba(240, 238, 230, 0.35)";
    context.fillRect(x + size * 0.006, 0, Math.max(1, size * 0.004), size);
  }
  grain(context, size, random, "50, 48, 42", 0.22);
  // Pores.
  for (let i = 0; i < 26; i++) {
    const x = random() * size;
    const y = random() * size;
    const r = size * (0.004 + random() * 0.009);
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "rgba(54, 51, 45, 0.55)";
    context.fill();
    context.beginPath();
    context.arc(x, y + r * 0.5, r, 0.2, Math.PI - 0.2);
    context.strokeStyle = "rgba(240, 238, 230, 0.5)";
    context.lineWidth = Math.max(0.6, size * 0.002);
    context.stroke();
  }
  // The holes of the formwork ties, plugged with mortar. They keep to the corners, outside the
  // d6's grid of pips, small and pale, so that none reads as a pip.
  for (const [x, y] of [[0.075, 0.075], [0.925, 0.075], [0.075, 0.825], [0.925, 0.825]]) {
    const plug = context.createRadialGradient(x * size, y * size + size * 0.005, 0, x * size, y * size, size * 0.022);
    plug.addColorStop(0, "#9b978c");
    plug.addColorStop(0.65, "#8d897e");
    plug.addColorStop(1, "rgba(92, 88, 79, 0.8)");
    context.beginPath();
    context.arc(x * size, y * size, size * 0.021, 0, Math.PI * 2);
    context.fillStyle = plug;
    context.fill();
    // Rust water running out of it.
    const run = context.createLinearGradient(0, y * size, 0, y * size + size * 0.12);
    run.addColorStop(0, "rgba(92, 70, 48, 0.35)");
    run.addColorStop(1, "rgba(92, 70, 48, 0)");
    context.fillStyle = run;
    context.fillRect(x * size - size * 0.008, y * size + size * 0.018, size * 0.016, size * 0.1);
  }
  // The painted band, worn at its edge.
  context.fillStyle = "#b3201c";
  context.fillRect(0, size * 0.885, size, size * 0.115);
  for (let i = 0; i < 40; i++) {
    context.fillStyle = "rgba(176, 172, 162, 0.75)";
    context.fillRect(random() * size, size * (0.88 + random() * random() * 0.1), size * (0.004 + random() * 0.02), size * (0.003 + random() * 0.007));
  }
}

/**
 * Stencilled: the numeral sprayed through a plate, cut by the plate's two bridges, with a little
 * overspray. Drawn apart first, because only the numeral is cut.
 * @param {Ctx} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function stencilNumeral(context, size, text, color) {
  const edge = Math.ceil(size);
  const plate = document.createElement("canvas");
  plate.width = plate.height = edge;
  const paint = /** @type {Ctx | null} */ (plate.getContext("2d"));
  if (!paint) return;
  numeralFont(paint, size, BLOCK, 0.6);
  paint.fillStyle = color;
  paint.fillText(text, size / 2, size * 0.53);
  paint.globalCompositeOperation = "destination-out";
  paint.fillRect(0, size * 0.505, size, size * 0.028);
  context.shadowColor = color;
  context.shadowBlur = size * 0.012;
  context.drawImage(plate, 0, 0);
}

/**
 * A pip as a square peg hole, painted.
 * @param {Ctx} context
 * @param {number} x
 * @param {number} y
 * @param {number} radius
 * @param {string} color
 */
function slabPip(context, x, y, radius, color) {
  const r = radius * 0.98;
  context.fillStyle = "rgba(245, 243, 236, 0.6)";
  context.fillRect(x - r + r * 0.12, y - r + r * 0.14, r * 2, r * 2);
  context.fillStyle = color;
  context.fillRect(x - r, y - r, r * 2, r * 2);
  context.fillStyle = "rgba(0, 0, 0, 0.35)";
  context.fillRect(x - r, y - r, r * 2, r * 0.26);
  context.fillRect(x - r, y - r, r * 0.26, r * 2);
}

/* ---- Charred book --------------------------------------------------------------------------- */

/**
 * A ragged closed outline round the middle of the face.
 * @param {Random} random
 * @param {number} size
 * @param {number} inset  share of the face the outline keeps from its edge, on average
 * @param {number} rough  share it strays
 */
function raggedOutline(random, size, inset, rough) {
  const steps = 14;
  /** @type {[number, number][]} */
  const points = [];
  for (let side = 0; side < 4; side++) {
    for (let step = 0; step < steps; step++) {
      const along = inset + (step / steps) * (1 - 2 * inset);
      const depth = inset + (random() - 0.5) * 2 * rough;
      const [x, y] = [[along, depth], [1 - depth, along], [1 - along, 1 - depth], [depth, 1 - along]][side];
      points.push([x * size, y * size]);
    }
  }
  return points;
}

/**
 * @param {Ctx} context
 * @param {[number, number][]} points
 */
function trace(context, points) {
  context.beginPath();
  points.forEach(([x, y], index) => (index ? context.lineTo(x, y) : context.moveTo(x, y)));
  context.closePath();
}

/**
 * A page rescued from the fire: lines of print on browned paper, the edge burnt to char with a
 * rim that still glows.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 */
function paintCharredBook(context, size, random) {
  wash(context, size, "#17110e", "#0c0908");
  clouds(context, size, random, { count: 8, rgb: "84, 74, 68", alpha: [0.15, 0.35], radius: [0.05, 0.16] });
  grain(context, size, random, "170, 160, 150", 0.3, size * 1.2);
  const outline = raggedOutline(random, size, 0.115, 0.034);
  // The rim that still glows, then the browned paper inside it.
  context.save();
  trace(context, outline);
  context.shadowColor = "#ff6a1a";
  context.shadowBlur = size * 0.05;
  context.lineJoin = "round";
  context.lineWidth = size * 0.028;
  context.strokeStyle = "#ff7a22";
  context.stroke();
  context.restore();
  context.save();
  trace(context, outline);
  context.clip();
  const paper = context.createRadialGradient(size / 2, size / 2, size * 0.16, size / 2, size / 2, size * 0.56);
  paper.addColorStop(0, "#f0e3c4");
  paper.addColorStop(0.55, "#e2cd9f");
  paper.addColorStop(0.8, "#a9793f");
  paper.addColorStop(0.95, "#4a2a14");
  paper.addColorStop(1, "#241209");
  context.fillStyle = paper;
  context.fillRect(0, 0, size, size);
  // The print: lines of words nobody can read any more.
  context.fillStyle = "rgba(58, 42, 28, 0.42)";
  for (let y = size * 0.2; y < size * 0.82; y += size * 0.052) {
    let x = size * 0.2;
    while (x < size * 0.78) {
      const word = size * (0.025 + random() * 0.07);
      context.fillRect(x, y, Math.min(word, size * 0.8 - x), size * 0.013);
      x += word + size * 0.018;
    }
  }
  quietMiddle(context, size, "240, 227, 196", 0.92);
  context.restore();
  trace(context, outline);
  context.strokeStyle = "#ffcf7a";
  context.lineWidth = Math.max(1, size * 0.007);
  context.stroke();
  // Holes burnt through by sparks.
  for (let i = 0; i < 3; i++) {
    const turn = random() * Math.PI * 2;
    const x = size / 2 + Math.cos(turn) * size * 0.33;
    const y = size / 2 + Math.sin(turn) * size * 0.33;
    const r = size * (0.012 + random() * 0.016);
    context.beginPath();
    context.arc(x, y, r * 1.7, 0, Math.PI * 2);
    context.fillStyle = "rgba(74, 40, 18, 0.7)";
    context.fill();
    context.beginPath();
    context.arc(x, y, r, 0, Math.PI * 2);
    context.fillStyle = "#120c09";
    context.fill();
    context.strokeStyle = "#ff8a2a";
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
  }
}

/**
 * Letterpress: the numeral pressed into the paper.
 * @param {Ctx} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function pressedNumeral(context, size, text, color) {
  numeralFont(context, size, BOOK);
  const x = size / 2;
  const y = size * 0.53;
  context.fillStyle = "rgba(255, 246, 220, 0.8)";
  context.fillText(text, x + size * 0.007, y + size * 0.009);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/* ---- Chromeware ----------------------------------------------------------------------------- */

/**
 * Implant chrome: a plate mirroring a dark horizon, split by seams, screwed down at the corners,
 * with a row of contacts and one small lamp.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 */
function paintChromeware(context, size, random) {
  const sky = context.createLinearGradient(0, 0, size * 0.18, size);
  sky.addColorStop(0, "#f8fbff");
  sky.addColorStop(0.3, "#c4ceda");
  sky.addColorStop(0.47, "#eef3f9");
  sky.addColorStop(0.53, "#8e9aab");
  sky.addColorStop(0.62, "#b6c1cf");
  sky.addColorStop(1, "#e6ecf4");
  context.fillStyle = sky;
  context.fillRect(0, 0, size, size);
  // Brushing along the plate.
  for (let y = 0; y < size; y += 2) {
    context.fillStyle = `rgba(${random() < 0.5 ? "255, 255, 255" : "70, 84, 104"}, ${(random() * 0.1).toFixed(3)})`;
    context.fillRect(0, y, size, 1);
  }
  // Seams: a plate let into the plate, its corner cut.
  const a = size * 0.13;
  const b = size * 0.87;
  const cut = size * 0.12;
  const seam = () => {
    context.beginPath();
    context.moveTo(a + cut, a);
    context.lineTo(b, a);
    context.lineTo(b, b - cut);
    context.lineTo(b - cut, b);
    context.lineTo(a, b);
    context.lineTo(a, a + cut);
    context.closePath();
  };
  context.save();
  context.translate(size * 0.005, size * 0.006);
  seam();
  context.strokeStyle = "rgba(255, 255, 255, 0.9)";
  context.lineWidth = Math.max(1, size * 0.008);
  context.stroke();
  context.restore();
  seam();
  context.strokeStyle = "rgba(30, 38, 52, 0.8)";
  context.lineWidth = Math.max(1, size * 0.008);
  context.stroke();
  for (const [x1, y1, x2, y2] of [[0, 0.34, 0.13, 0.34], [0.87, 0.62, 1, 0.62], [0.4, 0, 0.4, 0.13], [0.66, 0.87, 0.66, 1]]) {
    context.beginPath();
    context.moveTo(x1 * size, y1 * size);
    context.lineTo(x2 * size, y2 * size);
    context.stroke();
  }
  // Hex screws in the corners the seam leaves.
  for (const [x, y] of [[0.068, 0.068], [0.932, 0.932], [0.932, 0.068], [0.068, 0.932]]) {
    const cx = x * size;
    const cy = y * size;
    const r = size * 0.032;
    context.beginPath();
    context.arc(cx, cy, r, 0, Math.PI * 2);
    context.fillStyle = "#7c8898";
    context.fill();
    context.strokeStyle = "rgba(24, 30, 42, 0.8)";
    context.lineWidth = Math.max(1, size * 0.005);
    context.stroke();
    const turn = random() * Math.PI;
    context.beginPath();
    for (let corner = 0; corner < 6; corner++) context.lineTo(cx + Math.cos(turn + (corner * Math.PI) / 3) * r * 0.55, cy + Math.sin(turn + (corner * Math.PI) / 3) * r * 0.55);
    context.closePath();
    context.fillStyle = "#222a38";
    context.fill();
  }
  // Contacts along the lower seam, and the lamp.
  for (let i = 0; i < 6; i++) {
    context.fillStyle = "#c9992f";
    context.fillRect(size * (0.2 + i * 0.045), size * 0.9, size * 0.026, size * 0.055);
    context.fillStyle = "rgba(255, 244, 200, 0.8)";
    context.fillRect(size * (0.2 + i * 0.045), size * 0.9, size * 0.026, size * 0.01);
  }
  const lamp = context.createRadialGradient(size * 0.8, size * 0.065, 0, size * 0.8, size * 0.065, size * 0.05);
  lamp.addColorStop(0, "#e9ffff");
  lamp.addColorStop(0.35, "#1fd9ee");
  lamp.addColorStop(1, "rgba(31, 217, 238, 0)");
  context.fillStyle = lamp;
  context.fillRect(size * 0.74, 0, size * 0.12, size * 0.13);
}

/**
 * Milled out of the chrome: a dark recess with a bright lower lip.
 * @param {Ctx} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function milledNumeral(context, size, text, color) {
  numeralFont(context, size, BLOCK, 0.54);
  const x = size / 2;
  const y = size * 0.53;
  context.fillStyle = "rgba(255, 255, 255, 0.95)";
  context.fillText(text, x + size * 0.009, y + size * 0.012);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/* ---- Capsule -------------------------------------------------------------------------------- */

/**
 * A gelatine capsule, half petrol and half white: the seam where one half slips over the other,
 * the gloss along it and the dust of what is inside.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 */
function paintCapsule(context, size, random) {
  const shell = context.createLinearGradient(0, 0, 0, size);
  shell.addColorStop(0, "#0c6f7e");
  shell.addColorStop(0.5, "#0f8fa0");
  shell.addColorStop(1, "#07505c");
  context.fillStyle = shell;
  context.fillRect(0, 0, size, size);
  // The white half, its edge a slightly bowed seam.
  const seam = (/** @type {number} */ shift) => {
    context.beginPath();
    context.moveTo(size, 0);
    context.lineTo(size * (0.62 + shift), 0);
    context.quadraticCurveTo(size * (0.46 + shift), size * 0.5, size * (0.38 + shift), size);
    context.lineTo(size, size);
    context.closePath();
  };
  seam(-0.02);
  context.fillStyle = "rgba(2, 40, 48, 0.55)";
  context.fill();
  seam(0);
  const white = context.createLinearGradient(0, 0, 0, size);
  white.addColorStop(0, "#f4f1ea");
  white.addColorStop(0.5, "#ffffff");
  white.addColorStop(1, "#d6d2c8");
  context.fillStyle = white;
  context.fill();
  // Beads of the powder showing through the petrol half.
  context.save();
  context.beginPath();
  context.rect(0, 0, size * 0.36, size);
  context.clip();
  for (let i = 0; i < 46; i++) {
    context.beginPath();
    context.arc(random() * size * 0.36, random() * size, size * (0.006 + random() * 0.013), 0, Math.PI * 2);
    context.fillStyle = random() < 0.3 ? "rgba(255, 214, 92, 0.6)" : "rgba(160, 236, 240, 0.35)";
    context.fill();
  }
  context.restore();
  // An imprint on the white half, and the gloss over both.
  context.strokeStyle = "rgba(10, 90, 104, 0.5)";
  context.lineWidth = Math.max(1, size * 0.01);
  for (let i = 0; i < 5; i++) {
    context.beginPath();
    context.moveTo(size * (0.79 + i * 0.026), size * 0.86);
    context.lineTo(size * (0.79 + i * 0.026), size * (i % 2 ? 0.92 : 0.94));
    context.stroke();
  }
  const gloss = context.createLinearGradient(0, size * 0.05, 0, size * 0.24);
  gloss.addColorStop(0, "rgba(255, 255, 255, 0)");
  gloss.addColorStop(0.5, "rgba(255, 255, 255, 0.5)");
  gloss.addColorStop(1, "rgba(255, 255, 255, 0)");
  context.fillStyle = gloss;
  context.fillRect(0, size * 0.05, size, size * 0.19);
}

/**
 * Printed over both halves: dark letters in a white rim.
 * @param {Ctx} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function printedNumeral(context, size, text, color) {
  numeralFont(context, size, BLOCK, 0.54);
  const x = size / 2;
  const y = size * 0.53;
  context.strokeStyle = "#ffffff";
  context.lineWidth = size * 0.055;
  context.strokeText(text, x, y);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/* ---- Terminal ------------------------------------------------------------------------------- */

/**
 * The glass of an old display: rows of characters glimmering in the phosphor, scan lines and the
 * curve of the tube.
 * @param {Ctx} context
 * @param {number} size
 * @param {Random} random
 */
function paintTerminal(context, size, random) {
  const glass = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.72);
  glass.addColorStop(0, "#0b2a17");
  glass.addColorStop(0.7, "#06170d");
  glass.addColorStop(1, "#020805");
  context.fillStyle = glass;
  context.fillRect(0, 0, size, size);
  // Characters: each a few cells of a 3 × 5 grid, in lines of uneven length.
  const cell = size * 0.0095;
  for (let y = size * 0.1; y < size * 0.9; y += cell * 7.4) {
    const end = size * (0.45 + random() * 0.45);
    const bright = random() < 0.18;
    for (let x = size * 0.1; x < end; x += cell * 4.2) {
      if (random() < 0.16) continue;
      context.fillStyle = bright ? "rgba(96, 255, 150, 0.5)" : "rgba(60, 220, 110, 0.24)";
      for (let bit = 0; bit < 15; bit++) {
        if (random() < 0.5) context.fillRect(x + (bit % 3) * cell, y + Math.floor(bit / 3) * cell, cell * 0.9, cell * 0.9);
      }
    }
  }
  quietMiddle(context, size, "6, 24, 13", 0.96);
  context.fillStyle = "rgba(0, 0, 0, 0.26)";
  for (let y = 0; y < size; y += Math.max(3, size * 0.016)) context.fillRect(0, y, size, Math.max(1, size * 0.006));
  const sheen = context.createLinearGradient(0, 0, size * 0.6, size * 0.6);
  sheen.addColorStop(0, "rgba(190, 255, 215, 0.16)");
  sheen.addColorStop(0.5, "rgba(190, 255, 215, 0)");
  context.fillStyle = sheen;
  context.fillRect(0, 0, size, size);
}

/** Which of the seven segments a digit lights: top, upper right, lower right, bottom, lower left, upper left, middle. */
const SEGMENTS = ["1111110", "0110000", "1101101", "1111001", "0110011", "1011011", "1011111", "1110000", "1111111", "1111011"];

/**
 * A digit of a segment display: its lit bars glow, the others show faintly in the glass.
 * @param {Ctx} context
 * @param {number} left
 * @param {number} top
 * @param {number} width
 * @param {number} height
 * @param {number} digit
 * @param {string} color
 */
function segmentDigit(context, left, top, width, height, digit, color) {
  const bar = height * 0.135;
  const half = height / 2;
  const gap = bar * 0.14;
  /** @param {number} x @param {number} y @param {number} length */
  const across = (x, y, length) => {
    context.moveTo(x + gap, y);
    context.lineTo(x + bar / 2 + gap, y - bar / 2);
    context.lineTo(x + length - bar / 2 - gap, y - bar / 2);
    context.lineTo(x + length - gap, y);
    context.lineTo(x + length - bar / 2 - gap, y + bar / 2);
    context.lineTo(x + bar / 2 + gap, y + bar / 2);
    context.closePath();
  };
  /** @param {number} x @param {number} y @param {number} length */
  const down = (x, y, length) => {
    context.moveTo(x, y + gap);
    context.lineTo(x + bar / 2, y + bar / 2 + gap);
    context.lineTo(x + bar / 2, y + length - bar / 2 - gap);
    context.lineTo(x, y + length - gap);
    context.lineTo(x - bar / 2, y + length - bar / 2 - gap);
    context.lineTo(x - bar / 2, y + bar / 2 + gap);
    context.closePath();
  };
  const [x0, x1] = [left + bar / 2, left + width - bar / 2];
  const [y0, y1, y2] = [top + bar / 2, top + half, top + height - bar / 2];
  const bars = [
    () => across(x0, y0, x1 - x0),
    () => down(x1, y0, y1 - y0),
    () => down(x1, y1, y2 - y1),
    () => across(x0, y2, x1 - x0),
    () => down(x0, y1, y2 - y1),
    () => down(x0, y0, y1 - y0),
    () => across(x0, y1, x1 - x0),
  ];
  const lit = SEGMENTS[digit];
  for (const on of [false, true]) {
    context.beginPath();
    bars.forEach((draw, index) => {
      if ((lit[index] === "1") === on) draw();
    });
    context.shadowColor = on ? color : "transparent";
    context.shadowBlur = on ? height * 0.12 : 0;
    context.globalAlpha = on ? 1 : 0.13;
    context.fillStyle = color;
    context.fill();
  }
}

/**
 * The numeral on a segment display, leaning a little. Anything but digits is plain type.
 * @param {Ctx} context
 * @param {number} size
 * @param {string} text
 * @param {string} color
 */
function segmentNumeral(context, size, text, color) {
  if (!/^\d+$/.test(text)) {
    numeralFont(context, size, '"Courier New", "DejaVu Sans Mono", monospace');
    context.fillStyle = color;
    context.fillText(text, size / 2, size * 0.53);
    return;
  }
  const height = size * 0.42;
  const width = height * 0.56;
  const gap = height * 0.17;
  const total = text.length * width + (text.length - 1) * gap;
  context.translate(size / 2, size * 0.5);
  context.transform(1, 0, -0.08, 1, 0, 0);
  [...text].forEach((digit, index) => segmentDigit(context, -total / 2 + index * (width + gap), -height / 2, width, height, Number(digit), color));
}

/* ---- The skins ------------------------------------------------------------------------------ */

/**
 * The skins, in the picker's order (group `dystopia-pack:dice-dystopia`).
 * @type {Record<string, Record<string, unknown>>}
 */
export const DICE_SKINS = {
  // Numerals bent from tubes on a wet brick wall; the 1 in cyan.
  neonsign: {
    face: "#140f28",
    edge: "#05040c",
    pip: "#ffd3f1",
    oneColor: "#ccfaff",
    roughness: 0.3,
    metalness: 0.1,
    clearcoat: 0.8,
    clearcoatRoughness: 0.15,
    glyph: "numerals",
    paint: paintNeonSign,
    numeral: tubeNumeral,
  },
  // Board-marked concrete with a red band, square pips and stencilled numerals; the 1 in red.
  ministry: {
    face: "#b6b3aa",
    edge: "#75726a",
    pip: "#1f1e1b",
    oneColor: "#a3120f",
    roughness: 0.95,
    metalness: 0,
    paint: paintConcrete,
    numeral: stencilNumeral,
    pipShape: slabPip,
  },
  // A page out of the fire, its edge still glowing; the 1 in blood-dark red.
  charredbook: {
    face: "#e8d7ae",
    edge: "#120b07",
    pip: "#24160c",
    oneColor: "#8c1a10",
    roughness: 0.9,
    metalness: 0,
    glyph: "numerals",
    paint: paintCharredBook,
    numeral: pressedNumeral,
  },
  // Implant chrome with seams, screws and contacts, the numerals milled out of it.
  chromeware: {
    face: "#cbd4df",
    edge: "#5a6576",
    pip: "#141b28",
    oneColor: "#b00f2c",
    roughness: 0.22,
    metalness: 0.55,
    clearcoat: 0.5,
    clearcoatRoughness: 0.1,
    glyph: "numerals",
    paint: paintChromeware,
    numeral: milledNumeral,
  },
  // A two-coloured capsule, petrol and white, its numerals printed over the seam.
  capsule: {
    face: "#8fc6cc",
    edge: "#0a4a55",
    pip: "#0b2a33",
    oneColor: "#b4161b",
    roughness: 0.15,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.06,
    glyph: "numerals",
    halo: false,
    paint: paintCapsule,
    numeral: printedNumeral,
  },
  // Segment numerals in green phosphor behind curved glass; the 1 in amber.
  terminal: {
    face: "#071b0f",
    edge: "#010402",
    pip: "#7dffa6",
    oneColor: "#ffc04d",
    roughness: 0.15,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.08,
    glyph: "numerals",
    paint: paintTerminal,
    numeral: segmentNumeral,
  },
};

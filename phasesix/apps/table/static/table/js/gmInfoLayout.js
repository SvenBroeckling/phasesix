// @ts-check
/**
 * How GM info pins group for one camera (`GmInfos.layout`), without the DOM so it can be tested.
 *
 * Pins whose sigils would touch on screen are linked, and so is everything linked to them; an
 * entry on a section's heading (its `reach`) is linked to the section too. In a group with a
 * section, the entries fold into a section: their own one (`sectionOf`) when it is
 * in the group, else the nearest section in it. The section then shows their count, so a column
 * of entries below its heading reads as one chapter and nothing ever covers a section's marker
 * or heading.
 * A group of entries without a section becomes a count chip on its first entry in reading
 * order. Sections never fold into each other.
 *
 * A click on a section's count or a chip lists the folded entries (`GmInfos._list`); "zoom in"
 * is offered only when zooming can bring them apart (`comesApart` at `zoomScale`).
 *
 * `placeCard` puts the open card beside its pin, clear of the chrome (`GmInfoCard.place`).
 */

/**
 * @typedef {object} LayoutPin
 * @property {string} id
 * @property {boolean} section
 * @property {{x: number, y: number}} at  the anchor on screen
 * @property {{x: number, y: number}} anchor  the anchor on the table, for the reading order
 * @property {{right: number, half: number}} [reach]  a section's heading on screen: it ends this
 *   far right of the anchor and is twice `half` high
 */

/** World px an entry may lie above or left of its section and still belong to it. */
const SECTION_SLACK = 8;

/**
 * The section an entry belongs to: of the sections above and left of it, the lowest one (the
 * last heading before it in reading order), and of those the rightmost one.
 * @template {LayoutPin} P
 * @param {P} entry
 * @param {P[]} sections
 * @returns {P | null}
 */
export function sectionOf(entry, sections) {
  /** @type {P | null} */
  let best = null;
  for (const section of sections) {
    if (section.anchor.y > entry.anchor.y + SECTION_SLACK || section.anchor.x > entry.anchor.x + SECTION_SLACK) continue;
    if (!best || section.anchor.y > best.anchor.y || (section.anchor.y === best.anchor.y && section.anchor.x > best.anchor.x)) {
      best = section;
    }
  }
  return best;
}

/**
 * Fold and merge the pins that would touch.
 * @template {LayoutPin} P
 * @param {P[]} pins  every pin
 * @param {number} distance  screen px below which two pins touch
 * @param {(pin: P) => boolean} [keep]  pins that link groups but never fold (the open and the
 *   selected ones), so one in the middle of a column does not split it
 * @returns {{folded: Map<P, P[]>, chips: {at: P, members: P[]}[]}}  the entries folded into each
 *   section (in reading order), and the chips of entries: shown at `at`, their first member
 */
export function groupPins(pins, distance, keep = () => false) {
  const parent = pins.map((_, index) => index);
  /** @param {number} index */
  const root = (index) => {
    while (parent[index] !== index) index = parent[index] = parent[parent[index]];
    return index;
  };
  // Sorted by x, so only neighbours within `distance` in x are compared.
  const byX = pins.map((_, index) => index).sort((a, b) => pins[a].at.x - pins[b].at.x);
  for (let i = 0; i < byX.length; i++) {
    const a = pins[byX[i]];
    for (let j = i + 1; j < byX.length; j++) {
      const b = pins[byX[j]];
      if (b.at.x - a.at.x >= distance) break;
      if (Math.hypot(b.at.x - a.at.x, b.at.y - a.at.y) < distance) parent[root(byX[i])] = root(byX[j]);
    }
  }
  pins.forEach((section, index) => {
    const reach = section.reach;
    if (!section.section || !reach) return;
    pins.forEach((pin, other) => {
      if (pin.section) return;
      const dx = pin.at.x - section.at.x;
      if (dx > 0 && dx < reach.right && Math.abs(pin.at.y - section.at.y) < reach.half) parent[root(other)] = root(index);
    });
  });
  /** @type {Map<number, P[]>} */
  const groups = new Map();
  pins.forEach((pin, index) => {
    const key = root(index);
    const group = groups.get(key);
    if (group) group.push(pin);
    else groups.set(key, [pin]);
  });
  /** @type {Map<P, P[]>} */
  const folded = new Map();
  /** @type {{at: P, members: P[]}[]} */
  const chips = [];
  const allSections = pins.filter((pin) => pin.section);
  for (const group of groups.values()) {
    const entries = group.filter((pin) => !pin.section && !keep(pin)).sort(readingOrder);
    if (!entries.length) continue;
    const sections = group.filter((pin) => pin.section);
    if (!sections.length) {
      if (entries.length > 1) chips.push({ at: entries[0], members: entries });
      continue;
    }
    for (const entry of entries) {
      const own = sectionOf(entry, allSections);
      const target = own && sections.includes(own) ? own : nearest(entry, sections);
      const list = folded.get(target);
      if (list) list.push(entry);
      else folded.set(target, [entry]);
    }
  }
  return { folded, chips };
}

/**
 * @param {LayoutPin} a
 * @param {LayoutPin} b
 */
function readingOrder(a, b) {
  return a.anchor.y - b.anchor.y || a.anchor.x - b.anchor.x;
}

/**
 * @template {LayoutPin} P
 * @param {P} pin
 * @param {P[]} others  at least one
 */
function nearest(pin, others) {
  let best = others[0];
  let bestDistance = Infinity;
  for (const other of others) {
    const distance = Math.hypot(other.at.x - pin.at.x, other.at.y - pin.at.y);
    if (distance < bestDistance) {
      best = other;
      bestDistance = distance;
    }
  }
  return best;
}

/** The card's gap to its pin (the beak sits in it), and to the view's edges and the chrome. */
export const CARD_GAP = 24;
export const CARD_EDGE = 16;
const CHROME_GAP = 8;
/** Never above this: masterlock.css folds the lock card into the strip above (16 + 40 px). */
export const CARD_TOP = 56;
/** Room for the HUD bar below the card. */
export const CARD_HUD_ROOM = 72;

/**
 * @typedef {{left: number, top: number, right: number, bottom: number}} ScreenBox
 */

/** The narrowest the card gets to stay clear of the chrome (its own width is 380 px, 420 editing). */
export const CARD_MIN_WIDTH = 280;

/**
 * Where the GM info card goes (`GmInfoCard.place`), in the view's px. Attached to its pin (`pin`,
 * the pin on screen) it goes right of the pin where that is free, else as close to there as
 * there is room: left of the pin, or further off. Detached (`at`, its top-left now) it stays
 * there, or moves sideways just far enough to clear chrome that opened over it. Either way it
 * keeps clear of `obstacles` (the panels over the table: Inspector, dice log, character panel,
 * map panel), so none covers its close button:
 * 1. at its own width, beside the pin (never over it);
 * 2. narrower, down to `CARD_MIN_WIDTH`, in the widest free stretch beside the pin;
 * 3. the same over the pin, when only that is free (a press there is the press guard's);
 * 4. else inside the view, beside the pin when it fits.
 * @param {{width: number, height: number}} size  the card's own
 * @param {{width: number, height: number}} view
 * @param {ScreenBox[]} obstacles
 * @param {{pin?: {x: number, y: number} | null, at?: {x: number, y: number} | null}} where
 * @returns {{x: number, y: number, width: number, side: "right" | "left" | null}}  `width`: the
 *   card's own or narrower; `side`: where the card sits right beside the pin (its beak points
 *   there), else null
 */
export function placeCard(size, view, obstacles, { pin = null, at = null }) {
  const { height } = size;
  const lowest = view.height - height - CARD_HUD_ROOM;
  const y = Math.max(CARD_TOP, Math.min(pin ? pin.y - 32 : at?.y ?? CARD_TOP, lowest));
  const wanted = pin ? pin.x + CARD_GAP : at?.x ?? CARD_EDGE;
  // What is in the way in the card's rows: the chrome, and the pin with the beak's room.
  const chrome = obstacles
    .filter((box) => box.top < y + height && box.bottom > y && box.right > box.left)
    .map((box) => ({ left: box.left - CHROME_GAP, right: box.right + CHROME_GAP }));
  const pinBlock = pin ? [{ left: pin.x - CARD_GAP, right: pin.x + CARD_GAP }] : [];
  const spot = fitCard(size.width, wanted, freeStretches([...chrome, ...pinBlock], view.width))
    ?? (pin ? fitCard(size.width, wanted, freeStretches(chrome, view.width)) : null);
  let x;
  let width = size.width;
  if (spot) ({ x, width } = spot);
  else {
    const right = view.width - CARD_EDGE - width;
    if (!pin) x = Math.max(CARD_EDGE, Math.min(wanted, right));
    else x = wanted <= right ? wanted : Math.max(CARD_EDGE, pin.x - CARD_GAP - width);
  }
  const side = !pin ? null : x === pin.x + CARD_GAP ? "right" : x + width === pin.x - CARD_GAP ? "left" : null;
  return { x, y, width, side };
}

/**
 * The free stretches of a row of the view, between the blocks.
 * @param {{left: number, right: number}[]} blocks
 * @param {number} viewWidth
 */
function freeStretches(blocks, viewWidth) {
  /** @type {{left: number, right: number}[]} */
  const free = [];
  let from = CARD_EDGE;
  for (const block of [...blocks].sort((a, b) => a.left - b.left)) {
    if (block.left > from) free.push({ left: from, right: block.left });
    from = Math.max(from, block.right);
  }
  if (from < viewWidth - CARD_EDGE) free.push({ left: from, right: viewWidth - CARD_EDGE });
  return free;
}

/**
 * The card at its width in the stretch closest to `wanted`, else narrower in the widest one.
 * @param {number} width
 * @param {number} wanted  the x it would like
 * @param {{left: number, right: number}[]} free
 * @returns {{x: number, width: number} | null}
 */
function fitCard(width, wanted, free) {
  /** @type {{x: number, width: number} | null} */
  let best = null;
  for (const stretch of free) {
    if (stretch.right - stretch.left < width) continue;
    const x = Math.min(Math.max(wanted, stretch.left), stretch.right - width);
    if (!best || Math.abs(x - wanted) < Math.abs(best.x - wanted)) best = { x, width };
  }
  if (best) return best;
  for (const stretch of free) {
    const room = stretch.right - stretch.left;
    if (room < CARD_MIN_WIDTH || (best && room <= best.width)) continue;
    best = { x: Math.min(Math.max(wanted, stretch.left), stretch.right - room), width: room };
  }
  return best;
}

/**
 * The scale that shows all `points` (table px) with `margin` around them in a `view` (screen px),
 * at least `min` (so labels show) and at most `max` (the camera's limit).
 * @param {{x: number, y: number}[]} points  at least one
 * @param {{width: number, height: number}} view
 * @param {{margin: number, min: number, max: number}} limits
 */
export function zoomScale(points, view, { margin, min, max }) {
  const xs = points.map((point) => point.x);
  const ys = points.map((point) => point.y);
  const width = Math.max(...xs) - Math.min(...xs) + margin * 2;
  const height = Math.max(...ys) - Math.min(...ys) + margin * 2;
  return Math.min(max, Math.max(min, Math.min(view.width / width, view.height / height)));
}

/**
 * Whether no two of `points` (table px) are closer than `distance` screen px at `scale`, so
 * zooming there shows each of them on its own.
 * @param {{x: number, y: number}[]} points
 * @param {number} scale
 * @param {number} distance
 */
export function comesApart(points, scale, distance) {
  for (let i = 0; i < points.length; i++) {
    for (let j = i + 1; j < points.length; j++) {
      if (Math.hypot(points[j].x - points[i].x, points[j].y - points[i].y) * scale < distance) return false;
    }
  }
  return true;
}

// @ts-check
import { distanceScale, formatDistance, formatNumber } from "./objects/grid.js";
import { MEASURE_KIND, measureOrigin, readMeasure } from "./objects/measure.js";
import { MeasureObject } from "./objects/MeasureObject.js";

/** @typedef {import("./ObjectStore.js").ObjectStore} ObjectStore */

/**
 * Keeps the size labels of the measure objects up to date: a line's or cone's length, a
 * circle's radius, a rectangle's sides, in the units of the battlemap under the measure's
 * origin. Without a gridded map there the label stays empty. Any change of a measure or of a
 * map can change a label, so they are all recomputed once per frame after changes.
 */
export class MeasureLabels {
  /** @param {ObjectStore} store */
  constructor(store) {
    this.store = store;
    this._frame = 0;
    const schedule = () => {
      if (!this._frame) this._frame = requestAnimationFrame(() => this.update());
    };
    for (const event of /** @type {const} */ (["added", "changed", "moved", "removed", "state"])) store.on(event, schedule);
  }

  update() {
    this._frame = 0;
    const objects = this.store.all().map((object) => object.data);
    for (const object of this.store.all()) {
      if (object.kind !== MEASURE_KIND || !(object instanceof MeasureObject)) continue;
      const box = object.serializeTransform();
      const { shape } = readMeasure(object.data.data);
      const scale = distanceScale(objects, measureOrigin(box, shape));
      if (!scale) {
        object.setLabel("");
        continue;
      }
      const length = (/** @type {number} */ px) => px * scale.perPixel;
      let text;
      if (shape === "circle") text = formatDistance(length(box.width / 2), scale.unit);
      else if (shape === "rect") text = `${formatNumber(length(box.width))} × ${formatDistance(length(box.height), scale.unit)}`;
      else text = formatDistance(length(box.width), scale.unit);
      object.setLabel(text);
    }
  }
}

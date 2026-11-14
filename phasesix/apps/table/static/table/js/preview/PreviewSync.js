// @ts-check
import { OfflineSync } from "../OfflineSync.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").SavedView} SavedView */

/**
 * The server of a table preview: it answers with the snapshot the page was rendered with and
 * nothing else, so nothing leaves the browser.
 *
 * The snapshot is sent as the server made it: every object, hidden and fogged ones and GM info
 * included, with the server's `fogged` flags and explored fog. OfflineSync itself gets no
 * objects (it would explore the fog anew and keep hidden objects from a visitor who is no GM);
 * it only stands in for the rest of the interface, with the visitor's saved views in memory.
 */
export class PreviewSync extends OfflineSync {
  /**
   * @param {ConstructorParameters<typeof OfflineSync>[0] & {objects: ObjectData[],
   *   savedViews?: SavedView[], portraits?: Record<string, string>}} options  `portraits`: the
   *   whole image of the character, foe and pet tokens by token id
   */
  constructor({ objects, savedViews = [], portraits = {}, ...options }) {
    super(options);
    this.snapshot = objects;
    this.savedViews = savedViews;
    this.portraits = portraits;
  }

  connect() {
    this.emit("status", "offline");
    this._reply({
      type: "state",
      server_time: Date.now(),
      me: this.me,
      table: this.table,
      objects: structuredClone(this.snapshot),
      showcase: null,
      combat: null,
      props: Object.fromEntries(this.props.map((def) => [def.identifier, structuredClone(def)])),
      looks: structuredClone(this.looks),
      saved_views: structuredClone(this.savedViews),
    });
  }

  /**
   * A token's whole image, from the snapshot: the preview asks the server nothing.
   * @param {string} tokenId
   */
  async fetchPortrait(tokenId) {
    return this.portraits[tokenId] ?? null;
  }
}

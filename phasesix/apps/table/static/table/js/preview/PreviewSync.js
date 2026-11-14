// @ts-check
import { fetchJson } from "../http.js";
import { OfflineSync } from "../OfflineSync.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").SavedView} SavedView */

/**
 * The server of a table preview: it answers with the snapshot the page was rendered with. The
 * one thing it asks the real server is a token's whole image, when its portrait opens.
 *
 * The snapshot is sent as the server made it: every object, hidden and fogged ones and GM info
 * included, with the server's `fogged` flags and explored fog. OfflineSync itself gets no
 * objects (it would explore the fog anew and keep hidden objects from a visitor who is no GM);
 * it only stands in for the rest of the interface, with the visitor's saved views in memory.
 */
export class PreviewSync extends OfflineSync {
  /**
   * @param {ConstructorParameters<typeof OfflineSync>[0] & {objects: ObjectData[],
   *   savedViews?: SavedView[], portraitUrl?: string}} options  `portraitUrl`: a token's whole
   *   image (GET, `{id}` is the token's id)
   */
  constructor({ objects, savedViews = [], portraitUrl = "", ...options }) {
    super(options);
    this.snapshot = objects;
    this.savedViews = savedViews;
    this.portraitUrl = portraitUrl;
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
   * The whole image of a token, hidden ones too: every token of a previewed table has one.
   * @param {string} tokenId
   * @returns {Promise<string | null>}
   */
  async fetchPortrait(tokenId) {
    if (!this.portraitUrl) return null;
    const json = await fetchJson(this.portraitUrl.replace("{id}", encodeURIComponent(tokenId)));
    return typeof json.image_url === "string" ? json.image_url : null;
  }
}

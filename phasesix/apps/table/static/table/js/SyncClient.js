// @ts-check
import { Emitter } from "./Emitter.js";
import { fetchJson } from "./http.js";
import { t } from "./i18n.js";
import { CLOSE_PROTOCOL, PROTOCOL_VERSION } from "./protocolVersion.js";
import { serverClock } from "./ServerClock.js";

/** @typedef {import("./types.js").ObjectPatch} ObjectPatch */
/** @typedef {import("./types.js").ObjectData} ObjectData */
/** @typedef {import("./types.js").ObjectKind} ObjectKind */
/** @typedef {import("./types.js").SyncEvents} SyncEvents */
/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").TableConfig} TableConfig */
/** @typedef {import("./types.js").TokenSource} TokenSource */

/** Minimum time between two previews of the same object (~20 per second). */
const PREVIEW_INTERVAL_MS = 50;
const RECONNECT_MIN_MS = 500;
const RECONNECT_MAX_MS = 15000;
/** How long a paste waits for `object.duplicated`; a refused one only gets an `error`. */
const DUPLICATE_TIMEOUT_MS = 15000;
/** How long a new object waits for its `object.created`; a refused one only gets an `error`. */
const CREATE_TIMEOUT_MS = 15000;
/** The server's close code for a user who may not see the table (any more). */
const CLOSE_DENIED = 4403;
/**
 * Heartbeats (`presence.ping`): every 15 s while the tab is visible, every minute while it is
 * hidden (browsers throttle hidden timers anyway); the second one soon after the first, so the
 * latency shows quickly. The server drops pings closer than 5 s.
 */
const HEARTBEAT_MS = 15000;
const HEARTBEAT_HIDDEN_MS = 60000;
const HEARTBEAT_FIRST_MS = 6000;
/** Weight of a new round trip sample in the smoothed latency. */
const RTT_SMOOTHING = 0.3;

/**
 * Websocket connection to the table consumer. Reconnects with exponential backoff; the server
 * sends a full `state` after every (re)connect, which the store uses to re-sync. A close with
 * 4403 (no access) ends it for good: status `denied`, no reconnect. So does a server of another
 * protocol version (its first message `protocol` with another whole number, or a close with
 * 4426): status `outdated`, and a `protocol` event that `ProtocolReload` answers by reloading the
 * page. Nothing else does: a failed handshake, an error page or a server that is down during a
 * deploy ends in an ordinary close and the next reconnect. While the table is read-only
 * (`setReadOnly`, driven by the table's `Access`: a viewer, a locked table) it sends nothing new
 * but its heartbeats and posts nothing; the server would reject a viewer anyway. What was queued
 * for the connection before stays queued and is sent on reconnect.
 *
 * @extends {Emitter<SyncEvents>}
 * @implements {Sync}
 */
export class SyncClient extends Emitter {
  /** @param {TableConfig} config */
  constructor(config) {
    super();
    this.config = config;
    /** @type {WebSocket | null} */
    this.socket = null;
    this._attempt = 0;
    this._reconnectTimer = 0;
    /** Pending preview patches per object id, and the time each object was last sent. */
    /** @type {Map<string, ObjectPatch>} */
    this._pendingPreviews = new Map();
    /** @type {Map<string, number>} */
    this._lastPreview = new Map();
    this._previewTimer = 0;
    /**
     * Changes made while the socket is down: the last patch per object (merged), deletions and
     * creations. They are sent after the next `state` resync.
     * @type {Map<string, ObjectPatch>}
     */
    this._queuedUpdates = new Map();
    /** @type {Set<string>} */
    this._queuedDeletes = new Set();
    /** @type {Record<string, any>[]} */
    this._queuedCreates = [];
    /** Pastes waiting for their `object.duplicated`, by request. */
    /** @type {Map<string, (ids: string[]) => void>} */
    this._duplicates = new Map();
    /** Conversions waiting for their `object.converted`, by request. */
    /** @type {Map<string, (ids: string[]) => void>} */
    this._converts = new Map();
    /** New objects waiting for their `object.created`, by request. */
    /** @type {Map<string, (id: string | null) => void>} */
    this._creates = new Map();
    this._requestCounter = 0;
    /** Smoothed round trip time of the heartbeats in ms (null until measured), and their timer. */
    /** @type {number | null} */
    this.rtt = null;
    this._heartbeatTimer = 0;
    this._heartbeatAt = 0;
    document.addEventListener("visibilitychange", () => {
      // Back in view after a long pause: measure again now instead of up to a minute later.
      if (document.visibilityState === "visible" && performance.now() - this._heartbeatAt > HEARTBEAT_MS) this._heartbeat();
    });
    /** Read-only: every new outgoing message is dropped, nothing is queued or posted (`setReadOnly`). */
    this.readOnly = false;
    /** The server refused the user (close code 4403): the connection stays closed. */
    this.denied = false;
    /** The server speaks another protocol version: the connection stays closed, the page reloads. */
    this.outdated = false;
  }

  connect() {
    window.clearTimeout(this._reconnectTimer);
    if (this.denied || this.outdated) return;
    this.emit("status", "connecting");
    const socket = new WebSocket(this._socketUrl());
    this.socket = socket;
    socket.addEventListener("open", () => {
      this._attempt = 0;
      this.emit("status", "open");
    });
    socket.addEventListener("message", (event) => {
      const receivedAt = Date.now();
      let message;
      try {
        message = JSON.parse(event.data);
      } catch {
        console.warn("[table] invalid message", event.data);
        return;
      }
      // The server's first message: its version. Another version ends this connection for
      // good; a message that names no whole number says nothing about versions and is ignored.
      if (message && message.type === "protocol") {
        if (message.version === PROTOCOL_VERSION) this.emit("protocol", { matches: true, lost: false });
        else if (Number.isInteger(message.version)) this._outdate();
        else console.warn("[table] invalid protocol message", message);
        return;
      }
      // Nothing of a server that speaks another version is applied.
      if (this.outdated) return;
      // The clock offset must be current before the store (and the media) see the new state.
      if (message && message.type === "state") {
        serverClock.update(message.server_time, receivedAt);
        this.rtt = null;
        this._heartbeat();
      }
      if (message && message.type === "presence.pong") this._pong(message.t);
      if (message && message.type === "object.duplicated") this._duplicates.get(message.request)?.(message.ids);
      if (message && message.type === "object.created") this._creates.get(message.request)?.(message.id);
      if (message && message.type === "object.converted") this._converts.get(message.request)?.(message.ids);
      this.emit("message", message);
      if (message && message.type === "state") this._flushQueue();
    });
    socket.addEventListener("close", (event) => {
      if (this.socket !== socket) return;
      this.socket = null;
      window.clearTimeout(this._heartbeatTimer);
      // The answers of pending pastes are lost with the connection.
      for (const resolve of [...this._duplicates.values()]) resolve([]);
      for (const resolve of [...this._converts.values()]) resolve([]);
      for (const resolve of [...this._creates.values()]) resolve(null);
      if (event.code === CLOSE_DENIED) {
        this.denied = true;
        this.emit("status", "denied");
        return;
      }
      if (event.code === CLOSE_PROTOCOL) this._outdate();
      if (this.outdated) return;
      this.emit("status", "closed");
      this._scheduleReconnect();
    });
  }

  /**
   * The table is read-only for the user, or no longer (the table follows its `Access`). Only
   * what is made from now on is dropped. What was made before was allowed: previews waiting for
   * their tick go out now (a drag the lock cancelled shows everyone the object back in place),
   * and changes queued while offline stay queued for the reconnect.
   * @param {boolean} readOnly
   */
  setReadOnly(readOnly) {
    if (readOnly === this.readOnly) return;
    if (readOnly) {
      window.clearTimeout(this._previewTimer);
      this._previewTimer = 0;
      for (const [id, patch] of this._pendingPreviews) this._transmit({ type: "object.preview", id, patch });
      this._pendingPreviews.clear();
    }
    this.readOnly = readOnly;
  }

  /**
   * @param {string} id
   * @param {ObjectPatch} patch
   * @param {import("./types.js").Fling} [fling]  a toss: it flies there (and rolls, a die with
   *   `roll`). Queued while offline it becomes a plain move: the patch is kept, the hint and the
   *   roll are not replayed
   */
  update(id, patch, fling) {
    this._pendingPreviews.delete(id);
    if (this._send(fling ? { type: "object.update", id, patch, fling } : { type: "object.update", id, patch })) return;
    const queued = this._queuedUpdates.get(id);
    this._queuedUpdates.set(id, mergePatch(queued, patch));
    this._emitQueued();
  }

  /**
   * Throttled per object: patches arriving within the interval are merged and sent together.
   * @param {string} id
   * @param {ObjectPatch} patch
   */
  preview(id, patch) {
    this._pendingPreviews.set(id, { ...this._pendingPreviews.get(id), ...patch });
    this._flushPreviews();
  }

  /**
   * Create an object. Live, the server answers the sender with the new id after broadcasting
   * the object; a refused request (the `error` carries no request), a lost connection or a
   * create queued while offline resolves with null.
   * @param {ObjectKind} kind
   * @param {Record<string, any>} props
   * @returns {Promise<string | null>}
   */
  create(kind, props) {
    const message = { ...props, type: "object.create", kind };
    this._requestCounter += 1;
    const request = `c${this._requestCounter}`;
    if (!this._send({ ...message, request })) {
      this._queuedCreates.push(message);
      this._emitQueued();
      return Promise.resolve(null);
    }
    return new Promise((resolve) => {
      const timer = window.setTimeout(() => done(null), CREATE_TIMEOUT_MS);
      /** @param {string | null} id */
      const done = (id) => {
        window.clearTimeout(timer);
        this._creates.delete(request);
        resolve(id === null || id === undefined ? null : String(id));
      };
      this._creates.set(request, done);
    });
  }

  /**
   * Show a campaign source's image to everyone, or hide it. Not queued while offline: a late
   * showcase would surprise everyone.
   * @param {import("./types.js").SourceLink | null} source
   */
  showcase(source) {
    this._send(source ? { ...source, type: "showcase.show" } : { type: "showcase.hide" });
  }

  /**
   * Live only, like a showcase: the server answers with a fresh `combat` snapshot.
   * @param {import("./types.js").CombatRequest} request
   */
  combat(request) {
    this._send(request);
  }

  /** Send one live, server-authorized gather request at a world point (GM only).
   * @param {{x: number, y: number}} point
   * @returns {boolean} whether it was sent
   */
  gatherTokens(point) {
    return !this.readOnly && this._send({ type: "tokens.gather", x: point.x, y: point.y });
  }

  /**
   * Reset a battlemap's fog of war (GM only); live only, like a showcase.
   * @param {string} id
   */
  fogReset(id) {
    this._send({ type: "fog.reset", id });
  }

  /**
   * Make a battlemap a plain image again (GM only); live only, like a showcase.
   * @param {string} id
   */
  removeBattlemap(id) {
    this._send({ type: "battlemap.remove", id });
  }

  /**
   * Set or roll a die; live only, like a showcase: a roll replayed after an outage would surprise
   * everyone. The server answers everyone who sees it with its upsert and the action.
   * @param {string} id
   * @param {"set" | "roll"} action
   * @param {number} [value]  for a set
   * @returns {boolean} whether it was sent
   */
  die(id, action, value) {
    if (this.readOnly) return false;
    return this._send(action === "set" ? { type: "die.set", id, value } : { type: "die.roll", id });
  }

  /**
   * Change the table's settings (GM only); live only, like a showcase.
   * @param {import("./types.js").TablePatch} patch
   */
  updateTable(patch) {
    this._send({ type: "table.update", patch });
  }

  /**
   * Replace this user's own saved views (live only); all their sockets at the table get
   * `saved_views.updated`.
   * @param {import("./types.js").SavedView[]} views
   */
  setSavedViews(views) {
    this._send({ type: "saved_views.set", saved_views: views });
  }

  /**
   * Set the table cloth's image over HTTP, or remove it with `null`; everyone gets
   * `table.updated`.
   * @param {File | null} file
   * @returns {Promise<import("./types.js").TableInfo>}
   */
  async setCloth(file) {
    if (this.readOnly) throw new Error(t("readOnly.refused"));
    const body = new FormData();
    if (file) body.append("file", file);
    else body.append("clear", "1");
    return fetchJson(this.config.cloth_url || "", {
      method: "POST",
      body,
      headers: { "X-CSRFToken": this.config.csrf_token },
    });
  }

  /**
   * Copy objects of this table, centred on x/y. Live only: the server answers the sender with
   * the new ids (in the order of `ids`) after broadcasting the copies; a refused request
   * resolves with none after a while (the `error` carries no request).
   * @param {string[]} ids
   * @param {number} x
   * @param {number} y
   * @returns {Promise<string[]>}
   */
  duplicate(ids, x, y) {
    this._requestCounter += 1;
    const request = `d${this._requestCounter}`;
    if (!this._send({ type: "object.duplicate", ids, x, y, request })) {
      return Promise.reject(new Error(t("paste.offline")));
    }
    return new Promise((resolve) => {
      const timer = window.setTimeout(() => done([]), DUPLICATE_TIMEOUT_MS);
      /** @param {string[]} copies */
      const done = (copies) => {
        window.clearTimeout(timer);
        this._duplicates.delete(request);
        resolve(Array.isArray(copies) ? copies.map(String) : []);
      };
      this._duplicates.set(request, done);
    });
  }

  /**
   * Turn notes into GM info or GM info into notes (GM, live only, like a paste): each keeps its
   * id and comes back with its new kind. Resolves with the converted ids after their upserts
   * (none when refused or unanswered); rejects when not connected.
   * @param {string[]} ids
   * @param {"gminfo" | "note"} to
   * @returns {Promise<string[]>}
   */
  convert(ids, to) {
    this._requestCounter += 1;
    const request = `v${this._requestCounter}`;
    if (!this._send({ type: "object.convert", ids, to, request })) {
      return Promise.reject(new Error(t("convert.offline")));
    }
    return new Promise((resolve) => {
      const timer = window.setTimeout(() => done([]), DUPLICATE_TIMEOUT_MS);
      /** @param {string[]} converted */
      const done = (converted) => {
        window.clearTimeout(timer);
        this._converts.delete(request);
        resolve(Array.isArray(converted) ? converted.map(String) : []);
      };
      this._converts.set(request, done);
    });
  }

  /** @param {string} id */
  delete(id) {
    this._pendingPreviews.delete(id);
    if (this._send({ type: "object.delete", id })) return;
    this._queuedUpdates.delete(id);
    this._queuedDeletes.add(id);
    this._emitQueued();
  }

  /**
   * Live only: a ping or pull made while offline is dropped, not queued.
   * @param {number} x
   * @param {number} y
   */
  ping(x, y) {
    this._send({ type: "ping", x, y });
  }

  /**
   * Live only, like pings: a measurement in progress for everyone else.
   * @param {{x: number, y: number}} from
   * @param {{x: number, y: number}} to
   */
  ruler(from, to) {
    this._send({ type: "ruler", from, to });
  }

  /** The measurement ended; others drop its line. */
  rulerClear() {
    this._send({ type: "ruler", clear: true });
  }

  /**
   * Live only, like pings: the user's pointer as a ghost cursor for everyone else.
   * @param {number} x
   * @param {number} y
   */
  cursor(x, y) {
    this._send({ type: "cursor", x, y });
  }

  /** The pointer left the table; others drop its ghost cursor. */
  cursorLeave() {
    this._send({ type: "cursor.leave" });
  }

  /**
   * @param {import("./types.js").Rect} rect
   * @param {{x: number, y: number}} center  the players' new view centre
   * @returns {boolean} whether it went out
   */
  pullView(rect, center) {
    return this._send({ type: "view.pull", rect, x: center.x, y: center.y });
  }

  /** Number of changes waiting for the connection. */
  get queuedCount() {
    return this._queuedUpdates.size + this._queuedDeletes.size + this._queuedCreates.length;
  }

  /**
   * Upload a file over HTTP; the server answers with the new object and broadcasts it. A name
   * becomes the object's; `keepAs` keeps a picture as a handout or location of the plot. The
   * server's `notice` (an audio file is not kept) comes apart from the object.
   * @param {File} file
   * @param {number} x
   * @param {number} y
   * @param {import("./types.js").UploadOptions} [options]
   * @returns {Promise<{object: ObjectData, notice?: string}>}
   */
  async upload(file, x, y, { name = "", keepAs = "none" } = {}) {
    const body = new FormData();
    body.append("file", file);
    body.append("x", String(Math.round(x)));
    body.append("y", String(Math.round(y)));
    if (name.trim()) body.append("name", name.trim());
    if (keepAs !== "none") body.append("keep_as", keepAs);
    const answer = /** @type {ObjectData & {notice?: unknown}} */ (await this._post(this.config.upload_url, body));
    const { notice, ...object } = answer;
    return typeof notice === "string" && notice ? { object, notice } : { object };
  }

  /** Whether pictures on this table can be kept as handouts or locations of its plot. */
  get canKeep() {
    return !!this.config.keep_as_url;
  }

  /**
   * Keep a picture already on the table as a handout or location (GM only); resolves with the
   * object as the GM sees it, its `plot_item` set. A picture kept already is refused with an
   * HttpError whose code is `already` and whose body names the item (`plot_item`).
   * @param {string} id
   * @param {"handout" | "location"} keepAs
   * @param {string} name
   * @returns {Promise<ObjectData>}
   */
  async keepAs(id, keepAs, name) {
    const body = new FormData();
    body.append("keep_as", keepAs);
    body.append("name", name);
    return this._post((this.config.keep_as_url || "").replace("{id}", encodeURIComponent(id)), body);
  }

  /**
   * @param {string} url
   * @param {FormData} body
   * @returns {Promise<ObjectData>}
   */
  async _post(url, body) {
    if (this.readOnly) throw new Error(t("readOnly.refused"));
    return fetchJson(url, { method: "POST", body, headers: { "X-CSRFToken": this.config.csrf_token } });
  }

  /**
   * The campaign plot's elements with their locations and handouts for the adventure picker (GM only).
   * @returns {Promise<import("./types.js").PlotListing | null>}
   */
  async fetchPlot() {
    if (!this.config.plot_url) return null;
    return (await fetchJson(this.config.plot_url)).plot || null;
  }

  /**
   * Add a plot image (image object) or text (note) over HTTP; the server places it where it
   * covers nothing, answers with it and broadcasts it.
   * @param {import("./types.js").PlotAddRequest} request
   * @returns {Promise<ObjectData>}
   */
  async addFromPlot({ x, y, element, what, id, hidden }) {
    const body = new FormData();
    body.append("element", String(element));
    body.append("what", what);
    if (id != null) body.append("id", String(id));
    body.append("hidden", hidden ? "1" : "0");
    body.append("x", String(Math.round(x)));
    body.append("y", String(Math.round(y)));
    return this._post(this.config.plot_add_url || "", body);
  }

  /**
   * Place a scene's foe as tokens over HTTP; the server spreads them around x/y where they cover
   * no other token, answers with them and broadcasts each (GM only).
   * @param {import("./types.js").SceneFoeRequest} request
   * @returns {Promise<ObjectData[]>}
   */
  async addSceneFoe({ x, y, element, foe, count, hidden }) {
    const body = new FormData();
    body.append("element", String(element));
    body.append("foe", String(foe));
    body.append("count", String(count));
    body.append("hidden", hidden ? "1" : "0");
    body.append("x", String(Math.round(x)));
    body.append("y", String(Math.round(y)));
    const answer = /** @type {{objects?: ObjectData[]}} */ (/** @type {unknown} */ (await this._post(this.config.plot_foe_add_url || "", body)));
    return Array.isArray(answer.objects) ? answer.objects : [];
  }

  /**
   * The campaign world's wiki pages matching a search, for the world picker (GM only).
   * @param {string} query
   * @returns {Promise<import("./types.js").WorldListing>}
   */
  async fetchWorld(query) {
    if (!this.config.world_url) return { world: null, pages: [], more: false };
    return fetchJson(`${this.config.world_url}?${new URLSearchParams({ q: query })}`);
  }

  /**
   * Add a wiki page's image (image object) or text (note) over HTTP, like `addFromPlot`.
   * @param {import("./types.js").WorldAddRequest} request
   * @returns {Promise<ObjectData>}
   */
  async addFromWorld({ x, y, page, what, hidden }) {
    const body = new FormData();
    body.append("page", String(page));
    body.append("what", what);
    body.append("hidden", hidden ? "1" : "0");
    body.append("x", String(Math.round(x)));
    body.append("y", String(Math.round(y)));
    return this._post(this.config.world_add_url || "", body);
  }

  /**
   * The campaign's foes that are no plot foes, matching a search and the role and tier filters,
   * for the world picker (GM only).
   * @param {string} query
   * @param {import("./types.js").FoeFilters} [filters]
   * @returns {Promise<import("./types.js").WorldFoeListing>}
   */
  async fetchWorldFoes(query, { role, tier } = {}) {
    if (!this.config.world_foes_url) return { foes: [], truncated: false };
    const params = new URLSearchParams({ q: query });
    if (role) params.set("role", role);
    if (tier) params.set("tier", String(tier));
    return fetchJson(`${this.config.world_foes_url}?${params}`);
  }

  /**
   * The whole image of a character, foe or pet token the user sees, for the private viewer.
   * @param {string} tokenId
   * @returns {Promise<string | null>}
   */
  async fetchPortrait(tokenId) {
    if (!this.config.portrait_url) return null;
    const json = await fetchJson(this.config.portrait_url.replace("{id}", encodeURIComponent(tokenId)));
    return typeof json.image_url === "string" ? json.image_url : null;
  }

  /**
   * Campaign characters, NPCs and foes that can become tokens (GM only).
   * @returns {Promise<TokenSource[]>}
   */
  async fetchSources() {
    if (!this.config.sources_url) return [];
    const json = await fetchJson(this.config.sources_url);
    return Array.isArray(json.sources) ? json.sources : [];
  }

  /**
   * The campaign's 3D props for the prop picker (GM only), in library order.
   * @returns {Promise<import("./types.js").PropDef[]>}
   */
  async fetchProps() {
    if (!this.config.props_url) return [];
    const json = await fetchJson(this.config.props_url);
    return Array.isArray(json.props) ? json.props : [];
  }

  /** The socket's URL; `?v=` names the protocol version of this JavaScript. */
  _socketUrl() {
    const path = this.config.ws_url;
    const url = `${path}${path.includes("?") ? "&" : "?"}v=${PROTOCOL_VERSION}`;
    if (/^wss?:\/\//.test(url)) return url;
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}${url}`;
  }

  /**
   * The server speaks another protocol version: no reconnect, nothing more is sent or applied,
   * and whoever listens to `protocol` (`ProtocolReload`) reloads the page. Told once. `lost`:
   * changes were waiting for the connection; that server takes none of them.
   */
  _outdate() {
    if (this.outdated) return;
    this.outdated = true;
    window.clearTimeout(this._reconnectTimer);
    window.clearTimeout(this._heartbeatTimer);
    this.socket?.close();
    const lost = this.queuedCount > 0;
    this._queuedUpdates.clear();
    this._queuedDeletes.clear();
    this._queuedCreates.length = 0;
    this._pendingPreviews.clear();
    this.emit("status", "outdated");
    this.emit("protocol", { matches: false, lost });
  }

  /**
   * Send a heartbeat with the latency measured so far, and schedule the next one. Viewers send
   * it too: it is the only thing they send.
   */
  _heartbeat() {
    window.clearTimeout(this._heartbeatTimer);
    const socket = this.socket;
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    const first = this._heartbeatAt === 0 || this.rtt === null;
    this._heartbeatAt = performance.now();
    socket.send(JSON.stringify({ type: "presence.ping", t: this._heartbeatAt, rtt: this.rtt }));
    const delay = document.visibilityState === "hidden" ? HEARTBEAT_HIDDEN_MS : first ? HEARTBEAT_FIRST_MS : HEARTBEAT_MS;
    this._heartbeatTimer = window.setTimeout(() => this._heartbeat(), delay);
  }

  /**
   * The answer to a heartbeat: one more round trip sample for the smoothed latency.
   * @param {unknown} sent  the heartbeat's `t`
   */
  _pong(sent) {
    if (typeof sent !== "number") return;
    const sample = performance.now() - sent;
    if (!(sample >= 0 && sample < 60000)) return;
    this.rtt = Math.round(this.rtt === null ? sample : this.rtt + (sample - this.rtt) * RTT_SMOOTHING);
  }

  /**
   * Send a message the user's action made now.
   * @param {Record<string, any>} message
   * @returns {boolean} false when it could not be sent (the caller may queue it)
   */
  _send(message) {
    // Dropped, not queued: a change to a read-only table would never be accepted.
    if (this.readOnly) return true;
    return this._transmit(message);
  }

  /**
   * Put a message on the socket, read-only or not: for what was made before the table became
   * read-only (the queue, pending previews).
   * @param {Record<string, any>} message
   */
  _transmit(message) {
    const socket = this.socket;
    if (!socket || socket.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify(message));
    return true;
  }

  _emitQueued() {
    this.emit("queued", this.queuedCount);
  }

  /** Send what was queued while offline; called right after the store applied `state`. */
  _flushQueue() {
    const creates = this._queuedCreates.splice(0);
    const deletes = [...this._queuedDeletes];
    const updates = [...this._queuedUpdates];
    this._queuedDeletes.clear();
    this._queuedUpdates.clear();
    for (const message of creates) this._transmit(message);
    for (const id of deletes) this._transmit({ type: "object.delete", id });
    for (const [id, patch] of updates) {
      // A queued playback change takes effect now: re-base it, or every client would jump
      // ahead by the length of the outage.
      const playback = patch.data && patch.data.playback;
      if (playback && typeof playback === "object") {
        patch.data = { ...patch.data, playback: { ...playback, updated_at: serverClock.now() } };
      }
      this._transmit({ type: "object.update", id, patch });
    }
  }

  _flushPreviews() {
    if (this._previewTimer) return;
    const now = performance.now();
    let wait = Infinity;
    for (const [id, patch] of this._pendingPreviews) {
      const due = (this._lastPreview.get(id) || 0) + PREVIEW_INTERVAL_MS;
      if (due <= now) {
        this._pendingPreviews.delete(id);
        this._lastPreview.set(id, now);
        this._send({ type: "object.preview", id, patch });
      } else {
        wait = Math.min(wait, due - now);
      }
    }
    this._lastPreview.forEach((time, id) => {
      if (now - time > PREVIEW_INTERVAL_MS && !this._pendingPreviews.has(id)) this._lastPreview.delete(id);
    });
    if (wait !== Infinity) {
      this._previewTimer = window.setTimeout(() => {
        this._previewTimer = 0;
        this._flushPreviews();
      }, wait);
    }
  }

  _scheduleReconnect() {
    const base = Math.min(RECONNECT_MAX_MS, RECONNECT_MIN_MS * 2 ** this._attempt);
    this._attempt += 1;
    const delay = base * (0.75 + Math.random() * 0.5);
    this._reconnectTimer = window.setTimeout(() => this.connect(), delay);
  }
}

/**
 * Merge two patches like the server does: top-level keys replace, `data` merges shallowly.
 * @param {ObjectPatch | undefined} base
 * @param {ObjectPatch} patch
 * @returns {ObjectPatch}
 */
function mergePatch(base, patch) {
  if (!base) return { ...patch };
  const merged = { ...base, ...patch };
  if (base.data && patch.data) merged.data = { ...base.data, ...patch.data };
  return merged;
}

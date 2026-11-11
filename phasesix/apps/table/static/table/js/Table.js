// @ts-check
import { AccessDialog } from "./AccessDialog.js";
import { AdventurePicker } from "./AdventurePicker.js";
import { AddMenu } from "./AddMenu.js";
import { Camera, insideScrollable } from "./Camera.js";
import { CharacterPanel } from "./CharacterPanel.js";
import { Cloth } from "./Cloth.js";
import { ClothPattern } from "./ClothPattern.js";
import { CombatTracker, mayControl } from "./CombatTracker.js";
import { ContextMenu } from "./ContextMenu.js";
import { DiceLog } from "./DiceLog.js";
import { DicePanel } from "./DicePanel.js";
import { DiceTray } from "./DiceTray.js";
import { CursorSection } from "./CursorSection.js";
import { activeTokenTrailStyle, applyEffectClasses, effectEnabled, effectsReduced, EFFECTS_EVENT } from "./effectSettings.js";
import { CursorShare, GhostCursors, shareCursor } from "./GhostCursors.js";
import { GmActions } from "./GmActions.js";
import { Hud } from "./Hud.js";
import { t } from "./i18n.js";
import { ImageEffects } from "./ImageEffects.js";
import { InitiativePrompt } from "./InitiativePrompt.js";
import { Inspector } from "./Inspector.js";
import { LooksPanel } from "./LooksPanel.js";
import { MapPanel } from "./MapPanel.js";
import { MarkerStylePicker } from "./MarkerStylePicker.js";
import { MeasureBar } from "./MeasureBar.js";
import { MeasureLabels } from "./MeasureLabels.js";
import { battlemapAt, snapDrop, snapMove } from "./objects/grid.js";
import { audioMasterVolume } from "./objects/AudioMasterVolume.js";
import { MARKER_STYLES, markerColor } from "./objects/markerStyles.js";
import { icon } from "./objects/icons.js";
import { COLORS, LINE_HEIGHT, lineBox, MEASURE_KIND, MIN_EXTENT, newMeasureBox } from "./objects/measure.js";
import { ObjectStore } from "./ObjectStore.js";
import { OffscreenObjects } from "./OffscreenObjects.js";
import { PATH_KIND, setPathCameraScale } from "./objects/PathObject.js";
import { PathBar } from "./PathBar.js";
import { PathTool } from "./PathTool.js";
import { Pings, readPingStyle } from "./Ping.js";
import { PropLayer } from "./PropLayer.js";
import { PropPicker } from "./PropPicker.js";
import { RememberedLooks } from "./rememberedLooks.js";
import { showCredits } from "./props/credits.js";
import { hasCredit, propLibrary } from "./props/library.js";
import { Rulers, RulerTool } from "./Ruler.js";
import { SavedViewsMenu } from "./SavedViewsMenu.js";
import { Selection } from "./Selection.js";
import { rotatedBounds } from "./selectionGeometry.js";
import { SettingsDialog } from "./SettingsDialog.js";
import { Showcase } from "./Showcase.js";
import { StepArrows } from "./StepArrows.js";
import { TableEffects } from "./TableEffects.js";
import { soundGate } from "./SoundGate.js";
import { readHealth } from "./objects/token.js";
import { TokenObject } from "./objects/TokenObject.js";
import { TokenMotion, TokenTrails } from "./tokenMotion.js";
import { TokenTrailRenderer } from "./TokenTrailRenderer.js";
import { tokenLooks } from "./objects/tokenFrames.js";
import { sourceLink, TokenPicker } from "./TokenPicker.js";
import { isTouch, TOUCH_SLOP, TouchGestures, touchTarget } from "./TouchGestures.js";
import { Transformer } from "./Transformer.js";
import { Uploader } from "./Uploader.js";
import { setUserColor, setUserColors, userColor } from "./userColors.js";
import { WorldPicker } from "./WorldPicker.js";
import { allowedLook, playerMay, readPermissions } from "./permissions.js";

/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").ServerMessage} ServerMessage */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./types.js").Transform} Transform */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./types.js").DicePrefsConfig} DicePrefsConfig */
/** @typedef {import("./types.js").OwnCharacter} OwnCharacter */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Layers from bottom to top. */
const LAYERS = /** @type {Layer[]} */ (["map", "objects", "tokens"]);
const CLICK_TOLERANCE = 3;
/** A left press or touch held this long without moving pings its spot. */
const LONG_PRESS_MS = 500;
/** Two taps at most this far apart in time (ms) and space (CSS px) are a double-tap. */
const DOUBLE_TAP_MS = 300;
const DOUBLE_TAP_DISTANCE = 30;
/** A touch ping or long-press menu buzzes this long (ms) where the device can vibrate. */
const PING_VIBRATE_MS = 15;
/**
 * Moving this far (px) cancels a long press: the drag and marquee threshold, so a press either
 * drags or pings, never both. A finger may move TOUCH_SLOP.
 */
const LONG_PRESS_TOLERANCE = CLICK_TOLERANCE;
const ZOOM_STEP = 1.25;
/** Arrow keys, WASD and hjkl pan this fast (screen px/s), with Shift `KEY_PAN_FAST`. */
const KEY_PAN_SPEED = 600;
const KEY_PAN_FAST = 1800;
/**
 * Direction the view moves for each pan key (the camera moves the other way), by `event.code`:
 * the key's position, so AZERTY gets ZQSD and Shift does not change the key on keyup. Bare
 * letters are reserved for panning; other table shortcuts take a modifier (M is older).
 */
const KEY_PAN_DIRECTIONS = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
  KeyA: [-1, 0],
  KeyD: [1, 0],
  KeyW: [0, -1],
  KeyS: [0, 1],
  KeyH: [-1, 0],
  KeyL: [1, 0],
  KeyK: [0, -1],
  KeyJ: [0, 1],
};
/** Offset in world px between copies pasted again at the same spot. */
const PASTE_CASCADE = 32;
/** The server copies at most this many objects per request. */
const MAX_COPY = 50;
/** Custom clipboard type next to `text/plain`, with the same JSON. */
const OBJECTS_MIME = "application/x-phasesix-table-objects";
/** World size of a new note, as the server's default. */
const NOTE_SIZE = { width: 240, height: 180 };
const MARKER_SIZE = 64;
/** Elements inside the table that handle their own pointer input. */
const INTERACTIVE = "button, input, select, textarea, label, a, [contenteditable='true'], [contenteditable='plaintext-only']";

/**
 * @typedef {Object} Marquee
 * @property {number} pointerId
 * @property {number} startX  client coordinates
 * @property {number} startY
 * @property {boolean} additive  shift was held: add to the selection
 * @property {TableObject | null} clickTarget  object under the press, selected on a click if eligible
 * @property {boolean} dragged
 */

/**
 * The virtual table: builds the DOM inside the root element and wires camera, store, sync,
 * selection, transformer and uploader together.
 *
 * `role` "viewer" (config, or `me.role` in the state) shows the table read-only: every press pans,
 * nothing selects, pings, measures, rolls or opens a menu, and the HUD keeps only the camera
 * controls next to a "View only" badge. "denied", or the socket's 4403 close, shows the
 * `AccessDialog` instead of connecting.
 */
export class Table {
  /**
   * @param {HTMLElement} root
   * @param {{sync: Sync, players?: Player[], maxUploadMb?: number, characterPanelUrl?: string, foePanelUrl?: string, petPanelUrl?: string,
   *   myCharacters?: OwnCharacter[], dicePrefs?: DicePrefsConfig | null, diceLogUrl?: string,
   *   tablePrefs?: import("./types.js").TablePrefsConfig | null,
   *   role?: import("./types.js").ConfigMe["role"], loginUrl?: string | null, backUrl?: string | null}} options
   */
  constructor(root, {
    sync,
    players = [],
    maxUploadMb,
    characterPanelUrl,
    foePanelUrl,
    petPanelUrl,
    myCharacters = [],
    dicePrefs = null,
    diceLogUrl,
    tablePrefs = null,
    role,
    loginUrl = null,
    backUrl = null,
  }) {
    this.root = root;
    this.sync = sync;
    /** The page config's role; the state's `me.role` can make the user a viewer too. */
    this.role = role || null;
    /** @type {AccessDialog | null} built when access is denied */
    this.accessDialog = null;
    this._access = { loginUrl, backUrl };
    if (this.role === "viewer") {
      // Nothing to roll, no sheets to open, no dice preferences to save.
      characterPanelUrl = foePanelUrl = petPanelUrl = undefined;
      myCharacters = [];
      dicePrefs = null;
      tablePrefs = null;
    }
    /** Display names of the campaign's players ("mara (Sir Aldric)") for ping labels. */
    this.playerNames = new Map(players.map((player) => [player.user_id, player.name]));
    /** The user's own characters: a player may open only these in the character panel. */
    this.myCharacters = myCharacters;
    root.classList.add("table-root");

    this.viewport = div("table-viewport");
    this.viewport.tabIndex = 0;
    this.viewport.setAttribute("aria-label", t("table.aria"));
    /** Background dots: their own compositor layer, moved by the camera like the world. */
    this.dots = div("table-dots");
    this.world = div("table-world");
    /** @type {Record<string, HTMLElement>} */
    this.layers = {};
    for (const layer of LAYERS) {
      this.layers[layer] = div(`table-layer table-layer--${layer}`);
      this.world.append(this.layers[layer]);
    }
    this.overlay = div("table-overlay");
    this.marqueeElement = div("table-marquee");
    this.marqueeElement.hidden = true;
    this.marqueeModeLabel = div("table-marquee__mode");
    this.marqueeElement.append(this.marqueeModeLabel);
    this.overlay.append(this.marqueeElement);
    /** @type {Pings | null} set right after the camera exists */
    this.pings = null;
    /** The world rectangle a running `glideTo` ends on, or null. */
    /** @type {{x: number, y: number, width: number, height: number} | null} */
    this._glideTarget = null;
    this.viewport.append(this.dots, this.world, div("table-vignette"), this.overlay);
    root.append(this.viewport);

    this.camera = new Camera(this.viewport, this.world, this.dots);
    /** The table cloth beneath the dot grid: colour and optional image. */
    this.cloth = new Cloth({ viewport: this.viewport, camera: this.camera });
    this.viewport.prepend(this.cloth.element);
    /** A bundled pattern over the cloth's colour and cover image. */
    this.clothPattern = new ClothPattern({ viewport: this.viewport, camera: this.camera });
    this.cloth.element.after(this.clothPattern.element);
    /** The animated effect over the table (rain, fog, ...), when the GM chose one. */
    this.effects = new TableEffects({ viewport: this.viewport, world: this.world, camera: this.camera });
    this.pings = new Pings({ overlay: this.overlay, camera: this.camera });
    /** Everyone else's mouse pointers, while the GM shares them (`table.cursors`). */
    this.ghostCursors = new GhostCursors({ overlay: this.overlay, camera: this.camera });
    /** Whether the table shares ghost cursors (the GM's switch). */
    this.cursorsOn = true;
    /** Whether the connection is up: the user's pointer is only sent then. */
    this._online = false;
    /** Sends the user's own pointer, unless they are a viewer or switched it off here. */
    this.cursorShare = new CursorShare({
      viewport: this.viewport,
      camera: this.camera,
      send: (x, y) => this.sync.cursor(x, y),
      leave: () => this.sync.cursorLeave(),
      allowed: () => this._online && this.cursorsOn && !this.isViewer && shareCursor(),
    });
    this.store = new ObjectStore();
    this.tokenMotion = new TokenMotion();
    this.tokenTrails = new TokenTrails();
    this.trailRenderer = new TokenTrailRenderer({ world: this.world });
    /** Token ids whose visual positions are still catching up to server positions. */
    /** @type {Set<string>} */
    this._movingTokens = new Set();
    /** @type {Map<string, string | null>} */
    this._motionColors = new Map();
    /** @type {Map<string, number>} */
    this._lastTokenMover = new Map();
    /** @type {Map<string, {point: {x: number, y: number}, at: number}>} */
    this._trailOrigins = new Map();
    this._motionFrame = 0;
    /** @type {string | null} */
    this._serverMotionId = null;
    /** @type {number | null} */
    this._serverMoverId = null;
    this._applyingServerMessage = false;
    this._trailRendererDestroyed = false;
    this._trailStyle = activeTokenTrailStyle();
    this._tickTokenMotion = this._tickTokenMotion.bind(this);
    this._refreshTokenMotion = this._refreshTokenMotion.bind(this);
    this._trailScale = this.camera.scale;
    this.trailRenderer.setScale(this._trailScale);
    this.camera.on("change", (camera) => this._syncTrailScale(camera.scale));
    window.addEventListener(EFFECTS_EVENT, this._refreshTokenMotion);
    window.addEventListener("storage", this._refreshTokenMotion);
    this._motionQuery = window.matchMedia?.("(prefers-reduced-motion: reduce)") || null;
    this._motionQuery?.addEventListener?.("change", this._refreshTokenMotion);
    window.addEventListener("pagehide", (event) => {
      if (event.persisted) this._clearTokenMotion();
      else this._destroyTokenMotion();
    });
    /** Animated effects on single images and battlemaps (`data.effect`). */
    this.imageEffects = new ImageEffects({ store: this.store, camera: this.camera });
    /** Pauses the animations of objects well outside the view. */
    this.offscreen = new OffscreenObjects({ store: this.store, camera: this.camera });
    /** The 3D props: one three.js canvas between the objects and the tokens layer. */
    this.propLayer = new PropLayer({
      world: this.world,
      viewport: this.viewport,
      camera: this.camera,
      store: this.store,
      before: this.layers.tokens,
      poolsBefore: this.layers.objects,
    });
    /** Measuring lines: the ruler tool's, everyone else's and a dragged token's trail. */
    this.rulers = new Rulers({
      overlay: this.overlay,
      camera: this.camera,
      objects: () => this.store.all().map((object) => object.data),
    });
    this.rulerTool = new RulerTool({
      rulers: this.rulers,
      camera: this.camera,
      viewport: this.viewport,
      userId: () => this.store.me.user_id,
      send: (from, to) => this.sync.ruler(from, to),
      clear: () => this.sync.rulerClear(),
      keep: (from, to) => this.addMeasureLine(from, to),
    });

    this.selection = new Selection(`table-selection-mode:${window.location.pathname}`);
    this.hud = new Hud(root, {
      onZoomIn: () => this._zoomStep(ZOOM_STEP),
      onZoomOut: () => this._zoomStep(1 / ZOOM_STEP),
      onFit: () => this.fitAll(),
      onEnableSound: () => soundGate.unlock(),
      onToggleCharacter: () => this.toggleMyCharacter(),
      onPortrait: () => {
        const [character] = this.myCharacters;
        if (character) this.showPrivatePortrait(character.id);
      },
      onToggleRuler: () => this.setRulerMode(!this.rulerTool.active),
      onViews: () => (this.savedViewsMenu.enabled ? this.savedViewsMenu.toggle() : this.goToStartView()),
      onToggleDiceLog: () => this.diceLog?.toggle(),
      onToggleSelectionMode: () => this.selection.setMode(this.selection.mode === "tokens" ? "all" : "tokens"),
    });
    this.selection.on("mode", () => this._showSelectionMode());
    this._showSelectionMode();
    /** @type {import("./types.js").StartView | null} where the camera starts, see `goToStartView` */
    this.startView = null;
    /** @type {import("./types.js").SavedView[]} the user's own named views (`state.saved_views`) */
    this.savedViews = [];
    this.savedViewsMenu = new SavedViewsMenu(root, this.hud.views, {
      go: (view) => this.goToView(view),
      save: (name) => this.saveView(name),
      rename: (id, name) => this._setSavedViews(this.savedViews.map((view) => (view.id === id ? { ...view, name } : view))),
      remove: (id) => this._setSavedViews(this.savedViews.filter((view) => view.id !== id)),
      setStart: (view) => this.setStartView(view),
    });
    /** What players may create and change (`table.player_permissions`). */
    this.permissions = readPermissions(null);
    this.transformer = new Transformer({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.canEdit(object),
      canEditContent: (object) => this.canEditContent(object),
      snap: (object, box, free) => this._snap(object, box, free),
      onPathNode: (id, index) => this.pathTool.selectNode(id, index),
      trail: (from, to, radius = 0) => {
        if (from && to) {
          this.rulers.show("trail", { from, to, color: "rgba(255, 255, 255, 0.75)", dashed: true, requireMap: true, gap: radius });
          return;
        }
        this.rulers.remove("trail");
      },
    });
    /** Touch devices: arrows around the selected token step it one cell; `suspend()` hides them. */
    this.stepArrows = new StepArrows({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.canEdit(object),
      snap: (object, box) => this._snap(object, box),
    });
    this.mapPanel = new MapPanel({
      root,
      viewport: this.viewport,
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      canEditContent: (object) => this.canEditContent(object),
      onPatch: (id, patch, final) => {
        this.store.patchLocal(id, patch);
        if (final) this.sync.update(id, patch);
      },
      onFogReset: (id) => this.sync.fogReset(id),
      onRemoveBattlemap: (id) => this.sync.removeBattlemap(id),
    });
    /** Measure objects: their size labels, and the bar for changing a selected one. */
    this.measureLabels = new MeasureLabels(this.store);
    this.measureBar = new MeasureBar({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      canEdit: (object) => this.canEdit(object),
      may: (what) => this.may("measure", what),
      onPatch: (id, patch, final) => {
        this.store.patchLocal(id, patch);
        if (final) this.sync.update(id, patch);
      },
      onDelete: (id) => {
        this.sync.delete(id);
        this.selection.remove(id);
      },
    });
    /** Paths: the GM's pen tool, edit mode, and the bar of a selected path. */
    /** The last look given to a note or path, for the next one (`addNote`, the path tool). */
    this.looks = new RememberedLooks(() => this.store.table?.id);
    this.pathTool = new PathTool({
      world: this.world,
      viewport: this.viewport,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.canEdit(object),
      // A player's new path takes only the remembered look they may set (permissions.js).
      look: () => this._allowedLook("path", this.looks.get("path")),
      onChange: () => {
        this.pathBar?.update();
        // Edit mode swaps the selection frame for the node grips.
        this.transformer.scheduleUpdate();
      },
    });
    this.pathBar = new PathBar({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      tool: this.pathTool,
      canEdit: (object) => this.canEdit(object),
      canDelete: () => this.may("path", "create"),
      may: (what) => this.may("path", what),
      onPatch: (id, patch, final) => {
        this.store.patchLocal(id, patch);
        if (!final) return;
        this.sync.update(id, patch);
        this.looks.remember("path", patch.data);
      },
      onDelete: (id) => {
        this.sync.delete(id);
        this.selection.remove(id);
      },
    });
    this.camera.on("change", (camera) => setPathCameraScale(camera.scale));
    this.actions = new GmActions(this.store, sync, (object, change) => this.looks.remember(object.kind, change.data), {
      noteLook: (change) => this._allowedLook("note", change),
      canArrange: (object) => this.canEdit(object),
    });
    this.inspector = new Inspector({
      root,
      store: this.store,
      selection: this.selection,
      actions: this.actions,
      players,
      camera: this.camera,
      canEdit: (object) => this.canEdit(object),
      playerMay: (what) => this.may("note", what),
      editsAll: () => this.permissions.edit_all,
    });
    this.menu = new ContextMenu(root);
    this.markerPicker = new MarkerStylePicker({
      root,
      labels: {
        title: t("marker.title"), chooseGroup: t("marker.chooseGroup"), chooseStyle: t("marker.chooseStyle"),
        back: t("marker.back"), cancel: t("marker.cancel"),
        groups: { position: t("marker.group.position"), effect: t("marker.group.effect") },
        styles: Object.fromEntries(Object.entries(MARKER_STYLES).map(([group, styles]) => [
          group, Object.fromEntries(styles.map((style) => [style, t(`marker.style.${style}`)])),
        ])),
      },
    });
    /** The turn order at the top centre while a combat runs. */
    this.combat = new CombatTracker({
      root,
      store: this.store,
      send: (request) => this.sync.combat(request),
      onChange: () => this._applyTurn(),
    });
    /** A player's call to roll for their tokens that joined the combat. */
    this.initiativePrompt = new InitiativePrompt({ root, tracker: this.combat });
    /** The character sheet fly-in; missing in the dev harness, which has no sheet pages. */
    this.characterPanel = characterPanelUrl
      ? new CharacterPanel({
          root,
          urlTemplate: characterPanelUrl,
          foeUrlTemplate: foePanelUrl,
          petUrlTemplate: petPanelUrl,
          onClose: () => this._syncCharacterButton(),
          onPortrait: (characterId) => this.showPrivatePortrait(characterId),
          onNotice: (message) => this.hud.notify(message, "error"),
        })
      : null;
    this.hud.setCharacter(!!this.characterPanel && myCharacters.length > 0, false);
    this._syncCharacterLook();
    // The badge's portrait and health follow the character's token on the table.
    if (myCharacters.length) {
      /** @param {TableObject} object */
      const ownToken = (object) => {
        if (object.kind === "token" && this.myCharacters.some((own) => own.id === object.data.character_id)) this._syncCharacterLook();
      };
      for (const event of /** @type {const} */ (["added", "changed", "removed"])) this.store.on(event, ownToken);
      this.store.on("state", () => this._syncCharacterLook());
    }
    this.tokenPicker = new TokenPicker({
      root,
      viewport: this.viewport,
      camera: this.camera,
      sync,
      onError: (message) => this.hud.notify(message, "error"),
      onShowcase: (source) => this.showcaseSource(source),
      snapDrop: (at) => this._snapDrop(at),
    });
    this.propPicker = new PropPicker({
      root,
      viewport: this.viewport,
      camera: this.camera,
      sync,
      layer: this.propLayer,
      onError: (message) => this.hud.notify(message, "error"),
    });
    this.adventurePicker = new AdventurePicker({
      root,
      sync,
      onError: (message) => this.hud.notify(message, "error"),
      onCreated: (object) => {
        this.store.upsert(object);
        this.selection.set([object.id]);
        this.glideTo(object);
      },
    });
    this.worldPicker = new WorldPicker({
      root,
      sync,
      snapDrop: (at) => this._snapDrop(at),
      onError: (message) => this.hud.notify(message, "error"),
      onCreated: (object) => {
        this.store.upsert(object);
        this.selection.set([object.id]);
        this.glideTo(object);
      },
    });
    this.showcase = new Showcase({
      root,
      isGm: () => this.store.me.is_gm,
      onHideAll: () => this.sync.showcase(null),
    });
    /** @type {(() => void) | null} */
    this._busyToast = null;
    this.uploader = new Uploader({
      viewport: this.viewport,
      camera: this.camera,
      sync,
      enabled: () => this.store.me.is_gm,
      maxUploadMb,
      onUploaded: (object) => {
        this.store.upsert(object);
        this.selection.set([object.id]);
      },
      onError: (message) => this.hud.notify(message, "error"),
      onBusy: (busy) => {
        this._busyToast?.();
        this._busyToast = busy ? this.hud.notify(t("upload.busy"), "info", true) : null;
      },
      onPasteText: (text, at) => this._pasteObjects(text, at),
    });
    /** The last paste of copied objects, to cascade the next one at the same spot. */
    /** @type {{text: string, at: {x: number, y: number}, count: number} | null} */
    this._lastPaste = null;
    this.dice = new DiceTray({ root, viewport: this.viewport, camera: this.camera, store: this.store, players });
    // The server supplies this URL only to users allowed to read campaign rolls.
    // Without it there is no panel or live-roll cache, but DiceTray still animates.
    this.diceLog = diceLogUrl
      ? new DiceLog({ root, url: diceLogUrl, onChange: (state) => this.hud.setDiceLog(state) })
      : null;
    /** The user's dice preferences (settings dialog), when the page has the endpoint. */
    this.dicePanel = dicePrefs
      ? new DicePanel({
          tray: this.dice,
          url: dicePrefs.url,
          csrfToken: dicePrefs.csrfToken,
          initial: dicePrefs.initial,
          userId: () => this.store.me.user_id,
          notify: (message) => this.hud.notify(message, "error"),
        })
      : null;
    /** How the user's own pings look here (the server sends it with them to everyone else). */
    this.pingStyle = readPingStyle(tablePrefs?.initial?.ping_style);
    /** The user's token frame (settings dialog), when the page has the endpoint. */
    this.looksPanel = tablePrefs
      ? new LooksPanel({
          url: tablePrefs.url,
          csrfToken: tablePrefs.csrfToken,
          initial: tablePrefs.initial,
          previewName: myCharacters[0]?.name || "",
          onFrame: (frame) => this._showOwnFrame(frame),
          onPingStyle: (style) => (this.pingStyle = style),
          onColor: (color) => {
            setUserColor(this.store.me.user_id, color);
            this.cursorSection?.recolor();
            this.hud.presence.refresh();
          },
          userId: () => this.store.me.user_id,
          notify: (message) => this.hud.notify(message, "error"),
        })
      : null;
    /** The Appearance tab's cursor section: share the own pointer or not (on this device). */
    /** @type {CursorSection | null} */
    this.cursorSection = null;
    if (this.looksPanel) {
      this.cursorSection = new CursorSection({
        looks: this.looksPanel,
        userId: () => this.store.me.user_id,
        onShare: (share) => share || this.cursorShare.stop(),
      });
      const section = this.cursorSection;
      this.looksPanel.addSection(section.element, (prefs) => section.show(prefs));
    }
    this.settings = new SettingsDialog({
      root,
      button: this.hud.settings,
      sync,
      dicePanel: this.dicePanel,
      looksPanel: this.looksPanel,
      maxUploadMb,
      notify: (message) => this.hud.notify(message, "error"),
    });
    this.addMenu = new AddMenu(root, this.hud.add, this._addEntries(), {
      onFiles: (files) => this.uploader.uploadFiles(files, this.camera.center()),
    });

    /** @type {Marquee | null} */
    this._marquee = null;
    this._spaceHeld = false;
    /** Codes of the keys held for a keyboard pan (`_setPanKey`). @type {Set<string>} */
    this._panKeysHeld = new Set();
    this._keyPanFast = false;
    /** A press that pings its spot when held, or opens the context menu by touch (see `_startLongPress`). */
    /** @type {{pointerId: number, x: number, y: number, tolerance: number, touch: boolean, timer: number,
     *   selection: string[], object: TableObject | null} | null} */
    this._longPress = null;
    /**
     * The finger on the table that may become a tap, and the last tap: two of them make a
     * double-tap (see `_onTouchTapEnd`).
     * @type {{pointerId: number, x: number, y: number, moved: boolean} | null}
     */
    this._touchTap = null;
    /** @type {{x: number, y: number, at: number} | null} */
    this._lastTap = null;
    /** When the last tap ended: the browser's dblclick that follows two taps is ignored. */
    this._lastTapAt = -Infinity;
    /**
     * A finger that pans the table from empty space or an object it may not move: released
     * within TOUCH_SLOP, it taps (selects that object or clears the selection).
     * @type {{pointerId: number, x: number, y: number, object: TableObject | null, moved: boolean} | null}
     */
    this._touchPan = null;
    /** The ring under the cursor that fills while a press is held. */
    this.pressRing = div("table-press-ring");
    this.pressRing.hidden = true;
    this.pressRing.innerHTML =
      '<svg viewBox="0 0 36 36" aria-hidden="true"><circle class="table-press-ring__track" cx="18" cy="18" r="15"/>' +
      '<circle class="table-press-ring__fill" cx="18" cy="18" r="15" pathLength="100"/></svg>';
    this.overlay.append(this.pressRing);
    /** When the last long press fired: the browser's touch context menu that follows is ignored. */
    this._longPressAt = 0;
    /** Whether the current (or last) press turned into a ping or opened the menu. */
    this._pressFired = false;

    this._bindStore();
    // Before the table's own pointerdown (`_bindInput`): a second finger becomes a pinch, nothing else.
    this.touch = new TouchGestures({
      viewport: this.viewport,
      root,
      camera: this.camera,
      onStart: () => this._onPinchStart(),
      onEnd: () => this.stepArrows.suspend(false),
    });
    this._bindInput();
    this.camera.on("change", (camera) => this.hud.setZoom(camera.scale));
    this.hud.setZoom(this.camera.scale);
    sync.on("status", (status) => {
      this.hud.setStatus(status);
      this._online = status === "open";
      // Who is still there comes back with their next move, and with the next state.
      if (!this._online) {
        this._clearTokenMotion();
        this.ghostCursors.clear();
        this.cursorShare.shown = false;
        this.hud.presence.set(null);
      }
      if (status === "open") this._queuedNotice = false;
      if (status === "denied") this.denyAccess();
    });
    sync.on("message", (message) => {
      if (this._onLiveMessage(message)) return;
      // The sync answers its own paste and create requests, and its heartbeats.
      if (message.type === "object.duplicated" || message.type === "object.created" || message.type === "presence.pong") return;
      if (message.type === "presence") {
        this.hud.presence.set(message.people);
        return;
      }
      // The showcase and dice rolls are no table objects: they bypass the store.
      if (message.type === "showcase") {
        this.showcase.set(message.showcase);
        return;
      }
      if (message.type === "dice.rolled") {
        this._onDiceRolled(message);
        return;
      }
      if (message.type === "combat") {
        this.combat.set(message.combat);
        return;
      }
      // Only the user's own views, to all of the user's tabs.
      if (message.type === "saved_views.updated") {
        this._showSavedViews(message.saved_views);
        return;
      }
      if (message.type === "looks") {
        setUserColors(message.looks?.colors);
        tokenLooks.set(message.looks);
        this.hud.presence.refresh();
        return;
      }
      // The server rolls no dice for this campaign: the tracker asks for the result instead.
      if (message.type === "error" && message.code === "combat.manual") {
        this.combat.manualNeeded();
        return;
      }
      // Prop definitions first, so the prop objects of the state find theirs.
      if (message.type === "state") {
        this._clearTokenMotion();
        // Load the saved master before constructing any playing audio objects.
        audioMasterVolume.setUser(message.me.user_id);
        propLibrary.set(message.props);
        setUserColors(message.looks?.colors);
        tokenLooks.set(message.looks);
      }
      this._applyStoreMessage(message);
      if (message.type === "state") {
        this.showcase.set(message.showcase || null);
        this.combat.set(message.combat || null);
        this.hud.presence.set(message.presence, message.me.presence_key);
        this._showSavedViews(message.saved_views);
      }
    });
    /** Whether the user was told that changes wait for the connection (once per outage). */
    this._queuedNotice = false;
    sync.on("queued", () => {
      if (this._queuedNotice) return;
      this._queuedNotice = true;
      this.hud.notify(t("status.queued"));
    });
    // Token frames follow the users' choices; their motion stops with "reduce effects" or the
    // Performance tab's switch (CSS, by the root's classes).
    tokenLooks.on("change", () => this._refreshFrames());
    applyEffectClasses(document.body);
    let pathMotions = effectEnabled("path-motions");
    const reduceEffects = () => {
      root.classList.toggle("is-effects-reduced", effectsReduced());
      // Path motions are chosen when a path renders (pathMotions.activeMotion).
      const motions = effectEnabled("path-motions");
      if (motions === pathMotions) return;
      pathMotions = motions;
      for (const object of this.store.all()) if (object.kind === PATH_KIND) object.renderContent();
    };
    reduceEffects();
    window.addEventListener(EFFECTS_EVENT, reduceEffects);
    window.addEventListener("storage", reduceEffects);
    window.matchMedia?.("(prefers-reduced-motion: reduce)").addEventListener?.("change", reduceEffects);
    soundGate.install();
    soundGate.on("change", (blocked) => this.hud.setSoundHint(blocked));
  }

  /** Open the connection; the server answers with the full state. */
  start() {
    if (this.role === "denied") {
      this.denyAccess();
      return;
    }
    if (this.isViewer) this._applyViewer();
    this.sync.connect();
    this.viewport.focus({ preventScroll: true });
  }

  /** Read-only: a viewer sees what players see and changes nothing. */
  get isViewer() {
    return this.role === "viewer" || this.store.me.role === "viewer";
  }

  /** The user may not see this table (any more): the access dialog, and nothing else works. */
  denyAccess() {
    this._destroyTokenMotion();
    this.hud.setStatus("denied");
    this.root.classList.add("is-denied");
    this.selection.clear();
    this._showSelectionMode();
    if (!this.accessDialog) this.accessDialog = new AccessDialog(this.root, this._access);
    this.accessDialog.open();
  }

  /** Strip the HUD down to the camera controls and show the "View only" badge. */
  _applyViewer() {
    this.root.classList.add("is-viewer");
    this.hud.setViewOnly(true);
    this.hud.setAdd(false);
    // Viewers too get the settings: their Performance tab.
    this.hud.settings.hidden = false;
    this.setRulerMode(false);
    this.selection.clear();
    this._showSelectionMode();
    this.menu.close();
  }

  /**
   * Whether the local user may move / resize / rotate the object: the GM any unlocked one, a
   * player the unlocked ones they control, or every unlocked one they see while the GM lets
   * players edit everything. The server checks again.
   * @param {TableObject} object
   */
  canEdit(object) {
    const { me } = this.store;
    const { locked, hidden, fogged, controlled_by: controlledBy } = object.data;
    if (object.kind === "marker") return !locked && !this.isViewer && (me.is_gm || (me.user_id != null && object.data.created_by_id === me.user_id));
    if (locked || this.isViewer) return false;
    if (me.is_gm) return true;
    return !hidden && !fogged && me.user_id !== null && (this.permissions.edit_all || controlledBy.includes(me.user_id));
  }

  /**
   * Whether the local user may change the object's `data` in place (note text, grid, playback,
   * border, ...): the GM any, a player the text of the notes they may move while the GM allows
   * it, or the data of everything they may move while they edit everything. The server agrees.
   * @param {TableObject} [object]
   */
  canEditContent(object) {
    if (this.store.me.is_gm) return true;
    if (!object || !this.canEdit(object)) return false;
    if (object.kind === "marker") return true;
    return this.permissions.edit_all || (object.kind === "note" && this.may("note", "text"));
  }

  /**
   * Whether the local user may copy or delete the object: the GM any, a player the objects they
   * may move that are measures or of a kind they may create (every kind while they edit
   * everything). The server agrees.
   * @param {TableObject} object
   */
  canCopyOrDelete(object) {
    if (this.store.me.is_gm) return true;
    if (object.kind === "marker") return this.canEdit(object);
    return this.canEdit(object) && (object.kind === MEASURE_KIND || this.may(object.kind, "create"));
  }

  /**
   * Whether the local user may copy the object: as `canCopyOrDelete`, but players copy nothing
   * with an uploaded file (the server refuses it, so the table's storage can't be multiplied).
   * @param {TableObject} object
   */
  canCopy(object) {
    return this.canCopyOrDelete(object) && (this.store.me.is_gm || !hasUploadedFile(object.data));
  }

  /**
   * The part of a remembered look the local user may set on a new object: all for the GM.
   * @template {Record<string, any>} T
   * @param {"note" | "path"} kind
   * @param {T} look
   * @returns {Partial<T>}
   */
  _allowedLook(kind, look) {
    return this.store.me.is_gm || this.permissions.edit_all ? look : allowedLook(this.permissions, kind, look);
  }

  /**
   * Whether the local user may create a kind (`create`) or set one of its properties; the GM
   * always, a player as the table's permissions say (see permissions.js): all while they edit
   * everything.
   * @param {string} kind
   * @param {string} what
   */
  may(kind, what) {
    return this.store.me.is_gm || this.permissions.edit_all || playerMay(this.permissions, kind, what);
  }

  /**
   * Whether the local user may open this token's character, foe or companion panel. The GM can
   * open any; players can open their own character and visible companion tokens. The server
   * checks again.
   * @param {TableObject | null | undefined} object
   * @returns {object is TableObject}
   */
  canOpenCharacter(object) {
    if (!this.characterPanel || !object || object.kind !== "token" || this.isViewer) return false;
    if (object.data.character_foe_id != null) {
      return this.characterPanel.hasPets && (this.store.me.is_gm ||
        (!object.data.hidden && !object.data.fogged &&
          this.myCharacters.some((character) => character.id === object.data.owner_character_id)));
    }
    const characterId = object.data.character_id;
    if (characterId === null || characterId === undefined) {
      return this.store.me.is_gm && this.characterPanel.hasFoes && object.data.foe_id != null;
    }
    return this.store.me.is_gm || this.myCharacters.some((character) => character.id === characterId);
  }

  /** @param {TableObject} object  a character, foe or pet token */
  openCharacter(object) {
    if (!this.canOpenCharacter(object)) return;
    const { character_foe_id: petId, character_id: characterId, foe_id: foeId, name } = object.data;
    if (petId != null) this.characterPanel?.openPet(object.id, petId, name);
    else if (characterId != null) this.characterPanel?.open(characterId, this._characterName(characterId) || name);
    else if (foeId != null) this.characterPanel?.openFoe(object.id, name);
    this._syncCharacterButton();
  }

  /** Show an already visible character image locally, without a showcase socket message.
   * @param {number} characterId
   */
  showPrivatePortrait(characterId) {
    const own = this.myCharacters.find((character) => character.id === characterId);
    const token = this.store.all().find((object) =>
      object.kind === "token" && object.data.character_id === characterId &&
      (this.store.me.is_gm || (!object.data.hidden && !object.data.fogged))
    );
    if (!own && !token) return;
    this.showcase.openPrivate({
      name: token?.data.name || own?.name || "",
      image_url: token?.data.full_image_url || own?.full_image_url ||
        token?.data.url || own?.image_url || null,
    });
  }

  /**
   * A character's name from its own token or the user's characters (a pet's token knows only
   * its owner's id).
   * @param {number} characterId
   */
  _characterName(characterId) {
    const token = this.store.all().find((object) => object.kind === "token" && object.data.character_id === characterId);
    return token?.data.name || this.myCharacters.find((character) => character.id === characterId)?.name || "";
  }

  /** The HUD's "my character" button: open the first own character, or close the panel. */
  toggleMyCharacter() {
    const panel = this.characterPanel;
    const [character] = this.myCharacters;
    if (!panel || !character) return;
    if (panel.isOpen && this.myCharacters.some((own) => own.id === panel.characterId)) {
      panel.close();
      return;
    }
    panel.open(character.id, character.name);
    this._syncCharacterButton();
  }

  /** The "my character" badge's name, portrait and health: from the character's token if it is on the table. */
  _syncCharacterLook() {
    const [character] = this.myCharacters;
    if (!character) return;
    const token = this.store.all().find((object) => object.kind === "token" && object.data.character_id === character.id);
    this.hud.setCharacterLook({
      name: character.name,
      image: token?.data.url || character.image_url || null,
      health: token ? readHealth(token.data.data) : null,
    });
  }

  _syncCharacterButton() {
    const panel = this.characterPanel;
    const ownOpen = !!panel?.isOpen && this.myCharacters.some((own) => own.id === panel.characterId);
    this.hud.setCharacter(!!panel && this.myCharacters.length > 0, ownOpen);
  }

  /** Zoom and pan so that every object is visible. */
  fitAll() {
    const objects = this.store.all();
    if (!objects.length) {
      this.camera.fitTo({ x: -400, y: -300, width: 800, height: 600 });
      return;
    }
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const object of objects) {
      const box = worldBounds(object);
      minX = Math.min(minX, box.minX);
      minY = Math.min(minY, box.minY);
      maxX = Math.max(maxX, box.maxX);
      maxY = Math.max(maxY, box.maxY);
    }
    this.camera.fitTo({ x: minX, y: minY, width: maxX - minX, height: maxY - minY });
  }

  /**
   * Show the table's start view: its world point in the middle of the viewport at its zoom,
   * whatever the viewport's size.
   * @param {number} [duration]  of the flight in ms; 0 jumps
   */
  goToStartView(duration) {
    if (this.startView) this.goToView(this.startView, duration);
  }

  /**
   * Show a view (the start view or a saved one): its world point in the middle of the viewport
   * at its zoom.
   * @param {import("./types.js").StartView} view
   * @param {number} [duration]  of the flight in ms; 0 jumps
   */
  goToView(view, duration) {
    const rect = this.camera.rect;
    if (!rect.width || !rect.height) return;
    const width = rect.width / view.scale;
    const height = rect.height / view.scale;
    this.camera.flyTo({ x: view.x - width / 2, y: view.y - height / 2, width, height }, duration);
  }

  /** The current view as the server stores it (x/y to 0.01, the scale to 0.0001). */
  currentView() {
    const { x, y } = this.camera.center();
    return { x: round2(x), y: round2(y), scale: Math.round(this.camera.scale * 1e4) / 1e4 };
  }

  /**
   * Take the current view as one of the user's saved views, like a photo.
   * @param {string} name
   */
  saveView(name) {
    if (this.isViewer) return;
    this._setSavedViews([...this.savedViews, { id: newViewId(this.savedViews), name, ...this.currentView() }]);
    this.hud.flashViews();
    this.hud.notify(t("views.saved", { name }));
  }

  /**
   * GM: make a view the table's start view (where everyone opens the table), or clear it.
   * @param {import("./types.js").StartView | null} view
   */
  setStartView(view) {
    if (!this.store.me.is_gm) return;
    this.sync.updateTable({ start_view: view && { x: view.x, y: view.y, scale: view.scale } });
    if (view) this.hud.notify(t("startView.saved"));
  }

  /**
   * Replace the user's saved views; shown at once, the server answers with `saved_views.updated`.
   * @param {import("./types.js").SavedView[]} views
   */
  _setSavedViews(views) {
    this._showSavedViews(views);
    this.sync.setSavedViews(views);
  }

  /** @param {import("./types.js").SavedView[] | undefined} views */
  _showSavedViews(views) {
    this.savedViews = Array.isArray(views) ? views : [];
    this.savedViewsMenu.setState({
      views: this.savedViews,
      startView: this.startView,
      canSetStart: !!this.store.me?.is_gm,
    });
  }

  /**
   * Ping a world position: shown here at once, and to everyone else through the server. Over the
   * server's limit (3 per 2 s) nothing happens, as the server would drop it.
   * @param {{x: number, y: number}} at
   */
  ping(at) {
    if (this.isViewer || !(this.store.me.is_gm || this.permissions.ping) || !this.pings?.take()) return;
    this.pings.show({ ...at, name: t("ping.you"), userId: this.store.me.user_id, style: this.pingStyle });
    this.sync.ping(Math.round(at.x), Math.round(at.y));
  }

  /**
   * GM: move every player's camera to a view of the GM's current size centred on a world point.
   * @param {{x: number, y: number}} at
   */
  pullPlayers(at) {
    if (!this.store.me.is_gm) return;
    const { width, height } = this._glideTarget || this.camera.viewRect();
    const center = { x: round2(at.x), y: round2(at.y) };
    this.sync.pullView(
      {
        x: round2(at.x - width / 2),
        y: round2(at.y - height / 2),
        width: round2(width),
        height: round2(height),
      },
      center,
    );
    this.hud.notify(t("pull.done"));
  }

  /**
   * Pings and view pulls pass the store by; they change no object.
   * @param {import("./types.js").ServerMessage} message
   * @returns {boolean} whether the message was handled here
   */
  _onLiveMessage(message) {
    if (message.type === "ping") {
      const name = message.gm
        ? t("ping.gm", { name: message.name })
        : this.playerNames.get(message.by) || message.name;
      this.pings?.show({ x: message.x, y: message.y, name, userId: message.by, style: message.style });
      return true;
    }
    if (message.type === "ruler") {
      const key = `user-${message.by}`;
      if (message.clear || !message.from || !message.to) {
        this.rulers.fade(key);
        return true;
      }
      const name = message.gm ? t("ping.gm", { name: message.name }) : this.playerNames.get(message.by) || message.name;
      this.rulers.show(key, { from: message.from, to: message.to, color: userColor(message.by), name });
      return true;
    }
    if (message.type === "cursor") {
      if (message.by === this.store.me.user_id) return true;
      const name = message.gm ? t("ping.gm", { name: message.name }) : this.playerNames.get(message.by) || message.name;
      this.ghostCursors.update({ by: message.by, x: message.x, y: message.y, name, style: message.style, color: userColor(message.by) });
      return true;
    }
    if (message.type === "cursor.leave") {
      this.ghostCursors.leave(message.by);
      return true;
    }
    if (message.type === "view.pull") {
      // The server sends pulls to players only; the GM's own view stays.
      if (!this.store.me.is_gm) this.camera.flyTo(message.rect);
      return true;
    }
    if (message.type === "tokens.gathered") {
      this.hud.notify(t("gather.done", { moved: message.moved, locked: message.locked }), "info");
      return true;
    }
    return false;
  }

  /**
   * Show a character's, NPC's or foe's whole image to everyone (GM only).
   * @param {{kind: string, id: number}} source  a token source (`plot_foe`: a Foe id)
   */
  showcaseSource(source) {
    if (!this.store.me.is_gm) return;
    this.sync.showcase(sourceLink(source.kind, source.id));
  }

  /** Delete the selected objects the local user may delete (`canCopyOrDelete`). */
  deleteSelection() {
    for (const id of [...this.selection.ids]) {
      const object = this.store.get(id);
      if (!object || !this.canCopyOrDelete(object)) continue;
      this.sync.delete(id);
      this.selection.remove(id);
    }
  }

  _bindStore() {
    const store = this.store;
    store.on("added", (object) => {
      this._place(object);
      if (object instanceof TokenObject) this.tokenMotion.setLocal(object.id, object.data, performance.now());
      this._applyPermissions(object);
      if (object instanceof TokenObject) object.setTurn(object.id === this.combat.activeToken);
      this.combat.refresh();
    });
    store.on("changed", (object) => {
      this._place(object);
      this._applyPermissions(object);
      if (object.kind === "token") this.combat.refresh();
    });
    store.on("removed", (object) => {
      if (object instanceof TokenObject) this._forgetTokenMotion(object.id);
      this.selection.remove(object.id);
      this.combat.refresh();
    });
    store.on("moved", (object) => {
      if (object instanceof TokenObject) this._moveToken(object);
    });
    store.on("state", ({ table, first }) => {
      this.settings.setGm(this.store.me.is_gm);
      this.hud.settings.hidden = false;
      this._applyTable(table);
      for (const object of store.all()) this._applyPermissions(object);
      if (!this.store.me.is_gm) {
        this.tokenPicker.toggle(false);
        this.propPicker.toggle(false);
      }
      // The "Add" menu follows the paste/drop rule: whoever may upload may add.
      // Players add measures only; the other entries follow the paste/drop rule.
      if (!this.addMenu.hasEntries) this.addMenu.close();
      this.hud.setAdd(this.addMenu.hasEntries);
      if (this.isViewer) this._applyViewer();
      if (first) {
        if (this.startView) this.goToStartView(0);
        else this.fitAll();
      }
    });
    store.on("table", (table) => this._applyTable(table));
    store.on("error", ({ message }) => this.hud.notify(message, "error"));
    this.selection.on("change", (ids) => {
      for (const object of store.all()) {
        object.element.classList.toggle("is-selected", ids.includes(object.id));
      }
    });
  }

  /** Store events are synchronous, so their move handler can distinguish remote updates. */
  /** @param {ServerMessage} message */
  _applyStoreMessage(message) {
    this._applyingServerMessage = true;
    this._serverMotionId = message.type === "object.preview" && message.by !== this.store.me.user_id
      ? message.id : message.type === "object.upserted" ? message.object.id : null;
    this._serverMoverId = message.type === "object.preview" ? message.by : null;
    try {
      this.store.apply(message);
    } finally {
      if (message.type === "object.upserted") this._lastTokenMover.delete(message.object.id);
      this._applyingServerMessage = false;
      this._serverMotionId = null;
      this._serverMoverId = null;
    }
  }

  /**
   * Show the table's settings: cloth, and the settings dialog's fields (the name is the page title).
   * @param {import("./types.js").TableInfo} table
   */
  _applyTable(table) {
    this.diceLog?.setEnabled(!table.master && this.store.me.user_id != null);
    this.cloth.apply(table);
    this.clothPattern.apply(table);
    this.effects.apply(table.effect);
    // The GM's switch: off hides everyone's cursors and stops sending the own one.
    this.cursorsOn = table.cursors !== false;
    this.ghostCursors.setEnabled(this.cursorsOn);
    if (!this.cursorsOn) this.cursorShare.stop();
    this.settings.setTable(table);
    // What players may create and change follows the GM's settings live.
    this.permissions = readPermissions(table.player_permissions);
    for (const object of this.store.all()) this._applyPermissions(object);
    this.measureBar.update();
    this.pathBar.update();
    this.inspector.update();
    if (this.store.me) {
      if (!this.addMenu.hasEntries) this.addMenu.close();
      this.hud.setAdd(this.addMenu.hasEntries);
    }
    // Saving a new start view never moves anyone's camera; "pull players" does that.
    this.startView = table.start_view || null;
    const hasMenu = !!this.store.me && !this.isViewer;
    this.savedViewsMenu.setEnabled(hasMenu);
    this.hud.setViews(hasMenu, !!this.startView);
    this._showSavedViews(this.savedViews);
  }

  /** The ring under the token whose turn it is (none while it is hidden from the user). */
  _applyTurn() {
    const active = this.combat.activeToken;
    for (const object of this.store.all()) {
      if (object instanceof TokenObject) object.setTurn(object.id === active);
    }
  }

  /**
   * Open one of the GM's drawers (the token or the prop picker); the other one closes.
   * @param {"tokens" | "props"} which
   */
  openPicker(which) {
    if (which === "tokens") {
      this.propPicker.toggle(false);
      this.tokenPicker.toggle(true);
    } else {
      this.tokenPicker.toggle(false);
      this.propPicker.toggle(true);
    }
  }

  /**
   * The GM's light switch for the lit props among `objects`: off while any is lit.
   * @param {TableObject[]} objects
   * @returns {import("./ContextMenu.js").MenuItem[]}
   */
  _lightItems(objects) {
    const lit = objects.filter((object) => object.kind === "prop" && propLibrary.get(object.data.data.prop)?.light);
    if (!lit.length) return [];
    const anyOn = lit.some((object) => object.data.data.light !== false);
    return [
      {
        label: t(anyOn ? "props.lightOff" : "props.lightOn"),
        separator: true,
        action: () => {
          for (const object of lit) {
            const patch = { data: { light: !anyOn } };
            this.store.patchLocal(object.id, patch);
            this.sync.update(object.id, patch);
          }
        },
      },
    ];
  }

  /**
   * "Credits" of a prop's model, for everyone.
   * @param {TableObject | null | undefined} object
   * @param {{clientX: number, clientY: number}} at  where the menu opened
   * @returns {import("./ContextMenu.js").MenuItem[]}
   */
  _creditItems(object, at) {
    const def = object?.kind === "prop" ? propLibrary.get(object.data.data.prop) : undefined;
    if (!def || !hasCredit(def)) return [];
    return [{ label: t("props.credits"), separator: true, action: () => showCredits(this.root, def, at.clientX, at.clientY) }];
  }

  /**
   * Context menu entries for the combat: add or remove the clicked tokens (the selection, when
   * the token is part of it) and roll or enter their initiative. Only tokens the user controls.
   * @param {TableObject[]} objects
   * @returns {import("./ContextMenu.js").MenuItem[]}
   */
  _combatItems(objects) {
    if (this.isMaster) return [];
    const me = this.store.me;
    const tokens = objects.filter((object) => object.kind === "token" && mayControl(me, object.data)).map((object) => object.id);
    if (!tokens.length) return [];
    const tracker = this.combat;
    const inCombat = tokens.filter((id) => tracker.combatant(id));
    const outside = tokens.filter((id) => !tracker.combatant(id));
    const unrolled = inCombat.filter((id) => tracker.combatant(id)?.rolled === false);
    /** @type {import("./ContextMenu.js").MenuItem[]} */
    const items = [];
    if (outside.length) items.push({ label: t("combat.add"), action: () => this.sync.combat({ type: "combat.add", token_ids: outside }) });
    if (unrolled.length) items.push({ label: t("combat.roll"), action: () => tracker.roll(unrolled) });
    if (inCombat.length === 1) items.push({ label: t("combat.enterInitiative"), action: () => tracker.openEntry(inCombat[0]) });
    if (inCombat.length) {
      items.push({ label: t("combat.remove"), action: () => this.sync.combat({ type: "combat.remove", token_ids: inCombat }) });
    }
    if (items.length) items[0].separator = true;
    return items;
  }

  /**
   * Put the element into its layer's container.
   * @param {TableObject} object
   */
  _place(object) {
    const layer = this.layers[object.data.layer] || this.layers.objects;
    if (object.element.parentElement !== layer) layer.append(object.element);
  }

  /** The trail marks keep their screen size on zoom, without restyling on every pan frame. */
  /** @param {number} scale */
  _syncTrailScale(scale) {
    if (scale === this._trailScale) return;
    this._trailScale = scale;
    this.trailRenderer.setScale(scale);
  }

  /** Keep local patches direct and ease only another participant's token position. */
  /** @param {TokenObject} object */
  _moveToken(object) {
    if (this._trailRendererDestroyed) return;
    const now = performance.now();
    const id = object.id;
    const point = { x: object.data.x, y: object.data.y };
    const previous = this.tokenMotion.sample(id, now);
    const remote = this._applyingServerMessage && this._serverMotionId === id;
    if (!remote || !effectEnabled("image-effects")) {
      this.tokenMotion.setLocal(id, point, now);
      object.setVisualPosition(null);
      this._movingTokens.delete(id);
      this._motionColors.delete(id);
      if (!this._applyingServerMessage && previous && activeTokenTrailStyle() !== "none") {
        const color = this.store.me.user_id == null ? null : userColor(this.store.me.user_id);
        this._emitTokenTrail(object, previous, point, color, now);
      }
      return;
    }
    if (this._serverMoverId != null) this._lastTokenMover.set(id, this._serverMoverId);
    const by = this._serverMoverId ?? this._lastTokenMover.get(id)
      ?? (object.data.controlled_by?.length === 1 ? object.data.controlled_by[0] : null);
    this._motionColors.set(id, by == null ? null : userColor(by));
    const shown = this.tokenMotion.setRemote(id, point, now);
    if (Math.hypot(shown.x - point.x, shown.y - point.y) < 0.25) {
      this.tokenMotion.setLocal(id, point, now);
      object.setVisualPosition(null);
      this._movingTokens.delete(id);
      return;
    }
    object.setVisualPosition(shown);
    this._movingTokens.add(id);
    if (!this._motionFrame) this._motionFrame = requestAnimationFrame(this._tickTokenMotion);
  }

  /** One visual frame only: no store patch and no WebSocket preview. */
  /** @param {number} at  animation-frame timestamp, monotonic ms */
  _tickTokenMotion(at) {
    this._motionFrame = 0;
    if (!effectEnabled("image-effects")) {
      this._clearTokenMotion();
      return;
    }
    const style = activeTokenTrailStyle();
    for (const id of [...this._movingTokens]) {
      const object = this.store.get(id);
      if (!(object instanceof TokenObject)) {
        this._forgetTokenMotion(id);
        continue;
      }
      const point = this.tokenMotion.sample(id, at);
      if (!point) {
        this._forgetTokenMotion(id);
        object.setVisualPosition(null);
        continue;
      }
      const previous = object.visualPoint || point;
      object.setVisualPosition(point);
      if (style !== "none") this._emitTokenTrail(object, previous, point, this._motionColors.get(id) || null, at);
      if (Math.hypot(point.x - object.data.x, point.y - object.data.y) < 0.25) {
        object.setVisualPosition(null);
        this.tokenMotion.setLocal(id, object.data, at);
        this._movingTokens.delete(id);
        this._motionColors.delete(id);
      }
    }
    if (this._movingTokens.size) this._motionFrame = requestAnimationFrame(this._tickTokenMotion);
  }

  /** @param {TokenObject} object @param {{x: number, y: number}} from @param {{x: number, y: number}} to
   * @param {string | null} color @param {number} at */
  _emitTokenTrail(object, from, to, color, at) {
    const halfWidth = object.data.width / 2;
    const halfHeight = object.data.height / 2;
    let origin = this._trailOrigins.get(object.id);
    if (!origin || at - origin.at > 250) {
      this.tokenTrails.clear(object.id);
      origin = { point: { x: from.x, y: from.y }, at };
      this._trailOrigins.set(object.id, origin);
    }
    const events = this.tokenTrails.emit(object.id,
      { x: origin.point.x + halfWidth, y: origin.point.y + halfHeight },
      { x: to.x + halfWidth, y: to.y + halfHeight },
      { style: activeTokenTrailStyle(), color, at });
    if (events.length) {
      this._trailOrigins.set(object.id, { point: { x: to.x, y: to.y }, at });
      this.trailRenderer.add(events);
    }
  }

  /** @param {string} id */
  _forgetTokenMotion(id) {
    this.tokenMotion.clear(id);
    this.tokenTrails.clear(id);
    this._movingTokens.delete(id);
    this._motionColors.delete(id);
    this._lastTokenMover.delete(id);
    this._trailOrigins.delete(id);
  }

  /** Snap all active motions when the socket or table state changes. */
  _clearTokenMotion() {
    if (this._motionFrame) cancelAnimationFrame(this._motionFrame);
    this._motionFrame = 0;
    for (const id of this._movingTokens) {
      const object = this.store.get(id);
      if (object instanceof TokenObject) object.setVisualPosition(null);
    }
    this._movingTokens.clear();
    this._motionColors.clear();
    this._lastTokenMover.clear();
    this._trailOrigins.clear();
    this.tokenMotion.clearAll();
    this.tokenTrails.clearAll();
    this.trailRenderer.clear();
  }

  _refreshTokenMotion() {
    const style = activeTokenTrailStyle();
    if (!effectEnabled("image-effects")) this._clearTokenMotion();
    else if (style !== this._trailStyle) {
      this.tokenTrails.clearAll();
      this._trailOrigins.clear();
      this.trailRenderer.clear();
    }
    this._trailStyle = style;
  }

  _destroyTokenMotion() {
    if (this._trailRendererDestroyed) return;
    this._clearTokenMotion();
    this.trailRenderer.destroy();
    this._trailRendererDestroyed = true;
    window.removeEventListener(EFFECTS_EVENT, this._refreshTokenMotion);
    window.removeEventListener("storage", this._refreshTokenMotion);
    this._motionQuery?.removeEventListener?.("change", this._refreshTokenMotion);
  }

  /** @param {TableObject} object */
  _applyPermissions(object) {
    object.setViewer({
      isGm: this.store.me.is_gm,
      canEdit: this.canEdit(object),
      canEditContent: this.canEditContent(object),
    });
    if (object.kind === "marker") this._labelMarker(object);
    this._syncPortraitAction(object);
  }

  /** Give stored markers a localized, nonvisual name even after a reload or copy. */
  _labelMarker(object) {
    const { group, style } = object.data.data || {};
    const valid = Object.hasOwn(MARKER_STYLES, group) && MARKER_STYLES[group].includes(style);
    const name = valid ? t(`marker.style.${style}`) : t("marker.title");
    const label = t("marker.accessible", { name });
    object.element.setAttribute("role", "img");
    object.element.setAttribute("aria-label", label);
    object.element.title = label;
  }

  /** Keep a keyboard-accessible portrait action on visible character tokens only.
   * @param {TableObject} object
   */
  _syncPortraitAction(object) {
    if (object.kind !== "token") return;
    const allowed = object.data.character_id != null &&
      (this.store.me.is_gm || (!object.data.hidden && !object.data.fogged));
    /** @type {HTMLButtonElement | null} */
    let action = object.content.querySelector(".table-token__portrait-action");
    if (!action && !allowed) return;
    if (!action) {
      action = document.createElement("button");
      action.type = "button";
      action.className = "table-token__portrait-action";
      action.append(icon("image"));
      action.addEventListener("click", (event) => {
        event.stopPropagation();
        if (object.data.character_id != null) this.showPrivatePortrait(object.data.character_id);
      });
      object.content.append(action);
    }
    action.hidden = !allowed;
    action.title = t("character.viewPortrait", { name: object.data.name });
    action.setAttribute("aria-label", action.title);
  }

  /**
   * Snapped position for a moved object, as the battlemap under it says (`snapMove`): the map
   * decides for everyone; only the GM moves freely, with `free` (Alt held).
   * @param {TableObject} object
   * @param {Transform} box
   * @param {boolean} [free]  the user asked for a free move
   * @returns {{x: number, y: number} | null}
   */
  _snap(object, box, free = false) {
    if (free && this.store.me.is_gm) return null;
    return snapMove(this.store.all().map((other) => other.data), object.data, box);
  }

  /**
   * Where a new token dropped at a world point (its centre) goes: into the cell under the point
   * when the battlemap there snaps (`snapDrop`).
   * @param {{x: number, y: number}} at
   * @returns {{x: number, y: number}}
   */
  _snapDrop(at) {
    return snapDrop(this.store.all().map((object) => object.data), at) || at;
  }

  _bindInput() {
    const viewport = this.viewport;
    window.addEventListener("keydown", (event) => {
      if (event.key === "Alt" && this._marquee) this._showMarqueeMode(true);
    });
    window.addEventListener("keyup", (event) => {
      if (event.key === "Alt" && this._marquee) this._showMarqueeMode(false);
    });
    viewport.addEventListener("pointerdown", (event) => this._onPointerDown(event));
    viewport.addEventListener("pointermove", (event) => {
      this._onLongPressMove(event);
      this._onTouchTapMove(event);
      this._onMarqueeMove(event);
      this._onTouchPanMove(event);
    });
    viewport.addEventListener("pointerup", (event) => {
      this._cancelLongPress(event.pointerId);
      this._onMarqueeEnd(event);
      this._onTouchPanEnd(event);
      this._onTouchTapEnd(event);
    });
    viewport.addEventListener("pointercancel", (event) => {
      this._cancelLongPress(event.pointerId);
      this._touchTap = null;
      this._onMarqueeEnd(event, true);
      this._onTouchPanEnd(event, true);
    });
    viewport.addEventListener("contextmenu", (event) => this._onContextMenu(event));
    // The middle button only pans: no autoscroll, no paste, no link opened in a new tab.
    for (const type of ["mousedown", "auxclick"]) {
      viewport.addEventListener(type, (event) => {
        if (/** @type {MouseEvent} */ (event).button === 1) event.preventDefault();
      });
    }
    viewport.addEventListener("dblclick", (event) => {
      // Two taps are handled as a double-tap already (`_onDoubleTap`).
      if (performance.now() - this._lastTapAt < 1000) return;
      if (this.pathTool.drawing) {
        this.pathTool.finishDraw();
        return;
      }
      // A double click whose second press was held into a ping opens nothing.
      if (this._pressFired) return;
      const object = this._objectAt(event);
      if (object?.kind === PATH_KIND && this._onPathDoubleClick(event, object)) return;
      if (this.canOpenCharacter(object)) this.openCharacter(object);
    });
    viewport.addEventListener("table-object-edit", (event) => {
      const { id, patch } = /** @type {CustomEvent} */ (event).detail;
      if (patch.data && !this.canEditContent(this.store.get(id))) return;
      this.store.patchLocal(id, patch);
      this.sync.update(id, patch);
    });
    window.addEventListener("keydown", (event) => this._onKeyDown(event));
    window.addEventListener("copy", (event) => this._onCopy(event));
    window.addEventListener("keyup", (event) => {
      if (event.code === "Space") this._setSpace(false);
      if (event.code in KEY_PAN_DIRECTIONS) this._setPanKey(event.code, false);
      else if (event.key === "Shift") this._setKeyPanFast(false);
    });
    window.addEventListener("blur", () => {
      this._setSpace(false);
      this._stopKeyPan();
    });
  }

  /** @param {PointerEvent} event */
  _onPointerDown(event) {
    // A second finger (pinch, two-finger pan) is no long press.
    if (this._longPress && event.pointerId !== this._longPress.pointerId) this._cancelLongPress();
    if (this.rulerTool.isMeasuring) {
      // A right click (or another finger) during a measurement cancels it.
      if (event.button === 2 || !event.isPrimary) {
        event.preventDefault();
        this.rulerTool.cancel();
      }
      return;
    }
    if (this.transformer.isActive || this.camera.isPanning || this._marquee) return;
    const target = /** @type {Element} */ (event.target);
    // The middle button pans anywhere on the table: over objects, handles and their controls too.
    if (event.button === 1) {
      event.preventDefault();
      this.viewport.focus({ preventScroll: true });
      this.camera.startPan(event);
      return;
    }
    // A finger may tap (and tap twice): on the table and its objects, not on its controls.
    if (isTouch(event)) {
      const tappable = event.isPrimary && !this.isViewer && !this.rulerTool.active && !target.closest(INTERACTIVE);
      this._touchTap = tappable ? { pointerId: event.pointerId, x: event.clientX, y: event.clientY, moved: false } : null;
    }
    // While drawing a path, presses add its nodes (Space still pans).
    if (this.pathTool.drawing && !this._spaceHeld && this.pathTool.handlePointerDown(event)) return;
    if (target.closest(INTERACTIVE)) return;
    // A viewer only looks around: every press pans, nothing selects, pings or measures.
    if (this.isViewer) {
      if (event.button === 0) {
        event.preventDefault();
        this.viewport.focus({ preventScroll: true });
        this.camera.startPan(event);
      }
      return;
    }
    // With the ruler on, a left drag measures; panning keeps working as usual.
    if (this.rulerTool.active && event.button === 0 && !this._spaceHeld && !this.mapPanel.fitting) {
      this.viewport.focus({ preventScroll: true });
      this.rulerTool.start(event);
      return;
    }
    if (this.mapPanel.handlePointerDown(event)) return;
    const objectElement = /** @type {HTMLElement | null} */ (target.closest("[data-object-id]"));
    const hit = objectElement ? this.store.get(objectElement.dataset.objectId || "") : undefined;
    // A finger also hits small tokens next to it.
    const object = isTouch(event) ? touchTarget(this.store.all(), this.camera, event.clientX, event.clientY, hit) : hit;
    this.viewport.focus({ preventScroll: true });

    if (event.button === 0 && this._spaceHeld) {
      event.preventDefault();
      this.camera.startPan(event);
      return;
    }
    if (event.button !== 0) return;
    // Held still, a left press pings and a finger opens the context menu: on the table, objects and handles.
    if (event.isPrimary) this._startLongPress(event, object || null);

    const handle = /** @type {HTMLElement | null} */ (target.closest("[data-handle]"));
    if (handle) {
      this.transformer.startHandle(event, handle);
      return;
    }
    if (isTouch(event)) {
      this._onTouchDown(event, object || null);
      return;
    }
    if (object && !object.data.locked && (this.store.me.is_gm || (!object.data.hidden && !object.data.fogged))) {
      if (event.shiftKey) {
        this.selection.toggle(object.id);
        return;
      }
      if (!this.selection.has(object.id)) this.selection.set([object.id]);
      this.transformer.startMove(event, object.id);
      return;
    }
    this._startMarquee(event, object || null);
  }

  /**
   * Hold a left press still for LONG_PRESS_MS to ping its spot, as in Foundry; a finger held
   * TOUCH_SLOP still opens the context menu there instead, if there is one for the spot and
   * user. A ring under the cursor fills meanwhile. The normal gesture (select, drag, marquee,
   * pan) starts as usual and takes over once the pointer moves the tolerance. When the press
   * fires, that gesture is dropped: the press drags nothing, and a ping puts the selection back
   * to what it was before the press, so the release neither selects nor deselects.
   * @param {PointerEvent} event
   * @param {TableObject | null} object  the object under the press
   */
  _startLongPress(event, object) {
    this._cancelLongPress();
    this._pressFired = false;
    const touch = isTouch(event);
    // A finger without a menu here holds for nothing: no ring.
    if (touch && !this._menuAt(object, event.clientX, event.clientY)) return;
    const press = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      tolerance: touch ? TOUCH_SLOP : LONG_PRESS_TOLERANCE,
      touch,
      selection: [...this.selection.ids],
      object,
      timer: window.setTimeout(() => this._firePress(press), LONG_PRESS_MS),
    };
    this._longPress = press;
    const rect = this.camera.rect;
    const ring = this.pressRing;
    ring.style.transform = `translate(${press.x - rect.left}px, ${press.y - rect.top}px)`;
    ring.style.setProperty("--ping-color", userColor(this.store.me.user_id));
    // Restart the fill animation for this press.
    ring.hidden = true;
    void ring.offsetWidth;
    ring.hidden = false;
  }

  /** @param {NonNullable<Table["_longPress"]>} press */
  _firePress(press) {
    if (this._longPress !== press) return;
    this._cancelLongPress();
    this._longPressAt = performance.now();
    this._pressFired = true;
    this.transformer.abandon(press.pointerId);
    if (press.touch) {
      // The finger opens the menu instead of panning: it stops moving the table, and it taps nothing.
      if (this._touchPan?.pointerId === press.pointerId) {
        this._touchPan = null;
        this.camera.endPan();
      }
      this._touchTap = null;
      this._lastTap = null;
      // Its lift must not choose the item that opened under it.
      if (this._openMenu(press.object, press.x, press.y, { pointerId: press.pointerId })) vibrate();
      return;
    }
    if (this._marquee && this._marquee.pointerId === press.pointerId) {
      this._marquee = null;
      this.marqueeElement.hidden = true;
    }
    this.selection.set(press.selection);
    this.ping(this.camera.screenToWorld(press.x, press.y));
  }

  /** @param {PointerEvent} event */
  _onTouchTapMove(event) {
    const tap = this._touchTap;
    if (!tap || tap.moved || event.pointerId !== tap.pointerId) return;
    if (Math.hypot(event.clientX - tap.x, event.clientY - tap.y) >= TOUCH_SLOP) tap.moved = true;
  }

  /**
   * A finger lifted within TOUCH_SLOP is a tap (its selecting happened already); a second tap
   * within DOUBLE_TAP_MS and DOUBLE_TAP_DISTANCE of the first is a double-tap.
   * @param {PointerEvent} event
   */
  _onTouchTapEnd(event) {
    const tap = this._touchTap;
    if (!tap || event.pointerId !== tap.pointerId) return;
    this._touchTap = null;
    if (tap.moved || this._pressFired) {
      this._lastTap = null;
      return;
    }
    const now = performance.now();
    this._lastTapAt = now;
    const last = this._lastTap;
    if (last && now - last.at <= DOUBLE_TAP_MS && Math.hypot(tap.x - last.x, tap.y - last.y) <= DOUBLE_TAP_DISTANCE) {
      this._lastTap = null;
      this._onDoubleTap(tap.x, tap.y);
      return;
    }
    this._lastTap = { x: tap.x, y: tap.y, at: now };
  }

  /**
   * A double-tap does what a double click does (finish the drawn path, edit a path, open a
   * character); anywhere else it pings.
   * @param {number} clientX
   * @param {number} clientY
   */
  _onDoubleTap(clientX, clientY) {
    if (this.isViewer) return;
    if (this.pathTool.drawing) {
      this.pathTool.finishDraw();
      return;
    }
    const target = document.elementFromPoint(clientX, clientY) || this.viewport;
    const element = /** @type {HTMLElement | null} */ (target.closest("[data-object-id]"));
    const hit = element ? this.store.get(element.dataset.objectId || "") : undefined;
    const object = touchTarget(this.store.all(), this.camera, clientX, clientY, hit);
    if (object?.kind === PATH_KIND && this._onPathDoubleClick({ target, clientX, clientY }, object)) return;
    if (this.canOpenCharacter(object)) {
      this.openCharacter(object);
      return;
    }
    vibrate();
    this.ping(this.camera.screenToWorld(clientX, clientY));
  }

  /** @param {PointerEvent} event */
  _onLongPressMove(event) {
    const press = this._longPress;
    if (!press || event.pointerId !== press.pointerId) return;
    if (Math.hypot(event.clientX - press.x, event.clientY - press.y) >= press.tolerance) this._cancelLongPress();
  }

  /**
   * One finger on the table: on an object the user may move, it selects it and drags it past
   * TOUCH_SLOP (Transformer); anywhere else it pans, and taps when it barely moved. No marquee.
   * @param {PointerEvent} event
   * @param {TableObject | null} object
   */
  _onTouchDown(event, object) {
    if (object && this.canEdit(object)) {
      if (!this.selection.has(object.id)) this.selection.set([object.id]);
      this.transformer.startMove(event, object.id);
      return;
    }
    event.preventDefault();
    this._touchPan = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, object, moved: false };
    this.camera.startPan(event);
  }

  /** @param {PointerEvent} event */
  _onTouchPanMove(event) {
    const pan = this._touchPan;
    if (!pan || pan.moved || event.pointerId !== pan.pointerId) return;
    if (Math.hypot(event.clientX - pan.x, event.clientY - pan.y) >= TOUCH_SLOP) pan.moved = true;
  }

  /**
   * @param {PointerEvent} event
   * @param {boolean} [cancelled]
   */
  _onTouchPanEnd(event, cancelled = false) {
    const pan = this._touchPan;
    if (!pan || event.pointerId !== pan.pointerId) return;
    this._touchPan = null;
    if (cancelled || pan.moved || this._pressFired) return;
    const target = pan.object;
    if (this._clickSelectable(target)) this.selection.set([target.id]);
    else this.selection.clear();
  }

  /** A second finger came down: whatever the first one started ends, the pinch takes over. */
  _onPinchStart() {
    this.stepArrows.suspend(true);
    this._cancelLongPress();
    this._touchTap = null;
    this._lastTap = null;
    if (this.rulerTool.isMeasuring) this.rulerTool.cancel();
    this._touchPan = null;
    if (this._marquee) {
      this._marquee = null;
      this.marqueeElement.hidden = true;
    }
    this.transformer.finish();
  }

  /** @param {number} [pointerId]  only this pointer's press; any press when omitted */
  _cancelLongPress(pointerId) {
    const press = this._longPress;
    if (!press || (pointerId !== undefined && pointerId !== press.pointerId)) return;
    window.clearTimeout(press.timer);
    this._longPress = null;
    this.pressRing.hidden = true;
  }

  /**
   * The GM's menu of the empty table: add a note or gather tokens at the clicked world point.
   * @param {number} clientX
   * @param {number} clientY
   * @returns {import("./ContextMenu.js").MenuItem[]}
   */
  _tableMenuItems(clientX, clientY) {
    const at = this.camera.screenToWorld(clientX, clientY);
    /** @type {import("./ContextMenu.js").MenuItem[]} */
    const items = [{ label: t("marker.addHere"), action: () => this.addMarker(at) }];
    if (this.store.me.is_gm) items.push({ label: t("menu.addNote"), action: () => this.addNote(at) });
    if (this.store.me.is_gm && !this.isMaster) items.push({
      label: t("gather.here"),
      action: () => { if (!this.actions.gatherTokens(at)) this.hud.notify(t("status.offline"), "error"); },
      separator: true,
    });
    if (this.store.me.is_gm && !this.isMaster) items.push({ label: t("menu.pull"), action: () => this.pullPlayers(at) });
    return items;
  }

  /** Open the style picker at a world point and persist its choice. */
  async addMarker(at) {
    if (this.isViewer || this.store.me.user_id == null || this.markerPicker.pending) return;
    if (this.menu?.element?.contains(document.activeElement)) this.viewport.focus({ preventScroll: true });
    this.markerPicker.color = userColor(this.store.me.user_id);
    const choice = await this.markerPicker.open();
    if (!choice) return;
    const name = t(`marker.style.${choice.style}`);
    const id = await this.sync.create("marker", {
      name,
      x: Math.round(at.x - MARKER_SIZE / 2),
      y: Math.round(at.y - MARKER_SIZE / 2),
      data: choice,
    });
    if (id) {
      this._selectWhenAdded([id]);
      this.hud.notify(t("marker.placed", { name }));
    }
  }

  /** Restyle one marker the local user may edit; its saved colour stays server-owned. */
  async restyleMarker(object) {
    if (object.kind !== "marker" || !this.canEdit(object) || this.markerPicker.pending) return;
    if (this.menu?.element?.contains(document.activeElement)) this.viewport.focus({ preventScroll: true });
    this.markerPicker.color = markerColor(object.data.data?.color, object.data.created_by_id);
    const choice = await this.markerPicker.open();
    // The marker may have changed or gone while the picker was open.
    const current = this.store.get(object.id);
    if (!choice || !current || !this.canEdit(current)) return;
    const oldName = t(`marker.style.${current.data.data.style}`);
    /** @type {import("./types.js").ObjectPatch} */
    const patch = { data: choice };
    if (!current.data.name || current.data.name === oldName) patch.name = t(`marker.style.${choice.style}`);
    this.sync.update(current.id, patch);
  }

  /** A master plot's table: staff prepare it for adopting campaigns, without players or combat. */
  get isMaster() {
    return !!this.store.table?.master;
  }

  /**
   * Create an empty note centred on a world position.
   * @param {{x: number, y: number}} at
   */
  addNote(at) {
    this.sync.create("note", {
      x: Math.round(at.x - NOTE_SIZE.width / 2),
      y: Math.round(at.y - NOTE_SIZE.height / 2),
      ...NOTE_SIZE,
      data: { ...this._allowedLook("note", this.looks.get("note")), text: "" },
    });
  }

  /**
   * The entries of the HUD's "Add" menu, in menu order; entries of one group stay together and
   * groups are set apart. A new kind of content is one more entry here.
   * @returns {import("./AddMenu.js").AddEntry[]}
   */
  _addEntries() {
    // The paste/drop rule: whoever may upload adds media, notes and adventure content.
    const gm = () => this.uploader.enabled();
    return [
      // The campaign's characters, NPCs, foes and pets as tokens: the GM's most used entry.
      { id: "tokens", label: "tokens.open", icon: "pawn", group: "tokens", when: () => this.store.me.is_gm, run: () => this.openPicker("tokens") },
      { id: "props", label: "add.props", icon: "cube", group: "tokens", when: () => this.store.me.is_gm, run: () => this.openPicker("props") },
      { id: "media", label: "add.media", icon: "image", group: "table", when: gm, run: () => this.addMenu.chooseFiles() },
      { id: "note", label: "add.note", icon: "note", group: "table", when: () => this.may("note", "create"), run: () => this.addNote(this.camera.center()) },
      { id: "measure", label: "add.measure", icon: "measureLine", group: "table", when: () => this.may("measure", "create"), run: () => this.addMeasure(this.camera.center()) },
      { id: "marker", label: "marker.add", group: "table", when: () => !this.isViewer && this.store.me.user_id != null, run: () => this.addMarker(this.camera.center()) },
      {
        id: "path",
        label: "add.path",
        icon: "path",
        group: "table",
        when: () => this.may("path", "create"),
        run: () => {
          this.pathTool.startDraw();
          this.hud.notify(t("path.drawHint"));
        },
      },
      {
        id: "adventure",
        label: "add.fromAdventure",
        icon: "book",
        group: "campaign",
        when: gm,
        run: () => this.addFromAdventure(this.camera.center()),
      },
      { id: "world", label: "add.fromWorld", icon: "globe", group: "campaign", when: gm, run: () => this.addFromWorld(this.camera.center()) },
    ];
  }

  /**
   * A new line measure starting at a world position, four cells of the battlemap there long (or
   * 4 × 64 px off the maps). Players may create measures too; the server makes them its
   * controller. The new measure is selected once it arrives.
   * @param {{x: number, y: number}} at
   */
  addMeasure(at) {
    const cell = battlemapAt(
      this.store.all().map((object) => object.data),
      at.x,
      at.y,
    )?.grid.size ?? 64;
    this._createMeasure(newMeasureBox("line", at, cell), { shape: "line", color: COLORS[0] });
  }

  /**
   * Create a measure; it is selected once the server sends it back.
   * @param {import("./types.js").Transform} box
   * @param {{shape: string, color: string, angle?: number}} data
   */
  _createMeasure(box, data) {
    const round = (/** @type {number} */ value) => Math.round(value * 100) / 100;
    const off = this.store.on("added", (object) => {
      if (object.kind !== MEASURE_KIND || object.data.x !== round(box.x) || object.data.y !== round(box.y)) return;
      off();
      this.selection.set([object.id]);
    });
    window.setTimeout(off, 5000);
    this.sync.create(MEASURE_KIND, {
      name: t("measure.title"),
      x: round(box.x),
      y: round(box.y),
      width: round(box.width),
      height: round(box.height),
      rotation: round(box.rotation || 0),
      data,
    });
  }

  /**
   * Turn the ruler tool on or off: while on, a left drag measures instead of selecting.
   * @param {boolean} active
   */
  setRulerMode(active) {
    if (this.isViewer) active = false;
    this.rulerTool.setActive(active);
    this.hud.setRuler(active);
  }

  /**
   * Keep a measured distance as a line measure from `from` to `to`, selected once it arrives.
   * @param {{x: number, y: number}} from
   * @param {{x: number, y: number}} to
   */
  addMeasureLine(from, to) {
    const length = Math.max(MIN_EXTENT, Math.hypot(to.x - from.x, to.y - from.y));
    const rotation = (Math.atan2(to.y - from.y, to.x - from.x) * 180) / Math.PI;
    this._createMeasure(lineBox(from, length, LINE_HEIGHT, rotation), { shape: "line", color: COLORS[0] });
  }

  /**
   * Open the adventure picker for an image centred on a world position (GM). The server moves
   * the image next to the existing content when that spot is taken.
   * @param {{x: number, y: number}} at
   */
  addFromAdventure(at) {
    if (this.store.me.is_gm) this.adventurePicker.open(at);
  }

  /**
   * Open the world picker (wiki pages, foes) for an object centred on a world position (GM).
   * @param {{x: number, y: number}} at
   */
  addFromWorld(at) {
    if (this.store.me.is_gm) this.worldPicker.open(at);
  }

  /**
   * Move the camera smoothly so the box is in view, zooming out only if it doesn't fit.
   * @param {{x: number, y: number, width: number, height: number}} box  world coordinates
   */
  glideTo(box) {
    const camera = this.camera;
    const rect = camera.rect;
    if (!rect.width || !rect.height) return;
    const margin = 80;
    const fit = Math.min((rect.width - margin * 2) / box.width, (rect.height - margin * 2) / box.height);
    const scale = Math.max(0.05, Math.min(camera.scale, fit));
    const target = {
      scale,
      x: rect.width / 2 - (box.x + box.width / 2) * scale,
      y: rect.height / 2 - (box.y + box.height / 2) * scale,
    };
    const start = { scale: camera.scale, x: camera.x, y: camera.y };
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const duration = reduced ? 0 : 600;
    const begin = performance.now();
    // While gliding, "Bring players here" sends where the glide ends, not the half-way view.
    const glide = {
      x: -target.x / scale,
      y: -target.y / scale,
      width: rect.width / scale,
      height: rect.height / scale,
    };
    this._glideTarget = glide;
    const step = (/** @type {number} */ now) => {
      const p = duration ? Math.min(1, (now - begin) / duration) : 1;
      const e = p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2;
      // Interpolate the scale logarithmically, so zooming feels even.
      camera.scale = start.scale * (target.scale / start.scale) ** e;
      camera._targetScale = camera.scale;
      camera.x = start.x + (target.x - start.x) * e;
      camera.y = start.y + (target.y - start.y) * e;
      camera.apply();
      if (p < 1) requestAnimationFrame(step);
      else if (this._glideTarget === glide) this._glideTarget = null;
    };
    requestAnimationFrame(step);
  }

  /**
   * Right click: the context menu of the object or the empty table (see `_menuAt`).
   * @param {MouseEvent} event
   */
  _onContextMenu(event) {
    event.preventDefault();
    if (this.isViewer) return;
    // A finger held on the table opens the menu itself (`_firePress`); the browser's never opens.
    if (/** @type {PointerEvent} */ (event).pointerType === "touch" || this.touch.touching) return;
    // A right click while measuring cancels the measurement instead of opening a menu.
    if (this.rulerTool.isMeasuring) this.rulerTool.cancel();
    if (performance.now() - this.rulerTool.cancelledAt < 1000) return;
    // Touch browsers send a contextmenu after a long press, which opened the menu already.
    if (performance.now() - this._longPressAt < 1500) return;
    this._openMenu(this._objectAt(event), event.clientX, event.clientY);
  }

  /**
   * Open the context menu of `object` (or the empty table) at a spot.
   * @param {TableObject | null | undefined} object
   * @param {number} clientX
   * @param {number} clientY
   * @param {{pointerId?: number}} [options]  see `ContextMenu.open`
   * @returns {boolean} whether there was a menu to open
   */
  _openMenu(object, clientX, clientY, options) {
    const menu = this._menuAt(object, clientX, clientY);
    if (!menu) return false;
    if (menu.select) this.selection.set(menu.select);
    this.menu.open(clientX, clientY, menu.items, options);
    return true;
  }

  /**
   * The marker entries of an object's menu: a marker placed here (not on tokens) and, on a marker
   * the user may edit, its restyle.
   * @param {TableObject} object
   * @param {number} clientX
   * @param {number} clientY
   * @returns {import("./ContextMenu.js").MenuItem[]}
   */
  _markerItems(object, clientX, clientY) {
    /** @type {import("./ContextMenu.js").MenuItem[]} */
    const items = [];
    if (object.kind !== "token") {
      const at = this.camera.screenToWorld(clientX, clientY);
      items.push({ label: t("marker.addHere"), action: () => this.addMarker(at) });
    }
    if (object.kind === "marker" && this.canEdit(object)) {
      const name = t(`marker.style.${object.data.data.style}`);
      items.push({ label: t("marker.changeStyle", { name }), action: () => this.restyleMarker(object) });
    }
    return items;
  }

  /**
   * The context menu of `object` or the empty table, without opening it: the GM's quick actions
   * for the object, or for the selection it belongs to (`select` then names the object to select
   * first); a player's entries for the tokens they control. Null when there is none.
   * @param {TableObject | null | undefined} object
   * @param {number} clientX
   * @param {number} clientY
   * @returns {{items: import("./ContextMenu.js").MenuItem[], select: string[] | null} | null}
   */
  _menuAt(object, clientX, clientY) {
    const at = { clientX, clientY };
    const path = object && object.kind === PATH_KIND && this.canEdit(object) ? object : null;
    /** @type {import("./ContextMenu.js").MenuItem | null} */
    const openCharacter = this.canOpenCharacter(object)
      ? {
          label: t(
            object.data.character_foe_id != null ? "pet.open" : object.data.character_id != null ? "character.open" : "foe.open",
          ),
          action: () => this.openCharacter(object),
        }
      : path
        ? { label: t("menu.editPath"), action: () => this.pathTool.edit(path.id) }
        : null;
    if (!this.store.me.is_gm) {
      // Players get a menu only on the tokens they control: their character, the combat. While
      // they edit everything, also the light switch and delete.
      const own = object && this.selection.has(object.id) ? this._selectedObjects() : object ? [object] : [];
      const items = [...(openCharacter ? [openCharacter] : []), ...this._combatItems(own)];
      if (!object) return { items: this._tableMenuItems(clientX, clientY), select: null };
      items.push(...this._markerItems(object, clientX, clientY));
      if (this.permissions.edit_all && own.length && own.every((o) => this.canCopyOrDelete(o))) {
        items.push(...this._lightItems(own), {
          label: t("menu.delete"),
          danger: true,
          separator: true,
          action: () => {
            this.actions.delete(own.map((o) => o.id));
            this.selection.clear();
          },
        });
      }
      if (object.kind === "marker" && this.canCopyOrDelete(object) && !this.permissions.edit_all) {
        items.push({
          label: t("menu.delete"), danger: true, separator: true,
          action: () => { this.actions.delete([object.id]); this.selection.remove(object.id); },
        });
      }
      items.push(...this._creditItems(object, at));
      if (!items.length) return null;
      items[0].separator = false;
      return { items, select: object.kind === "marker" && this.canEdit(object) && !this.selection.has(object.id) ? [object.id] : null };
    }
    if (!object) return { items: this._tableMenuItems(clientX, clientY), select: null };
    const selected = this.selection.has(object.id);
    const objects = selected ? this._selectedObjects() : [object];
    const ids = objects.map((o) => o.id);
    const allHidden = objects.every((o) => o.data.hidden);
    const allLocked = objects.every((o) => o.data.locked);
    const layers = new Set(objects.map((o) => o.data.layer));
    const actions = this.actions;
    /** @type {import("./ContextMenu.js").MenuItem[]} */
    const items = [
      ...(openCharacter ? [openCharacter] : []),
      ...this._markerItems(object, clientX, clientY),
      {
        label: t(allHidden ? "menu.show" : "menu.hide"),
        action: () => actions.setHidden(ids, !allHidden),
        separator: !!openCharacter,
      },
      { label: t(allLocked ? "menu.unlock" : "menu.lock"), action: () => actions.setLocked(ids, !allLocked) },
      { label: t("menu.front"), action: () => actions.bringToFront(ids), separator: true },
      { label: t("menu.back"), action: () => actions.sendToBack(ids) },
    ];
    // Measures always lie on the objects layer.
    const hasMeasure = objects.some((o) => o.kind === MEASURE_KIND);
    LAYERS.filter((layer) => !hasMeasure && !(layers.size === 1 && layers.has(layer))).forEach((layer, index) =>
      items.push({
        label: t("menu.toLayer", { layer: t(`layer.${layer}`) }),
        action: () => actions.setLayer(ids, layer),
        separator: index === 0,
      }),
    );
    const movable = actions.arrangementObjects(ids);
    if (movable.length >= 2) {
      const options = /** @type {const} */ (["left", "right", "top", "bottom", "centerX", "centerY"]);
      options.forEach((action, index) => items.push({
        label: t(`arrange.${action}`), action: () => actions.arrange(ids, action),
        separator: index === 0,
      }));
    }
    if (movable.length >= 3) for (const action of /** @type {const} */ (["distributeX", "distributeY"])) {
      items.push({ label: t(`arrange.${action}`), action: () => actions.arrange(ids, action), separator: action === "distributeX" });
    }
    if (movable.length >= 2) for (const action of /** @type {const} */ (["lineX", "lineY", "circle", "rectangle"])) {
      items.push({ label: t(`arrange.${action}`), action: () => actions.arrange(ids, action), separator: action === "lineX" });
    }
    if (!this.isMaster) items.push({ label: t("menu.pull"), action: () => this.pullPlayers(boundsCenter(objects)), separator: true });
    items.push(...this._combatItems(objects), ...this._lightItems(objects), ...this._creditItems(object, at));
    const source = objects.length === 1 ? showcaseSourceOf(objects[0]) : null;
    if (source && !this.isMaster) {
      items.push({ label: t("menu.showcase"), action: () => this.showcaseSource(source), separator: true });
    }
    items.push({
      label: t("menu.delete"),
      danger: true,
      separator: true,
      action: () => {
        actions.delete(ids);
        this.selection.clear();
      },
    });
    return { items, select: selected ? null : [object.id] };
  }

  /** @returns {TableObject[]} */
  _selectedObjects() {
    return [...this.selection.ids].map((id) => this.store.get(id)).filter(/** @returns {o is TableObject} */ (o) => !!o);
  }

  /**
   * The object under a pointer event, if any.
   * @param {MouseEvent} event
   * @returns {TableObject | undefined}
   */
  _objectAt(event) {
    const element = /** @type {HTMLElement | null} */ (
      /** @type {Element} */ (event.target).closest("[data-object-id]")
    );
    return element ? this.store.get(element.dataset.objectId || "") : undefined;
  }

  /**
   * Whether a click or tap selects `target`: the GM any object, locked ones too (for their
   * Inspector); a player an unlocked one they can see. The marquee never takes locked objects.
   * @param {TableObject | null} target
   * @returns {target is TableObject}
   */
  _clickSelectable(target) {
    if (!target) return false;
    if (this.store.me.is_gm) return true;
    return !target.data.locked && !target.data.hidden && !target.data.fogged;
  }

  /**
   * @param {PointerEvent} event
   * @param {TableObject | null} clickTarget
   */
  _startMarquee(event, clickTarget) {
    event.preventDefault();
    this._marquee = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      additive: event.shiftKey,
      clickTarget,
      dragged: false,
    };
    this._showMarqueeMode(event.altKey);
  }

  /** The HUD's box selection switch; viewers and denied users select nothing. */
  _showSelectionMode() {
    this.hud.setSelectionMode(this.selection.mode, !this.isViewer && this.role !== "denied" &&
      !this.root.classList.contains("is-denied"));
  }

  /** @param {boolean} alt */
  _showMarqueeMode(alt) {
    const mode = this.selection.modeFor(alt);
    this.marqueeElement.dataset.mode = mode;
    this.marqueeModeLabel.textContent = t(`selection.${mode}`);
  }

  /** @param {PointerEvent} event */
  _onMarqueeMove(event) {
    const marquee = this._marquee;
    if (!marquee || event.pointerId !== marquee.pointerId) return;
    this._showMarqueeMode(event.altKey);
    const dx = event.clientX - marquee.startX;
    const dy = event.clientY - marquee.startY;
    if (!marquee.dragged && Math.hypot(dx, dy) < CLICK_TOLERANCE) return;
    if (!marquee.dragged) this.viewport.setPointerCapture(event.pointerId);
    marquee.dragged = true;
    const rect = this.camera.rect;
    const element = this.marqueeElement;
    element.hidden = false;
    element.style.transform = `translate(${Math.min(marquee.startX, event.clientX) - rect.left}px, ${
      Math.min(marquee.startY, event.clientY) - rect.top
    }px)`;
    element.style.width = `${Math.abs(dx)}px`;
    element.style.height = `${Math.abs(dy)}px`;
  }

  /**
   * @param {PointerEvent} event
   * @param {boolean} [cancelled]
   */
  _onMarqueeEnd(event, cancelled = false) {
    const marquee = this._marquee;
    if (!marquee || event.pointerId !== marquee.pointerId) return;
    this._marquee = null;
    this.marqueeElement.hidden = true;
    if (cancelled) return;
    if (!marquee.dragged) {
      const target = marquee.clickTarget;
      if (this._clickSelectable(target)) {
        if (marquee.additive) this.selection.toggle(target.id);
        else this.selection.set([target.id]);
      } else if (!marquee.additive) {
        this.selection.clear();
      }
      return;
    }
    const a = this.camera.screenToWorld(marquee.startX, marquee.startY);
    const b = this.camera.screenToWorld(event.clientX, event.clientY);
    const minX = Math.min(a.x, b.x);
    const maxX = Math.max(a.x, b.x);
    const minY = Math.min(a.y, b.y);
    const maxY = Math.max(a.y, b.y);
    let hits = this.store.all().filter((object) => {
      if (object.data.locked || (!this.store.me.is_gm && (object.data.hidden || object.data.fogged))) return false;
      const box = worldBounds(object);
      return box.minX < maxX && box.maxX > minX && box.minY < maxY && box.maxY > minY;
    });
    if (this.selection.modeFor(event.altKey) === "tokens") hits = hits.filter((object) => object.kind === "token");
    const ids = hits.map((object) => object.id);
    if (marquee.additive) this.selection.add(ids);
    else this.selection.set(ids);
  }

  /** @param {import("./types.js").DiceRoll} roll */
  _onDiceRolled(roll) {
    this.diceLog?.addLive(roll);
    // On a phone the panel of the rolling character covers the dice: it steps aside meanwhile.
    const restore = this.characterPanel?.stepAsideFor(roll) || null;
    this.dice
      .roll(roll)
      .catch((error) => console.error("table: dice roll failed", error))
      .finally(() => restore?.());
  }

  /**
   * Ctrl+C with selected objects puts their ids on the clipboard (not inside text fields, nor
   * over a text selection). A player copies only the measures they may move.
   * @param {ClipboardEvent} event
   */
  _onCopy(event) {
    if (isEditable(event.target) || hasTextSelection() || !event.clipboardData || !this.store.table) return;
    const ids = this._copyableIds([...this.selection.ids]);
    if (!ids.length) return;
    const text = JSON.stringify({ phasesix_table: this.store.table.id, ids });
    event.clipboardData.setData("text/plain", text);
    event.clipboardData.setData(OBJECTS_MIME, text);
    event.preventDefault();
  }

  /**
   * Paste objects copied on this table, centred on `at`; the copies become the selection. The
   * same payload pasted again at the same spot cascades.
   * @param {string} text  the clipboard's text
   * @param {{x: number, y: number}} at
   * @returns {boolean} whether the text was copied objects of this table
   */
  _pasteObjects(text, at) {
    if (this.isViewer) return true;
    const payload = readCopiedObjects(text);
    if (!payload || !this.store.table || String(payload.table) !== String(this.store.table.id)) return false;
    if (this.pathTool.drawing || this.pathTool.editing) return true;
    const ids = this._copyableIds(payload.ids);
    if (!ids.length) return true;
    const last = this._lastPaste;
    const count = last && last.text === text && Math.hypot(last.at.x - at.x, last.at.y - at.y) < 1 ? last.count + 1 : 0;
    this._lastPaste = { text, at, count };
    this.sync
      .duplicate(ids, at.x + count * PASTE_CASCADE, at.y + count * PASTE_CASCADE)
      .then((copies) => this._selectWhenAdded(copies))
      .catch((error) => this.hud.notify(error instanceof Error ? error.message : String(error), "error"));
    return true;
  }

  /**
   * The ids the local user may copy (`canCopy`), in order. Objects that are gone are
   * skipped.
   * @param {string[]} ids
   */
  _copyableIds(ids) {
    return ids
      .filter((id) => {
        const object = this.store.get(id);
        return !!object && this.canCopy(object);
      })
      .slice(0, MAX_COPY);
  }

  /**
   * Select objects once they are all in the store: the server may answer a paste before the
   * copies' broadcasts arrive.
   * @param {string[]} ids
   */
  _selectWhenAdded(ids) {
    if (!ids.length) return;
    const present = () => ids.every((id) => this.store.get(id));
    if (present()) {
      this.selection.set(ids);
      return;
    }
    const stop = () => {
      window.clearTimeout(timer);
      off();
    };
    const timer = window.setTimeout(stop, 5000);
    const off = this.store.on("added", () => {
      if (!present()) return;
      stop();
      this.selection.set(ids);
    });
  }

  /** @param {KeyboardEvent} event */
  _onKeyDown(event) {
    // The marker dialog owns its keys, including Backspace and Escape; neither may
    // delete the current selection or run a table shortcut behind the dialog.
    if (this.markerPicker?.pending) return;
    if (event.key === "Shift") this._setKeyPanFast(true);
    if (isEditable(event.target)) return;
    if (this._onPathKey(event)) return;
    if (event.code in KEY_PAN_DIRECTIONS) {
      // Menus, pickers and tabs move their focus with the arrows themselves; panels scroll.
      if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented || event.isComposing) return;
      if (usesArrowKeys(event.target) || insideScrollable(event.target, this.viewport)) return;
      event.preventDefault();
      this._setKeyPanFast(event.shiftKey);
      this._setPanKey(event.code, true);
      return;
    }
    switch (event.key) {
      case "Delete":
      case "Backspace":
        if (this.selection.size) {
          event.preventDefault();
          this.deleteSelection();
        }
        break;
      case "m":
      case "M":
        if (event.ctrlKey || event.metaKey || event.altKey) break;
        event.preventDefault();
        this.setRulerMode(!this.rulerTool.active);
        break;
      case "Escape":
        if (this.rulerTool.isMeasuring) this.rulerTool.cancel();
        else if (this.rulerTool.active) this.setRulerMode(false);
        else if (this.mapPanel.fitting) this.mapPanel.cancelFit();
        else this.selection.clear();
        break;
      case "Home":
        event.preventDefault();
        this.fitAll();
        break;
      case "+":
      case "=":
        this._zoomStep(ZOOM_STEP);
        break;
      case "-":
        this._zoomStep(1 / ZOOM_STEP);
        break;
      default:
        // Space activates a focused button (HUD, menus); elsewhere it pans while held.
        if (event.code === "Space" && !event.repeat && !isActivatable(event.target)) {
          event.preventDefault();
          this._setSpace(true);
        }
    }
  }

  /**
   * Keys of the pen tool and of a path's edit mode: Enter finishes a drawing, Escape cancels it
   * or leaves edit mode, Delete/Backspace takes a drawn node back or deletes the selected node.
   * @param {KeyboardEvent} event
   * @returns {boolean} whether the key was handled
   */
  _onPathKey(event) {
    const tool = this.pathTool;
    if (tool.drawing) {
      if (event.key === "Enter") tool.finishDraw();
      else if (event.key === "Escape") tool.cancelDraw();
      else if (event.key === "Delete" || event.key === "Backspace") tool.undoNode();
      else return false;
      event.preventDefault();
      return true;
    }
    if (!tool.editing) return false;
    if (event.key === "Escape") tool.stopEditing();
    else if ((event.key === "Delete" || event.key === "Backspace") && tool.deleteNode()) {
      // Deleted a node, not the path.
    } else return false;
    event.preventDefault();
    return true;
  }

  /**
   * A double click on a path: enter edit mode; in edit mode a node switches between smooth
   * and corner, and the curve gets a new node.
   * @param {{target: EventTarget | null, clientX: number, clientY: number}} event  a double click or tap
   * @param {TableObject} object
   * @returns {boolean} whether it was handled
   */
  _onPathDoubleClick(event, object) {
    if (!this.canEdit(object)) return false;
    const tool = this.pathTool;
    if (tool.editing?.id !== object.id) {
      tool.edit(object.id);
      return true;
    }
    const grip = /** @type {Element} */ (event.target).closest("[data-handle]");
    if (grip instanceof HTMLElement && grip.dataset.handle === "path-node") {
      tool.selectNode(object.id, Number(grip.dataset.node));
      tool.toggleNodeType();
      return true;
    }
    if (!grip) tool.insertAt(event.clientX, event.clientY);
    return true;
  }

  /** @param {boolean} held */
  _setSpace(held) {
    this._spaceHeld = held;
    this.viewport.classList.toggle("is-space-held", held);
  }

  /**
   * A pan key is pressed or released: the camera pans while any is held, diagonally for two.
   * @param {string} code  `event.code`, a key of `KEY_PAN_DIRECTIONS`
   * @param {boolean} held
   */
  _setPanKey(code, held) {
    if (held === this._panKeysHeld.has(code)) return;
    if (held) this._panKeysHeld.add(code);
    else this._panKeysHeld.delete(code);
    this._updateKeyPan();
  }

  /** @param {boolean} fast */
  _setKeyPanFast(fast) {
    if (fast === this._keyPanFast) return;
    this._keyPanFast = fast;
    if (this._panKeysHeld.size) this._updateKeyPan();
  }

  /** Release all pan keys, e.g. when the window loses focus and misses their keyup. */
  _stopKeyPan() {
    this._panKeysHeld.clear();
    this._updateKeyPan();
  }

  _updateKeyPan() {
    let dx = 0;
    let dy = 0;
    for (const code of this._panKeysHeld) {
      const [x, y] = KEY_PAN_DIRECTIONS[/** @type {keyof typeof KEY_PAN_DIRECTIONS} */ (code)];
      dx += x;
      dy += y;
    }
    const length = Math.hypot(dx, dy);
    const speed = (this._keyPanFast ? KEY_PAN_FAST : KEY_PAN_SPEED) / (length || 1);
    this.camera.setKeyPan(-dx * speed, -dy * speed);
  }

  /** Draw every token's frame again (`tokenLooks` changed). */
  _refreshFrames() {
    for (const object of this.store.all()) {
      if (object instanceof TokenObject) object.renderContent();
    }
  }

  /**
   * Show the user's new frame on their tokens before the server's `looks` confirms it: the GM's
   * goes on the GM's tokens, a player's on their characters'.
   * @param {import("./objects/tokenFrames.js").TokenFrame} frame
   */
  _showOwnFrame(frame) {
    const looks = { gm: tokenLooks.gm, characters: Object.fromEntries(tokenLooks.characters) };
    if (this.store.me.is_gm) looks.gm = frame;
    else for (const character of this.myCharacters) looks.characters[character.id] = frame;
    tokenLooks.set(looks);
  }

  /** @param {number} factor */
  _zoomStep(factor) {
    const rect = this.camera.rect;
    this.camera.zoomAt(factor, rect.width / 2, rect.height / 2);
  }
}

/** A short buzz for a touch gesture that fired, where the device can vibrate. */
function vibrate() {
  if (typeof navigator.vibrate === "function") navigator.vibrate(PING_VIBRATE_MS);
}

/**
 * A short id for a new saved view, unique among the user's views.
 * @param {import("./types.js").SavedView[]} views
 */
function newViewId(views) {
  const taken = new Set(views.map((view) => view.id));
  let id = "";
  while (!id || taken.has(id)) id = Math.random().toString(36).slice(2, 10).padEnd(8, "0");
  return id;
}

/** @param {number} value */
function round2(value) {
  return Math.round(value * 100) / 100;
}

/** @param {string} className */
function div(className) {
  const element = document.createElement("div");
  element.className = className;
  return element;
}

/**
 * Axis aligned world bounds of an object, including its rotation.
 * @param {TableObject} object
 */
function worldBounds(object) {
  return rotatedBounds(object.data);
}

/**
 * The centre of the objects' world bounding box.
 * @param {TableObject[]} objects
 */
function boundsCenter(objects) {
  const boxes = objects.map(worldBounds);
  return {
    x: (Math.min(...boxes.map((box) => box.minX)) + Math.max(...boxes.map((box) => box.maxX))) / 2,
    y: (Math.min(...boxes.map((box) => box.minY)) + Math.max(...boxes.map((box) => box.maxY))) / 2,
  };
}

/**
 * The campaign source a token was made from, for the showcase, or null.
 * @param {TableObject} object
 * @returns {{kind: string, id: number} | null}
 */
function showcaseSourceOf(object) {
  if (object.kind !== "token") return null;
  if (object.data.foe_id != null) return { kind: "plot_foe", id: object.data.foe_id };
  if (object.data.character_foe_id != null) return { kind: "pet", id: object.data.character_foe_id };
  if (object.data.character_id != null) return { kind: "character", id: object.data.character_id };
  return null;
}

/** @param {EventTarget | null} target */
function isActivatable(target) {
  return target instanceof Element && !!target.closest("button, a[href], [role='menuitem']");
}

/**
 * Whether the target is in a widget that moves its focus with the arrow keys.
 * @param {EventTarget | null} target
 */
function usesArrowKeys(target) {
  return (
    target instanceof Element &&
    !!target.closest(ARROW_KEY_ROLES.map((role) => `[role='${role}']`).join(", "))
  );
}

/** Roles of widgets that move their focus with the arrow keys, so these keys don't pan there. */
const ARROW_KEY_ROLES = ["menu", "menubar", "tablist", "radiogroup", "listbox", "grid", "tree", "slider", "dialog", "alertdialog"];

/** Whether the user selected text on the page (a copy then copies that text). */
function hasTextSelection() {
  const selection = window.getSelection();
  return !!selection && !selection.isCollapsed && selection.toString().trim() !== "";
}

/**
 * The table and object ids of a clipboard text written by `_onCopy`, or null.
 * @param {string} text
 * @returns {{table: number | string, ids: string[]} | null}
 */
function readCopiedObjects(text) {
  if (!text.startsWith("{")) return null;
  try {
    const json = JSON.parse(text);
    if (json && json.phasesix_table != null && Array.isArray(json.ids)) {
      return { table: json.phasesix_table, ids: json.ids.map(String) };
    }
  } catch {
    // Some other text.
  }
  return null;
}

/** @param {EventTarget | null} target */
function isEditable(target) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}

/**
 * Whether the object has its own uploaded file: a url that is no linked token's source image.
 * @param {import("./types.js").ObjectData} data
 */
function hasUploadedFile(data) {
  if (!data.url) return false;
  if (data.kind !== "token") return true;
  return data.character_id == null && data.foe_id == null && data.character_foe_id == null;
}

// @ts-check
import { Access } from "./access.js";
import { AccessDialog } from "./AccessDialog.js";
import { AdventurePicker } from "./AdventurePicker.js";
import { AddMenu } from "./AddMenu.js";
import { Camera, insideScrollable } from "./Camera.js";
import { CharacterPanel } from "./CharacterPanel.js";
import { Cloth } from "./Cloth.js";
import { ClothPattern } from "./ClothPattern.js";
import { CombatTracker } from "./CombatTracker.js";
import { ContextMenu } from "./ContextMenu.js";
import { DiceLog } from "./DiceLog.js";
import { DiceBag } from "./DiceBag.js";
import { DiceKeys } from "./DiceKeys.js";
import { DieValuePrompt } from "./DieValuePrompt.js";
import { KeepAsPrompt, UploadDialog } from "./UploadDialog.js";
import { DicePanel } from "./DicePanel.js";
import { DiceTray } from "./DiceTray.js";
import { CursorSection } from "./CursorSection.js";
import { applyEffectClasses, effectEnabled, EFFECTS_EVENT, effectsReduced, motionReduced, onMotionReducedChange } from "./effectSettings.js";
import { CursorShare, GhostCursors, shareCursor } from "./GhostCursors.js";
import { GmActions } from "./GmActions.js";
import { GmInfos } from "./GmInfos.js";
import { GmInfoSearch } from "./GmInfoSearch.js";
import { Hud } from "./Hud.js";
import { HttpError } from "./http.js";
import { t } from "./i18n.js";
import { ImageEffects } from "./ImageEffects.js";
import { InitiativePrompt } from "./InitiativePrompt.js";
import { Inspector } from "./Inspector.js";
import { LooksPanel } from "./LooksPanel.js";
import { MapPanel } from "./MapPanel.js";
import { Marquee } from "./Marquee.js";
import { MarkerStylePicker } from "./MarkerStylePicker.js";
import { MarkerTool } from "./MarkerTool.js";
import { MasterLock } from "./MasterLock.js";
import { round2 } from "./math.js";
import { MeasureBar } from "./MeasureBar.js";
import { MeasureLabels } from "./MeasureLabels.js";
import { battlemapAt, snapDrop, snapMove } from "./objects/grid.js";
import { audioMasterVolume } from "./objects/AudioMasterVolume.js";
import { MAX_CONVERT } from "./objects/convert.js";
import { GM_INFO_KIND } from "./objects/GmInfoObject.js";
import { MARKER_STYLES, objectMarkerColor } from "./objects/markerStyles.js";
import { COLORS, LINE_HEIGHT, lineBox, MEASURE_KIND, MIN_EXTENT, newMeasureBox } from "./objects/measure.js";
import { NoteObject } from "./objects/NoteObject.js";
import { isLabel, LABEL_STYLE, NOTE_SIZES, readNoteLook } from "./objects/noteStyles.js";
import { nextToken, ownTokens } from "./myTokens.js";
import { ObjectStore } from "./ObjectStore.js";
import { OffscreenObjects } from "./OffscreenObjects.js";
import { PATH_KIND, setPathCameraScale } from "./objects/PathObject.js";
import { PathBar } from "./PathBar.js";
import { PathTool } from "./PathTool.js";
import { Pings, readPingStyle } from "./Ping.js";
import { PropLayer } from "./PropLayer.js";
import { MOTION, uncoveredArea } from "./PropMotion.js";
import { PropPicker } from "./PropPicker.js";
import { PressGuard } from "./pressGuard.js";
import { RememberedLooks } from "./rememberedLooks.js";
import { propLibrary } from "./props/library.js";
import { Rulers, RulerTool } from "./Ruler.js";
import { markerGroups, SavedViewsMenu } from "./SavedViewsMenu.js";
import { TableMenu } from "./TableMenu.js";
import { Selection } from "./Selection.js";
import { rotatedBounds } from "./selectionGeometry.js";
import { SettingsDialog } from "./SettingsDialog.js";
import { Showcase } from "./Showcase.js";
import { StepArrows } from "./StepArrows.js";
import { TableEffects } from "./TableEffects.js";
import { soundGate } from "./SoundGate.js";
import { readHealth } from "./objects/token.js";
import { TokenObject } from "./objects/TokenObject.js";
import { TokenMotionController } from "./TokenMotionController.js";
import { tokenLooks } from "./objects/tokenFrames.js";
import { sourceLink, TokenPicker } from "./TokenPicker.js";
import { isTouch, TouchGestures, touchTarget } from "./TouchGestures.js";
import { TouchTaps } from "./TouchTaps.js";
import { LAYERS } from "./types.js";
import { Transformer } from "./Transformer.js";
import { div } from "./ui.js";
import { guardFileDrops, Uploader } from "./Uploader.js";
import { setUserColor, setUserColors, userColor } from "./userColors.js";
import { setUserTrail, setUserTrails } from "./userTrails.js";
import { WorldPicker } from "./WorldPicker.js";

/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./types.js").Transform} Transform */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./types.js").DicePrefsConfig} DicePrefsConfig */
/** @typedef {import("./types.js").OwnCharacter} OwnCharacter */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Layers from bottom to top. */
const ZOOM_STEP = 1.25;
/** "Go to my token" zooms in until the token is at least this wide on screen (CSS px). */
const MY_TOKEN_MIN_PX = 56;
/** Arrow keys, WASD and hjkl pan this fast (screen px/s), with Shift `KEY_PAN_FAST`. */
const KEY_PAN_SPEED = 600;
/**
 * Whether an element is shown: `checkVisibility`, or where a browser lacks it (Safari before
 * 17.4) its layout box and computed visibility.
 * @param {HTMLElement} element
 */
function shown(element) {
  if (typeof element.checkVisibility === "function") return element.checkVisibility();
  const style = getComputedStyle(element);
  return style.display !== "none" && style.visibility !== "hidden" && element.getClientRects().length > 0;
}

/** Table chrome that covers the world where it is shown: panels, side panels, the HUD bar. */
const TABLE_CHROME = ".table-panel, .table-hud__bar, .table-character-panel.is-open, .table-combat, .table-dice-log, .table-measure-bar";
/** A die or toss refused for going too fast says so once in this while (ms); so does a refused toss. */
const THROTTLE_TOAST_MS = 2500;
const KEY_PAN_FAST = 1800;
/**
 * Direction the view moves for each pan key (the camera moves the other way), by `event.code`:
 * the key's position, so AZERTY gets ZQSD and Shift does not change the key on keyup. Bare
 * letters are reserved for panning; other table shortcuts take a modifier (M is older; R and
 * the digits go to the die under the mouse, `DiceKeys`, and pan nothing).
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
/** A new text label's box holds about 16 letters a line of its text size. */
const LABEL_LETTERS = 16;

/**
 * The groups of the "Add" menu and their headings: pieces on the table, notes and media, what
 * marks or measures it, and content prepared elsewhere (the adventure, the world).
 * @type {Readonly<Record<string, import("./i18n.js").LabelKey>>}
 */
export const ADD_GROUPS = Object.freeze({
  pieces: "add.group.pieces",
  content: "add.group.content",
  mark: "add.group.mark",
  sources: "add.group.sources",
});
/** Elements inside the table that handle their own pointer input. */
const INTERACTIVE = "button, input, select, textarea, label, a, [contenteditable='true'], [contenteditable='plaintext-only']";

/**
 * The virtual table: builds the DOM inside the root element and wires camera, store, sync,
 * selection, transformer and uploader together.
 *
 * What the user sees and may do is `access`'s to say (access.js); `_applyAccess` puts its answers
 * on the HUD, the tools and the objects whenever they change. While it is read-only (a viewer, a
 * preview, a locked table) every press pans, nothing selects, pings, measures, rolls or opens a
 * menu, and the HUD keeps the camera controls; a viewer gets the "View only" badge next to them.
 * "denied", or the socket's 4403 close, shows the `AccessDialog` instead of connecting.
 */
export class Table {
  /**
   * @param {HTMLElement} root
   * @param {{sync: Sync, players?: Player[], gmUserIds?: number[], maxUploadMb?: number, characterPanelUrl?: string, foePanelUrl?: string, petPanelUrl?: string, vehiclePanelUrl?: string,
   *   myCharacters?: OwnCharacter[], dicePrefs?: DicePrefsConfig | null, diceLogUrl?: string,
   *   tablePrefs?: import("./types.js").TablePrefsConfig | null,
   *   role?: import("./types.js").ConfigMe["role"], locked?: boolean, loginUrl?: string | null,
   *   backUrl?: string | null}} options  `locked`: the page says the table opens locked (a master
   *   plot's table for its GM): it is, from here on, before any state
   */
  constructor(root, {
    sync,
    players = [],
    gmUserIds = [],
    maxUploadMb,
    characterPanelUrl,
    foePanelUrl,
    petPanelUrl,
    vehiclePanelUrl,
    myCharacters = [],
    dicePrefs = null,
    diceLogUrl,
    tablePrefs = null,
    role,
    locked = false,
    loginUrl = null,
    backUrl = null,
  }) {
    this.root = root;
    this.sync = sync;
    /** @type {AccessDialog | null} built when access is denied */
    this.accessDialog = null;
    this._dialogLinks = { loginUrl, backUrl };
    if (role === "viewer" || role === "preview") {
      // Nothing to roll, no sheets to open, no dice preferences to save.
      characterPanelUrl = foePanelUrl = petPanelUrl = vehiclePanelUrl = undefined;
      myCharacters = [];
      dicePrefs = null;
      tablePrefs = null;
    }
    /** What the user sees and may do here; every gate asks it and follows its `change`. */
    this.access = new Access({ role: role || null, locked, characters: myCharacters.map((character) => character.id) });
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
    /** The box selection with the mouse; its box is the overlay's first child. */
    this.marquee = new Marquee(this);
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
    /** @type {import("./types.js").SyncStatus} */
    this._syncStatus = "connecting";
    /** Sends the user's own pointer, unless the table is read-only or they switched it off here. */
    this.cursorShare = new CursorShare({
      viewport: this.viewport,
      camera: this.camera,
      send: (x, y) => this.sync.cursor(x, y),
      leave: () => this.sync.cursorLeave(),
      allowed: () => this._online && this.cursorsOn && !this.access.readOnly && shareCursor(),
    });
    this.store = new ObjectStore(this.access);
    /** Dragged tokens show a ghost; drops and others' moves glide, with their mover's trail. */
    this.tokenMotion = new TokenMotionController({
      store: this.store,
      world: this.world,
      scale: () => this.camera.scale,
      // A selected, hovered or pinned token's frame and controls follow its shown position.
      onFrame: (ids) => { if (ids.some((id) => this.transformer?.showsControlsFor(id))) this.transformer.scheduleUpdate(); },
    });
    window.addEventListener("pagehide", (event) => {
      if (event.persisted) this.tokenMotion.clear();
      else this.tokenMotion.destroy();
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
      // Others' tosses fly here while the switch is on (and effects are not reduced).
      tossEnabled: () => effectEnabled("toss"),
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
      onGoToMyToken: () => this.goToMyToken(),
      onToggleRuler: () => this.setRulerMode(!this.rulerTool.active),
      onViews: () => (this.savedViewsMenu.enabled ? this.savedViewsMenu.toggle() : this.goToStartView()),
      onToggleDiceLog: () => this.diceLog?.toggle(),
      onToggleSelectionMode: () => this.selection.setMode(this.selection.mode === "tokens" ? "all" : "tokens"),
      onGmSearch: () => this.gmSearch.toggle(),
    });
    this.selection.on("mode", () => this._showSelectionMode());
    this._showSelectionMode();
    /** A master plot's table starts locked for its GM: the card to unlock it, the pill to lock again. */
    this.masterLock = new MasterLock({ root, access: this.access, locked });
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
      current: () => this.currentView(),
      // The GMs' markers (`gm_user_ids`, and a GM's own), the players', then everyone else's.
      markers: () => markerGroups(this._markerEntries(), this.playerNames, userColor,
        new Set([...gmUserIds, ...(this.access.isGm && this.access.userId != null ? [this.access.userId] : [])])),
      goToMarker: (id) => this.goToMarker(id),
    });
    /** The GM's search over the GM info (Ctrl/⌘+K or the HUD button); `gmInfos` comes later. */
    this.gmSearch = new GmInfoSearch(root, this.hud.gmSearch, {
      objects: () => this.store.all().map((object) => object.data).sort((a, b) => a.z - b.z),
      viewRect: () => this.camera.viewRect(),
      focus: (id) => this.gmInfos.focus(id),
      shown: () => this.gmInfos.shown,
      setShown: (shown) => this.gmInfos.setShown(shown),
    });
    this.transformer = new Transformer({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.access.mayEdit(object),
      canEditContent: (object) => this.access.mayEditContent(object),
      snap: (object, box, free) => this._snap(object, box, free),
      onPathNode: (id, index) => this.pathTool.selectNode(id, index),
      // The private viewer's button beside a selected or hovered character, foe or pet token.
      portrait: {
        allowed: (object) => this._portraitAllowed(object),
        open: (object) => this.showPrivatePortrait(object.data.character_id ?? null, object),
      },
      // On touch, the step arrows sit beside a selected token; its controls go to the corners.
      stepArrows: (object) => this.stepArrows?.crossFor(object) ?? 0,
      // Dragged tokens stay put under a ghost and glide to the drop (TokenMotionController).
      onDrag: {
        started: (ids, carried) => this.tokenMotion.dragStarted(ids, carried),
        ended: (cancelled) => this.tokenMotion.dragEnded(cancelled),
      },
      trail: (from, to, radius = 0) => {
        if (from && to) {
          this.rulers.show("trail", { from, to, color: "rgba(255, 255, 255, 0.75)", dashed: true, requireMap: true, gap: radius });
          return;
        }
        this.rulers.remove("trail");
      },
      // Dice and props let go of fast fly on and land; a die is rolled where the user may.
      toss: {
        enabled: () => effectEnabled("toss"),
        cell: (x, y) => battlemapAt(this.store.all().map((object) => object.data), x, y)?.grid.size || MOTION.CELL,
        view: () => this._uncoveredView(),
        // While the connection is down the toss is queued as a plain move: it slides, it does
        // not tumble onto the face it already shows.
        fling: (id, options) => this.propLayer.fling(id, { ...options, roll: options.roll && this._syncStatus !== "closed" && this._syncStatus !== "connecting" }),
        mayRoll: (object) => this.access.mayRollDie(object),
        tossed: (ids) => {
          this._tossed = { ids: new Set(ids), at: performance.now(), shown: new Set() };
        },
      },
    });
    /** Touch devices: arrows around the selected token step it one cell; `suspend()` hides them. */
    this.stepArrows = new StepArrows({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.access.mayEdit(object),
      snap: (object, box) => this._snap(object, box),
    });
    this.mapPanel = new MapPanel({
      root,
      viewport: this.viewport,
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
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
      canEdit: (object) => this.access.mayEdit(object),
      may: (what) => this.access.may("measure", what),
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
    /** The text and look each text label's box was last fitted to (`_watchLabel`). */
    /** @type {Map<string, string>} */
    this._labelFits = new Map();
    /** @type {Set<string>} */
    this._labelsToFit = new Set();
    this.pathTool = new PathTool({
      world: this.world,
      viewport: this.viewport,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.access.mayEdit(object),
      // A player's new path takes only the remembered look they may set (permissions.js).
      look: () => this.access.allowedLook("path", this.looks.get("path")),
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
      canEdit: (object) => this.access.mayEdit(object),
      canDelete: () => this.access.may("path", "create"),
      may: (what) => this.access.may("path", what),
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
    this.actions = new GmActions(this.store, sync, (object, change) => {
      this.looks.remember(lookKind(object), change.data);
      // A label made a paper again gets room for its padding (labels fit in `_watchLabel`).
      if (change.data && "style" in change.data && object.kind === "note") this._fitPaper(object.id);
    }, {
      noteLook: (change) => this.access.allowedLook("note", change),
      canArrange: (object) => this.access.mayEdit(object),
      snap: (object, box) => this._snap(object, box),
    });
    this.actions.onDiceDropped = () => this.hud.notify(t("die.dropped"), "error");
    this.inspector = new Inspector({
      root,
      store: this.store,
      selection: this.selection,
      actions: this.actions,
      players,
      camera: this.camera,
      onError: (message) => this.hud.notify(message, "error"),
      mayKeep: (object) => this.mayKeep(object),
      onKeep: (object, kind) => this.keepAs(object, kind),
    });
    this.menu = new ContextMenu(root);
    /** The context menu's entries (opened by `_openMenu`). */
    this.tableMenu = new TableMenu(this);
    /** Placing and restyling markers. */
    this.markerTool = new MarkerTool(this);
    /** The GM's GM info: its pins, card and layout; `focus(id)` and `setShown(on)` for the search. */
    this.gmInfos = new GmInfos(this);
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
          vehicleUrlTemplate: vehiclePanelUrl,
          onClose: () => this._syncCharacterButton(),
          onPortrait: (characterId, portrait) =>
            portrait ? this.showPanelPortrait(characterId, portrait) : this.showPrivatePortrait(characterId),
          onNotice: (message) => this.hud.notify(message, "error"),
        })
      : null;
    this.hud.setCharacter(!!this.characterPanel && myCharacters.length > 0, false);
    if (this.characterPanel) this._followPanelVitals(this.characterPanel);
    this._syncCharacterLook();
    // The badge's portrait and health follow the character's token on the table.
    if (myCharacters.length) {
      /** @param {TableObject} object */
      const ownToken = (object) => {
        if (object.kind === "token" && this.myCharacters.some((own) => own.id === object.data.character_id)) {
          this._syncCharacterLook();
          this._syncMyTokens();
        }
      };
      for (const event of /** @type {const} */ (["added", "changed", "removed"])) this.store.on(event, ownToken);
      this.store.on("state", () => {
        this._syncCharacterLook();
        this._syncMyTokens();
      });
    }
    /** @type {string | null} the own token "Go to my token" went to last, see `goToMyToken` */
    this._myTokenId = null;
    this._syncMyTokens();
    this.tokenPicker = new TokenPicker({
      root,
      viewport: this.viewport,
      camera: this.camera,
      sync,
      onError: (message) => this.hud.notify(message, "error"),
      onShowcase: (source) => this.showcaseSource(source),
      snapDrop: (at) => this._snapDrop(at),
      isMaster: () => this.isMaster,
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
      snapDrop: (at) => this._snapDrop(at),
      onError: (message) => this.hud.notify(message, "error"),
      onCreated: (object) => {
        this.store.upsert(object);
        this.selection.set([object.id]);
        this.glideTo(object);
      },
      // A scene's foe as several tokens: all of them selected and in view.
      onPlaced: (objects) => {
        if (!objects.length) return;
        for (const object of objects) this.store.upsert(object);
        this.selection.set(objects.map((object) => object.id));
        const minX = Math.min(...objects.map((object) => object.x));
        const minY = Math.min(...objects.map((object) => object.y));
        const maxX = Math.max(...objects.map((object) => object.x + object.width));
        const maxY = Math.max(...objects.map((object) => object.y + object.height));
        this.glideTo({ x: minX, y: minY, width: maxX - minX, height: maxY - minY });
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
      mayHideAll: () => this.access.mayManage,
      onHideAll: () => this.sync.showcase(null),
    });
    /** @type {(() => void) | null} */
    this._busyToast = null;
    // A file dropped anywhere else on the page than the board or the upload dialog is ignored,
    // never opened by the browser in place of the table.
    guardFileDrops(root.ownerDocument || document);
    this.uploader = new Uploader({
      viewport: this.viewport,
      camera: this.camera,
      sync,
      enabled: () => this.access.mayManage,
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
      onNotice: (message) => this.hud.notify(message, "info"),
      // A table whose pictures can be kept in its plot names every file first; the sandbox and
      // offline tables keep nothing and upload as they always did.
      ask: sync.canKeep
        ? async (files, pasted, upload) => {
          const outcome = await this.uploadDialog.open(files, { pasted, scope: this.keepScope, keep: true }, upload);
          // Files while the open dialog's files are on their way (or wait to be tried again).
          if (outcome === "busy") this.hud.notify(t("upload.wait"), "info");
          return outcome;
        }
        : undefined,
    });
    /** The name dialog of uploads (UploadDialog.js) and the name prompt of "Keep as…". */
    this.uploadDialog = new UploadDialog({
      root,
      // Files dropped onto the open dialog join it, as a drop onto the table would.
      onDrop: (files) => this.uploader.uploadFiles(files, this.camera.center()),
    });
    this.keepAsPrompt = new KeepAsPrompt({ root });
    /** The last paste of copied objects, to cascade the next one at the same spot. */
    /** @type {{text: string, at: {x: number, y: number}, count: number} | null} */
    this._lastPaste = null;
    /** When a `die.throttled` refusal was last shown (performance.now()). */
    this._throttledAt = -Infinity;
    /** When a `fling.throttled` refusal was last shown. */
    this._flingThrottledAt = -Infinity;
    /**
     * The user's last toss: its objects and the refusals already shown for it, so a refused toss
     * of eight dice says why once, not eight times.
     * @type {{ids: Set<string>, at: number, shown: Set<string>} | null}
     */
    this._tossed = null;
    this.dice = new DiceTray({ root, viewport: this.viewport, camera: this.camera, store: this.store, players });
    // The server supplies this URL on every campaign table, to everyone who may open it
    // (viewers too). A master plot's table has none: no panel, but DiceTray still animates.
    this.diceLog = diceLogUrl
      ? new DiceLog({
          root,
          url: diceLogUrl,
          onChange: (state) => this.hud.setDiceLog(state),
          onDismiss: () => this.hud.diceLog.focus(),
        })
      : null;
    if (this.diceLog) this.hud.diceLog.setAttribute("aria-controls", this.diceLog.element.id);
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
            this._refreshMarkers();
          },
          // The user's own moves show the new trail before the server's `looks` confirms it.
          onTrailStyle: (style) => setUserTrail(this.store.me.user_id, style),
          foreignGmFrame: () => this.access.isGm && tokenLooks.gmId !== null && tokenLooks.gmId !== this.store.me.user_id,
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
    /** Players who may and the GM put dice on the table from it ("Add" → "Dice"). */
    this.diceBag = new DiceBag({
      root,
      viewport: this.viewport,
      anchor: this.hud.add,
      camera: this.camera,
      sync,
      layer: this.propLayer,
      objects: () => this.store.all().map((object) => object.data),
      skin: () => this.dicePanel?.saved.skin || null,
      mayPlace: () => this.access.may("die", "create"),
      mayChooseSkin: () => this.access.may("die", "skin"),
      onPlaced: (id) => {
        if (this.store.get(id)) this.selection.set([id]);
      },
    });
    this.addMenu = new AddMenu(root, this.hud.add, this._addEntries(), {
      headings: ADD_GROUPS,
      onFiles: (files) => this.uploader.uploadFiles(files, this.camera.center()),
    });

    this._spaceHeld = false;
    /** Codes of the keys held for a keyboard pan (`_setPanKey`). @type {Set<string>} */
    this._panKeysHeld = new Set();
    this._keyPanFast = false;
    /** Held presses, taps, double-taps and finger pans (its press ring sits in the overlay). */
    this.taps = new TouchTaps(this);
    /**
     * The last left press on the table, so the second press of its double-click still counts
     * there when chrome (the Inspector) opened under the pointer in between (`_bindInput`).
     * @type {PressGuard<{objectId: string | null, target: Element}>}
     */
    this.pressGuard = new PressGuard();
    /** R and digits over a die (set and roll it), and the ring on the die they would hit. */
    this.diceKeys = new DiceKeys(this);
    /** "Set value…" of a die's context menu. */
    this.dieValuePrompt = new DieValuePrompt({ root });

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
    sync.on("status", (status) => this._onSyncStatus(status));
    sync.on("message", (message) => {
      if (this._onLiveMessage(message)) return;
      // The sync answers its own paste and create requests, and its heartbeats.
      if (message.type === "object.duplicated" || message.type === "object.created" || message.type === "object.converted" ||
        message.type === "presence.pong") return;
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
        setUserTrails(message.looks?.trails);
        tokenLooks.set(message.looks);
        this.hud.presence.refresh();
        this._refreshMarkers();
        return;
      }
      // The server rolls no dice for this campaign: the tracker asks for the result instead.
      if (message.type === "error" && message.code === "combat.manual") {
        this.combat.manualNeeded();
        return;
      }
      // Prop definitions first, so the prop objects of the state find theirs.
      if (message.type === "state") {
        this.tokenMotion.clear();
        // Load the saved master before constructing any playing audio objects.
        audioMasterVolume.setUser(message.me.user_id);
        propLibrary.set(message.props);
        setUserColors(message.looks?.colors);
        setUserTrails(message.looks?.trails);
        tokenLooks.set(message.looks);
      }
      this.tokenMotion.applyServerMessage(message);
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
    onMotionReducedChange(reduceEffects);
    soundGate.install();
    soundGate.on("change", (blocked) => this.hud.setSoundHint(blocked));
    // A state applies the access itself, once, when everything it brought is in place.
    this.access.on("change", () => { if (!this.store.applyingState) this._applyAccess(); });
  }

  /** Open the connection; the server answers with the full state. */
  start() {
    if (this.access.role === "denied") {
      this.denyAccess();
      return;
    }
    this._applyAccess();
    this.sync.connect();
    this.viewport.focus({ preventScroll: true });
  }

  /**
   * The connection's status changed.
   * @param {import("./types.js").SyncStatus} status
   */
  _onSyncStatus(status) {
    this.hud.setStatus(status);
    this._online = status === "open";
    this._syncStatus = status;
    // Who is still there comes back with their next move, and with the next state.
    if (!this._online) {
      this.tokenMotion.clear();
      this.ghostCursors.clear();
      this.cursorShare.shown = false;
      this.hud.presence.set(null);
      // Sets and rolls waiting for a slot are not sent after the outage (one toast says so).
      this.actions.diePacer.drop();
    }
    if (status === "open") this._queuedNotice = false;
    if (status === "denied") this.denyAccess();
    // A server of another protocol version takes nothing from this page: read-only until the
    // page has reloaded (`ProtocolReload`), so nothing is made that could never be saved.
    if (status === "outdated") this.access.setOutdated();
  }

  /** The user may not see this table (any more): the access dialog, and nothing else works. */
  denyAccess() {
    // Denied from the start, nothing changes for the access object: its gates close here.
    if (this.access.role === "denied") this._applyAccess();
    else this.access.deny();
    this.tokenMotion.destroy();
    this.hud.setStatus("denied");
    this.root.classList.add("is-denied");
    if (!this.accessDialog) this.accessDialog = new AccessDialog(this.root, this._dialogLinks);
    this.accessDialog.open();
  }

  /**
   * Put what `access` says on the table: the HUD, the tools, the panels and every object. It runs
   * on every `change` of it and with every state, in both directions: a table that was read-only
   * gets its tools back without a reload.
   */
  _applyAccess() {
    const access = this.access;
    const readOnly = access.readOnly;
    const manages = access.mayManage;
    this.root.classList.toggle("is-read-only", readOnly);
    this.hud.setViewOnly(access.role === "viewer");
    for (const object of this.store.all()) this._applyPermissions(object);
    this.settings.setManage(manages);
    if (!manages) {
      this.tokenPicker.toggle(false);
      this.propPicker.toggle(false);
      if (this.adventurePicker.isOpen) this.adventurePicker.close();
      if (this.worldPicker.isOpen) this.worldPicker.close();
    }
    if (readOnly) {
      // Whatever was under way ends here: nothing lands once the table is closed to the user.
      // The settings stay: their Performance tab is everyone's.
      this.hud.settings.hidden = false;
      this.transformer.cancel();
      this.marquee.drop();
      if (this.pathTool.drawing) this.pathTool.cancelDraw();
      if (this.pathTool.editing) this.pathTool.stopEditing();
      if (this.mapPanel.fitting) this.mapPanel.cancelFit();
      if (this.rulerTool.isMeasuring) this.rulerTool.cancel();
      this.setRulerMode(false);
      this.selection.clear();
      this.menu.close();
      if (this.characterPanel?.isOpen) this.characterPanel.close();
      this.cursorShare.stop();
    }
    // After the drag was cancelled: its way back still goes out to everyone else.
    this.sync.setReadOnly?.(readOnly);
    this._showSelectionMode();
    // The "Add" menu shows what the user may add; without an entry its button goes.
    if (!this.addMenu.hasEntries) this.addMenu.close();
    this.hud.setAdd(this.addMenu.hasEntries);
    this.gmSearch.setEnabled(access.seesHidden);
    this.hud.setGmSearch(access.seesHidden);
    this.savedViewsMenu.setEnabled(access.hasViews);
    this.hud.setViews(access.hasViews, !!this.startView);
    this._showSavedViews(this.savedViews);
    this.measureBar.update();
    this.pathBar.update();
    this.inspector.update();
    this.mapPanel.update();
    this.transformer.scheduleUpdate();
    this.gmInfos.applyAccess();
    this.showcase.applyAccess();
    this.combat.refresh();
    this.initiativePrompt.update();
  }

  /**
   * Whether the user may open this token's character, foe or companion panel: `access` says whose
   * sheets they may open, the panel which kinds it has. The server checks again.
   * @param {TableObject | null | undefined} object
   * @returns {object is TableObject}
   */
  canOpenCharacter(object) {
    const panel = this.characterPanel;
    if (!panel || !object || !this.access.mayOpenSheet(object)) return false;
    if (object.data.character_vehicle_id != null) return panel.hasVehicles;
    if (object.data.character_foe_id != null) return panel.hasPets;
    if (object.data.character_id == null) return panel.hasFoes && object.data.foe_id != null;
    return true;
  }

  /** @param {TableObject} object  a character, foe, pet or vehicle token */
  openCharacter(object) {
    if (!this.canOpenCharacter(object)) return;
    const { character_foe_id: petId, character_vehicle_id: vehicleId, character_id: characterId, foe_id: foeId, name } =
      object.data;
    if (vehicleId != null) this.characterPanel?.openVehicle(object.id, name);
    else if (petId != null) this.characterPanel?.openPet(object.id, petId, name);
    else if (characterId != null) this.characterPanel?.open(characterId, this._characterName(characterId) || name);
    else if (foeId != null) this.characterPanel?.openFoe(object.id, name);
    this._syncCharacterButton();
  }

  /** Whether the private viewer may show this token's portrait: a character, foe or pet token
   * the user sees.
   * @param {TableObject} object
   */
  _portraitAllowed(object) {
    const { character_id: characterId, foe_id: foeId, character_foe_id: petId } = object.data;
    return object.kind === "token" && (characterId != null || foeId != null || petId != null) && this.access.sees(object);
  }

  /** Show an already visible character, foe or pet image locally, without a showcase socket
   * message. The user's own characters bring their whole portrait in the page config; another
   * token's whole image is fetched for a token the user sees (`Sync.fetchPortrait`), else its
   * token image is shown.
   * @param {number | null} characterId  null for a foe or pet token
   * @param {TableObject} [token]  the character's token, when known; a foe or pet token always
   */
  async showPrivatePortrait(characterId, token) {
    const own = characterId == null ? undefined : this.myCharacters.find((character) => character.id === characterId);
    if (!token && characterId != null) {
      token = this.store.all().find((object) => object.data.character_id === characterId && this._portraitAllowed(object));
    }
    if (!own && !token) return;
    // Only the latest request opens: a slower earlier answer would show the wrong portrait.
    const request = (this._portraitRequest = (this._portraitRequest || 0) + 1);
    let image = own?.full_image_url || null;
    if (!own && token && this.sync.fetchPortrait) {
      try {
        image = await this.sync.fetchPortrait(token.id);
      } catch (error) {
        console.warn("table: portrait", error);
      }
      if (request !== this._portraitRequest) return;
      // Hidden or removed meanwhile: the portrait is no longer the user's to see.
      const current = this.store.get(token.id);
      if (!current || !this._portraitAllowed(current)) return;
      token = current;
    }
    this.showcase.openPrivate({
      name: token?.data.name || own?.name || "",
      image_url: image || token?.data.url || own?.image_url || null,
    });
  }

  /**
   * The portrait the character panel shows, large and only here; the GM can show it to everyone
   * with the table's showcase (`showcaseSource`, checked by the server again).
   * @param {number} characterId
   * @param {{name: string, image_url: string | null}} portrait
   */
  showPanelPortrait(characterId, portrait) {
    const share = this.access.mayManage ? () => this.showcaseSource({ kind: "character", id: characterId }) : null;
    this.showcase.openPrivate(portrait, share);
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

  /**
   * A foe or pet panel follows its token: when the server confirms another health or protection
   * for it (`data.health`, `data.protection_used`: a second tab, the pet's owner or GM, the
   * companion's sheet, a reconnect), the panel's page reloads its health card. Local edits not
   * yet confirmed don't count, so the card never shows a value the server may still refuse.
   * @param {CharacterPanel} panel
   */
  _followPanelVitals(panel) {
    /** What each foe or pet token's panel last showed, by token id. @type {Map<string, string>} */
    const seen = new Map();
    /** @param {TableObject} object */
    const vitals = (object) => {
      if (object.kind !== "token" || (object.data.foe_id == null && object.data.character_foe_id == null)) return null;
      const data = this.store.confirmed.get(object.id)?.data;
      return JSON.stringify([data?.health ?? null, data?.protection_used ?? null]);
    };
    /** @param {TableObject} object */
    const note = (object) => {
      const now = vitals(object);
      if (now === null) return;
      const before = seen.get(object.id);
      seen.set(object.id, now);
      if (before !== undefined && before !== now) panel.refreshToken(object.id);
    };
    this.store.on("added", note);
    this.store.on("changed", note);
    this.store.on("removed", (object) => seen.delete(object.id));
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

  /** The user's own character tokens they see on the table (`ownTokens`). */
  _myTokens() {
    return ownTokens(this.store.all(), this.myCharacters.map((character) => character.id));
  }

  _syncMyTokens() {
    this.hud.setMyTokens(this._myTokens().length);
  }

  /**
   * The badge's "Go to my token": glide to the next of the user's own tokens (the first, then
   * the others in turn), keeping the zoom unless the token would be too small to make out, and
   * select it when the user may move it. Without a token it says so.
   */
  goToMyToken() {
    const token = nextToken(this._myTokens(), this._myTokenId);
    if (!token) {
      this.hud.notify(t("character.goToTokenNone"));
      return;
    }
    this._myTokenId = token.id;
    const { x, y, width, height } = token.data;
    this.glideTo({ x, y, width, height }, MY_TOKEN_MIN_PX / Math.max(width, height, 1));
    if (this.access.mayEdit(token)) this.selection.set([token.id]);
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

  /**
   * Fly the camera to a marker (the saved views popup), zooming out only if it doesn't fit, and
   * select it when the user may change it.
   * @param {string} id
   */
  goToMarker(id) {
    const marker = this.store.get(id);
    if (!marker || marker.kind !== "marker") return;
    this.glideTo(marker.data);
    if (this.access.mayEdit(marker)) this.selection.set([id]);
  }

  /** The markers the user sees (the store holds only those) that are shown in navigation
   * (`data.navigation`), for the saved views popup. */
  _markerEntries() {
    return this.store.all().filter((object) => object.kind === "marker" && object.data.data?.navigation === true).map((object) => {
      const { group = "position", style = "" } = object.data.data || {};
      return {
        id: object.id,
        label: object.data.name || t(`marker.style.${style}`),
        group,
        style,
        color: objectMarkerColor(object.data),
        ownerId: object.data.created_by_id ?? null,
      };
    });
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
    if (!this.access.maySaveViews) return;
    this._setSavedViews([...this.savedViews, { id: newViewId(this.savedViews), name, ...this.currentView() }]);
    this.hud.flashViews();
    this.hud.notify(t("views.saved", { name }));
  }

  /**
   * GM: make a view the table's start view (where everyone opens the table), or clear it.
   * @param {import("./types.js").StartView | null} view
   */
  setStartView(view) {
    if (!this.access.mayManage) return;
    this.sync.updateTable({ start_view: view && { x: view.x, y: view.y, scale: view.scale } });
    if (view) this.hud.notify(t("startView.saved"));
  }

  /**
   * Replace the user's saved views; shown at once, the server answers with `saved_views.updated`.
   * @param {import("./types.js").SavedView[]} views
   */
  _setSavedViews(views) {
    if (!this.access.maySaveViews) return;
    this._showSavedViews(views);
    this.sync.setSavedViews(views);
  }

  /** @param {import("./types.js").SavedView[] | undefined} views */
  _showSavedViews(views) {
    this.savedViews = Array.isArray(views) ? views : [];
    this.savedViewsMenu.setState({
      views: this.savedViews,
      startView: this.startView,
      canSetStart: this.access.mayManage,
      canSave: this.access.maySaveViews,
    });
  }

  /**
   * Ping a world position: shown here at once, and to everyone else through the server. Over the
   * server's limit (3 per 2 s) nothing happens, as the server would drop it. With `pull` (the GM
   * held Shift) the players' view also flies there (`pullPlayers`); for anyone else, and on a
   * master table, it is just a ping.
   * @param {{x: number, y: number}} at
   * @param {{pull?: boolean}} [options]
   */
  ping(at, { pull = false } = {}) {
    if (!this.access.mayPing || !this.pings?.take()) return;
    this.pings.show({ ...at, name: t("ping.you"), userId: this.store.me.user_id, style: this.pingStyle });
    const spot = { x: Math.round(at.x), y: Math.round(at.y) };
    this.sync.ping(spot.x, spot.y);
    if (pull) this.pullPlayers(spot);
  }

  /**
   * Roll dice (the context menu's "Roll"), paced under the server's limit.
   * @param {string[]} ids
   */
  rollDice(ids) {
    if (!this.actions.dice(ids, "roll")) this.hud.notify(t("die.offline"), "error");
  }

  /**
   * Ask for a die's value ("Set value…") and set it.
   * @param {TableObject} die
   */
  async askDieValue(die) {
    // Back to the table afterwards: the menu that opened it is gone.
    const value = await this.dieValuePrompt.open(die, this.viewport);
    if (value === null || !this.store.get(die.id) || !this.access.mayRollDie(die)) return;
    if (!this.actions.dice([die.id], "set", value)) this.hud.notify(t("die.offline"), "error");
  }

  /**
   * GM: move every player's camera to a view of the GM's current size centred on a world point.
   * A master table has no players: the server would refuse it.
   * @param {{x: number, y: number}} at
   */
  pullPlayers(at) {
    if (!this.access.mayManage || this.isMaster) return;
    const { width, height } = this._glideTarget || this.camera.viewRect();
    const center = { x: round2(at.x), y: round2(at.y) };
    const sent = this.sync.pullView(
      {
        x: round2(at.x - width / 2),
        y: round2(at.y - height / 2),
        width: round2(width),
        height: round2(height),
      },
      center,
    );
    // Offline and in the sandbox no pull goes out, so nobody's view moves.
    if (sent) this.hud.notify(t("pull.done"));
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
      if (!this.access.isGm) this.camera.flyTo(message.rect);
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
    if (!this.access.mayManage) return;
    this.sync.showcase(sourceLink(source.kind, source.id));
  }

  /**
   * Convert notes to GM info or GM info to notes (GM): they keep their ids and come back with
   * their new kind (`ObjectStore.upsert` replaces them), and stay selected. A selection of more
   * than the server's `MAX_CONVERT` goes in batches, one after the other. The server refuses a
   * whole batch when one of it can't be converted; its error shows as a toast and the batches
   * after it are not sent.
   * @param {string[]} ids
   * @param {"gminfo" | "note"} to
   */
  async convertObjects(ids, to) {
    if (!this.access.mayManage || !ids.length) return;
    try {
      /** @type {string[]} */
      const done = [];
      for (let start = 0; start < ids.length; start += MAX_CONVERT) {
        const batch = await this.sync.convert(ids.slice(start, start + MAX_CONVERT), to);
        if (!batch.length) break;
        done.push(...batch);
      }
      if (!done.length) return;
      this.selection.set(done.filter((id) => this.store.get(id)));
      if (to === GM_INFO_KIND && done.length === 1) this.gmInfos.open(done[0]);
      else this.hud.notify(t(to === GM_INFO_KIND ? "convert.toGmInfoDone" : "convert.toNoteDone", { count: done.length }));
    } catch (error) {
      this.hud.notify(error instanceof Error ? error.message : String(error), "error");
    }
  }

  /** Delete the selected objects the local user may delete (`Access.mayCopyOrDelete`). */
  deleteSelection() {
    for (const id of [...this.selection.ids]) {
      const object = this.store.get(id);
      if (!object || !this.access.mayCopyOrDelete(object)) continue;
      this.sync.delete(id);
      this.selection.remove(id);
    }
  }

  _bindStore() {
    const store = this.store;
    // An open saved views popup lists the markers.
    for (const event of /** @type {const} */ (["added", "changed", "removed"])) {
      store.on(event, (object) => { if (object.kind === "marker") this.savedViewsMenu.refreshMarkers(); });
    }
    store.on("state", () => this.savedViewsMenu.refreshMarkers());
    // An open GM info search follows the table (and the camera, for "In view").
    for (const event of /** @type {const} */ (["added", "changed", "removed", "moved", "state"])) {
      store.on(event, () => this.gmSearch.refresh());
    }
    this.camera.on("settle", () => this.gmSearch.refresh());
    store.on("added", (object) => {
      this._place(object);
      this.tokenMotion.added(object);
      this._applyPermissions(object);
      if (object instanceof TokenObject) object.setTurn(object.id === this.combat.activeToken);
      this.combat.refresh();
    });
    store.on("changed", (object) => {
      this._place(object);
      this._applyPermissions(object);
      if (object.kind === "token") this.combat.refresh();
    });
    // Text labels take the height of their text whenever it changes, whoever changed it.
    store.on("added", (object) => this._watchLabel(object));
    store.on("changed", (object) => this._watchLabel(object));
    store.on("removed", (object) => {
      this._labelFits.delete(object.id);
      this.tokenMotion.removed(object);
      this.selection.remove(object.id);
      this.combat.refresh();
    });
    store.on("moved", (object) => {
      this.tokenMotion.moved(object);
    });
    store.on("state", ({ table, first }) => {
      this.hud.settings.hidden = false;
      // The state confirms the page's lock of a master table (or sets it, should the page not have).
      if (first) this.masterLock.begin(table);
      this._syncDiceLog(table);
      this._applyTable(table);
      this._applyAccess();
      if (first) {
        if (this.startView) this.goToStartView(0);
        else this.fitAll();
      }
    });
    store.on("table", (table) => this._applyTable(table));
    store.on("error", ({ message, id, code }) => {
      // The dice are paced under the server's limit; should a refusal still come (another tab of
      // the user's), one toast says it, not one per die.
      if (code === "die.throttled") {
        // Sent once more when a slot frees; only a second refusal shows.
        if (id && this.actions.diePacer.refused(id)) return;
        const now = performance.now();
        if (now - this._throttledAt < THROTTLE_TOAST_MS) return;
        this._throttledAt = now;
      }
      if (code === "fling.throttled") {
        const now = performance.now();
        if (now - this._flingThrottledAt < THROTTLE_TOAST_MS) return;
        this._flingThrottledAt = now;
      } else if (id && this._tossed?.ids.has(id) && performance.now() - this._tossed.at < THROTTLE_TOAST_MS) {
        if (this._tossed.shown.has(message)) return;
        this._tossed.shown.add(message);
      }
      this.hud.notify(message, "error");
    });
    this.selection.on("change", (ids) => {
      for (const object of store.all()) {
        object.element.classList.toggle("is-selected", ids.includes(object.id));
      }
    });
  }

  /**
   * The dice log on each socket state (a reconnect fills its gap), not on every table change: a
   * master plot's table has none.
   * @param {import("./types.js").TableInfo} table
   */
  _syncDiceLog(table) {
    this.diceLog?.setEnabled(!table.master);
  }

  /**
   * Show the table's settings: cloth, and the settings dialog's fields (the name is the page title).
   * @param {import("./types.js").TableInfo} table
   */
  _applyTable(table) {
    this.cloth.apply(table);
    this.clothPattern.apply(table);
    this.effects.apply(table.effect);
    // The GM's switch: off hides everyone's cursors and stops sending the own one.
    this.cursorsOn = table.cursors !== false;
    this.ghostCursors.setEnabled(this.cursorsOn);
    if (!this.cursorsOn) this.cursorShare.stop();
    this.settings.setTable(table);
    // What players may create and change follows the GM's settings through `access`, whose
    // `change` the store's update of the permissions has emitted already (`_applyAccess`).
    // Saving a new start view never moves anyone's camera; "pull players" does that.
    this.startView = table.start_view || null;
    this.hud.setViews(this.access.hasViews, !!this.startView);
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
    if (!this.access.mayManage) return;
    if (which === "tokens") {
      this.propPicker.toggle(false);
      this.tokenPicker.toggle(true);
    } else {
      this.tokenPicker.toggle(false);
      this.propPicker.toggle(true);
    }
  }

  /**
   * Put the element into its layer's container.
   * @param {TableObject} object
   */
  _place(object) {
    // GM info has its own layer above the tokens.
    const layer = object.kind === GM_INFO_KIND ? this.gmInfos.layer : this.layers[object.data.layer] || this.layers.objects;
    if (object.element.parentElement === layer) return;
    layer.append(object.element);
    // A dragged token's ghost moves to the new layer with it.
    if (object instanceof TokenObject && object.ghostElement) object.element.after(object.ghostElement);
  }

  /** @param {TableObject} object */
  _applyPermissions(object) {
    const access = this.access;
    object.setViewer({
      seesHidden: access.seesHidden,
      mayManage: access.mayManage,
      canEdit: access.mayEdit(object),
      canEditContent: access.mayEditContent(object),
    });
    if (object.kind === "marker") this.markerTool.label(object);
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
    if (free && this.access.mayManage) return null;
    // An effect covers an area freely; only position markers sit in a cell.
    if (object.kind === "marker" && object.data.data?.group === "effect") return null;
    // GM info marks a point; it never snaps.
    if (object.kind === GM_INFO_KIND) return null;
    return snapMove(this.store.all().map((other) => other.data), object.data, box);
  }

  /**
   * The world rectangle the user sees of the table, without what the inspector, side panels,
   * the HUD bar and other table chrome over the viewport cover (`uncoveredArea`).
   * @returns {import("./PropMotion.js").Rect}
   */
  _uncoveredView() {
    const viewport = this.viewport.getBoundingClientRect();
    /** @type {{left: number, top: number, right: number, bottom: number}[]} */
    const covers = [];
    for (const element of this.root.querySelectorAll(TABLE_CHROME)) {
      if (!(element instanceof HTMLElement) || element.hidden || !shown(element)) continue;
      const rect = element.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) covers.push(rect);
    }
    const free = uncoveredArea(viewport, covers);
    const topLeft = this.camera.screenToWorld(free.left, free.top);
    const bottomRight = this.camera.screenToWorld(free.right, free.bottom);
    return { x: topLeft.x, y: topLeft.y, width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y };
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

  /**
   * What a double click on an object of the table does (also the second press `_guardChrome`
   * takes for the table): a path enters or edits its nodes, a character, foe or pet token
   * opens its panel. Nothing else, no ping.
   * @param {TableObject | null | undefined} object
   * @param {{target: EventTarget | null, clientX: number, clientY: number}} at
   */
  _doubleClickOn(object, at) {
    if (object?.kind === PATH_KIND && this._onPathDoubleClick(at, object)) return;
    if (this.canOpenCharacter(object)) this.openCharacter(object);
  }

  /**
   * A press on the table can open chrome right under the pointer: selecting a token shows the
   * Inspector, which covers a token near the right edge. Then the press's release, and the further
   * presses of a double (or triple) click, land on that chrome instead of the table.
   *
   * - The release still ends the table's press (no long-press ping, no drag left open).
   * - A press outside the table at the spot of the last press on the table, within the
   *   double-click time or counted as a double click by the browser (`PressGuard.echo`), belongs
   *   to the table. The second one is replayed as the double click on the table; a third one is
   *   only swallowed. Such a press, its release, its click and double click reach nothing else
   *   (`PressGuard.swallows`), so no setting changes by accident, however long it is held.
   *   Anything that was on screen at the first press could not be under it then, as that press
   *   hit the table.
   * @param {(event: PointerEvent) => void} release  the table's own release handling
   * @param {(event: PointerEvent) => void} cancel
   */
  _guardChrome(release, cancel) {
    const guard = this.pressGuard;
    const offTable = (/** @type {Event} */ event) => !(event.target instanceof Node && this.viewport.contains(event.target));
    // The GM info card lies on the table (its overlay) but opens with a click on its pin, under
    // the pointer on a phone (a bottom sheet): a second press there is chrome's too. Its release
    // passes through the table as before.
    const onChrome = (/** @type {Event} */ event) =>
      offTable(event) || (event.target instanceof Node && this.gmInfos.card.isOpen && this.gmInfos.card.element.contains(event.target));
    const stop = (/** @type {Event} */ event) => {
      event.preventDefault();
      event.stopPropagation();
    };
    /** The pointer of the last press off the table (a mouse's events after it carry none). */
    let pointerOff = 1;
    window.addEventListener("pointerup", (event) => {
      if (!offTable(event)) return;
      release(event);
      this.transformer.release(event);
    }, true);
    window.addEventListener("pointercancel", (event) => {
      if (!offTable(event)) return;
      cancel(event);
      this.transformer.release(event);
    }, true);
    window.addEventListener("pointerdown", (event) => {
      guard.swallows("pointerdown", event.pointerId);
      if (event.button !== 0 || !onChrome(event)) return;
      pointerOff = event.pointerId;
      const touch = isTouch(event);
      const hit = guard.echo({ x: event.clientX, y: event.clientY, at: event.timeStamp, touch });
      if (!hit) return;
      stop(event);
      guard.startSwallow(event.pointerId);
      if (hit.act) this._replayDoubleClick(hit.value, event, touch);
    }, true);
    // A slow double click: the browser counts the second press (`detail`) after the system's
    // double-click time, which may be longer than DOUBLE_CLICK_MS.
    window.addEventListener("mousedown", (event) => {
      if (!event.isTrusted) return;
      if (guard.swallows("mousedown", null)) {
        stop(event);
        return;
      }
      if (event.button !== 0 || event.detail < 2 || !onChrome(event)) return;
      const hit = guard.echo({ x: event.clientX, y: event.clientY, at: event.timeStamp, touch: false, count: event.detail });
      if (!hit) return;
      stop(event);
      guard.startSwallow(pointerOff);
      if (hit.act) this._replayDoubleClick(hit.value, event, false);
    }, true);
    for (const type of ["pointerup", "pointercancel", "mouseup", "click", "dblclick", "contextmenu"]) {
      window.addEventListener(type, (event) => {
        if (!event.isTrusted) return;
        const pointerId = type.startsWith("pointer") ? /** @type {PointerEvent} */ (event).pointerId : null;
        if (guard.swallows(type, pointerId, event.timeStamp, /** @type {MouseEvent} */ (event).detail)) stop(event);
      }, true);
    }
    // A key ends a release that made no click: the next click may be the key's own.
    window.addEventListener("keydown", () => guard.keyPressed(), true);
  }

  /**
   * The double click of a guarded press, on what the first press hit: replayed there while it is
   * still on the table, so a note or a GM info pin starts editing as with an ordinary double
   * click, and the table's own handler opens a token's panel or edits a path. A finger's
   * double-tap is the table's (`TouchTaps`), which ignores the browser's double click after taps.
   * @param {{objectId: string | null, target: Element}} first  what the first press hit
   * @param {MouseEvent} event  the guarded press
   * @param {boolean} touch
   */
  _replayDoubleClick(first, event, touch) {
    this.taps.lastTap = null;
    const at = { target: first.target, clientX: event.clientX, clientY: event.clientY };
    const connected = first.target.isConnected;
    if (connected) {
      first.target.dispatchEvent(new MouseEvent("dblclick", { bubbles: true, cancelable: true, clientX: at.clientX, clientY: at.clientY, detail: 2 }));
    }
    if (touch || !connected) this._doubleClickOn(first.objectId ? this.store.get(first.objectId) : null, at);
  }

  _bindInput() {
    const viewport = this.viewport;
    const { taps, marquee } = this;
    viewport.addEventListener("pointerdown", (event) => this._onPointerDown(event));
    viewport.addEventListener("pointermove", (event) => {
      taps.longPressMove(event);
      this.pressGuard.moved({ x: event.clientX, y: event.clientY, touch: isTouch(event) });
      taps.tapMove(event);
      marquee.move(event);
      taps.panMove(event);
    });
    /** @param {PointerEvent} event */
    const release = (event) => {
      taps.cancelLongPress(event.pointerId);
      marquee.end(event);
      taps.panEnd(event);
      taps.tapEnd(event);
    };
    /** @param {PointerEvent} event */
    const cancel = (event) => {
      taps.cancelLongPress(event.pointerId);
      taps.cancelTap(event.pointerId);
      marquee.end(event, true);
      taps.panEnd(event, true);
    };
    viewport.addEventListener("pointerup", release);
    viewport.addEventListener("pointercancel", cancel);
    this._guardChrome(release, cancel);
    viewport.addEventListener("contextmenu", (event) => this._onContextMenu(event));
    // A hovered token shows its portrait button (Transformer), for the mouse only.
    viewport.addEventListener("pointerover", (event) => {
      if (event.pointerType !== "mouse") return;
      const element = /** @type {HTMLElement} */ (event.target).closest?.("[data-object-id]");
      const object = element ? this.store.get(/** @type {HTMLElement} */ (element).dataset.objectId || "") : undefined;
      this.transformer.hover(object?.kind === "token" ? object.id : null);
    });
    viewport.addEventListener("pointerleave", () => this.transformer.hover(null));
    // The middle button only pans: no autoscroll, no paste, no link opened in a new tab.
    for (const type of ["mousedown", "auxclick"]) {
      viewport.addEventListener(type, (event) => {
        if (/** @type {MouseEvent} */ (event).button === 1) event.preventDefault();
      });
    }
    viewport.addEventListener("dblclick", (event) => {
      // Two taps are handled as a double-tap already (`TouchTaps.doubleTap`).
      if (performance.now() - this.taps.lastTapAt < 1000) return;
      if (this.pathTool.drawing) {
        this.pathTool.finishDraw();
        return;
      }
      // A double click whose second press was held into a ping opens nothing.
      if (this.taps.pressFired) return;
      this._doubleClickOn(this._objectAt(event), event);
    });
    viewport.addEventListener("table-object-edit", (event) => {
      const { id, patch } = /** @type {CustomEvent} */ (event).detail;
      if (this.access.readOnly || (patch.data && !this.access.mayEditContent(this.store.get(id)))) return;
      this.store.patchLocal(id, patch);
      this.sync.update(id, patch);
    });
    // Editing a text label ended without text: it would show nothing, so it goes.
    viewport.addEventListener("table-label-empty", (event) => {
      const object = this.store.get(/** @type {CustomEvent} */ (event).detail.id);
      if (!object || !this.access.mayCopyOrDelete(object)) return;
      this.sync.delete(object.id);
      this.selection.remove(object.id);
    });
    window.addEventListener("keydown", (event) => this._onKeyDown(event));
    window.addEventListener("copy", (event) => this._onCopy(event));
    window.addEventListener("keyup", (event) => {
      if (event.code === "Space") this._setSpace(false);
      if (event.code in KEY_PAN_DIRECTIONS) this._setPanKey(event.code, false);
      else if (event.key === "Shift") {
        this._setKeyPanFast(false);
        this.taps.setShift(false);
      }
    });
    window.addEventListener("blur", () => {
      this._setSpace(false);
      this._stopKeyPan();
      // Shift may be let go elsewhere: a long press firing later would pull the players' view.
      this.taps.setShift(false);
    });
  }

  /** @param {PointerEvent} event */
  _onPointerDown(event) {
    // A second finger (pinch, two-finger pan) is no long press.
    if (this.taps.press && event.pointerId !== this.taps.press.pointerId) this.taps.cancelLongPress();
    if (this.rulerTool.isMeasuring) {
      // A right click (or another finger) during a measurement cancels it.
      if (event.button === 2 || !event.isPrimary) {
        event.preventDefault();
        this.rulerTool.cancel();
      }
      return;
    }
    if (this.transformer.isActive || this.camera.isPanning || this.marquee.active) return;
    const target = /** @type {Element} */ (event.target);
    // The middle button pans anywhere on the table: over objects, handles and their controls too.
    if (event.button === 1) {
      event.preventDefault();
      this.viewport.focus({ preventScroll: true });
      this.camera.startPan(event);
      return;
    }
    // A finger may tap (and tap twice): on the table and its objects, not on its controls. On a
    // read-only table a tap only shows a character, foe or pet token's portrait button
    // (`TouchTaps.viewerTap`).
    if (isTouch(event)) this.taps.trackTap(event, event.isPrimary && !this.rulerTool.active && !target.closest(INTERACTIVE));
    // While drawing a path, presses add its nodes (Space still pans).
    if (this.pathTool.drawing && !this._spaceHeld && this.pathTool.handlePointerDown(event)) return;
    if (target.closest(INTERACTIVE)) return;
    // A read-only table is only looked at: every press pans, nothing selects, pings or measures.
    // A GM info pin keeps its click, which opens its card to read.
    if (this.access.readOnly) {
      if (event.button === 0 && !target.closest(`[data-kind="${GM_INFO_KIND}"]`)) {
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
    if (event.isPrimary) {
      this.pressGuard.tablePress(
        { x: event.clientX, y: event.clientY, at: event.timeStamp, touch: isTouch(event) },
        { objectId: object?.id ?? null, target },
      );
    }
    // Held still, a left press pings and a finger opens the context menu: on the table, objects and handles.
    if (event.isPrimary) this.taps.startLongPress(event, object || null);

    const handle = /** @type {HTMLElement | null} */ (target.closest("[data-handle]"));
    if (handle) {
      this.transformer.startHandle(event, handle);
      return;
    }
    if (isTouch(event)) {
      this.taps.touchDown(event, object || null);
      return;
    }
    if (object && !object.data.locked && this.access.sees(object)) {
      if (event.shiftKey) {
        this.selection.toggle(object.id);
        return;
      }
      if (!this.selection.has(object.id)) this.selection.set([object.id]);
      this.transformer.startMove(event, object.id);
      return;
    }
    this.marquee.start(event, object || null);
  }

  /** A second finger came down: whatever the first one started ends, the pinch takes over. */
  _onPinchStart() {
    this.pressGuard.forget();
    this.stepArrows.suspend(true);
    this.taps.pinchStarted();
    if (this.rulerTool.isMeasuring) this.rulerTool.cancel();
    this.marquee.drop();
    this.transformer.finish();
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
    if (!this.access.may("note", "create")) return;
    this.sync.create("note", {
      x: Math.round(at.x - NOTE_SIZE.width / 2),
      y: Math.round(at.y - NOTE_SIZE.height / 2),
      ...NOTE_SIZE,
      data: { ...this.access.allowedLook("note", this.looks.get("note")), text: "" },
    });
  }

  /**
   * A text label centred on a world position, in the look the user last gave a label as far as
   * they may set it (without one, the label style's own: noteStyles.js); it is selected and its
   * text edited once it arrives (a label without text would show nothing).
   * @param {{x: number, y: number}} at
   */
  async addLabel(at) {
    if (!this.mayAddLabel) return;
    const data = { ...this.access.allowedLook("note", this.looks.get("label")), style: LABEL_STYLE, text: "" };
    const px = NOTE_SIZES[readNoteLook(data).size].px;
    const width = Math.round(LABEL_LETTERS * px * 0.6 + px);
    const height = Math.round(px * 1.25);
    const id = await this.sync.create("note", {
      x: Math.round(at.x - width / 2),
      y: Math.round(at.y - height / 2),
      width,
      height,
      data,
    });
    if (!id) return;
    const ready = () => {
      const object = this.store.get(id);
      if (!(object instanceof NoteObject)) return false;
      this.selection.set([id]);
      // Once its element is on the table, where the text can take the focus.
      requestAnimationFrame(() => {
        if (object.element.isConnected && this.access.mayEditContent(object)) object.startEditing();
      });
      return true;
    };
    if (ready()) return;
    const off = this.store.on("added", () => {
      if (ready()) off();
    });
    window.setTimeout(off, 5000);
  }

  /**
   * Whether the user may add a text label: create notes, choose their style (a label is one)
   * and write their text (a label without text is removed). The rest of its look takes the
   * label style's defaults where they may not choose it.
   */
  get mayAddLabel() {
    const access = this.access;
    return access.may("note", "create") && access.may("note", "style") && access.may("note", "text");
  }

  /**
   * A text label whose text, rendered text, look or width changed (here, on the server, in
   * another tab) takes the height of its text on the next frame: `NoteObject.labelFit` keeps
   * the centre. Whoever may move it writes the height; height and position are not part of what
   * is watched, so the write ends there (two tabs that measure alike write the same height).
   * Labels of a fresh state are noted, not refitted, so opening a table writes nothing.
   * @param {import("./objects/TableObject.js").TableObject} object
   */
  _watchLabel(object) {
    if (!(object instanceof NoteObject) || !isLabel(object.data.data)) {
      this._labelFits.delete(object.id);
      return;
    }
    const { data, html, width } = object.data;
    const key = JSON.stringify([data.text, html, data.style, data.size, data.font, width]);
    if (this._labelFits.get(object.id) === key) return;
    this._labelFits.set(object.id, key);
    if (this.store.applyingState) return;
    if (!this._labelsToFit.size) {
      requestAnimationFrame(() => {
        for (const id of this._labelsToFit) this._fitLabel(id);
        this._labelsToFit.clear();
      });
    }
    this._labelsToFit.add(object.id);
  }

  /**
   * @param {string} id
   * @param {boolean} [waited]  its font was waited for already
   */
  _fitLabel(id, waited = false) {
    const object = this.store.get(id);
    if (!(object instanceof NoteObject) || !this.access.mayEdit(object)) return;
    // A web font that has not arrived yet would measure the fallback font's lines and write a
    // wrong height: measure once it is there (or failed to come).
    const font = waited ? "" : labelFont(object);
    if (font) {
      document.fonts.load(font).catch(() => []).then(() => this._fitLabel(id, true));
      return;
    }
    const fit = object.labelFit();
    // Not laid out (off screen, being edited): try again at its next change.
    if (fit === undefined) this._labelFits.delete(id);
    if (!fit) return;
    this.store.patchLocal(id, fit);
    this.sync.update(id, fit);
  }

  /**
   * A text label that became a paper gets at least a paper's small size, around its centre.
   * @param {string} id
   */
  _fitPaper(id) {
    const object = this.store.get(id);
    if (!(object instanceof NoteObject) || isLabel(object.data.data) || !this.access.mayEdit(object)) return;
    const { x, y, width, height } = object.data;
    const w = Math.max(width, NOTE_SIZE.width / 2);
    const h = Math.max(height, NOTE_SIZE.height / 2);
    if (w === width && h === height) return;
    const fit = { x: round2(x - (w - width) / 2), y: round2(y - (h - height) / 2), width: w, height: h };
    this.store.patchLocal(id, fit);
    this.sync.update(id, fit);
  }

  /** Where this table's kept pictures go: a master plot's ("adventure") or the campaign's. */
  get keepScope() {
    return this.store.table?.master ? "adventure" : "campaign";
  }

  /**
   * Whether the GM may keep this object as a handout or location: a picture with an uploaded
   * file, not kept yet, on a table that keeps (not the sandbox or offline).
   * @param {import("./objects/TableObject.js").TableObject} object
   */
  mayKeep(object) {
    return (
      this.access.mayManage &&
      !!this.sync.canKeep &&
      (object.kind === "image" || object.kind === "map") &&
      !!object.data.url &&
      !object.data.plot_item
    );
  }

  /**
   * "Keep as handout…" / "Keep as map…": ask the name (the object's to start with), then keep the
   * picture in the plot. A picture kept meanwhile (another tab, a copy) shows the existing link.
   * @param {import("./objects/TableObject.js").TableObject} object
   * @param {"handout" | "location"} kind
   */
  async keepAs(object, kind) {
    if (!this.mayKeep(object) || !this.sync.keepAs) return;
    const name = await this.keepAsPrompt.open(object.data.name || "", kind, this.keepScope);
    if (name === null || !this.mayKeep(object)) return;
    try {
      const kept = await this.sync.keepAs(object.id, kind, name);
      this.store.upsert(kept);
      this.hud.notify(t(kind === "location" ? "keep.doneMap" : "keep.doneHandout", { name }), "info");
    } catch (error) {
      const body = error instanceof HttpError ? error.body : null;
      if (body?.code === "already" && body.plot_item && this.store.get(object.id)) {
        this.store.upsert({ ...object.data, plot_item: body.plot_item });
        this.hud.notify(body.error || String(error), "info");
        return;
      }
      this.hud.notify(error instanceof Error ? error.message : String(error), "error");
    }
  }

  /**
   * The entries of the HUD's "Add" menu, in menu order; entries of one group stay together under
   * the group's heading (`ADD_GROUPS`). Groups and the entries in them run from the most used down.
   * A new kind of content is one more entry here.
   * @returns {import("./AddMenu.js").AddEntry[]}
   */
  _addEntries() {
    // The paste/drop rule: whoever may upload adds media, notes and adventure content.
    const gm = () => this.uploader.enabled();
    const access = this.access;
    return [
      // The campaign's characters, NPCs, foes and pets as tokens: the GM's most used entry.
      { id: "tokens", label: "tokens.open", icon: "pawn", group: "pieces", when: () => access.mayManage, run: () => this.openPicker("tokens") },
      { id: "props", label: "add.props", icon: "cube", group: "pieces", when: () => access.mayManage, run: () => this.openPicker("props") },
      { id: "dice", label: "add.dice", icon: "dice", group: "pieces", when: () => access.may("die", "create"), run: () => this.diceBag.open() },
      { id: "media", label: "add.media", icon: "image", group: "content", when: gm, run: () => this.addMenu.chooseFiles() },
      { id: "note", label: "add.note", icon: "note", group: "content", when: () => access.may("note", "create"), run: () => this.addNote(this.camera.center()) },
      { id: "label", label: "add.label", icon: "label", group: "content", when: () => this.mayAddLabel, run: () => this.addLabel(this.camera.center()) },
      { id: "gminfo", label: "gminfo.add", icon: "gmInfo", group: "content", when: () => access.mayManage, run: () => this.gmInfos.add(this.camera.center()) },
      {
        id: "marker",
        label: "marker.add",
        icon: "marker",
        group: "mark",
        when: () => access.mayPlaceMarkers,
        run: () => this.markerTool.add(this.camera.center()),
      },
      { id: "measure", label: "add.measure", icon: "measureLine", group: "mark", when: () => access.may("measure", "create"), run: () => this.addMeasure(this.camera.center()) },
      {
        id: "path",
        label: "add.path",
        icon: "path",
        group: "mark",
        when: () => access.may("path", "create"),
        run: () => {
          if (!access.may("path", "create")) return;
          this.pathTool.startDraw();
          this.hud.notify(t("path.drawHint"));
        },
      },
      {
        id: "adventure",
        label: "add.fromAdventure",
        icon: "book",
        group: "sources",
        when: gm,
        run: () => this.addFromAdventure(this.camera.center()),
      },
      { id: "world", label: "add.fromWorld", icon: "globe", group: "sources", when: gm, run: () => this.addFromWorld(this.camera.center()) },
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
    if (!this.access.may("measure", "create")) return;
    const off = this.store.on("added", (object) => {
      if (object.kind !== MEASURE_KIND || object.data.x !== round2(box.x) || object.data.y !== round2(box.y)) return;
      off();
      this.selection.set([object.id]);
    });
    window.setTimeout(off, 5000);
    this.sync.create(MEASURE_KIND, {
      name: t("measure.title"),
      x: round2(box.x),
      y: round2(box.y),
      width: round2(box.width),
      height: round2(box.height),
      rotation: round2(box.rotation || 0),
      data,
    });
  }

  /**
   * Turn the ruler tool on or off: while on, a left drag measures instead of selecting.
   * @param {boolean} active
   */
  setRulerMode(active) {
    if (this.access.readOnly) active = false;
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
    if (this.access.mayManage) this.adventurePicker.open(at);
  }

  /**
   * Open the world picker (wiki pages, foes) for an object centred on a world position (GM).
   * @param {{x: number, y: number}} at
   */
  addFromWorld(at) {
    if (this.access.mayManage) this.worldPicker.open(at);
  }

  /**
   * Move the camera smoothly so the box is in view, zooming out only if it doesn't fit, and in
   * only up to `minScale` (a box that would be too small to make out).
   * @param {{x: number, y: number, width: number, height: number}} box  world coordinates
   * @param {number} [minScale]
   */
  glideTo(box, minScale = 0) {
    const camera = this.camera;
    const rect = camera.rect;
    if (!rect.width || !rect.height) return;
    const margin = 80;
    const fit = Math.min((rect.width - margin * 2) / box.width, (rect.height - margin * 2) / box.height);
    const scale = Math.max(0.05, Math.min(Math.max(camera.scale, minScale), fit));
    const target = {
      scale,
      x: rect.width / 2 - (box.x + box.width / 2) * scale,
      y: rect.height / 2 - (box.y + box.height / 2) * scale,
    };
    const start = { scale: camera.scale, x: camera.x, y: camera.y };
    const duration = motionReduced() ? 0 : 600;
    const begin = performance.now();
    // While gliding, "Bring players' view here" sends where the glide ends, not the half-way view.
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
   * Right click: the context menu of the object or the empty table (see `TableMenu.menuAt`).
   * @param {MouseEvent} event
   */
  _onContextMenu(event) {
    event.preventDefault();
    if (this.access.readOnly) return;
    // A finger held on the table opens the menu itself (`TouchTaps`); the browser's never opens.
    if (/** @type {PointerEvent} */ (event).pointerType === "touch" || this.touch.touching) return;
    // A right click while measuring cancels the measurement instead of opening a menu.
    if (this.rulerTool.isMeasuring) this.rulerTool.cancel();
    if (performance.now() - this.rulerTool.cancelledAt < 1000) return;
    // Touch browsers send a contextmenu after a long press, which opened the menu already.
    if (performance.now() - this.taps.longPressAt < 1500) return;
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
    const menu = this.tableMenu.menuAt(object, clientX, clientY);
    if (!menu) return false;
    if (menu.select) this.selection.set(menu.select);
    this.menu.open(clientX, clientY, menu.items, options);
    return true;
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

  /** The HUD's box selection switch; on a read-only table nothing is selected. */
  _showSelectionMode() {
    this.hud.setSelectionMode(this.selection.mode, !this.access.readOnly);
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
    if (this.access.readOnly) return true;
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
   * The ids the local user may copy (`Access.mayCopy`), in order. Objects that are gone are
   * skipped.
   * @param {string[]} ids
   */
  _copyableIds(ids) {
    return ids
      .filter((id) => {
        const object = this.store.get(id);
        return !!object && this.access.mayCopy(object);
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
    // A modal layer owns its keys, including Backspace and Escape; none may delete the
    // selection or run a table shortcut behind it.
    if (this._modalOpen()) return;
    if (event.key === "Shift") {
      this._setKeyPanFast(true);
      this.taps.setShift(true);
    }
    if (isEditable(event.target)) return;
    // Ctrl/⌘+K: the GM info search (bare letters pan the table).
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "k" && this.gmSearch.enabled) {
      event.preventDefault();
      this.gmSearch.toggle();
      return;
    }
    if (this._onPathKey(event)) return;
    // Before the pan keys: on a layout where R or a digit lies on one, the die still gets it.
    if (this.diceKeys.key(event)) return;
    if (event.code in KEY_PAN_DIRECTIONS) {
      // Menus, pickers and tabs move their focus with the arrows themselves; panels scroll.
      if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented || event.isComposing) return;
      // The GM info card read with the focus on it pans like the map (its text scrolls by wheel,
      // finger and PageUp/PageDown).
      const onCard = this.gmInfos.card.keysPass(event.target);
      if (!onCard && (usesArrowKeys(event.target) || insideScrollable(event.target, this.viewport))) return;
      event.preventDefault();
      this._setKeyPanFast(event.shiftKey);
      this._setPanKey(event.code, true);
      return;
    }
    switch (event.key) {
      case "Delete":
      case "Backspace":
        // Only on the table itself: with a panel's control focused (Inspector, settings,
        // HUD) the key belongs to that control, not to the selection.
        if (this.selection.size && this._keyOnTable(event.target)) {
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
        this._onEscape(event);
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
   * Escape on the table closes one thing, the most transient first: a drag of a handle, a
   * running measurement, the ruler, "fit grid", the character panel, the selection, then the GM
   * info card. Menus, pickers, dialogs and the showcase take their Escape before it reaches here
   * (`defaultPrevented`), and so do the card and the panel for an Escape pressed inside them. A
   * selection of just the open card's pin (it came with opening the card) does not count: Escape
   * then closes the card, as before. The card stays open beside the map otherwise, so deselecting
   * comes first.
   * @param {KeyboardEvent} event
   */
  _onEscape(event) {
    if (event.defaultPrevented) return;
    const openId = this.gmInfos.openId;
    const onlyOpenPin = this.selection.size === 1 && openId !== null && this.selection.has(openId);
    if (this.transformer.isActive) this.transformer.cancel();
    else if (this.rulerTool.isMeasuring) this.rulerTool.cancel();
    else if (this.rulerTool.active) this.setRulerMode(false);
    else if (this.mapPanel.fitting) this.mapPanel.cancelFit();
    else if (this.characterPanel?.isOpen) this.characterPanel.close();
    else if (this.selection.size && !onlyOpenPin) this.selection.clear();
    else if (this.gmInfos.closeByEscape()) {
      // Closed the card (its pin stays selected).
    } else if (this.selection.size) this.selection.clear();
    else return;
    event.preventDefault();
  }

  /** Whether a modal layer is open: the marker picker, a private portrait, a dialog. */
  _modalOpen() {
    return [this.markerPicker?.pending, this.showcase?.isModal, this.settings?.isOpen, this.accessDialog?.isOpen,
      this.adventurePicker?.isOpen, this.worldPicker?.isOpen, this.diceBag?.isOpen, this.dieValuePrompt?.isOpen,
      this.uploadDialog?.isOpen, this.keepAsPrompt?.isOpen].some((open) => open === true || open instanceof Promise);
  }

  /**
   * Whether a key went to the table: nothing focused, or the viewport and what lies on it. The
   * overlay's controls (path and measure bars, the token toggle, portrait button and step
   * arrows) keep their keys, like the panels' controls, and Delete with the focus on the GM info
   * card (read beside the map) deletes nothing.
   * @param {EventTarget | null} target
   */
  _keyOnTable(target) {
    if (typeof Node === "undefined" || !(target instanceof Node)) return true;
    if (target === document.body || target === this.root) return true;
    return this.viewport.contains(target) && !this.overlay.contains(target) && !this.gmInfos.card.element.contains(target);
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
    if (!this.access.mayEdit(object)) return false;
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
   * Draw the markers again that keep no colour of their own: they show their creator's, which
   * may have changed (`looks`). Only `--marker-color` changes, the art stays.
   */
  _refreshMarkers() {
    for (const object of this.store.all()) {
      if (object.kind === "marker" && object.data.data?.color == null) object.renderContent();
    }
  }

  /**
   * Show the user's new frame on their tokens before the server's `looks` confirms it: the GM's
   * goes on the GM's tokens, a player's on their characters'. The GM's tokens wear one frame for
   * everyone, their owner's (`looks.gm_id`: the campaign's creator, on a master plot's table the
   * plot's): another game master there chooses a frame without changing these tokens.
   * @param {import("./objects/tokenFrames.js").TokenFrame} frame
   */
  _showOwnFrame(frame) {
    const looks = { gm: tokenLooks.gm, gm_id: tokenLooks.gmId, characters: Object.fromEntries(tokenLooks.characters) };
    if (this.access.isGm) {
      if (tokenLooks.gmId !== null && tokenLooks.gmId !== this.store.me.user_id) return;
      looks.gm = frame;
    } else for (const character of this.myCharacters) looks.characters[character.id] = frame;
    tokenLooks.set(looks);
  }

  /** @param {number} factor */
  _zoomStep(factor) {
    const rect = this.camera.rect;
    this.camera.zoomAt(factor, rect.width / 2, rect.height / 2);
  }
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

/**
 * Axis aligned world bounds of an object, including its rotation.
 * @param {TableObject} object
 */
function worldBounds(object) {
  return rotatedBounds(object.data);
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
 * The kind whose remembered look an object's change feeds: a text label's look is kept apart
 * from the papers', so "Note" never makes a label and "Text" never a paper.
 * @param {{kind: string, data: {data: Record<string, any>}}} object
 */
function lookKind(object) {
  return object.kind === "note" && isLabel(object.data.data) ? "label" : object.kind;
}

/**
 * The CSS font of a label's text when the browser has not loaded it yet, else "".
 * @param {NoteObject} object
 */
function labelFont(object) {
  /** @type {HTMLElement | null} */
  const text = object.content.querySelector(".table-note__text");
  if (!text?.isConnected || !document.fonts) return "";
  const font = getComputedStyle(text).font;
  try {
    return font && !document.fonts.check(font) ? font : "";
  } catch {
    // Not a font the browser can check: measure as it is.
    return "";
  }
}

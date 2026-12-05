# Virtual table (`apps.table`)

A 2D virtual tabletop for a campaign. Everything on a table is a *table object* (image,
battlemap, token, audio, video, note). The GM decides what players see and what they may move.
The client renders with plain DOM elements and CSS transforms. It is a set of native ES modules
with no framework and no build step.

## Architecture

- **Server authoritative.** `consumers.TableConsumer` validates and permission-checks every
  websocket message, persists it, then broadcasts the result. Clients show changes locally right
  away and revert an object when the server answers with `error`.
- **Two groups per table.** A GM socket joins `table-<id>-gm`, a player or viewer socket joins
  `table-<id>-players` (`Table.gm_group` / `players_group`).
- **Hidden objects never reach players.** The filtering happens on the server, not in CSS:
  `state` leaves hidden objects out for players, and `protocol.broadcast_*` sends
  upserts/previews/deletes of hidden objects to the GM group only. When an object becomes
  hidden, players get `object.deleted`. When it becomes visible again, they get
  `object.upserted`. Objects in unexplored fog of war (`fogged`, see "Fog of war") count as
  hidden for players, and so is GM info whatever its `hidden` says (see "GM info"):
  `TableObject.hidden_from_players` and `TableObject.objects.visible_to_players()` are the
  one rule for all of them.
- **Files go over HTTP, everything else over the websocket.** The upload view and the consumer
  share `protocol.py`, so both validate and broadcast the same way.
- **One place for the GM's changes.** `operations.py` creates, updates and deletes objects,
  creates file objects and tables and changes the table settings, with the same validation and
  broadcasts as the socket. The consumer, the upload and table views and the MCP call it; it
  checks no role, so callers check the GM first (`operations.require_gm`).
- **One module knows other apps in depth.** `sources.py` lists campaign PCs, NPCs and foes as
  token sources. Outside the app, only settings (`INSTALLED_APPS`, `TABLE_MAX_UPLOAD_MB`),
  `phasesix/urls.py` (`/table/`), `phasesix/asgi.py` (websocket routes) and the "Open campaign
  table" action on the campaign and character pages refer to it. Those pages only load the
  `table_tags` library (`campaign_table_action`, `character_table_action`). The action links to
  the campaign's most recently modified table. Without a table it posts to `table:open`, which
  creates the first one.
- **Token health follows its source.** `signals.py` (connected in `TableConfig.ready`) keeps
  `data.health` of tokens in step with the linked Character or pet, so the characters app
  knows nothing about the table. A foe token keeps its own health. See "Token health" below.
- **Origin check.** The websocket route is wrapped in `AllowedHostsOriginValidator`. The socket
  authenticates by session cookie, so without the check a foreign site could open it in a
  logged-in user's name.

## Data model

`Table(PhaseSixModel)`: `campaign` FK or `plot` FK (cascade, exactly one is set), `name`, `background_color` (default
`#1b1d22`), `cloth_image`, `settings` (JSON, `grid_defaults` and the cloth's `pattern`) and `start_view`
(JSON `{x, y, scale}` or null, see "Start view"). Ordered by name.

A table with `plot` set belongs to a master plot (`Table.is_master`: the plot is a template,
see "Master tables"). `Table.scope` is the campaign, or that plot: the token sources, props,
adventure and world pickers draw from it.

`TableObject(PhaseSixModel)`, ordered by `(z, created_at)`:

| field | notes |
|---|---|
| `id` | UUID, assigned by the server; clients never choose ids |
| `table` | FK, cascade |
| `kind` | `image`, `map`, `token`, `audio`, `video`, `note`, `measure`, `prop`, `path`, `marker`, `gminfo`, `die` |
| `name` | up to 120 chars, may be blank |
| `x`, `y`, `width`, `height`, `rotation` | floats, world px; `x`/`y` is the top-left corner, rotation in degrees |
| `z` | int, stacking order inside a layer |
| `layer` | `map` < `objects` < `tokens` (default `objects`) |
| `hidden`, `locked` | bools |
| `file` | upload, stored as `table/<table_id>/<uuid4>.<ext>` |
| `controlled_by` | M2M to users who may move the object |
| `character`, `foe`, `character_foe` | nullable FKs (set null) for tokens: a character, a plot foe (`rules.Foe`), a pet |
| `handout`, `location` | nullable FKs (set null, at most one set, written by the server only) to the plot's handout or location this image is kept as (see "Kept as a handout or location") |
| `data` | JSON dict with kind-specific state, see below |
| `fog_explored` | bytes, a battlemap's explored fog of war, written by the server only (see "Fog of war") |
| `fogged` | bool, the object lies in unexplored fog of war; kept up to date by the server (see "Fog of war") |
| `created_by` | FK user |

`TableObject.as_dict()` is the only shape a client ever sees:

```json
{"id": "uuid", "kind": "image", "name": "", "x": 0, "y": 0, "width": 100, "height": 100,
 "rotation": 0, "z": 0, "layer": "objects", "hidden": false, "fogged": false, "locked": false,
 "url": "/media/... or null", "controlled_by": [3, 7], "character_id": null,
 "foe_id": null, "character_foe_id": null, "owner_character_id": null, "data": {}}
```

A map-layer object (and any object with explored fog) also carries `fog`: its explored fog of
war or null (see "Fog of war").

The GM's shape (`as_dict(for_gm=True)`) of an image kept as a handout or location also carries
`plot_item`: `{"kind": "handout" | "location", "id", "name", "url"}` (`url` is the plot's page:
the campaign page with the register, or the master plot on the curators desk). Without the key
the object is kept as nothing; an upsert replaces the whole object, so a dropped link is an
upsert without it.
Only GMs get it: the GM's `state`, the GM group's `object.upserted` (`broadcast_upserted` sends
the players' group, viewers included, `as_dict()`), and the GM endpoints' answers. Players and
viewers get neither the key nor any hint of it, and the preview page shows the players' shape.

A note and GM info also carry `html`: their `data.text` as Markdown rendered by the server
(`note_markup.note_html`, built on `phasesix.utils.markup_html` like the site's
`phasesix_markup`). It has no images, links open in a new tab, everything else is stripped, and
typed line breaks stay. It lives outside `data` and in no patch field list, so no client can write
it; every upsert renders it afresh (short texts come from a small per-process cache).

`url` comes from `TableObject.get_url()`: the uploaded file, or for tokens the image of the
linked character or foe (`sources.token_image_url`). `state` and the consumer's object lookup
select those relations along with the objects.

Conventions for `data`. The client reads and validates all of these. Each entry says which
keys the server checks as well, among them the grid's `unit`, `amount` and `snap`, `fog`,
`playback`, a note's look, `effect` and `imageFrame`:

- `grid` `{enabled, size, offsetX, offsetY, color, opacity, unit, amount, snap}` turns an image
  into a battlemap. The grid is measured in the object's unrotated frame. `unit` (`m` or `ft`)
  and `amount` (> 0, ≤ 1000, 2 decimals) give the distance of one cell; the server checks those
  two and reads missing ones as `1 m`. `snap` (the map panel's "Snap to grid", a boolean the
  server checks) says whether objects moved or placed onto the map snap to its cells, for
  everyone at the table; anything but `false` reads as on, so maps without it snap. A grid
  switched on for the first time takes size, colour, opacity, unit and amount from the table's
  `grid_defaults` and snaps. Tokens follow the grid, see "Tokens on battlemaps" below. A patch
  can't drop the key (`data` is merged), so the GM's `battlemap.remove`
  (`operations.remove_battlemap`) turns a battlemap back into a plain image: it moves to the
  objects layer, below everything there (so it stays under what lay on it), and loses `grid`,
  `fog` and its explored fog. Its kind and other keys stay, and the tokens on it stay where they
  are. Players can't do it, not even with `edit_all`. The objects layer lies above the whole map
  layer, so an image that lay under another battlemap covers it now; the GM sets its layer back
  to "Map" in the inspector, where it is no battlemap without a grid (`protocol.battlemap_at`
  passes over it).
- `fog` `{enabled, range, style}`: a battlemap's fog of war, checked by the server
  (`protocol.clean_fog`); see "Fog of war".
- `playback` `{playing, loop, volume, position, updated_at}` holds the shared audio/video state.
  `updated_at` is a ms epoch, and while playing the current position is `position + elapsed`.
  The server validates these keys and always overwrites `updated_at` with its own clock.
  Uploaded media start with a stopped default playback.
- `border` `{color, width}`, `shape` `round|square` and `health` `{value, max}` describe
  tokens. The server drops a border's retired `style` and `glow` (`protocol.clean_border`);
  token frames (`frame`) replaced them.
- `text` (Markdown, shown as the `html` above) and an optional `color` (a paper's colour,
  `#rrggbb` or null) belong to notes, with their look: `style` (paper), `font`, `size` (`s`, `m`,
  `l`, `xl`, and the headings `2xl`, `3xl`, `4xl`: 14 to 112 world px, `protocol.NOTE_SIZE_PX`)
  and `align` (`left`, `center`, `right`, `justify`), and a text label's `ink`, all optional ids
  that the server checks (`protocol.note_data`, lists in `noteStyles.js`). `color` is checked
  when it is written; notes stored before keep what they have, and the client draws only a valid
  colour. Notes too small for a line of their text shrink their padding and frame in CSS
  (container query units on the note's element); notes with room for a line look exactly as
  before.
- **Text labels** are notes of the style `label`: no paper, the text alone, to name what lies
  on a map or picture. The text keeps its world size (it scales with the map) and is drawn in
  its `ink` (`light`, the default, `parchment`, `red`, `blue`, `green`, `black`) with an outline
  in the opposite tone behind the letters (`-webkit-text-stroke` with `paint-order`, 0.14em,
  at least 0.8 screen px through `--cam-scale` but at most 0.2em, so small letters stay open). It
  reads on bright, dark and busy maps. It has no blurred halo: with one, 40 labels on a
  battlemap cost frames of up to 100 ms at zoom steps and at the start of a pan; with the
  outline alone, panning and zooming measured as without labels (but for the first pan after
  loading).
  - Without its own font, size or alignment a label shows the style's: Old print, `xl`,
    centred (`NOTE_STYLES.label`, `protocol.LABEL_DEFAULTS`). So "Text" sends only the style,
    the text and what of the remembered label look the user may set, and a player with just
    the create, style and text switches makes a proper label. The heading sizes `2xl` to `4xl`
    are offered in the inspector for labels only (the server takes them for any note).
  - Only the text takes clicks: the rest of the box lets them through to the map. The width is
    the user's (where the text wraps); the height follows the text. Whenever a label's text,
    rendered text, style, size, font or width changes, here, in another tab or through the
    MCP, every client that may move it fits the height on the next frame, around the box's
    centre (`Table._watchLabel`, `NoteObject.labelFit`). Height and position are not watched,
    so that write ends there; tabs that measure alike write the same height, and a difference
    under 2 px is left be. Labels of a fresh `state` are not refitted, so opening a table writes
    nothing. A resize of a label changes only its width.
  - "Text" in the Add menu (and "Add text here" in the GM's table menu) creates one at the view
    centre and starts writing in it, for whoever may create notes and set their style and text.
    A new label left without text is removed; clearing the text of a label that had one keeps
    the old text (the table has no undo; deleting is the Delete key's job). An empty label
    shows a placeholder to whoever may write in it, and nothing to others. One whose author
    leaves while writing it stays as such a placeholder.
  - A label is everything else a note is: the same permissions (its ink is the `color` switch),
    fog, hiding, copies, the MCP. A client from before labels draws one as a sticky note (it
    reads an unknown style and size as the defaults).
- **Remembered looks.** The look a user last gave a note (style, font, size, alignment,
  colour), a text label (font, size, alignment, ink, kept apart from the papers' look, so "Note"
  never makes a label and "Text" never a paper) or a path (style, colour, width, spacing, opacity, markers, label side, motion and its
  speed) in the inspector, context menu or path bar is kept in their browser per table
  (`rememberedLooks.js`, localStorage `table.looks.<id>`) and given to the next note or path
  they create. Text, labels, nodes and geometry are never carried over, and stale values are
  dropped when read.
- `effect` `{kind, intensity}` plays an animated effect over one image or battlemap
  (`ImageEffects.js`), clipped to it and turning with it. `kind` is one of the table effects
  (`EFFECT_KINDS`) and `intensity` 0.1–1; the server checks both (`protocol.clean_object_effect`),
  fills in missing ones (`none`, 0.6) and accepts `null`. The GM sets it in the inspector. Each image
  gets its own canvas, sized to its size on screen (capped); one animation loop serves all, and an
  image off-screen keeps its last frame, while a hidden image (GM only), reduced motion and the
  Performance tab's switch show a still frame. Copies and cloned tables keep it.
- `imageFrame` puts a frame over or around one image or battlemap (`objects/imageFrames.js`,
  frames 6–15 in `imageFramesSet2.js`): a frame name or `null` for none. The server accepts only
  `protocol.IMAGE_FRAMES` (`clean_image_frame`); the GM sets it in the inspector's "Frame" picker.
  The frame is a layer above the image, its effect and its grid, never takes pointer input and
  never changes the object's bounds; its thickness follows the image's shorter side
  (`frameThickness`). Its CSS animations pause with reduced motion, "reduce effects" or their switch
  in the Performance tab. Copies and cloned tables keep it.

## Websocket protocol

URL: `ws(s)://<host>/ws/table/<table_id>/?v=<protocol version>`, authenticated by session.
Unknown tables, anonymous users, strangers and foreign origins are closed without being accepted.

### Protocol version

The consumer and the table's JavaScript each carry a protocol version, a plain number that
started at 1: `PROTOCOL_VERSION` in `protocol.py` and in `static/table/js/protocolVersion.js`
(what the loaded JavaScript speaks, not a value rendered into the page).
`protocol_version_client.mjs`, run by `test_js_clients`, fails when the two differ.

**When to raise it:** in every change after which old table JavaScript and the new consumer, or
new JavaScript and the old consumer, no longer work together. Examples: a message, a field or a
close code that one side now requires or reads differently, or a changed meaning of stored
object data that old code would draw or save wrongly. Raise both constants in the same commit.
Changes that both sides tolerate (a new optional field, a new message type that old clients
ignore, styles, texts) need no new version (placed dice needed none: an old client shows a die as
an unknown object and never sends `die.set` or `die.roll`, see "Dice on the table"; text labels
needed none either: an old client draws a note of the style `label` as a sticky note and the
heading sizes as the medium size); an open tab then simply keeps its old JavaScript
until it is reloaded.

**What happens:**

- The client names its version in the socket URL (`SyncClient._socketUrl`). The server answers
  every accepted connection with `{"type": "protocol", "version": n}` before anything else.
- A client of another version, older or newer (a rollback), gets only that message and is
  closed with code 4426 (`CLOSE_PROTOCOL`): no `state`, no groups, no presence entry, none of
  its messages are handled. An unreadable `v` counts as another version. Access is checked
  first: a user without access is closed with 4403 as before.
- Only two things tell the client that the version changed: a `protocol` message whose
  `version` is a whole number other than its own, or the close code 4426. Nothing else does. A
  server that is down or restarting, an error page from the proxy, a failed handshake, any
  other close code and a `protocol` message without a whole number all end in the ordinary
  reconnect loop, however long the deploy takes.
- On a version change `SyncClient` stops for good (status `outdated`, no reconnect) and emits
  `protocol` `{matches: false, lost}`. The table becomes read-only at once
  (`Access.setOutdated`, like a locked table), so nothing is made that the server would never
  take. Changes that were waiting for the connection are dropped; `lost` says whether there
  were any, and the notice then adds "Changes made while the connection was down were not
  saved."
- `ProtocolReload` (wired in `main.js`) shows "The table was updated. This page reloads now."
  and reloads the page, which brings the new import map and with it the new modules
  (`importmap.py`: every module URL carries its content hash). While the user types in a text
  field or holds a pointer down (a drag), the reload waits until that ends, five seconds at
  most; what was typed and not saved is lost.
- Before every reload, the automatic ones and the button's, the page asks whether its own URL
  answers (`fetch` with `cache: "no-store"`, ten seconds at most). Only a 2xx answer lets it
  reload. While the web processes restart (502, 503, 404, no connection) the tab keeps the
  table as it is, says "the page cannot be loaded right now" and asks again after the growing
  pauses, so it never ends on an error page.
- No reload loop: every reload that really happens is noted in the tab's `sessionStorage`
  (`table.protocolReload`). A page that still has the wrong version after a reload (a deploy
  still running, a web process that still renders the old import map) keeps a notice with a
  "Reload now" button and reloads on its own only after growing pauses: 15 s, 1 min, 5 min,
  then every 15 min, each a quarter shorter or longer by chance (`RETRY_SPREAD`), so the tabs
  of a table don't all fetch the page at the same instant; failed checks of the page lengthen
  the pauses the same way. A connection
  with the matching version clears the note. Without `sessionStorage` the page never reloads
  on its own; the notice and the button stay.
- A client that names no version was loaded before versions existed. It is served as before
  (it ignores the `protocol` message), because its JavaScript has no reload code: closing it
  would only leave it reconnecting. Once version 2 ships this tolerance can go (the check in
  `TableConsumer.connect`); such a tab then shows "Connection lost – reconnecting…" until its
  user reloads it.

For a deploy this means: the static files must be collected before the new consumer serves
clients (as `entrypoints/migrate.sh` does), and the static host should send
`Cache-Control: no-cache` for `/static/table/` (see the repository README). The preview and the
sandbox open no socket and need none of this.

### Client → server

| type | who | payload |
|---|---|---|
| `object.update` | GM, player (restricted) | `id`, `patch`; persisted; `data` is merged shallowly (top-level keys replace); optional `fling` `{ms, roll?}` makes it a toss of a die or 3D object (see "Tossing") |
| `object.preview` | same rule as update | `id`, `patch` with transform fields only; not persisted, not sent back to the sender |
| `object.create` | GM, player (the kinds they may create; every kind but `gminfo` with `edit_all`) | `kind` (`note`, `token`, `map`, `measure`, `prop`, `path`, `marker`, `gminfo`, `die`) plus any GM field, `character_id`, `character_foe_id`, `foe_id` (plot foe, tokens only); players: transform fields, `name`, `data`, no sources (see "Player permissions"); optional `request` (≤ 64 chars): the sender alone also gets `object.created` `{request, id}` after the upsert |
| `object.delete` | GM, player (measures they control, notes and paths they control while they may create them; every unlocked visible object with `edit_all`) | `id` |
| `object.duplicate` | GM, player (what they may delete, but nothing with an uploaded file) | `ids` (≤ 50), `x`, `y` (centre of the copies), optional `request`; copies get their own file, the sender alone gets `object.duplicated` `{request, ids}` after the upserts |
| `object.convert` | GM | `ids` (≤ 50), `to` (`gminfo`: every id a note; `note`: every id GM info), optional `request`; converts in place, keeping the ids (see "GM info"); each object comes back as `object.upserted` with its new kind, players who saw a note get `object.deleted`; the sender alone gets `object.converted` `{request, ids}` after the upserts |
| `die.set` | GM, player (unlocked dice they control, see "Dice on the table") | `id`, `value` (1 to the die's sides) |
| `die.roll` | same as `die.set` | `id`; the server draws the value |
| `ping` | GM, player | `x`, `y` (world); see "Pings and bringing players here" |
| `presence.ping` | everyone, viewers too | `t` (number, echoed in `presence.pong`), `rtt` (ms or null); see "Presence" |
| `ruler` | GM, player | `from`, `to` (world points) or `clear: true`; see "Measuring" |
| `view.pull` | GM | `rect` `{x, y, width, height}` (world, width/height > 0), optional `x`, `y`: centre the rect there |
| `showcase.show` | GM | `character_id`, `character_foe_id` or `foe_id` of this campaign (see "Image showcase") |
| `showcase.hide` | GM | – |
| `table.update` | GM | `patch` with any of `name`, `background_color`, `pattern`, `grid_defaults`, `start_view` (see "Table settings") |
| `fog.reset` | GM | `id` of a map-layer object: its fog is explored afresh (see "Fog of war") |
| `battlemap.remove` | GM | `id` of a battlemap (an `image` or `map`): it becomes a plain image again (see `grid` under the `data` conventions) |
| `combat.add`, `combat.remove` | GM, player (tokens they control) | `token_ids` |
| `combat.roll` | same; GM only for `who` | `token_ids`, or `who: "npcs"` |
| `combat.set_initiative` | same as roll | `token_id`, `value` (-99..999) |
| `combat.next` | GM, the player controlling the active token | – |
| `combat.begin`, `combat.prev`, `combat.end` | GM | – |
| `combat.activate` | GM | `token_id` |

Fields a patch may contain:
- transform fields: `x y width height rotation`;
- update fields: the transform fields plus `z name data`;
- GM-only fields: `hidden locked layer controlled_by`.

Players may send transform fields only.

Validation is all or nothing (`protocol.clean_patch`). If one field is unknown, forbidden or
invalid, the whole message is rejected:
- numbers must be finite with |v| ≤ 1e6, and `width`/`height` must be > 0;
- `z` must be an int with |z| ≤ 1e9;
- `name` is cut to 120 chars;
- `data` must be an object of at most 64 KB once merged;
- `layer` must be one of the three layers;
- `controlled_by` may only list campaign members (the GM and PC owners);
- `character_id`/`character_foe_id` must be ints that belong to the campaign; `foe_id` (tokens
  only) must be a foe of one of the campaign plot's elements;
- `data` may be nested at most 16 levels deep.

A client-chosen `id` on create is rejected.

`object.create` defaults: note 240×180 on `objects`, token 100×100 on `tokens`, map 1024×1024 on
`map`, GM info 32×32 centred on `x`/`y` (see "GM info"), a die 64×64 centred on `x`/`y` (see "Dice on the
table"), `z` = max + 1. A token with `character_id`, `character_foe_id` or `foe_id` is filled from
`sources.resolve_source` + `token_defaults`:
- name, image, `controlled_by` (the PC's owner) and the default border/shape/health;
- size: the grid cell of the battlemap under the drop point (see below), else 100;
- position: centred on `x`/`y`. The server never snaps it: the token and foe pickers send a
  point already snapped (see "Snapping" below), while MCP writes and other server placement
  keep the position they are given.

Fields in the message override these defaults, and `data` is merged over the default data.

A token with `foe_id` (a plot foe, `rules.Foe`) links the foe and starts at its full health
(`{value: foe.health, max: foe.health}`). Every placed plot foe is a token of its own with its
own `data.health`; no `CampaignFoe` is involved. Migrations 0012-0014 moved the foe and health of
the old `campaign_foe` tokens onto the tokens (backwards, every foe token gets a CampaignFoe of
its own again).

### Tokens on battlemaps

Server (`protocol.py`) and client (`grid.js`, `Table.js`) share one rule:

- **Battlemap under a point.** Among the objects on layer `map` (any kind), take the topmost
  one (highest `z`; on the server, ties go to the newest) whose grid is enabled and whose
  rotated bounds contain the point. A grid is enabled when `data.grid` is an object,
  `enabled` isn't `false`, and `size` is a number in (0, 1e6]. Sizes below 8 px count as 8.
  The token itself never counts (`protocol.battlemap_at`, `grid_cell_at`).
- **Cells.** A token covers `n = max(1, Math.round(width / s))` cells of a grid of size `s`
  (the server uses `floor(v + 0.5)` to match `Math.round`), or 1 cell when it comes from no
  grid.
- **Scaling** to a grid of size `s'`: the width becomes `n * s'` and the height follows by the
  same factor. When a token is dropped onto a map, its centre stays where it was; after a grid
  change it keeps its cell (see below). Values are rounded to 2 decimals
  (`protocol.scaled_token_box`).
- **Battlemap changes (server).** When an update leaves a map-layer object with an enabled
  grid and changes its box (move, resize, rotation) or its grid size (including switching
  the grid on), `update_object` carries the tokens on it in the same transaction
  (`protocol.battlemap_changed`, `protocol.carry_tokens_on`):
  - affected are the `token` objects (and, on box changes, the `measure`, `prop` and `path`
    objects, see "Measuring" and "Paths") whose battlemap is this map, judged with the map's box
    before the update and with the map counted as gridded. Notes, images and tokens on other
    maps stay put;
  - each token keeps **its place in the grid**, measured in the map's local frame
    (unrotated, origin top left): `cellpos = (centre - offset) / size` with the old box and
    grid, then `centre' = offset' + cellpos * size'` with the new ones
    (`protocol.carried_token_box`, client `grid.js` `carriedTokenBox`, mirrored by
    `OfflineSync`). So a move translates the tokens, a resize carries them proportionally,
    and a rotation turns their centres around the map and adds the map's rotation delta to
    their own (normalised to 0..360). When the old grid was off, the centre keeps its
    relative place on the map instead (scaled with the map's width and height);
  - only when the grid size changed does a token change size: it keeps its cell count `n`
    (from the old size, 1 if the old grid was off), and a token whose cell no longer lies
    on the map (a bigger grid has fewer cells) is moved, in the map's frame, just inside its
    edge when it fits. A pure move, resize or rotation never resizes a token;
  - locked tokens ride along with box changes, keeping their size, but a grid-only change
    leaves them alone;
  - whoever may move the map moves its tokens, even ones they couldn't move on their own,
    locked ones and other players' tokens included. So **controlling a battlemap lets a
    player move every visible token on it**. Hidden tokens move only with the GM's updates:
    a player never shifts what they can't see;
  - positions are clamped to ±1e6 and values rounded to 2 decimals. The rows are locked in
    `pk` order, so concurrent carries can't deadlock. Every changed token is broadcast, and
    players hear nothing about hidden ones.

  Offset, colour and opacity alone, or switching the grid off, change no token. A map
  without an enabled grid carries nothing. Resizing a map scales its grid with it (client
  `scaleGrid`, by the square root of the area factor). Clients carry the tokens along with
  a battlemap's drag previews; the server only acts on the final update.
- **Dropping a token (client).** A token dragged onto another battlemap takes that map's
  cells, keeping its cell count `n` from the map it started on (`scaledTokenBox`: size only,
  around the drop point; snapping then aligns it).
- **Snapping (client).** A dragged object that is neither on the map layer nor a battlemap snaps
  to the grid of the battlemap under its centre (`Table._snap`, `grid.js` `snapPosition`):
  objects about one cell or larger align their edges with grid lines, smaller ones are centred
  in a cell. The touch step arrows snap the same way. The map alone decides, for everyone:
  snapping happens where its `grid.snap` is on (a map with `snap: false` lets nothing snap on
  it, even where it lies over another map). Only the GM can drag freely, with Alt held;
  players always snap. A new token from the token picker or the world picker's foes lands in
  the cell under the drop point (`grid.js` `snapDrop`): the server makes it one cell of that
  map, so the client sends that cell's centre, or the drop point itself where the cell's
  centre lies off the map. The server never snaps: it stores the positions the clients send.

### Server → client

- `protocol` `{version}` first on every connection, see "Protocol version".
- `state` on every connect:
  `{"type": "state", "me": {"user_id", "is_gm"}, "table": {"id", "name", "background_color"}, "objects": [...]}`.
  Players get the list without hidden objects. It also carries `server_time` (ms) so clients
  can correct their clock for playback.
- `object.upserted` `{object}` after a create, update, upload or convert. After
  `object.convert` the same id arrives with another `kind`: clients replace the object. A change
  a user made (`object.update`, `tokens.gather`, the tokens a moved battlemap carries) also names
  that user as `by` (see "Movement trails"). After `die.set` and `die.roll` it also carries
  `die` `{action: "set" | "roll", value}` (see "Dice on the table"). After a toss it carries
  `fling` `{ms}`, and for a rolling toss also `die` `{action: "roll", value}` (see "Tossing").
- `object.preview` `{id, patch, by}`.
- `object.deleted` `{id}`.
- `ping` `{x, y, by, name, gm}` to everyone at the table except the pinging socket; `name` is
  the pinger's username, `gm` whether they are the GM.
- `ruler` `{by, name, gm, from, to}` or `{by, name, gm, clear: true}` likewise to everyone but the
  measuring socket.
- `view.pull` `{rect, by}` to the players group only.
- `table.updated` `{table}` to everyone (the sender too) after `table.update` or a cloth change.
- `showcase` `{showcase}` to everyone when the GM shows or hides an image; `state` carries the
  current one as `showcase` (or null).
- `combat` `{combat}` to both groups (filtered per group) after every combat change; `state`
  carries the current one as `combat` (or null). See "Combat tracker".
- `state` also carries `props`, the prop definitions by identifier (see "3D props").
- `error` `{message, id?, code?}` for a rejected message. `code` is `combat.manual` when
  initiative has to be entered by hand, `die.throttled` for a die set or rolled too often and
  `fling.throttled` for too many tosses. `id` is echoed when the message had a string
  id of at most 64 chars. The client then reverts that object to the last state the server
  confirmed.

Robustness and language:
- any malformed message gets an `error` and the socket stays open: deep JSON, unhashable or
  non-string `type`, huge ints, non-int source ids, `data` nested deeper than 16 levels;
- unexpected exceptions are logged and answered with "invalid message", and the database
  change is rolled back;
- error texts are gettext strings in the viewer's language, taken from the `django_language`
  cookie, then `Accept-Language`, then `LANGUAGE_CODE`.

### Pings and bringing players here

- **Ping.** Everyone but viewers may ping a world position, as in Foundry: hold the left button
  still for 500 ms, on the empty table, objects or handles (a finger double-taps instead, see
  "Touch input"). A ring
  under the cursor fills meanwhile (it appears after 150 ms, so ordinary clicks never show it).
  The pinger sees a ripple at once, labelled "You"; everyone else gets `ping` and shows the
  ripple with the pinger's display name: the name from the config's `players` list
  ("mara (Sir Aldric)"), or "<username> (GM)" when the message has `gm: true`. The colour comes from the user id
  (`Ping.pingColor`, golden-angle hues), so it is the same on every screen. While the spot is
  out of view, an arrow at the viewport edge points to it. Both last 2.6 s and follow the camera.
- **Ping styles** (`preferences.PING_STYLES`, `Ping.js` `PING_STYLES`; the lists must match):
  each user picks one in Settings → Appearance and everyone sees the pinger's. There are 18:
  ripple, beacon, starburst, crosshair, heart, rune circle, splash, lightning, arrow drop, flame,
  compass rose (spins in and settles north), portal (opens, swirls, draws motes in, closes), bell
  (swings, sound waves to both sides), opening eye (opens, looks left and right, blinks once) and
  falling feather (drifts down, tips over, raises a puff), dropped anchor (drops on its chain,
  splashes, rocks and settles), cannon shot (an iron ball arcs in, strikes with a flash and a spray,
  rolls on) and spyglass glint (slides in, its lens glints twice). They are DOM and inline SVG parts
  around the spot in the pinger's colour, with a dark drop shadow so they read on light maps;
  animations use transform and opacity only, nothing flashes more than twice a second, and with
  reduced motion (or the pings' Performance switch) every style shows the same still ring and dot.
  The picker shows each one paused at a telling moment and plays it when chosen. Every motion must
  run on the compositor: one that doesn't repaints and re-layerizes the whole table every frame
  while the ping shows (~30 ms a frame on a busy table). So no element runs two transform animations
  (the flame's flare-up and the portal's opening sit on a `table-ping__box` around the SVG, the
  flicker and the whirl on the SVG), no SVG child animates (the eye's iris is an SVG of its own over
  the lid), no animated element sits inside a parent with a filter (the lid and the iris cast their
  glow each), and turns use `transform: rotate()` (a `rotate` property animation repainted).
- **Throttle and validation.** The server accepts 3 pings per 2 s and socket and drops the rest
  silently; the client counts the same way and shows nothing beyond that. `x`/`y` are checked
  like object coordinates (finite numbers, |v| ≤ 1e6). A ping carries only a position and who
  sent it, so it reveals nothing about hidden objects.
- **Bring players' view here.** "Bring players' view here" in the GM's right-click menu on the
  empty table and on objects sends the world rectangle the GM sees (`Camera.viewRect`, during
  a `Table.glideTo` the rectangle the glide ends on) with a point as `x`/`y`: the clicked one
  on the empty table, the centre of the objects' bounds on objects. The server centres the
  rectangle there (`protocol.centre_rect`, clamped to the coordinate range) and keeps its
  size. Players are refused with "only the game
  master may do this", and a GM socket's pulls closer than 0.5 s are dropped. Every player
  camera `flyTo`s the rectangle: fitted and centred without a margin (the other axis shows
  more), eased over 700 ms with the zoom interpolated in log space, as compositor transforms
  only. Reduced motion jumps. A pan, wheel zoom or fit by the player stops the flight. It is
  one-shot: there is no follow mode, and pulls are not queued while offline. The toast "The
  players now see your view" shows only when the pull went out (not offline, not in the
  sandbox, where `OfflineSync.pullView` sends nothing).
- **Shift+ping (GM, mouse).** With Shift held when the long press fires (pressed before or
  during the hold, `TouchTaps.setShift`), the GM's ping also sends the same `view.pull`,
  centred on the pinged point (`Table.ping(at, {pull})`): players and viewers see the ping and
  their cameras fly there; the GM's own view stays. A player's Shift+ping is a plain ping. On a
  master table `Table.pullPlayers` sends nothing (the server would refuse it), so only the ping
  goes out. A finger has no Shift: touch pings never pull.
- **Gestures.** The press starts its normal gesture (select, drag, marquee) as always. Moving 3 px, the drag threshold, cancels the long press, so the gesture
  takes over and a press either drags or pings, never both. When the ping fires, the press's
  gesture is dropped (`Transformer.abandon`, the marquee ends) and the selection is restored
  to what it was before the press: moving on or releasing then drags, selects and deselects
  nothing, and a double click whose second press became a ping opens no character sheet.
  Middle-button and Space pans never ping. A second finger cancels the long press. Alt keeps
  its meaning from the press on: the GM drags without snapping.
- **Chrome that opens under the pointer** (`Table._guardChrome`, `pressGuard.js`). Selecting a
  token shows the Inspector at once, so for a token near the right edge it opens right under the
  pointer, between the press and its release. The release of a press that started on the table
  is still the table's wherever it lands (the long press ends, a drag finishes:
  `Transformer.release`); before, it landed on the Inspector, the held press fired as a ping and
  restored the old selection. The second press of a double click (or double-tap) that started on
  the table lands on the Inspector too. A press outside the table within 6 px (a finger: 30 px)
  of the last press on the table and within 500 ms (300 ms) is taken as that double click: it is
  replayed as a `dblclick` on what the first press hit, while that is still on the table, so a
  token opens its panel, a path edits and a note or GM info pin starts editing as on the open
  table (a finger's double-tap goes through `_doubleClickOn`; neither ever pings). A mouse press
  the browser counts as a double click (`detail` >= 2, which follows the system's double-click
  time) counts within 1 s, for a slow double-click setting (longer than any common system
  double-click time; a deliberate double click on an Inspector field at that spot a moment later
  is the field's). The guard then re-arms at that press
  (from its release, when it was held), so a third click is swallowed as well without a second
  double click. Such a press, its release, its click and the browser's double click after it
  reach nothing else (`PressGuard.swallows`, however long the press is held), so no checkbox,
  permission or button of the Inspector changes by accident. The first press hit the table, so
  nothing that was on screen then can be under the further ones. A click from the keyboard
  (`detail` 0, Enter on a button) is never swallowed, and a key press ends the wait for a release
  that made no click. A click on the Inspector
  elsewhere, after the double-click time, or after the pointer moved away over the table, is an
  ordinary click; a press that became a drag, a ping or a pinch has no double click
  (`PressGuard.forget`). The Inspector does not move away from the selection: panning the token
  from under it between the two clicks would break the double click. The open GM info card counts
  as chrome for the second press too, though it lies on the table (its overlay): on a phone its
  sheet opens under the finger that tapped the pin (its release passes through the table as
  before).

### Touch input

Touch is told apart by `pointerType === "touch"`; mouse and pen work as described above.

- **One finger** on an object the user may move (`Access.mayEdit`) selects it and drags it once it
  travels 10 px, through the normal `Transformer.startMove` path. On the empty table, or on an
  object the user may not move, it pans (no marquee); released within 10 px it taps like a
  click: it selects the object under it (locked ones for the GM only) or clears the selection.
  Tokens smaller than 44 px on screen are hit within 44 px around their centre (`touchTarget`).
- **Two fingers** pinch-zoom around their midpoint and pan with it (`TouchGestures`,
  `Camera.pinch`). The second finger ends what the first one started: a drag is committed where
  it is (`Transformer.finish`), a pan, marquee, long press or measurement stops, and the step
  arrows are suspended until the last finger lifts. A finger left on the table keeps panning.
- **Double-tap** (two taps, each within 10 px, at most 300 ms and 30 px apart; `_onTouchTapEnd`)
  does what a double click does where that does something: finish the path being drawn, edit
  a path or its nodes, open the character, pet or foe (`canOpenCharacter`). Anywhere else, on
  the empty table or a token the user cannot open, it pings there, like the mouse's held press,
  and buzzes briefly where `navigator.vibrate` exists and the user has tapped or typed on the
  page before (`TouchTaps.vibrate`: Chrome refuses a buzz before that and logs an error). Each
  tap still selects or deselects at
  once; the browser's `dblclick` after two taps is ignored, so nothing runs twice.
- **Long press** (500 ms within 10 px) opens the context menu a right click would open there
  (`_menuAt`): the GM's full menu, a player's entries for the tokens they control. Where there is
  none, the press does nothing and shows no ring. A pan or drag past 10 px or a second finger
  cancels it; when it fires, it stops a one-finger pan, drops a pending drag and buzzes. The menu
  opens at the finger, stays inside the table (scrolling when it is taller), and has 44 px items
  on coarse pointers; the lift of the finger that opened it chooses nothing
  (`ContextMenu.open`'s `pointerId`). Android's long-press context menu, the iOS callout and image
  drag, and Safari's gesture zoom are suppressed on the table.
- **Viewers** pan and pinch only: taps, double-taps and long presses do nothing.
- **No page zoom.** The page takes no pinch or double-tap zoom anywhere (`touch-action: pan-x
  pan-y` on the body, Safari's `gesture*` events cancelled on the table root), so a pinch over a
  panel or the HUD does nothing while panels still scroll.

## HTTP endpoints

| URL | name | who | what |
|---|---|---|---|
| `GET /table/campaign/<slug>/` | `table:list` | GM, players | table cards; the GM also gets the create form |
| `POST /table/campaign/<slug>/create/` | `table:create` | GM | creates a table, redirects to it (400 re-renders the form) |
| `POST /table/campaign/<slug>/open/` | `table:open` | GM, players | redirects to the newest table (`-modified_at`, `-pk`); without one it creates a table named after the campaign. The campaign row is locked (`select_for_update`), so concurrent clicks create only one table |
| `POST /table/master/<plot id>/create/` | `table:create_master_table` | staff | redirects to the master plot's table on the curators desk, creating an empty one named after the plot if it has none (the plot row is locked) |
| `GET /table/<id>/` | `table:detail` | GM, players, viewers | full-viewport client page of a campaign's table. A master plot's table only redirects: staff to the curators desk, whoever may preview it to the preview; others get the denied page (403) |
| `GET /table/<id>/preview/` | `table:preview` | whoever may read the plot's chronicle | read-only snapshot of a master plot's table (see "Preview"); 404 for campaign tables and for plots the user may not read |
| `GET /curators_desk/plots/<plot id>/table/<id>/` | `curators_desk:master_table` | staff | the client page of a master plot's table (see "Master tables"); 404 unless the table is that master plot's |
| `POST /table/<id>/upload/` | `table:upload` | GM | multipart `file`, optional `x`, `y`, `name`, `keep_as` (`handout`, `location` or `none`): see "Upload rules" |
| `POST /table/<id>/objects/<uuid>/keep-as/` | `table:keep_as` | GM | `keep_as` (`handout` or `location`) and `name`: keeps an image already on the table as a plot item (see "Kept as a handout or location"); 201 with the GM's object |
| `GET /table/<id>/plot/` | `table:plot` | GM | `{"plot": {name, elements: [{id, name, depth, has_gm_notes, has_player_summary, locations: [item], handouts: [item], foes: [foe]}]} or null}`, item = `{id, name, image_url or null, has_text}`, foe = `{id, name, image_url, health, type, role, role_display, tier, count, is_visible}`; a last top-level entry with id 0, "Not in any scene", holds the plot's items and foes no element links. For the adventure picker |
| `POST /table/<id>/cloth/` | `table:cloth` | GM | multipart image `file` (upload checks) or `clear=1`: sets or removes the table cloth image; 200 with the table dict |
| `POST /table/<id>/plot-add/` | `table:plot_add` | GM | `element`, `what`, optional `id`, `x`, `y`: adds an image or text of the campaign plot (see "From adventure"); 201 with the object |
| `GET /table/<id>/sources/` | `table:sources` | GM | `{"sources": [...]}` for the token picker |
| `GET /table/<id>/props/` | `table:props` | GM | `{"props": [PropDef, ...]}` in library order for the prop picker (see "3D props") |
| `GET /table/<id>/world/` | `table:world` | GM | `?q=`: `{"world": {name} or null, "pages": [{id, name, parent, image_url or null, has_text}], "more"}`, the campaign world's wiki pages for the world picker (see "From world") |
| `POST /table/<id>/world-add/` | `table:world_add` | GM | `page`, `what` (`image` or `text`), `x`, `y`: adds a wiki page's image or text; 201 with the object |
| `GET /table/<id>/world-foes/` | `table:world_foes` | GM | `?q=&role=&tier=`: `{"foes": [{id, name, image_url, health, type, role, role_display, tier}], "truncated"}`, the campaign's foes that are no plot foes; unknown `role` or `tier` values filter nothing |
| `POST /table/<id>/plot-foe-add/` | `table:plot_foe_add` | GM | `element` (0: not in any scene), `foe`, `x`, `y`, optional `count` (1 to 99, default the scene's) and `hidden=1`: places that many tokens of a scene's foe (see "From adventure"); 201 `{"objects": [...]}` |
| `POST /table/foe/<uuid>/protection/<kind>/spend/`, `.../restore/`, `/table/foe/<uuid>/protection/restore-all/` | `table:foe_protection_spend`, `_restore`, `_restore_all` | GM | one point of a foe token's protection (see "Token protection"); 200 `{"status", "protection": [{protection_type, value, used, available}]}` |
| `POST /table/pet/<uuid>/protection/...` (the same three) | `table:pet_protection_spend`, `_restore`, `_restore_all` | the pet's owner, GM | the same for a pet token, changing its companion |

Anyone else gets 403 (404 for unknown tables/campaigns).

The detail page renders `{{ config|json_script:"table-config" }}` with `table_id`, `ws_url`
(absolute, `wss` behind TLS), `upload_url`, `plot_url`, `plot_add_url`, `plot_foe_add_url`,
`world_url`, `world_add_url`, `world_foes_url`, `keep_as_url` (with `{id}` for the object),
`cloth_url`, `sources_url`, `props_url`, `csrf_token` and:
- `labels` (`table_labels()`);
- `players` `[{user_id, name}]` (PC owners without the GM);
- `debug` (`settings.DEBUG`), which exposes the `Table` instance as `#table-root.tableClient` for
  console and e2e use.

Upload rules:
- size up to `TABLE_MAX_UPLOAD_MB` (413 above);
- images must be PNG/JPEG/GIF/WEBP, checked with Pillow (SVG is rejected), and are scaled so
  the longer side is ≤ 1024 world px;
- video/audio are accepted by an allowlist of the content type the client declares (the file
  itself is not sniffed; the stored extension, and so the served type, comes from the
  allowlist). Default sizes: video 480×270, audio 320×112;
- the object is centred on `x`/`y`;
- the stored name is derived from the checked type, never from the client's file name;
- `name`, when given and not blank, is the object's name (trimmed, at most 120 characters,
  `plot_items.clean_plot_item_name`); else the file name without its extension;
- `keep_as` `handout` or `location` also keeps an image as that item of the table's plot, named
  `name` (required then), in the same transaction: if the item can't be made, the object isn't
  either and the answer says why. Audio and video ignore it: the object is made, and the answer
  carries a `notice`. Without `keep_as` (or with `none`) the upload is what it always was.

The client sends one upload per file. The response is 201 with the GM's object JSON (plus
`notice` when `keep_as` was ignored), and the object is broadcast as `object.upserted`.
Errors are `{"error": "..."}`; a refused plot item adds `code` (see below).

### Kept as a handout or location

An image or map with an uploaded file can be kept as a handout or location of the table's plot
(`plot_items.create_plot_item`): the campaign's plot (`Campaign.get_or_create_plot` makes the
stub plot of a campaign without one) or the master plot of a master table. The item is in no
scene ("Not in any scene", so players don't see it), has an empty description and a copy of the
file, and the object links it (`TableObject.handout` / `location`). Both sides are deleted and
renamed on their own: deleting the object keeps the item and its file, deleting the item clears
the link (and removes its own file unless another handout or location names it).

- **Ways in.** The upload's `keep_as` (the name dialog), `table:keep_as` for an image already on
  the table (the inspector, the context menu) and the MCP upload (`keep_as` on
  `table_upload_url`; images default to a handout, maps to a location, `none` keeps nothing).
  Copies, clones, "From adventure" and "From world" never make one; the sandbox has no server
  upload and makes none.
- **Refusals** (400 with `{error, code}`): `keep_as` (neither handout nor location), `name`
  (missing, blank or longer than 120), `not_image` (audio, video, notes, tokens, an image
  without file), `unknown_object` (deleted meanwhile), `no_plot` (a table of neither a campaign
  nor a plot), `unreadable` (the file can't be read). An image kept already answers 409 with
  `code: "already"` and `plot_item` (the existing item's shape), so the client can link to it
  instead.
- **One per image.** A duplicate (`object.duplicate`) links the same item: it is the same
  picture. Two keeps of one image at the same moment make one item: the second waits for the
  first's row lock and gets the 409. The lock reads the row without joining the items, and
  `TableObject.plot_item` loads an item again when the cached one is missing or another, since a
  row re-read after waiting for a lock carries the new link but none of the joined rows. Copies of a table (mastering, adopting) link the plot copy's items, never another
  plot's (`cloning.clone_table`).
- **Stale names.** Renaming or deleting the item in the plot sends the GMs of the tables with
  linked images an `object.upserted` with the new `plot_item` (`signals.py`); players hear
  nothing.
- **Clients can't set it.** `handout`, `location` and `plot_item` are in no field list of
  `object.create` or `object.update`; a patch naming one is refused like any field outside
  the list ("not allowed to change ...").
- **In the client.** Every upload of the GM on a table that keeps (`SyncClient.canKeep`: the
  page config has `keep_as_url`) opens the name dialog first (`UploadDialog.js`), whether the
  files come from the Add menu, a drop or a paste.
  - Each file has a row with a small preview (decoded at preview size) and its name: the file
    name without its extension, empty and focused for a pasted picture and for a file whose
    name says nothing: a word for a picture followed only by dates, times and counters, or a
    camera counter ("image.png", "Bild 3", "Screenshot 2026-… at …", "Screenshot_20231121-101010",
    an Android screenshot ending in its app package, "IMG_0042", "IMG_20231121_101010",
    "PXL_20231121_101010123", "IMG-20231121-WA0001", "WhatsApp Image 2023-11-21 at …").
    Names that go on ("Bild Taverne", "map 3", "Handout 1") stay prefilled. A name is required for
    every file and at most 120 characters; "Add" with an empty one marks that row and focuses
    it. Audio and video say they stay on the table; any other file is listed as left out and
    never sent.
  - One choice above the rows keeps the pictures as handouts (the default), as maps
    (locations) or not at all, and says where they go (the campaign's or, on a master table,
    the adventure's register, under "Not in any scene"; one neutral line when rows differ).
    The device remembers it once a dialog with pictures is confirmed (localStorage
    `table:keep-as`). With several pictures each row has its own choice, which the one above
    sets for all.
  - Every file goes up on its own (`upload` with `name` and `keep_as`) and its row shows the
    progress (no busy toast then). The dialog closes when all arrived; failed rows say why,
    "Try again" sends them alone (their names may be corrected; a file that arrived is never
    sent twice) and "Close" ends the dialog, telling the caller not everything arrived
    (`partial` or `failed`; files left out as unsendable do not count). Escape and "Cancel"
    upload nothing.
  - A file dropped anywhere else on the table page (a side panel, the HUD, another modal) is
    ignored (`guardFileDrops` in `Uploader.js` on the document): the browser never opens it in
    place of the table. The table's own drags (dice, tokens, props) carry no files and pass.
  - More files while the dialog is open (a second paste, also into a name field, a drop onto
    the dialog, which never leaves the table) join it as rows before "Add"; while its files are on their way, or failures
    wait, they are refused with "Finish the open upload first, then add more files." Every
    opening is a session: a run that ends late never changes a newer dialog.
  - The upload's `notice` is shown as a toast and never stored in the object. The sandbox and
    offline tables have no dialog: their files go up as before, named after the file, and
    nothing is kept.
- **The link.** The GM's inspector shows a kept picture's "Handout" or "Map" with its name,
  linking `plot_item.url` in a new tab, and the line that renaming the picture leaves that name
  alone; a picture with an uploaded file that is not kept offers "Keep as handout…" and "Keep
  as map…" there and in its context menu (which opens the link of a kept one). Both ask the
  name in a small prompt (the object's name to start with) and post `keep_as_url`; a 409
  `already` shows the server's message and links the existing item. The link lands on the
  plot's page (the campaign page with its register, or the master plot on the curators' desk),
  not on the entry itself. Players never get `plot_item` and see none of it.

Each source is `{kind: character|pet|npc|plot_foe, id, name, image_url, owner_user_id,
health}`. Sources are sorted by kind, then name. `id` is a Character id for `character`/`npc`, a
CharacterFoe id for `pet` and a Foe id for `plot_foe` (the foes of the campaign plot's
elements, `PlotElement.foes`, each once; `health` is the foe's full health).

## Token health

A token's `data.health` is `{value, max}`, filled by `sources.token_defaults` at create:
`Character.health` / `max_health` for PCs and NPCs, `CharacterFoe.health` / `max_health` for
pets and the foe's full health for plot foes. A foe token's `data.health` is its only health:
the GM changes it on the table (`data`) or with the foe panel's buttons
(`table:foe_health`, `POST /table/foe/<token uuid>/health/<wound|heal>/`, ±1 between 0 and
`max`, broadcast as `object.upserted`). For characters and pets, `signals.py` keeps it up to
date:

- **When.** A `post_init` hook remembers the health fields of every loaded Character
  (`health`, `lineage_id`) and CharacterFoe (`health`, `max_health`). A `post_save` that changed one
  of them (`modify_health`, the rest view, the admin, ...) schedules a sync with
  `transaction.on_commit`. Creates, fixture loads, unchanged saves and `update_fields` without
  a health field cost no query. Bulk `.update()` and changes to aspect modifiers of
  `max_health` send no signal and are not synced.
- **Sync.** One query looks for tokens linked to the source; without tokens that is all. With
  tokens, the tokens are locked (`select_for_update`, in `pk` order), the health is read again
  from the database (so the committed value wins even when syncs run out of order), every
  token whose `data.health` differs gets the new value (other `data` keys are kept), and each
  changed token is broadcast as `object.upserted` with `protocol.broadcast_upserted`: hidden
  tokens reach the GM group only. Tokens on every table of the campaign follow.
- **GM edits on the table.** The GM may set a token's health by hand through `data`. That value
  stays until the source's health itself changes: then the source wins and overwrites the
  token's `value` and `max`. Saves that leave the source's health alone never touch the token,
  and a hand edit is never written back to the character or pet. The consumer and the sync
  both lock the token row before their read-modify-write of `data`, so neither loses the
  other's write.

## Token civic score (Sternlos)

A token of a character with the world extension project2070 (a PC or a Sternlos NPC) carries its
civic score in `data.civic`, `{score: 0..100, stars: 0..5}` (`sources.character_civic`, from
`Character.civic_score`/`civic_stars`; 0 stars is unrated). `sources.token_defaults` sets it at
create, a copy (`object.duplicate`) takes it fresh from the character, and `signals.py` follows
`Character.civic_score_gained` (the sheet's stepper, the MCP) like the health: a change writes it
into every linked token and broadcasts them, also on master plot tables (only `civic` there:
`signals.MASTER_TABLE_KEYS`; their health stays the author's). A token placed before tokens
carried it gets it with the character's next synced change. A template or quirk added to or
removed from a character syncs its tokens' health and civic score (`signals.template_changed`,
once per character and transaction); changed modifiers of a template, riot gear put on and body
modifications switched send no signal. For those, and once after template modifiers were
changed in the data, `manage.py sync_character_tokens [--extension project2070] [--health]
[--dry-run]` brings the tokens of all characters (with that extension) up to date: the civic
score and keys a token lacks, with `--health` also each token's health (overwriting health set
by hand on a table). It writes and broadcasts only changed tokens, changes no character, and a
second run changes nothing. The server alone writes it
(`protocol.SERVER_DATA_KEYS`). Everyone at the table gets it, and the client
(`TokenObject.renderCivic`) draws five stars on a dark pill above the head, as many lit as the
token has (all unlit when unrated), scaled with `--token-scale`, static. Foes and characters
without Sternlos have no `data.civic` and show nothing.

## Token status effects and what the GM hides from players

A character's token carries its status effects in `data.status_effects` (every world, foes never):
`[{name: {de, en}, icon: "fas fa-tint", color: "danger", value: 2}, ...]`, as the sheet shows them
(every `CharacterStatusEffect`, in the effects' order; `sources.character_status_effects`), without
the key when it has none. Like the civic score it is server-only (`protocol.SERVER_DATA_KEYS`), set
at create, taken fresh on a copy, synced after the commit when a status effect is added, stacked or
removed (`signals.status_effect_changed`, queued once per character and transaction with the
template hook: `signals.queue_character_sync`), also on master plot tables, and by
`sync_character_tokens`. The client (`TokenObject.renderStatus`, Font Awesome on the table pages)
draws up to four small discs down the token's right edge, a fifth place counting the rest.

Civic stars show only on tables where Sternlos is played (`sources.table_shows_civic`: the
campaign's or master plot's world is project2070); a sync takes stale stars off other tables.

The GM's switches `data.hide_status` and `data.hide_civic` (booleans, `protocol.GM_DATA_KEYS`, set
in the token's context menu or the inspector) keep the status effects or the civic stars from
players: `TableObject.player_data` drops them, and the switches, from everything players get. A
player's patch or new object never sets them (`protocol.strip_gm_data`), not even while players
edit everything. The GM sees hidden parts dimmed in a dashed outline. Copies keep the switches.

## Token protection

A foe token's spent protection is `data.protection_used` (`{"<kind id>": spent}`), bounded by
the foe's `FoeProtection` rows; the server alone writes it (`protocol.SERVER_DATA_KEYS`), through
`table:foe_protection_*` (GM only), and sends the change to the GM's socket only: players never
get a foe token's `protection_used`. A pet token mirrors its companion's (`CharacterFoe.
protection_used`), changed through `table:pet_protection_*` (owner or GM, keyed by the token) or
the companion sidebar, and every token of the pet follows (`signals.py`).

The foe and pet panels show the protection in their health card (`table/_panel_vitals.html`,
`rules/_foe_protection.html`): one token per point in the kind's letter and colour, a ready one
spends a point, a dimmed one restores it, "Restore all" after the rows. Both panels name their
endpoints (the foe panel `table:foe_protection_*`, the pet panel `table:pet_protection_*`, each
with `protection_owner=token.pk`) and pass the view's `protection_rows` with
`protection_rows_given`, so a foe without protection costs no extra query. Who may not use the
controls never gets the panel. After a click the card reloads, and the pressed token's place has
the focus again (`panel_focus.js`).

**Open panels follow the token.** When the server confirms another `data.health` or
`data.protection_used` for a foe or pet token (a second tab, a pet's owner and the GM, the
companion's sheet, a reconnect), `Table._followPanelVitals` asks a panel page that shows that
token (`CharacterPanel.refreshToken`, also while the panel is closed but its page is loaded) to
reload its health card: a `table-panel-refresh` message, which `panel_embed.js` turns into the
card's refresh event (`data-panel-refresh`). Local edits not yet confirmed don't count. A reload
nobody clicked for keeps the focus on the focused control of the card (`panel_focus.js`). The
client that clicked reloads twice (once for its click, once for the upsert); htmx queues the
second request, so the card ends on the newest state.

## Token frames

Each user picks a frame for the tokens they play in the settings' "Appearance" tab
(`TablePreferences.token_frame`, `preferences.TOKEN_FRAMES`); the GM's frame goes on every other
token, and the GM can give a single token its own (`data.frame`, the Inspector's `FramePicker`). There are 31: classic,
vine, wood, circuit, rune stone, gilded filigree, iron rivets, crystal, ember, arcane ring, bone,
coral, celestial, thorns, gears, neon, stained glass, rope, feathers, dragon scales, hex shield,
tentacles, chains, lightning, radiant, spider web, ship's wheel, porthole, lifebuoy, compass rose
and rolling waves. The server and `objects/tokenFrames.js` keep
the same list (`test_preferences`).

`tokenFrames.js` builds each frame once per shape (round or the rounded square) as inline SVG in two
layers next to the token's frame: a still base and an animated layer. The markup follows the token's
outline (`Outline.at`/`path`, offset outward by up to 14 % of the token) and many small shapes
(scales, hexagons, chain links, rays) are merged into one path (`stamps`), so a frame costs a
handful of SVG elements per token. Colours are `--tf-a`…`--tf-e` in table.css, mixed with the
token's `--token-color`. The animated layer moves only by transform and opacity (`tf-anim--*`:
spin, pulse, sway, twinkle, flicker, rise, breathe, and strike for lightning: two quick strikes,
then three dark seconds). It stands still while the camera moves and stops with reduced motion,
"reduce effects" or its switch in the Performance tab. A paused animation would keep its
compositor layer, and the health bar, badges and frame paint above it would need layers too (about
four per token, layerized again on every camera frame), so `tokenFrames.js` freezes the rendered
layers instead: on `.table-world.is-moving` each keeps its pose as inline style without an
animation, and one frame after the camera settles the animation returns with a negative
`animation-delay` of the time it had played. The compositor runs these animations without repainting
the token, as long as nothing in the token depends on the moving layer: a CSS `outline` on the token
does (Chrome then repaints and re-rasters it every frame), so a hidden token's dashed mark is a
`::before` border.

## Ghost cursors

While the GM shares them (`table.cursors`, settings "Table" tab), everyone sees the others' mouse
pointers (`cursor` messages, relayed at most every 50 ms per socket; `cursor.leave` hides one); a
user can stop sharing their own in the "Appearance" tab. Each pointer is drawn in its user's colour
in the style they chose (`TablePreferences.cursor_style`, `preferences.CURSOR_STYLES`, re-read every
five seconds): arrow, pointing hand, crosshair, glowing orb, quill, magic wand, comet, rune ring,
compass needle, pixel arrow, sword, magnifier, lantern, ghost wisp, watchful eye, cutlass, spyglass
and captain's hook.
`cursorStyles.js` holds each style as inline SVG on a 32-unit grid with its hotspot; GhostCursors.js
draws them in screen space (the same size at every zoom), translucent with a name chip, and lays
the wand's sparkles and the comet's tail. Small motions (the orb's and lantern's glow, the
lantern's flame, the rune ring, the wisp's bob, the eye's blink, the spyglass's glint) and the trails stop with reduced
motion or "reduce effects". The Performance tab's switch hides the others' pointers on this device.
The server and the client keep the same list (`test_cursors`).

Nothing about a ghost changes per frame on the main thread: on a busy table every style change
re-layerizes the whole page (~30 ms a frame on a table with hundreds of animated nodes). Each update
and each camera change hands the glide (the gap shrinks to 1e-9 per second) to the compositor as a
Web Animation with one keyframe per 60 Hz frame. The trails are laid per frame as before, but drawn
on one canvas under the cursors (a canvas redraw needs no layerizing) from sprites that match the
former CSS dots (`trailSprite`: the comet's ball with an 8px 2px glow, the sparkle's star with its
twinkle and a 3px drop shadow); the canvas exists only once a trail style shows and is hidden
while no trail moves.

## Looks: who is in them

The `looks` of a table (`preferences.table_looks`, in the `state` and as a `looks` message after
every change) hold what its members chose for everyone to see: frames, colours and movement
trails. The members are everyone `Table.role_for` lets act:

- the GM and everyone with a character in the campaign (`Campaign.is_player`, whatever the
  character: the app keeps a character either in a campaign or on a plot, the database does not
  enforce it);
- on a master plot's table all staff, since each of them is a GM there. A staff member's change
  goes to the master tables somebody has open (`presence.tables_with_people`, one cache read);
  the others get the looks when they are opened. The preview, which nobody acts on, leaves the
  staff out (`staff=False`).

The GM's tokens wear one frame for everyone: `gm` is the frame of `gm_id`, the campaign's creator
or, on a master plot's table, the plot's author. Another game master there chooses a frame without
changing these tokens (`Table._showOwnFrame`), and the Appearance panel's frame section tells
them so (`looks.frameOwnerHint`).

Viewers are no members: they act on nothing, and only their presence dot has a colour. Their
presence entry carries it, read once when they connect, so a viewer's new colour shows after
their reconnect. A member's entry carries none: their dot follows the `looks`, also back to the
automatic colour (`PresenceDots.color`). On a `looks` message the frames, the presence dots and
the markers that keep no colour of their own (`Table._refreshMarkers`) are drawn again; dice log
rows and dice cards keep the colour they were drawn with.

## Movement trails

A moved token glides to its new place and leaves a trail (`TokenMotionController.js`,
`tokenMotion.js`, `TokenTrailRenderer.js`): none, footsteps (the default), stars, sparks, rainbow,
ship's wake, paw prints, hoof prints, hearts, petals, bloody footprints or ghostly wisps. Each
user picks theirs in the settings' "Appearance" tab
(`TablePreferences.trail_style`, `preferences.TRAIL_STYLES`), and it shows behind every token that
user moves, in their colour, on everyone's screen, the GM's like a player's.

- The `looks` carry the choices as `trails` {user id: style}, for everyone who may act on the
  table (see "Looks: who is in them"); who chose the default is left out
  (`preferences.table_looks`). A change sends fresh `looks` to the user's open tables, so no move
  costs a query (`userTrails.js` keeps them).
- The mover is the `by` of the `object.upserted`: the socket's user of an `object.update`, of
  `tokens.gather` and of a battlemap's move for the tokens it carries. Without one it is the `by`
  of the drag's last `object.preview`, else the one user who controls the token. A move nobody
  made leaves the default trail. A glide keeps the trail it began with.
- A glide stamps its marks with the animation frame's timestamp. Firefox reports that up to a
  millisecond later than `performance.now()` read in the same frame, so `TokenTrailRenderer`
  draws a mark stamped up to `AHEAD_TOLERANCE_MS` ahead of the clock as made now (it used to
  drop such marks, which left gaps in Firefox) and refuses one further ahead.
- Whether trails show at all is the device's matter: the Performance tab's "Gliding tokens"
  switch, "Reduce effects" and the system's reduced motion hide every trail, whatever the movers
  chose.
- The trail was a setting of the device once (`localStorage` `table.tokenTrailStyle`). The
  Appearance panel sends a choice still found there to the server, once and only while the
  server has the default, and removes the key (`LooksPanel._adoptLegacyTrail`).
- `tokenMotion.js` `TRAIL_STYLES` and the server keep the same list (`test_js_clients` compares
  what `token_motion_client.mjs` prints).

## From adventure

"From adventure" in the GM's Add menu opens a picker of the campaign plot (`table:plot`):
its elements as a tree, each with its player summary, GM notes, and locations and handouts
that have an image or a description. Choosing one posts to `table:plot_add`
(`plot_items.py`) with the camera centre; the client then selects the new object and glides
to it. `what` is:

- `location` / `handout` with `id`: the item's image, copied through the upload pipeline
  (`prepare_image`/`save_file`) into the table's folder, as a plain `image` object named
  after the item, sized like an upload (long side at most 1024). 404 without an image; 400
  when the stored file can't be read or fails the upload checks.
- `location_text` / `handout_text` with `id`: a note named after the item with its
  description (404 when it is empty).
- `gm_notes`: GM info named after the element with its GM notes (see "GM info").
- `player_summary`: a note named after the element with its player summary.

`hidden=1` adds the image or note hidden from the players (GM info is hidden either way), so
nothing reaches them before the GM reveals it. The picker's "Add hidden" switch sends it; it is
on by default and remembered per browser (`addHidden.js`, localStorage `table:add-hidden`, shared
with the world picker). Note texts are Markdown and show rendered.

Notes are 360 px wide and 200 to 600 px high depending on the text length; texts are cut to
fit the data limit. Elements and items must belong to the table's campaign plot (else 404),
and no NPC or foe tokens come along with a picture or text.

**Scene foes.** Each element lists its foes (in the order they were linked) under "Foes", and
the last entry, "Not in any scene", the plot's pool foes no scene links. A row shows the foe's
portrait, name, type and health, its role and tier (`foeBadges.js`: the role's name, the tier
as four rising bars and "Tier N", as on the site's badges) and, joined into one control, the
number to place and "Place N". The number starts at the scene's `count` (decision D5: the count
is what is offered when the scene's foes are placed; tokens already on the table never change);
the GM may change it first (1 to 99, checked in the client too: a wrong number marks the field
invalid and says why in a toast). The button's label follows the field, Enter in the field
places as well. Placing posts to `table:plot_foe_add` with the view centre, snapped like a
token from the token picker, and "Add hidden"; the server makes the tokens in one pass, each
with the foe's full health, numbered when there are several ("Ghoul 1", "Ghoul 2"), the first
on the drop point and the others on the cells around it where no other token lies
(`plot_items.place_scene_foe`, `placement.place_free_many`). The answer's tokens are selected
and the camera glides to them; each also arrives as its own `object.upserted`.
`Sync.addSceneFoe` is optional: a sync without it (the preview) lists the foes without the
action.

**Free placement.** Nothing added from the adventure covers anything: `placement.place_free`
keeps the requested spot when it is free and otherwise takes the nearest spot right of, left
of, below or above an existing object, 80 px apart, clamped to the coordinate range. Boxes
are visited by distance and pruned, and overlap tests use a grid index, so 2000 crowded
objects take about 30 ms. The table row is locked meanwhile, so concurrent additions don't
land on each other.

**Scenes are gone.** Earlier versions had a `scene` kind (a frame that carried its contents).
Migration 0004 turns scenes with an image into `map` objects (same file, geometry and name;
`data.background` dropped) and deletes scenes without one; the objects that lay on them stay
where they are.

## GM info

`kind: "gminfo"` is text for the game master alone, anchored at a point of the table: the
client draws a pin with its heading, which opens a card with the rendered Markdown. It replaces
the hidden notes that GMs and LLMs used for secrets, background and chapter headings.

- **Never for players.** GM info is always hidden. `TableObject.hidden_from_players` is true for
  the kind and `visible_to_players()` leaves it out, so `state`, every broadcast and every player
  lookup (update, preview, delete, duplicate) skip it even if a row lost its `hidden` flag.
  Players can't create it, not even with `edit_all` (`consumers.create_object` asks for the GM
  first). It is never fogged (`fog.is_fogged`, `fog.refresh_fogged` leave it out): players don't
  see it anyway.
- **Fields.** `name` is the heading (≤ 120 characters). `data` holds `text` (Markdown, at most
  `protocol.GMINFO_MAX_TEXT` characters, rendered into `html` like a note), `icon` (one of
  `protocol.GMINFO_ICONS`: `info`, `clue`, `person`, `secret`, `creature`, `danger`) and
  `section` (a boolean: a heading for a part of the table that stays readable zoomed out). Unknown
  keys are refused (`protocol.gminfo_data`). A new one gets `protocol.GMINFO_DEFAULTS` for the keys
  it lacks.
- **Box.** A fixed `GMINFO_SIZE` (32) square, unrotated, on the `objects` layer. Its centre is the
  anchor. `object.create` centres it on `x`/`y` (`operations.gminfo_patch`), and an update that
  changes the size or rotation is put back to the square, centred where the patch would have put
  it (`protocol.fixed_box`, which position markers share).
- **Refused.** `hidden: false` on an update ("GM info is never shown to players"), any other
  layer, controllers and token sources. `hidden` on create is ignored: it is always true.
- **From the adventure.** The adventure picker's and the MCP's GM notes of a plot element become
  GM info named after the element (`plot_items.create_gminfo`, placed with `place_free`).
- Copies (`object.duplicate`, cloned tables) keep kind and data like any object.
- **Converting.** `object.convert` (GM, ≤ 50 ids, all or nothing) and the MCP's write-only
  `convert_to` field change the kind in place (`convert.convert_objects`): id, `z` and `locked`
  stay. A note becomes GM info pinned 24 px right of and below its top-left corner
  (`convert.ANCHOR_OFFSET`), always hidden. Its name without a trailing "(GM)", "(SL)" or
  "(Spielleitung)" is the heading, a blank name takes the text's first line. The text stays, and
  the look keys, size, rotation and controllers go. A wide "Titel: …" banner of at most two lines
  becomes a section headed by its text's first Markdown heading. GM info becomes a hidden note
  whose top-left corner lies 24 px left of and above the pin, `plot_items.NOTE_WIDTH` wide and
  `plot_items.note_height` tall; icon and section go. Players who saw a converted note get
  `object.deleted`. Migration `0030_convert_gm_notes` converted the hidden notes whose name ends in
  "(GM)", "(SL)" or "(Spielleitung)" once, with the same note rules (copied into the migration).
  Its reverse leaves them as GM info: it can't tell them from GM info made since, and
  "Convert to note" or `convert_to` turns any of them back.
  A note whose text is longer than `protocol.GMINFO_MAX_TEXT` is refused (the whole batch, with
  the note's name) rather than cut, and the migration leaves such a note as it is.
  On the table (`Table.convertObjects`, `SyncClient.convert`): the GM's context menu of a note
  offers "Convert to GM info" for the notes among the selection it belongs to (a marquee over a
  chapter converts all its notes), and the pin's menu "Convert to note" for the GM info selected
  with it. A selection of more than 50 goes in batches of 50, one after the other, and a refused
  batch stops the rest. The converted objects stay selected; a single new GM info opens its card. `ObjectStore`
  replaces an object whose upsert changes its kind. `OfflineSync` (dev harness, sandbox) converts
  with `objects/convert.js`, the same rules (`tests/js/test_convert.mjs` runs the server's cases;
  `gminfo_client.mjs` prints its constants and a few note heights, which `test_js_clients` compares
  with `convert.py`, `protocol` and `plot_items`).

On the client (GM only, since nothing else ever receives it):

- **Pin** (`objects/GmInfoObject.js`, `css/gminfo.css`): a small sigil with the icon (`icons.js`
  `gmInfoIcon`: a bookmark in a diamond for a section) and the heading as a plain label; a section's
  heading is larger, like a chapter title. It shows no closed eye: GM info is always hidden, so it
  would say nothing. It lies in its own world layer above the tokens (`.table-layer--gminfo`) and
  keeps its size on screen at every zoom (`scale(1 / --cam-scale)` on `.table-gminfo__row`, in
  `Camera.CAM_SCALE_SELECTOR`). It is not dimmed like other hidden objects, shows no hidden badge
  and has no selection frame (`noFrame`; a ring around the sigil shows the selection). It never
  snaps; dragging moves its anchor. A click that did not drag opens its card, a double click its
  form, Enter or Space on the focused pin opens it.
- **Layout** (`GmInfos.js` with `gmInfoLayout.js`, when the camera settles and when GM info
  changes, never per frame): pins that would touch on screen (`TOUCH_PX`, 22 px, with labels;
  `CLUSTER_PX`, 40 px, zoomed out) group, and so does an entry on a section's heading. Entries in a
  group with a section fold into it: into their own section (the last one above and left of them)
  when it is in the group, else the nearest one. The section then shows their count after its
  heading, so a column of entries below a heading reads as one chapter and nothing covers a
  section. Entries without a section nearby merge into a chip with their count, on the first of
  them. A click on a count or chip (or Enter on it) lists their headings in a menu: a row flies to
  that entry and opens its card (`focus`), and "Zoom in to them" flies to the pins, close enough
  for their labels, when that brings them apart (`gmInfoLayout.zoomScale`/`comesApart`; pins on
  the same spot never come apart, the list still reaches each). The open pin and selected pins
  never fold, so a selection always shows, but they still link the pins around them. From `LABEL_SCALE` (0.3) up every pin shows its heading, and a label ends before
  the next sigil or label in its way (sigil only and the heading as tooltip when that leaves less
  than 60 px); sections claim their room first, then the open pin, then the others from the top.
  Below it, entries are dots and sections keep their heading.
- **Card** (`GmInfoCard.js`, on the viewport beside the overlay): the server's `html` (the plain text while a change is
  on its way), where it lies (the battlemap under the anchor, as for tokens) and "Copy as note",
  which puts a hidden note with the text beside the pin for the GM to reveal. The form (pencil,
  double click, the context menu) edits heading, icon, section and Markdown text; Ctrl/⌘+Enter
  saves, Escape cancels. One card is open at a time: opening another pin's replaces it.
  - *It stays open beside the map.* Only its ×, Escape (below), "Copy as note" and the cases that
    take it away close it: its pin deleted (by anyone), the GM losing the right to see hidden
    content (`applyAccess`), the table's state without its pin, the pins hidden (`setShown`).
    No press on the table closes it, and its pin leaving the view does not either. It is no
    modal: it takes only the presses and the wheel inside its own box, so what lies under the
    card can't be clicked until it moves or closes. Everywhere else on the table selecting,
    dragging, measuring, drawing, panning and zooming work as without it (a token drag beside it
    sends the same `object.preview`s and `object.update`).
  - *Where it sits.* It opens beside its pin and follows it while `focus` flies there. Once the
    camera moves otherwise (pan, zoom, Home) it is detached (`detach`, no beak) and stays where it
    is on screen, so it sits aside while the map moves under it; a click on its pin brings it
    back beside it. It keeps clear of the panels over the table (Inspector, dice log, character
    panel, map panel, pickers: `GmInfos._chromeBoxes`, watched with a `ResizeObserver` and the
    root's class while it is open) and never covers its pin: `gmInfoLayout.placeCard` puts it
    right of the pin where that is free, else as close as there is room, narrower down to
    280 px where it must, and moves a detached card sideways only as far as chrome that opened
    over it needs. Above the HUD bar and below the lock strip as before.
  - *Scroll memory* (`gmInfoScroll.js`). Where the text was left scrolled is kept per table and
    object id for the browser session (sessionStorage `table.gminfo.scroll`, at most 100
    positions, the least recently scrolled dropped first; without storage for the page only).
    Reopening the card, also after a reload of the table in the same tab, puts it back there
    (`ScrollRestore`): the browser clamps a position past the end of a text that got shorter,
    and while images and fonts still lay out (3 s) the position is put back after each change
    of the text's size, unless the user scrolled meanwhile. Opening another card keeps the
    first one's position. An edit keeps it too (clamped): the GM usually edits where they read.
    The form has no position of its own; the text after Save or Cancel is where it was.
  - *Keys.* A click into the card focuses it. Escape then closes the card (in the form: cancels
    the form). Every other key is the table's as with the focus on the map (`keysPass`): the
    arrows, WASD and hjkl pan, Space pans while held, M, Home, `+`/`-` and the dice keys work.
    PageUp/PageDown scroll the card's text (the table has no use for them; the wheel and a finger
    scroll it too). Delete and Backspace delete nothing from there, neither the card's own
    selected pin nor a selected token (`_keyOnTable`; on main the click focused the map, so
    Delete then deleted the selection). Keys in the form, a field or on the card's buttons stay
    there. On the table Escape reaches the card last in the table's Escape order
    (`Table._onEscape`), and a card with its form open stays (what was typed is kept).
  - *Phones*: the card is a bottom sheet above the HUD bar, and the camera pans the pin above
    it. It sits on top of the sheets docked at the bottom (the Inspector, collapsed or open, the
    dice log) while that leaves it 140 px; where it does not, it comes to the front of them
    (`is-raised`: the card alone, not the overlay with the selection's buttons), so its × is
    never covered. A character panel stepped aside for a roll (`is-aside`) is no obstacle.
  - A double click or double-tap on a pin whose card opens under the second press (the phone's
    sheet, a narrow window) is the press guard's: the open card counts as chrome there
    (`Table._guardChrome`), so the second press opens the pin's form and no button of the card
    gets it.
  - Players never receive GM info, so they have no card. Whoever reads it without managing the
    table (a locked table, a preview) gets the same card, without form and buttons.
  - Tests: `tests/js/test_gminfo_scroll.mjs` (keys, cap, storage switched off or full, clamping
    and the restore), `test_gminfo_layout.mjs` (`placeCard`), `test_gminfo_close.mjs` (the
    Escape order) and `test_press_guard.mjs` (the card under a double-tap).
- **Adding**: "GM info" in the Add menu (at the view's centre) and "Add GM info here" in the
  context menu of the empty table; the new one opens with its form. Its own context menu offers
  open, edit, section, copy as note, lock and delete; in a mixed selection, hide/show and the
  layer entries leave GM info out, and the inspector does not open for it.
- **Search** (`GmInfoSearch.js`, `css/gminfo-search.css`): Ctrl/⌘+K or the HUD's search button
  (GM only) opens a palette over all GM info: title and text, accents and case ignored, grouped by
  the battlemap under each anchor, "whole table" or "in view". Enter calls
  `table.gmInfos.focus(id)`, which flies to the pin (at least 80 % zoom), selects it and opens its
  card. Its "Show on the table" switch calls `table.gmInfos.setShown(on)` and shows
  `table.gmInfos.shown`: `GmInfos` alone shows or hides the pins and remembers the choice per
  table on this device (localStorage `table.gminfo.shown.<id>`).
- `OfflineSync` (dev harness, sandbox) follows the server: the GM alone creates GM info, always
  hidden and centred, never fogged, players never get it, and the adventure's GM notes become GM
  info. The sandbox shows a section above the map and a GM info beside the hidden foe; its player
  view leaves GM info out by kind, like `visible_to_players`.

## Dice on the table

`kind: "die"` is a die lying on the table: a d4, d6, d8, d10, d12 or d20 that shows a value until
someone sets or rolls it. It is table state only: no campaign `Roll`, no dice log, no statistics,
no exploding sixes, no Discord. The dice tray's rolls stay as they are.

- **Data** (`protocol.die_data`, unknown keys refused, always stored complete): `sides` (one of
  `protocol.DIE_SIDES`: 4, 6, 8, 10, 12, 20), `value` (a whole number from 1 to `sides`) and `skin`
  (one of `dice.SKINS`). A new die without them gets 6 sides, its highest value and its creator's
  dice skin (`dice.die_skin`, `DicePreferences.skin`, else `light`). A die that gets fewer sides
  keeps its value when it can still show it, else it shows its new highest.
- **Box.** `object.create` centres it on `x`/`y` (the drop point) at `protocol.DIE_SIZE` (64 px,
  one cell of the default grid) unless the message names a size (`operations.die_patch`); it
  lies on the `objects` layer. It links no token source. Moving, resizing and rotating are those
  of any object; a moved battlemap does not carry dice.
- **Setting and rolling.** `die.set` `{id, value}` and `die.roll` `{id}` change `data.value` only
  (`operations.change_die`, under the die's row lock; no fog lock, the box never changes). A roll
  draws 1 to `sides` with `random.randint`, like a throw of the campaign roller but never
  exploding (`dice.roll_die`). Everyone who sees the die hears `object.upserted` with
  `by` (the user) and `die` `{action: "set" | "roll", value}`, the sender too, so a client turns a
  set die to its face and lets a rolled one tumble and land on `value`. A plain `object.update`
  of `data.value` (the inspector, the MCP) is an ordinary upsert without `die`.
- **Who.** The GM sets and rolls every die, hidden and locked ones too. A player sets and rolls
  the dice they see and control while the dice's `value` switch is on: the dice they placed (their
  `controlled_by`, set on create like a note's) and those the GM gives them in `controlled_by`;
  with `edit_all` every unlocked die they see. A locked die ("This die is locked."), a die they
  don't control ("Only the game master and whoever controls a die may set or roll it.") and a
  hidden or fogged one ("unknown object") are refused, viewers are refused like for every
  message. Moving, copying and deleting follow the other kinds players create: they move the
  unlocked dice they control, and copy and delete them while they may create dice.
- **Player permission** `die` (see "Player permissions"): `create` (place dice), `value` (set and
  roll; also guards `data.value` in `object.update`) and `skin` (`data.skin`), all on by default.
  `sides` and the name are the GM's once a die is placed. On create a player chooses the sides
  freely, a value or skin other than the defaults needs its switch (`permissions.check_create`
  with the die's own defaults).
- **Throttle.** Each socket may set or roll `DIE_LIMIT` (5) times per `DIE_WINDOW` (2 s); more
  are answered with `error` `{code: "die.throttled", id}`, so the client puts the die back.
- **Tossing.** A die let go of fast flies on and is rolled on the way: an `object.update` with
  `fling`, see "Tossing".
- **Everywhere.** It works on campaign and master tables (on a master table only staff are
  there). Copies (`object.duplicate`, cloned tables) keep sides, value and skin; a cloned table's
  dice lose their controllers like every object. The preview shows them like any object, and the
  sandbox scene has two below the heroes: the player's d6 (in the visitor's dice skin) and the
  GM's d20.
- **MCP** (`knowledge/kinds/tables.py`, `table_notes.DieCreator`): `"kind": "die"` with `sides`,
  `value` and `skin` creates one; its document lists them in `data`, its summary reads
  "die, d20 showing 17, skin bronze, ...", `data` writes change them and `"roll": true` rolls it.
- **No protocol version.** A die is a new kind and `die.set`/`die.roll` are new messages: an old
  client shows a die as an unknown object (`FallbackObject`) and never sends them.

On the client:

- **Object and drawing.** `DieObject` is an invisible box like a prop's (hit-testing, selection,
  transformer, context menu), labelled for screen readers by what it shows ("d20 showing 17",
  `dieLabel`). `PropLayer` draws its die (`PropDice`, `diceModels.js`) in the props' canvas, so
  dice lie above the maps and 2D objects and below the tokens whatever their z. Each die gets
  its own copy of its type's and skin's material (a hidden die shows faintly to the GM), shares
  geometry and texture, and fills 0.72 of its box (`DIE_UNIT`: a d6's edge). Dice lean back
  0.35 rad (`DIE_LEAN`, the props 0.62): straight from above the d4's top-corner numerals were
  7 px at zoom 1, leaning back shows its front face and the value reads at pixel ratio 1. Each
  lies turned by up to 0.14 rad, the same on every client (seeded by its id and value).
- **Animations.** `ObjectStore` emits `die` with an upsert that carries one, right before it;
  the die turns to its new face (set, 320 ms) or hops and tumbles in place onto it (roll,
  about one second), and only then does the layer draw frames. An upsert without `die` (a data
  write, the state) shows the value at once, as do both with reduced motion or "reduce effects"
  (`effectsReduced`). A die at rest costs no frames.
- **Dice bag.** "Add" → "Dice" (group Pieces, for whoever `may("die", "create")`) opens
  `DiceBag`, a pouch above the "Add" button with the six dice drawn in the user's dice skin by
  `PropLayer.dieThumbnails` (a render target of the layer's own renderer, no WebGL context of
  its own). A die dragged out (`application/x-phasesix-die`) lies where it is dropped, a click,
  Enter or Space puts it in the middle of the view; it is one grid cell large (the battlemap's
  under it, else 64 px, sent as its size, like the server's default) and selected once it
  arrives. Where the user may choose a die's skin the bag sends its own skin along, so the die
  is the one in its picture; "Add" carries `aria-expanded` and `aria-controls` while it is
  open. The bag stays open for more, counts as a modal for the table's keys
  (`Table._modalOpen`), and its arrow keys move over the dice.
- **Inspector.** A die's part: its type (the GM's), its value (sends `die.set`) with "Roll"
  (`die.roll`, every selected die) and its skin, the families as in the dice settings. A player
  who selects dice gets this part alone; what they may not do is disabled (`Access.mayRollDie`,
  `mayChangeDieSkin`: locked, not theirs, a switch off). Offline nothing is sent and a toast
  says so; the server's refusals (`die.throttled` too) show like any table error.
- **Dice keys** (`DiceKeys`, `dieInput.js`), as in Tabletop Simulator: with the mouse over a die
  the user may set or roll (`Access.mayRollDie`), R rolls it and digits set it (the number row
  and the numpad, by `event.key`). They act on the die under the mouse, never on the selection,
  and not in a field, behind a modal, with Ctrl, ⌘ or Alt, or on a read-only table. A first
  digit waits 600 ms for a second only when one could still make a valid value of it
  (`dieDigit`): on a d20 "3" to "9" set at once, "1" and "2" wait (alone they set 1 and 2), on a
  d12 "1" waits and "1" "3" sets 3 (no 13: the second digit starts afresh), on a d10 "1" waits
  for "10" and a lone "0" sets 10; elsewhere "0" and digits above the sides do nothing. The
  waiting digit shows at the die's corner. Moving the mouse off the die (or onto another)
  sets it at once rather than dropping it: it was typed over that die, and the window would
  have set it a moment later anyway; R drops it and only rolls. The die under the mouse is
  looked up at the mouse's last position after every mouse, camera or object move (once per
  frame, only while the mouse is on the table, and never on a table without dice), so a die
  sliding under a resting mouse counts; it shows a dashed ring. The dice bag and the
  Inspector's "Roll" (its tooltip) name the keys.
- **Context menu.** On dice the user may roll: "Roll" (every such die of the selection) and,
  for one die, "Set value…" (`DieValuePrompt`: a button per face, the shown one marked; arrows
  and digits move over them), the touch path to the keys.
- **Pace.** Sets and rolls go through `DiePacer` (GmActions): at most 5 per 2.15 s, the rest
  waits for a free slot, one request per die (the newest: a held R rolls once more, a spinning
  value field sends its last value). A roll of eight selected dice goes out five now, three two
  seconds later. The Inspector's value field sends once it rests for 450 ms, on Enter or when
  left. Should the server still refuse one (`die.throttled`: its clock starts on arrival, the
  pacer's on sending), that request goes out once more when a slot frees; a second refusal shows
  one toast in 2.5 s. When the connection goes, what still waits is given up with one toast.
- **Without 3D** (no WebGL, three.js failed to load: `PropLayer._failed`, `.is-without-3d` on
  the world) a die is a flat tile in its box with its value and type.
- **Box.** A die's box stays square when resized (Transformer): the die fills its smaller side.
- **Offline and sandbox.** `OfflineSync` creates dice like `die_patch` and answers `die.set`
  and `die.roll` with the server's rules, drawing a roll's value itself; fewer sides clamp the
  value, a player copies their own dice, a die without a size is 64 px; the sandbox's new dice
  take the visitor's skin. The permission switches show in the settings' Players tab
  (`PERMISSION_KINDS`).

## Tossing

Dice and 3D objects can be tossed: let go of them while the pointer still moves fast and they
fly on over the table and come to rest, a tossed die rolled on the way. Only `die` and `prop`
fly (`PropMotion.mayFly`, the one place that says so); nothing collides in flight. The thrower's
client works out where the objects land; the server checks the toss like a move, rolls the
dice and tells everyone, and every client draws the flight.

### On the server

Code: `protocol.clean_fling`/`check_fling`, `operations.update_object`,
`TableConsumer.update_object`.

A die or 3D object (`prop`) is tossed with an ordinary `object.update {id, patch}` plus
`fling` `{ms, roll?}`: the thrower's client works out where it lands and sends that box; `ms` (a
whole number, 0 to `FLING_MAX_MS` = 1500) is how long the clients let it fly, `roll: true` rolls
a die on the way. The hint carries no position and allows nothing a move would not:

- `fling` must be an object with `ms` and at most `roll`, which may only be `true` ("fling must
  be an object with ms and optionally roll", "fling ms must be a whole number from 0 to 1500",
  "fling roll may only be true"); only `die` and `prop` fly ("only dice and 3D objects can be
  tossed"); the patch holds one or more of `x`, `y`, `rotation` and nothing else ("a toss
  changes only x, y and rotation").
- Every rule of a move applies unchanged (locked, hidden, fog, viewers, player control,
  `edit_all`), checked first. `roll` only on a die ("only dice can be set or rolled") and only
  where `die.roll` would be allowed (`TableConsumer.check_die_change`: the GM every die, a
  player the unlocked dice they may move while the `value` switch is on, or with `edit_all`).
  Any refusal refuses the whole toss: nothing moves, the `error` carries the `id`.
- Order of the checks, the first refusal answers: the hint's shape and the budget (before the
  object is looked up, so a throttled toss of an unknown id answers `fling.throttled`), the
  object ("unknown object"), the move rules, kind and patch, the values, then the roll. So a
  player's locked die tossed with `roll` answers "not allowed to move this object", not
  "This die is locked."
- A roll is drawn like `die.roll` (`dice.roll_die`, 1 to `sides`, never exploding) in the
  transaction that moves the box, under the same fog and row locks; no `Roll`, no dice log.
- One `object.upserted` goes to everyone who gets the move today, the sender too, with `by`,
  `fling` `{ms}` and, for a roll, `die` `{action: "roll", value}`. Hidden objects' tosses stay
  with the GM, and a GM object tossed into unexplored fog reaches players as `object.deleted`,
  as a drag does. `fling` is never stored: `state` holds the final box and value.
- Budget: tosses do not count against `DIE_LIMIT`; each socket may toss `FLING_LIMIT` (24)
  objects per `FLING_WINDOW` (2 s), so a handful of 12 rolling dice passes. More are answered
  with `error` `{code: "fling.throttled", id}` ("Not so fast: wait a moment before you toss
  again."), and nothing moves. Refused tosses do not count.
- No protocol version: an old consumer reads only `id` and `patch`, an old client ignores
  `fling` and `die` on the upsert and shows the end position.
- Offline and in the sandbox `OfflineSync.update(id, patch, fling)` applies the same rules in
  the same order with the same messages, draws a roll's value itself and answers with the same
  upsert (`by`, `fling`, `die`). Not mirrored: the budget, and the patch's values are not
  cleaned (as in every update of the mirror).

### In the client

- **Gesture** (`Transformer._toss`). A drag of the selection keeps the press, the pointer's
  moves of the last 200 ms and the newest move before them, where the pointer was when they
  began (`{x, y, t}`, client px and `event.timeStamp`). At `pointerup` it is a
  toss when `tossVelocity` says so (below) and every moved object is a die or a prop, there are
  at most 12 of them (`MOTION.MAX_OBJECTS`), the switch is on and effects are not reduced, and
  Alt is not held (Alt is the precise drop). A pinch's end (`finish`), Escape (`cancel`) and
  `pointercancel` never toss. Touch and pen go the same way with the same thresholds. Anything
  else is a plain drop with exactly the messages as before. A toss computes the landings with
  `tossLandings` (the release velocity, the part of the view the inspector, side panels and the
  HUD bar leave free (`Table._uncoveredView`, `uncoveredArea`), the camera's scale, the grid cell
  under the release point and `Table._snap`). If the pressed object, or every one, would travel
  less than half a cell (`MOTION.MIN_TRAVEL_CELLS`: shoved against the view's edge), it is a
  plain drop too, so no die loses its value without going anywhere. Else it starts each flight
  with `PropLayer.fling` while
  the store still holds the drag's position, patches the store to the landing and sends one
  `sync.update(id, {x, y}, {ms, roll?})` per object. `roll: true` goes with a die exactly where
  `Access.mayRollDie` allows it; a die the user may move but not roll slides and keeps its face
  (the key is left out, `roll: false` would be refused), and props never carry it.
- **Sending.** `SyncClient.update(id, patch, fling)` puts `fling` on the `object.update`. While
  offline the update is queued as before, without the hint: a queued toss becomes a plain move
  on reconnect and a die is not rolled (rolls are not replayed). Its die slides there without
  tumbling. `OfflineSync` and the sandbox
  answer a toss like the server; `PreviewSync` sends nothing.
- **Refusals.** The server answers a refused toss per object with an `error` carrying the `id`:
  the store puts the object back and its flight ends. `fling.throttled` (more than 24 tossed
  objects in 2 s) shows one toast in 2.5 s, and any other refusal of the same toss shows its
  text once, not once per die. Twelve objects a toss keep normal play well below the budget,
  so tosses are not paced.
- **Switch.** "Tossed dice and objects" (`toss`) in the settings' Performance tab, on by
  default, covered by "reduce effects". Off, a release never tosses, and other people's tosses
  land at once (`PropLayer.tossEnabled`).

- **Motion module** (`PropMotion.js`, pure, tested in node by `tests/js/test_prop_motion.mjs`).
  Every number is in `MOTION`. `tossVelocity(samples, now)` is the release gate: the pointer's
  average velocity over 80 ms (`releaseVelocity`) is at least 900 screen px/s, it moved within
  the 50 ms before the release and is at least 24 px from the press. The 80 ms end 17 ms before
  the release (`RELEASE_FRAME_MS`): browsers deliver the release up to a frame after the last
  move, which is no stop, while a longer stop counts as standing still. `tossLandings(objects,
  {velocity, scale, view, cell, snap})` gives each object's landing and flight time: the reach
  is a quarter second of
  the release speed in world px (`tossDistance`, 1.5 to 8 cells of 64 px or of the grid under
  the release), shortened where the ray would leave the thrower's view inset by half the box
  plus 24 screen px (`landingArea`, `clipRay`: shortened, never turned). A set fans out over
  0.5 rad across the throw (an object whose fanned ray the edge would cut short flies at half
  its angle, then straight), reaches up to 12 % further or shorter, and a landing that would
  overlap an earlier one moves to the nearest free spot in up to four rings around it, snapped
  when `snap` is given, so dice on a snapping grid end in distinct cells. A snapped landing whose
  centre the grid moved out of the view aims one cell further in and snaps again, else it lies
  unsnapped where it aimed. Nonsense in (an infinite speed, NaN boxes) gives a plain drop.
  Durations grow with the root of the distance (`flightMs`: props 350-700 ms, dice 700-1000
  ms), a set's objects ±15 % each. Seeds come from the object ids, so the same toss gives the
  same landings.
- **Curve.** A flight brakes evenly: `flightProgress(s) = 1 - (1 - s)²`, full speed at the
  release, none at the landing. `sampleFlight(flight, now)` gives the drawn box's offset from
  its landing and its rotation's, both running down to nothing. A prop turns once flat about
  its vertical from 2.5 cells of travel (`flatTurn`, clockwise when the throw goes right),
  never on a short flight; it ends in exactly its stored rotation. A die that slides without
  being rolled turns once flat from one cell and keeps its face. A rolled die tumbles about an
  axis across its way as if it rolled over the table (`tumbleAngle`, 1.25 to 4 turns), hops
  twice (`dieHop`, its shadow a little smaller while it is up) and lands on its value in its
  usual rest pose (lean and seeded turn).
- **Flights** (`PropLayer.flights`, by object id). The store holds the landing; only the drawn
  position flies: `_place` and `PropDice._place` put the mesh at the landing plus the flight's
  offset, so the thrower's own patch, the server's echo or any other re-place during the flight
  leaves it where it is. A lit prop's light (a child of its mesh) and its light pool fly
  along. The DOM box, the selection frame and the hover ring sit at the landing all the while.
  Flights and the dice's set and roll animations share one animation loop
  (`PropLayer._animationFrame`, `PropDice.step`): one render per screen frame, none once the
  last one rests. A camera move during a flight moves the flights to that frame and draws it,
  and the loop's own frame then draws nothing more.
- **Starting one.** `ObjectStore` emits `fling` `{id, kind, ms}` right before an upsert that
  carries `fling` (after `die`); the layer keeps it for dice and props only. The upsert then
  flies from where the object is drawn at that moment (for everyone else that is the thrower's
  last preview) to its new box. The thrower starts
  the flight at the release with `PropLayer.fling(id, {ms, to, from?, roll})` before the store
  takes the landing (or with `from`); a rolled die tumbles onto the face it shows until the
  echo's `die` value arrives, which turns the tumble to it in 220 ms (`MOTION.RETARGET_MS`),
  or, with less than 140 ms left, lets it roll in place as it arrives; after the landing the
  usual in-place roll runs. `PropLayer.retarget(id, value)` does the same for a value known
  before its upsert (the echo then does not roll it again; the die shows that value until its
  echo arrives or 2 s pass); the toss itself does not need it. Tossed again in flight, an
  object flies on from where it is drawn, a tumbling die from its current turn.
- **Grabbing one in flight.** Its box (hit area, selection frame) lies at the landing from the
  start, so a press where the die is drawn mid-flight hits the table (a marquee), and a press
  on the landing picks it up.
- **Ending one.** A flight ends at once, the object at its stored box (a die resting on its
  value), when the object is deleted or hidden, another move or preview of it arrives, an error
  reverts it, a full `state` arrives, or `cancelFlight(id)` / `cancelFlights()` is called.
- **When nothing flies.** Without `fling`, with "reduce effects" or reduced motion
  (`effectsReduced`), on a hidden page, or while the switch is off (`PropLayer.tossEnabled`,
  `effectEnabled("toss")` from the table), the end shows at once. With the switch off and
  effects on, a rolled die then rolls in place like a die rolled with R; with effects reduced it
  shows its value at once, as every roll does.
- **Dev harness.** `js/dev/toss.html` (served like `dev.html`) tosses the crate, a d20 rolled
  and not rolled, and twelve dice as the thrower (value 300 ms late or after the landing) or as
  someone else, by injected upserts with landings from `tossLandings`; `window.toss` drives it
  from scripts.

## From world

"From world" in the GM's Add menu opens `WorldPicker.js`, a dialog with tabs. **Wiki** searches
the wiki pages of the campaign's world, the active `World` whose `extension` is the campaign's
`world_extension` (`world_items.py`). Only active pages that have an image or a text are listed,
by name, matched case-insensitively in every language with `?q=`, at most 30 (`more` says there
are others). A page's own image (not the parent's or the world's fallback) becomes an image
object and its text a note, both created, placed and (with "Add hidden", in the Wiki tab) hidden
like the plot additions above. The
note text keeps the Markdown, turns wiki links (`[[slug]]`, `[[slug|text]]`) into their link text
and drops gallery images (`{{...}}`). Pages that are inactive or belong to another world are 404,
and without a world the listing has `world: null`. **Foes** searches the campaign's foes that are
not plot foes and places one as a token through `object.create` with `foe_id`, at the view
centre, snapped like a token from the token picker. Under the search two filters narrow the
list on the server (`role`, `tier` of `table:world_foes`): the role as a select (names from the
labels `foe.role.<value>`, the msgids of `rules.Foe.Role`) and the tier as joined toggles, "Any"
and one per tier with its bars (radio buttons, so the arrow keys move between them). A change
searches at once. Each foe card shows its role and tier as on the scene foes. When the filters
leave nothing, "Clear the filters" resets both. The token picker's plot foes show the same
badges under their names.

## Fog of war

A battlemap can hide the parts its player characters haven't explored yet. Explored parts stay
revealed: there are no walls and no line of sight. All of it is per map object.

- **Settings** live in the map's `data.fog` `{enabled, range, style}`, changed like the rest of
  its `data`. `protocol.clean_fog` checks them: `enabled` a bool (fog is on only with `true`),
  `range` the reveal range in the grid's unit (> 0, ≤ 1000, 2 decimals; missing: 6 cells,
  `6 * grid.amount`), `style` the look of the unexplored fog, one of `protocol.FOG_STYLES`
  (`plain`, the default, `fog`, `clouds`, `darkness`, `stars`, `parchment`, `ink`, `frost`,
  `arcane`, `static`). In px the range is `range / grid.amount * grid.size`.
- **Where it applies.** Fog covers a map only where it is the battlemap at a point (the rule of
  "Tokens on battlemaps": the topmost map-layer object with an enabled grid). A map whose grid
  is off hides nothing (`fog.is_active`); the map panel says so while "Fog of war" is ticked
  and the grid is off (`map.fogNeedsGrid`).
- **Explored mask** (`fog.Mask`, `TableObject.fog_explored`, written by the server only):
  `cols × rows` samples over the map's local, unrotated frame, the long side 256
  (`step = max(width, height) / 256`, `cols = ceil(width / step)`, `rows = ceil(height / step)`).
  Sample (c, r) covers local `[c * width / cols, (c + 1) * width / cols)` and likewise down, so
  a moved or resized map keeps its mask, stretched with it; grid changes don't touch it. It is
  stored as a 4-byte header (cols, rows) and the zlib-compressed bitmask, empty while nothing is
  explored.
- **Wire format.** `as_dict()["fog"]` is null while nothing is explored, else
  `{"cols": int, "rows": int, "explored": "<base64>"}`: the bitmask, row-major, 1 = explored,
  bit i in byte `i >> 3` at position `i & 7` (LSB first), `zlib.compress`ed, then standard
  padded base64. Clients decode it with `DecompressionStream("deflate")`.
- **Revealing.** Tokens of player characters reveal: `kind` token with a `character` that
  belongs to the campaign (`fog.reveals`). NPC, pet, foe and hidden tokens reveal nothing. On
  the fog map under its centre a token reveals the samples whose centre lies within
  `range px + width / 2` of the way it took (`Mask.reveal`, a capsule):
  - placed (`object.create`, the MCP) or shown by the GM: around its centre;
  - moved by an `object.update` that changes its box: the capsule from its old centre to the
    new one, so a long drag reveals the corridor it crossed; around the new centre only when
    the old one was not on that map. `object.preview` reveals nothing, nor does a map carrying
    its tokens along;
  - fog switched on (or the map becoming a battlemap with fog on), or its range growing in
    cells: around every visible PC token on the map (`fog.reveal_present`).

  A token's reveal runs once its change has committed (`operations.reveal_for_token`), in a
  transaction of its own that takes the table's fog lock and then the map, so it never holds
  the token while it waits for the map (a map change locks the map and then the tokens it
  carries). A map that changed is broadcast with `broadcast_upserted`.
- **Reset.** `fog.reset` (GM only, `operations.reset_fog`) clears the mask, reveals around the
  PC tokens on the map again and broadcasts it. Switching fog off keeps the mask, so switching
  it on again brings the explored area back.
- **Removing the battlemap.** `battlemap.remove` (GM only, `operations.remove_battlemap`) drops
  `data.fog` and the mask with the grid and takes the image off the map layer. The objects its
  fog hid come out of it, and the image itself is fogged when it now lies in another map's
  unexplored fog. Using the image as a battlemap again starts with no fog and nothing explored.
- **Copies start unexplored.** Duplicating or pasting a map and cloning a table
  (`cloning.clone_table`) copy `data.fog` but not `fog_explored`. A new or copied map with fog
  on reveals around the PC tokens on it at once.
- **Fogged objects** (`TableObject.fogged`, `fog.is_fogged`): an object whose centre lies on a
  map with fog on (the battlemap at that point) at an unexplored sample. What players already
  know is never fogged: map-layer objects, the tokens of player characters (hidden ones too)
  and pets, and every object with someone in `controlled_by` (a player's notes, measures,
  paths, tokens). The fog hides only what the GM controls alone: NPC and foe tokens, the GM's
  notes, images, measures, paths and props. This is decided per object, not per player.
  Players never get a fogged object, exactly like a hidden one
  (`hidden_from_players` = `hidden or fogged`, `visible_to_players()`): not in `state`, not in
  upserts, previews or deletes (`protocol.broadcast_*` take "was hidden from players"), not as a
  combatant (`combat.snapshot`, `may_act_for`) and not as the target of dice. They can't move,
  change, copy or delete one (`operations.get_object(include_hidden=False)`). The GM gets every
  object with its `fogged` flag.
- **Keeping `fogged` up to date** (`fog.refresh_fogged(table, area)`: one query for the table's
  maps, each fog mask decoded once, the objects whose centre lies in the area, changed flags
  saved with two `UPDATE`s). `operations` refreshes:
  - the object itself when it is created, moved or gets other controllers (`refresh_fog`,
    `settle_new_objects` for objects made elsewhere: copies, picked plot items, MCP images);
  - the revealed capsule's area after a token's reveal, and a map's area after a reset;
  - a map-layer object's area before and after a change of its layer, box, `z`, grid, fog
    settings or mask (`fog.changes_fog`), and after it is deleted;
  - a whole cloned table.

  `operations.broadcast_fog_changes` tells everyone after the commit: players get
  `object.deleted` for an object that went into the fog and `object.upserted` for one that came
  out (unless the GM hides it), and the players' combat tracker when a combatant changed.
- **Serialised per table.** `fogged` depends on other rows (the maps, their masks), so two
  concurrent changes could each work it out from a state the other one is changing: a foe
  moved into an area while the GM switches its fog on or resets it would end up in fog with
  `fogged` false, and players would get it. So every transaction that changes a fog input or
  works `fogged` out takes the table's fog lock first, before any row lock (`fog.lock`, a
  PostgreSQL `pg_advisory_xact_lock(namespace, table id)`): `update_object`, `create_object`,
  `create_file_object`, `delete_object` of a map, `reset_fog`, `remove_battlemap`,
  `reveal_for_token`, the consumer's duplicate, `settle_new_objects` and `placement.place_free`
  (picked items, MCP placement), which takes it before it locks the table row. An advisory lock
  conflicts only with itself, so object inserts and the table row aren't blocked by it. The
  order is always fog lock → object or map → the tokens a map carries; paths without it (health
  sync, combat) never wait for it, so it adds no deadlock. It serialises the commits of one
  table, not the previews.
- **Known limits.** A GM (or `edit_all`) drag of a visible object into unexplored fog is
  relayed to players as previews until the final update deletes it for them, so they see where
  it went. Changes outside these operations don't recompute `fogged`: a character switched
  between PC and NPC, a deleted pet (its token's `character_foe` becomes null) or a deleted
  controller. Such a token keeps its flag until it or its area changes again.
- **MCP** (`apps.knowledge.kinds.tables`, game master only). A battlemap's summary line says
  "fog of war on, clouds, 9 m, 40 % explored" (or "fog of war off"), and its object document
  has `fog` `{enabled, active, style, range, unit, explored}`. Every object document has
  `fogged`, and a fogged object's line ends in "fogged". A write sets `data.fog` key by key,
  like the grid, checked by `protocol.clean_fog`. `"reset_fog": true` on a map's document
  calls `operations.reset_fog`, and `"remove_battlemap": true` calls
  `operations.remove_battlemap` (after the other fields and a reset). A map uploaded with
  `table_upload_url` takes a `fog` field.
- **Client.** The map panel switches fog on and off, picks its look, sets the range and resets.
  A canvas inside the map draws the fog once per change, opaque for players and at 50 % for the
  GM. Most looks add slowly moving layers, and fogged objects carry the GM's "In fog of war"
  badge. See "Fog of war" under "Client" for details.

## Measuring

Placed measurements are objects of kind `measure`, like Foundry's measured templates. Their
box is the usual one (`x`, `y`, `width`, `height`, `rotation`), so selection, hiding, layers,
controllers and carrying work unchanged; the client draws the shape inside it.

- **`data`** holds only `shape` (`line`, `circle`, `cone`, `rect`), `color` (`#rrggbb`) and,
  for cones, `angle` (degrees, 1..180). Unknown keys are refused. Missing values are filled
  in: a `#e8b04a` line, cones 60° wide (`protocol.measure_data`, also on updates, where the
  patch is merged over the stored data first).
- **Geometry**: a line's length is `width` and its direction the rotation, from the box's
  left-centre; a circle's diameter is `width` = `height`; a cone's apex is the left-centre,
  its length `width`; a rectangle is `width` × `height`. `object.create` defaults are 320 × 8.
  Measures always lie on the `objects` layer.
- **Players** may create measures (`object.create` with `kind: "measure"`, transform fields,
  `name` and `data`; `hidden`, `locked`, `layer`, `controlled_by` and `z` are refused). They
  become the measure's controller, and the measure is visible to everyone. On measures they
  control (unlocked, visible) players may also change `name` and `data`, and they may delete
  them. Everything else stays with the GM, who may hide a player's measure like any object.
- **Carrying**: a measure on a battlemap rides along with every box change of the map
  (move, resize, rotation) like a token, with its centre in the map's frame and the rotation
  delta. It is never rounded to cells. When a resize also scales the grid, it scales by
  `size' / size`, so it keeps measuring the same distance. A grid-only change leaves it
  alone. Locked measures keep their size, and hidden ones move only with the GM's updates.
- **Ruler** (ephemeral): `ruler` messages with `from`/`to` points go to everyone else at the
  table, with who measures. They are not stored. A socket's updates closer than 50 ms are
  dropped silently, and `clear: true` always passes.
- **Distance**: Euclidean, in the units of the battlemap under the start point:
  `pixels / grid.size * grid.amount` (client `grid.js`), shown with one decimal in the page's
  language ("4,5 m"). Without a gridded map under the start there is no number.
- **Ruler tool** (client `Ruler.js`): the ruler button in the HUD or the key `M` turns it on.
  While it is on, a left drag on the table (over objects too) measures from the press to the
  pointer instead of selecting or moving; panning with Space or the middle button works as
  usual.
  - Shift snaps the end to the centre of a cell of the battlemap under the start.
  - A right click or Escape cancels the measurement; another Escape turns the tool off.
  - The line is thin and drawn in the measurer's ping colour, with the distance in a pill
    beyond its end.
  - Others see it live, with the measurer's name, through `ruler` messages (at most every
    60 ms, the last position always goes out). It fades for them on release.
  - Locally it lingers for 2.6 s with "Keep as measurement", which turns it into a line
    measure (Alt on release keeps it at once). Players may use it too.
  - A ruler without news for 6 s is dropped, in case its `clear` was lost.
- **Drag distance** (client): while dragging a token whose start lies on a battlemap, a
  dashed line from the start and a pill with the straight distance follow it, local only.

## Paths

A `path` is an editable cubic Bézier curve, for connections and the party's routes. Its box is
an ordinary object box (`x`, `y`, `width`, `height`, `rotation`). Name, hidden, locked, layer
and controllers work as for other objects.

- **`data`** (contract in `objects/pathData.js`, checked by `protocol.path_data`):
  - `nodes`: 2..200 of `{x, y, in, out, type}` in **box-local px**, origin at the top left of
    the unrotated box. `in`/`out` are `[dx, dy]` offsets from the node, or null (that end of
    the segment is straight). `type` is `smooth` or `corner`.
  - `closed`, `style` (default `solid`), `opacity` (0.1..1, default 1), `start`/`end` markers
    (default `none`), `label` (cut to 120 chars), `label_side` (`above`/`below`), `motion`
    (default `none`, see "Path motions") and `motion_speed` (0.25..4, default 1). The older
    `animate: true` is still accepted and stored as `motion: "own"`.
  - `color` (`#rrggbb`), `width` (1..80 world px) and `spacing` (0.25..4) are optional; the
    client takes the style's defaults.
  - Unknown keys, styles and markers are refused. Numbers are rounded to 2 decimals.
- **Styles, markers and motions** are whitelisted on the server in `path_styles.py`
  (`PATH_STYLES`, `PATH_MARKERS`, `PATH_MOTIONS`). They mirror the client registries
  `PATH_STYLES` in `objects/pathStyles.js`, `PATH_MARKERS` in `objects/pathExtras.js` and
  `PATH_MOTIONS` in `objects/pathMotions.js`; `tests/test_paths.py` reads the ids from the JS
  files and fails when they differ. A new style is an entry in `pathStyles.js` (a top-level
  key at two spaces of indentation), its id in `path_styles.py` and its label
  `path.style.<id>`. A style's `render(ctx)` draws into an SVG group: `ctx` has the group, the
  path `d`, an arc-length `sampler` (`pointAt`, `tangentAt`, `length`), the complete `data`, a
  `random()` seeded with the object id (the same on every client), the settled camera `scale`
  and a unique `id` prefix for `<defs>`, plus the `motion` the render plays.
  `pathGeometry.js` has the shared geometry; `pathDecor.js` the drawing helpers: stamps
  along the curve (`alongCurve`, `placeStamps`, capped at 600 a path), lines beside it
  (`offsetLine`: rails, ruts, twisted wire) and jagged lines along it (`jaggedLine`: lightning,
  cracks), both sampled with the same cap.
- **The 34 styles**, by picker group: lines (solid, dashed, dotted, double, red string, rope,
  chain, stitches, barbed wire), tracks (footprints, boots, bare feet, paws, hooves, claws,
  wagon ruts), nature (leaves, petals, stepping stones, river, thorny vines, lava flow, frozen
  crack), gore and magic (blood, embers, sparkles, runes, lightning, constellation,
  tentacles), directions (chevrons, railway, torchlit way) and old map (route). A style with
  its own animation (`animatable`) plays it through the "own" motion: river and lava flow,
  embers, sparkles, runes, chevrons, ice crystals glint, lightning crackles (two bolts take
  turns, at most about two changes a second), stars twinkle, tentacles sway, torches flicker.
- **Who:** only the GM creates paths. A player may change the transform, `name` and `data` of
  paths they control while they are visible and unlocked (`PLAYER_PATH_FIELDS`). Locked means
  nobody edits.
- **Battlemaps** carry a path only when it lies **completely** on the map: all four corners of
  its rotated box (fitted to the curve) inside the topmost gridded map that holds them all
  (`protocol.battlemap_under_box`, client `grid.js` `battlemapUnderBox`). Partly or wholly off
  the map, it stays put. Carried, it behaves like a measure: a move or rotation of the map
  takes it along, a resize also scales it by the grid's factor (its nodes with it, they are
  box-local), a locked path keeps its size, and a grid-only change leaves it alone. Clients
  carry it the same way during the map's drag previews (`carriedPatch`).
- **Previews** of a path may carry `data: {nodes}` besides the transform fields, so others see a
  node drag live. Other data keys in a preview are refused, and so is `data` in a preview of
  any other kind. The permission check stays cached per socket (with the object's kind).
- **Client:**
  - `PathObject` draws the style, then the markers and the label (`renderPathExtras`), into the
    box. It re-renders on data or size changes only. A wide invisible stroke along the curve
    picks it; the GM can always pick a path, others only paths they may change. Bottom to top:
    the hit stroke (an SVG of its own, below everything that moves, so Chrome doesn't composite
    it for overlap); the drawing, a `div` that carries the path's opacity (and the hidden and
    selected looks) over its three layers, the style's SVG, an HTML layer for sparkles, ripple
    rings and rising motes, and an SVG with markers and label; then the edit arms and grips.
  - Resizing scales the nodes with the box. After every edit the box re-fits the curve's
    bounding box, with the nodes rebased into it (`fitBox`, rotation included).
  - **Edit mode** (double click, "Edit nodes" in the bar or the context menu) shows node and
    handle grips at a constant screen size:
    - dragging a smooth node's handle keeps the opposite one in line; Alt breaks that and
      makes the node a corner;
    - a double click on a node switches smooth/corner, on the curve inserts a node
      (de Casteljau split, the shape stays);
    - Delete removes the selected node (at least 2 stay); Escape leaves edit mode.
  - **Pen tool** ("Path" in the GM's Add menu, `PathTool`): a click adds a smooth node whose
    handles follow its neighbours (Catmull-Rom style, a third of the way to each neighbour,
    `autoHandles`; recomputed while drawing), a drag pulls out the node's handles, which then
    stay as dragged, and Alt+click adds a corner. A click on the first node closes the path,
    Enter or a double click finishes, Backspace takes the last node back, Escape cancels.
  - **`PathStylePicker`** in the bar: a menu of every style drawn by the table's renderer,
    a heading per group, a sticky row of group tabs that jump to their group (the tab of the
    group at the top is marked), and a grid with as many columns as fit (two on phones). It
    opens above the bar or below, wherever there is more room, and stays on screen.
  - **`PathBar`** below a selected path: style, colour, width, start and end markers, label and
    its side, one toggle that makes the whole path smooth (automatic handles on every node) or
    cornered (no handles), edit mode with the node tools, and delete (GM). A style switch also
    sets that style's colour; the path keeps its width and spacing. The motion menu offers the motions that fit the
    style; a speed menu (slow, normal, fast) shows while one is chosen.
- **Path motions** (`objects/pathMotions.js`): gentle animations any path can play.
  - Whole path, every style: *Draw itself* (it appears from start to end in 16 steps, holds,
    fades, loops: stamps switch on by their place along the curve, also when a style stamps in
    several passes, and lines are clipped to 16 corridors along the curve that switch on in
    turn; the steps sit on one grid of instants for every path, so the frames between them
    have nothing to repaint), *Glint* (a bead of light runs along it), *Float* (it bobs up and
    down).
  - Per stamp, styles made of stamps only (`stamped`): *Step by step* (stamps appear one after
    another and fade behind, like someone walking; the cycle is the whole path), *Wave*,
    *Sway*, *Spin*, *Turbulence*.
  - Both: *Breathe* and *Flicker* (per stamp and out of phase on stamp styles, the whole
    path on line styles). *The style's own* plays the animation a style was made with (see
    "The 34 styles").
  - Both, too: *Marching* (marching ants: one in three stamps, or short bright dashes along a
    line, lights up and the light jumps forward every step; stepped, so nothing repaints
    between the steps) and *Heartbeat*
    (lub-dub, then rest: stamps thump; a line brightens over a glow that swells behind it).
  - Along any path: *Sparkle* (small four-pointed stars twinkle beside it), *Ripples* (rings
    spread from points along it, a wave running from start to end) and *Rising motes* (soft
    motes drift up from it). They are a capped number of small elements on top of the drawing
    (`MAX_EXTRAS`), each moved by transform and opacity only.
  - The motion menu groups them (`MOTION_GROUPS`: movement, light and rhythm, along the path)
    after "none" and the style's own. These newer motions lock their cycle to the server clock
    (`synced`), so every client and every re-render shows the same beat. Small elements with
    stepped opacity are much cheaper than animating a dash offset along a long stroke, which is
    why *Marching* on lines does not use one.
  - CSS only: opacity, the transform of a stamp's wrapper, `stroke-dashoffset`. No script per
    frame. Chrome gives every animated SVG element a compositing layer of its own and restyles
    it every frame, so elements that play the same opacity animation in step share one animated
    group: *Marching* stamps and dashes join one group per phase (`PhaseGroups`; an element
    that would overlap one already grouped starts a new set of groups, so overlaps keep their
    order and their own opacity), and *Draw itself* wraps neighbouring stamps of the same step.
    A long marching path costs three animations instead of hundreds; the picture is the same.
    Chrome animates transforms of SVG elements on the main thread, repainting the SVG every
    frame, so on the table each sparkle, ring and mote is a small `<svg>` of its own in the
    drawing's HTML layer (`ctx.html`), whose animation runs on the compositor; swatches, which
    have no such layer, keep them in the SVG. Phases come from the stamp's index, so everyone sees
    the same. Off under `prefers-reduced-motion`, "reduce effects" and the Performance tab's switch
    (not rendered; a switch change renders the paths again), paused while the page is hidden.
    `PathObject` computes the motion (`activeMotion`), stamps take theirs in `placeStamps`, path
    motions wrap the drawing (`applyPathMotion`) before markers and label, which stay still.

## Combat tracker

`combat.py` runs the turn order of a table; the consumer hands it every `combat.*` message
with the acting user. A table has at most one `Combat` (`table` one-to-one, `round`,
`started`, `active` FK to a `Combatant`, set null). A `Combatant` is a **token** (FK, cascade,
unique per combat), so two tokens of one foe are two participants; it stores `initiative`
(null until rolled or entered), `tiebreak` and `joined_round`.

- **Snapshot, never patches.** After every change both groups get
  `{"type": "combat", "combat": {round, started, active, combatants: [{token_id, initiative,
  rolled}]}}`, or `combat: null` once it has ended; `state.combat` carries the same. Players
  don't get combatants whose token is hidden, and a hidden active token reaches them as
  `"active": "hidden"` (the GM's turn). Hiding or unhiding a combatant's token resends the
  players' snapshot; deleting a token removes its combatant and resends both.
- **Order.** Before `started`: join order. After: initiative descending, then `tiebreak`
  descending (quickness or the foe's dexterity × 1000 plus a random 0..999), unrolled
  combatants last in join order. Late joiners are slotted in once they roll.
- **Starting.** `combat.begin` (GM) fixes the order, sets round 1 and makes the first
  combatant active. It happens on its own when the last combatant without initiative gets
  one before the start.
- **Turns.** `combat.next` (GM, or the player controlling the visible active token) and
  `combat.prev` (GM) wrap around: forward past the last adds a round, backwards past the
  first takes one (never below 1). `combat.activate {token_id}` (GM) jumps to anyone. A
  removed or deleted active combatant hands the turn to the next one in order. Removing the
  last combatant keeps the (empty) combat until `combat.end` (GM) deletes it.
- **Who may add, remove and roll.** `combat.add` / `combat.remove {token_ids}` and
  `combat.roll {token_ids}` / `combat.set_initiative {token_id, value}` (-99..999): the GM for
  any token, a player for the visible tokens they control. Only `kind: "token"` objects take
  part; adding creates the combat, a token already in it is ignored.
- **Rolling.** `combat.roll` goes through `campaigns.consumers.send_roll` (the body of
  `roll_and_send`, returning the `Roll`), so initiative shows in the dice tray, the campaign
  log and on Discord like a sheet roll: characters roll quickness d6 as the character (and
  `Character.latest_initiative` is kept), foe tokens their foe's dexterity d6 as a campaign roll.
  `dice.rolled` then carries `"initiative": true` and, on the token's table, `token_id`
  (not for players when the token is hidden: everyone sees the roll, but the dice don't fly
  to the token's secret position). The rolls of one request share a `batch` id, and the tray sums them up in one card
  ("Initiative" with a line per roller, best first) instead of a card per roll.
  Already rolled combatants are skipped.
  `{"who": "npcs"}` (GM) rolls every unrolled combatant with a source that is no PC token
  (a character without `npc_campaign` and with an owner). Tokens without a character or
  foe, and every roll while the campaign's `roll_on_site` is off, answer with `error` and
  `"code": "combat.manual"`; the client then asks for the number.
- **Initiative prompt** (`InitiativePrompt.js`, client only). A player gets a toast at the bottom
  left for the tokens they control that are in the combat without an initiative. It shows on load
  too, but each token only once per combat. Each token gets a dice button, which sends the same
  `combat.roll` as the tracker. After `combat.manual` the buttons become number fields instead.
  A row leaves once the initiative is in (from anyone) or the token leaves the combat, and the
  close button puts the toast away. The GM never gets it. The tracker emits `render` and
  `manual` for it.

## 3D props

Props are 3D objects on the table (a candle, a lamp) from a library that is editorial content:
`TableProp` is kept in the Django admin only, never by the GM.
- **Library:** `name` is translated (TransMeta), and `identifier` is a unique slug. A prop is
  either a `.glb` `model_file` or a `procedural` mesh the client builds (`candle`, `lamp`),
  never both (`clean()` and a check constraint). `preview` is an optional image. `size` is
  in metres (the longest horizontal extent). A prop with `light_color` gives light:
  `light_radius` (metres), `light_intensity` and `light_flicker`. It also has `ordering` and
  `is_active`. The admin lists them with a preview and a light swatch.
- **Worlds:** like other rules content, a prop belongs to `extensions`. A campaign sees the
  active props of its world, epoch and extensions plus the mandatory core
  (`TableProp.objects.for_campaign`). Migration 0010 seeds `candle` (Tirakan, warm and
  flickering) and `electric-lamp` (Phase Six, cool and steady). It skips a prop whose
  extension is missing.
- **PropDef** (`TableProp.as_dict`), what the client renders: `{identifier, name, model_url,
  procedural, preview_url, size, light: {color, radius, intensity, flicker} | null, credit}`;
  `credit` is `{author, author_url, source, source_url, license, license_url}` or null for
  our own props (see "Importing props");
  `model_url` is set iff `procedural` is null. `state.props` holds them by identifier for both
  groups: the campaign's props plus every prop an object of the table names, even an
  inactive one or one of another world, so what lies on the table keeps rendering.
  `table:props` lists the campaign's props for the GM's picker. There is no live push:
  library changes show after a reload.
- **Objects:** kind `prop`, on the `objects` layer, `data: {"prop": "<identifier>", "light":
  bool}` (`light` is the GM's switch, default on). Only the GM creates them (`object.create`
  with `kind`, `x`, `y`, `data.prop`). The prop must be active for the campaign, and the box
  is square and centred on x/y. On a battlemap it is `size` metres on that grid: in the grid's
  unit (feet converted), divided by the cell's `amount`, times its `size` in px, at least
  24 px. Off the maps it is 64 px. The message may name a size instead. `name` is the prop's
  name. Updates work as for images. A `data` change may only touch `prop` (another available
  prop) and `light` (a boolean).
- **Client:** `PropLayer`, `PropObject` and `PropPicker` (see "Client"). The GM switches a lit
  prop's light from its context menu (`data.light`). A credit (`PropDef.credit`) shows to everyone
  in the picker, the prop's context menu ("Credits") and the settings' Credits tab; props without
  one show none. `dev.html` has a candle, a lamp and a textured glTF crate (`dev-media/crate.glb`,
  CC0) on the crypt map.
- **Battlemaps** carry props like measures: with a move, resize or rotation of the map, and
  scaled on a resize, so they keep their size in metres. They're never rounded to cells and
  stay put on a grid-only change.

### Importing props (`prop_import/`)

The "Import" button on the TableProp change list (an unfold list action, `add` permission)
opens one page with three ways in. Everything is filled in automatically; imported props are
**inactive** until an admin has looked at them (a live 3D preview on the change form) and
switched them on, one by one or with the "Activate"/"Deactivate" bulk actions.

- **Paste links**, one or many (one per line, at most 50), each recognised by its site:
  - Poly Pizza `poly.pizza/m/<id>`: API v1.1 with `POLY_PIZZA_API_KEY` (`X-Auth-Token`).
  - Poly Haven `polyhaven.com/a/<slug>`: public API, no key, our own User-Agent. It's CC0;
    the 1k glTF and its files are packed into one .glb (`glb.pack`). The phasesix site is
    non-commercial, and the credit names "Poly Haven" ("Powered by Poly Haven" on search).
  - Sketchfab `sketchfab.com/3d-models/<name>-<uid>`: public metadata, downloads with
    `SKETCHFAB_API_TOKEN` (`Authorization: Token …`); a .glb, or a glTF zip that is unpacked
    with size limits and packed.
  - Any https link ending in `.glb`, with the licence chosen in the form.
- **Search** Poly Pizza (with its key) and Poly Haven (the model list is cached for an hour):
  a thumbnail grid with licence and author, one click imports a result; results with a
  licence we don't allow are greyed out with the reason.
- **Upload** a .glb (drag and drop) with licence, author and source link, for packs without an
  API (Kenney, Quaternius, OpenGameArt) or own work.
- **Licences:** only CC0, CC-BY 3.0/4.0 and CC-BY-SA 4.0 (`TableProp.LICENSE_*`,
  `sources.license_code` maps the sites' labels and slugs). NC, ND, editorial and anything
  unknown is refused before the model is downloaded.
- **Defaults:** the site's name in every language and a unique identifier from it, the size
  from the glb's bounding box (glTF units are metres; the longest horizontal extent,
  0.05–20 m), the site's thumbnail as preview, the credits, and the worlds/extensions of the
  admin's last import (session), otherwise every world.
- **Re-import:** the same `source_url` updates the model, preview and credits and keeps the
  admin's names, size, light, worlds and active flag.
- **Safety** (`fetch.py`): https only, port 443, a host allowlist per site (any public host
  for a direct link), no private/loopback/link-local/reserved addresses (checked on every
  redirect hop, at most 5), connect/read timeouts, a 90 s deadline and streamed size caps
  (`TABLE_PROP_MAX_MB`, 30). API keys only from settings, sent only to the API host (dropped
  on redirects), never in error messages. The address check runs before requests connects
  (which resolves again), so DNS rebinding has a short window that the allowlists keep
  small.
- **Validation** (`glb.py`): glTF 2.0 binary, complete chunks, at least one mesh, no
  external buffers or images (the table loads a prop by one URL).
- The **live preview** (`static/table/admin/prop-preview.js`) loads the table's three.js and
  GLTFLoader through the table's import map, with drag to turn, wheel to zoom, a 10 cm grid
  and the prop's size next to the model's own extent.
- Tests (`tests/test_prop_import.py`) never use the network: a fake `requests.get` and DNS
  serve fixture responses per site.

## Table settings

The GM's settings modal (client) changes the whole table; `table_settings.py` checks and saves
them. `state.table` and `table.updated.table` carry the table dict
`{id, name, background_color, cloth_image_url, pattern, grid_defaults, start_view}`.

- **`table.update`** (GM only, else "only the game master may do this") takes a `patch` with:
  - `name`: 1..80 characters, stripped;
  - `background_color`: `#rrggbb` (stored lower case);
  - `pattern`: `{enabled bool, key, color #rrggbb|null, opacity 0..1, scale 0.25..4}`, partial
    and merged over the stored pattern (see "Cloth pattern");
  - `grid_defaults`: `{size 8..1000, color #rrggbb, opacity 0..1, unit m|ft, amount (0, 1000]}`.
    It may be partial and is merged over the stored values;
  - `start_view`: `{x, y, scale}` with exactly these keys (`x`/`y` finite, |v| ≤ 1e6, rounded
    to 2 decimals; `scale` within the camera's limits 0.1..6, rounded to 4), or `null` to
    remove it.

  Unknown fields are errors. The table row is locked while saving, then everyone gets
  `table.updated`.
- **Table cloth image**: `table:cloth` stores an image (same checks as uploads) as the table's
  own file `table/<id>/cloth-<hex>.<ext>`, deleting the previous one; `clear=1` removes it.
  Everyone gets `table.updated`.
- **`grid_defaults`** live in `Table.settings` and are always read complete
  (`table_settings.grid_defaults`: missing or broken values fall back to 64 px, black, 0.4,
  1 m). They fill the grid of the seeded campaign map (`defaults.default_grid`, still switched
  off) and, on the client, a grid switched on for the first time. Existing maps keep theirs.

## Performance tab

The settings dialog's last tab, for everyone (GM, players, viewers), says which effects this
device shows (`PerformancePanel.js`, `effectSettings.js`). It is client-only and per device in
`localStorage`, because what a device can afford depends on the device; it never reaches the
server or other people at the table, and every change applies at once.

- **"Reduce effects"** (`table.reduceEffects`, also in the dice preferences) is the master switch
  on top and keeps its meaning: still pictures instead of motion. The system's
  `prefers-reduced-motion` does the same and can't be overruled here. The switches it covers are
  shown off and disabled while it is on.
- **One switch per effect** (`table.effectsOff`, a list of keys), most expensive first in this
  browser (`effectsByCost`: Firefox, i.e. Gecko, ranks differently from Chrome/Edge/Safari), each
  with its cost (high, medium, low) and what "off" means:

  | key | off | covered by "reduce effects" |
  |---|---|---|
  | `path-motions` | paths stand still (not rendered; switching re-renders the paths) | yes |
  | `token-frames` | frames stand still (CSS) | yes |
  | `table-effect` | one still frame of the table's effect | yes |
  | `image-effects` | a still frame per image | yes |
  | `panel-blur` | no `backdrop-filter` on bars, panels and the back link (CSS) | no |
  | `image-frames` | frames stand still at rest (CSS) | yes |
  | `fog-styles` | the moving layers of fog of war styles stand still (CSS); the fog hides as before | yes |
  | `prop-lights` | flickering lights burn steadily | yes |
  | `cursors` | the others' pointers are not shown (CSS); "reduce effects" only stills them | no |
  | `pings` | the still ring and dot | yes |
  | `dice` | a still glow instead of the moving dice effects; the dice still roll | yes |
  | `toss` | a fast release places dice and props, others' tosses land at once (see "Tossing") | yes |
  | `cloth-pattern` | the pattern layer is hidden (CSS); colour and cloth image stay | no |

- **Code:** effects ask `effectEnabled(key)` (switched on and not covered by "reduce effects")
  and listen to `EFFECTS_EVENT` on `window` plus `storage` (another tab). `applyEffectClasses`
  keeps `table-effect-off--<key>` on `<body>` for every switch that is off, so CSS rules can stop
  animations without per-object code; `.table-root.is-effects-reduced` stays the master's class.
  The stored values are cached (effects ask every frame) and read again on a `storage` event.
- **The cloth pattern** has a switch as well (asked for by the user), ranked low: drawn as a
  background image since PF21 it costs about nothing, in Firefox with hardware WebRender too
  (the noise patterns via bitmaps since PF22, see "Cloth pattern").
- **Left out because they measured as free:** the dot grid, presence, notes, shadows and masks.
- **Ranking**, from fps with one switch off against all on on a busy table (91 objects, 86 of them
  GM-only, fog at 30 fps; 1813×920 @ DPR 1.4, fit view; headless Chrome with the GPU, headless
  Firefox with software WebRender; medians of three runs):

  | switched off | Chrome | Firefox |
  |---|---|---|
  | table effect | idle 52 → 51, no gain (fog at 30 fps) | idle 6.8 → **60**; player view 11 → **60** |
  | panel blur | no gain | player view idle 11 → **60** (the blur is redone on every fog frame) |
  | others' pointers (4 moving) | 40 → 44 | 5.1 → **58** with the table effect off too |
  | path motions | idle 52 → 56, pan 30 → **39**, wheel 14 → **20** | pan 2.9 → 5.3; with table effect and blur off: pan 4.4 → 5.2 |
  | token frames | idle 52 → **58**, wheel 14 → 18 | pan 2.9 → 4.7; with table effect and blur off: pan 4.4 → 5.2 |
  | path motions and token frames | | with table effect and blur off: pan 4.4 → 6.7, pings 41 → 56 |
  | pings (one every 0.7 s) | 38 → 41 | 39 → 50 with the table effect off |
  | paths, token frames and table effect | idle **60** | idle **60** |

  Image effects, flickering prop lights, image frames and dice weren't on the measured table: image
  effects redraw a canvas per image every frame (like the table effect before its 30 fps cap), lit
  props render the 3D canvas 12 times a second, image frames animate on the compositor, and dice effects
  last about 1.5 s per roll; they are ranked by that. Fog of war styles weren't on it either:
  they were measured on their own against an image effect (see "Fog of war" under "Client"),
  which puts `fog-styles` high in Firefox and low in Chrome.

## Cloth pattern

A pattern over the cloth's colour, stored as `Table.settings["pattern"]` and always read complete
(`table_settings.pattern`: missing or broken values fall back to `PATTERN_DEFAULTS`, off).
`key` is one of `table_settings.PATTERNS`:

- a bundled pattern: a seamless SVG tile in `static/table/patterns/<key>.svg` (CC0, drawn for
  PhaseSix, see the `LICENSE.md` there). The client (`clothPatterns.js`, which lists the same
  keys, and `ClothPattern.js`) repeats it as the background of a layer, recoloured to the pattern
  `color` (`patternImage`: a small SVG that draws the tile through an `feFlood` + `feComposite in`
  filter, so the colour keeps the tile's alpha; it looks the same as the colour masked by the
  tile, which the layer used before PF21: in Firefox with hardware WebRender a repeated
  `mask-image` made panning about 3× and wheel zoom up to 50× slower). Tiles with filters of their
  own (`noise` in `clothPatterns.js`: the noise of `grain`, `marble`, `topo`) need more in
  Firefox, which draws an SVG image again on the main thread at every size it is shown at: up to
  0.9 s per camera settle or zoom step for a large tile. There, above the pattern's `noise` limit
  (256 or 512 device px), the tile shows as a bitmap made at the tile's size when the camera
  settles (rounded up by at most 9 %; `bakePattern` draws it in strips of about 30 ms each, every
  strip an SVG whose viewBox shows only that strip, so no task runs long), filled with the colour
  in a canvas. A first bitmap at the limit's size is made as soon as a look shows (page load, a
  new pattern or colour), so even the first zoom never falls back to the SVG. While the camera
  moves the nearest bitmap is scaled. Every other tile shows as a bitmap in Firefox too, but only
  while the camera moves: a wheel zoom lays the layer out again every one or two notches (beyond
  ×1.25), and each new tile size drew the SVG again with its colour filter on the main thread
  (T26, Firefox 160 with hardware WebRender at a device pixel ratio of 1.4: about 130 ms of
  `Image Paint` per second of zooming with linen). When the camera settles, bitmaps are made at
  the tile's size and twice that; at rest the SVG shows as before. A look keeps at most four
  (the least recently shown are revoked, and all of them on a new look), and none are made while
  the pattern is switched off in the Performance tab. Chrome draws the SVG off the main thread
  and keeps it. A `null` colour is
  derived from the background colour (lighter on a dark cloth, darker on a light one). The layer
  sits above the colour and a cover image;
- `image`: the uploaded cloth image repeated on the table (`Cloth.js` "tile"), in its own
  colours. Without it the image fills the screen behind everything like a backdrop
  ("cover"). Migration 0018 turned every table with the old `cloth_mode` "tile" into this
  pattern at opacity 1, and 0019 removed `cloth_mode`.

A pattern is fixed to the table: one tile px per world px times `scale`, so it pans and zooms with
the objects. Like the dot grid, the bundled pattern's layer follows a moving camera by transform
only: `ClothPattern` lays it out (size, tile size and position) when the camera settles, larger
than the viewport by a tile plus room for halving the zoom, so a pan doesn't repaint it and a zoom
only every 25 % in or 50 % out; at rest its transform is none. A tile larger than 1800 device px on
screen (a large `scale`, zoomed in far) keeps a viewport-sized layer whose tiles follow the camera:
on the larger layer Chrome would draw such a tile at a lower resolution (soft edges). The uploaded
image tile also follows through background size and position. Patterns fade as their features (a
board, a hexagon) shrink below 24 px on screen, down to 15 % of the opacity at 6 px, so a
zoomed-out table stays calm (an image tile keeps its veil in its average colour). The dot grid
hides while a pattern shows. Cloning a table (`cloning.py`) copies `settings`, so the pattern
travels with it.

## Animated effect

The GM picks an animated effect in the settings dialog ("Animated effect" in the Table tab):
none, rain, thunderstorm, snowfall, fog, mystic glow, embers and ash, falling leaves, fireflies,
sandstorm, starfield, calm or stormy ocean, aurora, cherry blossoms, under water, arcane vortex and
holographic grid, with a layer (below the objects or above everything on the table, below
the HUD) and an intensity (0.1–1). Both pickers (settings dialog and inspector) list the effects
under group headings (`EFFECT_GROUPS`, each `EffectDef.group`; `appendEffectOptions` fills them). It is stored as `Table.settings["effect"]`
(`table_settings.clean_effect`, `EFFECT_KINDS`), sent in the table dict as `effect` and copied with
the table.

`static/table/js/TableEffects.js` draws it on one screen-space canvas with `pointer-events: none`;
the effects live in `tableEffects/` (`weather.js`, `magic.js`, `water.js`, `wonders.js`). Particle counts scale with the
viewport area and the intensity, particles are pre-rendered sprites, still colour veils are the
canvas' CSS background, and the canvas renders at most one pixel per CSS px (less for soft effects
and on high-DPI screens). An effect may cap its frame rate (`EffectDef.fps`): the fog redraws at
most 30 times a second, because every canvas change makes the browser recomposite (Firefox:
redraw) the whole table, and its slow drift looks the same at half the frames (positions follow
the elapsed time, not the frame count). The other effects draw every frame. The animation loop
stops for "none" and while the tab is hidden. With
`prefers-reduced-motion`, the device's "reduce effects" setting or the table effect's switch (both
in the Performance tab) it draws one still frame. Lightning comes as at most two pulses followed by
at least four dark seconds, so never more than three flashes in a second.

The ocean effects (`water.js`) paint the sea itself: the tint is the water (nearly opaque below
the objects, a veil above them, see `EffectDef.tint`'s layer argument), and the surface is a few
small tileable textures computed once (swell bands, a caustic web) filled as sliding patterns.
They follow the camera's offset and zoom (`EffectView.zoom`), so panning moves over the sea;
glints, foam, wind streaks and the storm's passing showers are sprites on top.

`wonders.js` holds the aurora (curtains of pre-rendered rays whose lower edges sway and whose
bright patches travel along them, over a night veil), cherry blossoms (notched petals and a few
whole blossoms tumbling on gusts, far ones smaller and fainter), under water (swaying light shafts,
streams of rising bubbles and drifting specks in a blue-green veil), the arcane vortex (sparks with
short trails spiralling into wandering centres above slowly turning rune rings) and the
holographic grid (a hexagon lattice anchored to the table like the ocean, a scan line sweeping
down and lighting the cells it passes, rising data motes). The aurora shows more curtains at a
higher intensity, the vortex more centres on a larger view and at a higher intensity.

`node apps/table/tools/effects_perf.mjs` measures every effect in the dev harness on 1920x1080
and 390x844, at DPR 1 and 2, with about 100 objects and a panning camera. It reports frame times,
the effect's drawing time and script time per frame. `--gpu` uses the system's GPU instead of
SwiftShader; `--kinds` and `--viewports` limit the run.

## Player permissions

The settings dialog's "Players" tab (GM only) says what players may do. It is stored as
`Table.settings["player_permissions"]` (`permissions.py`), sent complete in the table dict as
`player_permissions` and copied with the table.
- **Kinds:** measures, notes, paths and dice each have a "may create" switch and one switch per
  property (a note's text, style, font, size, colour (a paper's colour and a text label's ink),
  alignment; a path's shape, style, colour,
  width, markers, label, motion, ...; a die's value, which also allows `die.set` and `die.roll`,
  and its skin). In `player_permissions` a kind is `{create, <property>...}`, the dice as
  `die: {create, value, skin}`.
- **Properties:** each switch guards data keys, and for text and labels the name, of the objects
  a player controls: what they create and what the GM gives them.
- **Pings** can be switched off.
- **Everyone may edit** (`edit_all`, default off): players move, change (`name`, `data`, `z`),
  copy and delete every object they see, and create every kind, past the switches above (which
  the dialog greys out). `hidden`, `locked`, `layer` and `controlled_by` stay the GM's, locked
  objects stay locked, a player's new token links no campaign source (that would reveal hidden
  NPCs and foes), and uploads, adding plot or world material and turning an image into a
  battlemap stay with the GM. What a player creates or copies is theirs; objects with an uploaded
  file are copied by the GM only, so players can't multiply what the table stores.
- **Defaults** are what players could always do: measures, restyling the paths they control,
  pings; nothing on notes. Dice are on: players place them, set and roll the ones they control
  and change their skin. With `die.create` and `die.value` off they neither place nor set nor
  roll dice. Tables saved before dice existed read the dice defaults, as for any missing part.

The consumer enforces it with `permissions.check_create` and `check_update`. It reads the
permissions from the database for each check, because a player's socket holds the table from when
it connected.
- On create, a guarded value must be the kind's default (drawing the shape is free).
- On update, it must stay as stored. The update check compares the merged data, so a client may
  send partial or whole data.
- Players may delete their notes, paths and dice while they may create them, as they always
  could their measures.
- A new die's defaults depend on it (its highest value, the creator's skin), so the consumer
  passes them to `check_create`; its sides are free, like a drawn shape.
- A drag preview's permission check is cached per socket for `PREVIEW_CACHE_SECONDS`, so after
  the GM switches `edit_all` a player's previews may follow up to that late; the final
  `object.update` reads it afresh.

Moving, resizing and rotating controlled objects is always allowed. Uploads, battlemaps, tokens and
props stay GM only and are listed as such.

On the client, `permissions.js` mirrors the server's switches, and `access.js` asks them (see
"Access" under "Client").
- `Access.may(kind, what)` gates the add menu, the measure and path bars and note text editing,
  `Access.mayPing` the pings.
- For notes they control, players get the Inspector with only the allowed look controls; while
  they edit everything, the whole Inspector without visibility, lock, layer and controllers, the
  battlemap grid panel, and delete in the context menu.
- `GmActions.setNoteLook` and `Access.allowedLook()` drop look keys the player may not set.
- Everything follows `table.updated` live.

## Presence

The dots next to the connection status in the HUD bar show who is at the table right now: the
GM, players and viewers in their user colour, visitors without an account in grey. Hovering,
focusing or tapping them opens a list with name, role, latency and "(you)" (`PresenceDots.js`).
- **Server** (`presence.py`): one entry per socket in the cache (`table-presence-<id>`, changed
  under a short `cache.add` lock), so it would hold with several websocket processes. Sockets join
  in `connect` and leave in `disconnect`. An entry without a heartbeat for `STALE_SECONDS` (a
  process died without a disconnect) is dropped by the next change.
- **Messages:** `state.presence` and `presence` `{people}` (to the GM and players groups, viewers
  included) carry the list grouped by person: `key` (`u<id>`, a random `a…` per visitor socket),
  `user_id`, `name`, `role`, `color` (a viewer's chosen one, else null: the members' colours are
  in the `looks`), `rtt` (best of their sockets) and `count` (open tabs). `state.me.presence_key` names the own entry.
- **Latency:** `SyncClient` sends `presence.ping` every 15 s while the tab is visible (a minute
  while hidden, the second one after 6 s) and gets `presence.pong` at once; it smooths the round
  trip and reports it with the next ping. The server drops pings closer than 5 s and broadcasts
  only when the latency changes noticeably (another band, or more than 20 % and 10 ms). Bands:
  good below 150 ms, fair below 400 ms, poor above.
- Offline (`OfflineSync`) and while the connection is lost the dots are hidden. Test sockets skip
  `presence` messages unless `keep_presence` is set (`tests/utils.py`).

## Start view

Where the camera starts when someone opens the table, like a photo the GM takes:

- **Stored as centre and zoom.** `start_view` is the world point in the middle of the screen
  plus the camera scale, not a rectangle, so every screen size shows the same spot at the same
  zoom (`Table.goToStartView` turns it into a rectangle of the viewport's size for
  `Camera.flyTo`, which also clamps the zoom). A broken stored value reads as null.
- **Setting it** (GM only, in the HUD's saved views popup, `SavedViewsMenu`): without a start
  view the popup's top row offers "Use this view as the start view", which sends the current
  centre and zoom (`Table.currentView`) as `table.update` `{start_view}` in one click. With one,
  the row shows "Start view" ("Start view: <name>" when it sits exactly on one of the GM's saved
  views), a camera button that replaces it with the view on screen, and × that removes it
  (`start_view: null`, a second press confirms). Each saved view's star makes that view the start
  view (faint until pointed at, lit on the start view). A toast confirms. Setting it moves
  nobody's camera: `table.updated` only updates the stored view. To show players a place right
  away, use "pull players here". The consumer refuses `table.update` from players.
- **Opening.** On the first `state`, everyone (GM and players) starts at the start view, and
  at "show everything" (`fitAll`) without one. Reconnects keep the current camera.
- **Going back.** The popup's start row flies there for everyone (players see only that, or a
  muted "No start view" line); viewers' viewfinder button jumps there directly. Home and the zoom
  percentage still show everything.

## Image showcase

The GM shows a character's, NPC's or foe's whole image large to everyone: from a token's
right-click menu ("Show image to everyone") or the image button next to a source in the token
picker.

- The client only names `character_id`, `character_foe_id` or `foe_id` (a plot foe). The consumer looks it up with
  `sources.resolve_source` inside the table's campaign and sends `sources.showcase()`:
  `{key, kind, name, image_url}`. `image_url` is a thumbnail of the whole, uncropped image (at
  most 1600 px, never enlarged), or null: then the client shows a card with the first letter
  and the name. A URL from the client is never used.
- The current showcase is kept in the cache (`table:<id>:showcase`, 12 h timeout), so it reaches
  everyone who connects or reconnects through `state`. It doesn't need to survive a cache flush.
  `key` is new for every showcase.
- **From the campaign page:** "Show to players" in the sidebar of an NPC, handout, location or
  plot foe (`apps.campaigns.consumers.DiceConsumer.show_plot_item`, GM only, the item must
  belong to the campaign's plot) also shows the image in the showcase of every table of the
  campaign (`protocol.show_on_campaign_tables`). The kinds are `npc`, `plot_foe`, `handout` and
  `location`, and no table object is needed. A campaign without a table just skips it. There
  is no "hide" on the campaign side: the table's GM hides it as usual.
- Client (`Showcase.js`): fades in over 600 ms once the image is decoded (instant with
  reduced motion). A new showcase crossfades over the old one. Everyone can close it for
  themselves (button, Escape or a click beside the image); the same showcase then stays closed
  until the GM shows another one. Only the GM gets "Hide for everyone" (`showcase.hide`).

## Modes

Every table page is in one of the modes below. The server decides the mode from the URL and the
user, the page names it, and the client gets it as a role of its access object (with a lock or a
seal where the mode has one). The sections after this one hold the details: "Permissions",
"Master tables", "Preview", "Sandbox", and "Access" under "Client".

| Mode | URL | Who | What they see and may do | How the page names it | Access object |
|---|---|---|---|---|---|
| Sandbox | `/table/try/`, `?as=player` | everyone | a demo scene with every tool, as its GM or its player; nothing is saved | bar: "← <brand>", "Sandbox: nothing is saved"; the HUD's status reads "Sandbox" | `gm` or `player` |
| Preview | `/table/<id>/preview/` | whoever may read the plot's chronicle (`Table.may_preview`) | a master plot's table as it was when the page loaded, read-only; hidden content as silhouettes and sealed pins until "Show spoilers" | bar: "← <plot>", "Preview: read-only, nothing you do is saved", "Show spoilers" / "Hide spoilers"; the HUD's status reads "Preview" | `preview`, sealed until the spoilers show |
| Watch | `/table/<id>/` of a world viewable campaign | everyone but its GM and players | what the players see, live, read-only | back link "← <campaign>"; HUD badge "View only" | `viewer` |
| Play | `/table/<id>/` of a campaign | its GM and players | the GM everything; players what they control, as "Player permissions" says | back link "← <campaign>"; no label, this is the table | `gm` or `player` |
| Master, locked | `/curators_desk/plots/<plot id>/table/<id>/` | staff | everything the GM sees, live, read-only | back links "← <plot>" and "Preview"; card "Editing is locked" with "Unlock editing" | `gm`, locked |
| Master, unlocked | the same page after "Unlock editing" | staff | everything, with every GM tool | the same back links; warning pill "Editing master table" with "Lock again" | `gm` |
| No access | `/table/<id>/` of an "only participants" campaign, or of a master one may not preview | everyone else | nothing of the table | dialog "No access to this table" | `denied` |

**Ways between them.**

- A plot's chronicle (`world:chronicle`, `plots:library_plot`) leads everyone, staff included,
  to the preview ("Preview the table"), never to the table that is edited.
- The preview leads staff on with "Open master table" (to the curators desk address); the
  master table leads to the preview with "Preview". The preview's back link always leads to the
  chronicle the visitor came from, or else to the plot's chronicle or library page, never to the
  master table; the master table's back link leads to the plot on the curators desk.
- `/table/<id>/` of a master plot's table is no page of its own: it redirects staff to the
  curators desk address and whoever may preview to the preview (`TableDetailView.elsewhere`).
  The desk's plot list, plot page and "Create master table" lead to the desk address.
- Unlocking and locking a master table, and showing and hiding the preview's spoilers, happen on
  the page without a reload. Neither is stored: a reload starts locked, and sealed.

**How the parts fit together.**

1. **The server decides who gets what.** `Table.role_for(user)` gives `gm`, `player`, `viewer`
   or `denied` for the live pages and the socket; on a master plot's table it knows only `gm`
   (staff) and `denied`. `Table.may_preview(user)` opens the preview. Hidden content never
   reaches a player or viewer; the preview's snapshot carries it on purpose, as the chronicle's
   spoilers do.
2. **The page says so in its config.** A live page has `config.me.role`, and `config.me.locked`
   for the GM of a master table. Sandbox and preview pages have no socket, no CSRF token and no
   endpoint that writes: whatever their clients do stays in the browser.
3. **Each kind of page has its sync.** `SyncClient` talks to the socket; `SandboxSync` plays the
   server in the browser; `PreviewSync` answers once with the snapshot and decides which objects
   the client holds (anonymous `veil` objects in place of hidden ones while sealed).
4. **One access object answers every question of the client** (`js/access.js`): the role, plus
   `locked` (master tables, `MasterLock`) and `sealed` (the preview, `SpoilerSwitch`), give
   `seesHidden`, `readOnly`, `mayManage` and the per-object answers. `Table._applyAccess` puts
   them on the HUD, the tools and the objects whenever they change.
5. **Read-only is one behaviour** for Watch, Preview and a locked master table: every press
   pans, nothing selects or opens a menu, the Add button, ruler and Inspector are gone, and the
   saved views popup only navigates (a viewer has none: the button goes to the start view).
   They differ in what they show: a viewer what players see, a locked master table everything,
   the preview everything behind its seal.
6. **Each mode's own chrome says where one is**: the bar of sandbox and preview
   (`templates/table/_bar_lead.html`), the lock's card and pill (`js/MasterLock.js`), the HUD's
   "View only" badge, the access dialog (`js/AccessDialog.js`). A campaign's table for its GM
   and players has none.

## Permissions

- **Roles.** `Table.role_for(user)` is `gm`, `player`, `viewer` or `denied` (a master plot's
  table: `gm` or `denied`, see "Master tables"). The preview page gives its client a fifth,
  `preview`, which no socket ever has (see "Preview").
  **GM** is `campaign.may_edit(user)`, which means the campaign's creator. **Player** is
  `campaign.is_player(user)`, which means the user owns a PC in the campaign. **Viewer** is
  anyone else, logged in or not, when the campaign is world viewable
  (`Campaign.visibility == "public"`, the default); with "only participants" they are
  **denied**. The role is decided at connect; membership is re-checked (see below). The GM
  may change every field of every object.
- **Viewers** join the players group and so see exactly what players see, live. Every message
  a viewer sends is answered with "viewers cannot change the table" and changes nothing. The
  table page gives the client its role in `config.me.role` (and `me.login_url` for anonymous
  users); a denied user gets the page with status 403 and a config without any table details.
  The table list follows `campaign.may_view`; the "open" endpoint opens the newest table for
  viewers but never creates one. The GM endpoints (sources, props, plot, uploads, panels)
  stay closed to viewers.
- **Denied sockets** are accepted and closed at once with code 4403 (`CLOSE_DENIED`), so the
  browser sees the code instead of a failed handshake.
- **A player may update or preview an object** only when it is not hidden, not locked, and the
  player controls it. A player controls an object if they are in `controlled_by` or own the
  token's `character`. They may change transform fields only. To a player, a hidden object is
  the same "unknown object" as an id that doesn't exist.
- **Create and delete** are GM only. Deleting a hidden object is announced to the GM group only.
- **Membership re-check.** The GM role is fixed at connect (the GM is the campaign's creator).
  A player's membership is checked again before every message they send and every broadcast
  (`table_message`) their socket would forward, throttled to one query per
  `MEMBERSHIP_CHECK_SECONDS` (10 s). If the player has left the campaign, the event is dropped,
  they get "not a member of this campaign" and the socket closes; a `removed` flag drops
  everything that arrives before the disconnect. So a removed player sees at most 10 s of
  further changes. The close code is 4403 when the campaign is "only participants" and an
  ordinary close otherwise, so a former player of a world viewable campaign reconnects as a
  viewer. A viewer's socket is re-checked the same way against the campaign's visibility and
  closed with 4403 once it is "only participants".

### Master tables

A master plot (`Plot.objects.templates()`) may carry a table: mastering copies the campaign's
table onto it, or staff create an empty one (`table:create_master_table`). Staff open it like a
campaign table to prepare it for adopting campaigns (`clone_plot_table`):

- `role_for` is `gm` for `plot.may_edit(user)` (staff) and `denied` for everyone else, on the
  page, the GM endpoints and the socket (`TableQuerySet.openable()` lets both open it). A master
  table has no viewers: who may read the plot gets a snapshot instead (see "Preview").
- Staff edit it at `/curators_desk/plots/<plot id>/table/<id>/` (`curators_desk:master_table`,
  `curators_desk.views.MasterTableView`), so the address says where they are. That view is
  `TableDetailView` with another way to find the table (`get_table`: 404 unless it is that
  master plot's) behind the desk's `staff_member_required`; the socket and every endpoint stay
  under `/table/<id>/…`. `views.master_table_url(table)` is the one place that builds the address
  (the desk's lists, `MasterTableCreateView`, the preview's "Open master table").
- `/table/<id>/` shows no master table. `TableDetailView.elsewhere()` redirects staff to the desk
  address and whoever `may_preview` to the preview; everyone else gets the denied page (403),
  which says nothing about the plot and leads to the plot library
  (`views.master_denied_labels`). `Table.get_absolute_url()` stays `/table/<id>/` for master
  tables too, so links that don't know the reader (the MCP documents) lead to the right page
  for them.
- **It opens locked.** Every change is written to the master plot that campaigns adopt, so staff
  see everything and change nothing until they unlock it (`js/MasterLock.js`,
  `css/masterlock.css`; "Access" under "Client" says what a locked table still does). The lock
  is the client's: staff have the right to edit, and the server checks roles as before.
  - **From the page load on.** The page says so (`config.me.locked`, set for the GM of a master
    table), before the socket's first state: in that moment the user would count as a player
    without id, who may add measures by default. The first state's `table.master` confirms the
    lock, and wins should the two ever disagree. The create paths (`addNote`, `_createMeasure`,
    `openPicker`, the path entry, the marker tool, GM info) ask the access object themselves, so
    a direct call creates nothing either.
  - **Card and pill.** A card in the top right corner (lock sigil, warning colour, never over
    the middle of the map) is titled "Editing is locked", says "This is a master plot table. All
    changes are written to the master plot that campaigns adopt." and has the button "Unlock
    editing". Unlocked, a warning pill "Editing master table" with "Lock again" stays in its
    place for as long as editing is on. The card shares its markup with the access dialog
    (`AccessDialog.noticePanel`).
  - **Nothing is stored**: a reload locks again, a reconnect keeps what the user chose.
  - **Keyboard and screen readers.** The focus moves to the button that takes the pressed one's
    place, and the corner is a polite live region. Its element is the root's first child, so in
    the tab order its button follows the back links, before the table and the HUD.
  - **Beside a GM info card** (desktop widths) the lock card folds to one row, title and button:
    GM info cards never start above 56 px, and the row and the pill end above that, with 44 px
    touch targets too.
- The page's back link is "← <plot name>" to the plot's editor on the curators desk
  (`curators_desk:master_plot`, the desk itself while that URL is missing), with "Preview" beside
  it: the table's preview (`table:preview`, `TableDetailView.preview_url`, context
  `preview_url`). It carries no `?back=`: the preview's back link leads to the chronicle as for
  every visitor, and "Open master table" there is the way back.
- The table has no players: `players`, `my_characters` and `controlled_by` stay empty, and
  `state.table.master` is true, so the client hides the Players settings, "Bring players' view here",
  the showcase and the combat menu. The socket refuses `combat.*` and `view.pull`.
- The token picker offers the plot's NPCs (`plot.plot_npc_set`) and plot foes, the world picker
  the foes of its world, epoch and extensions; the adventure picker shows the plot itself. A
  foe panel has no dice there (there is no campaign to roll through).
- Tokens of master tables keep their own health (`signals._tokens_of`).

The client mirrors these rules only to hide controls the server would refuse. Players never get
the `data` editors, the inspector or the map panel.

## Preview

`/table/<id>/preview/` (`table:preview`, `preview.TablePreviewView`) shows a master plot's table
to whoever may read the plot's chronicle, without a seat at the table:

- **Who.** `Table.may_preview(user)`: the table is a master's and the plot is in
  `Plot.objects.available_to(user)`, the rule of the library and chronicle pages. So a published
  plot's table is everyone's (anonymous visitors too) in a world they may view, a draft's is
  staff's and its owner's. Campaign tables have no preview. What one may not preview is a 404,
  like the chronicle page of that plot.
- **A snapshot, nothing live.** `preview.preview_config` puts the table into the page as its GM
  would receive it in `state` (`TableObject.objects.for_state()`, shared with the consumer):
  every object, hidden and fogged ones and GM info included, with their flags and the maps'
  explored fog, the props and looks, and the visitor's own saved views. That is on purpose: the
  chronicle's spoilers are for every visitor (`chronicle.may_see_spoilers`), and so is the table
  behind them. `me` is `{user_id: null, is_gm: false, role: "preview"}`: nobody at the table.
  `gm_user_ids` names the staff who placed markers on the table (`preview.gm_user_ids`), so
  the saved views popup lists their markers under "Game master", as the master table does for
  each of them.
- **Nothing a visitor does reaches the server.** Like the sandbox, the config has no `ws_url`
  and no CSRF token, and no endpoint that changes anything; the socket refuses everyone but
  staff on a master table anyway. Its one endpoint reads: `portrait_url`
  (`table:preview_portrait`, `GET /table/<id>/preview/portrait/<token id>/`,
  `preview.TablePreviewPortraitView`) answers `{image_url}` for every token of the table, hidden
  ones too, to whoever may preview it; `TablePortraitView` keeps answering the table's members
  only. It is asked when a portrait opens: rendering the whole image of every token into the
  snapshot held up the page.
- **Spoilers are off by default**, on every page load (user decision, 2026-11-14; nothing is
  stored). Off, a visitor sees that the game master hid something and where, not what: every
  hidden or fogged object is a *silhouette*, GM info a *sealed pin*, fog of war is opaque. On,
  the table shows as its GM sees it: hidden objects dimmed with their badges, fog half
  transparent, GM info pins that open read-only cards, portraits of hidden tokens.
- **The client** (`static/table/js/preview/`, entry `main.js` on `bootstrap.js`, role
  `"preview"`):
  - `PreviewSync` is the page's whole server: it answers `connect` with the snapshot, changes
    nothing (every mutating call of the `Sync` interface is a no-op or refused), and decides
    which objects the client has. `veil.js` is the rule: `isSecret` (hidden, fogged or GM
    info) and `veilOf`, which keeps an object's id, box, rotation, z and layer and drops
    everything else. Without spoilers the client gets a `veil` object in place of each secret
    one, so no list, search, tooltip, marker entry, 3D prop or media element can show or read
    out what it is: the data is not on the table. `setSpoilers` swaps them with one
    `object.upserted` each (the store replaces an object whose kind changes).
  - `VeilObject` (kind `veil`, added with `registry.registerKind` on this page alone) draws
    the silhouette: a dashed outline of the box (an SVG stroke with `non-scaling-stroke`, so it
    keeps its width on screen) with a closed eye, the same for every kind; `data.sealed` (GM
    info) is a dashed pin with a lock on the GM info pin's row, so it keeps its size on screen.
    No name, title or badge, no pointer input, and `aria-hidden`: a table can hold a hundred of
    them, so the hint counts them once instead ("Hidden elements: 141."). Its look is all in
    `css/preview.css` ("Silhouettes"; `--veil-ink`, `--veil-sigil` and `--veil-fill` are its
    strength).
  - `SpoilerSwitch` is the bar's button. The seal has two halves that change together:
    `Access.setSealed` (what the client may show: fog, GM info, the GM search, `sees()`) and
    `PreviewSync.setSpoilers` (which objects it has). Revealing opens the seal first, sealing
    takes the objects away first, and closes what shows hidden content: the GM info card goes
    with the seal (`GmInfos.applyAccess`), and the switch itself closes a hidden token's open
    portrait (it gets the table's `showcase`; `PreviewSync.showsSecretPortrait` says whether
    the portrait asked for last is a hidden token's). A visible token's portrait stays open.
    The focus stays on the switch. A table with nothing hidden has no switch.
  - The HUD's "Offline" status reads "Preview" (the page passes that label for
    `status.offline`). Navigation is the read-only table's: pan, zoom, the saved views popup
    (start view, the visitor's own views, visible markers) without saving.
  - `test_sandbox.OfflinePagesImportMapTest` checks that everything the preview imports is in
    the import map; `tests/js/test_preview.mjs` covers `veil.js`, `PreviewSync` and the switch.
- **The bar** (`templates/table/preview.html`, the sandbox bar's markup and `css/sandbox.css`,
  plus `css/preview.css`): "← plot name", "Preview: read-only, nothing you do is saved", a
  hint ("Hidden elements: 141. Dashed outlines and sealed pins are game master material.",
  `[data-preview-hint]` with the count in `[data-preview-count]`),
  the spoiler switch (`button[data-preview-spoilers]`, `aria-pressed`, labels in
  `data-label-show` and `data-label-hide`, text in `[data-preview-spoilers-label]`) and, for who
  `plot.may_edit`, "Open master table" to the curators desk. Hint and switch are rendered
  `hidden`; the client shows them if the table holds anything hidden, and the hint only while
  spoilers are off. The bar keeps one row at every width: up to 1400 px the hint is out of sight
  (still the switch's description, and the table says it once as a toast; the preview's toasts
  sit above the HUD bar at every width, so this one covers none of it), below 860 px the
  badge shows "Preview" alone, on a phone the staff link shows its icon. Both bars start with
  `templates/table/_bar_lead.html` (way back and mode badge).
- **The way back.** The chronicle pages link here with `?back=<their own path>`:
  `chronicle.chronicle_context` builds each table's `preview_url` from the page's path, and
  `preview.local_path` accepts only a path of this site (`url_has_allowed_host_and_scheme`).
  Without it `preview.chronicle_url` picks the world's chronicle page if the plot is one of a
  world the user may view, else the library page.
- The page is `noindex`: the chronicle is the page to find.

## Sandbox

"Try the table" (`/table/try/`, `table:sandbox`, `sandbox.TableSandboxView`) lets anyone,
logged in or not, play a demo scene without an account. It runs entirely in the browser:

- **Nothing reaches the server.** The page config has no endpoint URLs, no `ws_url` and no
  CSRF token (the view never calls `get_token`). `static/table/js/sandbox/main.js` runs the
  real client on `SandboxSync`, which extends `OfflineSync`, so it acts like the dev harness
  (and picks up whatever OfflineSync learns). Dropped images become object URLs. The dev
  harness itself (`dev.html`, `js/dev/`) never ships, so the sandbox has its own modules.
  `test_sandbox` checks that every module the sandbox imports is in the import map.
- **The scene is built in Python** (`sandbox.scene`), so its texts go through gettext. It is
  one game master's desk with three areas, left to right, and uses every kind of object the
  client has without a server:
  - *The note* "Try this" (the player view gets its own list, "You are a player now").
  - *The battlemap* of an abandoned outpost (`static/table/sandbox/battlemap.jpg`, rendered
    from `battlemap.svg`, our own work): locked, gridded, with fog of war (`OfflineSync`
    explores it around the heroes, who are `character` sources). On it: three heroes in the
    doorway, each in one of the brand's token frames, with their companion (a `pet` source,
    one more foe of the brand tamed, else a hound); three foes, the last one hidden; two
    candles on the altar and a light on the table (the procedural props; an electric lamp on
    Nexus); a measure in each shape (circle, line, a hidden cone, rect); two paths (claw
    tracks, and the hidden round a foe walks, dashed with an arrow and the "march" motion);
    an effect marker (a campfire); GM info (a section heading the map and two entries), a
    navigation marker at the gate and two dice below the heroes (the player's d6 in the
    visitor's dice skin, the GM's d20).
  - *The road* right of it: the travel map (`region.jpg`, generated art, an image in the
    "wood" frame) with the route (a path in the "route" style, with a label) and two
    navigation markers; below it a letter and a wanted poster (notes in their
    papers), the wanted foe's portrait (an image in the "polaroid" frame, if the foe has a
    picture) and the music.
  - What lies where is at the top of `sandbox.py`. The travel map's route and places are
    fractions of the picture (`REGION_ROUTE`, `REGION_VILLAGE`, `REGION_OUTPOST`), so another
    picture needs only the file and those values.
  - The table itself has the brand's cloth pattern (`BRAND_LOOKS`) and two saved views
    ("Battlemap", "Travel map"); `SandboxSync` takes them as `savedViews`.
  - Few things move on their own: the fog, the campfire, the patrol's marching dashes, the
    markers and the heroes' token frames. The table has no animated effect (the note invites
    to pick one in the settings), and the route stands still. A small screen (at most 700 px
    wide or 500 px high) gets less still: `main.js` leaves out what `views.small_without`
    names (the campfire and the gate's marker, both beside the heroes) and gives the heroes
    the plain token frame. The 3D props' layer redraws every frame for the candles' flicker,
    and everything that animates near it is painted again with it, which a phone pays for in
    frames; the stepped "march" motion is the one that costs almost nothing.
  - There is no video object: no clip is bundled.
  - The heroes start with a 6-cell range, so the first view has most of the hall explored,
    with a foe and a light in it; the side room's foe waits in the fog. Note `html` is
    rendered on the server like a real note's. The heroes are random
    `may_appear_on_start_page` characters with a portrait, scoped like the index page (a
    world brand's own, all of them on PhaseSix). The foes are random foes of the brand's
    world (`Foe.objects.for_world`), or of the core extensions on PhaseSix (`for_world(None)`
    has no world to read), without homebrew and with images first. Fallback heroes and foes
    fill up what is missing. Ids are synthetic, so no token links a real character or foe.
    The view only reads; it never creates a table or an object.
- **Foes in the sandbox.** The sandbox has no adventure and no world foes, so "From adventure"
  says "This campaign has no adventure." and the world picker's Foes tab is empty (its filters
  show and work on nothing). There are no foe or pet panels (no panel URLs), so protection is
  out of reach there. `OfflineSync` still emulates all of it for the dev harness, so the
  sandbox gets it once its scene has a plot: `addSceneFoe` places tokens like the server
  (numbered, full health, free cells around the drop point, GM only, 1 to 99) and
  `fetchWorldFoes` filters by role and tier (`tests/js/test_scene_foes.mjs`).
  - `test_sandbox` checks the scene against the server's registries (path styles, markers,
    note papers, image frames, token frames, patterns, effects), so it holds nothing a real
    table would refuse.
- **Music.** `static/table/sandbox/yavonian-folk-music.mp3` (3:05, a copy of the source file)
  is an audio object below the travel map, stopped until the visitor starts it (media objects
  load their metadata only until they play, so the page does not fetch the file). Its card
  names it "Yavonian Folk Music (efka)", a small note under it is its caption, and the
  settings' Credits tab lists it: `config.credits` goes to `props/credits.js` `addCredits`,
  a list any page can fill for what it credits besides its props.
- **Roles.** The visitor is the GM (user 1) with every tool. `?as=player` shows the scene as
  the player (user 2) who controls the heroes: hidden objects are left out, as the consumer
  would.
- **Settings stay local.** `DicePanel` and `LooksPanel` take an empty `url` as "local only":
  a change applies to the page and is stored nowhere (no fetch). The initial values are the
  logged-in user's saved preferences, else the defaults. `SandboxSync` puts the Dice settings
  on every roll, the combat tracker's initiative included. The HUD's "Offline" status reads
  "Sandbox": the page passes that label for `status.offline`.
- **The sandbox bar** (`templates/table/sandbox.html`, `static/table/css/sandbox.css`):
  back to the brand, "Sandbox: nothing is saved", Game master / Player, Roll dice
  (`SandboxSync.rollDice`: 4d6 like the campaign roller, on the selected token), Reset (reloads
  the page, which is a fresh scene) and "Sign up to play for real", or "Start a campaign" when
  logged in. The table root starts below the bar, which has two rows below 860 px. The page
  includes `shared/opengraph.html`.
- **The first view** is the note and the battlemap as large as they fit, with a strip of the
  travel map at the right edge (`config.views.landscape`, a world box; `main.js` turns it into
  the start view): showing everything would make the whole desk small. A portrait screen
  starts on the heroes' corner of the hall at about life size, with the note right below the
  map and its beginning in view (`views.portrait`, `views.portrait_objects`,
  `PORTRAIT_CORNER`): fitting the whole map there would shrink everything to a quarter. A
  phone held sideways (a small screen in landscape) starts on the heroes' rows with the top
  of the note beside them (`views.small_landscape`, `views.small_landscape_objects`). The
  rest is a pan, a saved view or a marker away.

## Brand look

The table pages (`table_detail.html`, `sandbox.html`, `preview.html`) don't extend `base.html` and load no site
theme. They pick up the brand like the rest of the site, by the domain: `brand.table_brand(request)`
maps `request.world.scss_file` to `phasesix`, `nexus` or `tirakan` (PhaseSix without a world).
The views pass it as `table_brand`, and the page sets it as `<html data-table-brand>`.

- **Brand layer** (`templates/table/_brand_css.html`, in `{% compress css %}` like `base.html`):
  the brand's fonts (Noto Sans, plus Oxanium for Nexus or Morris Roman for Tirakan) and
  `theme/table_<brand>.scss`. That file imports the brand's palette (`_palette_<brand>.scss`, the
  same variables the site theme `<brand>.scss` imports) and `_table_brand.scss`. It outputs only
  Bootstrap's CSS variables (`_root.scss`: no reboot, no components, no utilities), about 6 KB, so
  the table's own elements keep their styles. It also adds the table tokens Bootstrap has no
  variable for: `--table-heading-font`, `--table-heading-weight`, `--table-radius(-lg)`,
  `--table-cloth` (the empty table: the brand background lifted by 6 %) and
  `--table-brand-accent-text`. The last one is the primary, lightened in 10 % steps until it
  reaches 4.5:1 on the panels (Nexus' teal is too dark as text). A palette change therefore
  reaches the site and the table alike. Every SCSS change updates the build markers of the three
  `<brand>.scss` and `table_<brand>.scss` entrypoints.
- **Tokens** (`.table-root` in `table.css`): `--table-accent` = `--bs-primary`, `--table-accent-text`
  for accent-coloured text, `--table-text`, `--table-muted`, `--table-panel-rgb` =
  `--bs-tertiary-bg-rgb`, `--table-danger`. Semantic colours (`--bs-warning` for hidden badges,
  `--bs-danger`, `--bs-success`) come from the brand's palette too, so Nexus' danger is purple.
  Each token has a PhaseSix-like fallback for the standalone `dev.html`.
- **Brand-neutral:** the board stays the same in every brand: fog (`--table-fog-rgb` is fixed),
  object looks (notes, image and token frames), dice skins, player and cursor colours.
- **`css/brand.css`**, loaded after the table CSS, adds what tokens can't, keyed on
  `[data-table-brand]`, with flat selectors. Heading font: the real headings (GM info card and its
  Markdown headings, initiative prompt, marker picker, showcase name). The small uppercase labels
  (`.table-panel__title`, also the settings and access dialog titles, popup heads) keep the body
  font, except in Nexus (Oxanium reads well in small capitals). Nexus: the HUD bar and toasts lose
  their top-left and bottom-right corners, while menus and panels lose both left corners so their
  scrollbar keeps its ends. Where `corner-shape: bevel` is supported (Chromium) the corners are
  beveled, and border and box shadows follow. Elsewhere a `clip-path` cuts them, with the cut
  edges drawn as gradient lines, but without the shadows. The GM info card glows. Tirakan: asymmetric corners on the same elements, and one slim curved line in the
  GM info card's top-left corner. PhaseSix keeps the table's own shapes.

## Client (`static/table/`)

`js/main.js` reads `#table-config`, passes `labels` to `i18n.setLabels`, and starts a
`Table` with a `SyncClient`. Every file is `// @ts-check` with JSDoc types. Shared types live in
`js/types.js`, which exports nothing at runtime. Styles are in `css/table.css`.

Every page's entry module (`js/main.js`, `js/sandbox/main.js`, `js/preview/main.js`) starts
with `js/bootstrap.js`: `readPage()` returns the parsed `#table-config` (labels already
set) and the `#table-root` element, `startTable(root, table, config)` starts the table and, with
`config.debug`, exposes it as `#table-root.tableClient`. Between the two the entry builds its
sync and its `Table`.

### Access (`js/access.js`)

One object says what the local user sees and may do: `table.access`, which the store carries too
(`store.access`), so every panel that has the store can ask. No other module decides from
`me.is_gm` or a role; `is_gm` is left as data (who rolled, whose marker). The server checks
everything again.

| role | sees hidden content | changes |
|---|---|---|
| `gm` | yes | everything |
| `gm`, locked | yes | nothing |
| `preview` | yes; no while sealed | nothing |
| `player` | no | what they control, as "Player permissions" says |
| `viewer` | no | nothing |
| `denied` | no | nothing (the access dialog) |

- **Role.** From the page (`new Table(root, {role})`, `config.me.role`: "viewer", "preview" and
  "denied" decide on their own) and from the state's `me` (`is_gm`, or `me.role` "viewer" or
  "preview"). `access.role` is one of the six names above without the lock.
- **Seeing**: `seesHidden` (hidden and fogged objects with their hidden look, fog of war half
  transparent, GM info and its search) and `sees(object)`.
- **Seal.** `access.setSealed(true)` holds the GM content back from a role that would see it
  (`seesHidden` and `sees()` answer as for a player), `setSealed(false)` opens it again;
  `access.sealed` reads it. Only the preview page sets it: its spoiler switch (see "Preview").
- **Doing**: `readOnly` (a viewer, a preview, no access, or locked), `mayManage` (the GM,
  unlocked: table settings, uploads, GM info, hide/lock/layer, GM actions, the combat's
  controls), `editsAll` (a player under `edit_all`), and per object `mayEdit` (move, resize,
  rotate), `mayEditContent` (its `data`), `mayCopyOrDelete`, `mayCopy`, `maySelect`,
  `mayControl(token)` (combat), `mayOpenSheet` (`Table.canOpenCharacter` adds whether the page
  has that panel). `may(kind, what)` and `allowedLook(kind, look)` ask the player permissions;
  `mayPing`, `mayPlaceMarkers`, `hasViews` (the saved views popup: everyone but viewers) and
  `maySaveViews`. `isGm` says who the user is, locked or not (the GM's token frame, markers,
  view): never ask it before changing something.
- **Lock.** `access.setLocked(true)` makes any role read-only at once, `setLocked(false)` gives
  everything back, without a reload; `access.locked` reads it. A master plot's table sets it
  (`MasterLock`, see "Master tables"), and the dev harness (`dev.html?locked`, `?master`).
- **`change`.** `access.on("change", ...)` fires whenever an answer may differ: a state with
  another role or user, new player permissions (`table.updated`), `setLocked`, `deny()`. The
  store updates it (`access.update({me, permissions})`) before it applies a state's objects.
  `Table._applyAccess` puts the answers on the HUD, the tools, the panels and every object
  (`TableObject.setViewer({seesHidden, mayManage, canEdit, canEditContent})`), on every change
  and with every state, in both directions. A state applies it once, from its `state` event:
  the `change` it causes on the way is skipped (`store.applyingState`).
- **Read-only.** While `readOnly`, the root has `is-read-only`, every press pans (mouse and one
  finger; two fingers pinch), nothing selects, pings, measures or opens a menu, the Add button,
  ruler, character badge and box selection switch are gone, a drag, a drawn path or an open
  picker ends, and the settings keep the user's own tabs (Performance, and Dice and Appearance
  where the page has them). What stays is looking: pan and zoom, the saved views popup without
  saving, renaming or deleting (`SavedViewsMenu` `canSave`), portraits, and for who sees hidden
  content the GM info search and the pins, whose cards open without form, pencil and "Copy as
  note" (`GmInfoCard` `readOnly`). Each read-only mode says what it is in its own place: the
  "View only" badge, the preview's bar, the master table's lock card (see "Modes").
- **Backstops.** The gates keep every tool from changing anything, and three places hold if one
  didn't: `ObjectStore.patchLocal` and `GmActions` do nothing on a read-only table, and
  `SyncClient.setReadOnly` (called by the table with `access.readOnly`) drops every new
  outgoing message but the heartbeat and refuses the HTTP posts (upload, cloth, adventure and
  world additions) with "This table is read-only right now, so nothing was changed.". What was
  made before stays valid: previews waiting for their tick go out first (a drag the lock
  cancelled is cancelled before the sync closes, so everyone else sees the object back in
  place), and changes queued while offline stay queued and are sent on reconnect.
- Tests: `tests/js/test_access.mjs` asks the object itself, role by role, and locks and unlocks a
  table through `_applyAccess`; `tests/js/test_master_lock.mjs` the master table's card and pill
  and what the sync keeps and drops when the table is locked.

- **`Table`** builds the DOM (viewport, world, one element per layer) and wires the other parts
  together. It handles pointer input on the table (marquee selection on the empty table, pan;
  a right click on the empty table opens the GM's table menu) and the keyboard: Delete/Backspace
  deletes the selection (GM), Escape closes one thing (see below), Home fits everything into
  view, `+`/`-` zoom, M toggles the ruler, the arrows, WASD and hjkl pan, and over a die R rolls
  it and digits set it (`DiceKeys`, see "Dice on the table"). It also turns held presses into pings (a
  finger: double-taps into pings, long presses into the context menu) and handles
  `ping`/`view.pull` messages, which pass the store by.
  - *The Escape order* (`Table._onEscape`). One Escape closes one thing, the topmost and most
    transient first. Menus, pickers and popovers (context menu, Add, saved views, presence list,
    frame and path style pickers, prop credits, the GM info search) and the dialogs and the
    showcase take their Escape before the table sees it, and so do the GM info card and the
    character panel for an Escape pressed inside them (the panel's page posts it, see
    `CharacterPanel`). On the table, in this order: a handle drag, a running measurement, the
    ruler, "fit grid", the character panel, the selection, the GM info card. A selection of just
    the open card's pin came with opening it and does not count, so Escape closes that card
    first, as before. The card comes after the selection because it is meant to stay open beside
    the map while the GM selects and deselects tokens. Before, the panel's own listener and the
    table both acted on the same Escape (the panel closed and the selection cleared at once).
- **`Camera`** owns the world element's transform: `screen = world * scale + (x, y)`. It pans
  with the middle mouse button (anywhere on the table, over objects and handles too; the
  browser's middle-click autoscroll and paste are suppressed) or space + left drag, and zooms
  with the wheel around the cursor (scale clamped to 0.1–6, eased; ctrl+wheel pinch included).
  A wheel over something scrollable on the table (the path style picker) scrolls it instead
  (`insideScrollable`).
  The right button doesn't pan: it opens the context menus. It provides
  `screenToWorld`/`worldToScreen` and sets `--cam-scale` for zoom-independent line widths.
  Per frame it only writes compositor transforms and reads no layout (the viewport rectangle is
  cached and refreshed on resize). While it moves, the world has `.is-moving`
  (`will-change: transform`) and image frames `.is-camera-moving` (their animations pause).
  It settles 200 ms after the last change, but not while a zoom easing or fly runs and only
  when the next frame brought no change (on a slow machine a frame can outlast the 200 ms, and
  settling between two steps of one zoom made each step re-lay out and re-raster the table).
  When it settles (`settle` event; image effect canvases then take the new resolution), it writes
  `--cam-scale` into one style rule for just the elements that use it (`CAM_SCALE_SELECTOR`): on the
  viewport, every node of a busy table restyled at each settle. A new CSS rule that uses
  `--cam-scale` adds its element there. It also moves the background dot grid (`.table-dots`) by
  transform only. Zoomed out, the dots thin out with the scale (`dotLevels`, applied when the dot
  layer is re-anchored): the fine dots fade out between 16 and 8 px spacing on screen, and below 32
  px the coarse period doubles while the dots in between fade out, so the grid never turns into a
  dense mesh. `viewRect()` is the world rectangle in view, and `flyTo(rect)` animates there (see
  "Pings and bringing players here"). `pinch()` and `holdGesture()` serve the touch pinch.
- **`OffscreenObjects`** gives objects outside the view plus a margin (half the viewport, at
  least 300 px) `.table-object--offscreen`, which sets `content-visibility: hidden`: their
  content is neither styled nor painted, so their CSS animations cost nothing, yet those stay on
  their timeline and show in phase (path motions are locked to the server clock) when the
  object comes back. A CSS animation only starts when its element is styled, so an object is
  skipped only once its content went through a style pass: not in the frame it was added in, and
  a skipped object whose content changes (a re-render, another user's edit; a MutationObserver
  on the world sees it) is shown for one frame and then skipped again. Objects are skipped after
  the camera settled or an object changed, and shown again in the camera frame that brings them
  near. Paths and token frames rely on this instead of pausing themselves; image effects pause
  their canvases on their own (`ImageEffects`).
- **`TouchGestures`** runs two-finger pinch zoom and pan, and exports the touch slop and
  `touchTarget` (enlarged token hit area); see "Touch input".
- **`Cloth`** draws the table cloth image (see "Table settings"): `cover` stays put behind
  everything, `tile` follows the camera. Small tiles on screen get a veil in the image's
  average colour (from about 160 px down to 32 px of the shorter tile side, up to 85 %), so a
  zoomed-out table shows a calm cloth instead of a busy repeat.
- **`Pings`** (`Ping.js`) draws ping ripples and edge arrows in a screen-space layer of the
  overlay and keeps the local ping throttle.
- **`ObjectStore`** maps id → object instance. It applies server messages, keeps the last
  server-confirmed state per object so it can `revert(id)` on `error`, and holds back remote
  changes to objects the local user is dragging until release.
- **`SyncClient`** wraps the websocket. It reconnects with jittered exponential backoff, and every
  reconnect re-syncs from `state`. It throttles previews to about 20/s per object, and the final
  update is sent on pointer up. While the socket is down it queues the last merged patch per
  object, deletions and creations, and flushes them after the resync. Queued playback changes
  get a fresh `updated_at`. `fog.reset` and `battlemap.remove` are sent live only, like a
  showcase.
- **`OfflineSync`** has the same interface and works in memory. It answers asynchronously like
  the consumer (including the token sources) and powers `dev.html` and, as `SandboxSync`,
  the sandbox. It keeps the fog of war like the server (see "Fog of war"), with the shared
  `objects/fog.js`:
  - player characters' tokens explore, and it knows them from the token sources of kind
    `character` (the server: a character with a campaign; NPCs don't explore);
  - they explore when placed, moved (the capsule from the old centre when it was on the same
    map) or shown again by the GM (only where they stand);
  - fog that becomes active, a map created with fog on, or a range grown in cells explores
    around them;
  - copies explore nothing;
  - `fogReset` takes map-layer objects only, makes a fresh mask for the map's size and explores
    again, also while fog is off;
  - `removeBattlemap` takes the GM's battlemaps (`image` or `map`) to the bottom of the objects
    layer without `grid`, `fog` and mask, and refuses with the server's words;
  - the objects' `fogged` follows. As a player it leaves fogged objects out of `state` and sends
    `object.deleted`/`object.upserted` when they go into or come out of the fog.

  It encodes masks as zlib "stored" blocks (valid zlib, uncompressed), so it answers
  synchronously and in order.
- **`Selection`** is the set of selected ids, with a `change` event.
- **`Transformer`** draws selection frames and handles in screen space, so they keep their size
  at every zoom. It runs move, 8-handle resize (keeps the aspect ratio, also on the edge handles, which
  scale the other side around the centre line; Shift resizes freely) and rotate (Shift snaps to
  15°), with a 3 px drag threshold. It scales a battlemap's grid along with the image.
- **`StepArrows`** shows four 44 px arrow buttons around the one selected token on touch devices
  (the last pointer was not a mouse; at first `pointer: coarse`), if the user may move it and it
  is not hidden. A tap moves the token one cell of the battlemap under it (the table's default
  cell size off a map), snapped like a drag; holding repeats after 400 ms every 150 ms. Steps are
  previews while held and one `object.update` on release, so the server's permission check is
  the drag's. The arrows follow the token, stay inside the viewport and hide while panning
  (`.is-panning`), dragging (`body.is-transforming`) or while `suspend(true)` is in effect.
- **`Uploader`** turns Ctrl+V images and dropped files into `POST upload_url` at the world
  position of the cursor or the drop. Several dropped files are offset from each other.
- **`Hud`** is the minimal chrome: connection status, the Add menu (`AddMenu`, its entries in
  headed groups, `Table.ADD_GROUPS`; the GM's Tokens and Objects drawers live there), settings,
  ruler and zoom buttons, the sound hint and toast notifications. Snapping has no switch here:
  each battlemap's "Snap to grid" decides (see "Tokens on battlemaps"). The GM's "Bring players
  here" is in the right-click menu of the empty table. The bar never leaves the free part of the
  table: it is at most as wide as the room left of the open panel (from 761 px) or the window,
  its items keep their size and the presence dots (one per person, up to 8) give way first, cut
  off where they do not fit (the button's tooltip and list still name everyone). It is compact as
  on phones where the labelled bar (about 645 px for the GM in German with one dot, 610 for a
  player) has no room: from 577 to 1099 px beside the panel, up to 699 px without it. Compact,
  the status is its dot (the word its tooltip then), "Add" its "+", settings its gear; the words
  stay for screen readers. From 761 to 859 px even the compact bar (about 410 px) does not fit
  beside the panel and wraps into two rows; the dice log and the Inspector then keep 100 px above
  the bottom instead of 64 (`--table-hud-clear`). Up to 760 px it stays in place under the panel.
  On phones its buttons are slimmer and without gaps: the GM's bar fits 390 px; at 360 px its last
  button still runs about 7 px past the right edge.
- **`DiceLog`** is the campaign's roll history (`dice_log_url`, `dice.roll_history`, then live
  `dice.rolled`), opened with the HUD bar's dice button. A row shows the roller, time, header,
  the roll string, the dice and the total. Each die is one number, an exploded die its sum ("8",
  not "6 + 2"), as in the roll list of the character and campaign pages; the dice are coloured
  like the result card's chips (`diceResult.logDice`: fail, success, crit, megacrit), and an
  exploded die is underlined dotted with its throws as its tooltip and as visually hidden text
  for screen readers (" (6 + 2)"). Touch users see only the sum: a d6's sum tells its throws
  (8 can only be 6 + 2), as on the character page. Players see the same rows,
  also for a hidden token's roll. It sits at the bottom right of the free table, above the HUD
  bar, and keeps clear of the other right-hand chrome (`table.css`, "Dice log placement"):
  - beside the open character panel, like the Inspector;
  - with the Inspector shown too: left of it where both fit (from 820 px, with the panel from
    1240 px), else below it in its column, the Inspector shortened to leave the room;
  - where there is no room beside the panel (up to 760 px), at the bottom of the panel's
    column, the panel ending above it (and above the HUD bar); stepping aside for a roll is
    unchanged;
  - on phones without the panel the Inspector's bottom sheet sits on top of the log's, and with
    the map panel at the top too the Inspector stops 8 px below it.

  The Inspector ends 64 px above the bottom (`max-height: calc(100% - 128px)`), like the log,
  so it never covers the HUD bar's zoom buttons.
- **`PropLayer`** draws the 3D props (see "3D props"): one three.js canvas inside the world
  between the objects and the tokens layer, covering exactly the visible world rect, with an
  orthographic camera synced to `Camera`. Each prop's mesh follows its **`PropObject`** box (an
  invisible DOM box for hit-testing, selection, handles and the context menu; a prop the table
  doesn't know shows as a placeholder). Meshes are procedural (`props/candle.js`,
  `props/lamp.js`) or glTF (the vendored `GLTFLoader`, one load per URL, textures included),
  fitted into the box and leaning back a little so they read from above. A lit prop adds a
  point light and a light pool on the maps (a DOM element, `mix-blend-mode: screen`) of its
  radius in metres on the grid under it. It renders on demand; only while a flickering light is
  on screen does it run a loop (never with reduced motion / "reduce effects", the
  prop lights' Performance switch or a hidden page), with the device pixel ratio capped at 2.
  The flicker changes 12 times a second (`FLICKER_STEPS_PER_SECOND`, like the fog styles'
  steps), and nothing is drawn in the frames between: every frame cost the sandbox's three
  candles a full-screen 3D render (T24: idle on the GPU thread 373 → 163 ms/s, main thread
  160 → 77 ms/s, 1920×1080 @ 2, headless Chrome with the GPU). The pool's flicker is its
  glow's opacity (`--light-flicker` on `::before`), not the pool's own, whose fade for hidden
  props would otherwise restart on every step.
  three.js loads on the first prop only.
- **`PropPicker`** is the GM's Objects drawer (the token picker's place; a bottom sheet on
  phones): preview tiles (`preview_url`, else rendered by `PropLayer.thumbnail`), click to place
  in the middle of the view or drag onto the table, an ⓘ with the model's credit.
  `props/library.js` holds `state.props` for all of them; `props/credits.js` renders a credit,
  which everyone also gets from a prop's context menu and the settings' Credits tab.
- **`CharacterPanel`** is the fly-in on the right that embeds the compact character sheet or
  the GM's foe panel of a foe token (`table:foe_panel`, by the token's uuid) in an iframe. The
  foe panel (and a pet's, `table:pet_panel`, with the same blocks) leads with the token's health
  (`views.health_gauge`: one notch per point up to 30, the token bar's colour steps), then the
  strength, dexterity and mind tiles, initiative and the actions. The foe panel's attribute,
  initiative and action rolls go over the campaign socket with the token's id as `foe_token`
  (`dice.foe_token_of` checks it); a master plot's table has no campaign and shows no rolls.
  A pet's rolls, its attributes included, are made by the server (`PetRollView`, modes
  `initiative`, `strength`, `dexterity`, `mind`, and its actions); only initiative is stored
  for a pet in combat.
  `dice.rolled` names the token as `foe_token_id` (null for players while the token is
  hidden), so the dice land on that token. Two details:
  - When a `dice.rolled` for the character or foe it shows arrives while it covers more than
    60 % of the table (a phone), it slides aside to a 36 px handle (`stepAsideFor`), so the
    roller sees their token, the dice and the result card. It comes back when `DiceTray.roll`
    resolves (the card has faded), or at once from the handle.
  - Keys pressed in the iframe never reach the table's window. The embedded pages load
    `panel_embed.js`, which posts Escape to the parent (same origin; not while a modal,
    offcanvas or dropdown of the page is open). The panel accepts it only from its own frame
    and same origin, and replays it as a keydown on the iframe element, so the showcase's
    capture listener still closes first and the panel only on the next Escape. The panel's own
    listener closes it only for an Escape inside it (that replay, or its header's buttons) and
    marks it handled; an Escape on the table closes it in the table's Escape order.
- **Dice skins** (`diceSkins.js`, `dice.SKINS` on the server; the two lists must match) paint
  each face on a canvas, seeded per skin and value so every client sees the same die: a `paint`
  for the material, then a `numeral` (or, for pips skins, an optional `pipShape`). There are 52,
  each in a `family` (classic, gem, metal, nature, arcane, crafted, tech, seafaring). Faces are
  painted on the main thread when a skin is first needed, so keep painters cheap: the per-pixel ones
  (malachite, titanium) compute their smooth bands at half resolution and scale them up.
  `DicePanel` (settings → Dice) shows one family at a time,
  chosen with chips that carry counts, and opens on the family of the current skin. Its
  search looks through every family (names and family names, accents ignored) and shows the
  matches under their family's heading; an empty search goes back to the chosen family.
  Swatches are drawn when they scroll into view, and only the large picture of the hovered
  or checked skin uses WebGL.
- **Dice models** (`diceModels.js`) build a 3D die of every type (d4, d6, d8, d10, d12, d20) in
  every skin, for dice lying on the table; the tray's d6 is made of the same parts (`roundedBox`,
  `faceValues`, `skinMaterial`, `skinTexture`). `dieMesh(THREE, sides, skin)` gives a mesh in the
  model frame: y up, the centre at the origin (at rest `dieShape(sides).inradius` above the
  table), one unit the d6's edge; every type is about as wide from above (the d4 wider, see
  below). `dieOrientation(sides, value, turn)` is the quaternion that puts `value` on top with
  its numeral upright when -z points up the screen; in `PropLayer` a group turned +90° about x
  stands the model up towards the camera. `dieValueOnTop` reads a turned die back, and
  `dieShape`, `dieTop` and these two need no three.js (`tests/js/test_dice_models.mjs`).
  - Shapes: the polyhedra with rounded edges and corners (shrunk, then grown by a sphere), flat
    faces, opposite faces adding up to sides + 1; the d10 shows 1–10 (odd numbers around one
    pole, even around the other). The d6 is the tray's rounded cube and keeps its pips.
  - The d4 is read at its top corner: each face carries three numerals, one per corner and
    pointing at it, and the three faces around the top corner show the value there. Seen from
    straight above those faces are steep, so the corner numerals are drawn 2.5 times taller
    (they read about square from above) and the d4 is the widest die; still, straight from
    above at zoom 1 its numerals are only about 7 px tall, so the table leans dice back a little
    (see "Dice on the table").
  - Faces: one texture atlas per type and skin, one cell per face, so a die is one draw call.
    The d6 takes the tray's `faceCanvas`; the other shapes get `polygonFaceCanvas`: one of three
    swatches of the skin's material (turned and mirrored at random; painting each face anew took
    seconds for the elaborate skins), the face's rim shaded to the skin's edge colour, numerals
    in the skin's `numeral` style, colours and `oneColor`. Pips skins get numerals in their pip
    colour, the pixel skin pixel numerals. A lone 6 or 9 has a bar under it. Each numeral is
    placed by its real ink (drawn once and scanned), and one drawn smaller than the book font
    (clockwork's dial) is scaled up to it; numerals that barely stand out from their face
    (contrast below 2.5: bloodmoon, doubloon) get a halo in the opposite brightness. All numerals of a
    type have one size, the largest at which the widest fits its face. The rounded edges take the
    texture of their nearest face, laid onto its plane.
  - Cost: geometries are cached per type (100 triangles for the d4 to 516 for the d12),
    atlases and materials per type and skin (shared: clone a material to fade one die).
    Painting a type in a skin takes about 30 ms (the d6 of the per-pixel skins longer); a d20
    atlas is 880 × 704 px. Metal skins reflect a soft generated room (`surroundings`): lit only
    from above, a gold die was nearly black.
  - `js/dev/diceModels.html` draws contact sheets as `PropLayer` would (`?skins=`, `?values=`,
    `?atlas=20,wood`, `?lean=`).
- **Dice effects** (`DiceEffects.js`, `dice.EFFECTS`; the lists must match) play on the dice
  layer for an event (a 1, a 6, an exploding die, a critical, a mega critical): 16 of them, any
  of which can go with any event. Each one is short (about 1.5 s), uses a few dozen elements
  or one SVG, and animates transform, opacity and stroke offsets only. With
  `prefers-reduced-motion`, the device's "reduce effects" setting or the dice switch of the
  Performance tab, every effect but "none" becomes a still glow. The selectors in `DicePanel` group
  the effects (`DICE_EFFECT_GROUPS`: light, impact, magic, festive), and the ▶ next to each one
  rolls a local preview with that effect.
- **Effect colour** (`DicePreferences.effect_tint`, `dice.EFFECT_TINTS`): `event` (default)
  plays each event in its own colour (`--dice-<event>`), `player` in the roller's player
  colour. `dice.rolled` carries `effect_tint` and, for `player`, `player_color`: the colour the
  roller chose in the Appearance settings, or null for their automatic one, which every client
  derives from `by_user_id` (`userColors.js`). `DiceTray.effectTint` resolves it, and rolls
  without the field play in the event colours. `tintColor` shades the base per event (a 1
  darker, criticals brighter), for the DOM effects and the die's 3D glow alike; confetti and
  petals take its shades instead of their own palette. The switch sits under the effect
  selectors, and the ▶ previews use it.
- **`GmActions`** holds the GM operations on one or more objects (hide, lock, layer, z, border,
  controlled_by, ...). It applies each change locally and sends it as `object.update`. The
  inspector and the context menu share it.
- **`Inspector`** is the GM panel for the selection: name, hidden, locked, layer, front/back,
  `controlled_by` (from `players`) and the token border editor with live preview. With several
  objects selected, a change applies to all of them, and mixed values show as indeterminate.
  - **`FramePicker`** is its token frame control: a button that shows the frame as a small token
    in the token's shape and colour with its name ("Standard" with the frame it stands for below),
    its accessible name "Frame: <frame>". It opens a menu of every frame as a preview with its
    name, "Standard" first across the menu with a dashed edge, then the 31 frames four to a row
    (three where it is narrower). The menu lies in the table root (the panel scrolls and blurs,
    which would clip it) and opens left of the Inspector, as wide as there is room for (three
    frames to a row at least), level with the button and moved up to stay above the HUD bar's
    clearance (`--table-hud-clear`); without that room (the phone's sheet, beside the character
    panel on narrow windows) over the panel's column, above or below the button, wherever there
    is more room (`placeMenu`). It scrolls in the room it gets. A click on a frame sends the
    same `object.update` of `data.frame` as before (`GmActions.setFrame`, for every selected
    token; Standard sends null) and closes the menu. Keys: the arrows move between the previews
    (`nextIndex`: Standard above the grid), Enter or Space choose, Escape and Tab close it and
    return the focus to the button; its keys never reach the table, so Escape keeps the
    selection. A press elsewhere, another selection, the sheet collapsing, the character panel
    opening or closing, or the button losing its box close it: the Inspector or the sheet hidden by
    CSS (a narrower window, no room beside the panel) is seen by a `ResizeObserver` on the button
    and on window resizes, so the menu never floats on its own. Above the button it keeps clear
    of the field's "Frame" label. The previews are drawn when it first opens. The settings' "Appearance" tab
    keeps its grid of frame tiles: there choosing looks is the whole tab, beside the cursors,
    pings and trails drawn the same way.
  On phones (max-width 576px) it is a bottom sheet above the HUD bar: collapsed to its title by
  default, expanded (up to 40% of the height, scrolling under a sticky title) with its arrow
  button; the choice is kept in `localStorage`. When a new selection, or expanding the sheet,
  would leave the selection and its step arrows under the sheet, the camera pans them above it
  (`Camera.panBy`, after any drag or pan ends); a selection larger than the free room, such as a
  battlemap, doesn't move the view. The map panel moves to the top meanwhile. While the
  character panel is open and there is no room beside it (up to 691 px, phones included) the
  Inspector is gone; the selection stays, so it is back as soon as the panel closes.
- **Viewers and denied users** (`config.me.role`; "Modes" lists every mode). A viewer (`role`
  "viewer" in the config or in the state's `me`) gets the table read-only (see "Access" above):
  the HUD keeps only the camera controls and the settings next to a "View only" badge. No
  character panel, dice preferences or uploads are wired (for a preview neither). `role`
  "denied", or a socket closed with 4403, shows `AccessDialog`:
  why, "Log in" (`config.me.login_url`, anonymous users only) and "Back to campaign" (the page's
  back link); the client never connects or reconnects then.
- **`ContextMenu`** is the right-click menu with the same quick actions. It works with the
  keyboard and closes on Escape, an outside press, wheel or blur. On the empty table it offers
  "Add a note here".
- **`MapPanel`** is the GM panel for a selected image: "Use as battlemap" (map layer plus
  default grid), grid toggle, "Snap to grid" (`grid.snap`), the fog of war (a "Fog of war"
  switch, its look ("Fog look", a select of all 10 styles), "Reveal range" in the grid's unit,
  6 cells while unset, and the GM's "Reset fog",
  enabled while fog is on, which sends `fog.reset` without asking first), cell size, offset,
  colour, opacity, "fit grid" (drag a rectangle over exactly one map cell) and, set apart at the
  end, the GM's "Remove battlemap". Its first click arms it ("Click again to remove", in the
  danger colour, for 4 s, announced by its polite live region); only a second click within
  that time sends `battlemap.remove` (a held Enter's repeats don't count), and any other press
  or key, or the time running out, disarms it. There is no browser dialog. The panel then offers
  "Use as battlemap" again. A fog change sends the whole `data.fog`, keeping a missing range and
  style missing.
- **`TokenPicker`** is the GM side panel. It loads `sources_url`, groups the sources into PCs,
  companions, NPCs, foes and adventure foes (the plot's), and has a search filter. A source
  dragged onto the table, or clicked to place it at the view centre, sends `object.create` with
  `kind: "token"` and the source id (`foe_id` for an adventure foe), at a point snapped into
  the cell of a battlemap that snaps (`Table._snapDrop`).
- **`SoundGate`** collects media whose playback the browser blocked and retries them on the
  next user gesture. Until then the HUD shows "Click to enable sound".
- **`Emitter`** is a minimal typed event emitter used by the classes above.
- **`i18n.js`**: `t(key, vars)` looks up a label set with `setLabels`, falls back to the
  `ENGLISH` table, and fills `{placeholders}`.

Objects (`js/objects/`):
- **`TableObject`** is the base class. It owns one element positioned by a CSS transform and an
  inner element that subclasses render into (`renderContent()`), applies patches, and
  re-renders only when a non-transform field changes.
- **`registry.js`** maps a kind to its class. Unknown kinds use `FallbackObject`, which shows the
  kind and the name. `registerKind` adds a kind only one page has (the preview's `veil`).
- **`ImageObject`** is used for `image` and `map`. If `data.grid` is set, it draws the grid
  (helpers in `grid.js`: validation, scaling, local/world conversion, snapping). A hidden image
  or map shows the GM's dashed mark as a `::before` border instead of the `outline` of the other
  hidden objects: an outline around an animated image frame made Chrome repaint and re-raster
  the image every frame (the same trap as with token frames). The other kinds keep the outline;
  nothing inside them runs on the compositor.
- **Fog of war** (`fog.js`, `fogOverlay.js`). `fog.js` holds what the overlay and `OfflineSync`
  share, mirroring the server's `fog.py`. `test_fog.ClientParityTests` checks that the style list
  and the limits match.
  - `readFog` (`data.fog` completed: range 6 cells, style `plain`) and `rangeCells`
    (`range / grid.amount`).
  - `activeFog` (fog on, map layer, grid on; the range in cells and px) and `revealRangePx`.
  - The mask's size (`Mask.for_box`), the sample lookup, and `revealCapsule` (samples whose
    centre lies within the radius of a segment, edges included, in the map's local frame; the
    same samples as `Mask.reveal`, rotated maps included).
  - `isPcToken`/`revealsFog`/`isFogged`, which take the caller's `IsPc` rule.
  - The wire format (`decodeMask` with `DecompressionStream("deflate")`, `encodeMask`).

  A map whose fog hides draws a `FogOverlay` inside its element, above the image, its effect and
  its grid and below its frame, so it moves, scales and turns with the map and higher maps cover
  it.
  - **The base** is a canvas of one pixel per mask sample. A change of the explored area, the
    style, the cell size or the soft edge draws it once:
    - the style's still picture (`FogStyle.paint`), painted over black, with black then put behind
      it (`destination-over`), so the base is opaque whatever a style does; a style that throws
      leaves black;
    - the explored area cut out (`destination-out`). The cut is 0 on unexplored samples and on
      their explored neighbours (diagonal ones too), then rises to 1 over half a cell (1.5–8
      samples, a Euclidean distance transform). So the smooth upscaling never blends an
      unexplored sample with a cleared one, and the soft edge never shows what is in the fog.

    The browser scales the canvas up smoothly; a resize just stretches it, like the mask.
  - **Styles** (`objects/fogStyles/`) are one module each plus the registry `index.js`.
    `fogStyle(id)` shows an unknown id as `plain`.
    - `plain`: `--table-fog-rgb` (the same in every brand), darkened.
    - `fog`: drifting mist, two banks of light mist sliding over a dark grey ground at different
      speeds.
    - `clouds`: a pale cloud deck with its shadows and brighter tops drifting at two speeds.
    - `darkness`: near black, with two veils of faint violet smoke drifting apart.
    - `stars`: a night with a faint nebula and three star fields twinkling at their own pace.
    - `parchment` ("Uncharted"): blank aged paper like the unfinished part of a map, with
      stains, fibres and a faint pencilled grid. It stands still.
    - `ink` ("Ink wash"): dark ink in water, its lighter and darker clouds swirling past each
      other in two directions.
    - `frost`: a sheet of rime with fine ice crystals and glints that catch the light now and
      then.
    - `arcane` ("Arcane veil"): a deep violet veil that shimmers, with faint runes drifting up
      through it.
    - `static` ("Signal static"): a dark screen with scanlines, faint noise and a soft bar
      rolling down. It never flashes: its layers move 12 times a second, but only in tiny
      steps, and no light/dark swing is faster than once every 1.5 s (the noise fades in and
      out over 3 s, the bar takes 14 s).

    Textures are generated in code once per page (`textures.js`: tileable Perlin noise, warped
    noise, star fields, grain, ice crystals, runes). The base uses them as canvas patterns, the
    layers as PNG object URLs; their sizes are in grid cells.
  - **Moving layers** (`FogLayer`, in `.table-fog__motion`) lie above the base and are masked by
    it: a PNG of the base canvas, set once decoded; the layers stay hidden until then. `drift`
    moves a layer by whole repeats per loop, so it is seamless; `twinkle` fades it between 25 %
    and 100 %; `still` only adds detail sharper than the 256-sample base (paper, crystals,
    scanlines) and costs nothing per frame.
    - Both are CSS animations of transform or opacity in `steps()` of 1/12 s, so at most 12
      frames a second change. In Chrome steps cost less main-thread time than linear timing.
    - They pause while the camera moves (Camera's `.is-camera-moving`, like image frames),
      off-screen (OffscreenObjects), with reduced motion, "reduce effects" and the `fog-styles`
      switch (`table-effect-off--fog-styles`), which leaves a still picture.
    - They only add to the opaque base, so for players the fog stays opaque in every setting.
  - Nothing happens per camera frame or zoom step: no CSS filter, no re-raster, no redraw. In
    `dev.html` with fog on (range 2), wheel zoom and pan ran at the same fps as with fog off in
    headless Chrome with the GPU (GM 55 → 57 wheel, 60 pan; player 59 → 60, 60) and headless
    Firefox with software WebRender (GM 3.9 → 3.8 wheel, 4.0 → 3.9 pan; player 3.8 → 3.9, 3.9 →
    3.9; that harness runs at about 4 fps in Firefox either way), with no fog drawing during the
    moves.
  - The moving layers were measured on a lean `dev.html` (the crypt with fog at range 2 and its
    tokens only), against an image effect (`fog`) on the same map. These are medians of 3–5
    alternating runs, under heavy machine load.
    - **Chrome** (headless, GPU, 1813×920 @ 1.4; main-thread ms per second): idle plain 38,
      image effect 72; `fog` 55, `clouds` 47, `darkness` 69, `stars` 63. Wheel: 236 / 243 /
      222 / 218 / 251 / 257. rAF stays at 60 fps.
    - **Firefox** (headless, software WebRender, 1280×720; idle fps with the motion running):
      plain 60, image effect 6.8, `fog` 7.7, `clouds` 7.0, `darkness` 6.6, `stars` 60. Opacity
      twinkles cost nothing there; moving large tiles costs about what an image effect costs,
      mask or not. Wheel and pan ran at about 3 fps for every look (the motion pauses), plain 3.9
      / 3.3.
    - **The second five** (same setup, lighter load, Firefox 4 runs):
      - Chrome idle main-thread ms/s: plain 29, image effect 82; `parchment` 30, `ink` 55,
        `frost` 39, `arcane` 44, `static` 48. Wheel: 233 / 236 / 217 / 207 / 196 / 213 / 200.
      - Firefox idle fps: plain 60.5, image effect 11.8; `parchment` 60.5 (still only), `frost`
        60 (twinkles only), `ink` 15.1, `arcane` 11.7, `static` 11.6 (each with a drift).
        Wheel 4.4–5.7 and pan 5.0–6.2 fps for every look.

    Hence `fog-styles` ranks high in Firefox and low in Chrome.
  - Players and viewers see the fog opaque, the GM at 50 % (`.table-fog.is-gm`). Until the first
    drawing (a new mask is decoded, or the layer has just joined the page and has no theme
    colours yet) the layer's CSS background covers the whole map, and while a new mask is
    decoded the old drawing stays. An unreadable mask shows all fog.
  - Objects the GM receives with `fogged` get an "In fog of war" badge (`TableObject`).
- **`NoteObject`** is a sticky note. It shows the server's `html` (the plain text offline or
  while a changed text is on its way). Double click edits the raw Markdown, and the change is
  reported as a bubbling `table-object-edit` event.
- **`TokenObject`** is a round or square image cropped with `object-fit: cover`, with a border
  style, the name below and an optional health bar. `token.js` validates the border, shape and
  health values before they reach CSS.
- **`MediaObject`** is the base of **`AudioObject`** (a compact player card) and
  **`VideoObject`** (a native `<video>` with an overlay bar). It uses `MediaControls` for the
  control bar and **`PlaybackSync`** to keep the element in line with `data.playback`: it
  re-seeks when the drift exceeds 1 s. Only the GM changes shared playback, and volume (for
  players) and mute are local. A stopped track loads its metadata only (`preload="metadata"`),
  so a table with media does not fetch the files with the page; once it plays, `PlaybackSync`
  switches it to `preload="auto"`. The controls show their state before the metadata is
  there, so the GM's play button works from the start, and the press itself starts the
  element (`PlaybackSync.prime`), for devices that load nothing until `play()` is called.
  Someone who joins while a track runs
  seeks to where the others are, which needs a server that answers Range requests (nginx in
  production does; Django's dev server does not, so there a seek ahead does not land).

## i18n

UI strings in the client all go through `t(key)`. `labels.py` `table_labels()` returns the same
keys as `ENGLISH` in `js/i18n.js`, wrapped in `pgettext("table", ...)` with English source texts
identical to the JS fallback. German is in `locale/de/LC_MESSAGES/django.po`, and the `.mo` is
compiled with `msgfmt --check` and committed. `test_labels.py` parses `ENGLISH` out of `i18n.js`
and fails when the keys or English texts differ, or when German is missing. Keep each `ENGLISH`
entry a one-line `"key": "text",` pair so the parser can read it.

When you add a client string, add it to `ENGLISH`, `table_labels()` and the `.po` in the same
change. Server error texts (`protocol.py`, `consumers.py`) are plain gettext strings with
`%(field)s` placeholders; the consumer translates them into the language of each socket.

## Running it

**Dev server without the developer's Redis/database.** Use a scratch settings module outside
the repository. It keeps the PostgreSQL server and role from `.env` (or the `DATABASE_*`
environment) but points at a scratch database, so the real one stays untouched:

```python
import os

for key, value in {
    "BASE_URL": "http://localhost:8000",
    "SECRET_KEY": "dev",
    "DEBUG": "True",
    "ALLOWED_HOSTS": "localhost,127.0.0.1",
}.items():  # plus REDIS_*/EMAIL_* placeholders
    os.environ.setdefault(key, value)
from phasesix.settings import *  # noqa

DATABASES = {"default": {**DATABASES["default"], "NAME": "phasesix_scratch_<name>"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CACHALOT_ENABLED = False
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
MEDIA_ROOT = "/path/to/scratch/media"
```

Create the scratch database once with
`createdb -h <DATABASE_HOST> -U <DATABASE_USER> phasesix_scratch_<name>` (pick a name of your
own when several people or agents share the server; `dropdb` removes it again). Then run
`PYTHONPATH=<dir> DJANGO_SETTINGS_MODULE=<module> uv run manage.py migrate`, then
`... runserver 127.0.0.1:<port>` (daphne serves the websocket). Create a campaign with a GM and
at least one player who owns a PC, then open `/table/campaign/<slug>/`. The InMemoryChannelLayer
only works inside one process, which is fine for runserver. Production needs the Redis layer.

The Django dev server doesn't answer HTTP Range requests, so Ogg audio reports an infinite
duration and its seek bar stays disabled. That only happens in dev.

**Client without a backend.** `static/table/dev.html` runs the real client against
`OfflineSync` with demo objects: a battlemap, images, notes (one hidden), a token, tiny audio
and video files in `dev-media/`, and an object of an unknown kind for the fallback. Serve the static directory and open it:

```sh
cd apps/table/static/table && timeout 600 python -m http.server 8000
# http://localhost:8000/dev.html          as GM
# http://localhost:8000/dev.html?player   as a player (hidden objects filtered)
# http://localhost:8000/dev.html?de       with a few German labels
# http://localhost:8000/dev.html?viewer   read-only, as a viewer
# http://localhost:8000/dev.html?fog      the crypt with fog of war on (?fog=2: reveal range 2 m)
# http://localhost:8000/dev.html?denied   the access dialog (&anon: with "Log in")
# http://localhost:8000/dev.html?preview  read-only with everything the GM sees
# http://localhost:8000/dev.html?locked   the GM's table, locked
# http://localhost:8000/dev.html?master   a master plot's table: opens locked, with card and pill
```

`window.table` and `window.sync` are exposed there for the console: on the locked table
`table.access.setLocked(false)` unlocks it and `setLocked(true)` locks it again. `window.leaks`
lists the sync methods that were called while the table was read-only (each also logs an
error; previews are not watched); it must stay empty. The demo has one GM info ("The warden's secret").

## Testing

The Python tests are modules of the `tests/` package; the client's node tests are in `tests/js/`.

- `tests/sockets.py`: `TableSockets` and `TableSocketTestMixin`, socket tests on a plain
  `TestCase` without an event loop. The consumer runs in the test's own thread and shares its
  transaction, so the world is built once in `setUpTestData`. Routing, the origin check and real
  concurrency still need `WebsocketCommunicator` on a `TransactionTestCase`.
- `test_table.py`: views (access for anonymous, stranger, player and GM; uploads), consumer basics
  per message type, and the origin check over the real `WebsocketCommunicator`. Django runs async
  test methods through `async_to_sync` and never calls `asyncTearDown`, so those async tests close
  their sockets with the `disconnect_sockets` class decorator (`tests/utils.py`).
- `test_consumer_scenarios.py`: multi-client flows with a GM, two players and a second GM tab
  (hide/unhide, hidden previews, controlled_by, lock, delete, reconnect, malformed messages).
- `test_sources.py`: token sources, defaults, query counts and the sources endpoint.
- `test_fog.py`: fog of war: the mask's geometry and wire format, `data.fog` validation, what
  reveals (and what doesn't), reset over the socket and copies starting unexplored.
- `test_fog_players.py`: fogged objects: who is fogged, the transitions players hear about
  (exploring, moving, fog on and off, reset, new and deleted maps, raised maps), objects made
  in fog, combat and dice, cloning, a reveal racing a map move, `state`, previews,
  updates and copies over the socket, and the fog lock: each path takes it before any row
  lock or write, and a move waits while another fog change holds it.
- `test_grid_tokens.py`: the battlemap rule, token scaling and carrying tokens with their
  battlemap (grid changes, move, resize, rotation, membership, locked and hidden tokens,
  player moves, broadcasts).
- `test_measures.py`: measure data, player creation, updates and deletes, hiding, carrying with
  battlemaps, and `ruler` broadcast, validation and throttle.
- `test_paths.py`: path data validation, the style/marker/motion whitelist sync with the JS registries,
  GM creation, controller edits, locks, hidden paths, node previews, and carrying with
  battlemaps (only paths completely on the map, rotated boxes, resize with nodes, grid-only
  changes).
- `test_table_settings.py`: the table dict, `table.update` (permission, validation, broadcast),
  the cloth endpoint, grid measurement and grid defaults on the seeded map.
- `test_ping.py`: pings and `view.pull` over the socket (routing, validation, throttles, GM only,
  centring on a picked point).
- `test_plot_items.py`: free placement, the plot listing and `table:plot_add` (images, texts,
  GM notes as GM info, permissions, 404s, broadcasts) and the scene conversion of migration 0004.
- `test_gminfo.py`: GM info's data and box, and that players never get it: not in `state`, no
  broadcasts (GM previews and copies included), refused `hidden: false`, no player create,
  update, delete or copy, even with `edit_all`. Converting notes to GM info and back: the rules,
  `object.convert` (GM only, all or nothing, `object.deleted` for players who saw the note).
  `gminfo_client.mjs` keeps the client's size and icons in step with the protocol.
- `test_world_items.py`: the world picker's wiki search (scope, cap, no world) and
  `table:world_add` (images, notes without wiki markup, permissions, 404s).
- `test_health_sync.py`: token health following characters and pets (foe tokens keep their own),
  broadcasts and query counts.
- `test_foe_panel.py`: the GM's foe panel of a foe token, its health endpoint, its protection
  controls (keyed by the token) and the protection endpoints.
- `test_pet_panel.py`: a pet's panel, rolls, health and protection, the controls keyed by the
  pet token, and the panel's queries (one for protection, also for a foe without any).
- `tests/js/test_scene_foes.mjs`: place N and the role and tier filters in `OfflineSync`, the
  count field's rule.
- `test_labels.py`: labels ↔ `i18n.js`, see above.

Tests use the in-memory channel layer (`override_settings(CHANNEL_LAYERS=...)`), and the
project test runner keeps them off Redis and the real `MEDIA_ROOT`.

```sh
uv run manage.py test apps.table
uv run manage.py test apps.table --keepdb --parallel 12           # reuse the test database
```

Tests always run against the configured PostgreSQL database, with migrations; CI doesn't run
them. When several developers or agents share one server, give each run its own database name,
so the test databases (`test_<name>`) don't collide, and pass `--noinput`:

```sh
env $(grep '^DATABASE_' ../path/to/.env | grep -v DATABASE_NAME | xargs) \
  DATABASE_NAME=phasesix_<your-name> uv run manage.py test apps.table --noinput
```

**Browser end-to-end checks.** These are kept out of the repository and use no test framework:
- the dev server runs with the scratch settings above, plus a seed script that creates the GM,
  the players, a stranger and session cookies;
- `chromium --headless=new --remote-debugging-port=<port>` is driven over CDP by a Node script,
  with one browser context per user (GM, player, German player, stranger);
- with `debug` on, the script reads `#table-root.tableClient` to inspect the store and set up
  cases, sends real pointer and keyboard input, compares the state across sessions, collects
  console errors and takes screenshots.

The same approach works against `dev.html` for client-only changes. Type-check the client from
`phasesix/` with

```sh
npx -p typescript@5.6.3 tsc -p apps/table/static/table
```

It uses `static/table/tsconfig.json` (strict `checkJs`, no output) and prints nothing and exits 0
when the client is clean. The vendored three.js and cannon-es builds (`js/vendor/`) and the dev
harness (`js/dev/`) are left out; `DiceTray.js` loads the vendored modules with a dynamic
`import()` of a URL constant, so they come in as `any`. The repository has no `package.json`;
`npx` fetches TypeScript into its cache. `collectstatic` skips the config
(`entrypoints/migrate.sh`).

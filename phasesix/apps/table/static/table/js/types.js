// @ts-check
/**
 * Shared JSDoc types of the table client, plus the one runtime constant they describe (`LAYERS`).
 */

/**
 * @typedef {"image" | "map" | "token" | "audio" | "video" | "note" | "measure" | "prop" | "gminfo" | "die" | string} ObjectKind
 * @typedef {"map" | "objects" | "tokens"} Layer
 */

/**
 * What happened to a die, sent with its upsert (`die.set`, `die.roll`, a rolling toss); `value` is
 * what it shows.
 * @typedef {{action: "set" | "roll", value: number}} DieAction
 */

/**
 * The hint that makes an `object.update` a toss of a die or 3D object (README, "Tossing"): `ms`
 * (a whole number, 0 to 1500) is how long the clients let it fly, `roll: true` rolls a die on the
 * way. The patch then holds only `x`, `y` and `rotation`. The upsert carries `{ms}` back.
 * @typedef {{ms: number, roll?: true}} Fling
 */

/**
 * The serialized table object, exactly as the server sends it.
 * @typedef {Object} ObjectData
 * @property {string} id
 * @property {ObjectKind} kind
 * @property {string} name
 * @property {number} x
 * @property {number} y
 * @property {number} width
 * @property {number} height
 * @property {number} rotation  degrees, around the object's centre
 * @property {number} z
 * @property {Layer} layer
 * @property {boolean} hidden
 * @property {boolean} locked
 * @property {string | null} url
 * @property {number | null} [created_by_id]  a marker's creator (whose colour it shows when it keeps none)
 * @property {number[]} controlled_by
 * @property {number | null} character_id
 * @property {number | null} foe_id  a foe (rules.Foe) of the campaign plot; the token keeps its own health
 * @property {number | null} [character_foe_id]  a pet (CharacterFoe) of a player character
 * @property {number | null} [character_vehicle_id]  a vehicle (CharacterVehicle) of one of the table's characters
 * @property {number | null} [owner_character_id]  the pet's or vehicle's character: whose sheet the pet opens, whose
 *   player may open the vehicle's panel
 * @property {Record<string, any>} data
 * @property {string} [html]  notes: `data.text` as the server renders it (Markdown, cleaned); clients never send it
 * @property {FogWire | null} [fog]  map-layer objects: the explored part of their fog of war (server-owned, see
 *   `objects/fog.js`), null while nothing is explored
 * @property {boolean} [fogged]  the object lies in unexplored fog; only the GM receives such objects
 * @property {PlotItemLink} [plot_item]  a picture kept as a handout or location of the plot; only
 *   the GM receives it, and an object without the key has no link
 */

/**
 * The handout or location a picture on the table is kept as (README "Kept as a handout or
 * location"); `url` opens the plot.
 * @typedef {{kind: "handout" | "location", id: number, name: string, url: string}} PlotItemLink
 */

/**
 * What an upload brings besides the file: the object's name and how its picture is kept.
 * @typedef {{name?: string, keepAs?: "handout" | "location" | "none"}} UploadOptions
 */

/**
 * A battlemap's explored area as the server sends it: a `cols × rows` bitmask, zlib-compressed and
 * base64-encoded (`objects/fog.js`).
 * @typedef {{cols: number, rows: number, explored: string}} FogWire
 */

/**
 * A partial object change as sent in `object.update` / `object.preview`.
 * @typedef {Partial<Omit<ObjectData, "id" | "kind" | "url">>} ObjectPatch
 */

/**
 * @typedef {Object} Transform
 * @property {number} x
 * @property {number} y
 * @property {number} width
 * @property {number} height
 * @property {number} rotation
 */

/**
 * @typedef {Object} Me
 * @property {number | null} user_id
 * @property {boolean} is_gm
 * @property {"gm" | "player" | "viewer" | "preview"} [role]  "viewer": sees what players see,
 *   changes nothing; "preview": sees everything, changes nothing (access.js)
 * @property {string} [presence_key]  this socket's `Person.key` in the presence list
 */

/**
 * Someone at the table right now (`presence.py`): a user with all their sockets, or one
 * visitor without an account (`user_id` and `name` null).
 * @typedef {Object} Person
 * @property {string} key  stable per user ("u12"), random per visitor
 * @property {number | null} user_id
 * @property {string | null} name
 * @property {"gm" | "player" | "viewer"} role
 * @property {string | null} color  a viewer's chosen colour, if any; the GM's and the players' is in the `looks`
 * @property {number | null} rtt  best round trip time in ms, null until measured
 * @property {number} count  their open sockets (tabs)
 */

/**
 * Who the page is for (`config.me`): a viewer gets the read-only table, a preview the read-only
 * table with all of its content, "denied" only the access dialog. `login_url` (with `?next=` back
 * here) is set for anonymous users. `locked`: the table opens locked for this user (the GM of a
 * master plot's table, see MasterLock.js), from the page load on.
 * @typedef {{role: "gm" | "player" | "viewer" | "preview" | "denied", login_url?: string | null,
 *   locked?: boolean}} ConfigMe
 */

/**
 * The table's own settings (`state.table`, `table.updated`).
 * @typedef {Object} TableInfo
 * @property {number | string} id
 * @property {string} name
 * @property {string} background_color  the table cloth's colour, `#rrggbb` (may be empty)
 * @property {string | null} [cloth_image_url]  the table cloth's image
 * @property {import("./clothPatterns.js").PatternSettings} [pattern]  the cloth's pattern; with the
 *   key "image" the cloth image is repeated as the pattern, else it fills the screen behind it
 * @property {import("./objects/grid.js").GridDefaults} [grid_defaults]  for new battlemaps
 * @property {StartView | null} [start_view]  where the camera starts; null shows everything
 * @property {TableEffectSetting} [effect]  the animated effect over the table
 * @property {import("./permissions.js").PlayerPermissions} [player_permissions]  what players may
 *   create and change (see permissions.js)
 * @property {boolean} [master]  a master plot's table: staff prepare it, it has no players and no combat
 * @property {boolean} [cursors]  whether everyone's ghost cursors are shared (on unless the GM
 *   switched them off)
 */

/**
 * The table's animated effect (TableEffects.js): which one, below the objects or above
 * everything, and how strong (0.1–1).
 * @typedef {{kind: string, layer: "below" | "above", intensity: number}} TableEffectSetting
 */

/**
 * The view a table opens with: the world point in the middle of the viewport and the zoom.
 * @typedef {{x: number, y: number, scale: number}} StartView
 */

/**
 * A view a user saved for themselves (`state.saved_views`, `saved_views.updated`): a start view
 * with the client's id (1–32 of [0-9A-Za-z_-], unique in the user's list) and a name (1–60
 * characters). Each user has up to 24 per table; viewers have none.
 * @typedef {{id: string, name: string, x: number, y: number, scale: number}} SavedView
 */

/**
 * A change of the table's settings (`table.update`, GM only).
 * @typedef {Partial<{name: string, background_color: string,
 *   pattern: Partial<import("./clothPatterns.js").PatternSettings>,
 *   grid_defaults: Partial<import("./objects/grid.js").GridDefaults>,
 *   start_view: StartView | null, effect: Partial<TableEffectSetting>,
 *   player_permissions: Record<string, Record<string, boolean> | boolean>, cursors: boolean}>} TablePatch
 */

/**
 * Messages the server sends to the client.
 * @typedef {{type: "state", me: Me, table: TableInfo, objects: ObjectData[], server_time?: number,
 *     showcase?: ShowcaseData | null, combat?: Combat | null, props?: Record<string, PropDef>,
 *     looks?: TableLooks, presence?: Person[], saved_views?: SavedView[]}
 *   | {type: "presence", people: Person[]}
 *   | {type: "presence.pong", t: number}
 *   | {type: "showcase", showcase: ShowcaseData | null}
 *   | {type: "looks", looks: TableLooks}
 *   | {type: "combat", combat: Combat | null}
 *   | {type: "object.upserted", object: ObjectData, by?: number, die?: DieAction, fling?: {ms: number}}
 *   | {type: "object.preview", id: string, patch: ObjectPatch, by: number}
 *   | {type: "object.deleted", id: string}
 *   | {type: "object.duplicated", request: string, ids: string[]}
 *   | {type: "object.created", request: string, id: string}
 *   | {type: "object.converted", request: string, ids: string[]}
 *   | {type: "tokens.gathered", moved: number, locked: number}
 *   | {type: "error", message: string, id?: string, code?: string}
 *   | {type: "ping", x: number, y: number, by: number, name: string, gm: boolean, style?: string}
 *   | {type: "ruler", by: number, name: string, gm: boolean, from?: {x: number, y: number},
 *       to?: {x: number, y: number}, clear?: boolean}
 *   | {type: "cursor", x: number, y: number, by: number, name: string, gm: boolean, style?: string}
 *   | {type: "cursor.leave", by: number}
 *   | {type: "view.pull", rect: Rect, by: number}
 *   | {type: "table.updated", table: TableInfo}
 *   | {type: "saved_views.updated", saved_views: SavedView[]}
 *   | DiceRoll} ServerMessage
 */

/**
 * One die of a roll: the stored value and the single dice it exploded into (6 + 5 → 11).
 * @typedef {Object} RolledDie
 * @property {number} value
 * @property {number[]} chain
 */

/**
 * One saved roll as the dice log shows it (`dice.roll_entry`): a history page entry, and the
 * same fields of a live `dice.rolled`.
 * @typedef {Object} DiceLogEntry
 * @property {number | string} roll_id
 * @property {number} at  server time, ms
 * @property {string | null} roller  the rolling character's name; null for the campaign (GM, foes)
 * @property {number | null} [color_user_id]  the rolling character's player, whose colour the row
 *   shows; null for the campaign
 * @property {string | null} pet  the name of the pet the roll is for
 * @property {string} header
 * @property {string} description
 * @property {string} roll_string
 * @property {number} modifier
 * @property {number} minimum_roll
 * @property {boolean} [can_crit]  false for an attack mode without crits (burst fire)
 * @property {number} total
 * @property {RolledDie[]} dice
 */

/**
 * A roll of the campaign roller, broadcast to every table of the campaign (`apps.table`, D1):
 * its `DiceLogEntry` plus what the dice tray needs. Skin and effects are the roller's dice
 * preferences.
 * @typedef {Object} DiceRoll
 * @property {"dice.rolled"} type
 * @property {number | string} roll_id
 * @property {number} at  server time, ms
 * @property {string | null} roller
 * @property {string | null} pet
 * @property {number | null} by_user_id
 * @property {number | null} character_id
 * @property {string | null} [foe_token_id]  the foe token a foe's roll is for (rolled as the campaign)
 * @property {number | null} [character_foe_id]  a pet's roll (rolled as its owner's character)
 * @property {string} header
 * @property {string} description
 * @property {string} roll_string
 * @property {number} modifier
 * @property {number} minimum_roll
 * @property {boolean} [can_crit]  false for an attack mode without crits (burst fire)
 * @property {number} total
 * @property {RolledDie[]} dice
 * @property {string} skin
 * @property {Partial<Record<"one" | "six" | "explode" | "crit" | "megacrit", string>>} effects
 * @property {"event" | "player"} [effect_tint]  the effects in the events' colours (also when
 *   missing) or in the roller's colour
 * @property {string | null} [player_color]  the roller's chosen colour (#rrggbb) for a "player"
 *   tint; null: their automatic colour, from `by_user_id`
 * @property {string} [token_id]  the token an initiative or pet roll belongs to (never a hidden one for players)
 * @property {boolean} [initiative]  an initiative roll of the combat tracker
 * @property {string} [batch]  shared by the rolls of one request; the tray sums them up in one card
 */

/**
 * The running combat (`state.combat`, `combat`), filtered per group: players never get hidden
 * tokens' combatants, and `active` is `"hidden"` while one of them has the turn.
 * @typedef {Object} Combat
 * @property {number} round  from 1
 * @property {boolean} started  the order is fixed; before that, initiative is being collected
 * @property {string | null} active  the token whose turn it is, or "hidden"
 * @property {Combatant[]} combatants  in order: by initiative once started, else in join order
 */

/**
 * @typedef {Object} Combatant
 * @property {string} token_id
 * @property {number | null} initiative  null until rolled or entered
 * @property {boolean} rolled
 */

/**
 * What the client asks of the combat (GM, or a player for the tokens they control).
 * @typedef {{type: "combat.add" | "combat.remove", token_ids: string[]}
 *   | {type: "combat.roll", token_ids: string[]} | {type: "combat.roll", who: "npcs"}
 *   | {type: "combat.set_initiative", token_id: string, value: number}
 *   | {type: "combat.activate", token_id: string}
 *   | {type: "combat.begin" | "combat.next" | "combat.prev" | "combat.end"}} CombatRequest

/**
 * A world rectangle.
 * @typedef {{x: number, y: number, width: number, height: number}} Rect
 */

/**
 * @typedef {"connecting" | "open" | "closed" | "offline" | "denied" | "outdated"} SyncStatus
 */

/**
 * The campaign plot as the adventure picker lists it: elements in tree order, each with its
 * locations and handouts that have an image (`image_url`: a thumbnail) or a description, and
 * its foes. The last top-level entry, id 0 ("Not in any scene"), holds what no element links.
 * @typedef {{name: string, elements: PlotElementInfo[]}} PlotListing
 * @typedef {{id: number, name: string, image_url: string | null, has_text: boolean}} PlotItemInfo
 * @typedef {Object} PlotElementInfo
 * @property {number} id
 * @property {string} name
 * @property {number} depth  0 for top-level elements
 * @property {boolean} has_player_summary
 * @property {boolean} has_gm_notes
 * @property {PlotItemInfo[]} locations
 * @property {PlotItemInfo[]} handouts
 * @property {PlotFoeInfo[]} [foes]  in the order they were linked; missing: none
 */

/**
 * A foe as the table's pickers list it (`sources.foe_entry`): `role` a `Foe.Role` value with its
 * translated name, `tier` 1 to 4; both null when unset.
 * @typedef {Object} FoeInfo
 * @property {number} id
 * @property {string} name
 * @property {string | null} image_url
 * @property {number} health
 * @property {string} type
 * @property {string | null} [role]
 * @property {string | null} [role_display]
 * @property {number | null} [tier]
 */

/**
 * A foe of a plot element: `count` is how many the scene has, the number offered when it is
 * placed; `is_visible` whether the players see it in the adventure (false in "Not in any scene").
 * @typedef {FoeInfo & {count: number, is_visible: boolean}} PlotFoeInfo
 */

/**
 * Place a scene's foe as `count` tokens around x/y (`table:plot_foe_add`; element 0: "Not in
 * any scene"), hidden from the players with `hidden`.
 * @typedef {{x: number, y: number, element: number, foe: number, count: number, hidden?: boolean}} SceneFoeRequest
 */

/**
 * What to add from the plot: a location's or handout's image (`location`, `handout`) or text
 * (`location_text`, `handout_text`, with `id`), or the element's player summary or GM notes.
 * `hidden` adds it hidden from the players; GM notes are always hidden.
 * @typedef {"location" | "handout" | "location_text" | "handout_text" | "player_summary" | "gm_notes"} PlotAddWhat
 * @typedef {{x: number, y: number, element: number, what: PlotAddWhat, id?: number, hidden?: boolean}} PlotAddRequest
 */

/**
 * The campaign world's wiki pages as the world picker lists them (`world` null: the campaign has
 * no world); pages with an image (`image_url`: a thumbnail) or a text, at most a few dozen
 * (`more`: the search found more).
 * @typedef {{world: {name: string} | null, pages: WikiPageInfo[], more: boolean}} WorldListing
 * @typedef {{id: number, name: string, parent: string | null, image_url: string | null, has_text: boolean}} WikiPageInfo
 * A wiki page's image (`image`) or text (`text`, a note) to add, `hidden` from the players or not.
 * @typedef {{x: number, y: number, page: number, what: "image" | "text", hidden?: boolean}} WorldAddRequest
 * A foe in the campaign's scope that is no plot foe, for the world picker's foes tab; it is
 * placed with `object.create` and `foe_id`.
 * @typedef {FoeInfo} WorldFoeInfo
 * @typedef {{foes: WorldFoeInfo[], truncated: boolean}} WorldFoeListing
 * The world foe search's filters: a `Foe.Role` value and a tier; empty or missing: any.
 * @typedef {{role?: string, tier?: number | null}} FoeFilters
 */

/**
 * The image the GM shows everyone (`showcase.show`); the server resolves name and image.
 * @typedef {Object} ShowcaseData
 * @property {string} key  new for every showcase
 * @property {"character" | "npc" | "pet" | "vehicle" | "plot_foe" | "world_foe" | "handout" | "location"} kind  handouts and
 *   locations come from the campaign page's "Show to players"
 * @property {string} name
 * @property {string | null} image_url  the whole image, or null: a name-only card
 */

/**
 * Configuration rendered by the server into `#table-config`.
 * @typedef {Object} TableConfig
 * @property {number | string} table_id
 * @property {string} ws_url
 * @property {string} upload_url
 * @property {string} [plot_url]  the campaign plot for the adventure picker (GET, GM only)
 * @property {string} [plot_add_url]  a plot image or text as a new image or note object (POST
 *   element, what, id, x, y; GM only)
 * @property {string} [world_url]  the campaign world's wiki pages for the world picker (GET `q`,
 *   GM only)
 * @property {string} [world_add_url]  a wiki page's image or text as a new image or note object
 *   (POST page, what, x, y; GM only)
 * @property {string} [world_foes_url]  the campaign's foes that are no plot foes, for the world
 *   picker (GET `q`, `role`, `tier`; GM only)
 * @property {string} [plot_foe_add_url]  a scene's foe as tokens (POST element, foe, x, y,
 *   count, hidden; GM only)
 * @property {string} csrf_token
 * @property {Record<string, string>} [labels]  translated UI strings, see i18n.js
 * @property {Player[]} [players]  campaign players, for `controlled_by`
 * @property {number[]} [gm_user_ids]  the users whose role here is GM (whose markers are the GM's)
 * @property {string} [sources_url]  token sources (GET, GM only)
 * @property {string} [keep_as_url]  keep a picture on the table as a handout or location (POST
 *   keep_as, name; `{id}` is the object's id; GM only)
 * @property {string} [portrait_url]  a visible character, foe or pet token's whole image (GET, `{id}` is the
 *   token's id)
 * @property {string} [props_url]  the campaign's 3D props (GET, GM only)
 * @property {string} [cloth_url]  the table cloth's image (POST file or clear=1, GM only)
 * @property {number} [max_upload_mb]  upload size limit (TABLE_MAX_UPLOAD_MB); 50 when missing
 * @property {boolean} [debug]  settings.DEBUG: expose the client as `#table-root.tableClient`
 * @property {string} [character_panel_url]  compact character sheet, `{id}` stands for the character id
 * @property {string} [foe_panel_url]  the GM's foe panel, `{id}` stands for the foe token's id
 * @property {string} [pet_panel_url]  a companion's panel, `{id}` stands for the pet token's id
 * @property {string} [vehicle_panel_url]  a vehicle token's panel, `{id}` stands for the token's id
 * @property {OwnCharacter[]} [my_characters]  the user's own player characters in the campaign
 * @property {string} [dice_prefs_url]  the user's dice preferences (GET, POST a partial update)
 * @property {string} [dice_log_url]  authorized, paginated campaign roll history (GET)
 * @property {DicePreferences} [dice_prefs]  their current value
 * @property {string} [prefs_url]  the user's table preferences (GET, POST a partial update)
 * @property {TablePreferences} [prefs]  their current value
 * @property {ConfigMe} [me]  the user's role on this table
 */

/**
 * A user's table preferences (`apps.table.preferences`).
 * @typedef {Object} TablePreferences
 * @property {string} token_frame
 * @property {string} ping_style
 * @property {string} color  #rrggbb, blank: automatic (userColors.js)
 * @property {string} cursor_style
 * @property {string} trail_style  behind the tokens the user moves (userTrails.js)
 */

/**
 * @typedef {Object} TablePrefsConfig
 * @property {string} url
 * @property {string} csrfToken
 * @property {TablePreferences | null} initial
 */

/**
 * Who chose which token frame (`preferences.table_looks`): the frame of the GM's tokens (`gm_id`:
 * whose it is, with several game masters on a master plot's table) and, by character id, each
 * player character's player's; and the colours and the movement trails the members chose, by
 * user id (a member without an entry has the automatic colour, the default trail).
 * @typedef {{gm: string, gm_id?: number | null, characters: Record<string, string>,
 *   colors?: Record<string, string>, trails?: Record<string, string>}} TableLooks
 */

/**
 * A user's dice skin and an effect name per dice event (`apps.table.dice`).
 * @typedef {Object} DicePreferences
 * @property {string} skin
 * @property {Record<string, string>} effects
 * @property {"event" | "player"} [effect_tint]  missing: the events' colours
 */

/**
 * @typedef {Object} DicePrefsConfig
 * @property {string} url
 * @property {string} csrfToken
 * @property {DicePreferences | null} initial
 */

/**
 * @typedef {Object} OwnCharacter
 * @property {number} id
 * @property {string} name
 * @property {string | null} [image_url]  cropped portrait for the "my character" badge
 * @property {string | null} [full_image_url]  whole portrait for the private viewer
 */

/**
 * @typedef {Object} Player
 * @property {number} user_id
 * @property {string} name
 */

/**
 * A campaign character, NPC, plot foe, pet or vehicle that can be placed as a token.
 * @typedef {Object} TokenSource
 * @property {"character" | "npc" | "pet" | "vehicle" | "plot_foe" | "world_foe"} kind
 * @property {number} id  Character id (character, npc), CharacterFoe id (pet), CharacterVehicle id (vehicle) or Foe id
 *   (plot_foe: a foe of the campaign plot; world_foe: another foe in the campaign's scope, from
 *   the world picker; every placed foe token has its own health)
 * @property {string} name
 * @property {string | null} image_url
 * @property {number | null} owner_user_id
 * @property {number} [cells]  a vehicle's cells across by its kind and catalog size (1 to 6)
 * @property {number} [cells_down]  a vehicle's cells down by its catalog size (1 to 3)
 * @property {{value: number, max: number} | null} health
 * @property {string | null} [role]  plot foes: as in `FoeInfo`
 * @property {string | null} [role_display]
 * @property {number | null} [tier]
 */

/**
 * A 3D prop of the table's library ("3D props" in README.md): a `.glb` model or one of the client's
 * procedural meshes, `size` metres across, maybe giving light.
 * @typedef {Object} PropDef
 * @property {string} identifier
 * @property {string} name
 * @property {string | null} model_url  set iff `procedural` is null
 * @property {"candle" | "lamp" | null} procedural
 * @property {string | null} preview_url
 * @property {number} size  metres, the longest horizontal extent
 * @property {PropLight | null} light
 * @property {PropCredit | null} [credit]  who made the model and under which licence
 */

/**
 * @typedef {Object} PropLight
 * @property {string} color  #rrggbb
 * @property {number} radius  metres
 * @property {number} intensity
 * @property {boolean} flicker
 */

/**
 * Every field but `license` may be empty.
 * @typedef {Object} PropCredit
 * @property {string} [author]
 * @property {string} [author_url]
 * @property {string} [source]
 * @property {string} [source_url]
 * @property {string} license
 * @property {string} [license_url]
 */

/**
 * The id a token source is named by in `object.create` and `showcase.show`.
 * @typedef {{character_id: number} | {character_foe_id: number} | {foe_id: number} | {character_vehicle_id: number}} SourceLink
 */

/**
 * The interface shared by SyncClient (websocket) and OfflineSync (in memory).
 * @typedef {Object} Sync
 * @property {() => void} connect
 * @property {(id: string, patch: ObjectPatch, fling?: Fling) => void} update  persisted change; cancels a
 *   pending preview; with `fling` a toss (all or nothing, see `Fling`)
 * @property {(id: string, patch: ObjectPatch) => void} preview  live drag feedback, throttled
 * @property {(kind: ObjectKind, props: Record<string, any>) => Promise<string | null>} create  the new
 *   object's id once it is broadcast; null if refused, queued offline or unanswered
 * @property {(id: string) => void} delete
 * @property {(ids: string[], x: number, y: number) => Promise<string[]>} duplicate  copy objects
 *   of this table centred on x/y; resolves with the copies' ids after they arrived (none when
 *   refused), rejects when not connected
 * @property {(ids: string[], to: "gminfo" | "note") => Promise<string[]>} convert  notes to GM
 *   info or back, same ids; resolves with them after their upserts (none when refused), rejects
 *   when not connected
 * @property {(file: File, x: number, y: number, options?: UploadOptions) => Promise<{object: ObjectData, notice?: string}>} upload
 *   a file as a new object; the server's `notice` (an audio file not kept) apart from it
 * @property {boolean} [canKeep]  pictures can be kept as handouts or locations of the plot (a
 *   real table; never the sandbox or offline)
 * @property {(id: string, keepAs: "handout" | "location", name: string) => Promise<ObjectData>} [keepAs]
 *   keep a picture on the table as a handout or location (GM only; `canKeep`)
 * @property {() => Promise<TokenSource[]>} fetchSources  campaign token sources (GM only)
 * @property {(tokenId: string) => Promise<string | null>} [fetchPortrait]  the whole portrait of a
 *   character token the user sees, null without one
 * @property {() => Promise<PropDef[]>} fetchProps  the campaign's props for the picker (GM only)
 * @property {(x: number, y: number) => void} ping  show a world position to everyone else
 * @property {(from: {x: number, y: number}, to: {x: number, y: number}) => void} ruler  show a
 *   measurement in progress to everyone else
 * @property {() => void} rulerClear  end it
 * @property {(x: number, y: number) => void} cursor  show the user's pointer (a world position) to
 *   everyone else
 * @property {() => void} cursorLeave  the pointer left the table: others drop it
 * @property {(rect: Rect, center: {x: number, y: number}) => boolean} pullView  move every
 *   player's camera to this rect, centred on `center` (GM only); false when nothing went out
 * @property {() => Promise<PlotListing | null>} fetchPlot  the campaign plot, null without one (GM only)
 * @property {(request: PlotAddRequest) => Promise<ObjectData>} addFromPlot  a new image or note
 *   object at (or, when that is taken, next to) x/y; the server answers with it and broadcasts
 *   it (GM only)
 * @property {(query: string) => Promise<WorldListing>} fetchWorld  the campaign world's wiki
 *   pages whose name contains the query (GM only)
 * @property {(request: WorldAddRequest) => Promise<ObjectData>} addFromWorld  a new image or
 *   note object from a wiki page, placed like `addFromPlot` (GM only)
 * @property {(query: string, filters?: FoeFilters) => Promise<WorldFoeListing>} fetchWorldFoes
 *   the campaign's foes that are no plot foes, whose name contains the query, with that role
 *   and tier when given (GM only)
 * @property {(request: SceneFoeRequest) => Promise<ObjectData[]>} [addSceneFoe]  a scene's foe
 *   as new tokens near x/y, each with its own health; the server answers with them and
 *   broadcasts each (GM only; absent where nothing can be placed)
 * @property {(patch: TablePatch) => void} updateTable  change the table's settings (GM only);
 *   everyone gets `table.updated`
 * @property {(views: SavedView[]) => void} setSavedViews  replace this user's own saved views
 *   (not viewers); all of this user's sockets get `saved_views.updated` (dropped while offline)
 * @property {(file: File | null) => Promise<TableInfo>} setCloth  set or (null) remove the table
 *   cloth's image (GM only)
 * @property {(source: SourceLink | null) => void} showcase
 *   show a source's image to everyone, or hide it with null (GM only; dropped while offline)
 * @property {(request: CombatRequest) => void} combat  change the combat; everyone gets the new
 *   snapshot (dropped while offline)
 * @property {(readOnly: boolean) => void} [setReadOnly]  the table became read-only for the user,
 *   or is no longer (`Access.readOnly`): a sync that sends to a server drops everything meanwhile
 * @property {(point: {x: number, y: number}) => boolean} [gatherTokens]  live GM request to
 *   place existing character and companion tokens at a world point; absent in offline demos
 * @property {(id: string) => void} fogReset  cover a battlemap's explored area with fog again; the
 *   character tokens on it explore around them anew (GM only; dropped while offline)
 * @property {(id: string) => void} removeBattlemap  make a battlemap a plain image again: the
 *   objects layer, no grid, no fog of war; the tokens on it stay (GM only; dropped while offline)
 * @property {(id: string, action: "set" | "roll", value?: number) => boolean} [die]  set a die
 *   (`die.set`) or roll it (`die.roll`); everyone who sees it gets its upsert with the action.
 *   Live only: false when it could not be sent
 * @property {<K extends keyof SyncEvents>(event: K, handler: (payload: SyncEvents[K]) => void) => () => void} on
 */

/**
 * @typedef {{message: ServerMessage, status: SyncStatus, queued: number, protocol: {matches: boolean, lost: boolean}}} SyncEvents
 *   `queued`: number of changes waiting for the connection after one was queued; `protocol`:
 *   whether the server speaks this JavaScript's protocol version (`protocolVersion.js`), and on
 *   a mismatch whether changes that waited for the connection are lost with it
 */

/** The three drawing layers, bottom to top. */
export const LAYERS = /** @type {Layer[]} */ (["map", "objects", "tokens"]);

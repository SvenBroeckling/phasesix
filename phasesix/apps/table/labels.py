"""Translated UI strings for the table client.

The keys and English texts mirror ``ENGLISH`` in ``static/table/js/i18n.js``; the page passes
``table_labels()`` as ``labels`` in ``#table-config``. The ``table`` context keeps short
words like "Table" or "Stop" apart from the same msgids elsewhere in the project.
"""

from django.utils.translation import pgettext


def table_labels() -> dict[str, str]:
    return {
        "table.aria": pgettext("table", "Table"),
        "status.connecting": pgettext("table", "Connecting…"),
        "status.open": pgettext("table", "Connected"),
        "status.closed": pgettext("table", "Connection lost – reconnecting…"),
        "status.offline": pgettext("table", "Offline"),
        "status.queued": pgettext(
            "table", "Not connected – your changes will be sent on reconnect"
        ),
        "zoom.in": pgettext("table", "Zoom in"),
        "zoom.out": pgettext("table", "Zoom out"),
        "zoom.fit": pgettext("table", "Show everything (Home)"),
        "snap.toggle": pgettext("table", "Snap to grid"),
        "upload.busy": pgettext("table", "Uploading…"),
        "upload.unsupported": pgettext("table", "Unsupported file type: {type}"),
        "upload.unreadable": pgettext("table", "The image could not be read"),
        "upload.tooLarge": pgettext(
            "table", "{name} is too large ({size} MB); the limit is {limit} MB"
        ),
        "transform.rotate": pgettext("table", "Rotate (Shift: 15° steps)"),
        "sound.enable": pgettext("table", "Click to enable sound"),
        "media.play": pgettext("table", "Play"),
        "media.pause": pgettext("table", "Pause"),
        "media.stop": pgettext("table", "Stop"),
        "media.loop": pgettext("table", "Loop"),
        "media.volume": pgettext("table", "Volume"),
        "media.mute": pgettext("table", "Mute for me"),
        "media.unmute": pgettext("table", "Unmute"),
        "media.seek": pgettext("table", "Position"),
        "media.untitled": pgettext("table", "Untitled"),
        "map.title": pgettext("table", "Battlemap"),
        "map.use": pgettext("table", "Use as battlemap"),
        "map.grid": pgettext("table", "Show grid"),
        "map.size": pgettext("table", "Cell size"),
        "map.offsetX": pgettext("table", "Offset X"),
        "map.offsetY": pgettext("table", "Offset Y"),
        "map.color": pgettext("table", "Line colour"),
        "map.opacity": pgettext("table", "Opacity"),
        "map.fit": pgettext("table", "Fit grid to a cell"),
        "map.fitHint": pgettext(
            "table", "Drag a rectangle over exactly one cell of the map (Esc cancels)"
        ),
        "map.fitCancel": pgettext("table", "Cancel"),
        "inspector.title": pgettext("table", "Object"),
        "inspector.titleMany": pgettext("table", "{count} objects"),
        "inspector.name": pgettext("table", "Name"),
        "inspector.hidden": pgettext("table", "Hidden from players"),
        "inspector.locked": pgettext("table", "Locked"),
        "inspector.layer": pgettext("table", "Layer"),
        "inspector.controlledBy": pgettext("table", "Controlled by"),
        "inspector.noPlayers": pgettext("table", "No players in this campaign"),
        "inspector.front": pgettext("table", "Bring to front"),
        "inspector.back": pgettext("table", "Send to back"),
        "layer.map": pgettext("table", "Map"),
        "layer.objects": pgettext("table", "Objects"),
        "layer.tokens": pgettext("table", "Tokens"),
        "border.title": pgettext("table", "Token border"),
        "border.color": pgettext("table", "Colour"),
        "border.width": pgettext("table", "Width"),
        "border.style": pgettext("table", "Style"),
        "border.glow": pgettext("table", "Glow"),
        "border.shape": pgettext("table", "Shape"),
        "border.solid": pgettext("table", "Solid"),
        "border.double": pgettext("table", "Double"),
        "border.dashed": pgettext("table", "Dashed"),
        "border.glowStyle": pgettext("table", "Glow"),
        "shape.round": pgettext("table", "Round"),
        "shape.square": pgettext("table", "Square"),
        "menu.hide": pgettext("table", "Hide from players"),
        "menu.show": pgettext("table", "Show to players"),
        "menu.lock": pgettext("table", "Lock"),
        "menu.unlock": pgettext("table", "Unlock"),
        "menu.front": pgettext("table", "Bring to front"),
        "menu.back": pgettext("table", "Send to back"),
        "menu.toLayer": pgettext("table", "Move to layer: {layer}"),
        "menu.delete": pgettext("table", "Delete"),
        "menu.addNote": pgettext("table", "Add a note here"),
        "badge.hidden": pgettext("table", "Hidden from players"),
        "badge.locked": pgettext("table", "Locked"),
        "tokens.open": pgettext("table", "Tokens"),
        "tokens.title": pgettext("table", "Campaign tokens"),
        "tokens.search": pgettext("table", "Search…"),
        "tokens.reload": pgettext("table", "Reload"),
        "tokens.loading": pgettext("table", "Loading…"),
        "tokens.empty": pgettext("table", "No matching characters"),
        "tokens.error": pgettext("table", "Could not load the token list: {message}"),
        "tokens.hint": pgettext(
            "table", "Drag onto the table, or click to place in the middle"
        ),
        "tokens.characters": pgettext("table", "Player characters"),
        "tokens.npcs": pgettext("table", "NPCs"),
        "tokens.foes": pgettext("table", "Foes"),
        "tokens.health": pgettext("table", "Health {value} / {max}"),
        "tokens.close": pgettext("table", "Close"),
    }

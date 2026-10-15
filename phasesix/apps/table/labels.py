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
    }

"""Turn the hidden notes whose name ends in "(GM)", "(SL)" or "(Spielleitung)"
into GM info, as ``object.convert`` does (``apps/table/convert.py``).

Self-contained on purpose: the rules are copied here, so later changes to the
app code don't change what this migration did. The name loses its suffix (a
blank one takes the text's first line), the text stays, the note's look,
size, rotation and controllers go, and the pin sits 24 px right of and below
the note's top-left corner. A note whose text is longer than GM info takes
(``MAX_TEXT``) stays a note, as ``object.convert`` refuses it; none of the
existing data is that long.

The reverse does nothing: it can't tell these from GM info made since, and the
kind exists before this migration too. "Convert to note" (``object.convert``)
or the MCP's ``convert_to`` turns any of them back into a hidden note.
"""

import re

from django.db import migrations

GM_SUFFIX = re.compile(r"\s*\((?:GM|SL|Spielleitung)\)\s*$")
HEADING = re.compile(r"^#{1,6}\s+")
ANCHOR_OFFSET = 24
SIZE = 32
MAX_TEXT = 64 * 1024 // 4 - 256
MAX_NAME = 120
MAX_COORDINATE = 1_000_000


def first_line(text):
    for line in text.splitlines():
        line = line.strip()
        if line:
            return HEADING.sub("", line).lstrip("#").strip("*_ ")
    return ""


def clamp(value):
    return max(-MAX_COORDINATE, min(MAX_COORDINATE, value))


def convert_gm_notes(apps, schema_editor):
    TableObject = apps.get_model("table", "TableObject")
    notes = TableObject.objects.filter(
        kind="note", hidden=True, name__regex=r"\((GM|SL|Spielleitung)\)\s*$"
    )
    for note in notes.iterator():
        data = note.data if isinstance(note.data, dict) else {}
        text = data.get("text") if isinstance(data.get("text"), str) else ""
        if len(text) > MAX_TEXT:
            continue
        name = GM_SUFFIX.sub("", note.name).strip() or first_line(text)
        note.kind = "gminfo"
        note.name = name.strip()[:MAX_NAME]
        note.x = clamp(round(note.x + ANCHOR_OFFSET - SIZE / 2, 2))
        note.y = clamp(round(note.y + ANCHOR_OFFSET - SIZE / 2, 2))
        note.width = note.height = SIZE
        note.rotation = 0
        note.layer = "objects"
        note.fogged = False
        note.data = {"text": text, "icon": "info", "section": False}
        note.save(
            update_fields=[
                "kind",
                "name",
                "x",
                "y",
                "width",
                "height",
                "rotation",
                "layer",
                "fogged",
                "data",
            ]
        )
        note.controlled_by.clear()


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0029_gminfo_kind"),
    ]

    operations = [
        migrations.RunPython(convert_gm_notes, migrations.RunPython.noop),
    ]

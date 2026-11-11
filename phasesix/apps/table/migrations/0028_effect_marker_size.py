import math

from django.db import migrations

# The fixed size every marker had before effects became areas.
OLD_SIZE = 64
# The size a new effect gets (Table.js addMarker): three cells of the battlemap
# under it, else this.
DEFAULT_SIZE = 200
DEFAULT_CELLS = 3


def _grid_size(obj):
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None
    if not isinstance(grid, dict) or grid.get("enabled") is False:
        return None
    size = grid.get("size")
    if isinstance(size, bool) or not isinstance(size, int | float) or size <= 0:
        return None
    return max(8.0, float(size))


def _contains(obj, x, y):
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    angle = math.radians(-obj.rotation)
    dx, dy = x - cx, y - cy
    local_x = dx * math.cos(angle) - dy * math.sin(angle)
    local_y = dx * math.sin(angle) + dy * math.cos(angle)
    return abs(local_x) <= obj.width / 2 and abs(local_y) <= obj.height / 2


def grow_old_effects(apps, schema_editor):
    """Effect markers still at the old symbol size get an area effect's
    default size, centred where they were."""
    TableObject = apps.get_model("table", "TableObject")
    effects = TableObject.objects.filter(
        kind="marker", data__group="effect", width=OLD_SIZE, height=OLD_SIZE
    )
    for marker in effects:
        cx, cy = marker.x + marker.width / 2, marker.y + marker.height / 2
        maps = TableObject.objects.filter(table_id=marker.table_id, layer="map").order_by(
            "-z", "-created_at"
        )
        size = DEFAULT_SIZE
        for obj in maps:
            cell = _grid_size(obj)
            if cell and _contains(obj, cx, cy):
                size = DEFAULT_CELLS * cell
                break
        marker.x = round(cx - size / 2, 2)
        marker.y = round(cy - size / 2, 2)
        marker.width = marker.height = size
        marker.save(update_fields=["x", "y", "width", "height"])


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0027_add_marker_kind"),
    ]

    operations = [
        # Backwards the effects keep their size: it is valid for them either way.
        migrations.RunPython(grow_old_effects, migrations.RunPython.noop),
    ]

"""Fill the character sheet PDF of the rulebook project with a character's values.

The LaTeX project (phasesix-rulebook) builds the character sheet with invisible
AcroForm text fields and checkboxes on every write-in element and uploads it to
``WorldBook.character_sheet_pdf_<language>``. The field names are defined in
``sheets/charactersheet.tex`` there; ``character_sheet_values`` returns a value for
each of them. pypdf fills the fields, so the result stays editable in a PDF viewer.
"""

import io
import re
import textwrap

from django.utils.html import strip_tags
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import override, pgettext
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

from apps.characters.models import civic_stars_for
from apps.characters.sheet_tab import template_shadows
from apps.rulebook.models import WorldBook
from apps.rules.models import Extension
from phasesix.utils import strip_wiki_tags

CHECKBOX_ON = "/Yes"

# Average Helvetica glyph width relative to the font size. Good enough to cut
# text to the width of a field without loading font metrics.
AVERAGE_CHAR_WIDTH = 0.5

DA_FONT_SIZE_RE = re.compile(r"/\w+\s+([\d.]+)\s+Tf")
MARKDOWN_RE = re.compile(r"[*_#>`~]+")


def field_key(name):
    """Turn a model name (``Hand to Hand Combat``) into a field name part."""
    return slugify(name)


def character_sheet_world_book(character):
    """The world book whose sheet fits the character, falling back to PhaseSix."""
    world_books = WorldBook.objects.select_related("world__extension")
    world_extension = character.world
    if world_extension is not None:
        world_book = world_books.filter(world__extension=world_extension).first()
        if world_book is not None:
            return world_book
    return world_books.filter(world__extension__identifier="phasesix").first()


def _lines(prefix, entries):
    """Map entries to the numbered line fields ``prefix-1``, ``prefix-2``, ..."""
    return {f"{prefix}-{i}": entry for i, entry in enumerate(entries, start=1)}


def _body_modification_line(row, power):
    """The modification's name, marked when an energy deficit takes it
    offline or it is switched off (``apps.characters.energy``)."""
    state = power.state(row)
    if state == "offline":
        return f"{row.body_modification} ({pgettext('body modification', 'offline')})"
    if state == "off":
        return f"{row.body_modification} ({pgettext('body modification', 'off')})"
    return str(row.body_modification)


def _rows(prefix, rows):
    """Map table rows to the cell fields ``prefix-row-column``."""
    values = {}
    for r, row in enumerate(rows, start=1):
        for c, cell in enumerate(row, start=1):
            values[f"{prefix}-{r}-{c}"] = cell
    return values


def _plain_text(value):
    if not value:
        return ""
    text = strip_tags(strip_wiki_tags(value))
    return " ".join(MARKDOWN_RE.sub("", text).split())


def _join(values, separator=", "):
    return separator.join(str(v) for v in values if v not in (None, ""))


def _condition_values(character):
    """The ticked condition boxes, ``condition-<field_key(name_en)>``
    (condition-dying, condition-exhausted, ...)."""
    return {
        f"condition-{field_key(status.status_effect.name_en)}": True
        for status in character.characterstatuseffect_set.select_related(
            "status_effect"
        )
    }


def _character_values(character, user):
    values = {
        "name": character.name,
        "lineage": character.lineage_and_variant,
        "profession": _join(
            t.template
            for t in character.charactertemplate_set.filter(
                template__category__name_en="Occupation"
            ).select_related("template")
        ),
        "player": character.created_by.username if character.created_by else "",
        "campaign": character.viewable_campaign(user) or "",
        "reputation": character.reputation,
        "free-reputation": character.reputation_available,
        "actions": character.actions,
        "minimum-roll": character.minimum_roll,
        "evasion": character.evasion,
        "size": character.size or "",
        "weight": character.weight or "",
        "birthdate": character.date_of_birth or "",
        "description": _plain_text(character.shown_text(user).plain),
    }
    try:
        values["era"] = character.get_epoch()
    except Extension.DoesNotExist:
        values["era"] = ""

    protection = [
        p["riot_gear_protection"].protection_type.letter or "?"
        for p in character.total_protection_available
        for _ in range(p["available_protection"])
    ]
    values.update(_lines("protection", protection))

    values.update(_condition_values(character))

    for character_attribute in character.characterattribute_set.select_related(
        "attribute"
    ):
        values[f"attribute-{character_attribute.attribute.identifier}"] = (
            character_attribute.value
        )
    skill_values = {}
    for character_skill in character.characterskill_set.select_related("skill"):
        skill_values[character_skill.skill_id] = character_skill.value
        values[f"skill-{field_key(character_skill.skill.name_en)}"] = (
            character_skill.value
        )

    values.update(
        _lines(
            "shadows",
            [
                shadow.name
                for shadow in template_shadows(
                    character,
                    character.templates_with_rules.select_related("template__category"),
                )
            ],
        )
    )
    values.update(
        _lines(
            "knowledge",
            [
                f"{knowledge} ({knowledge.skill}) "
                f"{modifier}+{skill_values.get(knowledge.skill_id, 0)}"
                for knowledge, modifier in character.knowledge_dict().items()
            ],
        )
    )
    return values


def broken_note():
    """The note of a weapon, armour or shield at 0 % condition (``is_broken``)."""
    return pgettext("gear condition", "Broken")


def _gear_values(character):
    values = {}
    weapons = []
    for character_weapon in character.characterweapon_set.with_weapon():
        keywords = character_weapon.modified_keywords
        broken = character_weapon.is_broken
        weapons.append(
            [
                character_weapon.weapon.name,
                # A broken weapon has no attack (and parry) dice.
                ""
                if broken
                else _join(
                    f"{mode.name} {character_weapon.value_for_attack_mode(mode)}"
                    for mode in character_weapon.weapon.attack_modes.all()
                ),
                _join(
                    f"{k['name']} {k['value']}"
                    for k in keywords.values()
                    if k["show_in_summary"]
                ),
                f"{character_weapon.capacity_available}/{character_weapon.capacity}"
                if "capacity" in keywords
                else "",
                f"{keywords['range_meter']['value']} m"
                if "range_meter" in keywords
                else "",
                _join(
                    [
                        *(m.name for m in character_weapon.modifications.all()),
                        broken_note() if broken else "",
                    ]
                ),
            ]
        )
    values.update(_rows("weapons", weapons))

    riot_gear = []
    for character_riot_gear in character.characterriotgear_set.with_gear():
        gear = character_riot_gear.riot_gear
        broken = character_riot_gear.is_broken
        riot_gear.append(
            [
                gear.name,
                # Broken: no protection, but it still encumbers.
                ""
                if broken
                else _join(
                    f"{p.protection_type.letter or p.protection_type.name}{p.value}"
                    for p in gear.riotgearprotection_set.select_related(
                        "protection_type"
                    )
                ),
                gear.encumbrance,
                broken_note() if broken else "",
                "x" if character_riot_gear.is_equipped else "",
            ]
        )
    values.update(_rows("riot-gear", riot_gear))

    if character.currency_map is not None:
        values["currency"] = character.currency_map
        values["money"] = _join(
            f"{quantity} {unit}"
            for unit in character.currency_map.currencymapunit_set.all()
            if (quantity := character.currency_quantity(unit))
        )

    items = [
        f"{i.quantity}× {i.item}" if i.quantity != 1 else str(i.item)
        for i in character.characteritem_set.select_related("item")
    ]
    values.update(_lines("items-left", items[:8]))
    values.update(_lines("items-right", items[8:]))
    values.update(
        _lines(
            "languages",
            [cl.language for cl in character.characterlanguage_set.all()],
        )
    )
    values.update(
        _lines(
            "contacts",
            [
                f"{c.name} ({c.occupation})" if c.occupation else c.name
                for c in character.contact_set.select_related("occupation")
            ],
        )
    )
    return values


def _extension_values(character):
    values = {}
    enabled = character.extension_enabled

    if enabled.get("magic"):
        values["spell-points"] = character.spell_points
        spells = []
        for spell in character.characterspell_set.select_related("spell"):
            spells.append(
                [
                    spell.name,
                    _join([spell.spell_type, spell.variant], " / "),
                    spell.arcana_cost,
                    spell.power,
                    spell.range,
                    spell.actions,
                    _join([spell.duration, spell.duration_unit_name], " "),
                    "x" if spell.needs_concentration else "",
                    _join(st for st in spell.characterspelltemplate_set.all()),
                ]
            )
        values.update(_rows("spells", spells))

    if enabled.get("pantheon"):
        values["deity"] = character.entity or ""
        values["attitude"] = character.attitude
        values["grace"] = character.grace

    if enabled.get("bodymod"):
        values["biostrain"] = character.bio_strain
        values["energy-produced"] = character.energy_produced
        values["energy-consumed"] = character.energy_consumed
        modifications = character.characterbodymodification_set.select_related(
            "body_modification", "socket_location"
        )
        power = character.body_modification_power()
        for location in (
            "head",
            "torso",
            "left_arm",
            "right_arm",
            "left_leg",
            "right_leg",
        ):
            prefix = f"bodymod-{location.replace('_', '-')}"
            values[f"{prefix}-slots"] = character.sockets(location)
            values.update(
                _lines(
                    prefix,
                    [
                        _body_modification_line(m, power)
                        for m in modifications
                        if m.socket_location.identifier == location
                    ],
                )
            )

    if enabled.get("horror"):
        values["base-stress"] = character.calculated_base_stress
        values["max-stress"] = character.max_stress
        values["consumed-by-dread"] = character.is_consumed_by_dread
        values.update(_lines("quirks", [q.name for q in character.quirks]))

    if enabled.get("project2070"):
        values.update(_civic_values(character))
    return values


#: The civic score's star checkboxes on the Sternlos sheet (``civic-star-1`` ...).
CIVIC_STAR_FIELDS = 5


def _civic_values(character):
    """The civic score (``civic-score``, 0..100) and its stars: the first
    ``civic_stars`` of ``civic-star-1`` ... ``civic-star-5`` ticked."""
    # The score once: each read of civic_score computes its breakdown.
    score = character.civic_score
    stars = civic_stars_for(score)
    return {
        "civic-score": score,
        **{
            f"civic-star-{star}": star <= stars
            for star in range(1, CIVIC_STAR_FIELDS + 1)
        },
    }


#: The fuel gauge's checkboxes on the sheet (``vehicle-N-fuel-<name>``) by level.
FUEL_FIELDS = ((3, "full"), (2, "half"), (1, "reserve"), (0, "empty"))


def _protection_text(pools):
    return " ".join(
        f"{pool.protection_type.letter or pool.protection_type.name}{pool.available}"
        for pool in pools
        if pool.available
    )


def _damage_text(row):
    results = []
    if row.engine_hits:
        results.append(f"{pgettext('vehicle damage', 'Drive')} {-row.engine_hits}")
    if row.steering_hits:
        results.append(f"{pgettext('vehicle damage', 'Steering')} {-row.steering_hits}")
    if row.is_burning:
        results.append(_("Burning"))
    return _join(results)


def _mount_rows(panel):
    """The sheet's mount table: machinery (or the empty mount), the attack dice
    per mode (the narrow column holds the numbers, the notes name the modes),
    range, notes."""
    attacks = {}
    for roll in panel.rolls:
        if roll.key.startswith("attack-"):
            installed_pk = int(roll.key.split("-")[1])
            mode = roll.label.rsplit(": ", 1)[-1]
            attacks.setdefault(installed_pk, []).append((mode, roll.dice))
    rows = []
    for slot in [*panel.slots, *panel.extra_slots]:
        machinery = slot.machinery
        weapon = machinery.weapon if machinery else None
        modes = attacks.get(slot.installed.pk, []) if slot.installed else []
        range_meter = ""
        if weapon is not None:
            for keyword in weapon.weaponkeyword_set.all():
                if keyword.keyword.identifier == "range_meter":
                    range_meter = f"{keyword.value} m"
        rows.append(
            [
                _join([machinery, weapon], " / ")
                if machinery
                else f"{slot.mount.get_kind_display()} {slot.mount.size}",
                " / ".join(str(dice) for _mode, dice in modes),
                range_meter,
                _join(
                    [
                        slot.mount.name,
                        " / ".join(mode for mode, _dice in modes),
                        pgettext("installed part", "Failed")
                        if not slot.is_operational
                        else "",
                    ]
                ),
            ]
        )
    return rows


def _vehicle_values(character):
    """The sheet's vehicle page (rulebook ``\\VehiclePanel``, ``\\DronesPanel``):
    the first two vehicles that are not drones in ``vehicle-1``/``vehicle-2``
    with their effective values (``vehicle_values``), the drones and any further
    vehicles as rows of the ``drones`` table."""
    from apps.characters.vehicle_sheet import vehicle_panels
    from apps.vehicles.rules import uses_fuel

    panels = vehicle_panels(character)
    if not panels:
        return {}
    vehicles = [p for p in panels if p.vehicle.type.kind != "drone"]
    table = [p for p in panels if p.vehicle.type.kind == "drone"] + vehicles[2:]
    values = {}
    for number, panel in enumerate(vehicles[:2], start=1):
        prefix = f"vehicle-{number}"
        row, effective, vehicle = panel.row, panel.values, panel.vehicle
        values.update(
            {
                f"{prefix}-name": row.display_name,
                f"{prefix}-type": vehicle.type,
                f"{prefix}-drive": vehicle.get_drive_display(),
                f"{prefix}-handling": f"{effective.handling:+d}",
                # The top speed ("Höchsttempo") and the tempo it goes at now.
                f"{prefix}-speed": effective.speed,
                f"{prefix}-current-speed": effective.current_speed,
                f"{prefix}-size": effective.size,
                f"{prefix}-sensors": effective.sensors,
                f"{prefix}-autopilot": vehicle.autopilot or "",
                f"{prefix}-seats": vehicle.seats,
                f"{prefix}-cargo": vehicle.cargo,
                f"{prefix}-structure": effective.structure,
                f"{prefix}-structure-max": effective.structure_max,
                f"{prefix}-shields": effective.shields if effective.shields_max else "",
                f"{prefix}-damage": _damage_text(row),
            }
        )
        # Only a vehicle with an engine keeps a fuel gauge: the others leave it blank.
        for level, name in FUEL_FIELDS:
            values[f"{prefix}-fuel-{name}"] = uses_fuel(vehicle) and row.fuel == level
        values.update(
            _lines(
                f"{prefix}-protection",
                [
                    pool.protection_type.letter or "?"
                    for pool in panel.protection
                    for _point in range(pool.available)
                ],
            )
        )
        values.update(_rows(f"{prefix}-mounts", _mount_rows(panel)))
    values.update(
        _rows(
            "drones",
            [
                [
                    panel.row.display_name,
                    f"{panel.values.handling:+d}",
                    panel.values.speed,
                    panel.values.size,
                    f"{panel.values.structure}/{panel.values.structure_max}",
                    _protection_text(panel.protection),
                    panel.values.sensors,
                    panel.vehicle.autopilot or "",
                    _join([panel.vehicle.type, _damage_text(panel.row)]),
                    # Column 10: the current tempo (column 3 is the top speed).
                    panel.values.current_speed,
                ]
                for panel in table
            ],
        )
    )
    return values


def character_sheet_values(character, language, user):
    """Return ``{field name: value}`` for the character sheet in ``language``, as
    ``user`` may see it (the campaign only if they may view it).

    Line groups (``items-left-1`` ...) and table cells may list more entries than
    the sheet has fields; ``fill_character_sheet`` drops the extra ones.
    """
    with override(language):
        return {
            **_character_values(character, user),
            **_gear_values(character),
            **_extension_values(character),
            **_vehicle_values(character),
        }


def _field_layout(reader):
    """Return ``{field name: (width, font size, is checkbox)}`` of all widgets."""
    layout = {}
    for page in reader.pages:
        for annotation in page.get("/Annots") or []:
            widget = annotation.get_object()
            name = widget.get("/T")
            if name is None:
                continue
            x1, _y1, x2, _y2 = (float(v) for v in widget["/Rect"])
            match = DA_FONT_SIZE_RE.search(str(widget.get("/DA", "")))
            font_size = float(match.group(1)) if match else 10.0
            layout[str(name)] = (abs(x2 - x1), font_size, widget.get("/FT") == "/Btn")
    return layout


def _fit(text, width, font_size):
    """Cut text that would overflow a field of the given width."""
    max_chars = max(1, int(width / (font_size * AVERAGE_CHAR_WIDTH)))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "..."


def _wrap_into_lines(values, layout, prefix):
    """Spread a long text over the numbered line fields ``prefix-1`` ..."""
    text = values.pop(prefix, "")
    line_fields = []
    while f"{prefix}-{len(line_fields) + 1}" in layout:
        line_fields.append(f"{prefix}-{len(line_fields) + 1}")
    if not text or not line_fields:
        return
    width, font_size, _ = layout[line_fields[0]]
    max_chars = max(1, int(width / (font_size * AVERAGE_CHAR_WIDTH)))
    lines = textwrap.wrap(text, max_chars)
    if len(lines) > len(line_fields):
        lines = lines[: len(line_fields)]
        lines[-1] = _fit(lines[-1] + " ...", width, font_size)
    values.update(zip(line_fields, lines, strict=False))


def fill_character_sheet(sheet_file, values):
    """Fill the sheet PDF (a file-like object) with values and return the PDF bytes.

    Values for fields the sheet does not have are ignored, so one set of values
    works for the sheets of every world.
    """
    reader = PdfReader(sheet_file)
    layout = _field_layout(reader)
    values = dict(values)
    _wrap_into_lines(values, layout, "description")

    text_values = {}
    checked = set()
    for name, value in values.items():
        if name not in layout or value in (None, ""):
            continue
        width, font_size, is_checkbox = layout[name]
        if is_checkbox:
            if value:
                checked.add(name)
            continue
        text_values[name] = _fit(str(value), width, font_size)

    writer = PdfWriter(clone_from=reader)
    for page in writer.pages:
        writer.update_page_form_field_values(page, text_values, auto_regenerate=False)
        for annotation in page.get("/Annots") or []:
            widget = annotation.get_object()
            if widget.get("/T") in checked:
                widget[NameObject("/V")] = NameObject(CHECKBOX_ON)
                widget[NameObject("/AS")] = NameObject(CHECKBOX_ON)
    writer.set_need_appearances_writer(True)

    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def render_character_sheet(character, language, user):
    """Return the filled character sheet PDF as bytes for ``user``, or None if none is
    uploaded."""
    world_book = character_sheet_world_book(character)
    if world_book is None:
        return None
    sheet = getattr(world_book, f"character_sheet_pdf_{language}", None)
    if not sheet:
        return None
    with sheet.open("rb") as sheet_file:
        return fill_character_sheet(
            io.BytesIO(sheet_file.read()),
            character_sheet_values(character, language, user),
        )

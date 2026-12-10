"""A character's contacts and foes (companions and familiars), as on the sheet.

Contacts have no catalog: they are written like the sheet's contact form
(name, occupation template, description), within the open contact slots of
a player character; a plot NPC may have any number of them.
Foes come from the sheet's object modal (``FoeObject``); a row takes the
fields of the sheet's foe form, its health stays on the sheet.
"""

from django.core.exceptions import ValidationError
from django.db.models import F, Value
from django.db.models.functions import Least
from django.utils.translation import get_language

from apps.characters.character_objects import FoeObject
from apps.characters.models import CharacterFoe, Contact
from apps.homebrew.models import homebrew_for_character
from apps.knowledge.docs import assign, check_ranges, link
from apps.knowledge.kinds.character_relations import (
    Relation,
    SheetObjectRelation,
    catalog_object,
    relation_patterns,
)
from apps.knowledge.kinds.character_traits import sheet_limit
from apps.knowledge.kinds.data import _short


def occupations(character, user):
    """The occupation templates the sheet's contact form offers ``character``
    when ``user`` edits it (``ContactForm``): canon ones and the homebrew
    ``user`` may give it (``homebrew_for_character``)."""
    field = Contact._meta.get_field("occupation")
    templates = field.related_model.objects.filter(
        **field.get_limit_choices_to()
    ).for_extensions(character.extensions)
    return homebrew_for_character(templates, character, user).order_by(
        f"name_{get_language()}"
    )


class ContactsRelation(Relation):
    name = "contacts"
    title = "Contacts"
    singular = "contact"
    model = Contact
    text_fields = {
        "name": "The contact's name, at most 80 characters (required).",
        "description": "Who they are and how the character knows them, as Markdown.",
    }

    def hints(self, character):
        choices = ", ".join(
            f"{t.name} (id {t.pk})" for t in occupations(character, self.user)
        )
        return {
            **self.text_fields,
            "occupation": "The id of the contact's occupation, or null; "
            f"choices: {choices or 'none'}.",
        }

    def create_hints(self, character):
        return self.hints(character)

    def field_hints(self, row):
        return self.hints(row.character)

    def assign_fields(self, character, row, fields):
        fields = dict(fields)
        if "occupation" in fields:
            value = fields.pop("occupation")
            row.occupation = None
            if value is not None:
                row.occupation = catalog_object(
                    occupations(character, self.user),
                    value,
                    "occupation",
                    f"the occupation choices in the fields of "
                    f"{self.index_link(character)}",
                )
        assign(row, fields, tuple(self.hints(character)))

    def adding_note(self, character):
        if not character.has_contact_limit:
            return "An NPC has no contact limit: add as many as the plot needs."
        return None

    def create(self, character, fields):
        limit = (
            sheet_limit(character, "max_contacts")
            if character.has_contact_limit
            else None
        )
        count = character.contact_set.count()
        if limit is not None and count >= limit:
            raise ValidationError(
                f"{character.name} already has {count} of {limit} contacts; the "
                f"sheet has no open contact slot."
            )
        row = Contact(character=character)
        self.assign_fields(character, row, fields)
        row.full_clean()
        row.save()
        return row

    def update(self, character, row, fields):
        self.assign_fields(character, row, fields)
        row.save()

    def rows(self, character):
        return character.contact_set.select_related("occupation")

    def row_title(self, row):
        return row.name

    def describe_row(self, row):
        parts = [
            str(row.occupation) if row.occupation else "",
            _short(row.description, 120),
        ]
        return ": ".join(part for part in parts if part) or None

    def row_values(self, row):
        return {"occupation": row.occupation_id}

    def row_body(self, row):
        return row.description or ""


class FoesRelation(SheetObjectRelation):
    name = "foes"
    title = "Foes"
    singular = "foe"
    model = CharacterFoe
    catalog_field = "foe"
    character_object = FoeObject
    fields = {
        "name": "A name of this foe or familiar, at most 30 characters, or null "
        "for the foe's name.",
        "max_health": "Maximum health, 1 to 1000.",
        "is_familiar": "true for a familiar of the character.",
    }

    def rows(self, character):
        return super().rows(character).select_related("foe__type")

    def catalog(self, character):
        return (
            super()
            .catalog(character)
            .select_related("type")
            .order_by("type", f"name_{get_language()}")
        )

    def update(self, character, row, fields):
        assign(row, fields, tuple(self.fields))
        check_ranges(row, fields, {"max_health": (1, 1000)})
        changed = list(fields)
        if "max_health" in fields:
            # The sheet's form leaves health above a lowered maximum. Lowered
            # in the database, from the health there, so a wound at the same
            # moment is kept.
            row.health = Least(F("health"), Value(row.max_health))
            changed.append("health")
        # Only what this write changes: a full save would write back the
        # spent protection as loaded, losing a spend at the same moment.
        row.save(update_fields=changed)
        if "max_health" in fields:
            row.refresh_from_db(fields=["health"])

    def row_title(self, row):
        return str(row)

    def section(self, obj):
        return str(obj.type)

    def describe_catalog(self, obj):
        return f"health {obj.health}"

    def describe_row(self, row):
        text = f"{row.foe.name}, health {row.health}/{row.max_health}"
        return text + (", familiar" if row.is_familiar else "")

    def row_values(self, row):
        return {
            "foe": link("foe", slug=row.foe.slug),
            "health": row.health,
            "max_health": row.max_health,
            "is_familiar": row.is_familiar,
        }


patterns = relation_patterns(ContactsRelation, FoesRelation)

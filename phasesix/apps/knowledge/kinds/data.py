"""Game data: characters with their notes, foes and campaigns.

Game values are shown as read-only lists; ``write`` only ever takes the text
fields named in ``fields``.
"""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.text import Truncator

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterNote
from apps.knowledge.docs import (
    Doc,
    Entry,
    assign,
    document,
    index,
    link,
    participated_campaigns,
    searcher,
)
from apps.plots.models import Plot
from apps.rules.models import Foe
from apps.worlds.models import World

PROMPT_NOTES = """\
Game values (attributes, skills, health, gear, foe stats) are read-only; \
players change them on the character sheet. You can write a character's name \
and description, its notes, and, as game master, a campaign's name and \
abstract. Private notes are visible only to those who may edit the character."""

SEARCH_LIMIT = 30


def _short(text, length=160):
    return Truncator(" ".join(str(text or "").split())).chars(length) or None


def _world_path(extensions):
    """The path of the active world one of ``extensions`` belongs to."""
    world = (
        World.objects.filter(extension__in=extensions, is_active=True)
        .exclude(slug=None)
        .order_by("pk")
        .first()
    )
    # Written out: the world routes live in another kind module.
    return f"/worlds/{world.slug}.md" if world else None


def _plot_path(plot_id):
    return f"/plots/{plot_id}.md" if plot_id else None


# Characters


def editable_plots(user):
    """Plots ``user`` may edit (``Plot.may_edit``) as a queryset."""
    scope = Q(campaign__created_by=user)
    if user.is_staff:
        scope |= Q(campaign__isnull=True)
    return Plot.objects.filter(scope)


def listed_characters(user):
    """Own characters, the PCs of participated campaigns, NPCs of editable plots.

    A player's campaign NPCs are left out: ``may_view_sheet`` hides them.
    """
    return Character.objects.filter(
        Q(created_by=user)
        | Q(campaign__in=participated_campaigns(user))
        | Q(campaign__isnull=True, plot__in=editable_plots(user))
    ).distinct()


def character_entry(character):
    campaign = character.pc_or_npc_campaign
    kind = "NPC" if character.is_plot_npc else "PC"
    description = f"{kind}, {campaign.name}" if campaign else kind
    return Entry(link("character", slug=character.slug), character.name, description)


def readable_character(user, slug):
    character = get_object_or_404(Character, slug=slug)
    if not character.may_view_sheet(user):
        raise PermissionDenied("You may not view this character.")
    return character


def visible_notes(character, user):
    notes = character.characternote_set.all()
    if not character.may_edit(user):
        notes = notes.filter(is_private=False)
    return notes


class CharactersIndex(Doc):
    def read(self):
        own, players, npcs = [], [], []
        characters = listed_characters(self.user).select_related(
            "campaign", "plot__campaign"
        )
        for character in characters.order_by("name"):
            if character.created_by_id == self.user.pk:
                own.append(character_entry(character))
            elif character.is_plot_npc:
                npcs.append(character_entry(character))
            else:
                players.append(character_entry(character))
        sections = {
            "Your characters": own,
            "Characters of your campaigns": players,
            "NPCs of your plots": npcs,
        }
        return index("Characters", sections)


def _values(character):
    """Compact read-only game values of ``character`` as Markdown bullets."""
    attributes = list(character.characterattribute_set.select_related("attribute"))
    by_attribute = {a.attribute_id: a.value for a in attributes}
    skills = character.skills.select_related("skill").distinct()
    protection = [
        f"{p['riot_gear_protection'].protection_type.name} "
        f"{p['available_protection']}/{p['riot_gear_protection'].value}"
        for p in character.total_protection_available
    ]
    weapons = character.characterweapon_set.select_related("weapon")
    riot_gear = character.characterriotgear_set.select_related("riot_gear")
    items = character.characteritem_set.select_related("item")
    templates = character.charactertemplate_set.select_related("template")
    lines = {
        "Attributes": [f"{a.attribute.name} {a.value}" for a in attributes],
        "Skills": [
            f"{s.skill.name} "
            f"{s.base_value + by_attribute.get(s.skill.reference_attribute_1_id, 0)}"
            for s in skills
        ],
        "Health": [
            f"{character.health}/{character.max_health}",
            f"boost {character.boost}",
        ],
        "Arcana": [f"{character.arcana}/{character.max_arcana}"],
        "Stress": [f"{character.stress}"],
        "Protection": [f"base {character.base_protection}", *protection],
        "Templates": [t.template.name for t in templates],
        "Weapons": [w.weapon.name for w in weapons],
        "Armor": [
            g.riot_gear.name + (" (equipped)" if g.is_equipped else "")
            for g in riot_gear
        ],
        "Items": [
            f"{i.item.name} x{i.quantity}" if i.quantity != 1 else i.item.name
            for i in items
        ],
    }
    return "\n".join(
        f"* {label}: {', '.join(values)}" for label, values in lines.items() if values
    )


class CharacterDoc(Doc):
    fields = {
        "name": "The character's name.",
        "description": "Appearance, background and personality, as Markdown.",
    }

    def read(self):
        character = readable_character(self.user, self.slug)
        editable = character.may_edit(self.user)
        campaign = character.pc_or_npc_campaign
        notes = "\n\n".join(
            f"### [{note.subject or 'Note'}]"
            f"({link('note', character=character.slug, id=note.pk)})"
            + (" (private)" if note.is_private else "")
            + f"\n\n{note.text.strip()}"
            for note in visible_notes(character, self.user)
        )
        body = "\n\n".join(
            [
                character.description or "",
                "## Game values\n\nRead-only.\n\n" + _values(character),
                "## Notes\n\n" + (notes or "No notes."),
            ]
        )
        return document(
            "character",
            character.name,
            body,
            description=character_entry(character).description,
            resource=character.get_absolute_url(),
            editable=editable,
            fields=self.fields if editable else {},
            campaign=link("campaign", slug=campaign.slug) if campaign else None,
            plot=_plot_path(character.plot_id),
            lineage=character.lineage.name,
            is_npc=character.is_plot_npc,
            notes=link("notes", character=character.slug),
        )

    def write(self, fields):
        character = readable_character(self.user, self.slug)
        if not character.may_edit(self.user):
            raise PermissionDenied("You may not edit this character.")
        assign(character, fields, tuple(self.fields))
        character.save()
        return link("character", slug=character.slug)


# Notes


class NotesIndex(Doc):
    """A character's notes; ``write`` creates one."""

    def read(self):
        character = readable_character(self.user, self.character)
        entries = [
            Entry(
                link("note", character=character.slug, id=note.pk),
                note.subject or "Note",
                ("(private) " if note.is_private else "") + (_short(note.text) or ""),
            )
            for note in visible_notes(character, self.user)
        ]
        intro = (
            f"Notes of [{character.name}]({link('character', slug=character.slug)})."
        )
        return index(f"Notes: {character.name}", {"Notes": entries}, intro=intro)

    def write(self, fields):
        character = readable_character(self.user, self.character)
        if not character.may_edit(self.user):
            raise PermissionDenied("You may not add notes to this character.")
        note = CharacterNote(character=character)
        assign(note, fields, tuple(NoteDoc.fields))
        note.full_clean()
        note.save()
        return link("note", character=character.slug, id=note.pk)


class NoteDoc(Doc):
    fields = {
        "subject": "A short subject, at most 80 characters.",
        "text": "The note, as Markdown.",
        "is_private": "true hides the note from everyone who may not edit "
        "the character.",
    }

    def get_note(self):
        character = readable_character(self.user, self.character)
        note = get_object_or_404(visible_notes(character, self.user), pk=self.id)
        return character, note

    def read(self):
        character, note = self.get_note()
        editable = character.may_edit(self.user)
        return document(
            "character-note",
            note.subject or "Note",
            note.text,
            description=f"Note of {character.name}",
            resource=character.get_absolute_url(),
            editable=editable,
            fields=self.fields if editable else {},
            character=link("character", slug=character.slug),
            is_private=note.is_private,
        )

    def write(self, fields):
        character, note = self.get_note()
        if not character.may_edit(self.user):
            raise PermissionDenied("You may not edit this note.")
        assign(note, fields, tuple(self.fields))
        note.save()
        return link("note", character=character.slug, id=note.pk)

    def delete(self):
        character, note = self.get_note()
        if not character.may_edit(self.user):
            raise PermissionDenied("You may not delete this note.")
        note.delete()


# Foes


def visible_foes(user):
    """Core foes, homebrew of participated campaigns, and the user's own."""
    return Foe.objects.filter(
        Q(is_homebrew=False)
        | Q(is_homebrew=True, homebrew_campaign__in=participated_campaigns(user))
        | Q(created_by=user)
    ).distinct()


class FoeDoc(Doc):
    def read(self):
        foe = get_object_or_404(visible_foes(self.user), slug=self.slug)
        values = foe.as_dict()
        actions = values.pop("actions")
        for key in ("name", "short_description", "type", "extensions"):
            values.pop(key)
        lines = [
            f"* {key.replace('_', ' ')}: "
            + (", ".join(value) if isinstance(value, list) else str(value))
            for key, value in values.items()
            if value != []
        ]
        lines.append(f"* actions per round: {foe.actions}")
        body = "\n\n".join(
            [
                foe.short_description or "",
                "## Values\n\nRead-only.\n\n" + "\n".join(lines),
                "## Actions\n\n"
                + (
                    "\n".join(
                        f"* **{a['name']}** (skill {a['skill']}): {a['effect']}"
                        for a in actions
                    )
                    or "None."
                ),
            ]
        )
        return document(
            "foe",
            foe.name,
            body,
            description=_short(foe.short_description),
            resource=foe.get_absolute_url(),
            editable=False,
            fields={},
            lang=self.ctx.lang,
            foe_type=foe.type.name,
            world=_world_path(foe.extensions.all()),
            is_homebrew=foe.is_homebrew,
        )


# Campaigns


class CampaignsIndex(Doc):
    def read(self):
        game_master, player = [], []
        for campaign in participated_campaigns(self.user).order_by("name"):
            entry = Entry(
                link("campaign", slug=campaign.slug),
                campaign.name,
                _short(campaign.abstract, 100),
            )
            if campaign.created_by_id == self.user.pk:
                game_master.append(entry)
            else:
                player.append(entry)
        return index("Campaigns", {"Game master": game_master, "Player": player})


class CampaignDoc(Doc):
    fields = {
        "name": "The campaign's name.",
        "abstract": "What the campaign is about, shown to its players, as Markdown.",
    }

    def get_campaign(self):
        campaign = get_object_or_404(Campaign, slug=self.slug)
        if not campaign.may_view(self.user):
            raise PermissionDenied("You may not view this campaign.")
        return campaign

    def read(self):
        campaign = self.get_campaign()
        editable = campaign.may_edit(self.user)
        if editable:
            role = "gm"
        elif campaign.is_player(self.user):
            role = "player"
        else:
            role = None
        pcs = [
            Entry(link("character", slug=c.slug), c.name, None)
            for c in campaign.player_characters().order_by("name")
        ]
        pc_lines = "\n".join(f"* [{pc.title}]({pc.path})" for pc in pcs)
        body = "\n\n".join(
            [
                campaign.abstract or "",
                "## Player characters\n\n" + (pc_lines or "None yet."),
            ]
        )
        plot_id = Plot.objects.filter(campaign=campaign).values_list("pk", flat=True)
        return document(
            "campaign",
            campaign.name,
            body,
            description=_short(campaign.abstract),
            resource=campaign.get_absolute_url(),
            editable=editable,
            fields=self.fields if editable else {},
            role=role,
            plot=_plot_path(plot_id.first()),
            world=_world_path([campaign.world_extension_id]),
            characters=[pc.path for pc in pcs],
        )

    def write(self, fields):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may edit this campaign.")
        assign(campaign, fields, tuple(self.fields))
        campaign.save()
        return link("campaign", slug=campaign.slug)


@searcher
def search_data(ctx, query):
    """Characters, foes and campaigns ``ctx.user`` may read, by name."""
    user = ctx.user
    characters = listed_characters(user).filter(name__icontains=query)
    for character in characters.select_related("campaign", "plot__campaign")[
        :SEARCH_LIMIT
    ]:
        yield character_entry(character)
    foes = visible_foes(user).filter(
        Q(name_de__icontains=query) | Q(name_en__icontains=query)
    )
    for foe in foes.order_by("pk")[:SEARCH_LIMIT]:
        yield Entry(link("foe", slug=foe.slug), foe.name, _short(foe.short_description))
    campaigns = participated_campaigns(user).filter(name__icontains=query)
    for campaign in campaigns[:SEARCH_LIMIT]:
        yield Entry(link("campaign", slug=campaign.slug), campaign.name, "Campaign")


patterns = [
    path("characters/index.md", CharactersIndex, name="characters"),
    path("characters/<slug:slug>.md", CharacterDoc, name="character"),
    path("characters/<slug:character>/notes/index.md", NotesIndex, name="notes"),
    path("characters/<slug:character>/notes/<int:id>.md", NoteDoc, name="note"),
    path("foes/<slug:slug>.md", FoeDoc, name="foe"),
    path("campaigns/index.md", CampaignsIndex, name="campaigns"),
    path("campaigns/<slug:slug>.md", CampaignDoc, name="campaign"),
]

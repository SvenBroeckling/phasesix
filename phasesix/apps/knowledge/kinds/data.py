"""Game data: characters with their notes, foes and campaigns.

Game values are shown as read-only lists; ``write`` only ever takes the
fields named in ``fields``. A character's relation lists (templates, ...) are
documents of their own, see ``character_relations``.
"""

from functools import reduce
from operator import or_

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Case, Q, When
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.text import Truncator

from apps.campaigns.models import Campaign
from apps.characters.models import (
    Character,
    CharacterNote,
    CharacterSkill,
    Pronoun,
)
from apps.knowledge.docs import (
    Doc,
    Entry,
    assign,
    document,
    image_url,
    index,
    link,
    participated_campaigns,
    save_image,
    searcher,
)
from apps.knowledge.kinds.plots import PlotView
from apps.knowledge.kinds.world import readable_worlds
from apps.plots.models import Plot
from apps.rules.models import Foe

PROMPT_NOTES = """\
Game values (attributes, skills, health, gear, foe stats) are read-only; \
players change them on the character sheet. You can write a character's name \
and description, its notes, and, as game master, a campaign's name and \
abstract. Private notes are visible only to those who may edit the character.

Characters (including plot NPCs) and campaigns have two image slots: `main` \
(the portrait or cover, frontmatter `image`) and `backdrop` (a wide banner \
behind the page header, frontmatter `backdrop`). Upload to a character you \
may edit or, as game master, to a campaign. Foe images are read-only."""

IMAGE_SLOTS = {"main": "image", "backdrop": "backdrop_image"}

SEARCH_LIMIT = 30


def _short(text, length=160):
    return Truncator(" ".join(str(text or "").split())).chars(length) or None


def _world_ref(extensions, user):
    """The path of a world of ``extensions`` that ``user`` may read, or None."""
    world = (
        readable_worlds(user)
        .filter(extension__in=extensions)
        .exclude(slug=None)
        .order_by("-is_active", "pk")
        .first()
    )
    return link("world", world=world.slug) if world else None


def _plot_ref(plot, user):
    """The plot's path if ``user`` may read it; its title stays hidden otherwise."""
    if plot is None:
        return None
    try:
        PlotView(plot, user)
    except PermissionDenied:
        return None
    return link("plot", plot=plot.pk)


def _images(obj, editable):
    """The ``image``, ``backdrop`` and (for editors) ``image_slots`` frontmatter."""
    return {
        "image": image_url(obj.image),
        "backdrop": image_url(obj.backdrop_image),
        "image_slots": list(IMAGE_SLOTS) if editable else None,
    }


def _upload(obj, image, slot, copyright, copyright_url):
    """Store ``image`` in ``obj``'s field for ``slot``; returns its URL."""
    field = IMAGE_SLOTS.get(slot)
    if field is None:
        raise ValidationError(
            f"Unknown image slot '{slot}'; image_slots: {', '.join(IMAGE_SLOTS)}."
        )
    save_image(
        obj, image, field=field, copyright=copyright, copyright_url=copyright_url
    )
    return image_url(getattr(obj, field))


def _campaign_ref(campaign, user):
    """The campaign's path if ``user`` may read it, otherwise its name."""
    if campaign is None:
        return None
    if campaign.may_view(user):
        return link("campaign", slug=campaign.slug)
    return campaign.name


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
    kind = "NPC" if character.is_plot_npc else "player character"
    description = f"{character.lineage.name} {kind}"
    campaign = character.pc_or_npc_campaign
    if campaign:
        description += f" in {campaign.name}"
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
            "lineage", "campaign", "plot__campaign"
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
    base_values = CharacterSkill.base_values(character)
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
            f"{base_values[s.skill_id] + by_attribute.get(s.skill.reference_attribute_1_id, 0)}"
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


def pronoun_choices():
    return ", ".join(f"{p.pk} ({p})" for p in Pronoun.objects.order_by("pk"))


class CharacterDoc(Doc):
    """A character; relation lists (templates, ...) link to their own documents.

    Lineage is read-only: the sheet sets it only at creation.
    """

    fields = {
        "name": "The character's name.",
        "description": "Appearance, background and personality, as Markdown.",
        "pronoun": "The id of the character's pronouns.",
    }

    def field_hints(self):
        return {
            **self.fields,
            "pronoun": f"The id of the pronouns: {pronoun_choices()}.",
        }

    def read(self):
        from apps.knowledge.kinds.character_relations import RELATIONS, relation_links

        character = readable_character(self.user, self.slug)
        editable = character.may_edit(self.user)
        relations = ", ".join(relation.name for relation in RELATIONS)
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
                "## Game values\n\n"
                f"Change the {relations} through their lists linked in the "
                "frontmatter; the other values are read-only.\n\n" + _values(character),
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
            fields=self.field_hints() if editable else {},
            **_images(character, editable),
            lang=self.ctx.lang,
            campaign=_campaign_ref(campaign, self.user),
            plot=_plot_ref(character.plot, self.user),
            lineage=character.lineage.name,
            pronoun=str(character.pronoun),
            is_npc=character.is_plot_npc,
            notes=link("notes", character=character.slug),
            **relation_links(character),
        )

    def write(self, fields):
        from apps.knowledge.kinds.character_relations import catalog_object

        character = readable_character(self.user, self.slug)
        if not character.may_edit(self.user):
            raise PermissionDenied("You may not edit this character.")
        fields = dict(fields)
        if "pronoun" in fields:
            character.pronoun = catalog_object(
                Pronoun.objects.all(),
                fields.pop("pronoun"),
                "pronoun",
                pronoun_choices(),
            )
        assign(character, fields, tuple(self.fields))
        character.save()
        return link("character", slug=character.slug)

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        character = readable_character(self.user, self.slug)
        if not character.may_edit(self.user):
            raise PermissionDenied("You may not edit this character.")
        return _upload(character, image, slot, copyright, copyright_url)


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


def shown_in_plot(user, foe):
    """Whether a plot of ``user``'s campaigns shows ``foe`` to them.

    This reaches homebrew foes of other campaigns that a plot links, e.g.
    through a master plot copy; players only see the foes revealed to them.
    """
    plots = (
        Plot.objects.filter(
            campaign__in=participated_campaigns(user), plotelement__foes=foe
        )
        .select_related("campaign")
        .distinct()
    )
    for plot in plots:
        view = PlotView(plot, user)
        if view.is_gm or foe.pk in {shown.pk for shown in view.content.foes}:
            return True
    return False


def readable_foe(user, slug):
    foe = get_object_or_404(Foe, slug=slug)
    if visible_foes(user).filter(pk=foe.pk).exists() or shown_in_plot(user, foe):
        return foe
    raise Http404("No such foe.")


class FoeDoc(Doc):
    def read(self):
        foe = readable_foe(self.user, self.slug)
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
            image=image_url(foe.image),
            lang=self.ctx.lang,
            foe_type=foe.type.name,
            world=_world_ref(foe.extensions.all(), self.user),
            is_homebrew=foe.is_homebrew,
        )


def foe_entry(foe):
    return Entry(link("foe", slug=foe.slug), foe.name, _short(foe.short_description))


# Campaigns


def campaign_entry(campaign):
    return Entry(
        link("campaign", slug=campaign.slug),
        campaign.name,
        _short(campaign.abstract, 100),
    )


class CampaignsIndex(Doc):
    def read(self):
        game_master, player = [], []
        for campaign in participated_campaigns(self.user).order_by("name"):
            entry = campaign_entry(campaign)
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
        plot = Plot.objects.select_related("campaign").filter(campaign=campaign)
        return document(
            "campaign",
            campaign.name,
            body,
            description=_short(campaign.abstract),
            resource=campaign.get_absolute_url(),
            editable=editable,
            fields=self.fields if editable else {},
            **_images(campaign, editable),
            role=role,
            plot=_plot_ref(plot.first(), self.user),
            world=_world_ref([campaign.world_extension_id], self.user),
            characters=[pc.path for pc in pcs],
        )

    def write(self, fields):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may edit this campaign.")
        assign(campaign, fields, tuple(self.fields))
        campaign.save()
        return link("campaign", slug=campaign.slug)

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may edit this campaign.")
        return _upload(campaign, image, slot, copyright, copyright_url)


def _any(fields, lookup, query):
    """``field__lookup=query`` for any of ``fields``."""
    return reduce(or_, (Q(**{f"{field}__{lookup}": query}) for field in fields))


@searcher
def search_data(ctx, query):
    """Characters, campaigns and foes ``ctx.user`` may read.

    Name matches come first, those starting with ``query`` before the others,
    then matches in the description.
    """
    user = ctx.user
    kinds = [
        (
            listed_characters(user).select_related(
                "lineage", "campaign", "plot__campaign"
            ),
            ["name"],
            ["description"],
            character_entry,
        ),
        (participated_campaigns(user), ["name"], ["abstract"], campaign_entry),
        (
            visible_foes(user),
            ["name_de", "name_en"],
            ["short_description_de", "short_description_en"],
            foe_entry,
        ),
    ]
    for queryset, names, _texts, entry in kinds:
        starts = _any(names, "istartswith", query)
        matches = (
            queryset.filter(_any(names, "icontains", query))
            .annotate(rank=Case(When(starts, then=0), default=1))
            .order_by("rank", names[0])
        )
        yield from map(entry, matches[:SEARCH_LIMIT])
    for queryset, names, texts, entry in kinds:
        matches = (
            queryset.filter(_any(texts, "icontains", query))
            .exclude(_any(names, "icontains", query))
            .order_by(names[0])
        )
        yield from map(entry, matches[:SEARCH_LIMIT])


patterns = [
    path("characters/index.md", CharactersIndex, name="characters"),
    path("characters/<slug:slug>.md", CharacterDoc, name="character"),
    path("characters/<slug:character>/notes/index.md", NotesIndex, name="notes"),
    path("characters/<slug:character>/notes/<int:id>.md", NoteDoc, name="note"),
    path("foes/<slug:slug>.md", FoeDoc, name="foe"),
    path("campaigns/index.md", CampaignsIndex, name="campaigns"),
    path("campaigns/<slug:slug>.md", CampaignDoc, name="campaign"),
]

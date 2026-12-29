"""Game data: characters with their notes, foes and campaigns.

Game values are shown as read-only lists; ``write`` only ever takes the
fields named in ``fields``. A character's relation lists (templates, ...) are
documents of their own, see ``character_relations``.
"""

from functools import reduce
from operator import or_

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, Q, When
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.text import Truncator
from taflor_server import api

from apps.campaigns.models import Campaign
from apps.characters.models import (
    CIVIC_SCORE_MAX,
    CIVIC_SCORE_MIN,
    Character,
    CharacterNote,
    CharacterSkill,
    Pronoun,
)
from apps.content_warnings import lists as warning_lists
from apps.homebrew.visibility import (
    campaigns_seen_by_q,
    run_characters_homebrew_q,
    runs_campaign_of,
    shows_motives,  # noqa: F401 (the MCP's motives tests import it from here)
)
from apps.knowledge.docs import (
    Doc,
    Entry,
    assign,
    bullet,
    check_range,
    check_ranges,
    document,
    homebrew_list_links,
    image_url,
    index,
    lineage_rules,
    link,
    participated_campaigns,
    save_image,
    searcher,
)
from apps.knowledge.kinds import content_warnings
from apps.knowledge.kinds.plots import (
    PlotView,
    choose_variant,
    foe_tags,
    joined,
    variant_names,
)
from apps.knowledge.kinds.world import (
    image_prompt_path,
    original_path,
    page_path,
    readable_pages,
    readable_worlds,
)
from apps.plots.models import Plot
from apps.rules.models import Foe
from apps.worlds import resolve
from apps.worlds.shown import Reader, inherited_text_matches
from apps.worlds.wiki_links import WikiLinks, ordered_worlds

PROMPT_NOTES = """\
Characters: you can write a character's name, description, pronoun, size \
(cm), weight (kg) and date of birth (see "fields"); lineage and currency map are set at \
creation, and so is the lineage's variant, writable only while a character has \
none; after that it belongs to the character for good and only the site's admin \
changes it. Notes are at \
/characters/<slug>/notes/; private ones are visible only to those who may \
edit the character. Everything else is in the relation lists the \
frontmatter links, at /characters/<slug>/<relation>/: templates, \
attributes, skills, languages, quirks, status-effects, reputation-awards, \
contacts, foes (its companions and familiars, not the world's foes), \
spells, spell-templates, recipes, weapons, armor, items, body-modifications, \
vehicles (with the extension vehicles; a vehicle's row also holds its state \
in play: damage, fuel, installed machinery) and currencies. index.md lists the rows and its intro says what writing to \
it adds; available.md, where a list has one, lists what may be added, \
with the ids to write; a row's document takes its "fields", and deleting it removes the row. \
Attributes and skills are fixed rows that cannot be added or removed. \
Adding follows the sheet's rules (reputation, costs, free slots). Where \
"buy" is offered (gear), true pays the price from the character's money; \
without it the gear is free. Health, arcana, stress and other counters stay \
on the sheet; only a Sternlos character's civic score (frontmatter \
`civic_score`, with the world extension project2070) can be written in its \
document.

The original of a person of a world's wiki (`is_original`) belongs to its \
`wiki_page`: who may edit the page edits it, and nobody plays it. Its counters \
are refused, `civic_score` too. Create one in the world's list of persons \
(/worlds/<world>/persons/index.md). A copy has the same `wiki_page` and names \
its `original`; changing one leaves the other as it is.

A plot's predefined characters wait for players to pick one when they \
join; `is_pregen` in a plot character's document turns a plot NPC into one \
and back.

As game master you can write a campaign's name and abstract, \
`custom_characters_allowed`: whether players who join may also create a \
character of their own instead of taking a free predefined one, and its \
`content_warnings`.

Characters (including plot NPCs) and campaigns have two image slots: `main` \
(the portrait or cover, frontmatter `image`) and `backdrop` (a wide banner \
behind the page header, frontmatter `backdrop`). Upload to a character you \
may edit or, as game master, to a campaign."""

IMAGE_SLOTS = {"main": "image", "backdrop": "backdrop_image"}

SEARCH_LIMIT = 30


def _short(text, length=160):
    return Truncator(" ".join(str(text or "").split())).chars(length) or None


def _world_path(world, user):
    """The path of ``world`` if ``user`` may read it, or None."""
    if world is None or not world.slug:
        return None
    if not readable_worlds(user).filter(pk=world.pk).exists():
        return None
    return link("world", world=world.slug)


def _object_worlds(extensions, user):
    """The worlds of the world extensions among ``extensions`` that ``user``
    may read, in the order of ``apps.worlds.wiki_links`` (WL1), active ones
    first. The MCP has no context world."""
    worlds = ordered_worlds(
        [extension.pk for extension in extensions if extension.type == "w"],
        readable_worlds(user),
    )
    return sorted(worlds, key=lambda world: not world.is_active)


def _world_ref(extensions, user):
    """The path of the first world of ``_object_worlds``, or None."""
    worlds = _object_worlds(extensions, user)
    return link("world", world=worlds[0].slug) if worlds else None


def _wiki_link_paths(extensions, user, *texts, page=None):
    """The paths of the wiki pages that ``[[slug|Label]]`` links in ``texts``
    name, across the object's worlds, the first world with the page winning
    (``apps.worlds.wiki_links``); None without any. ``page`` is the wiki page
    a text is inherited from: its links resolve in its own world first."""
    worlds = _object_worlds(extensions, user)
    if page is not None:
        worlds = [page.world, *worlds]
    pages = WikiLinks(worlds=worlds).linked_pages(*texts)
    return [page_path(page) for page in pages] or None


def inherited_values(obj, user):
    """``(text, image owner, inherited)``: what ``obj`` shows ``user`` of its own
    or its wiki page (``apps.worlds.shown``). ``inherited`` is the frontmatter
    value that names the fields that show the page's, with its path; None
    without any."""
    reader = Reader(user)
    text, pictured = obj.shown_text(reader), obj.shown_image_owner(reader)
    inherited = {}
    if text.page is not None:
        inherited[obj.shown_text_field] = page_path(text.page)
    if pictured is not None and pictured is not obj:
        inherited["image"] = page_path(pictured)
    return text, pictured, inherited or None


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
    """The campaign's path if ``user`` may read it, otherwise None: a
    participants-only campaign is not even named to others."""
    if campaign is None or not campaign.may_view(user):
        return None
    return link("campaign", slug=campaign.slug)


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


def character_entry(character, viewable_campaign_ids=frozenset()):
    """The character's index entry; it names the campaign only when its id is in
    ``viewable_campaign_ids`` (``CharacterQuerySet.viewable_campaign_ids``)."""
    if character.is_original:
        kind = "original of a wiki page"
    elif character.is_plot_npc:
        kind = "NPC"
    elif character.is_unclaimed_pregen:
        kind = "predefined character"
    else:
        kind = "player character"
    description = f"{character.lineage.name} {kind}"
    campaign = character.pc_or_npc_campaign
    if campaign and campaign.pk in viewable_campaign_ids:
        description += f" in {campaign.name}"
    return Entry(link("character", slug=character.slug), character.name, description)


def person_refs(character, user):
    """The frontmatter that tells an original from its copies: ``is_original``,
    the ``wiki_page`` and, for a copy, the page's ``original``. Of a copy only
    who may edit it learns the page: it may be a figure in disguise."""
    refs = {"is_original": character.is_original}
    if character.wiki_page_id is None or not character.may_edit(user):
        if not character.is_original:
            return refs
    page = readable_pages(user).filter(pk=character.wiki_page_id).first()
    if page is not None:
        refs["wiki_page"] = page_path(page)
        if not character.is_original:
            refs["original"] = original_path(page, user)
    return refs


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
        own, players, npcs, pregens = [], [], [], []
        characters = listed_characters(self.user).select_related(
            "lineage", "campaign", "plot__campaign"
        )
        viewable = characters.viewable_campaign_ids(self.user)
        for character in characters.order_by("name"):
            if character.created_by_id == self.user.pk:
                own.append(character_entry(character, viewable))
            elif character.is_plot_npc:
                npcs.append(character_entry(character, viewable))
            elif character.is_unclaimed_pregen:
                pregens.append(character_entry(character, viewable))
            else:
                players.append(character_entry(character, viewable))
        sections = {
            "Your characters": own,
            "Characters of your campaigns": players,
            "NPCs of your plots": npcs,
            "Predefined characters of your plots": pregens,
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
        "Arcana": [f"{character.current_arcana}/{character.max_arcana}"],
        "Stress": [f"{character.stress}"],
        "Protection": [f"base {character.base_protection}", *protection],
        "Templates": [t.template.name for t in templates],
        "Weapons": [
            w.weapon.name + (" (broken)" if w.is_broken else "") for w in weapons
        ],
        "Armor": [
            g.riot_gear.name
            + (" (equipped)" if g.is_equipped else "")
            + (" (broken)" if g.is_broken else "")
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


def choose_pronoun(value):
    """The ``Pronoun`` with id ``value``; the error lists the choices."""
    from apps.knowledge.kinds.character_relations import catalog_object

    return catalog_object(Pronoun.objects.all(), value, "pronoun", pronoun_choices())


# Centimetres and kilograms; a world may name the units differently.
BODY_FIELDS = {
    "size": "Height in cm, 1 to 1000, or null.",
    "weight": "Weight in kg, 1 to 10000, or null.",
}
BODY_RANGES = {"size": (1, 1000), "weight": (1, 10000)}


def body_value(name, value):
    """``value`` of ``size`` or ``weight`` within ``BODY_RANGES``; ``None`` passes."""
    return None if value is None else check_range(name, value, *BODY_RANGES[name])


CIVIC_SCORE_HINT = (
    "The civic score (Sternlos), 0 to 100, as the sheet shows it: the "
    "templates' civic score plus the change in play. Writing it sets the "
    "change in play so the score becomes the value written. Stars follow "
    "from it (civic_stars): 0 is unrated, then one star per 20 points begun."
)


def has_civic_score(character):
    """Only characters of Sternlos (world extension project2070) have one."""
    return bool(character.extension_enabled.get("project2070"))


def checked_civic_score(character, value):
    """The civic score to set (``Character.save_civic_score``); refused for
    characters without one and outside 0..100."""
    if not has_civic_score(character):
        raise ValidationError(
            "civic_score: only characters of Sternlos (world extension "
            "project2070) have a civic score."
        )
    return check_range("civic_score", value, CIVIC_SCORE_MIN, CIVIC_SCORE_MAX)


IS_PREGEN_HINT = (
    "true makes this plot NPC a predefined character players pick when they "
    "join (no element links it then); false makes it an NPC again."
)


def may_switch_pregen(character, user):
    """Whether ``user`` may turn ``character`` from a plot NPC into a
    predefined character and back: a plot character, and they edit its plot."""
    return character.is_plot_character and character.plot.may_edit(user)


def switch_pregen(character, value, user):
    """Write ``is_pregen`` through ``Character.set_pregen``, as the plot
    editor's switch does; PCs and taken predefined characters are refused."""
    if not isinstance(value, bool):
        raise ValidationError("is_pregen: expected true or false")
    if character.is_pregen and not character.is_plot_character:
        raise ValidationError(
            "is_pregen: a player took this predefined character, so it is their "
            "player character now. Only the game master can give it back to "
            "the plot, in PhaseSix."
        )
    if not character.is_plot_character:
        raise ValidationError(
            "is_pregen: this is a player character. Only a plot's NPCs and "
            "predefined characters switch."
        )
    if not character.plot.may_edit(user):
        raise PermissionDenied("Only who may edit the plot may switch its characters.")
    character.set_pregen(value)


class CharacterDoc(Doc):
    """A character; relation lists (templates, ...) link to their own documents.

    Lineage is read-only: the sheet sets it only at creation. ``variant`` is
    writable while the character has none of its lineage's variants
    (``Character.may_choose_variant``). ``is_pregen``
    is writable on a plot character for who may edit the plot, ``civic_score``
    on a Sternlos character (world extension project2070).
    """

    fields = {
        "name": "The character's name.",
        "description": "Appearance, background and personality, as Markdown. "
        "Named in `inherited`, it is empty and the document shows the opening of "
        "the wiki page: change it there, don't copy it here.",
        "pronoun": "The id of the character's pronouns.",
        **BODY_FIELDS,
        "date_of_birth": "The date of birth as text, at most 40 characters, or null.",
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
        fields = self.field_hints() if editable else {}
        text, pictured, inherited = inherited_values(character, self.user)
        if inherited and not editable:
            # The path would tell who a figure in disguise is.
            inherited = list(inherited)
        civic = has_civic_score(character)
        if editable and civic and not character.is_original:
            fields["civic_score"] = CIVIC_SCORE_HINT
        if editable and character.may_choose_variant:
            variants = character.variants_on_offer(self.user)
            if variants:
                fields["variant"] = (
                    "The kind of its lineage the character is; it has none yet. "
                    "It brings its own template, and once set it stays. An id or "
                    f"name of: {variant_names(variants)}."
                )
        if may_switch_pregen(character, self.user):
            editable = True
            fields["is_pregen"] = IS_PREGEN_HINT
        relations = ", ".join(relation.name for relation in RELATIONS)
        campaign = character.viewable_campaign(self.user)
        notes = "\n\n".join(
            f"### [{note.subject or 'Note'}]"
            f"({link('note', character=character.slug, id=note.pk)})"
            + (" (private)" if note.is_private else "")
            + f"\n\n{note.text.strip()}"
            for note in visible_notes(character, self.user)
        )
        body = "\n\n".join(
            [
                text.linked,
                "## Game values\n\n"
                f"Change the {relations} through their lists linked in the "
                "frontmatter; the other values are read-only"
                + (" (except civic_score, see fields)" if civic and editable else "")
                + ".\n\n"
                + _values(character),
                *filter(None, [lineage_rules(character.lineage)]),
                "## Notes\n\n" + (notes or "No notes."),
            ]
        )
        return document(
            "character",
            character.name,
            body,
            description=character_entry(
                character, {campaign.pk} if campaign else ()
            ).description,
            resource=character.get_absolute_url(),
            editable=editable,
            fields=fields,
            **{
                **_images(character, character.may_edit(self.user)),
                "image": image_url(pictured.image) if pictured else None,
            },
            inherited=inherited,
            lang=self.ctx.lang,
            campaign=_campaign_ref(campaign, self.user),
            plot=_plot_ref(character.plot, self.user),
            world=(world := _world_path(resolve.character_world(character), self.user)),
            image_prompt=image_prompt_path(world),
            lineage=character.lineage.name,
            variant=variant.name if (variant := character.variant) else None,
            pronoun=str(character.pronoun),
            size=character.size,
            weight=character.weight,
            date_of_birth=character.date_of_birth,
            **person_refs(character, self.user),
            is_npc=character.is_plot_npc,
            is_pregen=character.is_pregen,
            civic_score=character.civic_score if civic else None,
            civic_stars=character.civic_stars if civic else None,
            notes=link("notes", character=character.slug),
            **relation_links(character),
            **homebrew_list_links("character", character=character.slug),
        )

    def write(self, fields):
        character = readable_character(self.user, self.slug)
        fields = dict(fields)
        switch = "is_pregen" in fields
        is_pregen = fields.pop("is_pregen", None)
        only_switch = switch and not fields
        if not character.may_edit(self.user) and not (
            only_switch and may_switch_pregen(character, self.user)
        ):
            raise PermissionDenied("You may not edit this character.")
        if switch:
            switch_pregen(character, is_pregen, self.user)
        civic_score = None
        if "civic_score" in fields:
            civic_score = checked_civic_score(character, fields.pop("civic_score"))
        variant = None
        if "variant" in fields:
            value = fields.pop("variant")
            if not character.may_choose_variant:
                raise ValidationError(
                    f"variant: the character is already '{character.variant}'; "
                    "that belongs to it for good, only the site's admin can change it."
                )
            variant = choose_variant(character.variants_on_offer(self.user), value)
        # Only the fields written are saved: the counters (health, dice, ...)
        # may have changed since the character was read.
        update_fields = []
        if "pronoun" in fields:
            character.pronoun = choose_pronoun(fields.pop("pronoun"))
            update_fields.append("pronoun")
        if fields:
            assign(character, fields, (*self.fields, "is_pregen", "variant"))
            check_ranges(character, fields, BODY_RANGES)
            update_fields += fields
        with transaction.atomic():
            if update_fields:
                character.save(update_fields=[*update_fields, "modified_at"])
            if variant is not None:
                character.set_variant(variant)
            if civic_score is not None:
                character.save_civic_score(civic_score)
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
        "text": "The note, as Markdown. It may link the wiki pages of the "
        "character's world (the character's frontmatter \"world\") with "
        "[[slug|Label]].",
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


def campaign_homebrew_q(model, user):
    """The homebrew of the campaigns ``user`` runs or plays in, as they see it:
    all of a campaign they run, what players see of the others
    (``apps.homebrew.visibility.campaigns_seen_by_q``)."""
    return campaigns_seen_by_q(model, user, participated_campaigns(user))


def visible_foes(user):
    """Core foes, homebrew of participated campaigns as ``user`` sees it
    (``campaign_homebrew_q``: no hidden foe for a player), the plot lore of
    the master plots ``user`` may edit, the user's own, and as game master
    the own homebrew foes of the characters of their campaigns
    (``run_characters_homebrew_q``), which they see on those characters'
    sheets. Staff read every foe, as on the curators desk, since they may
    change any homebrew (``foes.may_write``)."""
    if user.is_staff:
        return Foe.objects.all()
    return Foe.objects.filter(
        Q(is_homebrew=False)
        | campaign_homebrew_q(Foe, user)
        | Q(pk__in=Foe.objects.lore().filter(homebrew_plot__in=editable_plots(user)))
        | Q(created_by=user)
        | run_characters_homebrew_q(user)
    ).distinct()


def shown_in_plot(user, foe):
    """Whether a plot of ``user``'s campaigns shows ``foe`` to them.

    This reaches homebrew foes of other campaigns that a plot links, e.g.
    through a master plot copy; players only see the foes revealed to them,
    the game master also those in the plot's pool that no scene links.
    """
    plots = (
        Plot.objects.filter(
            Q(plotelement__foes=foe) | Q(foes=foe),
            campaign__in=participated_campaigns(user),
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


def foe_entry(foe, reader):
    """A foe's row for ``reader`` (``apps.worlds.shown``): its role and tier
    (``foe_tags``), then the description it shows."""
    return Entry(
        link("foe", slug=foe.slug),
        foe.name,
        _with_visibility(
            foe, joined(foe_tags(foe), _short(foe.shown_text(reader).plain))
        ),
    )


# Whether a campaign's players see its homebrew (apps.homebrew.visibility)

HIDDEN_HOMEBREW_NOTE = (
    "Hidden homebrew is the game master's alone: players, visitors and the "
    "MCP acting for them neither list nor read it, and cannot add it to a "
    "character. Players still see a hidden foe once a scene shows it, and "
    "anything a player character holds."
)
VISIBILITY_FIELD = (
    "true shows it to the campaign's players, false hides it (game master "
    "only). Hiding a foe also hides its scene links in the campaign's plot. "
    + HIDDEN_HOMEBREW_NOTE
)


def flag_decides(obj, user):
    """Whether ``user`` may switch ``obj``'s ``visible_to_players``: the game
    master of its campaign, unless a player brewed it (then the group sees it
    whatever the flag says)."""
    from apps.homebrew.visibility import ShownBecause

    return runs_campaign_of(obj, user) and (
        obj.shown_to_players_because(obj.homebrew_campaign)
        != ShownBecause.PLAYER_BREWED
    )


def visibility_values(obj, user):
    """Frontmatter for the game master of ``obj``'s campaign, else nothing:
    the flag ``visible_to_players``, whether players see it after all
    (``shown_to_players``) and why (``shown_because``, a ``ShownBecause``
    value: player_brewed, flag, scene or held)."""
    if not runs_campaign_of(obj, user):
        return {}
    reason = obj.shown_to_players_because(obj.homebrew_campaign)
    return {
        "visible_to_players": obj.visible_to_players,
        "shown_to_players": reason is not None,
        "shown_because": reason.value if reason else None,
    }


def write_visibility(obj, user, value):
    """Set ``obj``'s ``visible_to_players`` as its campaign's game master; a
    hidden foe's scene links are hidden too (``set_homebrew_visibility``)."""
    from apps.campaigns.homebrew import set_homebrew_visibility

    if not runs_campaign_of(obj, user):
        raise PermissionDenied(
            "Only the game master of the campaign whose homebrew this is shows "
            "or hides it."
        )
    if not flag_decides(obj, user):
        raise ValidationError(
            "visible_to_players: a player brewed this for their character, so "
            "the group sees it whatever the flag says."
        )
    if not isinstance(value, bool):
        raise ValidationError("visible_to_players: expected true or false")
    set_homebrew_visibility(
        obj.homebrew_campaign, type(obj)._base_manager.filter(pk=obj.pk), value
    )
    obj.visible_to_players = value


def _with_visibility(obj, description):
    """``description`` led by "hidden from players" for an object of a
    ``with_player_visibility`` listing (the game master's) that players do
    not see."""
    if obj.__dict__.get("shown_to_players") is False:
        return "hidden from players" + (f"; {description}" if description else "")
    return description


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


def free_pregens(plot, user):
    """Entries of the predefined characters of the campaign's ``plot`` that no
    player has taken; a sheet ``user`` may not open is named without a path."""
    if plot is None:
        return []
    reader = Reader(user)
    return [
        Entry(
            link("character", slug=pregen.slug)
            if pregen.may_view_sheet(user)
            else None,
            pregen.name,
            _short(pregen.shown_text(reader).plain, 100),
        )
        for pregen in plot.pregens().with_wiki_page().order_by("name")
    ]


class CampaignDoc(Doc):
    fields = {
        "name": "The campaign's name.",
        "abstract": "What the campaign is about, shown to its players, as Markdown.",
        "custom_characters_allowed": "true: players who join may also create a "
        "character of their own instead of taking one of the plot's free "
        "predefined characters.",
    }

    def writable_fields(self):
        return self.fields | {content_warnings.FIELD: content_warnings.campaign_hint()}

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
        sections = [
            campaign.abstract or "",
            "## Player characters\n\n" + (pc_lines or "None yet."),
        ]
        plot = Plot.objects.select_related("campaign").filter(campaign=campaign).first()
        plot_path = _plot_ref(plot, self.user)
        pregens = free_pregens(plot, self.user)
        if pregens:
            sections.append(
                "## Predefined characters\n\nFree for players who join:\n\n"
                + "\n".join(bullet(entry) for entry in pregens)
            )
        warnings = warning_lists.campaign_warnings(campaign)
        sections.append(
            content_warnings.warnings_section(
                warnings, "What this campaign may contain, the most important first."
            )
        )
        limits_section, limits_values = content_warnings.limits_parts(
            campaign, self.user
        )
        if limits_section:
            sections.append(limits_section)
        if editable:
            tables = link("campaign-tables", campaign=campaign.slug)
            sections.append("## Virtual tables\n\n" + api.docs.tables_line(tables))
        body = "\n\n".join(sections)
        return document(
            "campaign",
            campaign.name,
            body,
            description=_short(campaign.abstract),
            resource=campaign.get_absolute_url(),
            editable=editable,
            fields=self.writable_fields() if editable else {},
            **_images(campaign, editable),
            role=role,
            plot=plot_path,
            custom_characters_allowed=campaign.custom_characters_allowed,
            content_warnings=content_warnings.warnings_frontmatter(warnings),
            content_warning_catalogue=content_warnings.catalogue_path(),
            **limits_values,
            pregens=link("pregens", plot=plot.pk) if plot_path else None,
            world=(world := _world_path(resolve.campaign_world(campaign), self.user)),
            # Read before making any image for the campaign.
            image_prompt=image_prompt_path(world),
            characters=[pc.path for pc in pcs],
            foes=link("campaign-foes", campaign=campaign.slug),
            **homebrew_list_links("campaign", campaign=campaign.slug),
            tables=link("campaign-tables", campaign=campaign.slug)
            if editable
            else None,
        )

    def write(self, fields):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may edit this campaign.")
        fields = dict(fields)
        warnings = fields.pop(content_warnings.FIELD, None)
        assign(campaign, fields, tuple(self.writable_fields()))
        campaign.save()
        if warnings is not None:
            warning_lists.set_campaign_warnings(
                campaign, content_warnings.campaign_targets(campaign, warnings)
            )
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
    reader = Reader(user)
    characters = listed_characters(user).select_related(
        "lineage", "campaign", "plot__campaign"
    )
    viewable = characters.viewable_campaign_ids(user)
    kinds = [
        (
            characters,
            ["name"],
            ["description"],
            lambda character: character_entry(character, viewable),
        ),
        (participated_campaigns(user), ["name"], ["abstract"], campaign_entry),
        (
            visible_foes(user).select_related("wiki_page__world"),
            ["name_de", "name_en"],
            ["short_description_de", "short_description_en"],
            lambda foe: foe_entry(foe, reader),
        ),
    ]
    # Those that show a wiki page's text with ``query`` in it.
    inherited = {
        model: Q(pk__in=inherited_text_matches(model, query, reader))
        for model in (Character, Foe)
    }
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
            queryset.filter(
                _any(texts, "icontains", query) | inherited.get(queryset.model, Q())
            )
            .exclude(_any(names, "icontains", query))
            .order_by(names[0])
        )
        yield from map(entry, matches[:SEARCH_LIMIT])


patterns = [
    path("characters/index.md", CharactersIndex, name="characters"),
    path("characters/<slug:slug>.md", CharacterDoc, name="character"),
    path("characters/<slug:character>/notes/index.md", NotesIndex, name="notes"),
    path("characters/<slug:character>/notes/<int:id>.md", NoteDoc, name="note"),
    path("campaigns/index.md", CampaignsIndex, name="campaigns"),
    path("campaigns/<slug:slug>.md", CampaignDoc, name="campaign"),
]

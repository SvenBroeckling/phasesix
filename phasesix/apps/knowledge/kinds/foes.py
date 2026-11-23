"""Foes: their values, their actions, a campaign's homebrew foes and a
master plot's lore foes.

Whoever may edit a homebrew foe (``Foe.may_edit``: its creator or a
superuser; core foes only a superuser, see :func:`may_write`; plot lore also
the master's editors) writes its values, its actions
(``/foes/<slug>/actions/``, like a character's notes) and its image. A
campaign's game master creates homebrew foes in ``/campaigns/<slug>/foes/``,
scoped like the homebrew dialog of the campaign page: homebrew of the
campaign, with the campaign's extensions, kept in the campaign plot's
holding element. The editors of a master plot create its plot lore foes in
``/plots/<id>/foes/``, with the master's world, epoch and extensions. A
superuser creates a world's canon foes in ``/worlds/<slug>/foes/``
(:func:`create_world_foe`).
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.translation import get_language
from transmeta import fallback_language, get_real_fieldname_in_each_language

from apps.campaigns.models import Campaign
from apps.homebrew.models import make_lore
from apps.knowledge.docs import (
    Doc,
    Entry,
    assign,
    check_ranges,
    document,
    image_url,
    index,
    link,
    save_image,
)
from apps.knowledge.kinds.data import (
    HIDDEN_HOMEBREW_NOTE,
    VISIBILITY_FIELD,
    _short,
    _world_ref,
    flag_decides,
    foe_entry,
    readable_foe,
    visibility_values,
    visible_foes,
    write_visibility,
)
from apps.knowledge.kinds.plots import LoreList, lore_extensions
from apps.knowledge.kinds.world import untranslated
from apps.rules.models import Foe, FoeAction, FoeResistanceOrWeakness, FoeType

PROMPT_NOTES = """\
Foes: the world's foes (/worlds/<slug>/foes/) are shared rules content. A \
foe whose frontmatter says `editable: true` (your homebrew foes) takes \
writes of its values, including `type`, `resistances` and `weaknesses` by \
name or id from the choices in `fields`, and an image in slot `main`. Its \
actions are documents in /foes/<slug>/actions/: write to its index to add \
one, write or delete an action's document to change or remove it. As game \
master, create a homebrew foe for your campaign by writing to \
/campaigns/<slug>/foes/; plot elements can then link it. A master plot's own \
foes are its plot lore: create them by writing to /plots/<id>/foes/. As \
superuser, create a world's canon foe by writing to /worlds/<slug>/foes/."""

FOE_FIELDS = {
    "name": "The foe's name.",
    "short_description": "What the foe is and how it fights, as Markdown.",
    "type": "The foe type, by name or id.",
    "health": "Health, 1 to 1000.",
    "movement": "Movement, 0 to 100.",
    "strength": "Strength, 0 to 100.",
    "dexterity": "Dexterity, 0 to 100; also the initiative dice.",
    "mind": "Mind, 0 to 100.",
    "actions": "Actions per round, 1 to 20.",
    "stress_test_succeeded_stress": "Stress for a succeeded stress test, 0 to 100.",
    "stress_test_failed_stress": "Stress for a failed stress test, 0 to 100.",
    "resistances": "List of resistances, by name or id; replaces the current ones.",
    "weaknesses": "List of weaknesses, by name or id; replaces the current ones.",
}
FOE_TRANSLATED = ("name", "short_description")
# (minimum, maximum); dexterity and an action's skill are rolled as that many d6.
FOE_RANGES = {
    "health": (1, 1000),
    "movement": (0, 100),
    "strength": (0, 100),
    "dexterity": (0, 100),
    "mind": (0, 100),
    "actions": (1, 20),
    "stress_test_succeeded_stress": (0, 100),
    "stress_test_failed_stress": (0, 100),
}

ACTION_FIELDS = {
    "name": "The action's name, e.g. Bite.",
    "skill": "The number of d6 rolled for the action, 0 to 100.",
    "effect": "What the action does on a hit, as Markdown.",
}
ACTION_TRANSLATED = ("name", "effect")
ACTION_RANGES = {"skill": (0, 100)}

IMAGE_SLOTS = ["main"]


def may_write(foe, user):
    """Whether ``user`` may change ``foe``, its actions and its image.

    A curator who accepts a homebrew foe keeps its ``created_by``; only a
    superuser changes core foes, so they stay as reviewed. Plot lore belongs
    to its master plot, so whoever may edit the master changes it too.
    """
    if foe.is_lore and foe.homebrew_plot.may_edit(user):
        return True
    return foe.may_edit(user) and (foe.is_homebrew or user.is_superuser)


def editable_foe(user, slug, message="You may not edit this foe."):
    foe = readable_foe(user, slug)
    if not may_write(foe, user):
        raise PermissionDenied(message)
    return foe


def _names(queryset):
    return ", ".join(sorted(str(obj) for obj in queryset)) or "none"


def _choice(queryset, value, name):
    """The object of ``queryset`` with id ``value`` or a name in any language."""
    if isinstance(value, int) and not isinstance(value, bool):
        found = queryset.filter(pk=value).first()
    elif isinstance(value, str) and value.strip():
        value = value.strip()
        names = Q()
        for field in get_real_fieldname_in_each_language("name"):
            names |= Q(**{f"{field}__iexact": value})
        found = queryset.filter(names).order_by("pk").first()
    else:
        found = None
    if found is None:
        raise ValidationError(
            f"{name}: no choice '{value}'; use a name or id of: {_names(queryset)}"
        )
    return found


def _choices(queryset, values, name):
    if not isinstance(values, list):
        raise ValidationError(f"{name}: expected a list of names or ids")
    return [_choice(queryset, value, name) for value in values]


def _fill_fallback(obj, translated):
    """Copy required fallback-language text from the active language.

    A foe or action created in English needs its German name (and effect) too,
    as the site's forms always fill them.
    """
    fallback = fallback_language()
    for name in translated:
        attname = f"{name}_{fallback}"
        if obj._meta.get_field(attname).blank or getattr(obj, attname):
            continue
        setattr(obj, attname, getattr(obj, f"{name}_{get_language()}"))
        if not getattr(obj, attname):
            raise ValidationError(f"{name}: required")


def _assign_foe(foe, fields):
    """Write ``fields`` (see ``FOE_FIELDS``) to ``foe``; returns the M2M values.

    The resistances and weaknesses need a saved foe, so the caller sets them
    after ``save()`` with :func:`_set_relations`.
    """
    fields = dict(fields)
    special = {
        name: fields.pop(name)
        for name in ("type", "resistances", "weaknesses")
        if name in fields
    }
    assign(foe, fields, tuple(FOE_FIELDS), FOE_TRANSLATED)
    check_ranges(foe, fields, FOE_RANGES)
    if "type" in special:
        foe.type = _choice(FoeType.objects.all(), special["type"], "type")
    return {
        name: _choices(FoeResistanceOrWeakness.objects.all(), special[name], name)
        for name in ("resistances", "weaknesses")
        if name in special
    }


def _set_relations(foe, relations):
    for name, objects in relations.items():
        getattr(foe, name).set(objects)


def _choice_hint(hint, queryset):
    return f"{hint} Choices: {_names(queryset)}."


def foe_fields():
    """``FOE_FIELDS`` with the current type and resistance choices."""
    kinds = FoeResistanceOrWeakness.objects.all()
    return FOE_FIELDS | {
        "type": _choice_hint(FOE_FIELDS["type"], FoeType.objects.all()),
        "resistances": _choice_hint(FOE_FIELDS["resistances"], kinds),
        "weaknesses": _choice_hint(FOE_FIELDS["weaknesses"], kinds),
    }


def action_line(foe, action, editable):
    name = f"**{action.name}**"
    if editable:
        name = f"[{name}]({link('foe-action', foe=foe.slug, id=action.pk)})"
    return f"* {name} (skill {action.skill}): {action.effect}"


def visibility_fields(obj, user, fields):
    """``fields`` plus ``visible_to_players`` for the game master of the
    campaign whose homebrew ``obj`` is, unless a player brewed it (the flag
    decides nothing then; ``shown_because`` says so)."""
    if flag_decides(obj, user):
        return {**fields, "visible_to_players": VISIBILITY_FIELD}
    return fields


class FoeDoc(Doc):
    def read(self):
        foe = readable_foe(self.user, self.slug)
        editable = may_write(foe, self.user)
        fields = visibility_fields(foe, self.user, foe_fields() if editable else {})
        values = foe.as_dict()
        # The foe revamp's keys (role, tier, features, ...) are left out until
        # this document shows them on its own.
        for key in (
            "name",
            "short_description",
            "type",
            "extensions",
            "actions",
            "role",
            "role_display",
            "tier",
            "motives_and_tactics",
            "group_size",
            "features",
            "protections",
        ):
            values.pop(key)
        lines = [
            f"* {key.replace('_', ' ')}: "
            + (", ".join(value) if isinstance(value, list) else str(value))
            for key, value in values.items()
            if value != []
        ]
        lines.append(f"* actions per round: {foe.actions}")
        actions = foe.foeaction_set.order_by("pk")
        body = "\n\n".join(
            [
                foe.short_description or "",
                "## Values\n\n"
                + ("" if editable else "Read-only.\n\n")
                + "\n".join(lines),
                "## Actions\n\n"
                + (
                    "\n".join(action_line(foe, a, editable) for a in actions) or "None."
                ),
            ]
        )
        return document(
            "foe",
            foe.name,
            body,
            description=_short(foe.short_description),
            resource=foe.get_absolute_url(),
            editable=bool(fields),
            fields=fields,
            image=image_url(foe.image),
            image_slots=IMAGE_SLOTS if editable else None,
            lang=self.ctx.lang,
            untranslated=untranslated(foe, FOE_TRANSLATED) if editable else None,
            foe_type=foe.type.name,
            world=_world_ref(foe.extensions.all(), self.user),
            is_homebrew=foe.is_homebrew,
            plot=link("plot", plot=foe.homebrew_plot_id) if foe.is_lore else None,
            action_list=link("foe-actions", foe=foe.slug),
            **visibility_values(foe, self.user),
        )

    def write(self, fields):
        fields = dict(fields)
        if "visible_to_players" in fields:
            foe = readable_foe(self.user, self.slug)
            write_visibility(foe, self.user, fields.pop("visible_to_players"))
            if not fields:
                return link("foe", slug=foe.slug)
        foe = editable_foe(self.user, self.slug)
        relations = _assign_foe(foe, fields)
        foe.save()
        _set_relations(foe, relations)
        return link("foe", slug=foe.slug)

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        foe = editable_foe(self.user, self.slug)
        if slot not in IMAGE_SLOTS:
            raise ValidationError(
                f"Unknown image slot '{slot}'; image_slots: {', '.join(IMAGE_SLOTS)}."
            )
        save_image(foe, image, copyright=copyright, copyright_url=copyright_url)
        return image_url(foe.image)


# Actions


class FoeActionsIndex(Doc):
    """A foe's actions; ``write`` adds one."""

    def read(self):
        foe = readable_foe(self.user, self.foe)
        entries = [
            Entry(
                link("foe-action", foe=foe.slug, id=action.pk),
                action.name,
                f"skill {action.skill}: {_short(action.effect, 120) or ''}",
            )
            for action in foe.foeaction_set.order_by("pk")
        ]
        intro = f"Actions of [{foe.name}]({link('foe', slug=foe.slug)})."
        if may_write(foe, self.user):
            intro += (
                " Write here to add one: "
                + ", ".join(f"`{name}`" for name in ACTION_FIELDS)
                + " (name and effect required)."
            )
        return index(f"Actions: {foe.name}", {"Actions": entries}, intro=intro)

    def write(self, fields):
        foe = editable_foe(self.user, self.foe, "You may not add actions to this foe.")
        action = FoeAction(foe=foe)
        assign(action, fields, tuple(ACTION_FIELDS), ACTION_TRANSLATED)
        check_ranges(action, fields, ACTION_RANGES)
        _fill_fallback(action, ACTION_TRANSLATED)
        action.full_clean()
        action.save()
        return link("foe-action", foe=foe.slug, id=action.pk)


class FoeActionDoc(Doc):
    def get_action(self):
        foe = readable_foe(self.user, self.foe)
        return foe, get_object_or_404(foe.foeaction_set, pk=self.id)

    def read(self):
        foe, action = self.get_action()
        editable = may_write(foe, self.user)
        return document(
            "foe-action",
            action.name,
            action.effect,
            description=f"Action of {foe.name}, skill {action.skill}",
            resource=foe.get_absolute_url(),
            editable=editable,
            fields=ACTION_FIELDS if editable else {},
            lang=self.ctx.lang,
            untranslated=(
                untranslated(action, ACTION_TRANSLATED) if editable else None
            ),
            foe=link("foe", slug=foe.slug),
            skill=action.skill,
        )

    def write(self, fields):
        foe, action = self.get_action()
        if not may_write(foe, self.user):
            raise PermissionDenied("You may not edit this action.")
        assign(action, fields, tuple(ACTION_FIELDS), ACTION_TRANSLATED)
        check_ranges(action, fields, ACTION_RANGES)
        action.save()
        return link("foe-action", foe=foe.slug, id=action.pk)

    def delete(self):
        foe, action = self.get_action()
        if not may_write(foe, self.user):
            raise PermissionDenied("You may not delete this action.")
        action.delete()


# A campaign's homebrew foes


class CampaignFoesIndex(Doc):
    """The campaign's homebrew foes; the game master creates one by writing here."""

    def get_campaign(self):
        campaign = get_object_or_404(Campaign, slug=self.campaign)
        if not campaign.may_view(self.user):
            raise PermissionDenied("You may not view this campaign.")
        return campaign

    def read(self):
        campaign = self.get_campaign()
        # What the reader sees of the campaign's homebrew: all of it for the
        # game master, marked where players do not see it; the rest only
        # what players see.
        foes = Foe.objects.homebrew_seen_by(campaign, self.user).filter(
            pk__in=visible_foes(self.user).values("pk")
        )
        if campaign.may_edit(self.user):
            foes = foes.with_player_visibility(campaign)
        entries = sorted(map(foe_entry, foes), key=lambda e: e.title.lower())
        intro = (
            f"Homebrew foes of [{campaign.name}]"
            f"({link('campaign', slug=campaign.slug)})."
        )
        if campaign.may_edit(self.user):
            intro += (
                " Write here to create one with the fields of a foe document "
                "(name and type required; "
                f"types: {_names(FoeType.objects.all())}; visible_to_players: "
                "true to show it to the players at once). It is on the "
                "campaign plot in no scene and hidden from players until you "
                "show it (`visible_to_players` in its document) or a scene "
                "shows it. " + HIDDEN_HOMEBREW_NOTE + " Add its actions "
                "afterwards in its actions list."
            )
        return index(f"{campaign.name}: homebrew foes", {"Foes": entries}, intro=intro)

    def write(self, fields):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may create foes here.")
        if "type" not in fields:
            raise ValidationError(
                f"type: required; use a name or id of: {_names(FoeType.objects.all())}"
            )
        fields = dict(fields)
        visible = fields.pop("visible_to_players", False)
        if not isinstance(visible, bool):
            raise ValidationError("visible_to_players: expected true or false")
        # Made for the plot: hidden from players until the game master shows it.
        foe = Foe(
            created_by=self.user,
            is_homebrew=True,
            homebrew_campaign=campaign,
            visible_to_players=visible,
        )
        relations = _assign_foe(foe, fields)
        _fill_fallback(foe, ("name",))
        foe.save()
        foe.extensions.set(campaign.extensions.all())
        _set_relations(foe, relations)
        # On the campaign's plot, in no scene yet.
        campaign.get_or_create_plot().foes.add(foe)
        return link("foe", slug=foe.slug)


# A master plot's lore foes


class PlotFoesIndex(LoreList):
    """``/plots/<id>/foes/index.md``: the master's lore foes; writing creates one."""

    campaign_list = "campaign-foes"

    def read(self):
        plot = self.master()
        foes = Foe.objects.lore(plot)
        entries = sorted(map(foe_entry, foes), key=lambda e: e.title.lower())
        intro = (
            f"Plot lore foes of [{plot.name}]({link('plot', plot=plot.pk)}): the "
            "master plot's own foes. Campaigns that adopt the plot get their "
            "own copies. Write here to create one with the fields of a foe "
            "document (name and type required; "
            f"types: {_names(FoeType.objects.all())}) and optionally element "
            "(the path of an element to link it to, hidden from players; "
            "without one it is on the plot in no scene). Elements of this plot "
            "can link it. Add its actions afterwards in "
            "its actions list."
        )
        return index(f"{plot.name}: plot foes", {"Foes": entries}, intro=intro)

    def write(self, fields):
        plot = self.master()
        fields = dict(fields)
        value = fields.pop("element", None)
        element = None if value is None else self.view.resolve_element(value, "element")
        if "type" not in fields:
            raise ValidationError(
                f"type: required; use a name or id of: {_names(FoeType.objects.all())}"
            )
        foe = make_lore(Foe(created_by=self.user), plot, save=False)
        relations = _assign_foe(foe, fields)
        _fill_fallback(foe, ("name",))
        with transaction.atomic():
            foe.save()
            foe.extensions.set(lore_extensions(plot))
            _set_relations(foe, relations)
            plot.foes.add(foe)
            if element is not None:
                element.foes.add(foe, through_defaults={"is_visible": False})
        return link("foe", slug=foe.slug)


# A world's canon foes


def world_foes_intro():
    """What the superuser writes to ``/worlds/<slug>/foes/index.md``."""
    return (
        "Write here to create a canon foe of this world with the fields of a "
        "foe document (name and type required; "
        f"types: {_names(FoeType.objects.all())}). It is core rules content, "
        "not homebrew, in the world's extension. The text is saved in the "
        'language of the call; write the foe again with lang="en" (or "de") '
        "for the other one. Add its actions afterwards in its actions list."
    )


def create_world_foe(world, user, fields):
    """A new canon foe of ``world`` from ``fields``; only for superusers."""
    if not user.is_superuser:
        raise PermissionDenied("Only a superuser may create a world's foes.")
    if world.extension is None:
        raise ValidationError(
            f"The world '{world.slug}' has no extension, so it cannot have foes."
        )
    if "type" not in fields:
        raise ValidationError(
            f"type: required; use a name or id of: {_names(FoeType.objects.all())}"
        )
    foe = Foe(created_by=user, is_homebrew=False)
    relations = _assign_foe(foe, fields)
    _fill_fallback(foe, ("name",))
    with transaction.atomic():
        foe.save()
        foe.extensions.set([world.extension])
        _set_relations(foe, relations)
    return link("foe", slug=foe.slug)


patterns = [
    path("foes/<slug:slug>.md", FoeDoc, name="foe"),
    path("foes/<slug:foe>/actions/index.md", FoeActionsIndex, name="foe-actions"),
    path("foes/<slug:foe>/actions/<int:id>.md", FoeActionDoc, name="foe-action"),
    path(
        "campaigns/<slug:campaign>/foes/index.md",
        CampaignFoesIndex,
        name="campaign-foes",
    ),
    path("plots/<int:plot>/foes/index.md", PlotFoesIndex, name="plot-foes"),
]

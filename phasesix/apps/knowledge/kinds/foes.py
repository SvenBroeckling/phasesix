"""Foes: their values, their actions and a campaign's homebrew foes.

Whoever may edit a foe (``Foe.may_edit``: its creator or a superuser) writes
its values, its actions (``/foes/<slug>/actions/``, like a character's notes)
and its image. A campaign's game master creates homebrew foes in
``/campaigns/<slug>/foes/``, scoped like the homebrew dialog of the campaign
page: homebrew of the campaign, with the campaign's extensions, kept in the
campaign plot's holding element.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.translation import get_language
from transmeta import fallback_language

from apps.campaigns.models import Campaign
from apps.knowledge.docs import (
    Doc,
    Entry,
    assign,
    document,
    image_url,
    index,
    link,
    save_image,
)
from apps.knowledge.kinds.data import (
    _short,
    _world_ref,
    foe_entry,
    readable_foe,
    visible_foes,
)
from apps.knowledge.kinds.world import untranslated
from apps.rules.models import Foe, FoeAction, FoeResistanceOrWeakness, FoeType

FOE_FIELDS = {
    "name": "The foe's name.",
    "short_description": "What the foe is and how it fights, as Markdown.",
    "type": "The foe type, by name or id.",
    "health": "Health, at least 1.",
    "movement": "Movement, at least 0.",
    "strength": "Strength, at least 0.",
    "dexterity": "Dexterity, at least 0.",
    "mind": "Mind, at least 0.",
    "actions": "Actions per round, at least 1.",
    "stress_test_succeeded_stress": "Stress for a succeeded stress test, at least 0.",
    "stress_test_failed_stress": "Stress for a failed stress test, at least 0.",
    "resistances": "List of resistances, by name or id; replaces the current ones.",
    "weaknesses": "List of weaknesses, by name or id; replaces the current ones.",
}
FOE_TRANSLATED = ("name", "short_description")
FOE_MINIMUMS = {
    "health": 1,
    "movement": 0,
    "strength": 0,
    "dexterity": 0,
    "mind": 0,
    "actions": 1,
    "stress_test_succeeded_stress": 0,
    "stress_test_failed_stress": 0,
}

ACTION_FIELDS = {
    "name": "The action's name, e.g. Bite.",
    "skill": "The skill value rolled for the action, at least 0.",
    "effect": "What the action does on a hit, as Markdown.",
}
ACTION_TRANSLATED = ("name", "effect")
ACTION_MINIMUMS = {"skill": 0}

IMAGE_SLOTS = ["main"]


def editable_foe(user, slug, message="You may not edit this foe."):
    foe = readable_foe(user, slug)
    if not foe.may_edit(user):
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
        found = queryset.filter(
            Q(name_de__iexact=value) | Q(name_en__iexact=value)
        ).first()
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


def _check_minimums(obj, fields, minimums):
    for name, minimum in minimums.items():
        if name in fields and getattr(obj, name) < minimum:
            raise ValidationError(f"{name}: must be at least {minimum}")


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
    _check_minimums(foe, fields, FOE_MINIMUMS)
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


class FoeDoc(Doc):
    def read(self):
        foe = readable_foe(self.user, self.slug)
        editable = foe.may_edit(self.user)
        values = foe.as_dict()
        for key in ("name", "short_description", "type", "extensions", "actions"):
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
            editable=editable,
            fields=foe_fields() if editable else {},
            image=image_url(foe.image),
            image_slots=IMAGE_SLOTS if editable else None,
            lang=self.ctx.lang,
            untranslated=untranslated(foe, FOE_TRANSLATED) if editable else None,
            foe_type=foe.type.name,
            world=_world_ref(foe.extensions.all(), self.user),
            is_homebrew=foe.is_homebrew,
            action_list=link("foe-actions", foe=foe.slug),
        )

    def write(self, fields):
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
        if foe.may_edit(self.user):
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
        _check_minimums(action, fields, ACTION_MINIMUMS)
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
        editable = foe.may_edit(self.user)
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
        if not foe.may_edit(self.user):
            raise PermissionDenied("You may not edit this action.")
        assign(action, fields, tuple(ACTION_FIELDS), ACTION_TRANSLATED)
        _check_minimums(action, fields, ACTION_MINIMUMS)
        action.save()
        return link("foe-action", foe=foe.slug, id=action.pk)

    def delete(self):
        foe, action = self.get_action()
        if not foe.may_edit(self.user):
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
        foes = visible_foes(self.user).filter(
            pk__in=Foe.objects.homebrew(campaign=campaign)
        )
        entries = sorted(map(foe_entry, foes), key=lambda e: e.title.lower())
        intro = (
            f"Homebrew foes of [{campaign.name}]"
            f"({link('campaign', slug=campaign.slug)})."
        )
        if campaign.may_edit(self.user):
            intro += (
                " Write here to create one with the fields of a foe document "
                "(name and type required; "
                f"types: {_names(FoeType.objects.all())}). It is kept in the "
                "campaign plot's holding element, hidden from the players. Add "
                "its actions afterwards in its actions list."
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
        foe = Foe(
            created_by=self.user,
            is_homebrew=True,
            homebrew_campaign=campaign,
        )
        relations = _assign_foe(foe, fields)
        _fill_fallback(foe, ("name",))
        foe.save()
        foe.extensions.set(campaign.extensions.all())
        _set_relations(foe, relations)
        campaign.get_or_create_plot().get_or_create_holding_element().foes.add(foe)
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
]

"""Foes: their values, actions, features and protection, a campaign's
homebrew foes and a master plot's lore foes.

Whoever may change a foe (:func:`may_write`, the rule of every rules object:
core foes a superuser; plot lore the master's editors; other homebrew the
campaign's game master and staff, its creator while they may still edit the
character it was brewed for) writes its values (role, tier, motives and tactics,
group size and protection among them), its actions
(``/foes/<slug>/actions/``, like a character's notes), its features
(``/foes/<slug>/features/``) and its image. The protection kinds are listed
in ``/foes/protections/available.md``. Only a superuser sets the
``extensions`` of a canon foe; homebrew takes them from its campaign or
master plot. A campaign's game master creates homebrew foes in
``/campaigns/<slug>/foes/``, scoped like the homebrew dialog of the campaign
page: homebrew of the campaign, with the campaign's extensions, kept in the
campaign plot's holding element. The editors of a master plot create its
plot lore foes in ``/plots/<id>/foes/``, with the master's world, epoch and
extensions. A superuser creates canon foes in a world's list
``/worlds/<slug>/foes/`` and in an extension's list
``/extensions/<identifier>/foes/`` (:func:`create_canon_foe`).

Rows created here (actions, features, protection) keep ``is_homebrew=False``,
as the site's forms create them.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.translation import get_language
from transmeta import fallback_language, get_real_fieldname_in_each_language

from apps.armory.models import ProtectionType
from apps.campaigns.models import Campaign
from apps.homebrew.models import make_lore
from apps.homebrew.pages import site_url
from apps.homebrew.visibility import may_write_homebrew, shows_motives
from apps.knowledge.docs import (
    Doc,
    Entry,
    assign,
    check_range,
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
    _wiki_link_paths,
    _world_ref,
    flag_decides,
    foe_entry,
    inherited_values,
    readable_foe,
    visibility_values,
    visible_foes,
    write_visibility,
)
from apps.knowledge.kinds.plots import LoreList, lore_extensions
from apps.knowledge.kinds.world import (
    page_path,
    readable_extensions,
    readable_pages,
    untranslated,
)
from apps.plots.models import PlotElementFoe
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeFeature,
    FoeProtection,
    FoeResistanceOrWeakness,
    FoeType,
    _sorted_names,
)
from apps.worlds.shown import Reader

PROMPT_NOTES = """\
Foes: the world's foes (/worlds/<slug>/foes/) are shared rules content. Every \
foe row in a list gives its role and tier where set, so you can put an \
encounter together without reading each foe. A foe whose frontmatter says \
`editable: true` (your homebrew foes) takes writes of its values, including \
`type`, `resistances` and `weaknesses` by name or id from the choices in \
`fields`, its encounter values `role`, `tier`, `motives_and_tactics` and \
`group_size`, its `protections` (kinds from /foes/protections/available.md; \
protection is the exception for foes: leaders, dragons, a solo in heavy \
armour), and an image in slot `main`. Its actions (attacks with a skill \
roll) are documents in /foes/<slug>/actions/ and its features (traits that \
roll no dice) in /foes/<slug>/features/: write to the index to add one, write \
or delete an action's or feature's document to change or remove it. As game \
master, create a homebrew foe for your campaign by writing to \
/campaigns/<slug>/foes/; plot elements can then link it. A master plot's own \
foes are its plot lore: create them by writing to /plots/<id>/foes/. As \
superuser, create a world's canon foe by writing to /worlds/<slug>/foes/, and \
one of the core, a genre extension or an epoch by writing to \
/extensions/<identifier>/foes/ (/extensions/index.md lists them); set a canon \
foe's `extensions` and its `wiki_page` in its document. A foe without a \
description or image of its own shows those of its wiki page. The frontmatter \
`inherited` then names the fields and the page. Change such a text on the \
wiki page and don't copy it into the foe."""

ROLE_HINT = (
    "The foe's role in an encounter: minion (weak, comes in numbers), horde "
    "(a swarm or mob as one entry), standard, bruiser (tough, hits hard), "
    "ranged (fights from afar), skulk (sneaks and ambushes), support (helps "
    "other foes), leader (leads other foes), solo (stands alone against the "
    'whole group) or social (met with words, not blows); "" clears it.'
)
# The path of ``ProtectionKinds`` (``link`` needs the urlconf, which imports
# this module).
PROTECTIONS_AVAILABLE = "/foes/protections/available.md"
FOE_FIELDS = {
    "name": "The foe's name.",
    "short_description": "What the foe is and how it fights, as Markdown. "
    "While it is empty, the foe shows the opening of its wiki page.",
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
    "role": ROLE_HINT,
    "tier": f"How dangerous the foe is, {Foe.TIER_MIN} to {Foe.TIER_MAX}, to match "
    "encounters to the group; null clears it.",
    "motives_and_tactics": "One sentence on what the foe wants and how it "
    'fights, such as "guards the nest, flees from fire"; translated. A '
    "homebrew foe shows it only to whoever may write the foe (its campaign's "
    "game master, staff, its creator while they may edit the character it "
    "was brewed for; a master plot's editors for its lore) and to the game "
    "master of its campaign (for a character's own foe, the campaign the "
    "character plays in), never to other players; a canon foe's is public.",
    "group_size": "For a minion or horde only: how many creatures the entry "
    f"stands for, 1 to {Foe.GROUP_SIZE_MAX}; null clears it. Refused for any other role (or "
    "none); setting role to another one clears it.",
    "protections": "The foe's protection as a list of "
    '{"type": <kind id or name>, "value": '
    f"1 to {FoeProtection.MAX_VALUE}}} with the kinds of {PROTECTIONS_AVAILABLE}; "
    "replaces the current ones, [] removes all. Protection is the exception "
    "for foes: a leader, a dragon or a solo in heavy armour. Minions, hordes "
    "and most standard foes have none.",
}
EXTENSIONS_FIELD = {
    "extensions": "Superuser, canon foes only: the extensions the foe belongs "
    "to, a list of identifiers from /extensions/index.md (at least one); "
    "replaces the current ones. Homebrew takes them from its campaign or "
    "master plot.",
}
WIKI_PAGE_FIELD = {
    "wiki_page": "Superuser, canon foes only: the wiki page about the foe, by "
    "path (/worlds/<slug>/wiki/<slug>.md) or slug; null removes the link "
    "and writes the text and image the foe showed into it, unless the page is "
    "in a private or inactive world. A page "
    "has at most one foe and shows its values. While short_description or the "
    "image is empty, the foe shows the opening or the image of the page.",
}
FOE_TRANSLATED = ("name", "short_description", "motives_and_tactics")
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
    "tier": (Foe.TIER_MIN, Foe.TIER_MAX),
    "group_size": (1, Foe.GROUP_SIZE_MAX),
}
# Written after the foe is saved (:func:`_set_relations`).
RELATION_FIELDS = ("resistances", "weaknesses", "extensions", "protections")
# The values a foe document lists, in this order.
VALUE_FIELDS = (
    "health",
    "movement",
    "strength",
    "dexterity",
    "mind",
    "stress_test_succeeded_stress",
    "stress_test_failed_stress",
)

ACTION_FIELDS = {
    "name": "The action's name, e.g. Bite.",
    "skill": "The number of d6 rolled for the action, 0 to 100.",
    "effect": "What the action does on a hit, as Markdown; may be empty.",
}
ACTION_TRANSLATED = ("name", "effect")
ACTION_RANGES = {"skill": (0, 100)}

FEATURE_FIELDS = {
    "name": "The feature's name, e.g. Pack tactics.",
    "description": "What the feature does, as Markdown. Features roll no "
    "dice; an attack with a skill roll is an action.",
    "kind": "passive (always in effect), action (the foe uses it on its turn) "
    "or reaction (the foe uses it in answer to something); a label only. "
    "Default passive.",
    "ordering": "Position among the foe's features, 0 to 1000; a new one goes last.",
}
FEATURE_TRANSLATED = ("name", "description")
FEATURE_RANGES = {"ordering": (0, 1000)}

IMAGE_SLOTS = ["main"]


#: Whether ``user`` may change ``foe``, its actions, features, protection and
#: image: the rule of every rules object (``homebrew.visibility.
#: may_write_homebrew``). A superuser alone changes core foes, so they stay as
#: reviewed; the editors of the master plot its plot lore; other homebrew the
#: campaign's game master and staff, its creator only while they may still
#: edit the character it was brewed for.
may_write = may_write_homebrew


def may_set_extensions(foe, user):
    """Only a superuser sets the extensions and the wiki page, and only of a
    canon foe: the wiki page shows the foe's values to all its readers."""
    return user.is_superuser and not foe.is_homebrew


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
    """Copy fallback-language text from the active language.

    A foe or action created in English needs its German name too, as the
    site's forms always fill it. Optional text (an action's effect) is copied
    when there is some, and may stay empty.
    """
    fallback = fallback_language()
    for name in translated:
        attname = f"{name}_{fallback}"
        if getattr(obj, attname):
            continue
        setattr(obj, attname, getattr(obj, f"{name}_{get_language()}") or "")
        if not getattr(obj, attname) and not obj._meta.get_field(attname).blank:
            raise ValidationError(f"{name}: required")


def _extensions(foe, value, user):
    """The extensions ``value`` names by identifier, if ``user`` may set them."""
    if not user.is_superuser:
        raise PermissionDenied("extensions: only a superuser sets a foe's extensions.")
    if foe.is_homebrew:
        raise ValidationError(
            "extensions: a homebrew foe takes its extensions from its campaign "
            "or master plot."
        )
    if not isinstance(value, list) or not value:
        raise ValidationError(
            "extensions: expected a list of at least one identifier from "
            "/extensions/index.md"
        )
    found = {}
    for identifier in value:
        if not isinstance(identifier, str):
            raise ValidationError("extensions: expected identifiers (strings)")
        found[identifier] = None
    extensions = {
        extension.identifier: extension
        for extension in Extension.objects.filter(identifier__in=found)
    }
    for identifier in found:
        if identifier not in extensions:
            raise ValidationError(
                f"extensions: no extension '{identifier}'; see /extensions/index.md"
            )
    return list(extensions.values())


def _wiki_page(foe, value, user):
    """The wiki page ``value`` names by path or slug, if ``user`` may set it."""
    if not may_set_extensions(foe, user):
        raise PermissionDenied(
            "wiki_page: only a superuser links a wiki page, and only to a canon foe."
        )
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("wiki_page: expected a path, a slug or null")
    slug = value.strip().rstrip("/").rsplit("/", 1)[-1].removesuffix(".md")
    page = readable_pages(user).filter(slug=slug).first()
    if page is None:
        raise ValidationError(f"wiki_page: no wiki page '{value}'")
    other = Foe.objects.filter(wiki_page=page).exclude(pk=foe.pk).first()
    if other is not None:
        raise ValidationError(
            f"wiki_page: {page_path(page)} already belongs to {link('foe', slug=other.slug)}"
        )
    return page


def _protections(value):
    """``[(ProtectionType, value)]`` from the ``protections`` field."""
    if not isinstance(value, list):
        raise ValidationError(
            'protections: expected a list such as [{"type": 1, "value": 2}]'
        )
    kinds = ProtectionType.objects.all()
    rows = {}
    for row in value:
        if not isinstance(row, dict) or set(row) != {"type", "value"}:
            raise ValidationError(
                'protections: each entry is {"type": <kind id or name>, "value": '
                f"<number>}}; kinds in {PROTECTIONS_AVAILABLE}"
            )
        kind = _choice(kinds, row["type"], "protections type")
        if kind in rows:
            raise ValidationError(f"protections: {kind} is listed twice")
        rows[kind] = check_range(
            f"protections {kind}", row["value"], 1, FoeProtection.MAX_VALUE
        )
    return list(rows.items())


def check_values(fields, ranges):
    """``check_range`` for the integers ``fields`` sets, before ``assign``
    validates them: its validator messages would say less. ``None``, which
    clears a nullable field, passes."""
    for name, (minimum, maximum) in ranges.items():
        if fields.get(name) is not None:
            check_range(name, fields[name], minimum, maximum)


def _assign_foe(foe, fields, user):
    """Write ``fields`` (see ``foe_fields``) to ``foe``; returns the relations.

    The resistances, weaknesses, extensions and protections need a saved
    foe, so the caller sets them after ``save()`` with :func:`_set_relations`.
    """
    fields = dict(fields)
    special = {
        name: fields.pop(name)
        for name in ("type", "wiki_page", *RELATION_FIELDS)
        if name in fields
    }
    check_values(fields, FOE_RANGES)
    assign(foe, fields, tuple(FOE_FIELDS), FOE_TRANSLATED)
    _check_group_size(foe, fields)
    if "type" in special:
        foe.type = _choice(FoeType.objects.all(), special["type"], "type")
    if "wiki_page" in special:
        foe.wiki_page = _wiki_page(foe, special["wiki_page"], user)
    relations = {
        name: _choices(FoeResistanceOrWeakness.objects.all(), special[name], name)
        for name in ("resistances", "weaknesses")
        if name in special
    }
    if "extensions" in special:
        relations["extensions"] = _extensions(foe, special["extensions"], user)
    if "protections" in special:
        relations["protections"] = _protections(special["protections"])
    return relations


def _check_group_size(foe, fields):
    """Only a minion or horde has a group size (``Foe.GROUP_SIZE_ROLES``), as in
    the site's foe forms. A write that sets another role without naming
    ``group_size`` clears it; one that would leave a group size on another
    role is refused. A write that names neither leaves the foe as it is."""
    if foe.role in Foe.GROUP_SIZE_ROLES or not {"role", "group_size"} & set(fields):
        return
    if "group_size" not in fields:
        foe.group_size = None
    elif foe.group_size is not None:
        raise ValidationError(
            "group_size: only a minion or horde has a group size; set role to "
            '"minion" or "horde", or group_size to null'
        )


def _set_relations(foe, relations):
    for name, objects in relations.items():
        if name == "protections":
            _set_protections(foe, objects)
        else:
            getattr(foe, name).set(objects)


def _set_protections(foe, rows):
    """Give ``foe`` exactly the protection ``rows`` (``[(kind, value)]``)."""
    foe.foeprotection_set.exclude(
        protection_type__in=[kind for kind, _value in rows]
    ).delete()
    for kind, value in rows:
        foe.foeprotection_set.update_or_create(
            protection_type=kind, defaults={"value": value}
        )


def _choice_hint(hint, queryset):
    return f"{hint} Choices: {_names(queryset)}."


def foe_fields(foe=None, user=None):
    """``FOE_FIELDS`` with the current type and resistance choices, and
    ``extensions`` where ``user`` may set them on ``foe``."""
    kinds = FoeResistanceOrWeakness.objects.all()
    fields = FOE_FIELDS | {
        "type": _choice_hint(FOE_FIELDS["type"], FoeType.objects.all()),
        "resistances": _choice_hint(FOE_FIELDS["resistances"], kinds),
        "weaknesses": _choice_hint(FOE_FIELDS["weaknesses"], kinds),
    }
    if foe is not None and may_set_extensions(foe, user):
        fields |= EXTENSIONS_FIELD | WIKI_PAGE_FIELD
    return fields


def action_line(foe, action, editable):
    name = f"**{action.name}**"
    if editable:
        name = f"[{name}]({link('foe-action', foe=foe.slug, id=action.pk)})"
    line = f"* {name} (skill {action.skill})"
    return f"{line}: {action.effect}" if action.effect else line


def feature_line(foe, feature, editable):
    name = f"**{feature.name}**"
    if editable:
        name = f"[{name}]({link('foe-feature', foe=foe.slug, id=feature.pk)})"
    return f"* {name}: {feature.description}"


def protection_label(protection):
    kind = protection.protection_type
    letter = f" ({kind.letter})" if kind.letter else ""
    return f"{kind.name}{letter} {protection.value}"


def value_lines(foe, protections):
    """The foe's encounter values, values, defences and protection as bullets."""
    lines = []
    if foe.role:
        lines.append(f"* role: {foe.role}")
    if foe.tier is not None:
        lines.append(f"* tier: {foe.tier}")
    if foe.group_size is not None:
        lines.append(f"* group size: {foe.group_size}")
    lines += [
        f"* {name.replace('_', ' ')}: {getattr(foe, name)}" for name in VALUE_FIELDS
    ]
    for name in ("resistances", "weaknesses"):
        names = _sorted_names(getattr(foe, name).all())
        if names:
            lines.append(f"* {name}: {', '.join(names)}")
    lines.append(f"* actions per round: {foe.actions}")
    if protections:
        lines.append(
            "* protection: " + ", ".join(protection_label(p) for p in protections)
        )
    return lines


def feature_sections(foe, features, editable):
    """``### Passive`` and so on: the foe's features by kind."""
    parts = []
    for kind, _label in FoeFeature.Kind.choices:
        lines = [
            feature_line(foe, feature, editable)
            for feature in features
            if feature.kind == kind
        ]
        if lines:
            parts.append(f"### {kind.capitalize()}\n\n" + "\n".join(lines))
    return "\n\n".join(parts) or "None."


def visibility_fields(obj, user, fields):
    """``fields`` plus ``visible_to_players`` for the game master of the
    campaign whose homebrew ``obj`` is, unless a player brewed it (the flag
    decides nothing then; ``shown_because`` says so)."""
    if flag_decides(obj, user):
        return {**fields, "visible_to_players": VISIBILITY_FIELD}
    return fields


def _foe_entries(foes, user):
    reader = Reader(user)
    foes = foes.select_related("wiki_page__world")
    return sorted(
        (foe_entry(foe, reader) for foe in foes), key=lambda e: e.title.lower()
    )


class FoeDoc(Doc):
    def read(self):
        foe = readable_foe(self.user, self.slug)
        editable = may_write(foe, self.user)
        fields = visibility_fields(
            foe, self.user, foe_fields(foe, self.user) if editable else {}
        )
        protections = list(foe.foeprotection_set.select_related("protection_type"))
        features = list(foe.foefeature_set.all())
        actions = foe.foeaction_set.order_by("pk")
        extensions = list(foe.extensions.all())
        text, pictured, inherited = inherited_values(foe, self.user)
        body = [text.linked]
        if foe.motives_and_tactics and shows_motives(foe, self.user, editable):
            body.append(f"## Motives and tactics\n\n{foe.motives_and_tactics}")
        body += [
            "## Values\n\n"
            + ("" if editable else "Read-only.\n\n")
            + "\n".join(value_lines(foe, protections)),
            "## Features\n\n" + feature_sections(foe, features, editable),
            "## Actions\n\n"
            + ("\n".join(action_line(foe, a, editable) for a in actions) or "None."),
        ]
        return document(
            "foe",
            foe.name,
            "\n\n".join(body),
            description=_short(text.plain),
            resource=site_url(foe, self.user),
            editable=bool(fields),
            fields=fields,
            image=image_url(pictured.image) if pictured else None,
            image_slots=IMAGE_SLOTS if editable else None,
            lang=self.ctx.lang,
            untranslated=untranslated(foe, FOE_TRANSLATED) if editable else None,
            wiki_page=self.wiki_page_path(foe),
            inherited=inherited,
            foe_type=foe.type.name,
            role=foe.role or None,
            tier=foe.tier,
            group_size=foe.group_size,
            protections=[
                {
                    "type": p.protection_type.name,
                    "id": p.protection_type_id,
                    "letter": p.protection_type.letter,
                    "value": p.value,
                }
                for p in protections
            ],
            # Only those the reader may see, as in /extensions/index.md.
            extensions=sorted(
                readable_extensions(self.user)
                .filter(pk__in=[extension.pk for extension in extensions])
                .values_list("identifier", flat=True)
            ),
            world=_world_ref(extensions, self.user),
            links=_wiki_link_paths(extensions, self.user, *body, page=text.page),
            is_homebrew=foe.is_homebrew,
            plot=link("plot", plot=foe.homebrew_plot_id) if foe.is_lore else None,
            action_list=link("foe-actions", foe=foe.slug),
            feature_list=link("foe-features", foe=foe.slug),
            protection_kinds=PROTECTIONS_AVAILABLE if editable else None,
            **visibility_values(foe, self.user),
        )

    def wiki_page_path(self, foe):
        """The path of the foe's wiki page if the reader may read it."""
        page = readable_pages(self.user).filter(pk=foe.wiki_page_id).first()
        return page_path(page) if page is not None else None

    def write(self, fields):
        fields = dict(fields)
        if "visible_to_players" in fields:
            foe = readable_foe(self.user, self.slug)
            write_visibility(foe, self.user, fields.pop("visible_to_players"))
            if not fields:
                return link("foe", slug=foe.slug)
        foe = editable_foe(self.user, self.slug)
        relations = _assign_foe(foe, fields, self.user)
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


class ProtectionKinds(Doc):
    """``/foes/protections/available.md``: the protection kinds a foe's
    ``protections`` name, with their ids."""

    def read(self):
        # The site's order of the kinds (``ProtectionType.Meta.ordering``).
        kinds = ProtectionType.objects.all()
        entries = [
            Entry(
                None,
                kind.name,
                ", ".join(
                    part
                    for part in (
                        f"id {kind.pk}",
                        kind.letter and f"letter {kind.letter}",
                        _short(kind.description, 120),
                    )
                    if part
                ),
            )
            for kind in kinds
        ]
        intro = (
            "The kinds of protection, for the `protections` of a foe document "
            '(a list of {"type": <id or name>, "value": '
            f"1 to {FoeProtection.MAX_VALUE}}}). They work as on characters. "
            "Protection is the exception for foes: a leader, a dragon or a solo "
            "in heavy armour. Minions, hordes and most standard foes have none."
        )
        return index("Protection kinds", {"Kinds": entries}, intro=intro)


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
                + " (name required)."
            )
        return index(f"Actions: {foe.name}", {"Actions": entries}, intro=intro)

    def write(self, fields):
        foe = editable_foe(self.user, self.foe, "You may not add actions to this foe.")
        action = FoeAction(foe=foe)
        check_values(fields, ACTION_RANGES)
        assign(action, fields, tuple(ACTION_FIELDS), ACTION_TRANSLATED)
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
            resource=site_url(foe, self.user),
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
        check_values(fields, ACTION_RANGES)
        assign(action, fields, tuple(ACTION_FIELDS), ACTION_TRANSLATED)
        action.save()
        return link("foe-action", foe=foe.slug, id=action.pk)

    def delete(self):
        foe, action = self.get_action()
        if not may_write(foe, self.user):
            raise PermissionDenied("You may not delete this action.")
        action.delete()


# Features


class FoeFeaturesIndex(Doc):
    """A foe's features; ``write`` adds one."""

    def read(self):
        foe = readable_foe(self.user, self.foe)
        entries = [
            Entry(
                link("foe-feature", foe=foe.slug, id=feature.pk),
                feature.name,
                f"{feature.kind}: {_short(feature.description, 120) or ''}",
            )
            for feature in foe.foefeature_set.all()
        ]
        intro = (
            f"Features of [{foe.name}]({link('foe', slug=foe.slug)}): traits "
            "that roll no dice, in their order."
        )
        if may_write(foe, self.user):
            intro += (
                " Write here to add one: "
                + ", ".join(f"`{name}`" for name in FEATURE_FIELDS)
                + " (name and description required; kind passive, action or "
                "reaction, default passive)."
            )
        return index(f"Features: {foe.name}", {"Features": entries}, intro=intro)

    def write(self, fields):
        foe = editable_foe(self.user, self.foe, "You may not add features to this foe.")
        feature = FoeFeature(foe=foe)
        check_values(fields, FEATURE_RANGES)
        assign(feature, fields, tuple(FEATURE_FIELDS), FEATURE_TRANSLATED)
        if "ordering" not in fields:
            last = foe.foefeature_set.aggregate(Max("ordering"))["ordering__max"]
            feature.ordering = 0 if last is None else last + 1
        _fill_fallback(feature, FEATURE_TRANSLATED)
        feature.full_clean()
        feature.save()
        return link("foe-feature", foe=foe.slug, id=feature.pk)


class FoeFeatureDoc(Doc):
    def get_feature(self):
        foe = readable_foe(self.user, self.foe)
        return foe, get_object_or_404(foe.foefeature_set, pk=self.id)

    def read(self):
        foe, feature = self.get_feature()
        editable = may_write(foe, self.user)
        return document(
            "foe-feature",
            feature.name,
            feature.description,
            description=f"Feature of {foe.name}, {feature.kind}",
            resource=site_url(foe, self.user),
            editable=editable,
            fields=FEATURE_FIELDS if editable else {},
            lang=self.ctx.lang,
            untranslated=(
                untranslated(feature, FEATURE_TRANSLATED) if editable else None
            ),
            foe=link("foe", slug=foe.slug),
            kind=feature.kind,
            ordering=feature.ordering,
        )

    def write(self, fields):
        foe, feature = self.get_feature()
        if not may_write(foe, self.user):
            raise PermissionDenied("You may not edit this feature.")
        check_values(fields, FEATURE_RANGES)
        assign(feature, fields, tuple(FEATURE_FIELDS), FEATURE_TRANSLATED)
        feature.save()
        return link("foe-feature", foe=foe.slug, id=feature.pk)

    def delete(self):
        foe, feature = self.get_feature()
        if not may_write(foe, self.user):
            raise PermissionDenied("You may not delete this feature.")
        feature.delete()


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
        entries = _foe_entries(foes, self.user)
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
                "shows it. " + HIDDEN_HOMEBREW_NOTE + " Add its actions and "
                "features afterwards in its actions and features lists."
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
        relations = _assign_foe(foe, fields, self.user)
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
        entries = _foe_entries(foes, self.user)
        intro = (
            f"Plot lore foes of [{plot.name}]({link('plot', plot=plot.pk)}): the "
            "master plot's own foes. Campaigns that adopt the plot get their "
            "own copies. Write here to create one with the fields of a foe "
            "document (name and type required; "
            f"types: {_names(FoeType.objects.all())}) and optionally element "
            "(the path of an element to link it to, hidden from players; "
            "without one it is on the plot in no scene) and count (how many of "
            f"it the element has, 1 to {PlotElementFoe.MAX_COUNT}, default 1; "
            "only with element). Elements of this plot can link it. Add its "
            "actions and features afterwards in its actions and features lists."
        )
        return index(f"{plot.name}: plot foes", {"Foes": entries}, intro=intro)

    def write(self, fields):
        plot = self.master()
        fields = dict(fields)
        value = fields.pop("element", None)
        element = None if value is None else self.view.resolve_element(value, "element")
        count = fields.pop("count", None)
        if count is not None:
            if element is None:
                raise ValidationError("count: needs an element to count the foe in")
            check_range("count", count, 1, PlotElementFoe.MAX_COUNT)
        if "type" not in fields:
            raise ValidationError(
                f"type: required; use a name or id of: {_names(FoeType.objects.all())}"
            )
        foe = make_lore(Foe(created_by=self.user), plot, save=False)
        relations = _assign_foe(foe, fields, self.user)
        _fill_fallback(foe, ("name",))
        with transaction.atomic():
            foe.save()
            foe.extensions.set(lore_extensions(plot))
            _set_relations(foe, relations)
            plot.foes.add(foe)
            if element is not None:
                element.foes.add(
                    foe, through_defaults={"is_visible": False, "count": count or 1}
                )
        return link("foe", slug=foe.slug)


# Canon foes of a world or an extension


def canon_foes_intro(where):
    """What the superuser writes to a list of canon foes; ``where`` names
    the extension the foe is created in."""
    return (
        "Write here to create a canon foe with the fields of a foe document "
        "(name and type required; "
        f"types: {_names(FoeType.objects.all())}). It is core rules content, "
        f"not homebrew, in {where}; `extensions` (identifiers from "
        "/extensions/index.md) adds it to further ones. The text is saved in "
        'the language of the call; write the foe again with lang="en" (or '
        '"de") for the other one. Add its actions and features afterwards in '
        "its actions and features lists."
    )


def world_foes_intro():
    """What the superuser writes to ``/worlds/<slug>/foes/index.md``."""
    return canon_foes_intro("the world's extension")


def create_canon_foe(extension, user, fields):
    """A new canon foe in ``extension`` (and the ``extensions`` that
    ``fields`` name) from ``fields``; only for superusers."""
    if not user.is_superuser:
        raise PermissionDenied("Only a superuser may create canon foes.")
    if "type" not in fields:
        raise ValidationError(
            f"type: required; use a name or id of: {_names(FoeType.objects.all())}"
        )
    foe = Foe(created_by=user, is_homebrew=False)
    relations = _assign_foe(foe, fields, user)
    relations["extensions"] = [extension] + [
        other for other in relations.get("extensions", []) if other != extension
    ]
    _fill_fallback(foe, ("name",))
    with transaction.atomic():
        foe.save()
        _set_relations(foe, relations)
    return link("foe", slug=foe.slug)


def create_world_foe(world, user, fields):
    """A new canon foe of ``world`` from ``fields``; only for superusers."""
    if not user.is_superuser:
        raise PermissionDenied("Only a superuser may create a world's foes.")
    if world.extension is None:
        raise ValidationError(
            f"The world '{world.slug}' has no extension, so it cannot have foes."
        )
    return create_canon_foe(world.extension, user, fields)


patterns = [
    path("foes/<slug:slug>.md", FoeDoc, name="foe"),
    path("foes/<slug:foe>/actions/index.md", FoeActionsIndex, name="foe-actions"),
    path("foes/<slug:foe>/actions/<int:id>.md", FoeActionDoc, name="foe-action"),
    path("foes/<slug:foe>/features/index.md", FoeFeaturesIndex, name="foe-features"),
    path("foes/<slug:foe>/features/<int:id>.md", FoeFeatureDoc, name="foe-feature"),
    path(
        "foes/protections/available.md",
        ProtectionKinds,
        name="foe-protections-available",
    ),
    path(
        "campaigns/<slug:campaign>/foes/index.md",
        CampaignFoesIndex,
        name="campaign-foes",
    ),
    path("plots/<int:plot>/foes/index.md", PlotFoesIndex, name="plot-foes"),
]

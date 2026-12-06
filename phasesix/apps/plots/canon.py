"""The homebrew a plot uses, which a master takes as plot lore or world canon.

A master links the rules content of the campaign it came from: the foes of
its elements and table tokens, and whatever its NPCs carry.
``plot_homebrew`` finds the homebrew among it that is the plot's to give
away. ``Plot.make_master`` copies it into the master's plot lore by default
(``apps.plots.lore``); what the game master picks, and the "Make homebrew
canon" admin action, becomes canon of the master's world with
``apps.homebrew.canon.promote`` instead, in place, so it outlives the
campaign that brewed it. Other campaigns' and characters' homebrew, and other masters'
plot lore, stays theirs (``foreign_homebrew``); a master's own lore is its to
make canon.
"""

from functools import reduce
from operator import or_

from django.contrib import messages
from django.db.models import Q
from django.utils.text import capfirst
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.campaigns.homebrew import HOMEBREW_TYPES
from apps.characters.models import Character
from apps.homebrew.canon import missing_english
from apps.portal.models import user_may_use_ai
from apps.rules.models import Foe
from apps.table_links.models import ObjectLink
from apps.table_phasesix import bridge

#: What a plot's NPCs link, as lookups from ``Character``: the relations
#: ``Character.clone`` copies whose target may be homebrew.
NPC_RELATIONS = (
    "lineage",
    "entity",
    "charactertemplate__template",
    "contact__occupation",
    "characterbodymodification__body_modification",
    "characterriotgear__riot_gear",
    "charactervehicle__vehicle",
    "characterweapon__weapon",
    "characteritem__item",
    "characterspell__spell",
    "characterfoe__foe",
    "characterrecipe__recipe",
    "characterquirk__quirk",
    "characterlanguage__language",
)

# Section title and Game Icon of a model's homebrew, by the related name of
# its campaign (``HomebrewModel.homebrew_campaign``).
_TYPES = {
    related_name: (title, icon)
    for related_name, _type, title, _label, icon in HOMEBREW_TYPES
}
_ORDER = [related_name for related_name, *_rest in HOMEBREW_TYPES]


def _related_model(path):
    model = Character
    for name in path.split("__"):
        model = model._meta.get_field(name).related_model
    return model


def _campaign_related_name(model):
    return f"homebrew_{model._meta.app_label}_{model._meta.model_name}_set"


def type_order(model):
    """Models in the order of the campaign's homebrew tab, others after them."""
    related_name = _campaign_related_name(model)
    if related_name in _ORDER:
        return (_ORDER.index(related_name), "")
    return (len(_ORDER), model._meta.label)


def plot_npcs(plot):
    """The characters ``Plot.clone`` copies: linked by an element, unassigned,
    or the plot's unclaimed predefined characters."""
    return Character.objects.filter(
        Q(plotelement__plot=plot)
        | Q(pk__in=plot.unassigned_npcs().values("pk"))
        | Q(pk__in=plot.pregens().values("pk"))
    ).distinct()


def _uses(plot, table):
    """``{model: Q}`` matching what ``plot`` (and ``table``) link, by model.

    That is the foes of its pool (linked by an element or not), the foes of
    the tokens on the plot's own tables (a master's) and on ``table``, a
    campaign table mastered with it, and what the plot's NPCs carry
    (``NPC_RELATIONS``), their pets' foes included. Pet tokens don't count:
    copies of a table leave them out.
    """
    npcs = Character.objects.filter(pk__in=plot_npcs(plot).values("pk"))
    sources = {}
    for path in NPC_RELATIONS:
        sources.setdefault(_related_model(path), []).append(npcs.values(path))
    tables = Q(table_object__table__game__phasesix_scope__plot=plot)
    if table is not None:
        tables |= Q(table_object__table=table)
    sources.setdefault(Foe, []).extend(
        [
            Foe.objects.filter(plots=plot).values("pk"),
            ObjectLink.objects.filter(tables, foe__isnull=False).values("foe"),
        ]
    )
    return {
        model: reduce(or_, (Q(pk__in=ids) for ids in sources[model]))
        for model in sorted(sources, key=type_order)
    }


def _owned(plot):
    """Homebrew that is the plot's to make canon.

    It belongs to the plot's campaign (a master's source campaign), to one of
    the plot's own NPCs, to nobody any more (its campaign, character and
    master are gone), or, for a master, is its own plot lore. Other masters'
    lore is never the plot's.
    """
    not_lore = Q(homebrew_plot__isnull=True)
    owned = Q(
        not_lore, homebrew_campaign__isnull=True, homebrew_character__isnull=True
    ) | Q(
        not_lore,
        homebrew_character__in=plot.plot_npc_set.filter(campaign__isnull=True),
    )
    campaign_id = plot.campaign_id or plot.homebrew_campaign_id
    if campaign_id:
        owned |= Q(not_lore, homebrew_campaign_id=campaign_id)
    if plot.is_master:
        owned |= Q(homebrew_plot=plot)
    return owned


def _homebrew(plot, table, owned):
    found = {}
    owners = _owned(plot)
    for model, used in _uses(plot, table).items():
        queryset = model.objects.filter(used, is_homebrew=True)
        if owned:
            queryset = queryset.filter(owners)
        else:
            queryset = queryset.exclude(owners)
        objects = list(queryset.order_by("pk"))
        if objects:
            found[model] = objects
    return found


def plot_homebrew(plot, table=None):
    """The homebrew ``plot`` uses and may make canon, as ``{model: [objects]}``.

    ``_uses`` says what counts as used, ``_owned`` whose homebrew the plot may
    give away. Models come in the order of the campaign's homebrew tab,
    objects by pk.
    """
    return _homebrew(plot, table, owned=True)


def foreign_homebrew(plot, table=None):
    """The homebrew ``plot`` uses that another campaign or character owns.

    Mastering leaves it homebrew; the master links it as before.
    """
    return _homebrew(plot, table, owned=False)


def flatten(found):
    """The objects of a ``plot_homebrew`` result as one list."""
    return [obj for objects in found.values() for obj in objects]


def canon_extensions(plot):
    """The extensions canon homebrew of ``plot`` joins: only its world.

    Content matches any of its extensions, so the plot's extensions would
    show it to the campaigns of other worlds that use them as well.
    """
    return [plot.world_extension]


def homebrew_groups(found):
    """``plot_homebrew`` results as sections: ``[{"title", "icon", "objects"}]``."""
    groups = []
    for model, objects in found.items():
        title, icon = _TYPES.get(
            _campaign_related_name(model),
            (capfirst(model._meta.verbose_name_plural), "gi-lorc-cauldron"),
        )
        groups.append({"title": title, "icon": icon, "objects": objects})
    return groups


def mastering_preview(plot, user):
    """What the mastering dialog offers for the plot's homebrew.

    ``groups`` come with the master in any case, ``table_groups`` only when
    the campaign's table is mastered too; each object becomes plot lore or
    world canon (``objects``: all of them). ``foreign`` stays homebrew of its
    owner.
    """
    found = plot_homebrew(plot)
    table = bridge.newest_table(plot.campaign) if plot.campaign_id else None
    with_table = plot_homebrew(plot, table) if table is not None else found
    table_only = {}
    for model, objects in with_table.items():
        extra = [obj for obj in objects if obj not in found.get(model, ())]
        if extra:
            table_only[model] = extra
    return {
        "groups": homebrew_groups(found),
        "table_groups": homebrew_groups(table_only),
        "count": len(flatten(found)),
        "objects": flatten(with_table),
        "foreign": flatten(foreign_homebrew(plot, table)),
        "scope": plot.world_extension,
        "missing_english": bool(missing_english(flatten(with_table))),
        "may_translate": user_may_use_ai(user),
    }


def report_messages(reports, lore=0):
    """``(level, text)`` pairs telling what mastering made canon, ``lore``
    (a count) plot lore, and what it left untranslated."""
    promoted = sum(len(report.promoted) for report in reports)
    untranslated = [obj for report in reports for obj in report.untranslated]
    reasons = {str(report.reason) for report in reports if report.reason}
    result = []
    if lore:
        result.append(
            (
                messages.SUCCESS,
                ngettext(
                    "%(count)d homebrew object became plot lore of the master.",
                    "%(count)d homebrew objects became plot lore of the master.",
                    lore,
                )
                % {"count": lore},
            )
        )
    if not promoted:
        return result
    result.append(
        (
            messages.SUCCESS,
            ngettext(
                "%(count)d homebrew object became canon content.",
                "%(count)d homebrew objects became canon content.",
                promoted,
            )
            % {"count": promoted},
        )
    )
    if untranslated:
        text = _("Still without English: %(names)s.") % {
            "names": ", ".join(str(obj) for obj in untranslated)
        }
        result.append((messages.WARNING, " ".join([text, *sorted(reasons)])))
    return result

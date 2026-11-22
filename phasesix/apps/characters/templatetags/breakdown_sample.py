"""Sample breakdowns for the sidebar design (T80), until T82 wires the real ones (T79).

Only a sidebar request with ``?breakdown-sample`` gets one, so the live sheet shows
no made-up numbers: ``=1`` gives a realistic list, ``=all`` one entry of every kind,
``=single`` a value with nothing but its base, ``=short`` two or three entries.
The sources are the character's real rows, so the links to their sidebars work.

T82: delete this module and every ``{% breakdown_sample ... %}`` line with its
``{% load breakdown_sample %}``.
"""

from types import SimpleNamespace

from django import template
from django.utils.translation import gettext as _

register = template.Library()


def _entry(kind, label, amount, source=None, note=None):
    return SimpleNamespace(
        kind=kind, label=label, amount=amount, source=source, note=note
    )


@register.simple_tag(takes_context=True)
def breakdown_sample(context, character, variant=None):
    request = context.get("request")
    if request is None or "breakdown-sample" not in request.GET:
        return None
    variant = variant or request.GET.get("breakdown-sample") or "1"
    character = getattr(character, "character", character)

    templates = list(character.charactertemplate_set.select_related("template")[:4])
    lineage_template = next(
        (
            ct
            for ct in templates
            if character.lineage and ct.template_id == character.lineage.template_id
        ),
        None,
    )
    others = [ct for ct in templates if ct is not lineage_template]
    riot_gear = character.characterriotgear_set.select_related("riot_gear").first()
    quirk = character.characterquirk_set.select_related("quirk").first()
    body_modification = character.characterbodymodification_set.select_related(
        "body_modification"
    ).first()
    attribute = character.characterattribute_set.select_related("attribute").first()
    skill = character.characterskill_set.select_related("skill").first()
    lineage = str(character.lineage) if character.lineage else _("Lineage")

    if variant == "single":
        entries = [_entry("base", _("Base value"), 1)]
    elif variant == "short":
        entries = [_entry("lineage", lineage, 2)]
        if others:
            entries.append(_entry("template", str(others[0].template), 1, others[0]))
    else:
        entries = [_entry("base", _("Base value"), 1)]
        if lineage_template:
            entries.append(
                _entry(
                    "lineage_template",
                    str(lineage_template.template),
                    2,
                    lineage_template,
                )
            )
        for ct in others[:2]:
            entries.append(_entry("template", str(ct.template), 1, ct))
        if riot_gear:
            entries.append(
                _entry(
                    "riot_gear",
                    str(riot_gear.riot_gear),
                    -1,
                    riot_gear,
                    _("not equipped"),
                )
            )
        if quirk:
            entries.append(_entry("quirk", str(quirk.quirk), -1, quirk))
        if variant == "all":
            entries.insert(1, _entry("lineage", lineage, 1))
            if body_modification:
                entries.append(
                    _entry(
                        "body_modification",
                        str(body_modification.body_modification),
                        1,
                        body_modification,
                    )
                )
            if attribute:
                entries.append(
                    _entry("attribute", str(attribute.attribute), 3, attribute)
                )
            if skill:
                entries.append(_entry("skill", str(skill.skill), 2, skill))
            entries.append(_entry("encumbrance", _("Encumbrance"), -2))
            entries.append(_entry("other", _("Other"), 1))
        entries.append(_entry("manual", _("Manual adjustment"), 1))
    return SimpleNamespace(total=sum(e.amount for e in entries), entries=entries)

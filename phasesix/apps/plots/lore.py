"""Copy homebrew to a new owner and point a plot's references at the copies.

A master's plot lore (``Plot.lore``) is the master's alone. A campaign that
adopts the master gets its own copies (``Plot.clone``), and mastering or the
"Canon from this plot" panel copy campaign homebrew into lore. Both run the
same two steps:

- ``copy_homebrew(objects, campaign=... | plot=...)`` copies each object,
  with its child rows (``CHILD_ROWS``), its many-to-many links and its
  translated columns, as homebrew of the new owner. Images and files are
  shared by path. References between the copied objects (a template's
  lineage, a recipe's lore ingredient) point at the copies too. A lineage
  takes its variants with it.
- ``repoint(mapping, plot=..., npcs=..., tables=...)`` points what a plot,
  its NPCs and its tables link at the copies: element foes, every relation
  of ``apps.plots.canon.NPC_RELATIONS`` (lineage, gear, spells, pets, ...)
  and table tokens.

Nothing is deleted; the originals stay with their owner.
"""

import uuid

from django.db import models, transaction
from django.db.models import Case, Q, Value, When

from apps.characters.models import Character
from apps.homebrew.models import has_lore, make_lore
from apps.plots.canon import NPC_RELATIONS

#: Rows that belong to an object and are copied with it, by reverse accessor.
#: Child models that are homebrew themselves (``FoeAction``, ``FoeFeature``,
#: ``FoeProtection``, ``Chapter``) are only copied with their parent, never
#: on their own.
CHILD_ROWS = {
    "armory.weapon": ("weaponkeyword_set",),
    "armory.riotgear": ("riotgearmodifier_set", "riotgearprotection_set"),
    "body_modifications.bodymodification": (
        "bodymodificationsocketlocation_set",
        "bodymodificationmodifier_set",
    ),
    "horror.quirk": ("quirkmodifier_set",),
    "pantheon.priestaction": ("priestactionroll_set",),
    "potions.recipe": ("recipeingredient_set",),
    "rulebook.book": ("chapter_set",),
    "rules.foe": ("foeaction_set", "foefeature_set", "foeprotection_set"),
    "rules.template": ("templatemodifier_set", "world_images"),
    "vehicles.vehicle": (
        "vehicleprotection_set",
        "vehiclemount_set",
        "vehiclestation_set",
    ),
}


def child_models():
    """The models whose rows ``CHILD_ROWS`` copies with their parents."""
    from django.apps import apps

    children = set()
    for label, accessors in CHILD_ROWS.items():
        model = apps.get_model(label)
        for accessor in accessors:
            children.add(_child_relation(model, accessor).related_model)
    return children


def _child_relation(model, accessor):
    for relation in model._meta.related_objects:
        if relation.get_accessor_name() == accessor:
            return relation
    raise LookupError(f"{model._meta.label} has no {accessor}")


def _unique_value(field, value):
    """A fresh value for a unique field of a copy."""
    if field.is_relation:
        # A one-to-one link (a foe's wiki page) stays with the original.
        return None
    if field.name == "slug":
        # The model makes a new unique slug on save.
        return ""
    suffix = uuid.uuid4().hex[:8]
    keep = (field.max_length or 40) - len(suffix) - 1
    return f"{(value or '')[:keep]}-{suffix}"


def _new_row(obj, ids):
    """An unsaved copy of ``obj``.

    Foreign keys to objects that are copied too (``ids``: ``{model: {old
    pk: new pk}}``) point at their copies; unique fields get fresh values.
    """
    model = type(obj)
    copy = model()
    for field in model._meta.concrete_fields:
        if field.primary_key:
            continue
        value = getattr(obj, field.attname)
        if field.name == "copied_from":
            value = obj.pk
        elif field.is_relation and value is not None:
            value = ids.get(field.related_model, {}).get(value, value)
        if field.unique and value not in (None, ""):
            value = _unique_value(field, value)
        setattr(copy, field.attname, value)
    return copy


def _save_row(obj, copy, ids):
    """Save ``copy`` and give it the many-to-many links of ``obj``, but not the
    worlds it is hidden in: staff set those for canon content, and a copy that
    becomes canon later starts visible everywhere."""
    copy.save()
    for field in type(obj)._meta.many_to_many:
        if field.name == "hidden_in_worlds":
            continue
        if not field.remote_field.through._meta.auto_created:
            continue  # Through rows are child rows (CHILD_ROWS).
        targets = getattr(obj, field.name).values_list("pk", flat=True)
        mapped = ids.get(field.related_model, {})
        getattr(copy, field.name).set([mapped.get(pk, pk) for pk in targets])
    return copy


def _give_to(copy, campaign, plot):
    """Make the unsaved ``copy`` homebrew of ``campaign`` or lore of ``plot``.

    A campaign's copy is of content staff already reviewed (a master's lore),
    so it stays out of the review queue (``keep_as_homebrew``). It is the
    game master's secret until they show it (``visible_to_players``; a scene
    showing a foe or a player character holding the object shows it too,
    ``apps.homebrew.visibility``). A lore copy keeps the flag of its
    original: on lore it means nothing.
    """
    if plot is not None:
        make_lore(copy, plot, save=False)
        copy.keep_as_homebrew = False
        return
    copy.is_homebrew = True
    copy.keep_as_homebrew = True
    copy.visible_to_players = False
    copy.homebrew_campaign = campaign
    copy.homebrew_character = None
    copy.homebrew_plot = None


def _remapped_links(copy, ids):
    """The foreign keys of ``copy`` that still point at copied originals."""
    return [
        field
        for field in type(copy)._meta.concrete_fields
        if field.is_relation
        and field.name != "copied_from"
        and getattr(copy, field.attname) in ids.get(field.related_model, {})
    ]


def _with_variants(objects):
    """``objects`` and the variants of the lineages among them, without which a
    copied lineage would give its new characters no template. Not the homebrew
    variants of a canon lineage: they may be somebody else's."""
    from apps.rules.models import Lineage

    objects = list(objects)
    seen = set(objects)
    for lineage in [obj for obj in objects if isinstance(obj, Lineage)]:
        for variant in lineage.variants.filter(
            is_homebrew=lineage.is_homebrew
        ).order_by("pk"):
            if variant not in seen:
                seen.add(variant)
                objects.append(variant)
    return objects


def copy_homebrew(objects, *, campaign=None, plot=None, created_by=None, existing=None):
    """Copy ``objects`` as homebrew of ``campaign`` or as lore of ``plot``.

    Returns ``{original: copy}``. Each copy keeps its texts in every
    language, its images and files (by path) and its many-to-many links
    (but the worlds it is hidden in), and records its original in ``copied_from``; its child rows
    (``CHILD_ROWS``) are copied with it, homebrew ones (a foe's actions) for
    the new owner as well. Links between the copied objects point at the
    copies. ``plot`` must be a master (``make_lore``). ``created_by`` (if
    given) becomes the author of copies that have one. ``existing``
    (``{original: copy}``) are copies made before: they are not copied
    again, copies link them and the result includes them. Child models
    among ``objects`` are left out: they come with their parents. A lineage
    brings its variants (``_with_variants``), which the result includes too.
    """
    if (campaign is None) == (plot is None):
        raise ValueError("Copy homebrew to either a campaign or a plot")
    children = child_models()
    existing = dict(existing or {})
    objects = [
        obj
        for obj in _with_variants(objects)
        if type(obj) not in children and obj not in existing
    ]
    mapping = {}
    ids = {}
    for original, copy in existing.items():
        ids.setdefault(type(original), {})[original.pk] = copy.pk
    with transaction.atomic():
        for obj in objects:
            copy = _new_row(obj, ids)
            _give_to(copy, campaign, plot)
            if created_by is not None and hasattr(copy, "created_by_id"):
                copy.created_by = created_by
            mapping[obj] = _save_row(obj, copy, ids)
            ids.setdefault(type(obj), {})[obj.pk] = copy.pk
        # Copies made before the objects they link: point them at the copies.
        for copy in mapping.values():
            fields = _remapped_links(copy, ids)
            for field in fields:
                old = getattr(copy, field.attname)
                setattr(copy, field.attname, ids[field.related_model][old])
            if fields:
                copy.save(update_fields=[field.name for field in fields])
        for obj, copy in mapping.items():
            _copy_children(obj, copy, ids, campaign, plot)
    return existing | mapping


def _copy_children(obj, copy, ids, campaign, plot):
    for accessor in CHILD_ROWS.get(obj._meta.label_lower, ()):
        parent_field = _child_relation(type(obj), accessor).field
        for row in getattr(obj, accessor).all():
            row_copy = _new_row(row, ids)
            setattr(row_copy, parent_field.attname, copy.pk)
            if has_lore(type(row)) and row.is_homebrew:
                _give_to(row_copy, campaign, plot)
            _save_row(row, row_copy, ids)


def _case(field, pairs):
    return Case(
        *(When(**{field: old}, then=Value(new)) for old, new in pairs.items()),
        output_field=models.IntegerField(),
    )


def _update(queryset, field, pairs):
    """Point ``field`` of ``queryset`` rows from the old pks of ``pairs`` to the new."""
    if not pairs:
        return 0
    return queryset.filter(**{f"{field}__in": list(pairs)}).update(
        **{field: _case(field, pairs)}
    )


def _pk_pairs(mapping):
    """``{model: {original pk: copy pk}}``."""
    pairs = {}
    for original, copy in mapping.items():
        pairs.setdefault(type(original), {})[original.pk] = copy.pk
    return pairs


def repoint(mapping, *, plot=None, npcs=None, tables=(), campaign=None):
    """Point what ``plot``, ``npcs``, ``tables`` and ``campaign`` link at the copies.

    ``mapping`` is ``{original: copy}`` from ``copy_homebrew``. That covers
    the foes of ``plot``'s elements and of its pool, every relation of ``NPC_RELATIONS`` of
    the ``npcs`` (a queryset or ids of characters; their lineage, gear,
    spells, pets, contacts' occupations, ...), the foe tokens of ``tables``
    and the campaign's own links: its recipes and forbidden templates.
    ``inside_q`` must match exactly these relations.
    """
    from apps.campaigns.models import CampaignRecipe
    from apps.plots.models import PlotElementFoe, PlotFoe
    from apps.potions.models import Recipe
    from apps.rules.models import Foe, Template
    from apps.table_phasesix import bridge

    pairs = _pk_pairs(mapping)
    if not pairs:
        return
    with transaction.atomic():
        foes = pairs.get(Foe, {})
        if plot is not None:
            _update(
                PlotElementFoe.objects.filter(plotelement__plot=plot), "foe_id", foes
            )
            # An original whose copy is already in the pool goes; the copy stays once.
            pool = set(
                PlotFoe.objects.filter(plot=plot).values_list("foe_id", flat=True)
            )
            PlotFoe.objects.filter(
                plot=plot,
                foe_id__in=[
                    old for old, new in foes.items() if old in pool and new in pool
                ],
            ).delete()
            _update(PlotFoe.objects.filter(plot=plot), "foe_id", foes)
        if npcs is not None:
            npc_ids = list(
                npcs.values_list("pk", flat=True)
                if hasattr(npcs, "values_list")
                else npcs
            )
            for path in NPC_RELATIONS:
                _repoint_npc_relation(path, npc_ids, pairs)
            _repoint_vehicle_installations(npc_ids, pairs)
        if tables:
            # Foe tokens link their foe by ``TableObject.source``.
            bridge.repoint("foe", foes, tables=tables)
        if campaign is not None:
            _update(
                CampaignRecipe.objects.filter(campaign=campaign),
                "recipe_id",
                pairs.get(Recipe, {}),
            )
            forbidden = [
                (original, copy)
                for original, copy in mapping.items()
                if isinstance(original, Template)
            ]
            forbidden_ids = set(
                campaign.forbidden_templates.filter(
                    pk__in=[original.pk for original, _copy in forbidden]
                ).values_list("pk", flat=True)
            )
            swapped = [
                (original, copy)
                for original, copy in forbidden
                if original.pk in forbidden_ids
            ]
            if swapped:
                campaign.forbidden_templates.remove(*(o for o, _c in swapped))
                campaign.forbidden_templates.add(*(c for _o, c in swapped))


def _repoint_npc_relation(path, npc_ids, pairs):
    names = path.split("__")
    if len(names) == 1:
        field = Character._meta.get_field(names[0])
        _update(
            Character.objects.filter(pk__in=npc_ids),
            field.attname,
            pairs.get(field.related_model, {}),
        )
        return
    relation = Character._meta.get_field(names[0])
    model = relation.related_model
    field = model._meta.get_field(names[1])
    _update(
        model.objects.filter(**{f"{relation.field.name}__in": npc_ids}),
        field.attname,
        pairs.get(field.related_model, {}),
    )


def _repoint_vehicle_installations(npc_ids, pairs):
    """The machinery installed on the NPCs' vehicles: the copied machinery, on the
    mount at the same place of the copied vehicle (a copy keeps its mounts' order)."""
    from apps.characters.models import CharacterVehicleMachinery
    from apps.vehicles.models import VehicleMachinery, VehicleMount

    rows = CharacterVehicleMachinery.objects.filter(
        character_vehicle__character__in=npc_ids
    )
    _update(rows, "machinery_id", pairs.get(VehicleMachinery, {}))
    moved = rows.exclude(mount__vehicle=models.F("character_vehicle__vehicle"))
    for row in moved.select_related("mount", "character_vehicle"):
        old = list(
            VehicleMount.objects.filter(vehicle_id=row.mount.vehicle_id).values_list(
                "pk", flat=True
            )
        )
        new = list(
            VehicleMount.objects.filter(
                vehicle_id=row.character_vehicle.vehicle_id
            ).values_list("pk", flat=True)
        )
        row.mount_id = new[old.index(row.mount_id)]
        row.save(update_fields=["mount"])


def campaign_copies(objects, campaign):
    """``{original: copy}`` of ``objects`` the campaign already has copies of.

    Copies it still owns (``copied_from``, homebrew of ``campaign``), the
    newest one per original, edited or not, and shown to players or not:
    reusing them keeps their ``visible_to_players``. Child models are left
    out.
    """
    children = child_models()
    by_model = {}
    for obj in objects:
        if type(obj) not in children and has_lore(type(obj)):
            by_model.setdefault(type(obj), {})[obj.pk] = obj
    found = {}
    for model, originals in by_model.items():
        copies = model._default_manager.filter(
            is_homebrew=True,
            homebrew_campaign=campaign,
            homebrew_plot__isnull=True,
            copied_from__in=list(originals),
        ).order_by("pk")
        for copy in copies:
            found[originals[copy.copied_from_id]] = copy
    return found


def adopt_lore(master, clone, campaign, npcs):
    """Give ``campaign`` its own copies of ``master``'s lore; return the mapping.

    Copies the campaign kept from adopting the master before are used again,
    so adopting it twice does not duplicate them; the rest is copied, written
    by the campaign's game master. The adopting ``clone`` of the master and
    its ``npcs`` link the copies afterwards. Tables copied later pass the
    mapping to ``repoint`` (``apps.table_phasesix.cloning.clone_table``).
    """
    lore = [obj for queryset in master.lore().values() for obj in queryset]
    mapping = copy_homebrew(
        lore,
        campaign=campaign,
        created_by=campaign.created_by,
        existing=campaign_copies(lore, campaign),
    )
    repoint(mapping, plot=clone, npcs=npcs)
    return mapping


# "Canon from this plot": canon a master took from its source campaign, back
# into plot lore.


def object_key(obj):
    """``"<app>.<model>:<pk>"``: how forms name one object of any model."""
    return f"{obj._meta.label_lower}:{obj.pk}"


def canon_from_plot(master):
    """``{model: [objects]}``: canon the master uses that came from its source campaign.

    That is content made canon in place (``apps.homebrew.canon.promote``
    keeps ``homebrew_campaign``) and linked by the master's elements, NPCs or
    tables (``apps.plots.canon._uses``). Models in homebrew tab order,
    objects by pk; empty for a master without a source campaign.
    """
    from apps.plots.canon import _uses

    if not master.is_master or not master.homebrew_campaign_id:
        return {}
    found = {}
    for model, used in _uses(master, None).items():
        objects = list(
            model.objects.filter(
                used,
                is_homebrew=False,
                homebrew_campaign_id=master.homebrew_campaign_id,
            ).order_by("pk")
        )
        if objects:
            found[model] = objects
    return found


def objects_by_key(master, keys):
    """The objects of ``canon_from_plot`` named by ``keys``, in its order."""
    keys = set(keys)
    return [
        obj
        for objects in canon_from_plot(master).values()
        for obj in objects
        if object_key(obj) in keys
    ]


def adopting_plots(master):
    """The campaign plots that adopted ``master``, with their campaigns."""
    from apps.plots.models import Plot

    return list(
        Plot.objects.filter(cloned_from=master, campaign__isnull=False)
        .select_related("campaign__created_by")
        .order_by("pk")
    )


def inside_q(relation, campaign_ids, plot_ids):
    """Rows of ``relation`` (a reverse relation of a content model) that
    belong to the campaigns or plots and that ``repoint`` points at copies, as
    a Q; None for every other relation.

    Keep it in step with ``repoint``: a row counted inside here must be one
    ``turn_canon_into_lore`` repoints for the adopters, or the original
    would leave them linked to the source campaign's homebrew.
    """
    from apps.campaigns.models import Campaign, CampaignRecipe
    from apps.characters.models import CharacterVehicleMachinery
    from apps.plots.models import Plot, PlotElement, PlotElementFoe, PlotFoe

    model, name = relation.related_model, relation.field.name
    characters = Q(campaign__in=campaign_ids) | Q(plot__in=plot_ids)
    if model is Character and name in NPC_RELATIONS:
        return characters
    for path in NPC_RELATIONS:
        first, _sep, field = path.partition("__")
        if not field:
            continue
        reverse = Character._meta.get_field(first)
        if model is reverse.related_model and name == field:
            owner = reverse.field.name
            return Q(**{f"{owner}__campaign__in": campaign_ids}) | Q(
                **{f"{owner}__plot__in": plot_ids}
            )
    covered = {
        (PlotElementFoe, "foe"): Q(plotelement__plot__in=plot_ids),
        (PlotElement, "foes"): Q(plot__in=plot_ids),
        (PlotFoe, "foe"): Q(plot__in=plot_ids),
        (Plot, "foes"): Q(pk__in=plot_ids),
        (CampaignRecipe, "recipe"): Q(campaign__in=campaign_ids),
        # Machinery installed on the characters' vehicles (_repoint_vehicle_installations).
        (CharacterVehicleMachinery, "machinery"): Q(
            character_vehicle__character__campaign__in=campaign_ids
        )
        | Q(character_vehicle__character__plot__in=plot_ids),
        (Campaign, "forbidden_templates"): Q(pk__in=campaign_ids),
    }
    return covered.get((model, name))


def used_elsewhere(obj, campaign_ids, plot_ids, selected=()):
    """Whether anything outside the campaigns and plots links ``obj``.

    Every reverse relation counts but the object's own child rows
    (``CHILD_ROWS``). Only relations ``repoint`` covers can be inside
    (``inside_q``); others (a lineage's variants, vehicle machinery firing a
    weapon) count as outside, and so do rows of other objects unless they are
    ``selected`` too. A lineage that is not selected needs its variant ``obj``.
    """
    lineage = getattr(obj, "variant_of", None)
    if lineage is not None and lineage not in selected:
        return True
    model = type(obj)
    own = set(CHILD_ROWS.get(model._meta.label_lower, ()))
    selected_pks = {}
    for other in selected:
        selected_pks.setdefault(type(other), set()).add(other.pk)
    for relation in model._meta.related_objects:
        if relation.get_accessor_name() in own:
            continue
        related = relation.related_model
        rows = related._default_manager.filter(**{relation.field.name: obj})
        inside = inside_q(relation, campaign_ids, plot_ids)
        if inside is not None:
            rows = rows.exclude(inside)
        if related in selected_pks:
            rows = rows.exclude(pk__in=selected_pks[related])
        if rows.exists():
            return True
    return _tokens_elsewhere(obj, campaign_ids, plot_ids)


def _tokens_elsewhere(obj, campaign_ids, plot_ids):
    """Whether tokens on tables outside the campaigns and plots link ``obj`` (a foe,
    say). Tokens link by ``TableObject.source``, which ``related_objects`` doesn't
    walk; ``repoint`` points the inside ones at the copies."""
    from apps.table_phasesix import bridge

    if bridge.kind_of(obj) is None:
        return False
    inside = bridge.table_model().objects.filter(
        Q(game__phasesix_scope__campaign__in=campaign_ids)
        | Q(game__phasesix_scope__plot__in=plot_ids)
    )
    return bridge.objects_of(obj).exclude(table__in=inside).exists()


def canon_to_lore_plan(master, objects):
    """What turning ``objects`` into plot lore does, for the confirm dialog.

    ``{"adopters": [plots], "objects": [{"object", "stays_canon"}]}``: every
    object becomes lore of the master and each adopting campaign gets a copy;
    the original goes back to the source campaign's homebrew unless
    something outside that campaign, the master and its adopters links it
    (``stays_canon``).
    """
    from apps.plots.models import Plot

    adopters = adopting_plots(master)
    source = master.homebrew_campaign
    campaign_ids = [source.pk] + [plot.campaign_id for plot in adopters]
    plot_ids = [master.pk] + [plot.pk for plot in adopters]
    plot_ids += list(Plot.objects.filter(campaign=source).values_list("pk", flat=True))
    return {
        "source": source,
        "adopters": adopters,
        "objects": [
            {
                "object": obj,
                "stays_canon": used_elsewhere(obj, campaign_ids, plot_ids, objects),
            }
            for obj in objects
        ],
    }


def turn_canon_into_lore(master, objects):
    """Make ``objects`` (from ``canon_from_plot``) plot lore of ``master``.

    The master gets lore copies and links them; every adopting campaign gets
    its own copy of that lore (reusing one it has) and its plot, characters,
    tables, recipes and forbidden templates link it. Each original goes back to the source campaign's
    homebrew, reviewed, unless ``canon_to_lore_plan`` says it stays canon.
    Nothing is deleted. Returns the plan.

    An adopter's new copies start hidden from its players like every
    adopted lore (``_give_to``), although the canon they replace was visible:
    that is intended. Players keep seeing a copy their characters hold or a
    visible scene link shows, both repointed to it; the game master shows the
    rest.
    """
    from apps.table_phasesix import bridge

    plan = canon_to_lore_plan(master, objects)
    with transaction.atomic():
        lore = copy_homebrew(objects, plot=master)
        repoint(
            lore,
            plot=master,
            npcs=master.plot_npc_set.all(),
            tables=list(bridge.tables_of(master)),
        )
        for plot in plan["adopters"]:
            campaign = plot.campaign
            copies = copy_homebrew(
                list(lore.values()),
                campaign=campaign,
                created_by=campaign.created_by,
                existing=campaign_copies(list(lore.values()), campaign),
            )
            repoint(
                {original: copies[copy] for original, copy in lore.items()},
                plot=plot,
                npcs=Character.objects.filter(Q(plot=plot) | Q(campaign=campaign)),
                tables=[*bridge.tables_of(campaign), *bridge.tables_of(plot)],
                campaign=campaign,
            )
        for entry in plan["objects"]:
            if entry["stays_canon"]:
                continue
            obj = entry["object"]
            obj.is_homebrew = True
            obj.keep_as_homebrew = True
            obj.save(update_fields=["is_homebrew", "keep_as_homebrew"])
    plan["lore"] = lore
    return plan

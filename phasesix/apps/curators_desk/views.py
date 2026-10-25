import logging
from functools import reduce
from operator import or_

from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db import models
from django.db.models import Count, Max, Min, Q, Sum
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import TemplateView

from apps.armory.models import Item, RiotGear, Weapon, WeaponModification
from apps.campaigns.models import Roll
from apps.curators_desk.ai import generate_square_image, translate_to_english
from apps.curators_desk.forms import get_homebrew_review_form_class
from apps.curators_desk.utils import (
    get_homebrew_model,
    get_homebrew_models,
    get_models_with_translations,
)
from apps.magic.models import BaseSpell
from apps.plots.forms import MasterPlotHeaderForm
from apps.plots.models import Plot
from apps.plots.views import master_plot_context
from apps.portal.models import user_may_use_ai
from apps.rules.models import (
    CHARACTER_ASPECT_CHOICES,
    Attribute,
    Extension,
    Foe,
    Lineage,
    Skill,
    Template,
    TemplateModifier,
)

logger = logging.getLogger(__name__)


# Sigils for the review queue: a homebrew without an image shows its kind instead.
HOMEBREW_SIGILS = {
    "Item": "gi-lorc-knapsack",
    "Weapon": "gi-lorc-crossed-swords",
    "RiotGear": "gi-lorc-breastplate",
    "Language": "gi-lorc-conversation",
    "Template": "gi-delapouite-person",
    "Foe": "gi-lorc-wolf-head",
    "BaseSpell": "gi-lorc-fairy-wand",
    "Quirk": "gi-delapouite-carnival-mask",
    "BodyModification": "gi-lorc-mechanical-arm",
    "Recipe": "gi-lorc-cauldron",
}
DEFAULT_HOMEBREW_SIGIL = "gi-delapouite-scroll-quill"


def get_homebrew_review_models():
    """Homebrew models a curator can review, i.e. the ones with a review form."""
    return [m for m in get_homebrew_models() if get_homebrew_review_form_class(m)]


def homebrew_review_queue(model):
    """The homebrew of one model that waits for review, oldest first."""
    field_names = {field.name for field in model._meta.get_fields()}
    related = ["homebrew_character", "homebrew_campaign"]
    if "created_by" in field_names:
        related.append("created_by__profile")
    if "type" in field_names and model._meta.get_field("type").is_relation:
        related.append("type")
    order = ["created_at", "pk"] if "created_at" in field_names else ["pk"]
    return (
        model.objects.filter(is_homebrew=True, keep_as_homebrew=False)
        .select_related(*related)
        .order_by(*order)
    )


def describe_homebrew_model(model):
    """What the queue shows about a homebrew model."""
    return {
        "model_name": model.__name__,
        "verbose_name_plural": model._meta.verbose_name_plural,
        "sigil": HOMEBREW_SIGILS.get(model.__name__, DEFAULT_HOMEBREW_SIGIL),
    }


def describe_homebrew_entry(obj):
    """Attach what an entry of the review queue shows to ``obj``."""
    model = type(obj)
    form_class = get_homebrew_review_form_class(model)
    obj.has_image_field = "image" in form_class.base_fields
    obj.sigil = HOMEBREW_SIGILS.get(model.__name__, DEFAULT_HOMEBREW_SIGIL)
    type_field = getattr(obj, "type", None)
    if type_field is not None and hasattr(obj, "get_type_display"):
        obj.review_type = obj.get_type_display()
    else:
        obj.review_type = type_field
    obj.misses_english_name = hasattr(obj, "name_en") and not obj.name_en
    obj.misses_image = obj.has_image_field and not obj.image
    obj.admin_url = reverse(
        f"admin:{model._meta.app_label}_{model._meta.model_name}_change",
        args=[obj.pk],
    )
    return obj


def homebrew_queue_summary(counts):
    """The queue summary from ``(model description, count)`` pairs."""
    waiting = [dict(model, count=count) for model, count in counts if count]
    clear = [model for model, count in counts if not count]
    return {
        "total": sum(model["count"] for model in waiting),
        "waiting": waiting,
        "clear": clear,
    }


def current_homebrew_queue_summary():
    return homebrew_queue_summary(
        [
            (describe_homebrew_model(model), homebrew_review_queue(model).count())
            for model in get_homebrew_review_models()
        ]
    )


# Widgets that need the full width of the edit panel; other fields share a row.
WIDE_REVIEW_WIDGETS = (
    forms.Textarea,
    forms.SelectMultiple,
    forms.CheckboxSelectMultiple,
    forms.FileInput,
)


def review_field_rows(form):
    """The visible fields as ``(field, english_twin, wide)``.

    Each German field is paired with its English twin; pairs and wide widgets
    span the whole panel, short fields flow side by side.
    """
    rows = []
    paired = set()
    for field in form.visible_fields():
        if field.name in paired:
            continue
        twin = f"{field.name[:-3]}_en" if field.name.endswith("_de") else None
        if twin in form.fields and not form[twin].is_hidden:
            rows.append((field, form[twin], True))
            paired.add(twin)
        else:
            wide = isinstance(field.field.widget, WIDE_REVIEW_WIDGETS)
            rows.append((field, None, wide))
    return rows


def attach_review_form(obj, form):
    obj.review_form = form
    obj.review_field_rows = review_field_rows(form)


def render_review_form(request, obj, form):
    """Render the review form fragment for one homebrew object.

    The response also refreshes the entry's summary line out of band, so a saved
    name or a generated image shows up there as well.
    """
    describe_homebrew_entry(obj)
    attach_review_form(obj, form)
    return render(
        request,
        "curators_desk/fragments/review_homebrew_form.html",
        {"object": obj, "model_name": type(obj).__name__, "refresh_summary": True},
    )


class DashboardView(TemplateView):
    template_name = "curators_desk/dashboard.html"


class RollStatisticsView(TemplateView):
    template_name = "curators_desk/fragments/roll_statistics.html"

    # Ranked entries shown per category before the "show more" toggle.
    top_count = 10

    categories = (
        (Attribute, _("Attributes"), "gi gi-lorc-muscle-up"),
        (Skill, _("Skills"), "gi gi-delapouite-skills"),
        (Weapon, _("Weapons"), "gi gi-lorc-crossed-swords"),
        (BaseSpell, _("Spells"), "gi gi-lorc-magic-swirl"),
    )

    @staticmethod
    def _roll_names(obj):
        """A roll counts for an object when its header is the German or English name."""
        return {name for name in (obj.name_de, obj.name_en) if name}

    def _get_category(self, title, icon, objects, rolls_by_header):
        rolled, unrolled = [], []
        for obj in objects:
            roll_count = sum(
                rolls_by_header.get(name, 0) for name in self._roll_names(obj)
            )
            if roll_count:
                rolled.append({"object": obj, "roll_count": roll_count})
            else:
                unrolled.append(obj)
        rolled.sort(key=lambda e: (-e["roll_count"], str(e["object"]).casefold()))
        for rank, element in enumerate(rolled, start=1):
            element["rank"] = rank
        unrolled.sort(key=lambda o: str(o).casefold())
        return {
            "title": title,
            "icon": icon,
            "top": rolled[: self.top_count],
            "more": rolled[self.top_count :],
            "unrolled": unrolled,
            "max_count": rolled[0]["roll_count"] if rolled else 0,
            "roll_total": sum(e["roll_count"] for e in rolled),
            "rolled_count": len(rolled),
            "object_count": len(rolled) + len(unrolled),
        }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        objects = [list(model.objects.all()) for model, _t, _i in self.categories]
        names = {
            name for group in objects for obj in group for name in self._roll_names(obj)
        }
        # One grouped query for every category instead of a COUNT per object.
        rolls_by_header = dict(
            Roll.objects.filter(header__in=names)
            .order_by()
            .values("header")
            .annotate(count=Count("id"))
            .values_list("header", "count")
        )
        context["object_list"] = [
            self._get_category(title, icon, group, rolls_by_header)
            for (_model, title, icon), group in zip(
                self.categories, objects, strict=True
            )
        ]
        return context


class TemplateStatisticsView(TemplateView):
    template_name = "curators_desk/fragments/template_statistics.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        extension_id = self.request.GET.get("e")
        templates_qs = Template.objects.all()
        if extension_id:
            try:
                active_extension = Extension.objects.get(id=extension_id)
                templates_qs = templates_qs.filter(extensions=active_extension)
            except Extension.DoesNotExist:
                active_extension = None
        else:
            active_extension = None

        modifiers_qs = TemplateModifier.objects.filter(template__in=templates_qs)

        def get_stats_for_field(field_name, modifier_field, all_items_map):
            item_to_templates = {}
            item_to_pos_templates = {}
            all_modifiers_for_field = modifiers_qs.filter(
                **{f"{field_name}__isnull": False}
            ).select_related("template")
            for mod in all_modifiers_for_field:
                item_id = getattr(mod, field_name)
                if isinstance(item_id, models.Model):
                    item_id = item_id.pk

                if item_id not in item_to_templates:
                    item_to_templates[item_id] = []
                if mod.template not in item_to_templates[item_id]:
                    item_to_templates[item_id].append(mod.template)

                if getattr(mod, modifier_field) > 0:
                    if item_id not in item_to_pos_templates:
                        item_to_pos_templates[item_id] = []
                    if mod.template not in item_to_pos_templates[item_id]:
                        item_to_pos_templates[item_id].append(mod.template)

            agg_stats = (
                modifiers_qs.filter(**{f"{field_name}__isnull": False})
                .values(field_name)
                .annotate(
                    sum_val=Sum(modifier_field),
                    count_val=Count("id"),
                    max_val=Max(modifier_field),
                    min_val=Min(modifier_field),
                )
            )

            pos_agg_stats = (
                modifiers_qs.filter(
                    **{f"{field_name}__isnull": False, f"{modifier_field}__gt": 0}
                )
                .values(field_name)
                .annotate(pos_sum_val=Sum(modifier_field))
            )
            pos_sums = {item[field_name]: item["pos_sum_val"] for item in pos_agg_stats}

            stats_sum = {}
            stats_pos_sum = {}
            stats_count = {}
            stats_max = {}
            stats_min = {}

            max_min_queries = []
            for stat in agg_stats:
                item_id = stat[field_name]
                item_obj = all_items_map.get(item_id)
                if not item_obj:
                    continue

                stats_sum[item_obj] = [
                    stat["sum_val"],
                    item_to_templates.get(item_id, []),
                ]
                stats_count[item_obj] = [
                    stat["count_val"],
                    item_to_templates.get(item_id, []),
                ]
                stats_pos_sum[item_obj] = [
                    pos_sums.get(item_id, 0),
                    item_to_pos_templates.get(item_id, []),
                ]

                max_val = stat["max_val"]
                min_val = stat["min_val"]

                stats_max[item_obj] = [max_val, []]
                stats_min[item_obj] = [min_val, []]

                max_min_queries.append(
                    Q(**{field_name: item_id, modifier_field: max_val})
                )
                max_min_queries.append(
                    Q(**{field_name: item_id, modifier_field: min_val})
                )

            if not max_min_queries:
                for item_obj in all_items_map.values():
                    if item_obj not in stats_sum:
                        stats_sum[item_obj] = [0, []]
                        stats_pos_sum[item_obj] = [0, []]
                        stats_count[item_obj] = [0, []]
                        stats_max[item_obj] = [-999, []]
                        stats_min[item_obj] = [999, []]
                return (
                    stats_sum,
                    stats_pos_sum,
                    stats_count,
                    stats_max,
                    stats_min,
                )

            relevant_modifiers = modifiers_qs.filter(
                reduce(or_, max_min_queries)
            ).select_related("template")

            for mod in relevant_modifiers:
                item_id = getattr(mod, field_name)
                if isinstance(item_id, models.Model):
                    item_id = item_id.pk
                item_obj = all_items_map.get(item_id)
                mod_val = getattr(mod, modifier_field)

                if item_obj in stats_max and stats_max[item_obj][0] == mod_val:
                    if mod.template not in stats_max[item_obj][1]:
                        stats_max[item_obj][1].append(mod.template)

                if item_obj in stats_min and stats_min[item_obj][0] == mod_val:
                    if mod.template not in stats_min[item_obj][1]:
                        stats_min[item_obj][1].append(mod.template)

            return stats_sum, stats_pos_sum, stats_count, stats_max, stats_min

        aspect_map = {a[0]: a[0] for a in CHARACTER_ASPECT_CHOICES}
        (
            aspects_sum,
            aspects_positive_sum,
            aspects_count,
            aspects_max,
            aspects_min,
        ) = get_stats_for_field("aspect", "aspect_modifier", aspect_map)

        attribute_map = {obj.pk: obj for obj in Attribute.objects.all()}
        (
            attributes_sum,
            attributes_positive_sum,
            attributes_count,
            attributes_max,
            attributes_min,
        ) = get_stats_for_field("attribute", "attribute_modifier", attribute_map)

        skill_map = {obj.pk: obj for obj in Skill.objects.all()}
        (
            skills_sum,
            skills_positive_sum,
            skills_count,
            skills_max,
            skills_min,
        ) = get_stats_for_field("skill", "skill_modifier", skill_map)

        context.update(
            {
                "aspects_max": dict(
                    reversed(sorted(aspects_max.items(), key=lambda item: item[1][0]))
                ),
                "aspects_min": dict(
                    sorted(aspects_min.items(), key=lambda item: item[1][0])
                ),
                "aspects_count": dict(
                    reversed(sorted(aspects_count.items(), key=lambda item: item[1][0]))
                ),
                "aspects_sum": dict(
                    reversed(sorted(aspects_sum.items(), key=lambda item: item[1][0]))
                ),
                "aspects_positive_sum": dict(
                    reversed(
                        sorted(
                            aspects_positive_sum.items(), key=lambda item: item[1][0]
                        )
                    )
                ),
                "attributes_max": dict(
                    reversed(
                        sorted(attributes_max.items(), key=lambda item: item[1][0])
                    )
                ),
                "attributes_min": dict(
                    sorted(attributes_min.items(), key=lambda item: item[1][0])
                ),
                "attributes_count": dict(
                    reversed(
                        sorted(attributes_count.items(), key=lambda item: item[1][0])
                    )
                ),
                "attributes_sum": dict(
                    reversed(
                        sorted(attributes_sum.items(), key=lambda item: item[1][0])
                    )
                ),
                "attributes_positive_sum": dict(
                    reversed(
                        sorted(
                            attributes_positive_sum.items(), key=lambda item: item[1][0]
                        )
                    )
                ),
                "skills_max": dict(
                    reversed(sorted(skills_max.items(), key=lambda item: item[1][0]))
                ),
                "skills_min": dict(
                    sorted(skills_min.items(), key=lambda item: item[1][0])
                ),
                "skills_count": dict(
                    reversed(sorted(skills_count.items(), key=lambda item: item[1][0]))
                ),
                "skills_sum": dict(
                    reversed(sorted(skills_sum.items(), key=lambda item: item[1][0]))
                ),
                "skills_positive_sum": dict(
                    reversed(
                        sorted(skills_positive_sum.items(), key=lambda item: item[1][0])
                    )
                ),
                "all_extensions": Extension.objects.filter(is_active=True),
                "active_extension": active_extension,
            }
        )
        return context


class TemplatesByIdView(TemplateView):
    template_name = "curators_desk/fragments/_template_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        ids = self.request.GET.get("ids")
        if ids:
            ids = [int(i) for i in ids.split(",") if i]
            context["templates"] = Template.objects.filter(id__in=ids)
        else:
            context["templates"] = Template.objects.none()
        return context


class ExtensionGrid(TemplateView):
    """A matrix of game content objects (rows) and extensions (columns).

    Curators toggle one object's membership in one extension per cell; the POST answers with the
    re-rendered toggle button.
    """

    template_name = "curators_desk/fragments/extension_grid.html"
    toggle_template_name = "curators_desk/fragments/_extension_grid_toggle.html"

    MODEL_MAP = {
        "template": (Template, "admin:rules_template_change"),
        "lineage": (Lineage, "admin:rules_lineage_change"),
        "skill": (Skill, "admin:rules_skill_change"),
        "item": (Item, "admin:armory_item_change"),
        "weapon": (Weapon, "admin:armory_weapon_change"),
        "weaponmodification": (
            WeaponModification,
            "admin:armory_weaponmodification_change",
        ),
        "riotgear": (RiotGear, "admin:armory_riotgear_change"),
        "foe": (Foe, "admin:rules_foe_change"),
    }

    GRID_TYPES = (
        ("template", _("Templates")),
        ("lineage", _("Lineages")),
        ("skill", _("Skills")),
        ("item", _("Items")),
        ("weapon", _("Weapons")),
        ("weaponmodification", _("Weapon mods")),
        ("riotgear", _("Riot gear")),
        ("foe", _("Foes")),
    )

    # Column groups in display order: (key, label, icon).
    EXTENSION_GROUPS = (
        ("core", _("Core"), "fas fa-lock"),
        (Extension.TYPE_EPOCH, _("Epochs"), "fas fa-hourglass-half"),
        (Extension.TYPE_WORLD, _("Worlds"), "fas fa-globe-europe"),
        (Extension.TYPE_EXTENSION, _("Extensions"), "fas fa-puzzle-piece"),
    )

    @classmethod
    def extension_groups(cls):
        """Every extension, grouped into mandatory core, epochs, worlds and optional extensions."""
        extensions = {key: [] for key, _label, _icon in cls.EXTENSION_GROUPS}
        for extension in Extension.objects.all():
            extensions["core" if extension.is_mandatory else extension.type].append(
                extension
            )
        groups = []
        for key, label, icon in cls.EXTENSION_GROUPS:
            for index, extension in enumerate(extensions[key]):
                extension.cell_class = f"extension-grid-kind-{key}"
                if not index:
                    extension.cell_class += " extension-grid-group-start"
            if extensions[key]:
                groups.append(
                    {
                        "key": key,
                        "label": label,
                        "icon": icon,
                        "extensions": extensions[key],
                    }
                )
        return groups

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        grid_type = kwargs.get("type")
        model, admin_url = self.MODEL_MAP.get(grid_type, (None, None))

        groups = self.extension_groups()
        extensions = [e for group in groups for e in group["extensions"]]
        context["extension_groups"] = groups
        context["extensions"] = extensions
        context["type"] = grid_type
        context["grid_types"] = self.GRID_TYPES
        context["admin_url"] = admin_url

        object_list = []
        if model:
            object_list = list(model.objects.prefetch_related("extensions"))
            for obj in object_list:
                extension_ids = {ext.id for ext in obj.extensions.all()}
                obj.extension_cells = [(e, e.id in extension_ids) for e in extensions]
        context["object_list"] = object_list
        return context

    def post(self, request, *args, **kwargs):
        model, _admin_url = self.MODEL_MAP.get(kwargs.get("type"), (None, None))
        if not model:
            return HttpResponseBadRequest()

        try:
            obj = model.objects.get(id=request.POST.get("object"))
            extension = Extension.objects.get(id=request.POST.get("extension"))
        except (ValueError, model.DoesNotExist, Extension.DoesNotExist):
            return HttpResponseBadRequest()

        included = obj.extensions.filter(pk=extension.pk).exists()
        if included:
            obj.extensions.remove(extension)
        else:
            obj.extensions.add(extension)

        return render(
            request,
            self.toggle_template_name,
            {
                "type": kwargs.get("type"),
                "object_id": obj.id,
                "extension": extension,
                "included": not included,
            },
        )


class TranslationStatusView(TemplateView):
    template_name = "curators_desk//fragments/translation_status.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["translation_models"] = [
            {
                "name": model._meta.verbose_name,
                "id": model.__name__,
                "admin_url_name": f"admin:{model._meta.app_label}_{model.__name__.lower()}_change",
                "qs": model.objects.all(),
                "translatable_fields": [
                    field for field in model._meta.translatable_fields
                ],
            }
            for model in get_models_with_translations()
        ]

        return context


class ReviewHomebrewView(TemplateView):
    template_name = "curators_desk/fragments/review_homebrew.html"

    @staticmethod
    def _build_homebrew_table(model, bound_form=None, bound_object_id=None):
        """One model's section of the queue.

        The edit forms load when an entry is opened, except a bound form with
        errors, which is rendered open.
        """
        if not get_homebrew_review_form_class(model):
            return None
        objects = list(homebrew_review_queue(model))
        for obj in objects:
            describe_homebrew_entry(obj)
            if bound_form and bound_object_id == obj.id:
                attach_review_form(obj, bound_form)
        return dict(describe_homebrew_model(model), objects=objects)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        tables = [
            table
            for model in get_homebrew_review_models()
            if (table := self._build_homebrew_table(model))
        ]
        context["homebrew_tables"] = [table for table in tables if table["objects"]]
        context["summary"] = homebrew_queue_summary(
            [(table, len(table["objects"])) for table in tables]
        )
        return context


class KeepHomebrewView(View):
    def post(self, request, *args, **kwargs):
        if not user_may_use_ai(request.user):
            raise PermissionDenied()
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = None
        for m in get_homebrew_models():
            if m.__name__ == model_name:
                model = m
                break

        if model:
            try:
                obj = model.objects.get(id=object_id)
                obj.keep_as_homebrew = True
                obj.save()

                response = HttpResponse(status=204)
                response["HX-Trigger"] = "refresh-curators-desk-review-homebrew"
                return response
            except model.DoesNotExist:
                return HttpResponse("Object not found", status=404)

        return HttpResponse("Model not found", status=400)


class AcceptHomebrewView(View):
    def post(self, request, *args, **kwargs):
        if not user_may_use_ai(request.user):
            raise PermissionDenied()
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = None
        for m in get_homebrew_models():
            if m.__name__ == model_name:
                model = m
                break

        if model:
            try:
                obj = model.objects.get(id=object_id)
                obj.is_homebrew = False
                obj.save()

                response = HttpResponse(status=204)
                response["HX-Trigger"] = "refresh-curators-desk-review-homebrew"
                return response
            except model.DoesNotExist:
                return HttpResponse("Object not found", status=404)

        return HttpResponse("Model not found", status=400)


class UpdateHomebrewView(View):
    def get(self, request, *args, **kwargs):
        """The edit form of one entry, loaded when the curator opens it."""
        model = get_homebrew_model(request.GET.get("model_name"))
        form_class = model and get_homebrew_review_form_class(model)
        if not form_class:
            return HttpResponse("Model not found", status=400)
        object_id = request.GET.get("object_id")
        obj = model.objects.filter(id=object_id).first() if object_id else None
        if obj is None:
            return HttpResponse("Object not found", status=404)
        return render_review_form(
            request, obj, form_class(instance=obj, prefix=f"{model.__name__}-{obj.id}")
        )

    def post(self, request, *args, **kwargs):
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = get_homebrew_model(model_name)
        if not model:
            return HttpResponse("Model not found", status=400)

        try:
            obj = model.objects.get(id=object_id)
        except model.DoesNotExist:
            return HttpResponse("Object not found", status=404)

        form_class = get_homebrew_review_form_class(model)
        if not form_class:
            return HttpResponse("Form not found", status=400)

        prefix = f"{model.__name__}-{object_id}"
        form = form_class(
            request.POST,
            request.FILES,
            instance=obj,
            prefix=prefix,
        )

        post_save_action = request.POST.get("post_save_action")
        if form.is_valid():
            obj = form.save()
            if post_save_action == "accept":
                obj.is_homebrew = False
                obj.keep_as_homebrew = False
                obj.save(update_fields=["is_homebrew", "keep_as_homebrew"])
            elif post_save_action == "keep":
                obj.keep_as_homebrew = True
                obj.save(update_fields=["keep_as_homebrew"])
            if not post_save_action:
                refreshed_form = form_class(instance=obj, prefix=prefix)
                return render_review_form(request, obj, refreshed_form)
            bound_form = None
            bound_object_id = None
        else:
            if not post_save_action:
                return render_review_form(request, obj, form)
            bound_form = form
            bound_object_id = obj.id

        table = ReviewHomebrewView._build_homebrew_table(
            model, bound_form=bound_form, bound_object_id=bound_object_id
        )
        return render(
            request,
            "curators_desk/fragments/review_homebrew_table.html",
            {"table": table, "oob_summary": current_homebrew_queue_summary()},
        )


class TranslateHomebrewView(View):
    @staticmethod
    def _extract_translation_payload(form):
        payload = {}
        for field_name in form.fields:
            if not field_name.endswith("_de"):
                continue
            english_field = f"{field_name[:-3]}_en"
            if english_field not in form.fields:
                continue
            value = form.data.get(form.add_prefix(field_name), "").strip()
            if value:
                payload[field_name] = value
        return payload

    def post(self, request, *args, **kwargs):
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = get_homebrew_model(model_name)
        if not model:
            return HttpResponse("Model not found", status=400)

        try:
            obj = model.objects.get(id=object_id)
        except model.DoesNotExist:
            return HttpResponse("Object not found", status=404)

        form_class = get_homebrew_review_form_class(model)
        if not form_class:
            return HttpResponse("Form not found", status=400)

        prefix = f"{model.__name__}-{object_id}"
        data = request.POST.copy()
        form = form_class(
            data,
            request.FILES,
            instance=obj,
            prefix=prefix,
        )

        if not settings.OPENAI_API_KEY:
            form.add_error(None, _("OpenAI API key is not configured."))
            return render_review_form(request, obj, form)

        payload = self._extract_translation_payload(form)
        if not payload:
            return render_review_form(request, obj, form)

        try:
            translations = translate_to_english(payload)
        except Exception:
            logger.exception(
                "OpenAI translate failed model=%s", settings.OPENAI_TRANSLATION_MODEL
            )
            form.add_error(None, _("Translation failed. Please try again."))
            return render_review_form(request, obj, form)

        for de_field, translation in translations.items():
            english_field = f"{de_field[:-3]}_en"
            if english_field not in form.fields:
                continue
            data[form.add_prefix(english_field)] = translation

        updated_form = form_class(
            data,
            request.FILES,
            instance=obj,
            prefix=prefix,
        )
        return render_review_form(request, obj, updated_form)


class GenerateHomebrewImageView(View):
    @staticmethod
    def _build_image_prompt(form):
        values = []
        for field_name in form.fields:
            if not field_name.endswith("_en"):
                continue
            value = form.data.get(form.add_prefix(field_name), "").strip()
            if value:
                values.append(value)
        if not values:
            values.append(str(form.instance))
        joined = " ".join(values)
        prompt_parts = []
        if hasattr(form.instance, "extensions"):
            world_extension = form.instance.extensions.filter(type="w").first()
            if world_extension and world_extension.image_prompt_prefix:
                prompt_parts.append(world_extension.image_prompt_prefix.strip())
        prompt_parts.append(
            f"Create a square (1:1) illustration for the following item: {joined}."
        )
        prompt_parts.append("Do not include any text or typography in the image.")
        return " ".join(prompt_parts)

    def post(self, request, *args, **kwargs):
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = get_homebrew_model(model_name)
        if not model:
            return HttpResponse("Model not found", status=400)

        try:
            obj = model.objects.get(id=object_id)
        except model.DoesNotExist:
            return HttpResponse("Object not found", status=404)

        form_class = get_homebrew_review_form_class(model)
        if not form_class:
            return HttpResponse("Form not found", status=400)

        if "image" not in form_class.base_fields:
            return HttpResponse("Image field not found", status=400)

        prefix = f"{model.__name__}-{object_id}"
        form = form_class(
            request.POST,
            request.FILES,
            instance=obj,
            prefix=prefix,
        )

        if not settings.OPENAI_API_KEY:
            form.add_error(None, _("OpenAI API key is not configured."))
            return render_review_form(request, obj, form)

        prompt = self._build_image_prompt(form)

        try:
            image_bytes = generate_square_image(prompt)
            filename = f"{model.__name__.lower()}_{obj.id}_generated.png"
            obj.image.save(filename, ContentFile(image_bytes), save=True)
        except Exception:
            logger.exception(
                "OpenAI image generation failed model=%s", settings.OPENAI_IMAGE_MODEL
            )
            form.add_error(None, _("Image generation failed. Please try again."))
            return render_review_form(request, obj, form)

        refreshed_form = form_class(instance=obj, prefix=prefix)
        return render_review_form(request, obj, refreshed_form)


def master_table_urls(master):
    """Where to open a master's table, or create one (``apps.table``)."""
    # ``tables`` is prefetched for the list, so take the first one from it.
    tables = master.tables.all()
    if tables:
        return reverse("table:detail", kwargs={"pk": tables[0].pk}), None
    return None, reverse("table:create_master_table", kwargs={"pk": master.pk})


class MasterPlotsView(TemplateView):
    """Every master plot, published or private, with how often it was adopted."""

    template_name = "curators_desk/fragments/master_plots.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        masters = list(
            Plot.objects.templates()
            .select_related(
                "world_extension", "epoch_extension", "homebrew_campaign", "created_by"
            )
            .prefetch_related("extensions", "tables")
            .annotate(adoption_count=Count("plot", distinct=True))
            .order_by("name")
        )
        for master in masters:
            master.table_url, master.create_table_url = master_table_urls(master)
        context["masters"] = masters
        return context


class MasterPlotView(TemplateView):
    """The editor of one master plot, outside any campaign."""

    template_name = "curators_desk/master_plot.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot = get_object_or_404(
            Plot.objects.templates().select_related("homebrew_campaign"),
            pk=self.kwargs["pk"],
        )
        plot.table_url, plot.create_table_url = master_table_urls(plot)
        plot.adoption_count = Plot.objects.filter(cloned_from=plot).count()
        context.update(master_plot_context(plot, self.request.user))
        context["header_form"] = MasterPlotHeaderForm(
            instance=plot, auto_id="master-plot-%s"
        )
        return context


class DeleteMasterPlotView(View):
    """Ask before deleting a master (GET), delete it with its content (POST).

    Campaigns that adopted it keep their copies.
    """

    def get_master(self):
        return get_object_or_404(Plot.objects.templates(), pk=self.kwargs["pk"])

    def get(self, request, *args, **kwargs):
        master = self.get_master()
        return render(
            request,
            "curators_desk/fragments/delete_master_plot.html",
            {
                "master": master,
                "adoption_count": Plot.objects.filter(cloned_from=master).count(),
            },
        )

    def post(self, request, *args, **kwargs):
        self.get_master().delete_with_content()
        return HttpResponseRedirect(
            reverse("curators_desk:dashboard") + "#master-plots"
        )

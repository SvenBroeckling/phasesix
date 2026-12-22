import logging
from types import SimpleNamespace

from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count, F
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import FormView, TemplateView
from django_htmx.http import (
    HttpResponseClientRedirect,
    reswap,
    trigger_client_event,
)
from taflor_server.views import TableDetailView

from apps.armory.models import Item, RiotGear, Weapon, WeaponModification
from apps.campaigns.models import Roll
from apps.campaigns.own_worlds import generic_world_extension
from apps.curators_desk.ai import generate_square_image, translate_to_english
from apps.curators_desk.forms import PlayOrderForm, get_homebrew_review_form_class
from apps.curators_desk.lore import (
    CREATE_TYPES,
    DELETE_HINT,
    Note,
    canon_count,
    canon_to_lore_notes,
    field_rows,
    lore_canon_notes,
    lore_count,
    lore_form,
    lore_formsets,
    lore_formsets_valid,
    lore_sections,
    lore_type,
    make_lore_canon,
    master_canon_groups,
    save_lore,
)
from apps.curators_desk.utils import (
    SHORT_EN_PERCENT,
    get_homebrew_model,
    get_homebrew_models,
    get_models_with_translations,
    open_translations_q,
    translation_counts,
    translation_issues,
    with_translation_status,
)
from apps.homebrew.canon import check_variant_lineages
from apps.homebrew.models import has_lore
from apps.magic.models import BaseSpell, SpellTemplate
from apps.plots.forms import MasterPlotCreateForm, MasterPlotSettingsForm
from apps.plots.lore import (
    adopting_plots,
    objects_by_key,
    turn_canon_into_lore,
)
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
from apps.table_phasesix import bridge
from apps.table_phasesix.host import master_table_url
from apps.worlds import resolve
from apps.worlds.models import World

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
    """The homebrew of one model that waits for review, oldest first.

    Plot lore is left out: it belongs to its master plot, not to a world.
    """
    field_names = {field.name for field in model._meta.get_fields()}
    related = ["homebrew_character", "homebrew_campaign"]
    if "created_by" in field_names:
        related.append("created_by__profile")
    if "type" in field_names and model._meta.get_field("type").is_relation:
        related.append("type")
    order = ["created_at", "pk"] if "created_at" in field_names else ["pk"]
    queryset = model.objects.filter(is_homebrew=True, keep_as_homebrew=False)
    if has_lore(model):
        queryset = queryset.filter(homebrew_plot__isnull=True)
    return queryset.select_related(*related).order_by(*order)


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


def get_homebrew_object(model, object_id):
    """The object with this id, or None for a missing, unknown or non-numeric id."""
    if not object_id or not object_id.isdigit():
        return None
    return model.objects.filter(id=object_id).first()


def accept_homebrew(obj):
    """Make ``obj`` shared content for everyone; it leaves the review queue.
    A variant of a homebrew lineage is refused (``check_variant_lineages``)."""
    check_variant_lineages([obj])
    obj.is_homebrew = False
    obj.keep_as_homebrew = False
    obj.save(update_fields=["is_homebrew", "keep_as_homebrew"])


def keep_homebrew(obj):
    """Leave ``obj`` with its owner; it leaves the review queue."""
    obj.keep_as_homebrew = True
    obj.save(update_fields=["keep_as_homebrew"])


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
    """How templates modify the aspects, attributes or skills, one section at a time.

    Every aspect, attribute and skill of the section is a row, including the ones no
    template touches, so over- and under-served entries stand out when sorted.
    """

    template_name = "curators_desk/fragments/template_statistics.html"
    sections = {
        "aspects": (_("Aspects"), "aspect", "aspect_modifier"),
        "attributes": (_("Attributes"), "attribute", "attribute_modifier"),
        "skills": (_("Skills"), "skill", "skill_modifier"),
    }
    # Column key: (label, short label for phones).
    columns = {
        "name": (_("Name"), _("Name")),
        "count": (_("Modifiers"), "#"),
        "sum": (_("Sum"), "Σ"),
        "positive_sum": (_("Positive sum"), "Σ+"),
        "min": (_("Min"), _("Min")),
        "max": (_("Max"), _("Max")),
    }
    default_sort = "sum"

    @staticmethod
    def get_items(section):
        if section == "aspects":
            return list(CHARACTER_ASPECT_CHOICES)
        model = Attribute if section == "attributes" else Skill
        return [(obj.pk, str(obj)) for obj in model.objects.all()]

    @staticmethod
    def get_rows(items, modifiers):
        """Aggregate (item, value, template id) triples into one row per item."""
        entries = {key: [] for key, _name in items}
        for key, value, template_id in modifiers:
            if key in entries:
                entries[key].append((value, template_id))

        def template_ids(selected):
            return list(dict.fromkeys(template_id for _value, template_id in selected))

        rows = []
        for key, name in items:
            item_entries = entries[key]
            values = [value for value, _id in item_entries if value is not None]
            minimum = min(values, default=None)
            maximum = max(values, default=None)
            rows.append(
                {
                    "key": key,
                    "name": name,
                    "count": len(item_entries),
                    "sum": sum(values),
                    "positive_sum": sum(value for value in values if value > 0),
                    "min": minimum,
                    "max": maximum,
                    "template_ids": template_ids(item_entries),
                    "positive_template_ids": template_ids(
                        e for e in item_entries if e[0] is not None and e[0] > 0
                    ),
                    "min_template_ids": template_ids(
                        e for e in item_entries if values and e[0] == minimum
                    ),
                    "max_template_ids": template_ids(
                        e for e in item_entries if values and e[0] == maximum
                    ),
                }
            )
        return rows

    @staticmethod
    def sort_rows(rows, sort, descending):
        """Sort by one column; ties keep name order, missing min/max values go last."""
        rows = sorted(rows, key=lambda row: str(row["name"]).lower())
        if sort == "name":
            return rows[::-1] if descending else rows
        present = [row for row in rows if row[sort] is not None]
        missing = [row for row in rows if row[sort] is None]
        return sorted(present, key=lambda row: row[sort], reverse=descending) + missing

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        section = self.request.GET.get("section")
        if section not in self.sections:
            section = "aspects"
        sort = self.request.GET.get("sort")
        if sort not in self.columns:
            sort = self.default_sort
        direction = self.request.GET.get("dir")
        if direction not in ("asc", "desc"):
            direction = "asc" if sort == "name" else "desc"

        active_extension = None
        extension_id = self.request.GET.get("e", "")
        if extension_id.isdigit():
            active_extension = Extension.objects.filter(pk=extension_id).first()
        templates = Template.objects.all()
        if active_extension:
            templates = templates.filter(extensions=active_extension)

        title, field, value_field = self.sections[section]
        modifiers = TemplateModifier.objects.filter(
            template__in=templates, **{f"{field}__isnull": False}
        ).values_list(field, value_field, "template_id")
        rows = self.sort_rows(
            self.get_rows(self.get_items(section), modifiers),
            sort,
            direction == "desc",
        )

        columns = []
        for key, (label, short_label) in self.columns.items():
            default_direction = "asc" if key == "name" else "desc"
            active = key == sort
            columns.append(
                {
                    "key": key,
                    "label": label,
                    "short_label": short_label,
                    "active": active,
                    "aria_sort": (
                        ("ascending" if direction == "asc" else "descending")
                        if active
                        else "none"
                    ),
                    "next_dir": (
                        ("desc" if direction == "asc" else "asc")
                        if active
                        else default_direction
                    ),
                }
            )

        context.update(
            {
                "sections": [
                    {"key": key, "title": section_title, "active": key == section}
                    for key, (section_title, _field, _value) in self.sections.items()
                ],
                "section": section,
                "section_title": title,
                "sort": sort,
                "direction": direction,
                "columns": columns,
                "rows": rows,
                "max_count": max((row["count"] for row in rows), default=0),
                "unserved_count": sum(1 for row in rows if not row["count"]),
                "all_extensions": Extension.objects.filter(is_active=True),
                "active_extension": active_extension,
            }
        )
        return context


class TemplatesByIdView(TemplateView):
    template_name = "curators_desk/fragments/_template_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        ids = [i for i in self.request.GET.get("ids", "").split(",") if i.isdigit()]
        context["templates"] = sorted(
            Template.objects.filter(id__in=ids).select_related("category"),
            key=lambda template: (template.category.sort_order, str(template)),
        )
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
        "spell": (BaseSpell, "admin:magic_basespell_change"),
        "spelltemplate": (SpellTemplate, "admin:magic_spelltemplate_change"),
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
        ("spell", _("Spells")),
        ("spelltemplate", _("Spell templates")),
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
    """A work list of objects whose German or English texts are missing or look incomplete."""

    template_name = "curators_desk/fragments/translation_status.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        translation_models = []
        for model in get_models_with_translations():
            counts = translation_counts(model)
            translation_models.append(
                {
                    "model": model,
                    "label": model._meta.label_lower,
                    "name": capfirst(model._meta.verbose_name_plural),
                    "total": counts["total"],
                    "open": counts["open"],
                }
            )
        translation_models.sort(key=lambda m: str(m["name"]).casefold())
        open_models = [m for m in translation_models if m["open"]]
        done_models = [m for m in translation_models if not m["open"]]

        requested = self.request.GET.get("model")
        selected = next(
            (m for m in translation_models if m["label"] == requested),
            (open_models or translation_models or [None])[0],
        )
        if selected:
            model = selected["model"]
            objects = list(
                with_translation_status(model.objects.all()).filter(
                    open_translations_q(model)
                )
            )
            for obj in objects:
                obj.translation_issues = translation_issues(obj)
            selected["objects"] = objects
            selected["admin_url_name"] = (
                f"admin:{model._meta.app_label}_{model._meta.model_name}_change"
            )

        object_total = sum(m["total"] for m in translation_models)
        open_total = sum(m["open"] for m in translation_models)
        context.update(
            {
                "open_models": open_models,
                "done_models": done_models,
                "selected": selected,
                "object_total": object_total,
                "open_total": open_total,
                "translated_total": object_total - open_total,
                "model_total": len(translation_models),
                "short_en_percent": SHORT_EN_PERCENT,
            }
        )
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
            obj = get_homebrew_object(model, object_id)
            if obj is None:
                return HttpResponse("Object not found", status=404)
            keep_homebrew(obj)

            response = HttpResponse(status=204)
            response["HX-Trigger"] = "refresh-curators-desk-review-homebrew"
            return response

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
            obj = get_homebrew_object(model, object_id)
            if obj is None:
                return HttpResponse("Object not found", status=404)
            try:
                accept_homebrew(obj)
            except ValidationError as error:
                return HttpResponse(" ".join(error.messages), status=409)

            response = HttpResponse(status=204)
            response["HX-Trigger"] = "refresh-curators-desk-review-homebrew"
            return response

        return HttpResponse("Model not found", status=400)


class UpdateHomebrewView(View):
    def get(self, request, *args, **kwargs):
        """The edit form of one entry, loaded when the curator opens it."""
        model = get_homebrew_model(request.GET.get("model_name"))
        form_class = model and get_homebrew_review_form_class(model)
        if not form_class:
            return HttpResponse("Model not found", status=400)
        object_id = request.GET.get("object_id")
        obj = get_homebrew_object(model, object_id)
        if obj is None:
            return HttpResponse("Object not found", status=404)
        return render_review_form(
            request, obj, form_class(instance=obj, prefix=f"{model.__name__}-{obj.id}")
        )

    def post(self, request, *args, **kwargs):
        post_save_action = request.POST.get("post_save_action")
        # Saving and accepting or keeping decides like AcceptHomebrewView and
        # KeepHomebrewView, so it needs the same permission.
        if post_save_action and not user_may_use_ai(request.user):
            raise PermissionDenied()
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = get_homebrew_model(model_name)
        if not model:
            return HttpResponse("Model not found", status=400)

        obj = get_homebrew_object(model, object_id)
        if obj is None:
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

        if form.is_valid() and post_save_action == "accept":
            try:
                check_variant_lineages([form.instance])
            except ValidationError as error:
                form.add_error(None, error)
        if form.is_valid():
            obj = form.save()
            if post_save_action == "accept":
                accept_homebrew(obj)
            elif post_save_action == "keep":
                keep_homebrew(obj)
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
        if not user_may_use_ai(request.user):
            raise PermissionDenied()
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = get_homebrew_model(model_name)
        if not model:
            return HttpResponse("Model not found", status=400)

        obj = get_homebrew_object(model, object_id)
        if obj is None:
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
    #: The world's image prompt is cut to this; the image model takes 32,000
    #: characters, and the item's own text follows it.
    MAX_STYLE_CHARS = 24000

    @classmethod
    def _build_image_prompt(cls, form, world=None):
        """The item's English texts as an illustration prompt, after the image
        prompt of ``world`` (the object's world, ``homebrew_world``) if it has
        one, as the LLM access follows it (``/worlds/<w>/image-prompt.md``)."""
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
        style = (world.image_prompt or "").strip() if world is not None else ""
        if style:
            prompt_parts.append(
                f'Follow the image style guide of the world "{world.name}" below '
                "for one square illustration.\n\n"
                f"{style[: cls.MAX_STYLE_CHARS]}\n\n"
            )
        prompt_parts.append(
            f"Create a square (1:1) illustration for the following item: {joined}."
        )
        prompt_parts.append("Do not include any text or typography in the image.")
        return " ".join(prompt_parts)

    def post(self, request, *args, **kwargs):
        if not user_may_use_ai(request.user):
            raise PermissionDenied()
        model_name = request.POST.get("model_name")
        object_id = request.POST.get("object_id")

        model = get_homebrew_model(model_name)
        if not model:
            return HttpResponse("Model not found", status=400)

        obj = get_homebrew_object(model, object_id)
        if obj is None:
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

        world = resolve.homebrew_world(obj) or request.world
        prompt = self._build_image_prompt(form, world)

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


def set_master_table_links(master):
    """Put the master's table links on it: ``table_url`` to open its table or
    ``create_table_url`` to create one. While its game is archived (on the game's
    management screen) neither, but ``table_archived`` and ``table_manage_url``, the
    screen where staff restore it, as the campaigns' table links do."""
    master.table_url = master.create_table_url = master.table_manage_url = None
    archived = bridge.archived_game(master)
    master.table_archived = archived is not None
    if archived is not None:
        master.table_manage_url = bridge.game_screen_url(archived)
        return
    table = bridge.tables_of(master).order_by("name", "pk").first()
    if table is not None:
        master.table_url = master_table_url(master, table)
    else:
        master.create_table_url = reverse(
            "table:create_master_table", kwargs={"pk": master.pk}
        )


class MasterTableView(TableDetailView):
    """A master plot's table, where staff prepare it for adopting campaigns: Taflor's
    table page at an address of the desk, so the URL says where they are. Its socket and
    endpoints stay the core's, and it opens locked for the plot's staff
    (``PhaseSixHost.page_config``). ``/table/<pk>/`` of a master table leads here
    (``PhaseSixHost.table_page_redirect``), but not the other way round.
    """

    table_kwarg = "table_pk"
    host_redirect = False

    def get_table(self):
        """Only a master plot's own table lives here."""
        master = get_object_or_404(Plot.objects.templates(), pk=self.kwargs["pk"])
        return get_object_or_404(bridge.tables_of(master), pk=self.kwargs["table_pk"])


class MasterPlotsView(TemplateView):
    """Every master plot, published or private, with how often it was adopted,
    grouped by world (``master_plot_groups``)."""

    template_name = "curators_desk/fragments/master_plots.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        masters = list(
            Plot.objects.templates()
            .select_related(
                "world_extension", "epoch_extension", "homebrew_campaign", "created_by"
            )
            .prefetch_related("extensions")
            .annotate(adoption_count=Count("plot", distinct=True))
            .with_has_pregens()
        )
        for master in masters:
            set_master_table_links(master)
        context["groups"] = master_plot_groups(masters)
        context["master_count"] = len(masters)
        return context


def master_plot_groups(masters):
    """``masters`` by world (world extension): the worlds by name and the
    generic world last, within a world the masters with a place in its play
    order first, by place, then the others by name.

    Each group has ``world``, ``masters``, ``ordered_count`` and
    ``is_generic``. The generic world has no play order: no page shows its
    masters in one (see ``world_chronicles``).
    """
    generic = generic_world_extension()
    groups = {}
    for master in masters:
        group = groups.setdefault(
            master.world_extension_id,
            SimpleNamespace(
                world=master.world_extension,
                masters=[],
                is_generic=generic is not None
                and master.world_extension_id == generic.pk,
            ),
        )
        group.masters.append(master)
    for group in groups.values():
        group.masters.sort(
            key=lambda master: (
                master.play_order is None,
                master.play_order or 0,
                master.name.casefold(),
            )
        )
        group.ordered_count = sum(m.play_order is not None for m in group.masters)
    return sorted(
        groups.values(),
        key=lambda group: (group.is_generic, str(group.world).casefold()),
    )


class PlayOrderView(View):
    """The "Play order" modal of a world's masters (GET) and their new order
    (POST, ``PlayOrderForm``).

    The order is a hint for game masters on the world page
    (``world_chronicles``) and nothing enforces it. It holds the masters of
    one world extension, published and private ones; the masters with a place
    get the numbers 1 to n in their order, the others none. Other worlds'
    masters keep theirs.
    """

    template_name = "curators_desk/fragments/play_order.html"

    def dispatch(self, request, *args, **kwargs):
        self.world_extension = get_object_or_404(
            Extension, pk=kwargs["extension_pk"], type=Extension.TYPE_WORLD
        )
        self.masters = list(
            Plot.objects.templates()
            .filter(world_extension=self.world_extension)
            .order_by(F("play_order").asc(nulls_last=True), "-created_at", "-pk")
        )
        return super().dispatch(request, *args, **kwargs)

    def render_form(self, form):
        return render(
            self.request,
            self.template_name,
            {
                "form": form,
                "world_extension": self.world_extension,
                "ordered": [m for m in self.masters if m.play_order is not None],
                "unordered": [m for m in self.masters if m.play_order is None],
            },
        )

    def get(self, request, *args, **kwargs):
        return self.render_form(PlayOrderForm(masters=self.masters))

    def post(self, request, *args, **kwargs):
        form = PlayOrderForm(request.POST, masters=self.masters)
        if not form.is_valid():
            return self.form_invalid(form)
        places = {pk: place for place, pk in enumerate(form.cleaned_data["plot"], 1)}
        for master in self.masters:
            master.play_order = places.get(master.pk)
        Plot.objects.bulk_update(self.masters, ["play_order"])
        return self.form_valid()

    def form_invalid(self, form):
        return self.render_form(form)

    def form_valid(self):
        return HttpResponseRedirect(
            reverse("curators_desk:dashboard") + "#master-plots"
        )


class PlayOrderSidebarView(PlayOrderView):
    """The play order of a world's masters in the world page's sidebar
    ("Sort chronicles"): the lists of the modal, saved after every move.

    POST answers 200 ``{"status": "ok"}`` or 400 ``{"error"}``.
    """

    template_name = "curators_desk/fragments/play_order_sidebar.html"

    def form_invalid(self, form):
        errors = [str(error) for error in form.errors.get("plot", [])]
        return JsonResponse(
            {"error": " ".join(errors) or _("The order could not be saved.")},
            status=400,
        )

    def form_valid(self):
        return JsonResponse({"status": "ok"})


def master_plot_queryset():
    """Masters with what their editor's header shows."""
    return (
        Plot.objects.templates()
        .select_related("homebrew_campaign", "world_extension", "epoch_extension")
        .prefetch_related("extensions")
    )


def unshared_master_world(plot):
    """The master's world if it is inactive or (a community world) private, so
    that not every game master may start a campaign there; else None."""
    world = resolve.extension_world(plot.world_extension_id)
    if world is None or world.is_default:
        return None
    if not world.is_active:
        return world
    if not world.is_core and world.visibility == World.Visibility.PRIVATE:
        return world
    return None


def master_header_context(plot):
    """The editor header's summary and menu, the lore tab's count and the
    master's world if it is not shared with every game master."""
    set_master_table_links(plot)
    plot.adoption_count = Plot.objects.filter(cloned_from=plot).count()
    return {
        "plot": plot,
        "lore_count": lore_count(plot),
        "unshared_world": unshared_master_world(plot),
    }


class MasterPlotView(TemplateView):
    """The editor of one master plot, outside any campaign.

    Tabs: the plot itself, its lore and, for a master with a source
    campaign, the canon that came from it; both load when their tab opens.
    """

    template_name = "curators_desk/master_plot.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot = get_object_or_404(master_plot_queryset(), pk=self.kwargs["pk"])
        context.update(master_plot_context(plot, self.request.user))
        context.update(master_header_context(plot))
        # base.html draws the page header backdrop of ``object``.
        context["object"] = plot
        context["canon_count"] = canon_count(plot)
        return context


class MasterPlotHeaderView(TemplateView):
    """The editor header again after an edit, with the page title, the
    actions menu and the lore count out of band."""

    template_name = "curators_desk/fragments/master_plot_header.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot = get_object_or_404(master_plot_queryset(), pk=self.kwargs["pk"])
        context.update(master_header_context(plot), oob=True)
        return context


class MasterPlotDetailsView(View):
    """The "Edit details" modal: a master's setting, language, image and backdrop."""

    template_name = "curators_desk/fragments/master_plot_details.html"

    def dispatch(self, request, *args, **kwargs):
        self.master = get_object_or_404(
            Plot.objects.templates().select_related(
                "world_extension", "epoch_extension"
            ),
            pk=kwargs["pk"],
        )
        return super().dispatch(request, *args, **kwargs)

    def render_form(self, form):
        return render(
            self.request, self.template_name, {"plot": self.master, "form": form}
        )

    def get(self, request, *args, **kwargs):
        return self.render_form(MasterPlotSettingsForm(instance=self.master))

    def post(self, request, *args, **kwargs):
        form = MasterPlotSettingsForm(request.POST, request.FILES, instance=self.master)
        if not form.is_valid():
            return self.render_form(form)
        form.save()
        return HttpResponseRedirect(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk})
        )


class CreateMasterPlotView(FormView):
    """A new, empty and private master plot without a campaign (modal form).

    Success sends the browser to the master's editor: by ``HX-Redirect`` for
    the htmx form in the modal, by a plain redirect otherwise.
    """

    template_name = "curators_desk/fragments/create_master_plot.html"
    form_class = MasterPlotCreateForm

    def form_valid(self, form):
        plot = form.save(commit=False)
        plot.campaign = None
        plot.cloned_from = None
        plot.is_homebrew = True
        plot.created_by = self.request.user
        plot.player_abstract = ""
        plot.gm_description = ""
        plot.save()
        form.save_m2m()
        url = plot.get_editor_url()
        if self.request.htmx:
            return HttpResponseClientRedirect(url)
        return HttpResponseRedirect(url)


def master_panels_response(request, master, *, lore=(), canon=None, events=()):
    """Both tabs of a master's editor after an action on a card, out of band.

    The plot lore tab (with ``lore`` notes above its sections) and its count
    always; the "Canon from this plot" tab and its count when ``canon`` (its
    notes) is given. ``events`` are dispatched once the panels are swapped
    (the Plot tab reloads on them). Without htmx the editor is loaded again.
    """
    if not request.htmx:
        return HttpResponseRedirect(
            reverse("curators_desk:master_plot", kwargs={"pk": master.pk})
        )
    sections = lore_sections(master)
    context = {
        "plot": master,
        "lore_sections": sections,
        "lore_count": sum(len(section["objects"]) for section in sections),
        "lore_notes": lore,
    }
    if canon is not None:
        groups = master_canon_groups(master)
        context.update(
            with_canon=True,
            canon_groups=groups,
            canon_count=sum(len(group["objects"]) for group in groups),
            canon_notes=canon,
        )
    response = render(
        request, "curators_desk/fragments/master_plot_panels.html", context
    )
    reswap(response, "none")
    for event in events:
        trigger_client_event(response, event, after="settle")
    return response


def plot_tab_event(object_type):
    """The Plot tab's refresh event after lore of ``object_type`` changed.

    Items are in no part of the plot: only the register changes."""
    return "refresh-plot-register" if object_type == "item" else "refresh-campaign-plot"


class MasterPlotLoreView(TemplateView):
    """The plot lore section of a master's editor, by type."""

    template_name = "curators_desk/fragments/master_plot_lore.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot = get_object_or_404(Plot.objects.templates(), pk=self.kwargs["pk"])
        context["plot"] = plot
        context["lore_sections"] = lore_sections(plot)
        return context


class MasterPlotLoreMixin:
    """A master and one lore type from the URL; ``lore_pk`` picks one object."""

    def dispatch(self, request, *args, **kwargs):
        self.master = get_object_or_404(Plot.objects.templates(), pk=kwargs["pk"])
        self.object_type = kwargs["object_type"]
        self.model, self.title, self.create_label, self.icon = lore_type(
            self.object_type
        )
        self.object = None
        if "lore_pk" in kwargs:
            self.object = get_object_or_404(
                self.model.objects.lore(self.master), pk=kwargs["lore_pk"]
            )
        return super().dispatch(request, *args, **kwargs)

    def context(self, **extra):
        return {
            "plot": self.master,
            "object_type": self.object_type,
            "lore_object": self.object,
            "create_label": self.create_label,
            "icon": self.icon,
            **extra,
        }


class MasterPlotLoreFormView(MasterPlotLoreMixin, View):
    """Create (no ``lore_pk``) or edit one lore object of a master (modal form).

    A new foe made from an element's foe picker (``?element=<pk>``) is linked
    to that element of the master.
    """

    template_name = "curators_desk/fragments/master_plot_lore_form.html"

    def dispatch(self, request, *args, **kwargs):
        if "lore_pk" not in kwargs and kwargs["object_type"] not in CREATE_TYPES:
            raise Http404("Lore of this type is not created here")
        return super().dispatch(request, *args, **kwargs)

    def element(self):
        element_pk = self.request.GET.get("element", "")
        if self.model is not Foe or not element_pk.isdigit():
            return None
        return get_object_or_404(self.master.plotelement_set, pk=element_pk)

    def render_form(self, form, formsets, status=200):
        return render(
            self.request,
            self.template_name,
            self.context(
                form=form,
                field_rows=field_rows(form),
                formsets=formsets,
                element=self.element(),
            ),
            status=status,
        )

    def get(self, request, *args, **kwargs):
        return self.render_form(
            lore_form(self.model, instance=self.object),
            lore_formsets(self.model, instance=self.object),
        )

    def post(self, request, *args, **kwargs):
        element = self.element()
        form = lore_form(self.model, request.POST, request.FILES, instance=self.object)
        formsets = lore_formsets(
            self.model, request.POST, instance=self.object or self.model()
        )
        form_valid = form.is_valid()
        if not lore_formsets_valid(formsets) or not form_valid:
            return self.render_form(form, formsets)
        with transaction.atomic():
            obj = save_lore(form, formsets, self.master, request.user)
            if element is not None:
                # Hidden from players, as every new link; adopted copies keep it.
                element.foes.add(obj, through_defaults={"is_visible": False})
        return master_panels_response(
            request,
            self.master,
            lore=[Note("success", _("“%(name)s” is saved.") % {"name": obj})],
            events=["modal-hide", plot_tab_event(self.object_type)],
        )


class DeleteMasterPlotLoreView(MasterPlotLoreMixin, View):
    """Ask before deleting a lore object (GET, modal), delete it (POST)."""

    def get(self, request, *args, **kwargs):
        return render(
            request,
            "curators_desk/fragments/delete_master_plot_lore.html",
            self.context(hint=DELETE_HINT),
        )

    def post(self, request, *args, **kwargs):
        name = str(self.object)
        self.object.delete()
        return master_panels_response(
            request,
            self.master,
            lore=[Note("success", _("“%(name)s” is deleted.") % {"name": name})],
            events=["modal-hide", plot_tab_event(self.object_type)],
        )


class MakeMasterPlotLoreCanonView(MasterPlotLoreMixin, View):
    """Make one lore object of a master canon content of its world (POST only).

    One click on its card; the lore tab tells what it did (``lore_canon_notes``).
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        try:
            report = make_lore_canon(self.master, self.object, request.user)
        except ValidationError as error:
            return master_panels_response(
                request,
                self.master,
                lore=[Note("warning", " ".join(error.messages))],
            )
        return master_panels_response(
            request,
            self.master,
            lore=lore_canon_notes(
                self.object, self.master, report, adopting_plots(self.master)
            ),
            events=["refresh-campaign-plot"],
        )


class MasterPlotCanonView(TemplateView):
    """The "Canon from this plot" tab of a master's editor, loaded when it opens."""

    template_name = "curators_desk/fragments/master_plot_canon.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["plot"] = plot = get_object_or_404(
            Plot.objects.templates().select_related("homebrew_campaign"),
            pk=self.kwargs["pk"],
        )
        context["canon_groups"] = master_canon_groups(plot)
        return context


class MasterPlotCanonToLoreView(View):
    """Turn canon of the master into plot lore (POST only, one click on a card).

    The objects come as ``object=<app.model:pk>``; only canon of
    ``canon_from_plot`` counts, anything else is ignored. The canon tab tells
    what it did (``canon_to_lore_notes``).
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        master = get_object_or_404(
            Plot.objects.templates().select_related("homebrew_campaign"),
            pk=kwargs["pk"],
        )
        objects = objects_by_key(master, request.POST.getlist("object"))
        if not objects:
            return HttpResponseBadRequest("No canon of this master chosen")
        plan = turn_canon_into_lore(master, objects)
        return master_panels_response(
            request,
            master,
            canon=canon_to_lore_notes(plan),
            # The Plot tab includes the register.
            events=["refresh-campaign-plot"],
        )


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

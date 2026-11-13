"""Plot lore in the master editor: the master's own foes, items, ... by type.

Lore is homebrew of a master plot (``apps.homebrew.models.make_lore``). Staff
create foes and items here and edit or delete any lore with a German/English
form built from the homebrew create forms (``get_homebrew_review_form_class``).
"""

from django import forms
from django.core.exceptions import FieldDoesNotExist
from django.db import transaction
from django.http import Http404
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _

from apps.campaigns.homebrew import HOMEBREW_TYPES
from apps.characters.character_objects import get_character_object_class
from apps.curators_desk.forms import get_homebrew_review_form_class
from apps.homebrew.canon import english_translations, promote
from apps.homebrew.models import make_lore
from apps.plots.canon import canon_extensions, homebrew_groups
from apps.plots.lore import canon_from_plot, object_key
from apps.rules.models import Foe, FoeAction

#: The types staff create as lore here, with their button labels; other lore
#: (e.g. from mastering) is listed, edited and deleted.
CREATE_TYPES = {"foe": _("New plot foe"), "item": _("New plot item")}


def localize_translated_labels(form):
    """Label the form's translated fields (``name_de``, ...) in the active language.

    transmeta's verbose names (``Name (German)``) are not lazy, so a form class
    keeps the labels of the language it was built in. Explicit ``Meta.labels``
    stay as they are.
    """
    model = form._meta.model
    explicit = form._meta.labels or {}
    for name, field in form.fields.items():
        if name in explicit:
            continue
        try:
            model_field = model._meta.get_field(name)
        except FieldDoesNotExist:
            continue
        if hasattr(model_field, "original_fieldname"):
            field.label = capfirst(str(model_field.verbose_name))


class LoreFoeActionBaseFormSet(forms.BaseInlineFormSet):
    def add_fields(self, form, index):
        super().add_fields(form, index)
        localize_translated_labels(form)


#: A foe's actions with both languages; deletable once the foe exists.
LoreFoeActionFormSet = forms.inlineformset_factory(
    parent_model=Foe,
    model=FoeAction,
    formset=LoreFoeActionBaseFormSet,
    fields=["name_de", "name_en", "skill", "effect_de", "effect_en"],
    extra=2,
    can_delete=True,
    widgets={
        "effect_de": forms.Textarea(attrs={"rows": 2}),
        "effect_en": forms.Textarea(attrs={"rows": 2}),
    },
)

_FORM_CACHE = {}


def lore_types():
    """``{object_type: (model, title, create_label, icon)}`` in homebrew tab order."""
    return {
        object_type: (
            get_character_object_class(object_type).child_model,
            title,
            create_label,
            icon,
        )
        for _related_name, object_type, title, create_label, icon in HOMEBREW_TYPES
    }


def lore_type(object_type):
    """The model, title, create label and icon of ``object_type``, or 404."""
    try:
        return lore_types()[object_type]
    except KeyError:
        raise Http404("Unknown lore type") from None


def lore_form_class(model):
    """The homebrew create form's fields in German and English, without extensions.

    A lore object's extensions are the master's (``save_lore``).
    """
    if model not in _FORM_CACHE:
        review = get_homebrew_review_form_class(model)
        if review is None:
            raise Http404("No form for this lore type")
        fields = [name for name in review._meta.fields if name != "extensions"]
        _FORM_CACHE[model] = forms.modelform_factory(model, form=review, fields=fields)
    return _FORM_CACHE[model]


def lore_form(model, *args, **kwargs):
    """A ``lore_form_class`` form with compact text areas and labels in the active language."""
    form = lore_form_class(model)(*args, **kwargs)
    localize_translated_labels(form)
    for field in form.fields.values():
        if isinstance(field.widget, forms.Textarea):
            field.widget.attrs["rows"] = 3
    return form


def field_rows(form):
    """The form's bound fields as rows: a German field with its English one
    beside it, up to three numbers side by side, other fields alone."""
    english = {name for name in form.fields if name.endswith("_en")}
    rows = []
    numbers = []
    for name, field in form.fields.items():
        if name in english:
            continue
        if isinstance(field, (forms.IntegerField, forms.DecimalField)):
            if len(numbers) == 3:
                numbers = []
            if not numbers:
                rows.append(numbers)
            numbers.append(form[name])
            continue
        numbers = []
        twin = f"{name[:-3]}_en" if name.endswith("_de") else None
        rows.append([form[name], form[twin]] if twin in english else [form[name]])
    return rows


def lore_formset(model, *args, **kwargs):
    """The child rows edited with the object (a foe's actions), or None."""
    if model is Foe:
        return LoreFoeActionFormSet(*args, prefix="actions", **kwargs)
    return None


def master_extensions(master):
    """The extensions new lore carries: the master's world, epoch and extensions."""
    return [
        master.world_extension,
        master.epoch_extension,
        *master.extensions.all(),
    ]


def save_lore(form, formset, master, user):
    """Save a lore form (and its formset) as lore of ``master``."""
    obj = form.save(commit=False)
    created = obj.pk is None
    if created and hasattr(obj, "created_by"):
        obj.created_by = user
    make_lore(obj, master, save=False)
    obj.save()
    form.save_m2m()
    if created and hasattr(obj, "extensions"):
        obj.extensions.set(master_extensions(master))
    if created and isinstance(obj, Foe):
        # A lore foe is on the master from the start, unassigned until a part links it.
        master.foes.add(obj)
    if formset is not None:
        formset.instance = obj
        formset.save()
    return obj


#: What a type's lore card (``object_widget``) reads beyond its creator, so a
#: section loads it in a few queries however many objects it lists.
LORE_CARD_RELATED = {
    Foe: (("type",), ("resistances", "weaknesses", "foeaction_set")),
}


def _with_card_relations(model, queryset):
    select, prefetch = LORE_CARD_RELATED.get(model, ((), ()))
    try:
        model._meta.get_field("created_by")
        select = (*select, "created_by__profile")
    except FieldDoesNotExist:
        pass
    return queryset.select_related(*select).prefetch_related(*prefetch)


def _lore_querysets(master):
    """``{object_type: (model, queryset)}`` of the lore types the editor lists."""
    lore = master.lore()
    return {
        object_type: (model, lore.get(model, model.objects.none()))
        for object_type, (model, *_rest) in lore_types().items()
    }


def lore_sections(master):
    """Every lore type with the master's objects of that type.

    Types staff can create here are always listed; the others only when the
    master has lore of them.
    """
    querysets = _lore_querysets(master)
    sections = []
    for object_type, (model, title, create_label, icon) in lore_types().items():
        objects = list(_with_card_relations(model, querysets[object_type][1]))
        create_button = CREATE_TYPES.get(object_type)
        if objects or create_button:
            sections.append(
                {
                    "key": object_type,
                    "title": title,
                    "create_label": create_label,
                    "icon": icon,
                    "objects": objects,
                    "create_button": create_button,
                }
            )
    return sections


def lore_count(master):
    """How many lore objects ``lore_sections`` lists, in one query."""
    counted = [
        queryset.order_by().values_list("pk")
        for _model, queryset in _lore_querysets(master).values()
    ]
    return counted[0].union(*counted[1:], all=True).count() if counted else 0


def make_lore_canon(master, obj, user):
    """Make the lore object ``obj`` of ``master`` canon content of its world.

    As mastering does (``Plot.make_master``): AI fills its empty English texts
    first, outside the transaction, then ``promote`` makes it canon in place,
    so the master keeps linking it and adopters keep their own copies. Its
    extensions become the master's world alone (``canon_extensions``), not the
    epoch and extensions it carried as lore. Returns the ``CanonReport``.
    """
    translations = english_translations([obj], user)
    extensions = canon_extensions(master)
    with transaction.atomic():
        report = promote(
            [obj], extensions=extensions, user=user, translations=translations
        )
        if hasattr(obj, "extensions"):
            obj.extensions.set(extensions)
    return report


def master_canon_groups(master):
    """The "Canon from this plot" panel: ``canon_from_plot`` as sections by type.

    Each object carries the ``canon_key`` the panel's checkboxes send.
    """
    found = canon_from_plot(master)
    for objects in found.values():
        for obj in objects:
            obj.canon_key = object_key(obj)
    return homebrew_groups(found)


DELETE_HINT = _(
    "Deleting it removes it from the parts, NPCs and table tokens of this master "
    "that use it. Campaigns that adopted the master keep their own copies."
)

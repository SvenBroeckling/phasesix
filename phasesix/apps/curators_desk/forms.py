from django import forms
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from apps.armory.models import RiotGear, Weapon
from apps.homebrew.forms import (
    CreateBaseSpellForm,
    CreateBodyModificationForm,
    CreateFoeForm,
    CreateItemForm,
    CreateLanguageForm,
    CreateQuirkForm,
    CreateRecipeForm,
    CreateRiotGearForm,
    CreateTemplateForm,
    CreateWeaponForm,
)

COVER_CHOICES = (
    (7, _("no cover")),
    (4, "4+"),
    (5, "5+"),
    (6, "6+"),
)


class CombatSimDummyForm(forms.Form):
    weapon = forms.ModelChoiceField(Weapon.objects.all(), label=_("Weapon"))
    riot_gear = forms.ModelChoiceField(
        RiotGear.objects.all(), label=_("Armor"), required=False
    )
    attack_value = forms.IntegerField(label=_("Attack value"))
    cover = forms.ChoiceField(label=_("Cover"), choices=COVER_CHOICES)
    health = forms.IntegerField(label=pgettext_lazy("life points", "Health"))


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            result = [single_file_clean(d, initial) for d in data]
        else:
            result = [single_file_clean(data, initial)]
        return result


HOME_BREW_CREATE_FORMS = (
    CreateItemForm,
    CreateRiotGearForm,
    CreateWeaponForm,
    CreateBaseSpellForm,
    CreateBodyModificationForm,
    CreateTemplateForm,
    CreateQuirkForm,
    CreateLanguageForm,
    CreateFoeForm,
    CreateRecipeForm,
)

HOME_BREW_CREATE_FORM_BY_MODEL = {
    form_class._meta.model: form_class for form_class in HOME_BREW_CREATE_FORMS
}
HOME_BREW_REVIEW_FORM_CACHE = {}


def _build_homebrew_review_fields(form_class):
    model = form_class._meta.model
    fields = list(form_class._meta.fields)
    expanded_fields = []
    for field in fields:
        expanded_fields.append(field)
        if not field.endswith("_de"):
            continue
        english_field = f"{field[:-3]}_en"
        if english_field in expanded_fields:
            continue
        try:
            model._meta.get_field(english_field)
        except FieldDoesNotExist:
            continue
        expanded_fields.append(english_field)
    if "extensions" not in expanded_fields:
        try:
            model._meta.get_field("extensions")
        except FieldDoesNotExist:
            pass
        else:
            expanded_fields.append("extensions")
    return expanded_fields


def get_homebrew_review_form_class(model):
    if model in HOME_BREW_REVIEW_FORM_CACHE:
        return HOME_BREW_REVIEW_FORM_CACHE[model]
    create_form_class = HOME_BREW_CREATE_FORM_BY_MODEL.get(model)
    if not create_form_class:
        return None
    fields = _build_homebrew_review_fields(create_form_class)
    # The create form's own cleaning that holds for every form of the model
    # (a foe's group size); the rest of it is for creating only.
    meta_kwargs = {
        "fields": fields,
        "form": getattr(create_form_class, "review_base_form", forms.ModelForm),
    }
    help_texts = getattr(create_form_class._meta, "help_texts", None)
    if help_texts:
        meta_kwargs["help_texts"] = help_texts
    labels = getattr(create_form_class._meta, "labels", None)
    if labels:
        meta_kwargs["labels"] = labels
    widgets = getattr(create_form_class._meta, "widgets", None)
    if widgets:
        meta_kwargs["widgets"] = widgets
    form_class = forms.modelform_factory(model, **meta_kwargs)
    HOME_BREW_REVIEW_FORM_CACHE[model] = form_class
    return form_class


class PlayOrderForm(forms.Form):
    """The suggested play order of a world's masters: ``plot`` holds the ids
    of the masters with a place, in their order; the others have none."""

    plot = forms.TypedMultipleChoiceField(
        coerce=int, required=False, widget=forms.MultipleHiddenInput
    )

    def __init__(self, *args, masters, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plot"].choices = [(master.pk, master.name) for master in masters]

    def clean_plot(self):
        pks = self.cleaned_data["plot"]
        if len(set(pks)) != len(pks):
            raise ValidationError(_("A plot can have only one place in the order."))
        return pks

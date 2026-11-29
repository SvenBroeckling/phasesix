from django import forms
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.armory.models import CurrencyMap
from apps.characters.models import Character, CharacterFoe, Contact, Pronoun
from apps.homebrew.models import homebrew_for_character
from apps.pantheon.models import Entity
from apps.portal.widgets import BootstrapTextarea
from apps.rules.models import Extension, Lineage
from apps.worlds.models import World


class AddCharacterToStartPageForm(forms.Form):
    """The world whose start page shows the character: every active world,
    and the default and core worlds even while inactive. Preselected is the
    world of the character's world extension, else the brand's world."""

    world = forms.ModelChoiceField(
        queryset=World.objects.none(),
        empty_label=None,
        label=_("World"),
    )

    def __init__(self, *args, character=None, brand_world=None, **kwargs):
        super().__init__(*args, **kwargs)
        worlds = World.objects.filter(
            Q(is_active=True) | Q(is_core=True) | Q(is_default=True)
        ).order_by("-is_core", "-is_default", "ordering", "pk")
        self.fields["world"].queryset = worlds
        initial = None
        world_extension = character.world if character is not None else None
        if world_extension is not None:
            initial = worlds.filter(extension=world_extension).first()
        if initial is None and brand_world is not None:
            initial = worlds.filter(pk=brand_world.pk).first()
        if initial is not None:
            self.fields["world"].initial = initial


class CharacterFoeForm(forms.ModelForm):
    """A companion's name, maximum health, familiar flag and image.

    Saves only those fields: the row was loaded without a lock, and a full
    save would write back its health and spent protection as loaded, losing
    a click on them at the same moment.
    """

    class Meta:
        model = CharacterFoe
        fields = ("name", "max_health", "is_familiar", "image")

    def save(self, commit=True):
        if not commit or self.instance._state.adding:
            return super().save(commit=commit)
        companion = super().save(commit=False)
        companion.save(update_fields=self._meta.fields)
        self._save_m2m()
        return companion


class ContactForm(forms.ModelForm):
    class Meta:
        model = Contact
        fields = ("name", "occupation", "description")
        widgets = {"description": BootstrapTextarea({"rows": 5})}

    def __init__(self, *args, **kwargs):
        character = kwargs.pop("character")
        user = kwargs.pop("user")
        self.character = character
        super().__init__(*args, **kwargs)
        # Canon occupations and the homebrew ``user`` may give the character:
        # a player is offered no hidden homebrew of the campaign.
        self.fields["occupation"].queryset = homebrew_for_character(
            self.fields["occupation"].queryset.for_extensions(character.extensions),
            character,
            user,
        )

    def save(self, *args, **kwargs):
        obj = super().save(commit=False)
        obj.character = self.character
        obj.save()
        return obj


class CharacterImageForm(forms.ModelForm):
    class Meta:
        model = Character
        fields = (
            "name",
            "pronoun",
            "date_of_birth",
            "size",
            "weight",
            "image",
            "backdrop_image",
        )


class CreateCharacterExtensionsForm(forms.Form):
    extensions = forms.ModelMultipleChoiceField(
        queryset=Extension.objects.filter(
            type__in=["x", "w"], is_mandatory=False, is_active=True
        ),
        label=_("Extensions"),
        required=False,
        widget=forms.SelectMultiple(attrs={"style": "display: none"}),
    )


class CreateCharacterDataForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=80)
    pronoun = forms.ModelChoiceField(
        empty_label=None, label=_("Pronouns"), queryset=Pronoun.objects.all()
    )
    lineage = forms.ModelChoiceField(
        queryset=Lineage.objects.all(), empty_label=None, label=_("Lineage")
    )
    currency_map = forms.ModelChoiceField(
        queryset=CurrencyMap.objects.all(),
        required=True,
        empty_label=None,
        label=_("Currency Map"),
    )
    seed_money = forms.IntegerField(
        label=_("Seed Money"), min_value=0, max_value=100000, initial=2000
    )
    epoch = forms.ModelChoiceField(
        queryset=Extension.objects.selectable(Extension.TYPE_EPOCH),
        label=_("Epoch"),
        widget=forms.HiddenInput(),
    )
    world = forms.ModelChoiceField(
        queryset=Extension.objects.selectable(Extension.TYPE_WORLD),
        label=_("Epoch"),
        widget=forms.HiddenInput(),
    )
    extensions = forms.ModelMultipleChoiceField(
        queryset=Extension.objects.selectable(Extension.TYPE_EXTENSION),
        label=_("Extensions"),
        required=False,
        widget=forms.SelectMultiple(attrs={"style": "display: none"}),
    )
    size = forms.IntegerField(label=_("Size"), required=False)
    weight = forms.IntegerField(label=_("Weight"), required=False)
    date_of_birth = forms.CharField(label=_("Date of birth"), required=False)
    entity = forms.ModelChoiceField(
        queryset=Entity.objects.all(),
        required=False,
        empty_label=_("None"),
        label=_("Entity"),
    )
    attitude = forms.IntegerField(
        label=_("Attitude"), required=True, initial=50, min_value=0, max_value=100
    )

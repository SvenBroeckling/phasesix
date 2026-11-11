from django import forms
from django.utils.translation import gettext_lazy as _

from apps.portal.widgets import BootstrapTextarea
from apps.worlds.models import WikiPage, World


class CreateWorldForm(forms.Form):
    """The name of a new world; its page then offers the kickoff wizard."""

    name = forms.CharField(label=_("Name"), max_length=80)


class OwnWorldForm(forms.Form):
    """Name, description and image of a user's world; its creator also sets
    the visibility (the view drops the field for members)."""

    name = forms.CharField(label=_("Name"), max_length=80)
    description = forms.CharField(
        label=_("Description"),
        required=False,
        widget=BootstrapTextarea({"rows": 6}),
        help_text=_("Markdown. Shown at the top of the world page."),
    )
    image = forms.ImageField(label=_("Image"), required=False)
    # Often long Markdown with headings and code blocks: a tall, monospaced field.
    image_prompt = forms.CharField(
        label=_("Image prompt"),
        required=False,
        strip=False,
        widget=BootstrapTextarea({"rows": 16, "class": "form-control font-monospace"}),
        help_text=World._meta.get_field("image_prompt").help_text,
    )
    visibility = forms.ChoiceField(
        label=_("Visibility"),
        choices=World.Visibility.choices,
        required=False,
        help_text=World._meta.get_field("visibility").help_text,
    )


class WikiPageForm(forms.ModelForm):
    class Meta:
        model = WikiPage
        fields = [
            "name_de",
            "name_en",
            "text_de",
            "text_en",
        ]


class WikiPageTextForm(forms.ModelForm):
    class Meta:
        model = WikiPage
        fields = [
            "name_de",
            "name_en",
            "text_de",
            "text_en",
        ]
        widgets = {
            "name_de": forms.TextInput(attrs={"class": "form-control"}),
            "name_en": forms.TextInput(attrs={"class": "form-control"}),
            "text_de": forms.Textarea(attrs={"style": "height: 75vh"}),
            "text_en": forms.Textarea(attrs={"style": "height: 75vh"}),
        }

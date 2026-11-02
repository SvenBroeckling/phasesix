from django import forms
from django.utils.translation import gettext_lazy as _

from apps.portal.widgets import BootstrapTextarea
from apps.worlds.models import WikiPage


class OwnWorldForm(forms.Form):
    """Name, description and image of a game master's own world."""

    name = forms.CharField(label=_("Name"), max_length=80)
    description = forms.CharField(
        label=_("Description"),
        required=False,
        widget=BootstrapTextarea({"rows": 6}),
        help_text=_("Markdown. Shown at the top of the world page."),
    )
    image = forms.ImageField(label=_("Image"), required=False)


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

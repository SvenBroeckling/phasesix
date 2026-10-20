from django import forms
from django.utils.translation import gettext_lazy as _

from apps.characters.models import Character
from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.portal.widgets import BootstrapTextarea


class PlotForm(forms.ModelForm):
    class Meta:
        model = Plot
        fields = (
            "name",
            "epoch_extension",
            "world_extension",
            "extensions",
            "gm_description",
            "player_abstract",
            "image",
            "language",
        )
        widgets = {
            "gm_description": BootstrapTextarea({"rows": 20}),
            "player_abstract": BootstrapTextarea({"rows": 20}),
        }


class MasterPlotDetailsForm(PlotForm):
    """A master's details, inline above its spine on the curators desk."""

    class Meta(PlotForm.Meta):
        widgets = {
            "gm_description": BootstrapTextarea({"rows": 6}),
            "player_abstract": BootstrapTextarea({"rows": 4}),
        }


class MasterPlotHeaderForm(MasterPlotDetailsForm):
    """A master's metadata as compact controls in the curators desk header.

    Only renders the controls: each one saves itself through
    ``plots:inline_plot_field``, which validates with ``MasterPlotDetailsForm``.
    """

    class Meta(MasterPlotDetailsForm.Meta):
        fields = ("world_extension", "epoch_extension", "language", "extensions")
        widgets = {
            "world_extension": forms.Select(
                attrs={"class": "form-select form-select-sm"}
            ),
            "epoch_extension": forms.Select(
                attrs={"class": "form-select form-select-sm"}
            ),
            "language": forms.Select(attrs={"class": "form-select form-select-sm"}),
            "extensions": forms.SelectMultiple(
                attrs={"class": "form-select form-select-sm", "size": 3}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A master always has a world and an epoch: no empty choice to pick.
        self.fields["world_extension"].empty_label = None
        self.fields["epoch_extension"].empty_label = None


class PlotElementForm(forms.ModelForm):
    class Meta:
        model = PlotElement
        fields = ("name", "gm_notes", "player_summary")
        widgets = {
            "gm_notes": BootstrapTextarea({"rows": 15}),
            "player_summary": BootstrapTextarea({"rows": 15}),
        }


class HandoutForm(forms.ModelForm):
    class Meta:
        model = Handout
        fields = ("name", "description", "image")
        widgets = {
            "description": BootstrapTextarea({"rows": 5}),
        }


class LocationForm(forms.ModelForm):
    class Meta:
        model = Location
        fields = ("name", "description", "image")
        widgets = {
            "description": BootstrapTextarea({"rows": 5}),
        }


class PlotNpcForm(forms.ModelForm):
    class Meta:
        model = Character
        fields = ("name", "description", "image")
        widgets = {
            "description": BootstrapTextarea({"rows": 5}),
        }


class QuickNpcForm(forms.Form):
    """Name, role and a note: enough for an NPC to link to a plot element."""

    name = forms.CharField(label=_("Name"), max_length=80)
    role = forms.CharField(
        label=_("Role or concept"),
        max_length=60,
        required=False,
        widget=forms.TextInput(attrs={"list": "plot-npc-roles"}),
    )
    note = forms.CharField(
        label=_("Short note"),
        max_length=500,
        required=False,
        widget=BootstrapTextarea({"rows": 3}),
    )


class PlotFromDescriptionForm(forms.Form):
    description = forms.CharField(
        label=_("Plot description"),
        widget=BootstrapTextarea({"rows": 12}),
        required=True,
    )
    language = forms.ChoiceField(
        label=_("Language"),
        choices=(
            ("en", _("English")),
            ("de", _("German")),
        ),
        required=True,
    )


class MasterPlotForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=128)
    reset_visibility = forms.BooleanField(
        label=_("Hide everything from players again"),
        help_text=_("Hides every part and link of the master from players."),
        initial=True,
        required=False,
    )
    with_table = forms.BooleanField(
        label=_("Also master the table"),
        help_text=_(
            "Copies the campaign's table with its maps, notes and the tokens of NPCs "
            "and foes. Tokens of player characters and pets are left out."
        ),
        initial=False,
        required=False,
    )

    def __init__(self, *args, has_table=False, **kwargs):
        super().__init__(*args, **kwargs)
        # Only a campaign with a table has one to master.
        if not has_table:
            del self.fields["with_table"]

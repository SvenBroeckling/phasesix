from django import forms
from django.utils.html import format_html
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _

from apps.campaigns.models import Campaign
from apps.plots.forms import further_epoch_choices
from apps.plots.models import Plot
from apps.rules.models import Extension


def label_currency_map(field):
    """Label a campaign's ``currency_map`` field as the campaign settings name
    it: the model field has no verbose name, and Django's empty choice label
    is not translated."""
    field.label = _("Currency")
    field.help_text = _("The money system characters pay with")
    field.empty_label = _("Choose a currency")


class CreateCampaignExtensionsForm(forms.Form):
    extensions = forms.ModelMultipleChoiceField(
        queryset=Extension.objects.filter(
            type__in=["x", "w"], is_mandatory=False, is_active=True
        ),
        label=_("Extensions"),
        required=False,
        widget=forms.SelectMultiple(attrs={"style": "display: none"}),
    )


class CampaignSettingsIntegrationForm(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = (
            "roll_on_site",
            "discord_integration",
            "discord_webhook_url",
            # "tale_spire_integration",
        )


class CampaignSettingsGameForm(forms.ModelForm):
    """Game options; epoch and extensions follow the creation wizard's choices.

    A world with a fixed epoch or fixed extensions keeps them, as in the wizard.
    """

    #: Fields whose change can be handed on to the player characters.
    CHARACTER_FIELDS = ("epoch_extension", "extensions", "currency_map")

    # Not a campaign field: the further epochs of the campaign's plot
    # (``Plot.epoch_extensions``), set by ``save_further_epochs``.
    further_epochs = forms.ModelMultipleChoiceField(
        queryset=Extension.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label=capfirst(_("further epochs")),
        help_text=_(
            "Epochs the campaign's plot also visits, as in time travel. Their "
            "canon foes are offered in the plot and at the campaign's tables; "
            "characters, items and the world stay in the campaign's epoch."
        ),
    )

    # The further epochs right after the campaign's epoch and extensions.
    field_order = (
        "name",
        "abstract",
        "epoch_extension",
        "extensions",
        "further_epochs",
    )

    class Meta:
        model = Campaign
        fields = (
            "name",
            "abstract",
            "epoch_extension",
            "extensions",
            "currency_map",
            "seed_money",
            "starting_template_points",
            "image",
            "backdrop_image",
            "visibility",
            "custom_characters_allowed",
        )
        widgets = {
            "extensions": forms.CheckboxSelectMultiple,
            "visibility": forms.RadioSelect,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        world = self.instance.world_extension
        self.fields["epoch_extension"].queryset = Extension.objects.selectable(
            Extension.TYPE_EPOCH
        )
        self.fields["extensions"].queryset = Extension.objects.selectable(
            Extension.TYPE_EXTENSION
        )
        self.fields["extensions"].help_text = _(
            "Additional rule sets enabled for this campaign."
        )
        label_currency_map(self.fields["currency_map"])
        if world.fixed_epoch_id:
            del self.fields["epoch_extension"]
        if world.fixed_extensions.exists():
            del self.fields["extensions"]
        # Only asked while the campaign has predefined characters.
        if not self.instance.has_pregens:
            del self.fields["custom_characters_allowed"]
        self.plot = Plot.objects.filter(campaign=self.instance).first()
        if self.plot is None:
            del self.fields["further_epochs"]
        else:
            # Retired epochs the plot has stay offered, so they survive a save.
            further = self.fields["further_epochs"]
            further.queryset = further_epoch_choices(
                self.plot, self.instance.epoch_extension_id
            )
            further.initial = list(
                self.plot.epoch_extensions.filter(type=Extension.TYPE_EPOCH)
            )

    def clean(self):
        cleaned_data = super().clean()
        further = cleaned_data.get("further_epochs")
        epoch = cleaned_data.get("epoch_extension", self.instance.epoch_extension)
        if further is not None and epoch is not None:
            # A newly chosen epoch of the campaign is no further one.
            cleaned_data["further_epochs"] = further.exclude(pk=epoch.pk)
        return cleaned_data

    def save_further_epochs(self):
        """Give the campaign's plot the chosen further epochs; after
        ``Campaign.sync_plot_scope``, in the same transaction."""
        if "further_epochs" in self.fields:
            self.plot.epoch_extensions.set(self.cleaned_data["further_epochs"])

    @property
    def changed_character_fields(self):
        """The changed fields that player characters can take over."""
        return [f for f in self.CHARACTER_FIELDS if f in self.changed_data]


class ApplyCampaignSettingsForm(forms.Form):
    RULES = "rules"
    CURRENCY = "currency"

    apply_to_characters = forms.BooleanField(
        label=_("Also apply to all player characters"),
        required=False,
        initial=True,
    )
    # What changed in the game settings step: only that is handed on.
    changed = forms.MultipleChoiceField(
        choices=((RULES, RULES), (CURRENCY, CURRENCY)),
        required=False,
        widget=forms.MultipleHiddenInput,
    )

    @classmethod
    def changed_groups(cls, changed_fields):
        """The groups of ``CampaignSettingsGameForm.changed_character_fields``."""
        groups = []
        if {"epoch_extension", "extensions"} & set(changed_fields):
            groups.append(cls.RULES)
        if "currency_map" in changed_fields:
            groups.append(cls.CURRENCY)
        return groups


class DeleteCampaignForm(forms.Form):
    """Typing the campaign's name confirms deleting it."""

    name = forms.CharField(label=_("Campaign name"), max_length=256)

    def __init__(self, *args, campaign, **kwargs):
        super().__init__(*args, **kwargs)
        self.campaign = campaign
        field = self.fields["name"]
        field.help_text = format_html(
            _("Type “{name}” to confirm."), name=campaign.name
        )
        field.widget.attrs["autocomplete"] = "off"

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if name != self.campaign.name.strip():
            raise forms.ValidationError(
                _("Type the campaign name exactly as shown to delete it.")
            )
        return name


class ChangePlayerForm(forms.Form):
    """Who plays a PC or a free predefined character of the campaign: one of its
    players or its game master, or, for a predefined character, nobody (back
    among the plot's free ones)."""

    NOBODY = "nobody"

    player = forms.ChoiceField(label=_("Player"))

    def __init__(self, *args, campaign, character, **kwargs):
        super().__init__(*args, **kwargs)
        self.users = {str(user.pk): user for user in campaign.players()}
        self.users.setdefault(str(campaign.created_by_id), campaign.created_by)
        choices = [
            (
                pk,
                _("%(name)s (game master)") % {"name": user.username}
                if user.pk == campaign.created_by_id
                else user.username,
            )
            for pk, user in self.users.items()
        ]
        if character.is_pregen and character.campaign_id:
            choices.append(
                (self.NOBODY, _("Nobody (back to the predefined characters)"))
            )
        self.fields["player"].choices = choices
        if character.campaign_id and character.created_by_id:
            self.fields["player"].initial = str(character.created_by_id)

    def selected_user(self):
        """The chosen user, or None for "nobody"."""
        return self.users.get(self.cleaned_data["player"])

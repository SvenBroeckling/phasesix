import json

from django import forms
from django.db.models import Q
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from apps.campaigns.own_worlds import generic_world_extension
from apps.characters.models import Character
from apps.content_warnings import lists
from apps.content_warnings.forms import ContentWarningsField
from apps.homebrew.canon import check_variant_lineages
from apps.plots.models import MAX_SESSIONS, Handout, Location, Plot, PlotElement
from apps.plots.npcs import default_lineage, plot_lineages, variant_choices
from apps.portal.widgets import BootstrapTextarea
from apps.rules.models import Extension, Lineage
from apps.worlds.models import World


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


def master_world_extensions(plot=None):
    """The world extensions a master plot may be set in: those of the master
    worlds and the generic one, plus ``plot``'s current one so existing
    masters stay valid."""
    choices = Q(world__in=World.objects.master())
    generic = generic_world_extension()
    if generic is not None:
        choices |= Q(pk=generic.pk)
    extensions = Extension.objects.selectable(Extension.TYPE_WORLD).filter(choices)
    if plot is not None and plot.world_extension_id:
        extensions |= Extension.objects.filter(pk=plot.world_extension_id)
    return extensions.distinct().order_by("ordering", "pk")


def further_epoch_choices(plot, own_epoch_id):
    """The epochs ``plot`` may visit besides ``own_epoch_id``: the selectable
    ones and those it already has, retired or not (an unsaved or missing plot
    has none)."""
    epochs = Extension.objects.selectable(Extension.TYPE_EPOCH)
    if plot is not None and plot.pk:
        epochs = (
            epochs | plot.epoch_extensions.filter(type=Extension.TYPE_EPOCH)
        ).distinct()
    if own_epoch_id:
        epochs = epochs.exclude(pk=own_epoch_id)
    return epochs.order_by("ordering", "pk")


def limit_further_epochs(form):
    """Offer the selectable epochs (``Extension.objects.selectable``) as the
    plot's further epochs, and the ones it already has even if they are no
    longer selectable, so saving another field keeps them; never the plot's
    own epoch."""
    field = form.fields.get("epoch_extensions")
    if field is None:
        return
    plot = form.instance
    field.queryset = further_epoch_choices(plot, plot.epoch_extension_id)
    field.help_text = _(
        "Epochs the plot also visits, as in time travel. Their canon foes are "
        "offered in the plot and the campaigns that play it; characters, items "
        "and the world stay in the plot's own epoch."
    )


def drop_own_epoch(cleaned_data):
    """Leave the plot's (cleaned) epoch out of its further epochs."""
    epoch = cleaned_data.get("epoch_extension")
    further = cleaned_data.get("epoch_extensions")
    if epoch is not None and further is not None:
        cleaned_data["epoch_extensions"] = further.exclude(pk=epoch.pk)


class MasterPlotDetailsForm(PlotForm):
    """A master's details, inline above its spine on the curators desk."""

    class Meta(PlotForm.Meta):
        widgets = {
            "gm_description": BootstrapTextarea({"rows": 6}),
            "player_abstract": BootstrapTextarea({"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "world_extension" in self.fields:
            self.fields["world_extension"].queryset = master_world_extensions(
                self.instance
            )
        # One field at a time from the inline editor (``XhrPlotFieldView``).
        limit_further_epochs(self)


class MasterPlotCreateForm(forms.ModelForm):
    """A new, empty master plot on the curators desk.

    Its world is a master world or the generic one (``master_world_extensions``).
    A world with a fixed epoch or fixed extensions overrides the chosen ones on
    save, as campaign creation does, so the epoch is only required for worlds
    without one.
    """

    class Meta:
        model = Plot
        fields = (
            "name",
            "world_extension",
            "epoch_extension",
            "extensions",
            "language",
            "complexity",
            "sessions_min",
            "sessions_max",
        )
        widgets = {
            "extensions": forms.CheckboxSelectMultiple,
            "sessions_min": forms.NumberInput({"min": 1, "max": MAX_SESSIONS}),
            "sessions_max": forms.NumberInput({"min": 1, "max": MAX_SESSIONS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["world_extension"].queryset = master_world_extensions(self.instance)
        self.fields["epoch_extension"].queryset = Extension.objects.selectable(
            Extension.TYPE_EPOCH
        )
        self.fields["epoch_extension"].required = False
        self.fields["epoch_extension"].help_text = _(
            "Worlds with a fixed epoch use their own."
        )
        self.fields["extensions"].queryset = Extension.objects.selectable(
            Extension.TYPE_EXTENSION
        )
        self.fields["extensions"].help_text = _(
            "Worlds with fixed extensions use their own."
        )
        if not self.is_bound and get_language() in dict(
            self.fields["language"].choices
        ):
            self.initial.setdefault("language", get_language())
        self.fields["complexity"].choices = [
            ("", _("Not set")),
            *Plot.Complexity.choices,
        ]
        # The scope fieldset explains the session range once for both inputs.
        for name in ("sessions_min", "sessions_max"):
            self.fields[name].help_text = ""

    def clean(self):
        cleaned_data = super().clean()
        world = cleaned_data.get("world_extension")
        if world is not None and world.fixed_epoch_id:
            cleaned_data["epoch_extension"] = world.fixed_epoch
        elif "epoch_extension" not in self.errors and not cleaned_data.get(
            "epoch_extension"
        ):
            self.add_error(
                "epoch_extension", forms.Field.default_error_messages["required"]
            )
        if world is not None and world.fixed_extensions.exists():
            cleaned_data["extensions"] = world.fixed_extensions.all()
        return cleaned_data


class MasterPlotSettingsForm(MasterPlotCreateForm):
    """A master's setting, language, image and backdrop: the "Edit details" modal of
    its editor on the curators desk.

    As on creation, a world's fixed epoch and extensions win. The master's
    current world, epoch and extensions stay choosable even if they are no
    longer offered to new masters. Its further epochs (``epoch_extensions``)
    are selectable epochs other than its own, and the ones it already has stay
    choosable as well; a change of epoch in the same form drops the new epoch
    from them. ``content_warnings`` are the master's
    content warnings in the author's order (``lists.set_plot_warnings``).
    """

    content_warnings = ContentWarningsField(label=_("Content warnings"))

    class Meta(MasterPlotCreateForm.Meta):
        fields = (
            "world_extension",
            "epoch_extension",
            "extensions",
            "epoch_extensions",
            "language",
            "image",
            "backdrop_image",
            "complexity",
            "sessions_min",
            "sessions_max",
            "starting_template_points",
            "custom_characters_allowed",
        )
        widgets = {
            **MasterPlotCreateForm.Meta.widgets,
            "epoch_extensions": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        plot = self.instance
        # Only asked while players have predefined characters to choose from.
        if not (plot.pk and plot.has_pregens):
            del self.fields["custom_characters_allowed"]
        # Left empty, a master gives no additional career points.
        self.fields["starting_template_points"].required = False
        # The world's choices already keep the current one.
        field = self.fields["epoch_extension"]
        if plot.epoch_extension_id:
            field.queryset = (
                field.queryset | Extension.objects.filter(pk=plot.epoch_extension_id)
            ).distinct()
        for name in ("world_extension", "epoch_extension"):
            self.fields[name].empty_label = None
        limit_further_epochs(self)
        if plot.pk:
            field = self.fields["extensions"]
            field.queryset = (field.queryset | plot.extensions.all()).distinct()
            self.initial.setdefault(
                "content_warnings",
                [entry.warning for entry in lists.plot_warnings(plot)],
            )

    def clean_starting_template_points(self):
        return self.cleaned_data.get("starting_template_points") or 0

    def clean(self):
        cleaned_data = super().clean()
        drop_own_epoch(cleaned_data)
        return cleaned_data

    def save(self, commit=True):
        plot = super().save(commit=commit)
        if commit:
            lists.set_plot_warnings(plot, self.cleaned_data["content_warnings"])
        return plot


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
    """Name, role, lineage and a note: enough for an NPC to link to a plot element.

    With a ``plot``, a name one of its characters already has is refused
    until "Create anyway" is ticked, so imports do not double NPCs. The
    lineages are the plot's, NPC-only ones included. A lineage with several
    variants on offer needs one of them: ``variant``, a field only a plot with
    such a lineage has. ``ask_variant=False`` leaves that to the caller.
    """

    name = forms.CharField(label=_("Name"), max_length=80)
    role = forms.CharField(
        label=_("Role or concept"),
        max_length=60,
        required=False,
        widget=forms.TextInput(attrs={"list": "plot-npc-roles"}),
    )
    # Left out, the NPC gets ``default_lineage``.
    lineage = forms.ModelChoiceField(
        label=_("Lineage"),
        queryset=Lineage.objects.none(),
        required=False,
        empty_label=None,
    )
    note = forms.CharField(
        label=_("Short note"),
        max_length=500,
        required=False,
        widget=BootstrapTextarea({"rows": 3}),
    )
    # Shown as a checkbox once the name clashes, see clean().
    create_anyway = forms.BooleanField(
        label=_("Create anyway"), required=False, widget=forms.HiddenInput
    )

    def __init__(self, *args, plot=None, pregen=False, ask_variant=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.plot = plot
        # A predefined character's form has no "Choose" to pick the clash from.
        self.pregen = pregen
        if plot is not None:
            lineages = plot_lineages(plot)
            if pregen:
                # A player takes it over: no NPC-only lineages.
                lineages = lineages.playable()
            self.fields["lineage"].queryset = lineages.order_by(
                f"name_{get_language()}"
            )
            self.fields["lineage"].initial = default_lineage(plot)
        self.variants = (
            variant_choices(plot, pregen) if plot is not None and ask_variant else {}
        )
        if self.variants:
            # plot_forms.js offers only the variants of the chosen lineage.
            pks = {
                lineage.pk: [variant.pk for variant in variants]
                for lineage, variants in self.variants.items()
            }
            self.fields["variant"] = forms.ChoiceField(
                label=_("Variant"),
                help_text=_("Needed for a lineage with several variants."),
                required=False,
                choices=[
                    ("", "---------"),
                    *(
                        (str(lineage), [(v.pk, str(v)) for v in variants])
                        for lineage, variants in self.variants.items()
                    ),
                ],
                widget=forms.Select(
                    attrs={
                        "data-plot-form-variants": json.dumps(pks),
                        "data-plot-form-lineage": self["lineage"].id_for_label,
                    }
                ),
            )
            self.order_fields(["name", "role", "lineage", "variant"])

    def existing_npc(self, name):
        """A character of the plot (its own or linked) with this name, or None."""
        if self.plot is None:
            return None
        return (
            Character.objects.filter(
                Q(plot=self.plot) | Q(plotelement__plot=self.plot),
                name__iexact=name.strip(),
            )
            .distinct()
            .first()
        )

    def clean_chosen_variant(self, cleaned_data):
        """``cleaned_data["variant"]`` as the chosen lineage's ``Template``, or
        None where there is nothing to choose."""
        chosen = cleaned_data.get("variant")
        cleaned_data["variant"] = None
        if not self.variants or self.has_error("lineage") or self.has_error("variant"):
            return
        lineage = cleaned_data.get("lineage") or default_lineage(self.plot)
        offered = {str(v.pk): v for v in self.variants.get(lineage, ())}
        if chosen in offered:
            cleaned_data["variant"] = offered[chosen]
        elif chosen:
            self.add_error(
                "variant",
                _("This is no variant to choose for the lineage %(lineage)s.")
                % {"lineage": lineage},
            )
        elif offered:
            self.add_error(
                "variant",
                _("The lineage %(lineage)s has several variants. Choose one.")
                % {"lineage": lineage},
            )

    def clean(self):
        cleaned_data = super().clean()
        self.clean_chosen_variant(cleaned_data)
        name = cleaned_data.get("name")
        if not name or cleaned_data.get("create_anyway"):
            return cleaned_data
        existing = self.existing_npc(name)
        if existing is not None:
            self.fields["create_anyway"].widget = forms.CheckboxInput()
            if self.pregen:
                message = _(
                    "“%(name)s” is already in this plot. Tick “Create anyway” "
                    "to add another one."
                )
            elif existing.is_unclaimed_pregen:
                message = _(
                    "“%(name)s” is already one of this plot's predefined "
                    "characters. Tick “Create anyway” to add an NPC of that name."
                )
            elif self.plot.unassigned_npcs().filter(id=existing.id).exists():
                message = _(
                    "“%(name)s” is already in this plot, under “Not in any scene”. "
                    "Pick it under “Choose”, or tick “Create anyway”."
                )
            else:
                message = _(
                    "“%(name)s” is already in this plot. "
                    "Pick it under “Choose”, or tick “Create anyway”."
                )
            self.add_error("name", message % {"name": existing.name})
        return cleaned_data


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

    LORE = "lore"
    CANON = "canon"

    def __init__(self, *args, has_table=False, homebrew=(), **kwargs):
        super().__init__(*args, **kwargs)
        # Only a campaign with a table has one to master.
        if not has_table:
            del self.fields["with_table"]
        # One choice per homebrew object the master may take: plot lore
        # (the master gets its own copy) or world canon.
        self.homebrew = list(homebrew)
        for obj in self.homebrew:
            self.fields[self.choice_name(obj)] = forms.ChoiceField(
                label=str(obj),
                choices=[
                    (self.LORE, _("Plot lore")),
                    (self.CANON, _("World canon")),
                ],
                initial=self.LORE,
                # Without an answer it becomes plot lore.
                required=False,
                widget=forms.RadioSelect(attrs={"class": "btn-check"}),
            )

    @staticmethod
    def choice_name(obj):
        return f"homebrew-{obj._meta.app_label}-{obj._meta.model_name}-{obj.pk}"

    def choice(self, obj):
        """The bound lore/canon choice of ``obj``."""
        return self[self.choice_name(obj)]

    def canon_objects(self):
        """The homebrew objects chosen to become world canon."""
        return [
            obj
            for obj in self.homebrew
            if self.cleaned_data.get(self.choice_name(obj)) == self.CANON
        ]

    def clean(self):
        cleaned_data = super().clean()
        check_variant_lineages(self.canon_objects())
        return cleaned_data

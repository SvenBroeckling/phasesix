import os
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import models, transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from transmeta import TransMeta

from apps.homebrew.models import HomebrewModel
from phasesix.models import ImageFocalPointMixin, ModelWithImage, PhaseSixModel


def _copy_field_file(field_file):
    """Return a saved copy of the given FieldFile (or None if empty)."""
    if not field_file:
        return None

    field_file.open("rb")
    try:
        file_data = field_file.read()
    finally:
        field_file.close()

    base_dir, filename = os.path.split(field_file.name)
    name, ext = os.path.splitext(filename)
    new_filename = f"{name}_{uuid.uuid4().hex}{ext}"
    new_path = os.path.join(base_dir, new_filename)

    return default_storage.save(new_path, ContentFile(file_data))


# A campaign's NPCs and foes that have no scene yet wait in a GM-only root
# element of this name; a plot made only to hold them carries the marker as its
# GM description. plots/0027 keeps its own copies of both.
HOLDING_ELEMENT_NAME = "NPCs and foes"
STUB_PLOT_MARKER = "Created automatically from the campaign's NPCs and foes."


class PlotQuerySet(models.QuerySet):
    def templates(self):
        """Plots other campaigns can adopt: not in a campaign, not a campaign copy."""
        return self.filter(campaign__isnull=True, cloned_from__isnull=True)

    def available_to(self, user):
        """Templates the user may see: published ones, own masters, all for staff."""
        templates = self.templates()
        if user.is_staff:
            return templates
        if not user.is_authenticated:
            return templates.filter(is_homebrew=False)
        return templates.filter(Q(is_homebrew=False) | Q(created_by=user))

    def for_campaign(self, campaign):
        return self.filter(
            world_extension=campaign.world_extension,
            epoch_extension=campaign.epoch_extension,
        )

    def create_stub(self, campaign):
        """A plot for a campaign that has none, owned by its game master."""
        plot = self.create(
            name=campaign.name,
            language="de",
            player_abstract="",
            gm_description=STUB_PLOT_MARKER,
            epoch_extension=campaign.epoch_extension,
            world_extension=campaign.world_extension,
            created_by=campaign.created_by,
            campaign=campaign,
        )
        plot.extensions.set(campaign.extensions.all())
        return plot


class Plot(HomebrewModel, ModelWithImage, PhaseSixModel, metaclass=TransMeta):
    objects = PlotQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=128)
    language = models.CharField(
        _("language"), max_length=4, default="en", choices=settings.LANGUAGES
    )

    player_abstract = models.TextField(_("abstract for players"))
    gm_description = models.TextField(_("gm description"))
    image = models.ImageField(
        _("image"), upload_to="plot_images", blank=True, null=True, max_length=256
    )
    epoch_extension = models.ForeignKey(
        "rules.Extension",
        limit_choices_to={"type": "e", "is_mandatory": False},
        on_delete=models.CASCADE,
        related_name="plot_epoch_set",
        verbose_name=_("Epoch"),
    )
    world_extension = models.ForeignKey(
        "rules.Extension",
        limit_choices_to={"type": "w", "is_mandatory": False},
        on_delete=models.CASCADE,
        related_name="plot_world_set",
        verbose_name=_("World"),
    )
    extensions = models.ManyToManyField(
        "rules.Extension",
        limit_choices_to={"is_mandatory": False, "type": "x"},
        blank=True,
    )
    cloned_from = models.ForeignKey(
        "self",
        verbose_name=_("cloned from"),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    created_by = models.ForeignKey(
        "auth.User", verbose_name=_("created by"), on_delete=models.CASCADE
    )
    campaign = models.OneToOneField(
        "campaigns.Campaign",
        verbose_name=_("campaign"),
        on_delete=models.CASCADE,
        blank=True,
        null=True,
    )
    export_version = models.PositiveBigIntegerField(default=1)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = _("plot")
        verbose_name_plural = _("plots")

    def may_edit(self, user):
        """A campaign plot belongs to the campaign's game master, a template to staff."""
        if self.campaign_id:
            return self.campaign.may_edit(user)
        return user.is_staff

    def content_for(self, campaign, user):
        """The PCs, NPCs, foes, locations and handouts ``user`` may see."""
        from apps.plots.visibility import PlotContent

        return PlotContent(self, campaign, user)

    def get_or_create_holding_element(self):
        """The GM-only root element for NPCs and foes without a scene."""
        element = self.plotelement_set.filter(
            parent=None, name=HOLDING_ELEMENT_NAME
        ).first()
        if element is None:
            last = self.plotelement_set.filter(parent=None).aggregate(
                models.Max("ordering")
            )["ordering__max"]
            element = self.plotelement_set.create(
                name=HOLDING_ELEMENT_NAME, ordering=0 if last is None else last + 1
            )
        return element

    @property
    def root_elements(self):
        return (
            self.plotelement_set.filter(parent__isnull=True)
            .prefetch_related("children")
            .order_by("ordering")
            .all()
        )

    def clone(
        self,
        campaign=None,
        npc_map=None,
        owner=None,
        reset_visibility=False,
        master=False,
        name=None,
    ):
        """Copy the plot with its elements, handouts, locations and NPCs.

        ``owner`` owns the copy and its NPCs (default: this plot's author).
        ``reset_visibility`` hides every element from players again.
        ``master`` makes a private template (see ``make_master``).
        """
        npc_map = {} if npc_map is None else npc_map
        owner = owner or self.created_by
        with transaction.atomic():
            clone = Plot.objects.create(
                name=name or self.name,
                language=self.language,
                player_abstract=self.player_abstract,
                gm_description=self.gm_description,
                image=_copy_field_file(self.image),
                image_focal_x=self.image_focal_x,
                image_focal_y=self.image_focal_y,
                epoch_extension=self.epoch_extension,
                world_extension=self.world_extension,
                cloned_from=None if master else self,
                created_by=owner,
                campaign=campaign,
                is_homebrew=master,
                homebrew_campaign=self.campaign if master else None,
            )
            extensions = self.extensions.all()
            if master and self.campaign:
                extensions = extensions | self.campaign.extensions.all()
            clone.extensions.set(extensions.distinct())

            elements = list(
                self.plotelement_set.all()
                .select_related("parent")
                .prefetch_related("handouts", "locations", "npc", "foes")
            )
            element_map = {}
            for element in elements:
                visibility = {
                    field: "G" if reset_visibility else getattr(element, field)
                    for field in PlotElement.VISIBILITY_FIELDS
                }
                element_map[element.id] = PlotElement.objects.create(
                    plot=clone,
                    parent=None,
                    name=element.name,
                    gm_notes=element.gm_notes,
                    player_summary=element.player_summary,
                    ordering=element.ordering,
                    **visibility,
                )

            for element in elements:
                if element.parent_id:
                    element_map[element.id].parent = element_map[element.parent_id]
                    element_map[element.id].save(update_fields=["parent"])

            handout_map = {}
            location_map = {}
            for element in elements:
                new_element = element_map[element.id]

                new_handouts = []
                for handout in element.handouts.all():
                    if handout.id not in handout_map:
                        handout_map[handout.id] = Handout.objects.create(
                            name=handout.name,
                            description=handout.description,
                            image=_copy_field_file(handout.image),
                            image_focal_x=handout.image_focal_x,
                            image_focal_y=handout.image_focal_y,
                        )
                    new_handouts.append(handout_map[handout.id])
                if new_handouts:
                    new_element.handouts.set(new_handouts)

                new_locations = []
                for location in element.locations.all():
                    if location.id not in location_map:
                        location_map[location.id] = Location.objects.create(
                            name=location.name,
                            description=location.description,
                            image=_copy_field_file(location.image),
                            image_focal_x=location.image_focal_x,
                            image_focal_y=location.image_focal_y,
                        )
                    new_locations.append(location_map[location.id])
                if new_locations:
                    new_element.locations.set(new_locations)

                new_npcs = []
                for npc in element.npc.all():
                    if npc.id not in npc_map:
                        npc_map[npc.id] = npc.clone(plot=clone, created_by=owner)
                    new_npcs.append(npc_map[npc.id])
                if new_npcs:
                    new_element.npc.set(new_npcs)

                if element.foes.exists():
                    new_element.foes.set(element.foes.all())

            if master:
                clone.plot_npc_set.update(may_appear_on_start_page=False)

            return clone

    def make_master(self, user, name=None, reset_visibility=True):
        """Copy this plot into a private template owned by ``user``.

        The master has no campaign and no ``cloned_from``, so it is offered
        like any template, but only to its owner until staff publish it
        (``is_homebrew=False``). ``homebrew_campaign`` records the source.
        """
        return self.clone(
            owner=user, reset_visibility=reset_visibility, master=True, name=name
        )

    def delete_with_content(self):
        """Delete the plot with its NPCs and its own handouts and locations.

        The plot's NPCs are its private copies and go with it; a player
        character that is also listed as one of them only loses the plot.
        Handouts and locations that elements of another plot also use are
        kept.
        """
        with transaction.atomic():
            other_elements = PlotElement.objects.exclude(plot=self)
            Handout.objects.filter(plotelement__plot=self).exclude(
                plotelement__in=other_elements
            ).delete()
            Location.objects.filter(plotelement__plot=self).exclude(
                plotelement__in=other_elements
            ).delete()
            self.plot_npc_set.filter(campaign__isnull=True).delete()
            self.plot_npc_set.update(plot=None)
            self.delete()


class Location(ImageFocalPointMixin, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=128)
    description = models.TextField(_("description"))
    image = models.ImageField(
        _("image"),
        upload_to="plot_location_images",
        blank=True,
        null=True,
        max_length=256,
    )

    def __str__(self):
        return self.name


class Handout(ImageFocalPointMixin, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=128)
    description = models.TextField(_("description"))
    image = models.ImageField(
        _("image"),
        upload_to="plot_handout_images",
        blank=True,
        null=True,
        max_length=256,
    )

    def __str__(self):
        return self.name


class PlotElement(models.Model, metaclass=TransMeta):
    VISIBILITY_CHOICES = (
        ("G", _("GM Only")),
        ("P", _("GM and Players")),
        ("A", _("All")),
    )

    plot = models.ForeignKey(Plot, verbose_name=_("Plot"), on_delete=models.CASCADE)
    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, related_name="children", null=True, blank=True
    )

    name = models.CharField(_("name"), max_length=128)

    gm_notes = models.TextField(_("GM notes"), blank=True, null=True)
    player_summary = models.TextField(_("player summary"), blank=True, null=True)
    player_summary_visibility = models.CharField(
        _("player summary visibility"),
        max_length=1,
        default="G",
        choices=VISIBILITY_CHOICES,
    )
    gm_notes_visibility = models.CharField(
        _("GM notes visibility"), max_length=1, default="G", choices=VISIBILITY_CHOICES
    )
    npc_visibility = models.CharField(
        _("NPC visibility"), max_length=1, default="G", choices=VISIBILITY_CHOICES
    )
    handouts_visibility = models.CharField(
        _("handouts visibility"),
        max_length=1,
        default="G",
        choices=VISIBILITY_CHOICES,
    )
    foes_visibility = models.CharField(
        _("foes visibility"), max_length=1, default="G", choices=VISIBILITY_CHOICES
    )
    locations_visibility = models.CharField(
        _("locations visibility"),
        max_length=1,
        default="G",
        choices=VISIBILITY_CHOICES,
    )

    npc = models.ManyToManyField("characters.Character", blank=True)
    foes = models.ManyToManyField("rules.Foe", blank=True)
    handouts = models.ManyToManyField(Handout, blank=True)
    locations = models.ManyToManyField(Location, blank=True)
    ordering = models.PositiveIntegerField(_("ordering"), default=0)

    VISIBILITY_FIELDS = (
        "player_summary_visibility",
        "gm_notes_visibility",
        "npc_visibility",
        "handouts_visibility",
        "foes_visibility",
        "locations_visibility",
    )

    class Meta:
        ordering = ["ordering"]

    def __str__(self):
        return self.name

    def may_view(self, user, campaign, visibility_field):
        visibility = getattr(self, visibility_field)
        return (
            campaign.may_edit(user)
            or visibility == "A"
            or (visibility == "P" and campaign.is_player(user))
        )

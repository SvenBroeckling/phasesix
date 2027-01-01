import os
from itertools import chain
from urllib.parse import urlencode

from django.apps import apps as django_apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Exists, F, OuterRef, Q
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext
from sorl.thumbnail import get_thumbnail
from transmeta import TransMeta

from apps.homebrew.models import HomebrewModel, has_lore
from apps.plots.uploads import RandomUploadPath, random_name
from phasesix.models import ImageFocalPointMixin, ModelWithImage, PhaseSixModel


def _copy_field_file(field_file):
    """Return a saved copy of the given FieldFile (or None if empty).

    Its name is random: neither the copy nor the original tells the other's.
    """
    if not field_file:
        return None

    new_path = os.path.join(
        os.path.dirname(field_file.name), random_name(field_file.name)
    )

    # Copied chunk by chunk: a picture kept from a table may be as large as
    # ``TABLE_MAX_UPLOAD_MB``.
    with field_file.storage.open(field_file.name, "rb") as source:
        return default_storage.save(new_path, source)


# A plot made only to hold a campaign's NPCs and foes (plots/0027) carries this
# marker as its GM description. 0027 and 0037 keep their own copies of it and of
# the name of the former holding element.
STUB_PLOT_MARKER = "Created automatically from the campaign's NPCs and foes."


# The most sessions a plot may name (``Plot.sessions_min``/``sessions_max``).
MAX_SESSIONS = 99
# The most additional starting career points a master may give.
MAX_STARTING_TEMPLATE_POINTS = 1000
# Length bands for labels and filters, by the middle of a plot's session range:
# band -> (lowest, highest) sum of ``sessions_min + sessions_max``, so that
# 1 session is a one-shot, 2–3 short, 4–8 medium and 9 or more long, and a
# range counts by its middle (3–5 sessions is medium).
LENGTH_BANDS = {
    "oneshot": (2, 2),
    "short": (3, 6),
    "medium": (7, 16),
    "long": (17, None),
}
LENGTH_BAND_LABELS = {
    "oneshot": _("One-shot"),
    "short": _("Short"),
    "medium": _("Medium"),
    "long": _("Long"),
}


def length_band(sessions_min, sessions_max):
    """The ``LENGTH_BANDS`` key of a session range, or None without one."""
    if sessions_min is None or sessions_max is None:
        return None
    total = sessions_min + sessions_max
    for band, (lowest, highest) in LENGTH_BANDS.items():
        if total >= lowest and (highest is None or total <= highest):
            return band
    return None


class PlotQuerySet(models.QuerySet):
    def templates(self):
        """Plots other campaigns can adopt: not in a campaign, not a campaign copy."""
        return self.filter(campaign__isnull=True, cloned_from__isnull=True)

    def available_to(self, user):
        """Templates the user may see and adopt: published ones, own masters,
        all for staff; in every case only those of worlds ``user`` may view
        (``of_visible_worlds``)."""
        templates = self.templates().of_visible_worlds(user)
        if user.is_staff:
            return templates
        if not user.is_authenticated:
            return templates.filter(is_homebrew=False)
        return templates.filter(Q(is_homebrew=False) | Q(created_by=user))

    def of_visible_worlds(self, user):
        """Without the plots of worlds ``user`` may not view: a master of a world
        that became private is hidden with it (user decision, 2026-11-12). A plot
        whose world extension belongs to no world, or to at least one world
        ``user`` may view, stays. The default world never hides its plots: it
        is inactive, and its generic extension is everyone's."""
        World = django_apps.get_model("worlds", "World")
        worlds = World.objects.filter(extension__isnull=False, is_default=False)
        return self.filter(
            ~Q(world_extension__in=worlds.values("extension"))
            | Q(world_extension__in=worlds.visible_to(user).values("extension"))
        )

    def of_length(self, band):
        """Plots in a ``LENGTH_BANDS`` band; plots without a session range drop out."""
        lowest, highest = LENGTH_BANDS[band]
        plots = self.filter(
            sessions_min__isnull=False, sessions_max__isnull=False
        ).alias(sessions_total=F("sessions_min") + F("sessions_max"))
        plots = plots.filter(sessions_total__gte=lowest)
        if highest is not None:
            plots = plots.filter(sessions_total__lte=highest)
        return plots

    def of_complexity(self, complexity):
        """Plots of a ``Plot.Complexity``; plots without one drop out."""
        return self.filter(complexity=complexity)

    def with_has_pregens(self):
        """Annotate ``has_pregens`` (see ``Plot.has_pregens``), for lists that
        show the predefined characters badge without a query per plot."""
        Character = django_apps.get_model("characters", "Character")
        return self.annotate(
            has_pregens=Exists(Character.objects.pregens().filter(plot=OuterRef("pk")))
        )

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

    class Complexity(models.IntegerChoices):
        # Linear, a clear goal, few NPCs: good for new groups and new GMs.
        STRAIGHTFORWARD = 1, _("Straightforward")
        # Several threads, investigation or choices that matter, some preparation.
        INVOLVED = 2, _("Involved")
        # Branching, intrigue, many factions and NPCs: needs a prepared GM.
        INTRICATE = 3, _("Intricate")

    # A plot owns plot lore (see ``lore``), it is never lore itself, and
    # records its source in ``cloned_from``. Its parts have their own
    # visibility for players (``PlotElement.is_visible``), so it has no
    # ``visible_to_players`` either.
    homebrew_plot = None
    copied_from = None
    visible_to_players = None

    name = models.CharField(_("name"), max_length=128)
    language = models.CharField(
        _("language"), max_length=4, default="en", choices=settings.LANGUAGES
    )

    player_abstract = models.TextField(_("abstract for players"))
    gm_description = models.TextField(_("gm description"))
    image = models.ImageField(
        _("image"),
        upload_to=RandomUploadPath("plot_images"),
        blank=True,
        null=True,
        max_length=256,
    )
    # The wide banner behind the page header of the plot (as on campaigns).
    backdrop_image = models.ImageField(
        _("backdrop image"),
        upload_to=RandomUploadPath("plot_backdrop_images"),
        max_length=256,
        blank=True,
        null=True,
    )
    backdrop_image_focal_x = models.PositiveSmallIntegerField(default=50)
    backdrop_image_focal_y = models.PositiveSmallIntegerField(default=50)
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
    # Further epochs the plot visits (time travel): their canon foes join the
    # plot's foe scope and its campaign's (``foe_extensions``), nothing else
    # of them does, so the world and its characters keep their one epoch.
    # Only epochs count; anything else in here is ignored.
    epoch_extensions = models.ManyToManyField(
        "rules.Extension",
        verbose_name=_("further epochs"),
        limit_choices_to={"is_mandatory": False, "type": "e"},
        related_name="plot_epoch_extension_set",
        blank=True,
        help_text=_(
            "Epochs the plot also visits. Their foes are offered in the plot "
            "and its campaigns, their other rules content is not."
        ),
    )
    cloned_from = models.ForeignKey(
        "self",
        verbose_name=_("cloned from"),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    complexity = models.PositiveSmallIntegerField(
        _("complexity"),
        choices=Complexity.choices,
        blank=True,
        null=True,
        help_text=_(
            "Straightforward: linear, a clear goal, few NPCs. Involved: several "
            "threads, investigation or choices that matter. Intricate: branching, "
            "intrigue, many factions and NPCs, needs a prepared game master."
        ),
    )
    sessions_min = models.PositiveSmallIntegerField(
        _("sessions from"),
        blank=True,
        null=True,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_SESSIONS)],
        help_text=_("How many sessions the plot takes, at least."),
    )
    sessions_max = models.PositiveSmallIntegerField(
        _("sessions to"),
        blank=True,
        null=True,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_SESSIONS)],
        help_text=_("At most; leave empty for a single number."),
    )
    # A master's place in the suggested play order of its world's masters
    # (``world_extension``), set on the curators desk; None: no place. A hint
    # for game masters only, nothing enforces it.
    play_order = models.PositiveSmallIntegerField(
        _("play order"), blank=True, null=True
    )
    # A new campaign started from a master takes it over (the creation form's
    # initial value); adopting into an existing campaign leaves the campaign's.
    starting_template_points = models.IntegerField(
        _("additional starting career points"),
        default=0,
        validators=[
            MinValueValidator(0),
            MaxValueValidator(MAX_STARTING_TEMPLATE_POINTS),
        ],
    )
    custom_characters_allowed = models.BooleanField(
        _("Players may also create their own characters"),
        default=True,
        help_text=_(
            "Players who join pick one of the predefined characters. With this "
            "option they may also create a character of their own instead."
        ),
    )
    # The plot's foe pool: every foe on the plot, whether an element links it
    # or not (see ``PlotFoe``).
    foes = models.ManyToManyField(
        "rules.Foe",
        verbose_name=_("foes"),
        blank=True,
        through="PlotFoe",
        related_name="plots",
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

    def __str__(self):
        return self.name

    @classmethod
    def from_db(cls, db, field_names, values, *, fetch_mode=None):
        instance = super().from_db(db, field_names, values, fetch_mode=fetch_mode)
        # The world it was loaded with, so ``save`` sees a move to another one.
        instance._loaded_world_extension_id = instance.__dict__.get(
            "world_extension_id"
        )
        return instance

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self._loaded_world_extension_id = self.__dict__.get("world_extension_id")

    def save(self, *args, **kwargs):
        """Saves the plot; a master moved to another world leaves the play
        order of its old one (``play_order`` becomes None)."""
        loaded = getattr(self, "_loaded_world_extension_id", None)
        if (
            self.play_order is not None
            and loaded is not None
            and loaded != self.world_extension_id
        ):
            self.play_order = None
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "play_order"}
        super().save(*args, **kwargs)
        self._loaded_world_extension_id = self.world_extension_id

    class Meta:
        verbose_name = _("plot")
        verbose_name_plural = _("plots")
        constraints = [
            models.CheckConstraint(
                condition=Q(complexity__isnull=True)
                | Q(complexity__gte=1, complexity__lte=3),
                name="plot_complexity_range",
            ),
            models.CheckConstraint(
                condition=(
                    Q(sessions_min__isnull=True, sessions_max__isnull=True)
                    | Q(
                        sessions_min__gte=1,
                        sessions_max__gte=F("sessions_min"),
                        sessions_max__lte=MAX_SESSIONS,
                    )
                ),
                name="plot_sessions_range",
            ),
        ]

    def clean(self):
        """A single session count is a range from and to it; "to" needs a "from"."""
        super().clean()
        if self.sessions_max is not None and self.sessions_min is None:
            raise ValidationError(
                {"sessions_min": _("Give the lowest number of sessions too.")}
            )
        if self.sessions_min is not None and self.sessions_max is None:
            self.sessions_max = self.sessions_min
        if (
            self.sessions_min is not None
            and self.sessions_max is not None
            and self.sessions_max < self.sessions_min
        ):
            raise ValidationError(
                {"sessions_max": _("Must not be lower than the sessions from.")}
            )

    @property
    def length_band(self):
        """The plot's ``LENGTH_BANDS`` key, or None without a session range."""
        return length_band(self.sessions_min, self.sessions_max)

    def get_length_band_display(self):
        """The plot's length band as a word ("Short"), blank without one."""
        band = self.length_band
        return LENGTH_BAND_LABELS[band] if band else ""

    @property
    def sessions_label(self):
        """ "1 session (one-shot)", "about 4 sessions" or "3–5 sessions"; blank without."""
        low, high = self.sessions_min, self.sessions_max
        if low is None or high is None:
            return ""
        if low == high == 1:
            return _("1 session (one-shot)")
        if low == high:
            return ngettext(
                "about %(count)d session", "about %(count)d sessions", low
            ) % {"count": low}
        return _("%(low)d–%(high)d sessions") % {"low": low, "high": high}

    def chapter_count(self):
        """The plot's chapters: its top-level elements."""
        return self.plotelement_set.filter(parent__isnull=True).count()

    def may_edit(self, user):
        """A campaign plot belongs to the campaign's game master, a template to staff."""
        if self.campaign_id:
            return self.campaign.may_edit(user)
        return user.is_staff

    def get_backdrop_image_url(self, geometry="600x160", crop="center"):
        """The page header banner (``backdrop_image_url`` tag), none without a backdrop."""
        if not self.backdrop_image:
            return None
        crop = self.get_image_crop(crop, "backdrop_image")
        return get_thumbnail(self.backdrop_image, geometry, crop=crop, quality=99).url

    @property
    def is_master(self):
        """A template other campaigns adopt (see ``PlotQuerySet.templates``)."""
        return self.campaign_id is None and self.cloned_from_id is None

    def get_editor_url(self):
        """The campaign page of a campaign plot, the curators desk page of a master."""
        if self.campaign_id:
            return self.campaign.get_absolute_url()
        return reverse("curators_desk:master_plot", kwargs={"pk": self.pk})

    def get_adopt_url(self):
        """Campaign creation starting from this master, in its world and epoch
        and with its extensions, unless the world fixes them."""
        world = self.world_extension
        url = reverse(
            "campaigns:create_data",
            kwargs={
                "world_pk": world.pk,
                "epoch_pk": (world.fixed_epoch or self.epoch_extension).pk,
            },
        )
        query = [("plot_pk", self.pk)]
        if not world.fixed_extensions.exists():
            query += [
                ("extensions", extension.pk) for extension in self.extensions.all()
            ]
        return f"{url}?{urlencode(query)}"

    def foe_extensions(self):
        """The extensions whose canon foes the plot offers
        (``Foe.objects.for_plot``): its world, epoch and extensions, and its
        further epochs (``epoch_extensions``, epochs only). The core comes
        with ``for_extensions``. Lazy: it filters as a subquery."""
        Extension = django_apps.get_model("rules", "Extension")
        return Extension.objects.filter(
            Q(pk__in=[self.world_extension_id, self.epoch_extension_id])
            | Q(pk__in=self.extensions.all())
            | Q(pk__in=self.epoch_extensions.filter(type=Extension.TYPE_EPOCH))
        )

    def content_for(self, campaign, user):
        """The PCs, NPCs, foes, locations and handouts ``user`` may see."""
        from apps.plots.visibility import PlotContent

        return PlotContent(self, campaign, user)

    def unassigned_npcs(self):
        """The plot's own NPCs that no element of it links (any more).

        Unlinking keeps them; the game master finds them in the register and
        can link them again from the NPC picker.
        """
        return self.plot_npc_set.filter(campaign__isnull=True, is_pregen=False).exclude(
            plotelement__plot=self
        )

    def unassigned_foes(self):
        """The foes of the plot's pool (``foes``) that no element of it links."""
        return self.foes.exclude(plotelement__plot=self)

    def unassigned_handouts(self):
        """The plot's handouts that no element of it links."""
        return self.handouts.exclude(plotelement__plot=self)

    def unassigned_locations(self):
        """The plot's locations that no element of it links."""
        return self.locations.exclude(plotelement__plot=self)

    def pregens(self):
        """The plot's predefined characters no player has taken yet."""
        return self.plot_npc_set.pregens()

    @cached_property
    def has_pregens(self):
        """Whether players can pick one of the plot's predefined characters."""
        return self.pregens().exists()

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
        lore_map=None,
    ):
        """Copy the plot with its elements, handouts, locations and NPCs.

        ``owner`` owns the copy and its NPCs (default: this plot's author).
        ``reset_visibility`` hides every element and link from players again.
        ``master`` makes a published template (see ``make_master``).
        A master copied into ``campaign`` gives the campaign its own copies
        of the master's plot lore, and the copy and its NPCs link them
        (``apps.plots.lore.adopt_lore``). ``lore_map`` receives
        ``{original: copy}`` of what the table copied after it must point
        at (``apps.table_phasesix.cloning.clone_table``): that plot lore, and the
        copies of every handout and location.
        """
        npc_map = {} if npc_map is None else npc_map
        lore_map = {} if lore_map is None else lore_map
        owner = owner or self.created_by
        # A campaign's setting wins over its plot's: the GM changes it there.
        custom_characters_allowed = (
            self.campaign.custom_characters_allowed
            if self.campaign_id
            else self.custom_characters_allowed
        )
        # Likewise the additional starting career points: a master made from a
        # campaign plot takes the campaign's.
        starting_template_points = (
            self.campaign.starting_template_points
            if self.campaign_id
            else self.starting_template_points
        )
        with transaction.atomic():
            clone = Plot.objects.create(
                name=name or self.name,
                language=self.language,
                player_abstract=self.player_abstract,
                gm_description=self.gm_description,
                image=_copy_field_file(self.image),
                image_focal_x=self.image_focal_x,
                image_focal_y=self.image_focal_y,
                backdrop_image=_copy_field_file(self.backdrop_image),
                backdrop_image_focal_x=self.backdrop_image_focal_x,
                backdrop_image_focal_y=self.backdrop_image_focal_y,
                epoch_extension=self.epoch_extension,
                world_extension=self.world_extension,
                complexity=self.complexity,
                sessions_min=self.sessions_min,
                sessions_max=self.sessions_max,
                custom_characters_allowed=custom_characters_allowed,
                starting_template_points=starting_template_points,
                cloned_from=None if master else self,
                created_by=owner,
                campaign=campaign,
                is_homebrew=False,
                homebrew_campaign=self.campaign if master else None,
            )
            extensions = self.extensions.all()
            if master and self.campaign:
                extensions = extensions | self.campaign.extensions.all()
            clone.extensions.set(extensions.distinct())
            # Further epochs are the plot's own; a campaign has none to add.
            clone.epoch_extensions.set(self.epoch_extensions.all())

            # Each element's links in the order they were made, so the copy
            # makes its links in the source's order (the rows' storage order
            # changes whenever a link is updated).
            elements = list(
                self.plotelement_set.all()
                .select_related("parent")
                .prefetch_related(
                    *(
                        models.Prefetch(
                            f"{through._meta.model_name}_set",
                            through.objects.select_related(through.item_field).order_by(
                                "pk"
                            ),
                        )
                        for through in (
                            PlotElementHandout,
                            PlotElementLocation,
                            PlotElementNpc,
                            PlotElementFoe,
                        )
                    )
                )
            )
            element_map = {}
            for element in elements:
                element_map[element.id] = PlotElement.objects.create(
                    plot=clone,
                    parent=None,
                    name=element.name,
                    gm_notes=element.gm_notes,
                    player_summary=element.player_summary,
                    ordering=element.ordering,
                    is_visible=False if reset_visibility else element.is_visible,
                )

            for element in elements:
                if element.parent_id:
                    element_map[element.id].parent = element_map[element.parent_id]
                    element_map[element.id].save(update_fields=["parent"])

            def copy_handout(handout):
                lore_map[handout] = Handout.objects.create(
                    plot=clone,
                    name=handout.name,
                    description=handout.description,
                    image=_copy_field_file(handout.image),
                    image_focal_x=handout.image_focal_x,
                    image_focal_y=handout.image_focal_y,
                )
                return lore_map[handout]

            def copy_location(location):
                lore_map[location] = Location.objects.create(
                    plot=clone,
                    name=location.name,
                    description=location.description,
                    image=_copy_field_file(location.image),
                    image_focal_x=location.image_focal_x,
                    image_focal_y=location.image_focal_y,
                )
                return lore_map[location]

            def copy_npc(npc):
                # A player's character the plot links (a taken predefined
                # one, say) becomes an NPC of the copy.
                return npc.clone(
                    plot=clone, created_by=owner, is_pregen=npc.is_unclaimed_pregen
                )

            # Through model -> copies of its linked objects by id, and how
            # to copy one; foes are rules content and are linked as they are.
            handout_map = {}
            location_map = {}
            copies = {
                PlotElementHandout: (handout_map, copy_handout),
                PlotElementLocation: (location_map, copy_location),
                PlotElementNpc: (npc_map, copy_npc),
                PlotElementFoe: (None, None),
            }
            links = {through: [] for through in copies}
            for element in elements:
                new_element = element_map[element.id]
                for through, (copied, copy) in copies.items():
                    field = through.item_field
                    for link in getattr(
                        element, f"{through._meta.model_name}_set"
                    ).all():
                        item_id = getattr(link, f"{field}_id")
                        if copied is not None:
                            if item_id not in copied:
                                copied[item_id] = copy(link.item)
                            item_id = copied[item_id].id
                        # A scene's foe link keeps its count.
                        extra = (
                            {"count": link.count} if through is PlotElementFoe else {}
                        )
                        links[through].append(
                            through(
                                plotelement=new_element,
                                is_visible=False
                                if reset_visibility
                                else link.is_visible,
                                **{f"{field}_id": item_id},
                                **extra,
                            )
                        )
            for through, new_links in links.items():
                through.objects.bulk_create(new_links)
            # NPCs, handouts and locations no element links come along,
            # unassigned in the copy too, and so do the predefined characters
            # no player has taken. The foe pool is copied as it is (foes are
            # rules content); adopted lore foes are repointed below.
            for npc in chain(self.unassigned_npcs(), self.pregens()):
                if npc.id not in npc_map:
                    npc_map[npc.id] = copy_npc(npc)
            for handout in self.unassigned_handouts():
                if handout.id not in handout_map:
                    handout_map[handout.id] = copy_handout(handout)
            for location in self.unassigned_locations():
                if location.id not in location_map:
                    location_map[location.id] = copy_location(location)
            PlotFoe.objects.bulk_create(
                PlotFoe(plot=clone, foe_id=foe_id)
                for foe_id in self.foes.values_list("pk", flat=True)
            )
            if campaign is not None and self.is_master:
                # An adopting campaign takes over whether players may also
                # create their own characters.
                campaign.custom_characters_allowed = custom_characters_allowed
                campaign.save(update_fields=["custom_characters_allowed"])
            self._copy_content_warnings(clone, campaign, master)

            if master:
                clone.plot_npc_set.update(may_appear_on_start_page=False)

            if campaign is not None and self.is_master:
                from apps.plots.lore import adopt_lore

                lore_map.update(
                    adopt_lore(self, clone, campaign, npcs=clone.plot_npc_set.all())
                )

            return clone

    def _copy_content_warnings(self, clone, campaign, master):
        """The content warnings of a copy made by ``clone``.

        A campaign adopting a master adds the master's to its own list
        (existing ones keep their order). A master made from a campaign plot
        takes the campaign's catalogue topics in the campaign's order; the
        campaign's own topics stay behind. Other copies without a campaign
        keep this plot's. A campaign plot holds none itself: copying one into
        a campaign (``Campaign.clone``) leaves the warnings to the campaign.
        """
        from apps.content_warnings.lists import (
            catalogue_warnings,
            merge_campaign_warnings,
            plot_warnings,
            set_plot_warnings,
        )

        if campaign is not None:
            if self.is_master:
                merge_campaign_warnings(
                    campaign, [entry.warning for entry in plot_warnings(self)]
                )
            return
        if master and self.campaign_id:
            warnings = catalogue_warnings(self.campaign)
        else:
            warnings = [entry.warning for entry in plot_warnings(self)]
        if warnings:
            set_plot_warnings(clone, warnings)

    def make_master(
        self, user, name=None, reset_visibility=True, with_table=False, canon=()
    ):
        """Copy this plot into a published template owned by ``user``.

        The master has no campaign and no ``cloned_from``, so it is offered
        like any template. Staff can make it private again
        (``is_homebrew=True``) on the curators desk; then only its owner and
        staff see it. ``homebrew_campaign`` records the source.
        ``with_table`` also copies the campaign's newest table onto the master,
        with the master's NPCs on its tokens (see ``apps.table_phasesix.cloning``).
        A plot without an image or backdrop passes the campaign's on to the master.

        The homebrew the plot may give away (``apps.plots.canon.plot_homebrew``)
        becomes the master's plot lore by default: the master gets copies and
        links them, the campaign keeps its originals
        (``apps.plots.lore.copy_homebrew``). The objects in ``canon`` become
        canon content of the world instead, in place; AI fills their empty
        English texts first, outside the transaction. ``master.canon`` is the
        ``CanonReport``, ``master.lore_copies`` maps originals to lore.
        """
        from taflor_server.api import remove_files_on_error

        from apps.homebrew.canon import (
            check_variant_lineages,
            english_translations,
            promote,
        )
        from apps.plots.canon import canon_extensions, flatten, plot_homebrew
        from apps.plots.lore import copy_homebrew, repoint
        from apps.table_phasesix import bridge
        from apps.table_phasesix.cloning import clone_table

        table = None
        if with_table and self.campaign:
            table = bridge.newest_table(self.campaign)
        homebrew = flatten(plot_homebrew(self, table))
        canon = set(canon)
        to_canon = [obj for obj in homebrew if obj in canon]
        to_lore = [obj for obj in homebrew if obj not in canon]
        check_variant_lineages(to_canon)
        translations = english_translations(to_canon, user)
        npc_map, item_map = {}, {}
        with remove_files_on_error(), transaction.atomic():
            master = self.clone(
                npc_map=npc_map,
                owner=user,
                reset_visibility=reset_visibility,
                master=True,
                name=name,
                lore_map=item_map,
            )
            if not self.image and self.campaign and self.campaign.image:
                master.image = _copy_field_file(self.campaign.image)
                master.image_focal_x = self.campaign.image_focal_x
                master.image_focal_y = self.campaign.image_focal_y
                master.save(update_fields=["image", "image_focal_x", "image_focal_y"])
            if (
                not self.backdrop_image
                and self.campaign
                and self.campaign.backdrop_image
            ):
                master.backdrop_image = _copy_field_file(self.campaign.backdrop_image)
                master.backdrop_image_focal_x = self.campaign.backdrop_image_focal_x
                master.backdrop_image_focal_y = self.campaign.backdrop_image_focal_y
                master.save(
                    update_fields=[
                        "backdrop_image",
                        "backdrop_image_focal_x",
                        "backdrop_image_focal_y",
                    ]
                )
            if table is not None:
                clone_table(
                    table,
                    plot=master,
                    npc_map=npc_map,
                    created_by=user,
                    lore_map=item_map,
                )
            master.lore_copies = copy_homebrew(to_lore, plot=master)
            repoint(
                master.lore_copies,
                plot=master,
                npcs=master.plot_npc_set.all(),
                tables=list(bridge.tables_of(master)),
            )
            master.canon = promote(
                to_canon,
                extensions=canon_extensions(master),
                user=user,
                translations=translations,
            )
            return master

    def lore(self):
        """``{model: queryset}`` of this master's plot lore, for every lore model.

        Models come in the order of the campaign's homebrew tab, others after
        them by label; querysets are lazy, by pk, and empty ones are kept.
        Campaign plots own no lore (``apps.homebrew.models.make_lore``).
        """
        from apps.plots.canon import type_order

        lore_models = sorted(
            (
                model
                for model in django_apps.get_models()
                if issubclass(model, HomebrewModel) and has_lore(model)
            ),
            key=type_order,
        )
        return {
            model: model._default_manager.filter(
                is_homebrew=True, homebrew_plot=self
            ).order_by("pk")
            for model in lore_models
        }

    @property
    def has_table(self):
        """Whether the plot carries a table that adopting campaigns get a copy of."""
        from apps.table_phasesix import bridge

        return bridge.tables_of(self).exists()

    def delete_with_content(self):
        """Delete the plot with its NPCs, handouts, locations, foe pool and table.

        The plot's NPCs are its private copies and go with it; a player
        character that is also listed as one of them only loses the plot.
        Handouts and locations belong to the plot (``plot`` cascades), and so
        does the pool; the foes themselves are rules content and stay. A
        master's plot lore goes with it (``homebrew_plot`` cascades).
        """
        with transaction.atomic():
            self.plot_npc_set.filter(campaign__isnull=True).delete()
            self.plot_npc_set.update(plot=None)
            self.delete()


class Location(ImageFocalPointMixin, metaclass=TransMeta):
    # A plot's location; it is unassigned while no element of the plot links it.
    plot = models.ForeignKey(
        Plot, verbose_name=_("plot"), on_delete=models.CASCADE, related_name="locations"
    )
    name = models.CharField(_("name"), max_length=128)
    description = models.TextField(_("description"), blank=True)
    image = models.ImageField(
        _("image"),
        upload_to=RandomUploadPath("plot_location_images"),
        blank=True,
        null=True,
        max_length=256,
    )

    def __str__(self):
        return self.name


class Handout(ImageFocalPointMixin, metaclass=TransMeta):
    # A plot's handout; it is unassigned while no element of the plot links it.
    plot = models.ForeignKey(
        Plot, verbose_name=_("plot"), on_delete=models.CASCADE, related_name="handouts"
    )
    name = models.CharField(_("name"), max_length=128)
    description = models.TextField(_("description"), blank=True)
    image = models.ImageField(
        _("image"),
        upload_to=RandomUploadPath("plot_handout_images"),
        blank=True,
        null=True,
        max_length=256,
    )

    def __str__(self):
        return self.name


class PlotFoe(models.Model):
    """A foe in a plot's pool (``Plot.foes``): every foe on the plot, linked by
    an element or unassigned. Linking a foe to an element adds it (see
    ``apps.plots.signals``); unlinking keeps it, removing it from the plot
    deletes the row."""

    plot = models.ForeignKey(Plot, on_delete=models.CASCADE)
    foe = models.ForeignKey("rules.Foe", on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plot", "foe"], name="plot_foe_unique")
        ]

    def __str__(self):
        return f"{self.plot}: {self.foe}"


class PlotElement(models.Model, metaclass=TransMeta):
    plot = models.ForeignKey(Plot, verbose_name=_("Plot"), on_delete=models.CASCADE)
    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, related_name="children", null=True, blank=True
    )

    name = models.CharField(_("name"), max_length=128)

    gm_notes = models.TextField(_("GM notes"), blank=True, null=True)
    player_summary = models.TextField(_("player summary"), blank=True, null=True)
    # Reveals the title, the player summary and the visible links to players.
    # GM notes are never shown to players.
    is_visible = models.BooleanField(_("visible to players"), default=False)

    npc = models.ManyToManyField(
        "characters.Character", blank=True, through="PlotElementNpc"
    )
    foes = models.ManyToManyField("rules.Foe", blank=True, through="PlotElementFoe")
    handouts = models.ManyToManyField(Handout, blank=True, through="PlotElementHandout")
    locations = models.ManyToManyField(
        Location, blank=True, through="PlotElementLocation"
    )
    ordering = models.PositiveIntegerField(_("ordering"), default=0)

    class Meta:
        ordering = ["ordering"]

    def __str__(self):
        return self.name


class PlotElementLink(models.Model):
    """What a plot element links, with its own visibility for players."""

    # The former automatic M2M tables have integer keys.
    id = models.AutoField(primary_key=True)
    plotelement = models.ForeignKey(PlotElement, on_delete=models.CASCADE)
    is_visible = models.BooleanField(_("visible to players"), default=False)

    # The field holding the linked object.
    item_field = None

    class Meta:
        abstract = True

    @property
    def item(self):
        return getattr(self, self.item_field)


# The through models keep the former automatic M2M tables (plots/0029).
class PlotElementNpc(PlotElementLink):
    character = models.ForeignKey("characters.Character", on_delete=models.CASCADE)
    item_field = "character"

    class Meta:
        db_table = "plots_plotelement_npc"
        unique_together = [("plotelement", "character")]

    def clean(self):
        super().clean()
        if self.character_id and self.character.is_original:
            raise ValidationError(
                _("The original of a wiki page can't be played. Use a copy of it.")
            )


class PlotElementFoe(PlotElementLink):
    #: The most foes of one kind a scene link may count.
    MAX_COUNT = 99

    foe = models.ForeignKey("rules.Foe", on_delete=models.CASCADE)
    # How many of the foe the scene has ("6 legionaries"): the number a table
    # offers to place. Tokens already on a table never follow it.
    count = models.PositiveSmallIntegerField(
        _("count"),
        default=1,
        # For containers still running the code without the field during a deploy.
        db_default=1,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_COUNT)],
        help_text=_("How many of this foe the scene has."),
    )
    item_field = "foe"

    class Meta:
        db_table = "plots_plotelement_foes"
        unique_together = [("plotelement", "foe")]
        constraints = [
            models.CheckConstraint(
                condition=Q(count__gte=1), name="plots_element_foe_count_min"
            ),
        ]


class PlotElementHandout(PlotElementLink):
    handout = models.ForeignKey(Handout, on_delete=models.CASCADE)
    item_field = "handout"

    class Meta:
        db_table = "plots_plotelement_handouts"
        unique_together = [("plotelement", "handout")]


class PlotElementLocation(PlotElementLink):
    location = models.ForeignKey(Location, on_delete=models.CASCADE)
    item_field = "location"

    class Meta:
        db_table = "plots_plotelement_locations"
        unique_together = [("plotelement", "location")]


# Link kind -> its PlotElement relation and through model.
PLOT_ELEMENT_LINKS = {
    "npc": ("npc", PlotElementNpc),
    "foe": ("foes", PlotElementFoe),
    "location": ("locations", PlotElementLocation),
    "handout": ("handouts", PlotElementHandout),
}


def unlinked_fate(kind, item, plot):
    """What becomes of ``item`` once no element of ``plot`` links it any more.

    ``"unassigned"``: it stays on the plot, in the register's "not in any
    scene" list: the plot's handouts and locations, the foes of its pool and
    its own NPCs. ``None``: player characters and other plots' NPCs just lose
    the link.
    """
    if kind in ("handout", "location", "foe"):
        return "unassigned"
    if kind == "npc" and item.plot_id == plot.id and item.campaign_id is None:
        return "unassigned"
    return None


def may_delete_linked(kind, item, plot):
    """Whether removing a link may delete the linked object completely.

    Foes are rules content; of NPCs only the plot's own copies may go, and
    handouts and locations only the plot's own.
    """
    if kind == "foe":
        return False
    if kind == "npc":
        return item.plot_id == plot.id and item.campaign_id is None
    return item.plot_id == plot.id

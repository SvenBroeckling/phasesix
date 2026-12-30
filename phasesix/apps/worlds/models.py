import html
import secrets

import reversion
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Count, Prefetch, Q
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.translation import gettext_lazy as _
from sorl.thumbnail import get_thumbnail
from transmeta import TransMeta

from apps.homebrew.models import HomebrewModel, HomebrewQuerySet
from apps.worlds.unique_slugify import unique_slugify
from phasesix.models import (
    ImageFocalPointMixin,
    ModelWithImage,
    PhaseSixModel,
    image_upload_path,
)
from phasesix.utils import markup_html, static_thumbnail, strip_wiki_tags


class WorldQuerySet(models.QuerySet):
    def showcase(self):
        """The platform's signature worlds, listed on the start page and at the
        top of the world list. A user's world only while it is public; core
        worlds whatever their visibility."""
        return self.filter(is_showcase=True, is_active=True).filter(
            Q(is_core=True) | Q(visibility=World.Visibility.PUBLIC)
        )

    def master(self):
        """The worlds master plots can be set in, each with its own world
        extension."""
        return self.filter(
            is_master_world=True, is_active=True, extension__isnull=False
        )

    def community(self):
        """The users' worlds they published, listed below the showcase worlds."""
        return self.filter(
            is_core=False,
            is_default=False,
            is_showcase=False,
            is_active=True,
            visibility=World.Visibility.PUBLIC,
        )

    def of_user(self, user):
        """The worlds ``user`` created or was invited to (never core worlds or
        the default brand's world)."""
        if not user.is_authenticated:
            return self.none()
        return self.filter(is_core=False, is_default=False).filter(
            Q(created_by=user)
            | Q(pk__in=World.members.through.objects.filter(user=user).values("world"))
        )

    def for_cards(self, viewer):
        """With what a world card shows: the number of active pages and the
        campaigns set in the world that ``viewer`` may see, with their plots
        (``listed_campaigns``)."""
        Campaign = apps.get_model("campaigns", "Campaign")
        campaigns = (
            Campaign.objects.viewable_by(viewer).select_related("plot").order_by("name")
        )
        return self.annotate(
            page_count=Count(
                "wikipage", filter=Q(wikipage__is_active=True), distinct=True
            )
        ).prefetch_related(
            Prefetch("campaigns", queryset=campaigns, to_attr="listed_campaigns")
        )

    def create_own(self, name, user, for_campaign=False):
        """A new private world of ``user``, named ``name``, without an extension."""
        world = self.model(
            name_de=name,
            name_en=name,
            brand_name_de=name[:80],
            brand_name_en=name[:80],
            created_by=user,
            created_for_campaign=for_campaign,
        )
        unique_slugify(world, name)
        world.save()
        return world

    def editable_by(self, user):
        """The worlds whose texts and wiki ``user`` may edit, as ``World.may_edit``
        has it."""
        if not user.is_authenticated:
            return self.none()
        if user.is_superuser:
            return self.all()
        editable = Q(
            is_core=False, pk__in=self.model.objects.of_user(user).values("pk")
        )
        if user.is_staff:
            editable |= Q(is_core=True)
        return self.filter(editable)

    def visible_to(self, user):
        """Active core and published worlds, the user's own and shared worlds
        and the worlds of the campaigns the user may view; for staff every
        core world, for a superuser every world."""
        if user.is_superuser:
            return self.all()
        Campaign = apps.get_model("campaigns", "Campaign")
        campaigns = Campaign.objects.viewable_by(user).filter(world__isnull=False)
        visible = (
            Q(is_core=True, is_active=True)
            | Q(is_active=True, visibility=World.Visibility.PUBLIC)
            | Q(is_active=True, pk__in=campaigns.values("world"))
        )
        if user.is_authenticated:
            visible |= Q(created_by=user) | Q(
                pk__in=self.model.objects.of_user(user).values("pk")
            )
        if user.is_staff:
            visible |= Q(is_core=True)
        return self.filter(visible)


@reversion.register
class World(ModelWithImage, PhaseSixModel, metaclass=TransMeta):
    INDEX_TEMPLATE_CHOICES = (
        ("index.html", "index.html"),
        ("worlds/world_detail.html", "worlds/world_detail.html"),
    )
    SCSS_FILE_CHOICES = (
        ("theme/phasesix.scss", "theme/phasesix.scss"),
        ("theme/tirakan.scss", "theme/tirakan.scss"),
        ("theme/nexus.scss", "theme/nexus.scss"),
        ("theme/sternlos.scss", "theme/sternlos.scss"),
    )
    PDF_BACKGROUND_CHOICES = (
        ("img/pdf_backgrounds/phasesix-background.png", "PhaseSix"),
        ("img/pdf_backgrounds/tirakan-background.png", "Tirakan"),
        ("img/pdf_backgrounds/nexus-background.png", "Nexus"),
    )
    image_upload_to = "world_images"
    objects = WorldQuerySet.as_manager()

    class Visibility(models.TextChoices):
        PRIVATE = "private", _("Private")
        PUBLIC = "public", _("Public")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("created by"),
    )
    # A user's world: its creator invites members, who edit it with them.
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="member_worlds",
        verbose_name=_("members"),
    )
    visibility = models.CharField(
        _("visibility"),
        max_length=20,
        choices=Visibility.choices,
        default=Visibility.PRIVATE,
        help_text=_(
            "Public: anyone reads the world and it is listed on the world page and "
            "on the profiles of its authors. Private: only its authors and the "
            "players of its campaigns."
        ),
    )
    # The secret of the invite link; renewing it revokes the old link.
    invite_token = models.CharField(max_length=32, blank=True, default="")
    # Made by the campaign wizard for one campaign, not created as a world of
    # its own; such worlds are not offered as tiles when creating a campaign.
    created_for_campaign = models.BooleanField(
        _("created for a campaign"), default=False
    )

    dns_domain_name = models.CharField(
        _("dns domain name"),
        max_length=120,
        blank=True,
        null=True,
        help_text=_(
            "This world is set as default if the given dns domain name is requested"
        ),
    )
    session_cookie_domain = models.CharField(
        _("session cookie domain"), max_length=120, blank=True, null=True
    )

    name = models.CharField(_("name"), max_length=120)
    slug = models.SlugField(_("slug"), max_length=220, unique=True, null=True)
    brand_name = models.CharField(_("Brand name"), max_length=80)
    brand_claim = models.CharField(
        _("Brand claim"), max_length=80, null=True, blank=True
    )
    brand_logo = models.ImageField(
        _("Brand Logo"), max_length=256, null=True, blank=True, upload_to="brand_logos"
    )

    description_1 = models.TextField(_("description 1"), blank=True, null=True)
    description_2 = models.TextField(_("description 2"), blank=True, null=True)
    description_3 = models.TextField(_("description 3"), blank=True, null=True)
    # One prompt per world, not translated: image models work best in English.
    image_prompt = models.TextField(
        _("image prompt"),
        blank=True,
        default="",
        help_text=_(
            "How images for this world should look when an AI generates them: "
            "style, palette, mood, recurring motifs. It is not shown on the "
            "world page; LLMs read it before they create pictures for the world."
        ),
    )

    is_active = models.BooleanField(_("is active"), default=True)
    is_default = models.BooleanField(_("is default"), default=False)
    is_core = models.BooleanField(
        _("is core world"),
        default=False,
        help_text=_(
            "One of the platform's worlds, listed for everyone. Other worlds belong "
            "to game masters and are seen through their campaigns."
        ),
    )
    extension = models.ForeignKey(
        "rules.Extension",
        verbose_name=_("extension"),
        help_text=_(
            "The corresponding world extension, which is added to the characters."
        ),
        limit_choices_to={"type": "w"},
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    is_showcase = models.BooleanField(
        _("showcase world"),
        default=False,
        help_text=_(
            "Listed as one of the platform's signature worlds on the start page and "
            "at the top of the world list."
        ),
    )
    is_master_world = models.BooleanField(
        _("master world"),
        default=False,
        help_text=_(
            "Master plots can be set in this world. It has its own world extension."
        ),
    )

    info_name_cm = models.CharField(
        _("Name for centimeter"), max_length=20, default="cm"
    )
    info_name_kg = models.CharField(_("Name for kilogram"), max_length=20, default="kg")

    scss_file = models.CharField(
        _("SCSS File"),
        max_length=40,
        choices=SCSS_FILE_CHOICES,
        default="theme/phasesix.scss",
    )
    pdf_background = models.CharField(
        _("PDF background"),
        max_length=80,
        choices=PDF_BACKGROUND_CHOICES,
        default="img/pdf_backgrounds/phasesix-background.png",
    )

    ordering = models.IntegerField(_("ordering"), default=100)

    persons_page = models.ForeignKey(
        "worlds.WikiPage",
        verbose_name=_("persons page"),
        help_text=_("The wiki page of this world that lists its persons."),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="persons_page_of",
    )

    class Meta:
        ordering = ("ordering",)
        translate = (
            "name",
            "description_1",
            "description_2",
            "description_3",
            "info_name_cm",
            "info_name_kg",
            "brand_name",
            "brand_claim",
        )
        verbose_name = _("world")
        verbose_name_plural = _("worlds")

    def __str__(self):
        return self.name

    def save(self, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "persons_page" in update_fields:
            self.check_persons_page()
        super().save(**kwargs)

    def clean(self):
        super().clean()
        self.check_persons_page()

    def check_persons_page(self):
        if self.persons_page_id and self.persons_page.world_id != self.pk:
            raise ValidationError(
                {"persons_page": _("The persons page must be a page of this world.")}
            )

    def author_list(self):
        """Its creator and its members, with their profiles: the world page's
        authors (credits filtered there, ``portal_extras.credited_only``)."""
        members = list(self.members.select_related("profile").order_by("pk"))
        return ([self.created_by] if self.created_by_id else []) + members

    def may_edit(self, user):
        """Core worlds are edited by staff, a user's world by its creator and
        its members."""
        if not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        if self.is_core:
            return user.is_staff
        return user.pk == self.created_by_id or self.is_member(user)

    def may_manage(self, user):
        """Whether ``user`` invites and removes members and sets the visibility."""
        if not user.is_authenticated or self.is_core:
            return False
        return user.is_superuser or user.pk == self.created_by_id

    def is_member(self, user):
        return user.is_authenticated and self.members.filter(pk=user.pk).exists()

    def may_view(self, user):
        return World.objects.visible_to(user).filter(pk=self.pk).exists()

    def get_invite_token(self):
        """The invite link's secret, created on first use."""
        if not self.invite_token:
            self.renew_invite_token()
        return self.invite_token

    def renew_invite_token(self):
        self.invite_token = secrets.token_urlsafe(16)
        self.save(update_fields=["invite_token"])

    def get_invite_url(self):
        return reverse(
            "worlds:join", kwargs={"slug": self.slug, "token": self.get_invite_token()}
        )

    @property
    def needs_kickoff(self):
        """A user's world without a description and without pages."""
        if self.is_core or self.is_default:
            return False
        descriptions = (
            getattr(self, f"description_{n}_{lang}")
            for n in (1, 2, 3)
            for lang in ("de", "en")
        )
        if any((text or "").strip() for text in descriptions):
            return False
        return not self.wikipage_set.exists()

    def get_absolute_url(self):
        return reverse("worlds:detail", args=[self.slug])

    def has_extension(self, identifier):
        if self.extension is None:
            return False
        if self.extension.identifier == identifier:
            return True
        return self.extension.fixed_extensions.filter(identifier=identifier).exists()

    @property
    def world(self):
        """Used to unify the navigation"""
        return self

    def is_subpage_of(self, parent):
        """Used to unify the navigation"""
        return False

    def is_world(self):
        """Used to unify the navigation"""
        return True

    def get_backdrop_image_url(self, geometry="180", crop="center"):
        return self.get_image_url(geometry=geometry, crop=crop)

    def get_image_url(self, geometry="180", crop="center"):
        image = self.get_image()

        if image:
            return get_thumbnail(
                image["image"],
                geometry,
                crop=image["focal_point"] if crop == "center" else crop,
                quality=99,
            ).url

        return static_thumbnail(
            "img/silhouette.png",
            geometry_string=geometry,
            crop=crop,
        )

    def get_image(self):
        if self.image:
            return {
                "image": self.image,
                "copyright": self.image_copyright,
                "copyright_url": self.image_copyright_url,
                "focal_point": self.get_image_focal_point(),
            }
        else:
            return None

    @property
    def identifier(self):
        return self.extension.identifier

    @property
    def scss_file_static(self):
        return static(self.scss_file)


class WorldLeadImage(ImageFocalPointMixin):
    world = models.ForeignKey("worlds.World", on_delete=models.CASCADE)
    image = models.ImageField(_("image"), upload_to="world_lead_images", max_length=256)
    character = models.ForeignKey(
        "characters.Character",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("character"),
    )

    class Meta:
        verbose_name = _("world lead image")
        verbose_name_plural = _("world lead images")


class WikiPageQuerySet(models.QuerySet):
    def with_world(self):
        """Load the world with each page; page indexes link and tag through it."""
        return self.select_related("world")

    def get_top_level(self):
        return self.filter(parent=None)

    def for_world(self, world):
        if world is None:
            return self.all()
        return self.filter(world=world)

    def visible_to(self, user):
        """The active pages of the worlds ``user`` may view, and the inactive ones
        of the worlds they may edit. Everything that shows pages to somebody asks
        this, or takes active pages only; for one loaded page: ``may_view``."""
        if user.is_superuser:
            return self.all()
        return self.filter(
            Q(is_active=True, world__in=World.objects.visible_to(user))
            | Q(is_active=False, world__in=World.objects.editable_by(user))
        )


@reversion.register
class WikiPage(ModelWithImage, PhaseSixModel, metaclass=TransMeta):
    objects = WikiPageQuerySet.as_manager()
    image_upload_to = "wiki_page_images"
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("created by"),
    )

    name = models.CharField(_("name"), max_length=120)
    short_name = models.CharField(
        _("short name"),
        help_text=_("An optional short name for the default link text."),
        blank=True,
        null=True,
        max_length=90,
    )
    slug = models.SlugField(_("slug"), max_length=220, unique=True)
    world = models.ForeignKey(
        "worlds.World",
        verbose_name=_("world"),
        help_text=_("The world this page belongs to."),
        on_delete=models.CASCADE,
    )

    parent = models.ForeignKey(
        "self",
        verbose_name=_("parent"),
        help_text=_("The parent wiki page."),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    text = models.TextField(
        _("text"),
        help_text=_("The wiki page text. This may contain Wiki links."),
        blank=True,
        null=True,
    )

    is_person = models.BooleanField(
        _("is a person"),
        default=False,
        db_default=False,
        help_text=_("The page is about a person. It needs no character for that."),
    )
    # The person's original (``Character.is_original``), at most one per page.
    # Protected: it goes with its page, never on its own.
    character = models.OneToOneField(
        "characters.Character",
        verbose_name=_("character"),
        help_text=_(
            "The original of the person: a character with this wiki page, but "
            "without a creator, a campaign and a plot."
        ),
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="original_of",
    )

    is_active = models.BooleanField(_("is active"), default=True)
    ordering = models.IntegerField(_("ordering"), default=100)

    backdrop_image = models.ImageField(
        _("backdrop image"),
        help_text=_(
            "The header background. Without one the page shows its nearest "
            "parent page's backdrop, else the world's image."
        ),
        upload_to="wiki_page_backdrop_images",
        max_length=256,
        blank=True,
        null=True,
    )
    backdrop_copyright = models.CharField(
        _("image copyright"), max_length=40, blank=True, null=True
    )
    backdrop_copyright_url = models.CharField(
        _("image copyright url"), max_length=150, blank=True, null=True
    )
    backdrop_image_focal_x = models.PositiveSmallIntegerField(default=50)
    backdrop_image_focal_y = models.PositiveSmallIntegerField(default=50)

    class Meta:
        ordering = ("ordering",)
        translate = ("name", "short_name", "text")
        verbose_name = _("wiki page")
        verbose_name_plural = _("wiki pages")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse(
            "worlds:wiki_page",
            kwargs={"world_slug": self.world.slug, "slug": self.slug},
        )

    #: ``former_original``: the page's old original is deleted.
    DELETE = "delete"
    #: What happens to the old original when a save changes ``character``:
    #: ``DELETE``, or the user who takes it as a character of their own. Without
    #: it such a save is refused, so nobody loses an original by accident.
    former_original = None

    def save(self, **kwargs):
        if not self.slug:
            unique_slugify(self, str(self.name_de))
        update_fields = kwargs.get("update_fields")
        saves_character = update_fields is None or bool(
            {"character", "character_id"}.intersection(update_fields)
        )
        if not saves_character:
            super().save(**kwargs)
            return
        self.check_character()
        former = self.check_former_original()
        with transaction.atomic():
            super().save(**kwargs)
            if former is not None:
                self._settle_former_original(former)
        self.former_original = None

    def clean(self):
        super().clean()
        self.check_character()
        self.check_former_original()
        self.check_deactivation()
        if (
            self.pk
            and self.world_id
            and self.persons_page_of.exclude(pk=self.world_id).exists()
        ):
            raise ValidationError(
                {"world": _("This page lists the persons of its present world.")}
            )

    def check_character(self):
        """The linked character is the original of this very page."""
        if self.character_id is None:
            return
        character = self.character
        if not character.is_original or character.wiki_page_id != self.pk:
            raise ValidationError(
                {
                    "character": _(
                        "The original needs this wiki page and may have no creator, "
                        "no campaign and no plot."
                    )
                }
            )

    def set_original(self, character, former=DELETE):
        """Make ``character`` (or None) the page's original and save that. The old
        one is deleted, or ``former``, a user, takes it as a character of their
        own: it keeps its text and image and loses the page, and like any
        character its sheet is public, even if the world is private. Code that
        works for no user can only delete it."""
        self.character = character
        self.former_original = former
        self.save(update_fields=["character", "modified_at"])

    def check_former_original(self):
        """The original this page has in the database if a save would replace it,
        else None. Replacing it needs a decision (``former_original``)."""
        if self.pk is None:
            return None
        Character = apps.get_model("characters", "Character")
        former = (
            Character.objects.filter(original_of=self.pk)
            .exclude(pk=self.character_id)
            .first()
        )
        if former is not None and self.former_original is None:
            raise ValidationError(
                {
                    "character": _(
                        "The page has another original. Decide whether it is "
                        "deleted or becomes a character of its own."
                    )
                }
            )
        return former

    def _settle_former_original(self, former):
        if self.former_original == self.DELETE:
            former.delete()
        else:
            former.created_by = self.former_original
            # Whoever decides this knows that everybody can see the sheet.
            former.leave_page(publish=True)
            former.save()

    def check_deactivation(self):
        """A page others show the text or image of stays active. A world may go
        inactive: then nobody sees its pages, and the texts come back with it."""
        from apps.worlds.wiki_page_links import linked_objects, names_of

        if (
            self.is_active
            or self.pk is None
            or not WikiPage.objects.filter(pk=self.pk, is_active=True).exists()
        ):
            return
        # The page as it would be if it stayed active.
        self.is_active = True
        try:
            showing = [
                obj
                for objects in linked_objects([self.pk])
                for obj in objects
                if obj.inherits_from(self)
            ]
        finally:
            self.is_active = False
        if showing:
            raise ValidationError(
                {
                    "is_active": _(
                        "The page has to stay active, because others show its text "
                        "or image: %(names)s. Release its links first."
                    )
                    % {"names": names_of(showing)}
                }
            )

    def may_edit(self, user):
        """Who may edit the world edits its pages."""
        return self.world.may_edit(user)

    def may_view(self, user):
        """As ``WikiPageQuerySet.visible_to``."""
        return self.world.may_view(user) if self.is_active else self.may_edit(user)

    @property
    def active_parent(self):
        """The nearest parent page that is active. Its subpages show their name,
        image and backdrop from there: an inactive page in between is left out."""
        page, seen = self.parent, set()
        while page is not None and not page.is_active and page.pk not in seen:
            seen.add(page.pk)
            page = page.parent
        return page if page is not None and page.is_active else None

    # Below this many characters of text (without wiki markup) the article image
    # takes less width, so the text is not much shorter than the image beside it.
    SHORT_TEXT_CHARACTERS = 1000

    @property
    def has_short_text(self):
        return (
            len(strip_wiki_tags(self.text or "").strip()) < self.SHORT_TEXT_CHARACTERS
        )

    @property
    def text_starts_with_letter(self):
        """Whether the text opens with a letter, not a quote, markup or punctuation.

        Only then does the lead paragraph get a decorative initial.
        """
        return strip_wiki_tags(self.text or "").lstrip()[:1].isalpha()

    @property
    def lead_text(self):
        """The first paragraph as plain text for page descriptions.

        Not marked safe: templates escape it, quotes included.
        """
        first = next(
            (line for line in (self.text or "").splitlines() if line.strip()), ""
        )
        lead = markup_html(strip_wiki_tags(first)) if first else ""
        return html.unescape(strip_tags(lead)).strip()

    def get_wiki_link_text(self):
        if self.short_name:
            return self.short_name
        return self.name

    def get_image_url(self, geometry="180", crop="center"):
        image = self.get_image()

        if image:
            return get_thumbnail(
                image["image"],
                geometry,
                crop=image["focal_point"] if crop == "center" else crop,
                quality=99,
            ).url

        return static_thumbnail(
            "img/silhouette.png",
            geometry_string=geometry,
            crop=crop,
        )

    def get_backdrop_image_source(self):
        """The (object, image field) the header backdrop shows: the page's own
        backdrop, else the nearest parent page's, else the world's image; None
        without any. Never the page's own image, which the header shows already."""
        page, seen = self, set()
        while page is not None and page.pk not in seen:
            if page.backdrop_image:
                return page, "backdrop_image"
            seen.add(page.pk)
            page = page.active_parent
        if self.world.image:
            return self.world, "image"
        return None

    def get_backdrop_image_url(self, geometry="1800x500", crop="center"):
        source = self.get_backdrop_image_source()
        if source is None:
            return None
        obj, field_name = source
        return get_thumbnail(
            getattr(obj, field_name),
            geometry,
            crop=obj.get_image_crop(crop, field_name),
            quality=99,
        ).url

    def get_image(self):
        if self.image:
            return {
                "image": self.image,
                "copyright": self.image_copyright,
                "copyright_url": self.image_copyright_url,
                "focal_point": self.get_image_focal_point(),
            }
        parent = self.active_parent
        if parent and parent.image:
            return parent.get_image()

        return self.world.get_image()

    def is_subpage_of(self, parent):
        if self == parent:
            return True
        if self.parent == parent:
            return True
        if self.parent:
            return self.parent.is_subpage_of(parent)
        return False


@reversion.register
class WikiPageImage(ModelWithImage, PhaseSixModel):
    image_upload_to = "wiki_page_images"
    image = models.ImageField(
        _("image"),
        max_length=256,
        upload_to=image_upload_path,
        blank=False,
        null=False,
    )
    wiki_page = models.ForeignKey(
        "worlds.WikiPage",
        verbose_name=_("wiki page"),
        help_text=_("The wiki page the image belongs to."),
        on_delete=models.CASCADE,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("created by"),
    )

    caption = models.CharField(_("caption"), max_length=120)
    slug = models.SlugField(_("slug"), max_length=220, unique=True, null=True)

    class Meta:
        verbose_name = _("wiki page image")
        verbose_name_plural = _("wiki page images")

    def __str__(self):
        return self.caption

    def save(self, **kwargs):
        if not self.slug:
            unique_slugify(self, str(self.caption))
        super().save(**kwargs)

    def get_wiki_tag(self):
        return f"{{{{{self.slug}|image-end}}}}"

    def may_edit(self, user):
        return self.wiki_page.may_edit(user)

    def get_image(self):
        return {
            "image": self.image,
            "caption": self.caption,
        }


class WikiPageFoeType(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=100)

    class Meta:
        translate = ("name",)
        verbose_name = _("wiki page foe type")
        verbose_name_plural = _("wiki page foe types")

    def __str__(self):
        return self.name


class WikiPageFoeResistanceOrWeakness(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=100)

    class Meta:
        translate = ("name",)
        verbose_name = _("wiki page foe resistance or weakness")
        verbose_name_plural = _("wiki page foe resistances or weaknesses")

    def __str__(self):
        return self.name


@reversion.register
class WikiPageGameValues(PhaseSixModel):
    wiki_page = models.ForeignKey(
        "worlds.WikiPage",
        verbose_name=_("wiki page"),
        help_text=_("The wiki page the values belong to."),
        on_delete=models.CASCADE,
    )

    type = models.ForeignKey(
        WikiPageFoeType, verbose_name=_("type"), on_delete=models.CASCADE
    )

    health = models.IntegerField(_("health"), default=6)
    arcana = models.IntegerField(_("arcana"), default=0)
    protection = models.IntegerField(_("protection"), default=0)

    perception = models.IntegerField(_("perception"), default=2)

    actions = models.IntegerField(_("actions"), default=2)
    quickness = models.IntegerField(_("quickness"), default=1)
    walking_range = models.IntegerField(_("walking range"), default=4)
    minimum_roll = models.IntegerField(_("minimum roll"), default=5)

    stress_test_succeeded_stress = models.IntegerField(
        _("stress test succeeded stress"), default=0
    )
    stress_test_failed_stress = models.IntegerField(
        _("stress test failed stress"), default=0
    )

    resistances = models.ManyToManyField(
        WikiPageFoeResistanceOrWeakness,
        blank=True,
        related_name="wiki_page_game_values_resistance_set",
        verbose_name=_("resistances"),
    )
    weaknesses = models.ManyToManyField(
        WikiPageFoeResistanceOrWeakness,
        blank=True,
        related_name="wiki_page_game_values_weakness_set",
        verbose_name=_("weaknesses"),
    )

    class Meta:
        verbose_name = _("wiki page game values")
        verbose_name_plural = _("wiki page game values")
        get_latest_by = "id"

    def __str__(self):
        return f"{self.wiki_page.name} game values"

    def resistance_string(self):
        return ",".join([r.name for r in self.resistances.all()]) or "-"

    def weakness_string(self):
        return ",".join([r.name for r in self.weaknesses.all()]) or "-"


class WikiPageGameAction(PhaseSixModel, metaclass=TransMeta):
    WORK_TYPE_CHOICES = (
        ("lesser", _("Lesser")),
        ("higher", _("Higher")),
    )

    wiki_page = models.ForeignKey(
        "worlds.WikiPage",
        verbose_name=_("wiki page"),
        help_text=_("The wiki page the values belongs to."),
        on_delete=models.CASCADE,
    )

    name = models.CharField(_("name"), max_length=256)
    skill = models.IntegerField(_("skill"), default=6)
    effect = models.TextField(_("effect"))
    entity_work_type = models.CharField(
        _("entity work type"),
        help_text=_("Leave this empty if the Wikipage doesn't describe an entity."),
        max_length=6,
        choices=WORK_TYPE_CHOICES,
        blank=True,
        null=True,
    )

    class Meta:
        translate = ("name", "effect")
        verbose_name = _("wiki page game action")
        verbose_name_plural = _("wiki page game actions")


class WikiPageEmbedding(PhaseSixModel):
    wiki_page = models.ForeignKey(
        "worlds.WikiPage",
        verbose_name=_("wiki page"),
        help_text=_("The wiki page the embedding belongs to."),
        on_delete=models.CASCADE,
    )

    character = models.ForeignKey(
        "characters.Character", blank=True, null=True, on_delete=models.SET_NULL
    )
    spell_origin = models.ForeignKey(
        "magic.SpellOrigin", blank=True, null=True, on_delete=models.SET_NULL
    )

    def spells(self):
        """The canon spells of ``spell_origin`` in the page's world: its
        extensions and the core. A world without an extension of its own (a
        community world) shows those of every active extension, as the generic
        brand does."""
        if self.spell_origin_id is None:
            return apps.get_model("magic", "BaseSpell").objects.none()
        Extension = apps.get_model("rules", "Extension")
        world = self.wiki_page.world
        if world is not None and world.extension_id is None:
            world = None
        return (
            self.spell_origin.child_item_qs(Extension.objects.for_world(world))
            .filter(is_homebrew=False)
            .select_related(
                "type__reference_attribute",
                "variant",
                "shape",
                "origin",
                "created_by__profile",
            )
            .order_by("pk")
        )


class LanguageGroup(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=100)

    class Meta:
        translate = ("name",)
        verbose_name = _("language group")
        verbose_name_plural = _("language groups")

    def __str__(self):
        return self.name

    def child_item_qs(self):
        # Distinct like the other categories: the extension filter of the card list joins
        # the extensions, so a language in several of them would show up once per extension.
        return self.language_set.distinct()


class LanguageQuerySet(HomebrewQuerySet):
    pass


class Language(HomebrewModel, PhaseSixModel, metaclass=TransMeta):
    objects = LanguageQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=100)
    country_name = models.CharField(_("country name"), max_length=100)
    amount_of_people_speaking = models.IntegerField(_("amount of people speaking"))
    group = models.ForeignKey(
        LanguageGroup,
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        verbose_name=_("group"),
    )
    extensions = models.ManyToManyField(
        "rules.Extension",
        blank=True,
        related_name="languages",
        verbose_name=_("extensions"),
    )

    class Meta:
        translate = ("name", "country_name")
        ordering = ("-amount_of_people_speaking",)
        verbose_name = _("language")
        verbose_name_plural = _("languages")

    def __str__(self):
        return self.name

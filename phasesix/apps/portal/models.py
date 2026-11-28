from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from sorl.thumbnail import get_thumbnail

from apps.worlds.unique_slugify import unique_slugify
from phasesix.models import ModelWithImage, image_upload_path
from phasesix.utils import static_thumbnail


def user_may_use_ai(user):
    return bool(
        user
        and user.is_authenticated
        and hasattr(user, "profile")
        and user.profile.may_use_ai
    )


class Profile(ModelWithImage):
    slug = models.SlugField(_("slug"), max_length=220)
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    api_key = models.CharField(_("api key"), max_length=120, blank=True, null=True)

    image_upload_to = "profile_images"
    image = models.ImageField(
        _("image"),
        upload_to=image_upload_path,
        max_length=200,
        blank=True,
        null=True,
    )

    last_wiki_image_copyright = models.CharField(
        _("last wiki image copyright"), max_length=40, blank=True, null=True
    )
    last_wiki_image_copyright_url = models.CharField(
        _("last wiki image copyright url"), max_length=150, blank=True, null=True
    )

    backdrop_image = models.ImageField(
        _("backdrop image"),
        upload_to="profile_backdrop_images",
        max_length=200,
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

    bio = models.TextField(_("bio"), blank=True, null=True)

    settings_protection_display = models.CharField(
        _("protection display"),
        max_length=1,
        default="I",
        choices=(
            ("I", _("Letters")),
            ("G", _("Shield Icons")),
        ),
    )

    settings_reduce_images = models.BooleanField(
        _("reduce images"),
        help_text=_("Reduce the amount of images displayed on the site."),
        default=False,
    )

    settings_show_image_focus_button = models.BooleanField(
        _("show image focus button"),
        help_text=_("Show the staff-only button for adjusting image focus points."),
        default=False,
    )

    settings_language_preference = models.CharField(
        _("language preference"),
        max_length=2,
        default="EN",
        choices=(
            ("en", _("English")),
            ("de", _("German")),
        ),
    )

    may_use_ai = models.BooleanField(
        _("may use AI"),
        default=False,
    )

    hide_credits = models.BooleanField(
        _("hide credits"),
        default=False,
        # In the database too: a running old release that creates a profile
        # during the rollout does not know the column.
        db_default=False,
        help_text=_(
            "Don't name this user as the creator of anything on the site (\"Made "
            'by" on cards, a world\'s authors, a character\'s "by"). Ownership '
            "and permissions stay the same."
        ),
    )

    def __str__(self):
        return self.user.username

    def save(self, **kwargs):
        if not self.slug:
            unique_slugify(self, str(self.user.username))
        super().save(**kwargs)

    class Meta:
        verbose_name = _("Profile")
        verbose_name_plural = _("Profiles")

    def get_absolute_url(self):
        return reverse("portal:profile", kwargs={"slug": self.slug})

    def get_image_url(self, geometry="180", crop="center"):
        if self.image:
            return get_thumbnail(
                self.image, geometry, crop=self.get_image_crop(crop), quality=99
            ).url

        return static_thumbnail(
            "img/silhouette.png",
            geometry_string=geometry,
            crop=crop,
        )

    def get_backdrop_image_source(self):
        """The (object, image field) the backdrop shows; None for the stock
        header picture."""
        return (self, "backdrop_image") if self.backdrop_image else None

    def get_backdrop_image_url(self, geometry="1800", crop="center"):
        if self.backdrop_image:
            return get_thumbnail(
                self.backdrop_image,
                geometry,
                crop=self.get_image_crop(crop, "backdrop_image"),
                quality=99,
            ).url
        return static_thumbnail(
            "img/header-background.png",
            geometry_string=geometry,
            crop=crop,
        )

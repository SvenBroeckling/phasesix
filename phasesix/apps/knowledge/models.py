import hashlib
import secrets
from datetime import timedelta

from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

# Writing last_used_at on every request would also invalidate cachalot's
# cache of this table every time, so it is refreshed at most this often.
LAST_USED_RESOLUTION = timedelta(minutes=1)


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class AccessToken(models.Model):
    """The bearer token a user's own LLM sends to the MCP endpoint.

    Only the digest is stored; the token itself is shown once when issued.
    """

    PREFIX = "p6_"

    user = models.OneToOneField(
        "auth.User", verbose_name=_("user"), on_delete=models.CASCADE
    )
    digest = models.CharField(_("digest"), max_length=64, unique=True)
    prefix = models.CharField(_("prefix"), max_length=12)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    last_used_at = models.DateTimeField(_("last used at"), blank=True, null=True)

    class Meta:
        verbose_name = _("access token")
        verbose_name_plural = _("access tokens")

    def __str__(self):
        return f"{self.prefix}… ({self.user})"

    @classmethod
    def issue(cls, user):
        """A new token for ``user``; it replaces the old one."""
        token = cls.PREFIX + secrets.token_urlsafe(32)
        with transaction.atomic():
            cls.objects.filter(user=user).delete()
            cls.objects.create(user=user, digest=token_digest(token), prefix=token[:8])
        return token

    @classmethod
    def authenticate(cls, token):
        """The active user owning ``token``, or ``None``."""
        if not token:
            return None
        access_token = (
            cls.objects.select_related("user", "user__profile")
            .filter(digest=token_digest(token))
            .first()
        )
        if access_token is None or not access_token.user.is_active:
            return None
        now = timezone.now()
        last_used_at = access_token.last_used_at
        if last_used_at is None or now - last_used_at > LAST_USED_RESOLUTION:
            cls.objects.filter(pk=access_token.pk).update(last_used_at=now)
        return access_token.user

from django.apps import AppConfig
from django.core import checks
from django.utils.translation import gettext_lazy as _


class OidcConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.oidc"
    verbose_name = _("Log in with PhaseSix")

    def ready(self):
        checks.register(check_signing_key, checks.Tags.security, deploy=True)


def check_signing_key(app_configs, **kwargs):
    """Without a key the issuer signs no ID tokens and its JWKS is empty."""
    from oauth2_provider.settings import oauth2_settings

    if oauth2_settings.OIDC_RSA_PRIVATE_KEY:
        return []
    return [
        checks.Warning(
            "OIDC_RSA_PRIVATE_KEY is not set, so 'Log in with PhaseSix' cannot sign ID tokens.",
            hint="Generate one with: openssl genpkey -algorithm RSA "
            "-pkeyopt rsa_keygen_bits:4096",
            id="oidc.W001",
        )
    ]

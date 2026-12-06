from oauth2_provider.oauth2_validators import OAuth2Validator

from apps.oidc.redirects import is_allowed_redirect_uri
from apps.portal.templatetags.portal_extras import public_username


class PhaseSixOAuth2Validator(OAuth2Validator):
    """The claims of "Log in with PhaseSix".

    ``sub`` stays DOT's default, the user's primary key: it is the same for every
    client and every login, and Taflor keys its identities on (issuer, sub). The
    user model has no other stable id, and changing ``sub`` later would give every
    Taflor user a new identity.
    """

    def get_additional_claims(self):
        # Request-agnostic (callables), so the discovery document lists the claims.
        return {
            "preferred_username": lambda request: public_username(request.user),
            "name": lambda request: public_username(request.user),
            "email": lambda request: request.user.email,
            # PhaseSix keeps no verification state per address (addresses need not be
            # unique, admins create users), so no client may rely on it.
            "email_verified": lambda request: False,
        }

    def validate_redirect_uri(self, client_id, redirect_uri, request, *args, **kwargs):
        # Also for clients created in the admin: never redirect to plain http
        # outside the loopback addresses.
        return is_allowed_redirect_uri(redirect_uri) and super().validate_redirect_uri(
            client_id, redirect_uri, request, *args, **kwargs
        )

    def get_default_redirect_uri(self, client_id, request, *args, **kwargs):
        # oauthlib takes this one unchecked when the request names no redirect_uri.
        uri = super().get_default_redirect_uri(client_id, request, *args, **kwargs)
        return uri if uri and is_allowed_redirect_uri(uri) else None

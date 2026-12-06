from oauth2_provider.oauth2_validators import OAuth2Validator

from apps.oidc.redirects import is_allowed_redirect_uri
from apps.portal.templatetags.portal_extras import public_username


class PhaseSixOAuth2Validator(OAuth2Validator):
    """The claims of "Log in with PhaseSix".

    ``sub`` stays DOT's default, the user's primary key: it is the same for every
    client and every login, and Taflor keys its identities on (issuer, sub).
    """

    def get_additional_claims(self):
        # Request-agnostic (callables), so the discovery document lists the claims.
        return {
            "preferred_username": lambda request: public_username(request.user),
            "name": lambda request: public_username(request.user),
            "email": lambda request: request.user.email,
        }

    def validate_redirect_uri(self, client_id, redirect_uri, request, *args, **kwargs):
        # Also for clients created in the admin: never redirect to plain http
        # outside the loopback addresses.
        return is_allowed_redirect_uri(redirect_uri) and super().validate_redirect_uri(
            client_id, redirect_uri, request, *args, **kwargs
        )

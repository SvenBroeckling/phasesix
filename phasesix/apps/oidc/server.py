from oauthlib.oauth2.rfc6749.grant_types.authorization_code import (
    code_challenge_method_s256,
)
from oauthlib.openid import Server

S256_ONLY = {"S256": code_challenge_method_s256}


class PhaseSixServer(Server):
    """oauthlib's OpenID Connect server that accepts PKCE with S256 only.

    oauthlib treats a missing ``code_challenge_method`` as "plain". Limiting the
    grants' methods refuses both on the authorization request, before the consent
    page; DOT's COMPLIANT_BCP_RFC9700_PKCE_METHOD would refuse them only when the
    code is issued.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for grant in (self.auth_grant, self.openid_connect_auth.proxy_target):
            grant._code_challenge_methods = S256_ONLY

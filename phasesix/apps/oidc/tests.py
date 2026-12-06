import base64
import hashlib
import json
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from jwcrypto import jwk, jwt
from oauth2_provider.models import (
    AccessToken,
    Grant,
    RefreshToken,
    get_application_model,
)

from apps.oidc.redirects import is_allowed_redirect_uri

Application = get_application_model()

ISSUER = "https://phasesix.org"
REDIRECT_URI = "https://taflor.example/auth/oidc/phasesix/callback"


def generate_rsa_pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


RSA_PEM = generate_rsa_pem()


def pkce_pair():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@override_settings(
    OAUTH2_PROVIDER={
        **settings.OAUTH2_PROVIDER,
        "OIDC_ISS_ENDPOINT": ISSUER,
        "OIDC_RSA_PRIVATE_KEY": RSA_PEM,
        "ALWAYS_RELOAD_OAUTHLIB_CORE": True,
    }
)
class OidcTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("instance-admin", "admin@example.com")
        cls.player = User.objects.create_user(
            "player@example.com", "player@example.com"
        )

    def register_client(self, redirect_uris=REDIRECT_URI):
        """Registers a client through the self-service page, as its owner."""
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("oidc:client_create"),
            {"name": "Taflor at the Kornmarkt", "redirect_uris": redirect_uris},
        )
        self.assertRedirects(response, reverse("oidc:client_list"))
        return Application.objects.get(user=self.owner)

    def authorize_params(self, client, challenge, **overrides):
        params = {
            "response_type": "code",
            "client_id": client.client_id,
            "redirect_uri": REDIRECT_URI,
            "scope": "openid profile email",
            "state": "xyz",
            "nonce": "n-0S6",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        params.update(overrides)
        return {k: v for k, v in params.items() if v is not None}

    def get_code(self, client, user, challenge):
        """The player consents on the authorize page and gets back a code. A user
        who still holds a valid token of the client skips the consent page."""
        self.client.force_login(user)
        params = self.authorize_params(client, challenge)
        response = self.client.get(reverse("oauth2_provider:authorize"), params)
        if response.status_code == 200:
            response = self.client.post(
                reverse("oauth2_provider:authorize"), {**params, "allow": "on"}
            )
        self.assertEqual(response.status_code, 302)
        location = urlsplit(response["Location"])
        self.assertEqual(
            f"{location.scheme}://{location.netloc}{location.path}", REDIRECT_URI
        )
        query = parse_qs(location.query)
        self.assertEqual(query["state"], ["xyz"])
        self.assertEqual(query["iss"], [ISSUER])
        return query["code"][0]

    def exchange(self, client, code, verifier):
        self.client.logout()
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client.client_id,
        }
        if verifier is not None:
            data["code_verifier"] = verifier
        return self.client.post(reverse("oauth2_provider:token"), data)


class CodeFlowTest(OidcTestCase):
    def test_code_flow_with_pkce_gives_the_same_sub_on_every_login(self):
        client = self.register_client()
        self.assertEqual(client.client_type, Application.CLIENT_PUBLIC)
        self.assertEqual(client.algorithm, Application.RS256_ALGORITHM)
        self.assertFalse(client.skip_authorization)
        public_key = jwk.JWK.from_pem(RSA_PEM.encode())

        subs = []
        # The second login skips the consent page (REQUEST_APPROVAL_PROMPT "auto").
        for _login in range(2):
            verifier, challenge = pkce_pair()
            code = self.get_code(client, self.player, challenge)
            response = self.exchange(client, code, verifier)
            self.assertEqual(response.status_code, 200, response.content)
            tokens = response.json()

            id_token = jwt.JWT(
                jwt=tokens["id_token"],
                key=public_key,
                check_claims={"iss": ISSUER, "aud": client.client_id},
            )
            claims = json.loads(id_token.claims)
            self.assertEqual(claims["nonce"], "n-0S6")
            subs.append(claims["sub"])

            userinfo = self.client.get(
                reverse("oauth2_provider:user-info"),
                headers={"authorization": f"Bearer {tokens['access_token']}"},
            ).json()
            self.assertEqual(
                userinfo,
                {
                    "sub": claims["sub"],
                    # The e-mail-like username shows only its local part.
                    "preferred_username": "Player",
                    "name": "Player",
                    "email": "player@example.com",
                    "email_verified": False,
                },
            )
        self.assertEqual(subs, [str(self.player.pk)] * 2)

    def test_consent_page_labels_a_client_registered_by_a_user(self):
        client = self.register_client()
        _verifier, challenge = pkce_pair()
        self.client.force_login(self.player)
        response = self.client.get(
            reverse("oauth2_provider:authorize"),
            self.authorize_params(client, challenge),
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertEqual(response.context["application"], client)
        self.assertContains(response, "registered by a user, not verified")

        # A client of PhaseSix itself (created in the admin, no owner) has no label.
        client.user = None
        client.save()
        response = self.client.get(
            reverse("oauth2_provider:authorize"),
            self.authorize_params(client, challenge),
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertNotContains(response, "registered by a user, not verified")

    def test_authorize_refuses_requests_without_s256_or_with_a_wrong_redirect(self):
        client = self.register_client()
        # Even a client created in the admin may not redirect to plain http.
        http_client = Application.objects.create(
            name="Old instance",
            redirect_uris="http://taflor.example/callback",
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            algorithm=Application.RS256_ALGORITHM,
        )
        verifier, challenge = pkce_pair()
        self.client.force_login(self.player)
        error_redirects = {
            "plain PKCE": {
                "code_challenge": verifier,
                "code_challenge_method": "plain",
            },
            "no challenge method": {"code_challenge_method": None},
            "no PKCE": {"code_challenge": None, "code_challenge_method": None},
        }
        for label, overrides in error_redirects.items():
            with self.subTest(label):
                response = self.client.get(
                    reverse("oauth2_provider:authorize"),
                    self.authorize_params(client, challenge, **overrides),
                )
                self.assertEqual(response.status_code, 302)
                query = parse_qs(urlsplit(response["Location"]).query)
                self.assertNotIn("code", query)
                self.assertIn(
                    query["error"][0],
                    {"invalid_request", "unsupported_code_challenge_method"},
                )

        refused_redirects = {
            "unregistered redirect": (client, "https://evil.example/callback"),
            "non-https redirect": (http_client, "http://taflor.example/callback"),
            # Without redirect_uri the client's first URI would be used unchecked.
            "non-https default redirect": (http_client, None),
        }
        for label, (app, redirect_uri) in refused_redirects.items():
            with self.subTest(label):
                response = self.client.get(
                    reverse("oauth2_provider:authorize"),
                    self.authorize_params(app, challenge, redirect_uri=redirect_uri),
                )
                # Never sent back to the redirect URI: an error page instead.
                self.assertFalse(response.has_header("Location"))
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.context["error"])

    def test_token_refuses_a_missing_or_wrong_verifier(self):
        client = self.register_client()
        for label, verifier in {"missing": None, "wrong": pkce_pair()[0]}.items():
            with self.subTest(label):
                _right_verifier, challenge = pkce_pair()
                code = self.get_code(client, self.player, challenge)
                response = self.exchange(client, code, verifier)
                self.assertEqual(response.status_code, 400)
                self.assertNotIn("access_token", response.json())

    def test_discovery_names_the_one_issuer_and_s256_only(self):
        config = self.client.get("/.well-known/openid-configuration").json()
        self.assertEqual(config["issuer"], ISSUER)
        self.assertEqual(config["authorization_endpoint"], f"{ISSUER}/o/authorize/")
        self.assertEqual(config["jwks_uri"], f"{ISSUER}/o/.well-known/jwks.json")
        self.assertEqual(config["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(config["response_types_supported"], ["code"])
        self.assertEqual(config["token_endpoint_auth_methods_supported"], ["none"])
        self.assertEqual(
            set(config["scopes_supported"]), {"openid", "profile", "email"}
        )


class ClientPagesTest(OidcTestCase):
    def test_redirect_uris_must_be_https_or_loopback(self):
        cases = {
            "https://taflor.example/callback": True,
            "https://taflor.example:8443/cb?instance=1": True,
            "http://127.0.0.1:8123/callback": True,
            "http://[::1]/callback": True,
            "http://localhost:8000/callback": True,
            "http://taflor.example/callback": False,
            "http://localhost.evil.example/callback": False,
            "https://taflor.example/callback#fragment": False,
            "https://user:pw@taflor.example/callback": False,
            "https:///callback": False,
            "ftp://taflor.example/callback": False,
            "javascript:alert(1)": False,
            "taflor.example/callback": False,
        }
        for uri, allowed in cases.items():
            with self.subTest(uri):
                self.assertEqual(is_allowed_redirect_uri(uri), allowed)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("oidc:client_create"),
            {
                "name": "Mixed",
                "redirect_uris": "https://ok.example/cb\nhttp://bad.example/cb",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("redirect_uris", response.context["form"].errors)
        self.assertFalse(Application.objects.exists())

    def test_users_see_and_delete_only_their_own_clients(self):
        own = self.register_client(
            "https://taflor.example/callback\nhttp://127.0.0.1:8000/callback"
        )
        self.assertEqual(
            own.redirect_uris,
            "https://taflor.example/callback http://127.0.0.1:8000/callback",
        )
        response = self.client.get(reverse("oidc:client_list"))
        self.assertEqual(list(response.context["clients"]), [own])

        self.client.force_login(self.player)
        response = self.client.get(reverse("oidc:client_list"))
        self.assertEqual(list(response.context["clients"]), [])
        response = self.client.post(reverse("oidc:client_delete", args=[own.pk]))
        self.assertEqual(response.status_code, 404)

        self.client.force_login(self.owner)
        response = self.client.post(reverse("oidc:client_delete", args=[own.pk]))
        self.assertRedirects(response, reverse("oidc:client_list"))
        self.assertFalse(Application.objects.exists())

    def test_client_pages_need_a_login(self):
        response = self.client.get(reverse("oidc:client_list"))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('oidc:client_list')}",
            fetch_redirect_response=False,
        )


class AdminTest(OidcTestCase):
    def test_unfold_admins_keep_the_tokens_masked(self):
        client = self.register_client()
        expires = timezone.now() + timedelta(hours=1)
        secret = secrets.token_urlsafe(32)
        access = AccessToken.objects.create(
            user=self.player, application=client, token=f"a{secret}", expires=expires
        )
        refresh = RefreshToken.objects.create(
            user=self.player,
            application=client,
            token=f"r{secret}",
            access_token=access,
        )
        grant = Grant.objects.create(
            user=self.player,
            application=client,
            code=f"g{secret}",
            expires=expires,
            redirect_uri=REDIRECT_URI,
        )
        self.client.force_login(
            User.objects.create_superuser("oidc-admin", "oidc-admin@example.com")
        )
        for obj in (access, refresh, grant):
            name = obj._meta.model_name
            with self.subTest(model=name):
                for url in (
                    reverse(f"admin:oauth2_provider_{name}_changelist"),
                    reverse(f"admin:oauth2_provider_{name}_change", args=[obj.pk]),
                ):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertNotContains(response, secret)

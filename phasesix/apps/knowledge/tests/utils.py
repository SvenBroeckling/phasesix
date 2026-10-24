import io
import json

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image

from apps.knowledge.models import AccessToken

MCP_URL = "/llm/mcp"


def create_user(username, may_use_ai=True, **kwargs):
    user = User.objects.create_user(username, f"{username}@example.com", **kwargs)
    user.profile.may_use_ai = may_use_ai
    user.profile.save()
    return user


def create_campaign(name, gm, players=()):
    """A campaign run by ``gm`` with one player character per player."""
    from apps.armory.models import CurrencyMap
    from apps.campaigns.models import Campaign
    from apps.characters.models import Character, Pronoun
    from apps.rules.models import Extension, Lineage

    currency = CurrencyMap.objects.create(name="Coins")
    campaign = Campaign.objects.create(
        name=name,
        created_by=gm,
        world_extension=Extension.objects.create(
            name_de=f"{name} world", identifier=f"{name}-world", type="w"
        ),
        epoch_extension=Extension.objects.create(
            name_de=f"{name} epoch", identifier=f"{name}-epoch", type="e"
        ),
        currency_map=currency,
    )
    pronoun = Pronoun.objects.create(
        nominative_de="they",
        dative_de="them",
        possessive_de="their",
        copula_verb_de="are",
    )
    lineage = Lineage.objects.create(name_de="Human")
    for player in players:
        Character.objects.create(
            name=f"{player.username}'s character",
            created_by=player,
            campaign=campaign,
            lineage=lineage,
            pronoun=pronoun,
            currency_map=currency,
        )
    return campaign


def create_plot(name, created_by, campaign=None, extensions_from=None):
    """A plot of ``campaign``, or a master plot using ``extensions_from``'s."""
    from apps.plots.models import Plot

    source = campaign or extensions_from
    return Plot.objects.create(
        name=name,
        player_abstract="",
        gm_description="",
        epoch_extension=source.epoch_extension,
        world_extension=source.world_extension,
        created_by=created_by,
        campaign=campaign,
    )


def image_bytes(format="PNG", size=(2, 2)):
    """A tiny image in ``format`` (PNG, JPEG, WEBP or GIF)."""
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 40, 40)).save(buffer, format=format)
    return buffer.getvalue()


class KnowledgeTestCase(TestCase):
    """A user with ``may_use_ai`` and a token, and helpers to call the endpoint.

    ``rpc``, ``call``, ``mirror`` and ``upload`` send ``self.token`` unless
    given another.
    """

    @classmethod
    def setUpTestData(cls):
        cls.user = create_user("reader")
        cls.token = AccessToken.issue(cls.user)

    def setUp(self):
        # The rate limit counts in the cache, which outlives a test.
        cache.clear()

    def auth(self, token=None):
        return {"Authorization": f"Bearer {token or self.token}"}

    def post_rpc(self, message, token=None):
        return self.client.post(
            MCP_URL,
            json.dumps(message),
            content_type="application/json",
            headers=self.auth(token),
        )

    def rpc(self, method, token=None, **params):
        """The JSON-RPC response body of ``method`` called with ``params``."""
        response = self.post_rpc(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, token
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def call(self, tool, token=None, expect_error=False, **arguments):
        """The text of a tool result; fails unless ``isError`` is ``expect_error``."""
        body = self.rpc("tools/call", token, name=tool, arguments=arguments)
        result = body["result"]
        text = result["content"][0]["text"]
        self.assertEqual(result["isError"], expect_error, text)
        return text

    def mirror(self, path, token=None, headers=None):
        """The response of ``GET /llm/<path>``."""
        return self.client.get(
            f"/llm/{path.lstrip('/')}", headers={**self.auth(token), **(headers or {})}
        )

    def upload(self, path, data=None, token=None, multipart=False, **options):
        """The response of ``PUT /llm/<path>`` with ``data`` as the raw body.

        ``options`` (slot, caption, ...) go into the query string; with
        ``multipart`` it is a ``POST`` of the form field ``file`` instead.
        ``data`` defaults to a tiny PNG.
        """
        data = image_bytes() if data is None else data
        url = f"/llm/{path.lstrip('/')}"
        if multipart:
            file = SimpleUploadedFile(options.pop("filename", "image.png"), data)
            return self.client.post(
                url, {"file": file, **options}, headers=self.auth(token)
            )
        return self.client.put(
            url,
            data,
            content_type="image/png",
            query_params=options,
            headers=self.auth(token),
        )

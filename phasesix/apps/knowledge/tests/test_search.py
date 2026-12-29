"""The site search for LLMs: the token's user sees exactly what the site shows
them, own content first, in the search tool and in GET /llm/search."""

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.campaigns.models import Campaign
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import KnowledgeTestCase, create_campaign, create_user
from apps.magic.models import BaseSpell, SpellType, SpellVariant
from apps.rulebook.models import Book, WorldBook
from apps.rules.models import Attribute, Extension
from apps.search.service import rebuild
from apps.worlds.models import WikiPage, World

SEARCH_URL = "/llm/search"


class LlmSearchTests(KnowledgeTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner = create_user("owner")
        cls.owner_token = AccessToken.issue(cls.owner)
        core = Extension.objects.create(
            name_de="Kern", identifier="core", is_mandatory=True
        )
        world = World.objects.create(name_de="Welt", slug="welt", is_core=True)
        hidden_extension = Extension.objects.create(
            name_de="Geheim", identifier="geheim", type="w"
        )
        hidden = World.objects.create(
            name_de="Geheim",
            slug="geheim",
            extension=hidden_extension,
            created_by=cls.owner,
        )
        WikiPage.objects.create(
            name_de="Drachenhort", slug="drachenhort", world=world, text_de="Gold."
        )
        WikiPage.objects.create(
            name_de="Drachenversteck", slug="drachenversteck", world=hidden
        )
        BaseSpell.objects.create(
            name_de="Drachenatem",
            rules_de="Feuer.",
            type=SpellType.objects.create(
                name_de="Hexerei",
                reference_attribute=Attribute.objects.create(
                    name_de="Geist", identifier="mind", kind="per"
                ),
            ),
            variant=SpellVariant.objects.create(name_de="Angriff"),
            spell_point_cost=1,
        ).extensions.add(core)
        campaign = create_campaign("Drachenrunde", cls.owner, players=[cls.owner])
        campaign.visibility = Campaign.Visibility.PARTICIPANTS
        campaign.save()
        # A public player character of a participants-only campaign, in the
        # owner's private world.
        character = campaign.character_set.get()
        character.name = "Drachenreiter"
        character.slug = "drachenreiter"
        character.save()
        character.extensions.add(hidden_extension)
        rebuild()

    def search(self, token=None, **params):
        return self.client.get(SEARCH_URL, params, headers=self.auth(token))

    def test_needs_a_token_of_a_user_with_llm_access(self):
        self.assertEqual(self.client.get(SEARCH_URL, {"q": "drach"}).status_code, 401)
        no_ai = AccessToken.issue(create_user("no-ai", may_use_ai=False))
        self.assertEqual(self.search(no_ai, q="drach").status_code, 403)
        self.assertEqual(self.search(q=" ").status_code, 400)

    def test_finds_what_the_tokens_user_may_see_own_content_first(self):
        for token, expected in [
            (
                self.token,
                {
                    ("wiki", "Drachenhort", "/worlds/welt/wiki/drachenhort.md", "welt"),
                    ("spell", "Drachenatem", None, None),
                    # Public, but its private world stays unnamed.
                    (
                        "character",
                        "Drachenreiter",
                        "/characters/drachenreiter.md",
                        None,
                    ),
                },
            ),
            (
                self.owner_token,
                {
                    ("wiki", "Drachenhort", "/worlds/welt/wiki/drachenhort.md", "welt"),
                    ("spell", "Drachenatem", None, None),
                    (
                        "character",
                        "Drachenreiter",
                        "/characters/drachenreiter.md",
                        "geheim",
                    ),
                    (
                        "wiki",
                        "Drachenversteck",
                        "/worlds/geheim/wiki/drachenversteck.md",
                        "geheim",
                    ),
                    ("campaign", "Drachenrunde", "/campaigns/drachenrunde.md", None),
                },
            ),
        ]:
            with self.subTest(token=token[:6]):
                payload = self.search(token, q="drach", lang="de").json()
                found = {
                    (hit["type"], hit["title"], hit["path"], hit["world"])
                    for hit in payload["results"]
                }
                self.assertEqual(found, expected)
                self.assertEqual(payload["total"], len(expected))
                facet_worlds = {facet["world"] for facet in payload["facets"]["worlds"]}
                self.assertEqual(
                    facet_worlds, {world for *_, world in expected} - {None}
                )
                # Own content first.
                own = [hit["is_own"] for hit in payload["results"]]
                self.assertEqual(own, sorted(own, reverse=True))

        spell = self.search(q="drachenatem").json()["results"][0]
        self.assertTrue(spell["url"].startswith("http"), spell["url"])

    def test_filters_page_and_reject_unknown_values(self):
        payload = self.search(q="drach", type="wiki,spell", limit=1).json()
        self.assertEqual(len(payload["results"]), 1)
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["next"], "1")
        rest = self.search(q="drach", type="wiki,spell", limit=1, cursor=1).json()
        self.assertIsNone(rest["next"])
        self.assertEqual(
            {payload["results"][0]["title"], rest["results"][0]["title"]},
            {"Drachenhort", "Drachenatem"},
        )
        self.assertEqual(self.search(q="drach", type="dragon").status_code, 400)
        # A private world is unknown to who may not view it.
        self.assertEqual(self.search(q="drach", world="geheim").status_code, 404)
        payload = self.search(self.owner_token, q="drach", world="geheim").json()
        self.assertEqual(
            {hit["title"] for hit in payload["results"]},
            {"Drachenversteck", "Drachenreiter"},
        )

    def test_search_tool_lists_documents_and_web_pages_below_a_path(self):
        text = self.call("search", query="drach", lang="de")
        self.assertIn("(/worlds/welt/wiki/drachenhort.md)", text)
        self.assertIn("/magic/spell/detail/", text)
        self.assertIn("web page", text)
        self.assertNotIn("drachenversteck", text)

        text = self.call("search", query="drach", path="/worlds/welt", lang="de")
        self.assertIn("(/worlds/welt/wiki/drachenhort.md)", text)
        self.assertNotIn("/magic/", text)
        self.assertNotIn("drachenreiter", text)
        self.assertIn(
            "No matches.", self.call("search", query="drach", path="/worlds/geheim")
        )
        self.assertIn(
            "drachenversteck",
            self.call(
                "search", token=self.owner_token, query="drach", path="/worlds/geheim"
            ),
        )

        response = self.client.get(
            "/llm/search.md", {"q": "drach", "path": "/worlds"}, headers=self.auth()
        )
        self.assertEqual(response["Content-Type"], "text/markdown; charset=utf-8")
        self.assertContains(response, "(/llm/worlds/welt/wiki/drachenhort.md)")

    @override_settings(ALLOWED_HOSTS=["testserver", "welt.test"])
    def test_rules_come_from_the_book_of_the_domain_with_an_absolute_address(self):
        world = World.objects.get(slug="welt")
        world.dns_domain_name = "welt.test"
        world.save()
        default = World.objects.create(name_de="P6", slug="p6", is_default=True)
        book = Book.objects.create(name_de="Regelwerk")
        for owner, title in ((default, "Basilisk"), (world, "Lindwurm")):
            with self.captureOnCommitCallbacks(execute=True):
                WorldBook.objects.create(world=owner, book=book).store_online_pdf(
                    "de",
                    SimpleUploadedFile(f"{title}.pdf", b"%PDF"),
                    "0" * 64,
                    [
                        {
                            "level": 1,
                            "path": [title],
                            "title": title,
                            "pdf_page": 7,
                            "printed_page": "5",
                            "text": "Versteinerung.",
                        }
                    ],
                )
        for host, title in (("testserver", "Basilisk"), ("welt.test", "Lindwurm")):
            with self.subTest(host=host):
                params = {"q": "versteinerung", "lang": "de"}
                headers = {**self.auth(), "host": host}
                (hit,) = self.client.get(SEARCH_URL, params, headers=headers).json()[
                    "results"
                ]
                self.assertEqual((hit["title"], hit["context"]), (title, "Seite 5"))
                self.assertRegex(hit["url"], rf"^https?://.*{title}.*\.pdf#page=7$")
                text = self.client.get(
                    f"{SEARCH_URL}.md", params, headers=headers
                ).content.decode()
                self.assertIn(hit["url"], text)
                with patch.object(self, "auth", return_value=headers):
                    text = self.call("search", query="versteinerung", lang="de")
                self.assertIn(hit["url"], text)

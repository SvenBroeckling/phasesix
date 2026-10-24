from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterNote
from apps.knowledge.docs import Context
from apps.knowledge.kinds.data import CharacterDoc
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
)
from apps.plots.models import PlotElement
from apps.rules.models import Attribute, Extension, Foe, FoeType, Skill
from apps.worlds.models import World


class DataTestCase(KnowledgeTestCase):
    """``self.user`` plays in a campaign of ``gm`` with a plot NPC; ``outsider``
    plays in a participants-only campaign of their own."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.gm = create_user("gm")
        cls.gm_token = AccessToken.issue(cls.gm)
        cls.outsider = create_user("outsider")
        cls.outsider_token = AccessToken.issue(cls.outsider)
        cls.campaign = create_campaign("Ashes", cls.gm, players=[cls.user])
        cls.pc = cls.campaign.character_set.get()
        cls.plot = create_plot("Ashes plot", cls.gm, campaign=cls.campaign)
        cls.npc = Character.objects.create(
            name="Villain",
            plot=cls.plot,
            lineage=cls.pc.lineage,
            pronoun=cls.pc.pronoun,
            currency_map=cls.pc.currency_map,
        )
        cls.other_campaign = create_campaign(
            "Secret", cls.outsider, players=[cls.outsider]
        )
        cls.other_campaign.visibility = Campaign.Visibility.PARTICIPANTS
        cls.other_campaign.save()
        cls.other_pc = cls.other_campaign.character_set.get()
        cls.admin = create_user("admin", is_superuser=True, is_staff=True)
        cls.admin_token = AccessToken.issue(cls.admin)

    @classmethod
    def character(cls, name, **kwargs):
        """A character of ``self.user`` without a campaign."""
        return Character.objects.create(
            name=name,
            created_by=cls.user,
            lineage=cls.pc.lineage,
            pronoun=cls.pc.pronoun,
            currency_map=cls.pc.currency_map,
            **kwargs,
        )


class CharacterTest(DataTestCase):
    def test_index_lists_own_campaign_characters_and_editable_plot_npcs(self):
        player = self.call("read", path="/characters/index.md")
        self.assertIn(f"/characters/{self.pc.slug}.md", player)
        self.assertNotIn(self.npc.slug, player)
        self.assertNotIn(self.other_pc.slug, player)

        gm = self.call("read", token=self.gm_token, path="/characters/index.md")
        self.assertIn(f"/characters/{self.pc.slug}.md", gm)
        self.assertIn(f"/characters/{self.npc.slug}.md", gm)

    def test_read_shows_frontmatter_values_and_notes(self):
        self.pc.characternote_set.create(subject="Debts", text="Owes the guild.")
        text = self.call("read", path=f"/characters/{self.pc.slug}")
        self.assertIn('type: "character"', text)
        self.assertIn(f'campaign: "/campaigns/{self.campaign.slug}.md"', text)
        self.assertIn("is_npc: false", text)
        self.assertIn('"name": ', text)
        self.assertIn("* Health: ", text)
        self.assertIn("Owes the guild.", text)

    def test_read_has_lang_and_describes_the_character(self):
        loner = self.character("Loner")
        text = self.call("read", path=f"/characters/{loner.slug}.md", lang="en")
        self.assertIn('lang: "en"', text)
        self.assertIn('description: "Human player character"', text)
        text = self.call("read", path=f"/characters/{self.pc.slug}.md", lang="en")
        self.assertIn('description: "Human player character in Ashes"', text)

    def test_campaign_is_linked_only_when_readable(self):
        text = self.call("read", path=f"/characters/{self.other_pc.slug}.md")
        self.assertIn('campaign: "Secret"', text)
        self.assertNotIn("/campaigns/", text)

    def test_query_count_does_not_grow_with_skills(self):
        strength = Attribute.objects.create(
            name_de="Stärke", identifier="strength", kind="p"
        )
        core = Extension.objects.create(
            name_de="Core", identifier="core", type="x", is_mandatory=True
        )
        self.pc.characterattribute_set.create(attribute=strength)

        def add_skill(name):
            skill = Skill.objects.create(
                name_de=name,
                kind="p",
                reference_attribute_1=strength,
                reference_attribute_2=strength,
            )
            skill.extensions.add(core)
            self.pc.characterskill_set.create(skill=skill)

        def queries():
            doc = CharacterDoc(Context(self.user, "en"), slug=self.pc.slug)
            with CaptureQueriesContext(connection) as captured:
                doc.read()
            return len(captured)

        add_skill("Klettern")
        one_skill = queries()
        for name in ("Schwimmen", "Reiten", "Schleichen", "Feilschen"):
            add_skill(name)
        self.assertEqual(queries(), one_skill)
        self.assertLess(one_skill, 30)

    def test_read_lists_attributes_and_skills(self):
        strength = Attribute.objects.create(
            name_en="Strength", name_de="Stärke", identifier="strength", kind="p"
        )
        climbing = Skill.objects.create(
            name_en="Climbing",
            name_de="Klettern",
            kind="p",
            reference_attribute_1=strength,
            reference_attribute_2=strength,
        )
        climbing.extensions.add(
            Extension.objects.create(
                name_de="Core", identifier="core", type="x", is_mandatory=True
            )
        )
        self.pc.characterattribute_set.create(attribute=strength, modifier=2)
        self.pc.characterskill_set.create(skill=climbing)
        text = self.call("read", path=f"/characters/{self.pc.slug}.md", lang="en")
        self.assertIn("* Attributes: Strength 3\n* Skills: Climbing 3\n", text)

    def test_plot_npc_needs_may_view_sheet(self):
        path = f"/characters/{self.npc.slug}.md"
        self.call("read", expect_error=True, path=path)
        self.assertEqual(self.mirror(path).status_code, 403)
        text = self.call("read", token=self.gm_token, path=path)
        self.assertIn("is_npc: true", text)
        self.assertIn(f'plot: "/plots/{self.plot.pk}.md"', text)

    def test_owner_writes_name_and_description(self):
        path = self.call(
            "write",
            path=f"/characters/{self.pc.slug}.md",
            fields={"name": "Renamed", "description": "Tall."},
        )
        self.assertEqual(path, f"Saved /characters/{self.pc.slug}.md")
        self.pc.refresh_from_db()
        self.assertEqual((self.pc.name, self.pc.description), ("Renamed", "Tall."))

    def test_game_values_are_not_writable(self):
        for field in ("health", "arcana", "reputation", "lineage", "campaign"):
            text = self.call(
                "write",
                expect_error=True,
                path=f"/characters/{self.pc.slug}.md",
                fields={field: 1},
            )
            self.assertIn(f"unknown field '{field}'", text)
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.health, 6)

    def test_others_may_not_write(self):
        self.call(
            "write",
            token=self.outsider_token,
            expect_error=True,
            path=f"/characters/{self.pc.slug}.md",
            fields={"name": "Hijacked"},
        )
        self.pc.refresh_from_db()
        self.assertNotEqual(self.pc.name, "Hijacked")


class NoteTest(DataTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.public = cls.pc.characternote_set.create(subject="Open", text="Known.")
        cls.private = cls.pc.characternote_set.create(
            subject="Hidden", text="Secret plan.", is_private=True
        )

    def test_private_notes_only_for_editors(self):
        notes = f"/characters/{self.pc.slug}/notes/index.md"
        own = self.call("read", path=notes)
        self.assertIn("Secret plan.", own)
        self.assertIn(
            "Secret plan.", self.call("read", path=f"/characters/{self.pc.slug}")
        )

        for path in (notes, f"/characters/{self.pc.slug}.md"):
            text = self.call("read", token=self.outsider_token, path=path)
            self.assertIn("Known.", text)
            self.assertNotIn("Secret plan.", text)
        private = f"/characters/{self.pc.slug}/notes/{self.private.pk}.md"
        self.call("read", token=self.outsider_token, expect_error=True, path=private)
        self.assertIn(
            "Secret plan.", self.call("read", token=self.gm_token, path=private)
        )

    def test_create_update_and_delete(self):
        path = self.call(
            "write",
            path=f"/characters/{self.pc.slug}/notes/",
            fields={"subject": "New", "text": "Fresh.", "is_private": True},
        ).removeprefix("Saved ")
        note = self.pc.characternote_set.get(subject="New")
        self.assertEqual(path, f"/characters/{self.pc.slug}/notes/{note.pk}.md")
        self.assertTrue(note.is_private)

        self.call("write", path=path, fields={"text": "Changed."})
        note.refresh_from_db()
        self.assertEqual(note.text, "Changed.")

        self.call("delete", path=path)
        self.assertFalse(CharacterNote.objects.filter(pk=note.pk).exists())

    def test_create_needs_text(self):
        self.call(
            "write",
            expect_error=True,
            path=f"/characters/{self.pc.slug}/notes/",
            fields={"subject": "Empty"},
        )
        self.assertFalse(self.pc.characternote_set.filter(subject="Empty").exists())

    def test_others_may_not_change_notes(self):
        notes = f"/characters/{self.pc.slug}/notes/"
        public = f"{notes}{self.public.pk}.md"
        self.call(
            "write",
            token=self.outsider_token,
            expect_error=True,
            path=notes,
            fields={"text": "Spam"},
        )
        self.call(
            "write",
            token=self.outsider_token,
            expect_error=True,
            path=public,
            fields={"text": "Spam"},
        )
        self.call("delete", token=self.outsider_token, expect_error=True, path=public)
        self.public.refresh_from_db()
        self.assertEqual(self.public.text, "Known.")


class FoeTest(DataTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        beast = FoeType.objects.create(name_de="Bestie", name_en="Beast")
        cls.core = Foe.objects.create(
            name_en="Wolf", name_de="Wolf", slug="wolf", type=beast, health=7
        )
        cls.campaign_brew = Foe.objects.create(
            name_de="Aschehund",
            slug="ash-hound",
            type=beast,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
        )
        cls.secret_brew = Foe.objects.create(
            name_de="Schattenhund",
            slug="shadow-hound",
            type=beast,
            is_homebrew=True,
            homebrew_campaign=cls.other_campaign,
        )
        cls.own_brew = Foe.objects.create(
            name_de="Eigenhund",
            slug="own-hound",
            type=beast,
            is_homebrew=True,
            created_by=cls.user,
        )

    def test_core_foe_shows_read_only_values(self):
        text = self.call("read", path="/foes/wolf.md", lang="en")
        self.assertIn('type: "foe"', text)
        self.assertIn('foe_type: "Beast"', text)
        self.assertIn("editable: false", text)
        self.assertIn("* health: 7", text)

    def test_homebrew_scope(self):
        self.call("read", path="/foes/ash-hound.md")
        self.call("read", path="/foes/own-hound.md")
        self.call("read", expect_error=True, path="/foes/shadow-hound.md")
        self.call("read", token=self.outsider_token, path="/foes/shadow-hound.md")

    def test_homebrew_foe_shown_in_a_campaign_plot(self):
        path = "/foes/shadow-hound.md"
        kennel = PlotElement.objects.create(
            plot=self.plot, name="Kennel", is_visible=True
        )
        kennel.foes.add(self.secret_brew)
        self.call("read", token=self.gm_token, path=path)
        self.call("read", expect_error=True, path=path)
        kennel.plotelementfoe_set.update(is_visible=True)
        self.call("read", path=path)
        self.call("read", token=self.admin_token, expect_error=True, path=path)

    def test_foes_are_read_only(self):
        self.call(
            "write", expect_error=True, path="/foes/wolf.md", fields={"health": 1}
        )
        self.core.refresh_from_db()
        self.assertEqual(self.core.health, 7)


class CampaignTest(DataTestCase):
    def test_index_lists_participated_campaigns_by_role(self):
        player = self.call("read", path="/campaigns/index.md")
        self.assertIn(f"/campaigns/{self.campaign.slug}.md", player)
        self.assertNotIn(self.other_campaign.slug, player)
        gm = self.call("read", token=self.gm_token, path="/campaigns/index.md")
        self.assertIn("## Game master\n\n* [Ashes]", gm)

    def test_read_shows_role_plot_and_characters(self):
        path = f"/campaigns/{self.campaign.slug}.md"
        player = self.call("read", path=path)
        self.assertIn('role: "player"', player)
        self.assertIn(f'plot: "/plots/{self.plot.pk}.md"', player)
        self.assertIn(f'characters: ["/characters/{self.pc.slug}.md"]', player)
        self.assertIn("fields: {}", player)
        self.assertIn('role: "gm"', self.call("read", token=self.gm_token, path=path))

    def test_plot_is_linked_only_for_its_readers(self):
        path = f"/campaigns/{self.campaign.slug}.md"
        # A superuser may view the public campaign but takes no part in its plot,
        # so they get neither a link nor the plot's title.
        admin = self.call("read", token=self.admin_token, path=path)
        self.assertNotIn("plot:", admin)
        self.assertNotIn("Ashes plot", admin)
        self.assertIn(f'plot: "/plots/{self.plot.pk}.md"', self.call("read", path=path))

    def test_world_is_linked_only_when_readable(self):
        world = World.objects.create(
            name_de="Aschewelt",
            brand_name_de="Aschewelt",
            slug="ash-world",
            extension=self.campaign.world_extension,
            is_active=False,
        )
        path = f"/campaigns/{self.campaign.slug}.md"
        self.assertNotIn("world:", self.call("read", path=path))
        admin = self.call("read", token=self.admin_token, path=path)
        self.assertIn('world: "/worlds/ash-world.md"', admin)
        world.is_active = True
        world.save()
        self.assertIn('world: "/worlds/ash-world.md"', self.call("read", path=path))

    def test_participants_only_campaign_is_hidden_from_others(self):
        path = f"/campaigns/{self.other_campaign.slug}.md"
        self.call("read", expect_error=True, path=path)
        self.assertEqual(self.mirror(path).status_code, 403)

    def test_only_the_game_master_writes(self):
        path = f"/campaigns/{self.campaign.slug}.md"
        self.call("write", expect_error=True, path=path, fields={"name": "Mine"})
        self.call(
            "write",
            token=self.gm_token,
            path=path,
            fields={"name": "Embers", "abstract": "A new start."},
        )
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.name, "Embers")
        self.assertEqual(self.campaign.abstract, "A new start.")
        self.call(
            "write",
            token=self.gm_token,
            expect_error=True,
            path=path,
            fields={"seed_money": 0},
        )


class SearchTest(DataTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        beast = FoeType.objects.create(name_de="Bestie")
        Foe.objects.create(
            name_de="Geheimbiest",
            slug="secret-beast",
            type=beast,
            is_homebrew=True,
            homebrew_campaign=cls.other_campaign,
        )

    def test_search_finds_only_readable_documents(self):
        text = self.call("search", query="villain")
        self.assertNotIn(f"/characters/{self.npc.slug}.md", text)
        gm = self.call("search", token=self.gm_token, query="villain")
        self.assertIn(f"/characters/{self.npc.slug}.md", gm)

        self.assertNotIn("/foes/secret-beast.md", self.call("search", query="geheim"))
        self.assertNotIn(
            f"/campaigns/{self.other_campaign.slug}.md",
            self.call("search", query="secret"),
        )
        self.assertIn(
            "/foes/secret-beast.md",
            self.call("search", token=self.outsider_token, query="geheim"),
        )

    def test_name_matches_come_before_text_matches(self):
        self.character("Fears nothing", description="Afraid of a dragon.")
        self.character("Old Dragon")
        self.character("Dragonslayer")
        text = self.call("search", query="dragon")
        positions = [
            text.index(f"/characters/{slug}.md")
            for slug in ("dragonslayer", "old-dragon", "fears-nothing")
        ]
        self.assertEqual(positions, sorted(positions))

    def test_search_is_limited_to_the_path(self):
        text = self.call("search", query="ashes", path="/campaigns/")
        self.assertIn(f"/campaigns/{self.campaign.slug}.md", text)
        self.assertNotIn("/characters/", text)

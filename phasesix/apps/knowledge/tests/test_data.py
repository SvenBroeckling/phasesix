import base64

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterNote
from apps.knowledge.docs import Context, image_url
from apps.knowledge.kinds.data import CharacterDoc
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
    image_bytes,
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

        # A plot NPC needs may_view_sheet.
        npc = f"/characters/{self.npc.slug}.md"
        self.call("read", expect_error=True, path=npc)
        self.assertEqual(self.mirror(npc).status_code, 403)
        self.assertIn("is_npc: true", self.call("read", token=self.gm_token, path=npc))

    def test_campaign_is_named_only_when_readable(self):
        text = self.call("read", path=f"/characters/{self.other_pc.slug}.md")
        self.assertNotIn("Secret", text)
        self.assertNotIn("/campaigns/", text)

    def test_read_lists_attributes_and_skills(self):
        strength = Attribute.objects.create(
            name_en="Strength", name_de="Stärke", identifier="strength", kind="p"
        )
        climbing = Skill.objects.create(
            name_en="Climbing",
            name_de="Klettern",
            kind="p",
            reference_attribute_1=strength,
        )
        core = Extension.objects.create(
            name_de="Core", identifier="core", type="x", is_mandatory=True
        )
        climbing.extensions.add(core)
        self.pc.characterattribute_set.create(attribute=strength, modifier=2)
        self.pc.characterskill_set.create(skill=climbing)
        text = self.call("read", path=f"/characters/{self.pc.slug}.md", lang="en")
        self.assertIn("* Attributes: Strength 3\n* Skills: Climbing 3\n", text)
        self.assertIn('description: "Human player character in Ashes"', text)

        # Broken gear (0 % condition) is named so, its protection is gone.
        from apps.armory.models import (
            ProtectionType,
            RiotGear,
            RiotGearProtection,
            RiotGearType,
            Weapon,
            WeaponType,
        )

        knife = self.pc.characterweapon_set.create(
            weapon=Weapon.objects.create(
                name_en="Knife",
                type=WeaponType.objects.create(name_de="Blades"),
                weight=1,
                price=1,
            ),
            condition=0,
        )
        vest = self.pc.characterriotgear_set.create(
            riot_gear=RiotGear.objects.create(
                name_en="Vest",
                type=RiotGearType.objects.create(name_de="Vests"),
                weight=1,
                price=1,
            ),
            condition=0,
        )
        RiotGearProtection.objects.create(
            riot_gear=vest.riot_gear,
            protection_type=ProtectionType.objects.create(name_en="Ballistic"),
            value=2,
        )
        text = self.call("read", path=f"/characters/{self.pc.slug}.md", lang="en")
        self.assertIn("* Weapons: Knife (broken)\n", text)
        self.assertIn("* Armor: Vest (equipped) (broken)\n", text)
        self.assertNotIn("Ballistic", text)
        knife.delete()
        vest.delete()

        def queries():
            doc = CharacterDoc(Context(self.user, "en"), slug=self.pc.slug)
            with CaptureQueriesContext(connection) as captured:
                doc.read()
            return len(captured)

        one_skill = queries()
        for name in ("Schwimmen", "Reiten", "Schleichen", "Feilschen"):
            skill = Skill.objects.create(
                name_de=name,
                kind="p",
                reference_attribute_1=strength,
            )
            skill.extensions.add(core)
            self.pc.characterskill_set.create(skill=skill)
        self.assertEqual(queries(), one_skill)
        self.assertLess(one_skill, 30)

    def test_owner_writes_size_weight_and_date_of_birth(self):
        path = f"/characters/{self.pc.slug}.md"
        fields = {"size": 181, "weight": 77, "date_of_birth": "3rd of Frost"}
        self.call("write", path=path, fields=fields)
        self.pc.refresh_from_db()
        self.assertEqual((self.pc.size, self.pc.weight), (181, 77))
        self.assertEqual(self.pc.date_of_birth, "3rd of Frost")
        text = self.call("read", path=path)
        self.assertIn("size: 181", text)
        self.assertIn("weight: 77", text)
        self.assertIn('date_of_birth: "3rd of Frost"', text)
        self.assertIn('"size": "Height in cm, 1 to 1000, or null."', text)

        for fields, message in (
            ({"size": 0}, "size: must be from 1 to 1000"),
            ({"weight": 10001}, "weight: must be from 1 to 10000"),
            ({"size": "tall"}, "size"),
            ({"date_of_birth": "x" * 41}, "date_of_birth"),
            *(
                ({field: 1}, f"unknown field '{field}'")
                for field in ("health", "arcana", "reputation", "lineage", "campaign")
            ),
        ):
            with self.subTest(fields=fields):
                text = self.call("write", expect_error=True, path=path, fields=fields)
                self.assertIn(message, text)
        self.call("write", path=path, fields={"size": None})
        self.pc.refresh_from_db()
        self.assertEqual((self.pc.size, self.pc.weight), (None, 77))
        self.assertEqual(self.pc.health, 6)

    def test_the_variant_is_writable_until_the_character_has_one(self):
        from apps.rules.models import Template, TemplateCategory

        path = f"/characters/{self.pc.slug}.md"
        self.assertNotIn('"variant"', self.call("read", path=path))
        category = TemplateCategory.objects.create(name_de="Models")
        ghost, guard = (
            Template.objects.create(
                name_de=name,
                name_en=name,
                category=category,
                variant_of=self.pc.lineage,
                npc_only=name == "Guard",
            )
            for name in ("House spirit", "Guard")
        )
        text = self.call("read", path=path)
        self.assertIn(f"{ghost.pk} (House spirit).", text)
        self.assertNotIn("variant: ", text.split("fields:")[0])
        for value in (guard.pk, "Guard", None):
            with self.subTest(value=value):
                text = self.call(
                    "write", expect_error=True, path=path, fields={"variant": value}
                )
                self.assertIn("variant: no choice", text)
        self.call("write", path=path, fields={"variant": "House spirit", "size": 170})
        self.pc.refresh_from_db()
        self.assertEqual((self.pc.variant, self.pc.size), (ghost, 170))
        text = self.call("read", path=path)
        self.assertIn('variant: "House spirit"', text)
        self.assertNotIn(f"{ghost.pk} (House spirit).", text)
        text = self.call(
            "write", expect_error=True, path=path, fields={"variant": ghost.pk}
        )
        self.assertIn("already 'House spirit'", text)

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


class CivicScoreTest(DataTestCase):
    """A Sternlos character's civic score (world extension project2070) is
    read and written in its document, 0 to 100; other characters have none."""

    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import Template, TemplateCategory, TemplateModifier

        super().setUpTestData()
        cls.sternlos = Extension.objects.create(
            name_de="Sternlos", identifier="project2070", type="w"
        )
        template = Template.objects.create(
            name_de="Bürger Basis",
            category=TemplateCategory.objects.create(name_de="Leben", sort_order=1),
        )
        TemplateModifier.objects.create(
            template=template, aspect="base_civic_score", aspect_modifier=40
        )
        cls.pc.charactertemplate_set.create(template=template)

    def setUp(self):
        self.path = f"/characters/{self.pc.slug}.md"

    def score(self):
        return Character.objects.get(pk=self.pc.pk).civic_score

    def test_other_characters_have_no_civic_score(self):
        text = self.call("read", path=self.path)
        self.assertNotIn("civic_score", text)
        text = self.call(
            "write", expect_error=True, path=self.path, fields={"civic_score": 50}
        )
        self.assertIn("only characters of Sternlos", text)
        self.assertEqual(Character.objects.get(pk=self.pc.pk).civic_score_gained, 0)

    def test_sternlos_character_reads_and_writes_its_civic_score(self):
        self.pc.extensions.add(self.sternlos)
        text = self.call("read", path=self.path)
        self.assertIn("civic_score: 40\n", text)
        self.assertIn("civic_stars: 2\n", text)
        self.assertIn('"civic_score": "The civic score (Sternlos), 0 to 100', text)

        self.call("write", path=self.path, fields={"civic_score": 65})
        self.assertEqual(Character.objects.get(pk=self.pc.pk).civic_score_gained, 25)
        text = self.call("read", path=self.path)
        self.assertIn("civic_score: 65\n", text)
        self.assertIn("civic_stars: 4\n", text)

        # Together with other fields, and to the ends of the range.
        self.call("write", path=self.path, fields={"civic_score": 0, "size": 170})
        self.assertEqual(self.score(), 0)
        self.call("write", path=self.path, fields={"civic_score": 100})
        self.assertEqual(self.score(), 100)

        for value, message in (
            (101, "civic_score: must be from 0 to 100"),
            (-1, "civic_score: must be from 0 to 100"),
            ("50", "civic_score: expected an integer"),
            (True, "civic_score: expected an integer"),
        ):
            with self.subTest(value=value):
                text = self.call(
                    "write",
                    expect_error=True,
                    path=self.path,
                    fields={"civic_score": value},
                )
                self.assertIn(message, text)
        # A refused field leaves the civic score as it was.
        self.call(
            "write",
            expect_error=True,
            path=self.path,
            fields={"civic_score": 10, "size": 0},
        )
        self.assertEqual(self.score(), 100)

    def test_others_may_neither_write_nor_see_the_field(self):
        self.pc.extensions.add(self.sternlos)
        text = self.call("read", token=self.outsider_token, path=self.path)
        self.assertIn("civic_score: 40\n", text)
        self.assertNotIn('"civic_score": "The civic score', text)
        self.call(
            "write",
            token=self.outsider_token,
            expect_error=True,
            path=self.path,
            fields={"civic_score": 90},
        )
        self.assertEqual(self.score(), 40)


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
        self.call(
            "write",
            expect_error=True,
            path=f"/characters/{self.pc.slug}/notes/",
            fields={"subject": "Empty"},
        )
        self.assertFalse(self.pc.characternote_set.filter(subject="Empty").exists())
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

    def test_homebrew_foe_shown_in_a_campaign_plot(self):
        self.call("read", path="/foes/ash-hound.md")
        self.call("read", path="/foes/own-hound.md")
        path = "/foes/shadow-hound.md"
        self.call("read", token=self.outsider_token, path=path)
        kennel = PlotElement.objects.create(
            plot=self.plot, name="Kennel", is_visible=True
        )
        kennel.foes.add(self.secret_brew)
        self.call("read", token=self.gm_token, path=path)
        self.call("read", expect_error=True, path=path)
        kennel.plotelementfoe_set.update(is_visible=True)
        self.call("read", path=path)
        # Staff read every foe, since they may change any homebrew.
        self.call("read", token=self.admin_token, path=path)


class CampaignTest(DataTestCase):
    def test_index_lists_participated_campaigns_by_role(self):
        player = self.call("read", path="/campaigns/index.md")
        self.assertIn(f"/campaigns/{self.campaign.slug}.md", player)
        self.assertNotIn(self.other_campaign.slug, player)
        gm = self.call("read", token=self.gm_token, path="/campaigns/index.md")
        self.assertIn("## Game master\n\n* [Ashes]", gm)
        secret = f"/campaigns/{self.other_campaign.slug}.md"
        self.call("read", expect_error=True, path=secret)
        self.assertEqual(self.mirror(secret).status_code, 403)

    def test_the_campaigns_own_world_is_linked_and_listed(self):
        world = World.objects.create(
            name_de="Aschewelt",
            brand_name_de="Asche",
            slug="ash-own",
            created_by=self.gm,
        )
        self.campaign.world = world
        self.campaign.save()

        text = self.call("read", path=f"/campaigns/{self.campaign.slug}.md")
        self.assertIn('world: "/worlds/ash-own.md"', text)
        text = self.call("read", path=f"/characters/{self.pc.slug}.md")
        self.assertIn('world: "/worlds/ash-own.md"', text)
        index = self.call("read", path="/worlds/index.md")
        self.assertIn(
            "## Your worlds and the worlds of your campaigns\n\n* [Aschewelt]", index
        )
        outsider = self.call("read", token=self.outsider_token, path="/worlds/index.md")
        self.assertNotIn("ash-own", outsider)

    def test_world_is_linked_only_when_readable(self):
        world = World.objects.create(
            is_core=True,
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
        # A superuser may view the public campaign but takes no part in its plot,
        # so they get neither a link nor the plot's title.
        self.assertNotIn("plot:", admin)
        self.assertNotIn("Ashes plot", admin)
        world.is_active = True
        world.save()
        text = self.call("read", path=path)
        self.assertIn('world: "/worlds/ash-world.md"', text)
        self.assertIn(f'plot: "/plots/{self.plot.pk}.md"', text)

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


class ContentWarningsTest(DataTestCase):
    """Content warnings through the MCP: the catalogue, a campaign's (its
    game master writes them), a master's (staff write them) and the combined
    lines and veils for participants only."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from apps.content_warnings.models import (
            ContentWarning,
            ContentWarningCategory,
        )

        category = ContentWarningCategory.objects.create(
            identifier="mcp-test", name_de="MCP-Test", name_en="MCP test", ordering=1
        )
        cls.comets, cls.mirrors = (
            ContentWarning.objects.create(
                identifier=f"mcp-{en.lower()}",
                name_de=de,
                name_en=en,
                category=category,
                ordering=number,
                is_common=number == 1,
            )
            for number, (de, en) in enumerate(
                (("Testkometen", "Test comets"), ("Testspiegel", "Test mirrors")),
                start=1,
            )
        )
        cls.master = create_plot(
            "Mirror master", cls.admin, extensions_from=cls.campaign
        )

    def frontmatter(self, path, token=None):
        from apps.knowledge.docs import read_frontmatter

        return read_frontmatter(self.call("read", token=token, path=path))

    def test_the_catalogue_lists_topics_with_ids_in_both_languages(self):
        text = self.call("read", path="/content-warnings.md")
        self.assertIn(f"* {self.comets.pk}: Testkometen / Test comets (common)", text)
        self.assertIn(
            "## MCP test", self.call("read", path="/content-warnings.md", lang="en")
        )
        self.call(
            "write", expect_error=True, path="/content-warnings.md", fields={"x": 1}
        )
        self.assertIn("/content-warnings.md", self.call("read", path="/index.md"))

    def test_the_game_master_sets_a_campaigns_warnings_and_participants_read_the_limits(
        self,
    ):
        from apps.content_warnings.limits import LINE, VEIL, add_topic_limit, set_limit

        path = f"/campaigns/{self.campaign.slug}.md"
        gm = self.frontmatter(path, self.gm_token)
        self.assertIn("content_warnings", gm["fields"])
        self.assertEqual(gm["content_warnings"], [])
        self.assertNotIn("content_warnings", self.frontmatter(path)["fields"])

        # By id, by name in either language, and own topics by name, in order.
        self.call(
            "write",
            token=self.gm_token,
            path=path,
            fields={
                # A string of digits is a catalogue id, not an own topic.
                "content_warnings": ["test MIRRORS", "Moths", f" {self.comets.pk}"],
                "name": "Embers",
            },
        )
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.name, "Embers")
        for token in (self.gm_token, self.token, self.admin_token):
            with self.subTest(token=token):
                self.assertEqual(
                    self.frontmatter(path, token)["content_warnings"],
                    ["Test mirrors", "Moths", "Test comets"],
                )
        # Writing back what was read keeps every topic: an own topic is never
        # digits only, so it cannot turn into a catalogue id.
        self.call(
            "write",
            token=self.gm_token,
            path=path,
            fields={"content_warnings": ["Year 1984", "Moths", str(self.comets.pk)]},
        )
        read = self.frontmatter(path, self.gm_token)["content_warnings"]
        self.call(
            "write", token=self.gm_token, path=path, fields={"content_warnings": read}
        )
        self.assertEqual(
            self.frontmatter(path, self.gm_token)["content_warnings"],
            ["Year 1984", "Moths", "Test comets"],
        )
        self.call(
            "write",
            token=self.gm_token,
            path=path,
            fields={"content_warnings": ["Test mirrors", "Moths", self.comets.pk]},
        )
        for fields in (
            {"content_warnings": [999999999]},
            {"content_warnings": "Moths"},
            {"content_warnings": [""]},
        ):
            with self.subTest(fields=fields):
                self.call(
                    "write",
                    token=self.gm_token,
                    expect_error=True,
                    path=path,
                    fields=fields,
                )
        self.call(
            "write",
            expect_error=True,
            path=path,
            fields={"content_warnings": ["Moths"]},
        )

        # Lines and veils: combined, for participants only, never per user.
        set_limit(self.campaign, self.user, self.comets, VEIL)
        set_limit(self.campaign, self.gm, self.comets, LINE)
        add_topic_limit(self.campaign, self.user, "Spiders in jars", VEIL)
        plot_path = f"/plots/{self.plot.pk}.md"
        for token in (self.gm_token, self.token):
            for doc in (path, plot_path):
                with self.subTest(token=token, doc=doc):
                    values = self.frontmatter(doc, token)
                    self.assertEqual(values["lines"], ["Test comets"])
                    self.assertEqual(values["veils"], ["Spiders in jars"])
                    text = self.call("read", token=token, path=doc)
                    self.assertIn("off-screen", text)
                    self.assertNotIn(self.user.username, text.split("## Lines")[1])
        outsider = self.call("read", token=self.admin_token, path=path)
        self.assertNotIn("lines", read_frontmatter_keys(outsider))
        self.assertNotIn("Spiders in jars", outsider)
        self.assertNotIn("## Lines and veils", outsider)

        # A campaign plot shows its campaign's warnings and takes none.
        self.assertEqual(
            self.frontmatter(plot_path, self.gm_token)["content_warnings"],
            ["Test mirrors", "Moths", "Test comets"],
        )
        self.assertNotIn(
            "content_warnings", self.frontmatter(plot_path, self.gm_token)["fields"]
        )
        self.call(
            "write",
            token=self.gm_token,
            expect_error=True,
            path=plot_path,
            fields={"content_warnings": [self.comets.pk]},
        )

    def test_staff_set_a_masters_warnings_from_the_catalogue_only(self):
        path = f"/plots/{self.master.pk}.md"
        self.assertIn(
            "content_warnings", self.frontmatter(path, self.admin_token)["fields"]
        )
        self.call(
            "write",
            token=self.admin_token,
            path=path,
            fields={"content_warnings": ["Testspiegel", str(self.comets.pk)]},
        )
        values = self.frontmatter(path, self.admin_token)
        self.assertEqual(values["content_warnings"], ["Test mirrors", "Test comets"])
        self.assertNotIn("lines", values)
        self.call(
            "write",
            token=self.admin_token,
            expect_error=True,
            path=path,
            fields={"content_warnings": ["Moths"]},
        )
        self.call("read", token=self.gm_token, expect_error=True, path=path)


def read_frontmatter_keys(text):
    from apps.knowledge.docs import read_frontmatter

    return set(read_frontmatter(text))


class ImageUploadTest(DataTestCase):
    def upload_tool(self, path, token=None, expect_error=False, **arguments):
        data = base64.b64encode(image_bytes()).decode()
        return self.call(
            "upload_image",
            token=token,
            expect_error=expect_error,
            path=path,
            data=data,
            **arguments,
        )

    def assert_uploads(self, obj, path, token):
        """Both slots of ``obj`` take an image through the tool and the mirror."""
        text = self.upload_tool(
            path, token=token, filename="Portrait.png", copyright="Artist"
        )
        obj.refresh_from_db()
        self.assertTrue(obj.image.name.endswith(".png"))
        self.assertEqual(text, f"Saved image: {image_url(obj.image)} (document {path})")
        self.assertEqual(obj.image_copyright, "Artist")
        self.assertFalse(obj.backdrop_image)

        response = self.upload(path, token=token, slot="backdrop", copyright="Me")
        self.assertEqual(response.status_code, 200, response.content)
        obj.refresh_from_db()
        self.assertEqual(response.json()["image"], image_url(obj.backdrop_image))
        self.assertEqual(obj.backdrop_copyright, "Me")
        self.assertEqual(obj.image_copyright, "Artist")

        response = self.upload(path, token=token, multipart=True, filename="b.png")
        self.assertEqual(response.status_code, 200, response.content)
        obj.refresh_from_db()
        self.assertEqual(response.json()["image"], image_url(obj.image))
        self.assertEqual(obj.image_copyright, "")

        text = self.call("read", token=token, path=path)
        self.assertIn(f'image: "{image_url(obj.image)}"', text)
        self.assertIn(f'backdrop: "{image_url(obj.backdrop_image)}"', text)
        self.assertIn('image_slots: ["main", "backdrop"]', text)

    def test_game_master_uploads_to_a_campaign_and_owner_to_a_character(self):
        path = f"/campaigns/{self.campaign.slug}.md"
        self.assert_uploads(self.campaign, path, self.gm_token)
        self.assertNotIn("image_slots", self.call("read", path=path))

        path = f"/characters/{self.pc.slug}.md"
        self.assert_uploads(self.pc, path, self.token)
        outsider = self.call("read", token=self.outsider_token, path=path)
        self.assertIn('image: "', outsider)
        self.assertNotIn("image_slots", outsider)

    def test_others_may_not_upload(self):
        cases = [
            (f"/characters/{self.pc.slug}.md", self.outsider_token, 403),
            (f"/characters/{self.npc.slug}.md", self.token, 403),
            (f"/campaigns/{self.campaign.slug}.md", self.token, 403),
            (f"/campaigns/{self.other_campaign.slug}.md", self.token, 403),
            ("/characters/nobody.md", self.token, 404),
            ("/campaigns/nowhere.md", self.gm_token, 404),
        ]
        for path, token, status in cases:
            with self.subTest(path=path):
                self.upload_tool(path, token=token, expect_error=True)
                self.assertEqual(self.upload(path, token=token).status_code, status)
        for obj in (self.pc, self.npc, self.campaign, self.other_campaign):
            obj.refresh_from_db()
            self.assertFalse(obj.image)
            self.assertFalse(obj.backdrop_image)

    def test_unknown_slot_names_the_valid_ones(self):
        path = f"/characters/{self.pc.slug}.md"
        text = self.upload_tool(path, expect_error=True, slot="additional")
        self.assertEqual(
            text, "Unknown image slot 'additional'; image_slots: main, backdrop."
        )
        response = self.upload(
            f"/campaigns/{self.campaign.slug}.md", token=self.gm_token, slot="x"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"image_slots: main, backdrop", response.content)
        self.pc.refresh_from_db()
        self.assertFalse(self.pc.image)


class SearchTest(DataTestCase):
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

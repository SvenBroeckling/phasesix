import base64
from decimal import Decimal

from apps.armory.models import Item, ItemType
from apps.knowledge.docs import image_url
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.test_data import DataTestCase
from apps.knowledge.tests.utils import create_user, image_bytes
from apps.rules.models import Extension


class ItemTestCase(DataTestCase):
    """``self.user`` brewed ``self.item`` for their character ``self.pc`` (so
    it is the campaign's homebrew too); ``self.rope`` is core."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tools = ItemType.objects.create(name_de="Werkzeuge", name_en="Tools")
        cls.item = Item.objects.create(
            name_de="Glutlampe",
            name_en="Ember lamp",
            description_de="Leuchtet rot.",
            type=cls.tools,
            weight=1,
            price=12,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            homebrew_character=cls.pc,
            created_by=cls.user,
        )
        cls.rope = Item.objects.create(
            name_de="Seil", name_en="Rope", type=cls.tools, weight=2, price=3
        )
        cls.secret = Item.objects.create(
            name_de="Geheimnis",
            type=cls.tools,
            weight=1,
            price=1,
            is_homebrew=True,
            homebrew_campaign=cls.other_campaign,
            created_by=cls.outsider,
        )
        cls.path = f"/items/{cls.item.pk}.md"

    def write(self, path, fields, token=None, expect_error=False, lang="en"):
        return self.call(
            "write",
            token=token,
            expect_error=expect_error,
            path=path,
            fields=fields,
            lang=lang,
        ).removeprefix("Saved ")


class ItemDocTest(ItemTestCase):
    def test_core_items_are_read_only_except_for_superusers(self):
        path = f"/items/{self.rope.pk}.md"
        text = self.call("read", path=path, lang="en")
        self.assertIn("editable: false", text)
        self.assertIn("is_homebrew: false", text)
        self.write(path, {"price": 1}, expect_error=True)
        self.write(path, {"price": 4}, token=self.admin_token)
        self.rope.refresh_from_db()
        self.assertEqual(self.rope.price, Decimal("4.00"))

        # A curator accepting homebrew sets is_homebrew=False but keeps created_by.
        self.item.is_homebrew = False
        self.item.save()
        self.assertIn("editable: false", self.call("read", path=self.path))
        self.write(self.path, {"price": 1}, expect_error=True)
        self.assertEqual(self.upload(self.path).status_code, 403)

    def test_homebrew_is_changed_as_on_the_site(self):
        """The campaign's game master and staff change its homebrew; its
        creator only while they may still edit the character it was brewed
        for; nobody else."""
        staff = create_user("staff", is_staff=True)
        allowed = {
            "creator": (None, True),
            "game master": (self.gm_token, True),
            "staff": (AccessToken.issue(staff), True),
            "outsider": (self.outsider_token, False),
        }
        for who, (token, may) in allowed.items():
            with self.subTest(who=who):
                text = self.call(
                    "read", token=token, path=self.path, expect_error=not may
                )
                if may:
                    self.assertIn("editable: true", text)
                self.write(self.path, {"price": 5}, token=token, expect_error=not may)

        # The creator handed the character over, or it is gone: their item
        # is the game master's to change now.
        self.pc.created_by = self.outsider
        self.pc.save()
        self.write(self.path, {"price": 6}, expect_error=True)
        self.assertIn("editable: false", self.call("read", path=self.path))
        self.pc.created_by = self.user
        self.pc.save()
        Item.objects.filter(pk=self.item.pk).update(homebrew_character=None)
        self.write(self.path, {"price": 6}, expect_error=True)
        self.write(self.path, {"price": 7}, token=self.gm_token)
        self.item.refresh_from_db()
        self.assertEqual(self.item.price, Decimal("7.00"))

    def test_invalid_values_are_refused_with_clear_messages(self):
        cases = [
            ({"price": -1}, "price: must be from 0 to 9999.99"),
            ({"weight": 10000}, "weight: must be from 0 to 9999.99"),
            ({"price": 1.005}, "with at most two decimals"),
            ({"price": "12"}, "price: expected a number"),
            ({"weight": True}, "weight: expected a number"),
            ({"concealment": 101}, "concealment: must be from 0 to 100"),
            ({"charges": -1}, "charges: must be from 0 to 1000"),
            ({"charges": "full"}, "charges: expected an integer"),
            ({"is_container": "yes"}, "is_container: expected true or false"),
            ({"type": "Weapons"}, "type: no choice 'Weapons'; use a name or id of: "),
            (
                {"rarity": "epic"},
                "rarity: no choice 'epic'; use a code or name of: c (Common)",
            ),
            ({"slug": "x"}, "unknown field 'slug'; writable: name, "),
        ]
        for fields, message in cases:
            with self.subTest(fields=fields):
                text = self.write(self.path, fields, expect_error=True)
                self.assertIn(message, text)
        self.item.refresh_from_db()
        self.assertEqual(
            (self.item.price, self.item.type), (Decimal("12.00"), self.tools)
        )

        self.write(
            self.path, {"weight": 0.5, "price": 120, "rarity": "Rare", "charges": 5}
        )
        self.item.refresh_from_db()
        self.assertEqual(
            (self.item.weight, self.item.price), (Decimal("0.50"), Decimal("120.00"))
        )
        self.assertEqual((self.item.rarity, self.item.charges), ("r", 5))
        self.write(self.path, {"charges": None, "rarity": "Legendär"})
        self.item.refresh_from_db()
        self.assertEqual((self.item.charges, self.item.rarity), (None, "l"))

    def test_search_and_read_find_only_readable_items(self):
        path = f"/items/{self.secret.pk}.md"
        text = self.call("read", expect_error=True, path=path)
        self.assertIn("No such item.", text)
        self.assertIn(
            "Geheimnis", self.call("read", token=self.outsider_token, path=path)
        )
        self.call("read", token=self.outsider_token, expect_error=True, path=self.path)
        text = self.call("search", query="lamp", lang="en")
        self.assertIn(f"[Ember lamp]({self.path})", text)
        text = self.call("search", query="rot", lang="de")
        self.assertIn(f"[Glutlampe]({self.path})", text)
        self.assertIn("No matches.", self.call("search", query="Geheimnis"))


class ItemImageTest(ItemTestCase):
    def test_creator_uploads_to_main(self):
        data = base64.b64encode(image_bytes()).decode()
        text = self.call("upload_image", path=self.path, data=data, copyright="Artist")
        self.item.refresh_from_db()
        self.assertEqual(
            text, f"Saved image: {image_url(self.item.image)} (document {self.path})"
        )
        self.assertEqual(self.item.image_copyright, "Artist")
        self.assertIn(
            f'image: "{image_url(self.item.image)}"', self.call("read", path=self.path)
        )

        text = self.call("image_upload_url", path=self.path)
        self.assertIn("/llm/upload/", text)

    def test_only_slot_main(self):
        response = self.upload(self.path, slot="backdrop")
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"image_slots: main", response.content)


class CampaignItemsTest(ItemTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.items = f"/campaigns/{cls.campaign.slug}/items/"
        cls.extra = Extension.objects.create(
            name_de="Extra", identifier="extra", type="x"
        )
        cls.campaign.extensions.add(cls.extra)

    def test_index_lists_the_campaigns_homebrew(self):
        gm = self.call("read", token=self.gm_token, path=self.items, lang="en")
        self.assertIn(f"* [Ember lamp]({self.path}) - Tools", gm)
        self.assertIn("Write here to create a homebrew item", gm)
        self.assertNotIn("Rope", gm)
        player = self.call("read", path=self.items, lang="en")
        self.assertIn("Ember lamp", player)
        self.assertNotIn("Write here", player)
        self.call(
            "read",
            expect_error=True,
            path=f"/campaigns/{self.other_campaign.slug}/items/",
        )
        campaign = self.call("read", path=f"/campaigns/{self.campaign.slug}.md")
        self.assertIn(
            f'items: "/campaigns/{self.campaign.slug}/items/index.md"', campaign
        )

    def test_game_master_creates_an_item_in_both_languages(self):
        path = self.write(
            self.items,
            {
                "name": "Schlüssel der Asche",
                "description": "Öffnet das Tor.",
                "type": "Werkzeuge",
                "rarity": "1",
                "price": 0,
                # Shown at once, so the player's sheet offers it.
                "visible_to_players": True,
            },
            token=self.gm_token,
            lang="de",
        )
        item = Item.objects.get(name_de="Schlüssel der Asche")
        self.assertEqual(path, f"/items/{item.pk}.md")
        self.assertTrue(item.is_homebrew)
        self.assertEqual(item.homebrew_campaign, self.campaign)
        self.assertIsNone(item.homebrew_character)
        self.assertEqual(item.created_by, self.gm)
        self.assertEqual((item.type, item.rarity), (self.tools, "1"))
        self.assertEqual((item.weight, item.price), (Decimal("1.00"), Decimal("0.00")))
        self.assertEqual(list(item.extensions.all()), [self.extra])
        available = self.call(
            "read", path=f"/characters/{self.pc.slug}/items/available.md"
        )
        self.assertIn(f"id {item.pk}", available)

        text = self.call("read", token=self.gm_token, path=path, lang="en")
        self.assertIn('untranslated: ["name", "description"]', text)
        self.write(
            path,
            {"name": "Key of ashes", "description": "Opens the gate."},
            token=self.gm_token,
        )
        item.refresh_from_db()
        self.assertEqual(
            (item.name_en, item.description_en), ("Key of ashes", "Opens the gate.")
        )
        self.assertNotIn(
            "untranslated", self.call("read", token=self.gm_token, path=path)
        )

    def test_hidden_items_are_the_game_masters_alone(self):
        """Players neither list nor read nor add a hidden item; the game master
        sees it marked, shows it through its document, and learns when a
        player character holding it keeps it shown."""
        # The game master's, as hand-made campaign homebrew is.
        Item.objects.filter(pk=self.item.pk).update(
            visible_to_players=False, created_by=self.gm, homebrew_character=None
        )
        available = f"/characters/{self.pc.slug}/items/available.md"
        sheet = f"/characters/{self.pc.slug}/items/index.md"

        self.assertNotIn("Ember lamp", self.call("read", path=self.items, lang="en"))
        self.call("read", path=self.path, expect_error=True)
        self.assertNotIn(f"id {self.item.pk}", self.call("read", path=available))
        self.write(sheet, {"id": self.item.pk}, expect_error=True)
        self.assertFalse(self.pc.characteritem_set.exists())
        self.write(self.path, {"visible_to_players": True}, expect_error=True)

        gm_list = self.call("read", token=self.gm_token, path=self.items, lang="en")
        self.assertIn("Ember lamp", gm_list)
        self.assertIn("hidden from players", gm_list)
        gm_doc = self.call("read", token=self.gm_token, path=self.path)
        self.assertIn("visible_to_players: false", gm_doc)
        self.assertIn("shown_to_players: false", gm_doc)

        # The game master may give it to a player character: then the group
        # sees it, whatever the flag says, and the document tells why.
        self.write(sheet, {"id": self.item.pk}, token=self.gm_token)
        self.assertIn("Ember lamp", self.call("read", path=self.items, lang="en"))
        self.assertIn(
            'shown_because: "held"',
            self.call("read", token=self.gm_token, path=self.path),
        )
        self.pc.characteritem_set.all().delete()
        self.assertNotIn("Ember lamp", self.call("read", path=self.items, lang="en"))

        self.write(self.path, {"visible_to_players": True}, token=self.gm_token)
        self.assertIn("Ember lamp", self.call("read", path=self.items, lang="en"))
        self.assertIn(f"id {self.item.pk}", self.call("read", path=available))

        # New items through the MCP are hidden, for the campaign as for an NPC
        # (plot material such as treasure), unless the game master asks.
        made = {
            "campaign": self.write(
                self.items, {"name": "Lantern", "type": "Tools"}, token=self.gm_token
            ),
            "campaign, shown": self.write(
                self.items,
                {"name": "Map", "type": "Tools", "visible_to_players": True},
                token=self.gm_token,
            ),
            "npc": self.write(
                f"/characters/{self.npc.slug}/homebrew-items/",
                {"name": "Dagger", "type": "Tools"},
                token=self.gm_token,
            ),
        }
        flags = {
            where: Item.objects.get(
                pk=path.split("/")[-1].removesuffix(".md")
            ).visible_to_players
            for where, path in made.items()
        }
        self.assertEqual(
            flags, {"campaign": False, "campaign, shown": True, "npc": False}
        )

        # What a player brews for their character the group sees anyway: the
        # game master gets no switch for it.
        brewed = self.write(
            f"/characters/{self.pc.slug}/homebrew-items/",
            {"name": "Charm", "type": "Tools"},
        )
        doc = self.call("read", token=self.gm_token, path=brewed)
        self.assertIn('shown_because: "player_brewed"', doc)
        self.assertNotIn('"visible_to_players":', doc)
        self.write(
            brewed,
            {"visible_to_players": False},
            token=self.gm_token,
            expect_error=True,
        )

    def test_create_needs_name_and_type(self):
        cases = [
            ({"name": "Nameless"}, "type: required; use a name or id of: "),
            ({"type": "Tools"}, "name: required"),
            ({"name": "X", "type": "Tools", "price": -1}, "price: must be from 0"),
        ]
        for fields, message in cases:
            with self.subTest(fields=fields):
                text = self.write(
                    self.items, fields, token=self.gm_token, expect_error=True
                )
                self.assertIn(message, text)
        self.assertEqual(Item.objects.count(), 3)
        self.write(
            self.items, {"name": "Bone dice", "type": "Tools"}, token=self.gm_token
        )
        self.assertEqual(Item.objects.get(name_en="Bone dice").name_de, "Bone dice")

    def test_players_may_not_create_campaign_items(self):
        self.write(self.items, {"name": "Coin", "type": "Tools"}, expect_error=True)
        self.assertFalse(Item.objects.filter(name_en="Coin").exists())


class CharacterHomebrewItemsTest(ItemTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.loner = cls.character("Loner")
        cls.items = f"/characters/{cls.loner.slug}/homebrew-items/"

    def test_owner_creates_an_item_for_the_character(self):
        text = self.call("read", path=self.items)
        self.assertIn("Write here to create a homebrew item for the character", text)
        self.assertIn(
            f'homebrew_items: "{self.items}index.md"',
            self.call("read", path=f"/characters/{self.loner.slug}.md"),
        )
        self.assertIn(
            f"create it in {self.items}index.md",
            self.call("read", path=f"/characters/{self.loner.slug}/items/"),
        )

        path = self.write(
            self.items, {"name": "Lucky charm", "type": "Tools", "weight": 0}
        )
        item = Item.objects.get(name_en="Lucky charm")
        self.assertEqual(path, f"/items/{item.pk}.md")
        self.assertEqual(item.homebrew_character, self.loner)
        self.assertIsNone(item.homebrew_campaign)
        self.assertIn(f"[Lucky charm]({path})", self.call("read", path=self.items))
        available = self.call(
            "read", path=f"/characters/{self.loner.slug}/items/available.md"
        )
        self.assertIn(f"id {item.pk}", available)

    def test_others_may_not_create_items_for_the_character(self):
        # An item of a campaign's character also belongs to the campaign.
        self.write(
            f"/characters/{self.pc.slug}/homebrew-items/",
            {"name": "Old map", "type": "Tools"},
        )
        item = Item.objects.get(name_en="Old map")
        self.assertEqual(
            (item.homebrew_character, item.homebrew_campaign), (self.pc, self.campaign)
        )
        self.write(
            f"/characters/{self.other_pc.slug}/homebrew-items/",
            {"name": "Theft", "type": "Tools"},
            expect_error=True,
        )
        self.assertFalse(Item.objects.filter(name_en="Theft").exists())

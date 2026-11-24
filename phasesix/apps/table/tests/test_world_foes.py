from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from apps.campaigns.models import Campaign
from apps.rules.models import Extension, Foe, FoeType
from apps.table import sources
from apps.table.models import TableObject
from apps.table.sources import (
    get_source,
    resolve_source,
    token_sources,
    world_foe_listing,
)
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world, plot_element


def create_world_foes(test):
    """Foes in and out of the table campaign's scope.

    In scope: the Sea serpent (the campaign's world), the Ghoul (a core
    extension), the Kraken (the campaign's own homebrew, without extensions)
    and the Augura (the world, but a plot foe). Out of scope: the Wyvern
    (another world), the Wolf (no extension) and the Imp (another campaign's
    homebrew in the campaign's world).
    """
    foe_type = FoeType.objects.create(name_en="Beasts", name_de="Bestien")
    world = test.campaign.world_extension
    core = Extension.objects.create(
        name_de="Core", identifier="core", type="x", is_mandatory=True
    )
    other_world = Extension.objects.create(
        name_de="Elsewhere", identifier="elsewhere", type="w"
    )
    test.other_campaign = Campaign.objects.create(
        name="Other",
        created_by=test.gm,
        world_extension=world,
        epoch_extension=test.campaign.epoch_extension,
        currency_map=test.campaign.currency_map,
    )

    def foe(name_en, name_de, extension=None, health=6, **fields):
        created = Foe.objects.create(
            name_en=name_en, name_de=name_de, type=foe_type, health=health, **fields
        )
        if extension is not None:
            created.extensions.set([extension])
        return created

    test.serpent = foe(
        "Sea serpent", "Seeschlange", world, health=12, role="solo", tier=3
    )
    test.ghoul = foe("Ghoul", "Ghul", core, role="minion", tier=1)
    test.kraken = foe(
        "Kraken", "Krake", is_homebrew=True, homebrew_campaign=test.campaign
    )
    test.augura = foe("Augura", "Augura", world, health=9)
    test.wyvern = foe("Wyvern", "Lindwurm", other_world)
    test.wolf = foe("Wolf", "Wolf")
    test.imp = foe(
        "Imp", "Kobold", world, is_homebrew=True, homebrew_campaign=test.other_campaign
    )
    plot_element(test.campaign, test.augura)


class WorldFoeSourceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_world_foes(cls)

    def setUp(self):
        # Names come in the active language; an earlier test may leave English active.
        self.enterContext(translation.override("de"))

    def names(self, listing):
        return [foe["name"] for foe in listing["foes"]]

    def test_listing_has_the_in_scope_foes_that_are_not_plot_foes(self):
        listing = world_foe_listing(self.campaign)

        self.assertEqual(self.names(listing), ["Ghul", "Krake", "Seeschlange"])
        self.assertFalse(listing["truncated"])
        self.assertEqual(
            listing["foes"][2],
            {
                "id": self.serpent.id,
                "name": "Seeschlange",
                "image_url": None,
                "health": 12,
                "type": "Bestien",
                "role": "solo",
                "role_display": "Solo",
                "tier": 3,
            },
        )
        self.assertEqual(
            (listing["foes"][1]["role"], listing["foes"][1]["tier"]), (None, None)
        )

        # Role and tier narrow the list; unknown values are ignored.
        for filters, names in (
            ({"role": "minion"}, ["Ghul"]),
            ({"tier": "3"}, ["Seeschlange"]),
            ({"tier": 1, "role": "minion"}, ["Ghul"]),
            ({"tier": "1", "role": "solo"}, []),
            ({"role": "dragon", "tier": "9"}, ["Ghul", "Krake", "Seeschlange"]),
            ({"role": ["solo"], "tier": "x"}, ["Ghul", "Krake", "Seeschlange"]),
            ({"tier": True}, ["Ghul", "Krake", "Seeschlange"]),
        ):
            with self.subTest(filters=filters):
                self.assertEqual(
                    self.names(world_foe_listing(self.campaign, **filters)), names
                )

        # The name matches in any language.
        self.assertEqual(
            self.names(world_foe_listing(self.campaign, "SEE")), ["Seeschlange"]
        )
        self.assertEqual(
            self.names(world_foe_listing(self.campaign, " serp ")), ["Seeschlange"]
        )
        self.assertEqual(self.names(world_foe_listing(self.campaign, "wyvern")), [])

        # Another campaign sees its own homebrew, not this one.
        self.assertEqual(
            self.names(world_foe_listing(self.other_campaign)),
            ["Augura", "Ghul", "Kobold", "Seeschlange"],
        )

        # The token picker still lists only plot foes.
        foes = [
            (source["kind"], source["id"])
            for source in token_sources(self.campaign)
            if source["kind"] in sources.FOE_KINDS
        ]

        self.assertEqual(foes, [("plot_foe", self.augura.id)])

        # World foes resolve as world foes, plot foes stay plot foes, foes
        # outside the scope do not resolve.
        self.assertEqual(
            resolve_source(self.campaign, foe_id=self.serpent.id),
            ("world_foe", self.serpent),
        )
        self.assertEqual(
            resolve_source(self.campaign, foe_id=str(self.kraken.id)),
            ("world_foe", self.kraken),
        )
        self.assertEqual(
            resolve_source(self.campaign, foe_id=self.augura.id),
            ("plot_foe", self.augura),
        )
        self.assertEqual(
            get_source(self.campaign, "world_foe", self.ghoul.id), self.ghoul
        )
        with self.assertRaises(LookupError):
            get_source(self.campaign, "world_foe", self.augura.id)
        for foe in (self.wyvern, self.wolf, self.imp):
            with self.subTest(foe=foe.name_en), self.assertRaises(LookupError):
                resolve_source(self.campaign, foe_id=foe.id)
            with self.subTest(foe=foe.name_en), self.assertRaises(LookupError):
                get_source(self.campaign, "world_foe", foe.id)

        # A world foe token links the foe at full health, framed as a foe.
        defaults = sources.token_defaults("world_foe", self.serpent)

        self.assertEqual(defaults["foe_id"], self.serpent.id)
        self.assertEqual(defaults["data"]["health"], {"value": 12, "max": 12})
        self.assertEqual(defaults["data"]["border"]["color"], "#dc3545")

        # The listing is capped.
        for index in range(sources.WORLD_FOE_LIMIT):
            Foe.objects.create(
                name_de=f"Hai {index:02}",
                name_en=f"Shark {index:02}",
                type=self.serpent.type,
            ).extensions.set([self.campaign.world_extension])

        listing = world_foe_listing(self.campaign, "hai")
        self.assertEqual(len(listing["foes"]), sources.WORLD_FOE_LIMIT)
        self.assertFalse(listing["truncated"])

        listing = world_foe_listing(self.campaign)
        self.assertEqual(len(listing["foes"]), sources.WORLD_FOE_LIMIT)
        self.assertTrue(listing["truncated"])


class WorldFoeViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_world_foes(cls)
        cls.url = reverse("table:world_foes", kwargs={"pk": cls.table.pk})

    def test_gm_searches_the_world_foes(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 403)

        self.client.force_login(self.gm)

        response = self.client.get(self.url, {"q": "kra"})
        self.assertEqual(
            [
                foe["id"]
                for foe in self.client.get(
                    self.url, {"role": "solo", "tier": "3"}
                ).json()["foes"]
            ],
            [self.serpent.id],
        )
        self.assertEqual(
            len(self.client.get(self.url, {"role": "?", "tier": ""}).json()["foes"]), 3
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "foes": [
                    {
                        "id": self.kraken.id,
                        "name": "Krake",
                        "image_url": None,
                        "health": 6,
                        "type": "Bestien",
                        "role": None,
                        "role_display": None,
                        "tier": None,
                    }
                ],
                "truncated": False,
            },
        )

    def test_foe_panel_and_health_work_for_world_foe_tokens(self):
        token = TableObject.objects.create(
            table=self.table,
            **{
                key: value
                for key, value in sources.token_defaults(
                    "world_foe", self.serpent
                ).items()
                if key not in ("url", "controlled_by")
            },
        )
        self.client.force_login(self.gm)

        panel = self.client.get(reverse("table:foe_panel", kwargs={"pk": token.pk}))
        health = self.client.post(
            reverse("table:foe_health", kwargs={"pk": token.pk, "mode": "wound"})
        )

        self.assertEqual(panel.status_code, 200)
        self.assertEqual(health.status_code, 200)
        token.refresh_from_db()
        self.assertEqual(token.data["health"], {"value": 11, "max": 12})


class WorldFoeTokenTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_world_foes(cls)

    def create(self, socket, **fields):
        socket.send_json_to({"type": "object.create", **fields})
        return socket.receive_json_from()

    def stored(self, object_id):
        return TableObject.objects.get(pk=object_id)

    def object_count(self):
        return TableObject.objects.filter(table=self.table).count()

    def test_gm_places_world_foes_with_their_own_health(self):
        gm = self.join(self.gm)

        first = self.create(gm, kind="token", foe_id=self.serpent.pk)["object"]
        second = self.create(gm, kind="token", foe_id=self.kraken.pk)["object"]
        gm.send_json_to(
            {
                "type": "object.update",
                "id": first["id"],
                "patch": {"data": {**first["data"], "health": {"value": 3, "max": 12}}},
            }
        )
        updated = gm.receive_json_from()

        self.assertEqual(first["name"], "Sea serpent")
        self.assertEqual(first["foe_id"], self.serpent.pk)
        self.assertEqual(first["data"]["health"], {"value": 12, "max": 12})
        self.assertEqual(second["foe_id"], self.kraken.pk)
        self.assertEqual(updated["object"]["data"]["health"], {"value": 3, "max": 12})
        self.assertEqual(self.stored(first["id"]).foe_id, self.serpent.pk)

    def test_foes_outside_the_scope_create_nothing(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        cases = (
            (gm, self.wyvern),
            (gm, self.wolf),
            (gm, self.imp),
            (player, self.serpent),
        )
        for socket, foe in cases:
            with self.subTest(foe=foe.name_en, gm=socket is gm):
                message = self.create(socket, kind="token", foe_id=foe.pk)
                self.assertEqual(message["type"], "error")

        self.assertEqual(self.object_count(), 0)

    def test_gm_shows_a_world_foe(self):
        gm = self.join(self.gm)

        gm.send_json_to({"type": "showcase.show", "foe_id": self.serpent.pk})

        card = gm.receive_json_from()["showcase"]
        self.assertEqual((card["kind"], card["name"]), ("world_foe", "Sea serpent"))

    def test_a_foe_tokens_protection_reaches_the_gm_alone(self):
        def visible_token_with_protection():
            from apps.armory.models import ProtectionType

            normal = ProtectionType.objects.create(name_de="Normal")
            self.serpent.foeprotection_set.create(protection_type=normal, value=2)
            token = TableObject.objects.create(
                table=self.table,
                kind=TableObject.KIND_TOKEN,
                layer=TableObject.LAYER_TOKENS,
                foe=self.serpent,
                data={"health": {"value": 12, "max": 12}},
            )
            return token, normal

        token, normal = visible_token_with_protection()
        gm = self.join(self.gm)
        player = self.join(self.player)

        def spend():
            self.client.force_login(self.gm)
            with self.sockets.broadcasts():
                return self.client.post(
                    reverse(
                        "table:foe_protection_spend",
                        kwargs={"pk": token.pk, "protection_type_pk": normal.pk},
                    )
                )

        self.assertEqual(spend().status_code, 200)
        message = gm.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(
            message["object"]["data"]["protection_used"], {str(normal.pk): 1}
        )
        self.assertTrue(player.receive_nothing())

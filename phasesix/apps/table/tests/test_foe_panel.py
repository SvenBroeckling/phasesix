import uuid
from html.parser import HTMLParser
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeResistanceOrWeakness,
    FoeType,
    Lineage,
)
from apps.table.models import Table, TableObject
from apps.table.views import health_gauge


class FoePanelFixtures(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("gm")
        cls.player = User.objects.create_user("player")
        cls.outsider = User.objects.create_user("outsider")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Sunken Crypt",
            created_by=cls.gm,
            world_extension=Extension.objects.create(
                name_de="World", identifier="world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="epoch", type="e"
            ),
            currency_map=currency,
        )
        Character.objects.create(
            name="Wren",
            created_by=cls.player,
            campaign=cls.campaign,
            lineage=Lineage.objects.create(name_de="Mensch"),
            pronoun=Pronoun.objects.create(
                nominative_de="sie",
                dative_de="ihr",
                possessive_de="ihr",
                copula_verb_de="ist",
            ),
            currency_map=currency,
        )
        cls.foe = Foe.objects.create(
            name_en="Crypt Ghoul",
            name_de="Gruftghul",
            type=FoeType.objects.create(name_en="Undead"),
            health=14,
            strength=5,
            dexterity=3,
            mind=1,
        )
        # The same name in both languages, whichever the request renders.
        cls.foe.resistances.add(
            FoeResistanceOrWeakness.objects.create(name_en="Cold", name_de="Cold")
        )
        cls.foe.weaknesses.add(
            FoeResistanceOrWeakness.objects.create(name_en="Fire", name_de="Fire")
        )
        FoeAction.objects.create(
            foe=cls.foe,
            name_en="Claw",
            name_de="Klaue",
            skill=7,
            effect_en="Rends",
            effect_de="Reißt",
        )
        cls.table = Table.objects.create(campaign=cls.campaign, name="Crypt")
        cls.token = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            name="Gruftghul",
            foe=cls.foe,
            data={"health": {"value": 9, "max": 14}},
        )


class DiceRolls(HTMLParser):
    """The ``data-dice-*`` attributes and the classes of every ``.dice-roll``
    element of a page."""

    def __init__(self, html):
        super().__init__()
        self.rolls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "dice-roll" in (attrs.get("class") or "").split():
            self.rolls.append(
                {
                    k: v
                    for k, v in attrs.items()
                    if k.startswith("data-dice-") or k == "class"
                }
            )


VOID_TAGS = {
    "area",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "wbr",
}


class FoeBlocks(HTMLParser):
    """What the shared foe blocks (F5) put on a page:

    - ``badges``: the classes of each ``.foe-badge`` (role and tier);
    - ``motives``: how many ``.foe-motives`` there are;
    - ``features``: the kind of each feature, by its ``.foe-feature-kind`` tag;
    - ``protection``: per ``data-protection-type`` row, its ready and spent tokens;
    - ``rolls_in_features``: roll elements inside a ``.foe-features`` section;
    - ``controls``: the spend and restore buttons of the protection, as
      (class, URL, id) per button, "Restore all" included.
    """

    def __init__(self, html):
        super().__init__()
        self.badges, self.features = [], []
        self.motives, self.rolls_in_features = 0, 0
        self.protection = {}
        self.controls = []
        self.stack = []
        self.feed(html)

    def inside(self, cls):
        return any(cls in classes for classes in self.stack)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if "foe-badge" in classes:
            self.badges.append(classes)
        if "foe-motives" in classes:
            self.motives += 1
        if "foe-feature-kind" in classes:
            self.features.append(next(c[3:] for c in classes if c.startswith("is-")))
        if self.inside("foe-features") and (
            "dice-roll" in classes or "data-action-trigger-url" in attrs
        ):
            self.rolls_in_features += 1
        if "data-protection-type" in attrs:
            self.row = attrs["data-protection-type"]
            self.protection[self.row] = [0, 0]
        if self.inside("foe-protection") and "data-action-trigger-url" in attrs:
            self.controls.append(
                (
                    " ".join(classes) + (" disabled" if "disabled" in attrs else ""),
                    attrs["data-action-trigger-url"],
                    attrs.get("id"),
                )
            )
        if "fw-bold" in classes and self.inside("foe-protection-tokens"):
            self.protection[self.row]["opacity-50" in classes] += 1
        if tag not in VOID_TAGS:
            self.stack.append(classes)

    def handle_endtag(self, tag):
        if tag not in VOID_TAGS and self.stack:
            self.stack.pop()


def _no_view(request, **kwargs):  # pragma: no cover
    raise AssertionError("only reversed, never called")


#: Stand-ins for the protection endpoints of F6 and F7, so the controls of
#: rules/_foe_protection.html can be rendered before they exist.
urlpatterns = [
    path("spend/<int:pk>/<int:protection_type_pk>/", _no_view, name="spend"),
    path("restore/<int:pk>/<int:protection_type_pk>/", _no_view, name="restore"),
    path("restore-all/<int:pk>/", _no_view, name="restore_all"),
]


def equip_foe(foe):
    """Role, tier, motives, a feature of each kind and two kinds of protection
    (Normal 2, Fire 1); returns the two protection types."""
    from apps.armory.models import ProtectionType
    from apps.rules.models import FoeFeature, FoeProtection

    foe.role, foe.tier = "bruiser", 3
    foe.motives_and_tactics_de = foe.motives_and_tactics_en = "Guards the crypt."
    foe.save()
    for kind in ("passive", "action", "reaction"):
        FoeFeature.objects.create(
            foe=foe,
            kind=kind,
            name_de=kind,
            name_en=kind,
            description_de="Text",
            description_en="Text",
        )
    normal = ProtectionType.objects.create(name_de="Normal", letter_de="N")
    fire = ProtectionType.objects.create(name_de="Feuer", letter_de="F")
    FoeProtection.objects.create(foe=foe, protection_type=normal, value=2)
    FoeProtection.objects.create(foe=foe, protection_type=fire, value=1)
    return normal, fire


class FoePanelTest(FoePanelFixtures):
    """The GM's panel of a foe token in the table's fly-in."""

    def get_panel(self, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.get(
            reverse("table:foe_panel", kwargs={"pk": pk or self.token.pk})
        )

    def test_gm_opens_the_panel(self):
        response = self.get_panel(self.gm)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        # The table config has the panel's URL template.
        config = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        ).context["config"]
        self.assertEqual(
            config["foe_panel_url"].replace("{id}", str(self.token.pk)),
            reverse("table:foe_panel", kwargs={"pk": self.token.pk}),
        )

    def test_the_head_links_the_foes_page_where_it_has_one(self):
        def new_tab_link():
            return (
                self.get_panel(self.gm)
                .content.decode()
                .count(f'href="{self.foe.get_absolute_url()}" target="_blank"')
            )

        # No page: in no extension, so its page does not show it.
        self.assertEqual(new_tab_link(), 0)
        self.foe.extensions.add(self.campaign.world_extension)
        self.assertEqual(new_tab_link(), 1)
        # A homebrew foe has no page.
        Foe.objects.filter(pk=self.foe.pk).update(is_homebrew=True)
        self.assertEqual(new_tab_link(), 0)

    def test_panel_shows_the_tokens_health_and_rolls_on_the_token(self):
        response = self.get_panel(self.gm)
        context = response.context
        self.assertEqual((context["health"], context["max_health"]), (9, 14))
        self.assertEqual(context["gauge"]["level"], "high")
        self.assertEqual(context["gauge"]["notches"], [True] * 9 + [False] * 5)
        self.assertEqual([str(r) for r in context["resistances"]], ["Cold"])
        self.assertEqual([str(w) for w in context["weaknesses"]], ["Fire"])
        self.assertContains(response, "Cold")
        self.assertContains(response, "Fire")

        # Strength, dexterity, mind, initiative and the action all roll for the
        # campaign, with the dice landing on the token.
        rolls = DiceRolls(response.content.decode()).rolls
        self.assertEqual(
            [roll["data-dice-roll"] for roll in rolls],
            ["5d6", "3d6", "1d6", "3d6", "7d6"],
        )
        for roll in rolls:
            with self.subTest(roll=roll["data-dice-header"]):
                self.assertEqual(roll["data-dice-campaign"], str(self.campaign.pk))
                self.assertEqual(roll["data-dice-foe-token"], str(self.token.pk))
                self.assertNotIn("data-dice-character", roll)
                self.assertTrue(roll["data-dice-header"])
                self.assertTrue(roll["data-dice-description"])

    def test_panel_shows_role_tier_motives_features_and_protection_only_when_set(self):
        plain = FoeBlocks(self.get_panel(self.gm).content.decode())
        self.assertEqual(
            (plain.badges, plain.motives, plain.features, plain.protection),
            ([], 0, [], {}),
        )

        normal, fire = equip_foe(self.foe)
        response = self.get_panel(self.gm)
        blocks = FoeBlocks(response.content.decode())
        self.assertIn("is-bruiser", blocks.badges[0])
        self.assertIn("is-tier-3", blocks.badges[1])
        self.assertEqual(blocks.motives, 1)
        self.assertEqual(blocks.features, ["passive", "action", "reaction"])
        # A token shows the foe's full protection, then what it has spent.
        self.assertEqual(
            blocks.protection, {str(normal.pk): [2, 0], str(fire.pk): [1, 0]}
        )
        self.token.data = {**self.token.data, "protection_used": {str(fire.pk): 1}}
        self.token.save()
        spent = FoeBlocks(self.get_panel(self.gm).content.decode())
        self.assertEqual(
            spent.protection, {str(normal.pk): [2, 0], str(fire.pk): [0, 1]}
        )

        # The GM spends and restores the token's own points, keyed by the token.
        def url(name, kind=None):
            kwargs = {"pk": self.token.pk}
            if kind:
                kwargs["protection_type_pk"] = kind.pk
            return reverse(f"table:foe_protection_{name}", kwargs=kwargs)

        self.assertEqual(
            [(control[1], control[2]) for control in spent.controls],
            [
                (url("spend", normal), f"foe-health-protection-{normal.pk}-1"),
                (url("spend", normal), f"foe-health-protection-{normal.pk}-2"),
                (url("restore", fire), f"foe-health-protection-{fire.pk}-1"),
                (url("restore_all"), "foe-health-protection-restore-all"),
            ],
        )
        # Features roll nothing: the panel keeps its five rolls.
        self.assertEqual(blocks.rolls_in_features, 0)
        self.assertEqual(len(DiceRolls(response.content.decode()).rolls), 5)

        # Who may not open the panel sees none of it.
        response = self.get_panel(self.player)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(FoeBlocks(response.content.decode()).features, [])

    @override_settings(ROOT_URLCONF=__name__)
    def test_protection_controls_spend_ready_tokens_and_restore_spent_ones(self):
        normal, fire = equip_foe(self.foe)
        context = {
            "foe": self.foe,
            "protection_spend_url": "spend",
            "protection_restore_url": "restore",
            "protection_restore_all_url": "restore_all",
            "protection_owner": 7,
            "protection_focus_id": "foe-health",
        }
        blocks = FoeBlocks(
            render_to_string(
                "rules/_foe_protection.html",
                {**context, "protection_used": {str(fire.pk): 1}},
            )
        )
        self.assertEqual(
            blocks.protection, {str(normal.pk): [2, 0], str(fire.pk): [0, 1]}
        )
        # Each token by its place in the row, so the focus stays in place.
        self.assertEqual(
            blocks.controls,
            [
                (
                    "sidebar-token",
                    f"/spend/7/{normal.pk}/",
                    f"foe-health-protection-{normal.pk}-1",
                ),
                (
                    "sidebar-token",
                    f"/spend/7/{normal.pk}/",
                    f"foe-health-protection-{normal.pk}-2",
                ),
                (
                    "sidebar-token is-used",
                    f"/restore/7/{fire.pk}/",
                    f"foe-health-protection-{fire.pk}-1",
                ),
                (
                    "btn btn-outline-primary btn-sm foe-protection-restore",
                    "/restore-all/7/",
                    "foe-health-protection-restore-all",
                ),
            ],
        )
        # Nothing spent: "Restore all" has nothing to do.
        blocks = FoeBlocks(render_to_string("rules/_foe_protection.html", context))
        self.assertEqual(
            blocks.controls[-1][0],
            "btn btn-outline-primary btn-sm foe-protection-restore disabled",
        )

    def test_health_gauge_follows_the_token_bar(self):
        cases = [
            # value, maximum, level, filled notches, notches
            (1, 1, "high", 1, 1),
            (0, 12, "out", 0, 12),
            (9, 14, "high", 9, 14),
            (5, 14, "mid", 5, 14),
            (3, 16, "low", 3, 16),
            (40, 40, "high", 25, 25),
            (21, 40, "high", 14, 25),
            (1, 40, "low", 1, 25),
        ]
        for value, maximum, level, filled, count in cases:
            with self.subTest(value=value, maximum=maximum):
                gauge = health_gauge(value, maximum)
                self.assertEqual(gauge["level"], level)
                self.assertEqual(len(gauge["notches"]), count)
                self.assertEqual(sum(gauge["notches"]), filled)
                self.assertEqual(gauge["notches"][:filled], [True] * filled)

    def test_player_outsider_and_anonymous_are_refused(self):
        self.assertEqual(self.get_panel().status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.get_panel(user).status_code, 403)
        # Even as the GM of another campaign.
        other = Campaign.objects.create(
            name="Other",
            created_by=self.outsider,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        self.assertTrue(other.may_edit(self.outsider))
        self.assertEqual(self.get_panel(self.outsider).status_code, 403)

        # Unknown and non-foe tokens are not found.
        character_token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, layer="tokens"
        )
        for pk in (uuid.uuid4(), character_token.pk):
            with self.subTest(pk=pk):
                self.assertEqual(self.get_panel(self.gm, pk=pk).status_code, 404)


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class TokenHealthTest(FoePanelFixtures):
    """``table:foe_health``: GM only, clamped, on the token's own health."""

    def post(self, mode, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.post(
            reverse(
                "table:foe_health", kwargs={"pk": pk or self.token.pk, "mode": mode}
            )
        )

    def health(self):
        self.token.refresh_from_db()
        return self.token.data["health"]

    def set_health(self, value, maximum=14):
        self.token.data = {
            **self.token.data,
            "health": {"value": value, "max": maximum},
        }
        self.token.save()

    def test_a_token_without_health_starts_from_the_foes_health(self):
        self.token.data = {"shape": "round"}
        self.token.save()
        self.assertEqual(self.post("wound", self.gm).json()["health"], 13)
        self.token.refresh_from_db()
        self.assertEqual(
            self.token.data, {"shape": "round", "health": {"value": 13, "max": 14}}
        )

    def test_get_and_unknown_modes_or_tokens_are_rejected(self):
        # Players, outsiders and anonymous users are refused.
        self.assertEqual(self.post("wound").status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.post("wound", user).status_code, 403)
        self.assertEqual(self.health(), {"value": 9, "max": 14})

        self.client.force_login(self.gm)
        url = reverse("table:foe_health", kwargs={"pk": self.token.pk, "mode": "wound"})
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.post("kill", self.gm).status_code, 404)
        self.assertEqual(self.post("wound", self.gm, pk=uuid.uuid4()).status_code, 404)
        self.assertEqual(self.health(), {"value": 9, "max": 14})

    def test_gm_wounds_and_heals_only_the_token_and_broadcasts_it(self):
        from apps.table import protocol

        other = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            foe=self.foe,
            data={"health": {"value": 14, "max": 14}},
        )
        self.client.force_login(self.gm)
        with (
            patch.object(protocol, "group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
            CaptureQueriesContext(connection) as queries,
        ):
            response = self.post("wound")
        self.assertEqual(response.json(), {"status": "ok", "health": 8, "max": 14})
        groups = [call.args[0] for call in group_send.call_args_list]
        self.assertEqual(groups, [self.table.gm_group, self.table.players_group])
        message = group_send.call_args_list[0].args[1]
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["data"]["health"], {"value": 8, "max": 14})
        # Only the token row is locked: not the table, the campaign or the rules foe,
        # which other requests share.
        locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertEqual(len(locks), 1)
        self.assertTrue(
            locks[0].endswith('FOR UPDATE OF "table_tableobject"'), locks[0]
        )
        # Two tokens of one foe keep their own health.
        other.refresh_from_db()
        self.assertEqual(other.data["health"], {"value": 14, "max": 14})
        self.assertEqual(self.health(), {"value": 8, "max": 14})

        self.post("heal")
        self.post("heal")
        self.assertEqual(self.health(), {"value": 10, "max": 14})

        # Health stays between zero and the token's maximum; unchanged, it is not
        # broadcast.
        self.set_health(14)
        self.assertEqual(self.post("heal").json()["health"], 14)
        self.set_health(0)
        with (
            patch.object(protocol, "group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(self.post("wound").json()["health"], 0)
        group_send.assert_not_called()


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class TokenProtectionTest(FoePanelFixtures):
    """``table:foe_protection_*``: the GM spends and restores a foe token's
    own protection in ``data.protection_used``, bounded by the foe's."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import ProtectionType

        super().setUpTestData()
        cls.normal = ProtectionType.objects.create(name_de="Normal", letter_de="N")
        cls.fire = ProtectionType.objects.create(name_de="Feuer", letter_de="F")
        cls.poison = ProtectionType.objects.create(name_de="Gift", letter_de="G")
        cls.foe.foeprotection_set.create(protection_type=cls.normal, value=2)
        cls.foe.foeprotection_set.create(protection_type=cls.fire, value=1)
        cls.foe.foefeature_set.create(name_de="Rudel", description_de="Zu viert.")

    def post(self, action, kind=None, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        kwargs = {"pk": pk or self.token.pk}
        if kind is not None:
            kwargs["protection_type_pk"] = kind.pk
        name = action.replace("-", "_")
        return self.client.post(reverse(f"table:foe_protection_{name}", kwargs=kwargs))

    def spent(self):
        self.token.refresh_from_db()
        return self.token.data.get("protection_used")

    def test_gm_spends_and_restores_within_the_foes_protection(self):
        from apps.table import protocol

        other = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, layer="tokens", foe=self.foe
        )
        self.client.force_login(self.gm)
        with (
            patch.object(protocol, "group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
            CaptureQueriesContext(connection) as queries,
        ):
            response = self.post("spend", self.normal)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "protection": [
                    {
                        "protection_type": self.normal.pk,
                        "value": 2,
                        "used": 1,
                        "available": 1,
                    },
                    {
                        "protection_type": self.fire.pk,
                        "value": 1,
                        "used": 0,
                        "available": 1,
                    },
                ],
            },
        )
        # Only the token row is locked.
        locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertEqual(len(locks), 1)
        self.assertTrue(locks[0].endswith('FOR UPDATE OF "table_tableobject"'))
        # The GM alone hears of it: the players' view of the token (without
        # its spent points) does not change.
        (gm_call,) = group_send.call_args_list
        self.assertEqual(gm_call.args[0], self.table.gm_group)
        self.assertEqual(
            gm_call.args[1]["object"]["data"]["protection_used"],
            {str(self.normal.pk): 1},
        )

        # Spending stops at the foe's value, restoring at nothing spent; the
        # other token of the foe keeps its own.
        for _click in range(3):
            self.post("spend", self.normal)
        self.post("spend", self.fire)
        self.assertEqual(self.spent(), {str(self.normal.pk): 2, str(self.fire.pk): 1})
        self.post("restore", self.fire)
        self.post("restore", self.fire)
        self.assertEqual(self.spent(), {str(self.normal.pk): 2})
        other.refresh_from_db()
        self.assertNotIn("protection_used", other.data)

        # A kind the foe lacks is refused and changes nothing.
        response = self.post("spend", self.poison)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"])

        # Unchanged, nothing is broadcast.
        with (
            patch.object(protocol, "group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.post("restore", self.fire)
        group_send.assert_not_called()

        response = self.post("restore-all")
        self.assertEqual([row["used"] for row in response.json()["protection"]], [0, 0])
        self.assertEqual(self.spent(), {})

    def test_junk_in_the_token_data_counts_as_nothing_spent(self):
        self.client.force_login(self.gm)
        # (A float infinity, junk too, never reaches the JSON column.)
        for junk in ([1, 2], "x", 5, None, {str(self.normal.pk): "2", "x": True}):
            with self.subTest(junk=junk):
                self.token.data = {**self.token.data, "protection_used": junk}
                self.token.save()
                panel = self.client.get(
                    reverse("table:foe_panel", kwargs={"pk": self.token.pk})
                )
                self.assertEqual(
                    [row.used for row in panel.context["protection_rows"]], [0, 0]
                )
                response = self.post("spend", self.normal)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.spent(), {str(self.normal.pk): 1})

    def test_only_the_gm_of_the_table_changes_it(self):
        self.assertEqual(self.post("spend", self.normal).status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                for action, kind in (
                    ("spend", self.normal),
                    ("restore", self.normal),
                    ("restore-all", None),
                ):
                    self.assertEqual(self.post(action, kind, user).status_code, 403)
        self.client.force_login(self.gm)
        url = reverse(
            "table:foe_protection_spend",
            kwargs={"pk": self.token.pk, "protection_type_pk": self.normal.pk},
        )
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(
            self.post("spend", self.normal, pk=uuid.uuid4()).status_code, 404
        )
        self.assertIsNone(self.spent())

    def test_the_panel_loads_features_and_protection_once(self):
        self.token.data = {
            **self.token.data,
            "protection_used": {str(self.fire.pk): 1},
        }
        self.token.save()
        self.client.force_login(self.gm)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                reverse("table:foe_panel", kwargs={"pk": self.token.pk})
            )
        # The rows the protection block renders are the view's, with the
        # token's spent points.
        self.assertEqual(
            [
                (row.protection_type, row.value, row.used)
                for row in response.context["protection_rows"]
            ],
            [(self.normal, 2, 0), (self.fire, 1, 1)],
        )
        html = response.content.decode()
        for kind in (self.normal, self.fire):
            self.assertIn(f'data-protection-type="{kind.pk}"', html)
        self.assertIn("Rudel", html)
        # Features and protection are read once each, by the view's prefetch.
        for table in ("rules_foefeature", "rules_foeprotection"):
            with self.subTest(table=table):
                self.assertEqual(
                    sum(f'FROM "{table}"' in query["sql"] for query in queries), 1
                )

    def test_no_client_patch_writes_the_spent_protection(self):
        from apps.table import operations

        self.token.data = {
            **self.token.data,
            "protection_used": {str(self.normal.pk): 1},
        }
        self.token.save()
        # Neither an update nor a new token of the GM sets or clears it.
        operations.update_object(
            self.table,
            str(self.token.pk),
            {"data": {"protection_used": {str(self.normal.pk): 2}, "shape": "square"}},
        )
        self.assertEqual(self.spent(), {str(self.normal.pk): 1})
        self.assertEqual(self.token.data["shape"], "square")
        self.foe.extensions.add(self.campaign.world_extension)
        new = operations.create_object(
            self.table,
            self.gm,
            TableObject.KIND_TOKEN,
            {"foe_id": self.foe.pk, "data": {"protection_used": {"1": 5}}},
        )
        self.assertNotIn("protection_used", new.data)

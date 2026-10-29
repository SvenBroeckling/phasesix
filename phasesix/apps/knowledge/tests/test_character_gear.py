from apps.armory.models import (
    CurrencyMap,
    CurrencyMapUnit,
    Item,
    ItemType,
    RiotGear,
    RiotGearType,
    Weapon,
    WeaponModification,
    WeaponModificationType,
    WeaponType,
)
from apps.body_modifications.models import (
    BodyModification,
    BodyModificationSocketLocation,
    BodyModificationType,
    SocketLocation,
)
from apps.knowledge.tests.test_data import DataTestCase
from apps.rules.models import Extension


class GearTestCase(DataTestCase):
    """``self.pc`` plays in the ``Ashes`` world and has 100 coins."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.world = cls.campaign.world_extension
        cls.pc.extensions.add(cls.world)
        cls.elsewhere = Extension.objects.create(
            name_de="Elsewhere", identifier="elsewhere", is_active=True
        )
        cls.coin = CurrencyMapUnit.objects.create(
            currency_map=cls.pc.currency_map, name_de="Coin", value=1, is_common=True
        )
        cls.gold = CurrencyMapUnit.objects.create(
            currency_map=cls.pc.currency_map, name_de="Gold", value=10
        )
        cls.purse = cls.pc.charactercurrency_set.create(
            currency_map_unit=cls.coin, quantity=100
        )

    @classmethod
    def scoped(cls, obj, extension=None):
        obj.extensions.add(extension or cls.world)
        return obj

    def path(self, relation, name="index.md", character=None):
        return f"/characters/{(character or self.pc).slug}/{relation}/{name}"

    def add(self, relation, **fields):
        """The path of the row that writing ``fields`` to the list saved."""
        text = self.call("write", path=self.path(relation), fields=fields)
        return text.removeprefix("Saved ")

    def refused(self, path, fields, token=None):
        return self.call(
            "write", token=token, expect_error=True, path=path, fields=fields
        )

    def coins(self):
        self.purse.refresh_from_db()
        return self.purse.quantity


class WeaponsTest(GearTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.blades = WeaponType.objects.create(name_de="Blades", name_en="Blades")
        cls.bows = WeaponType.objects.create(name_de="Bows", name_en="Bows")
        cls.sword = cls.scoped(cls.weapon("Sword", cls.blades, price=30))
        cls.bow = cls.scoped(cls.weapon("Bow", cls.bows, price=20))
        cls.foreign = cls.scoped(cls.weapon("Laser", cls.blades), cls.elsewhere)
        cls.homebrew = cls.weapon(
            "Table blade", cls.blades, is_homebrew=True, homebrew_campaign=cls.campaign
        )
        sight = WeaponModificationType.objects.create(
            name_de="Sight", name_en="Sight", unique_equip=True
        )
        extra = WeaponModificationType.objects.create(name_de="Extra", name_en="Extra")
        cls.edge = cls.modification("Edge", extra, cls.blades)
        cls.rune = cls.modification("Rune", sight, cls.blades)
        cls.mark = cls.modification("Mark", sight, cls.blades)
        cls.string = cls.modification("String", extra, cls.bows)
        cls.alien = cls.modification("Alien", extra, cls.blades, cls.elsewhere)

    @classmethod
    def weapon(cls, name, weapon_type, price=10, **kwargs):
        return Weapon.objects.create(
            name_de=name,
            name_en=name,
            type=weapon_type,
            weight=1,
            price=price,
            **kwargs,
        )

    @classmethod
    def modification(cls, name, mod_type, weapon_type, extension=None):
        mod = WeaponModification.objects.create(
            name_de=name, name_en=name, type=mod_type, price=5
        )
        mod.available_for_weapon_types.add(weapon_type)
        return cls.scoped(mod, extension)

    def test_available_lists_the_sheet_scope_with_prices(self):
        text = self.call("read", path=self.path("weapons", "available.md"))
        self.assertIn(f"* Sword - id {self.sword.pk}; Blades, price 30.00", text)
        self.assertIn(f"Bow - id {self.bow.pk}", text)
        self.assertIn(f"Table blade - id {self.homebrew.pk}", text)
        self.assertIn("Money available: 100 Coin.", text)
        self.assertNotIn("Laser", text)

    def test_add_buy_read_and_remove_a_weapon(self):
        path = self.add("weapons", id=self.sword.pk, buy=True)
        row = self.pc.characterweapon_set.get()
        self.assertEqual(path, self.path("weapons", f"{row.pk}.md"))
        self.assertEqual(self.coins(), 70)
        self.add("weapons", id=self.sword.pk)
        self.assertEqual(self.coins(), 70)
        self.assertEqual(self.pc.characterweapon_set.count(), 2)

        text = self.call("read", path=path)
        self.assertIn('type: "character-weapon"', text)
        self.assertIn(f"catalog_id: {self.sword.pk}", text)
        self.assertIn('"modifications": "The list', text)
        self.assertIn(f"{self.rune.pk} (Rune, Sight, one per weapon, price 5.00)", text)
        self.assertNotIn("String", text)
        self.assertNotIn("Alien", text)
        self.assertIn(
            f"/characters/{self.pc.slug}/weapons/index.md",
            self.call("read", path=f"/characters/{self.pc.slug}"),
        )

        self.call("delete", path=path)
        self.assertFalse(self.pc.characterweapon_set.filter(pk=row.pk).exists())

    def test_out_of_scope_weapons_are_refused(self):
        for pk in (self.foreign.pk, 0):
            with self.subTest(pk=pk):
                text = self.refused(self.path("weapons"), {"id": pk})
                self.assertIn("available.md", text)
        self.assertFalse(self.pc.characterweapon_set.exists())

    def test_modifications_replace_the_list_within_the_sheet_scope(self):
        row = self.pc.characterweapon_set.create(weapon=self.sword)
        path = self.path("weapons", f"{row.pk}.md")
        self.call(
            "write", path=path, fields={"modifications": [self.edge.pk, self.rune.pk]}
        )
        self.assertEqual(set(row.modifications.all()), {self.edge, self.rune})
        self.call("write", path=path, fields={"modifications": [self.mark.pk]})
        self.assertEqual(list(row.modifications.all()), [self.mark])
        self.assertIn('modifications: ["Mark"]', self.call("read", path=path))

        text = self.refused(path, {"modifications": [self.rune.pk, self.mark.pk]})
        self.assertIn("only one modification of the type Sight", text)
        for mod in (self.string, self.alien):
            with self.subTest(mod=str(mod)):
                text = self.refused(path, {"modifications": [mod.pk]})
                self.assertIn(f"no id {mod.pk}; use an id from", text)
        self.assertIn("expected a list", self.refused(path, {"modifications": 3}))
        self.assertEqual(list(row.modifications.all()), [self.mark])

    def test_condition_is_writable_within_range(self):
        row = self.pc.characterweapon_set.create(weapon=self.sword)
        path = self.path("weapons", f"{row.pk}.md")
        self.call("write", path=path, fields={"condition": 60})
        row.refresh_from_db()
        self.assertEqual(row.condition, 60)
        for value, message in (
            (101, "condition: must be from 0 to 100"),
            (-1, "condition: must be from 0 to 100"),
            ("x", "integer"),
        ):
            with self.subTest(value=value):
                self.assertIn(message, self.refused(path, {"condition": value}))
        text = self.refused(path, {"capacity_used": 0})
        self.assertIn("unknown field 'capacity_used'", text)
        row.refresh_from_db()
        self.assertEqual(row.condition, 60)

    def test_only_editors_change_weapons(self):
        row = self.pc.characterweapon_set.create(weapon=self.sword)
        row_path = self.path("weapons", f"{row.pk}.md")
        token = self.outsider_token
        self.refused(self.path("weapons"), {"id": self.bow.pk}, token=token)
        self.refused(row_path, {"condition": 10}, token=token)
        self.call("delete", token=token, expect_error=True, path=row_path)
        self.assertEqual(list(self.pc.characterweapon_set.all()), [row])
        row.refresh_from_db()
        self.assertEqual(row.condition, 100)


class ArmorTest(GearTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        vests = RiotGearType.objects.create(name_de="Vests", name_en="Vests")
        cls.vest = cls.scoped(
            RiotGear.objects.create(
                name_de="Vest", name_en="Vest", type=vests, weight=1, price=40
            )
        )
        cls.foreign = cls.scoped(
            RiotGear.objects.create(
                name_de="Forcefield",
                name_en="Forcefield",
                type=vests,
                weight=1,
                price=1,
            ),
            cls.elsewhere,
        )

    def test_add_buy_equip_and_remove_armor(self):
        text = self.call("read", path=self.path("armor", "available.md"))
        self.assertIn(f"Vest - id {self.vest.pk}; Vests, price 40.00", text)
        self.assertNotIn("Forcefield", text)

        path = self.add("armor", id=self.vest.pk, buy=True)
        self.assertEqual(self.coins(), 60)
        row = self.pc.characterriotgear_set.get()
        self.assertTrue(row.is_equipped)
        self.call("write", path=path, fields={"is_equipped": False, "condition": 50})
        row.refresh_from_db()
        self.assertEqual((row.is_equipped, row.condition), (False, 50))
        text = self.call("read", path=path)
        self.assertIn('type: "character-armor"', text)
        self.assertIn("is_equipped: false", text)
        self.assertIn("is_equipped", self.call("read", path=path).split("---")[1])

        self.assertIn("expected", self.refused(path, {"is_equipped": "no"}))
        self.call("delete", path=path)
        self.assertFalse(self.pc.characterriotgear_set.exists())

    def test_buying_without_money_is_refused(self):
        self.purse.quantity = 10
        self.purse.save()
        text = self.refused(self.path("armor"), {"id": self.vest.pk, "buy": True})
        self.assertIn("Not enough money to buy Vest (price 40.00)", text)
        self.assertFalse(self.pc.characterriotgear_set.exists())
        self.assertEqual(self.coins(), 10)

    def test_out_of_scope_armor_is_refused(self):
        self.refused(self.path("armor"), {"id": self.foreign.pk})
        self.assertFalse(self.pc.characterriotgear_set.exists())


class ItemsTest(GearTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        gear = ItemType.objects.create(name_de="Gear", name_en="Gear")
        cls.rope = cls.scoped(cls.item("Rope", gear, price=3))
        cls.backpack = cls.scoped(cls.item("Backpack", gear, is_container=True))
        cls.foreign = cls.scoped(cls.item("Gadget", gear), cls.elsewhere)

    @classmethod
    def item(cls, name, item_type, price=1, **kwargs):
        return Item.objects.create(
            name_de=name, name_en=name, type=item_type, weight=1, price=price, **kwargs
        )

    def test_quantity_and_buying_charge_per_item(self):
        text = self.call("read", path=self.path("items"))
        self.assertIn("`quantity`: How many", text)
        self.assertIn("`buy`: true pays the price", text)
        path = self.add("items", id=self.rope.pk, quantity=3, buy=True)
        self.assertEqual(self.coins(), 91)
        row = self.pc.characteritem_set.get()
        self.assertEqual(row.quantity, 3)
        self.assertEqual(self.add("items", id=self.rope.pk), path)
        row.refresh_from_db()
        self.assertEqual(row.quantity, 4)
        self.assertIn("quantity 4", self.call("read", path=self.path("items")))

        self.purse.quantity = 5
        self.purse.save()
        text = self.refused(
            self.path("items"), {"id": self.rope.pk, "quantity": 2, "buy": True}
        )
        self.assertIn("Not enough money to buy 2 Rope (price 6.00)", text)
        for quantity in (0, "2", True, 2**31):
            with self.subTest(quantity=quantity):
                text = self.refused(
                    self.path("items"), {"id": self.rope.pk, "quantity": quantity}
                )
                self.assertIn("quantity:", text)
        text = self.refused(
            self.path("items"), {"id": self.rope.pk, "quantity": 1_000_000}
        )
        self.assertIn(
            "quantity: reader's character already has 4 Rope; at most 1000000", text
        )
        row.refresh_from_db()
        self.assertEqual(row.quantity, 4)
        self.assertEqual(self.coins(), 5)

    def test_items_go_into_containers(self):
        backpack_path = self.add("items", id=self.backpack.pk)
        backpack = self.pc.characteritem_set.get(item=self.backpack)
        self.assertNotEqual(self.add("items", id=self.backpack.pk), backpack_path)
        self.assertEqual(
            self.pc.characteritem_set.filter(item=self.backpack).count(), 2
        )

        loose = self.add("items", id=self.rope.pk)
        packed = self.add("items", id=self.rope.pk, container=backpack.pk)
        self.assertNotEqual(loose, packed)
        text = self.call("read", path=packed)
        self.assertIn(f'container: "{backpack_path}"', text)
        self.assertIn(f"{backpack.pk} (Backpack)", text)

        loose_row = self.pc.characteritem_set.get(item=self.rope, in_container=None)
        self.call("write", path=loose, fields={"container": backpack.pk, "quantity": 2})
        loose_row.refresh_from_db()
        self.assertEqual((loose_row.in_container, loose_row.quantity), (backpack, 2))
        self.call("write", path=loose, fields={"container": None})
        loose_row.refresh_from_db()
        self.assertIsNone(loose_row.in_container)

    def test_containers_and_wrong_container_ids_are_refused(self):
        self.add("items", id=self.backpack.pk)
        backpack = self.pc.characteritem_set.get()
        rope_path = self.add("items", id=self.rope.pk)
        rope = self.pc.characteritem_set.get(item=self.rope)
        other_backpack = self.other_pc.characteritem_set.create(item=self.backpack)
        for container in (rope.pk, other_backpack.pk, "x"):
            with self.subTest(container=container):
                text = self.refused(rope_path, {"container": container})
                self.assertIn("container:", text)
        text = self.refused(
            self.path("items"), {"id": self.backpack.pk, "container": backpack.pk}
        )
        self.assertIn("is a container and cannot be put into another one", text)
        backpack_path = self.path("items", f"{backpack.pk}.md")
        self.assertNotIn('"container"', self.call("read", path=backpack_path))
        text = self.refused(backpack_path, {"container": backpack.pk})
        self.assertIn("unknown field 'container'; writable: quantity", text)
        for quantity in (0, 1_000_001):
            text = self.refused(rope_path, {"quantity": quantity})
            self.assertIn("quantity: must be from 1 to 1000000", text)
        rope.refresh_from_db()
        self.assertIsNone(rope.in_container)

    def test_out_of_scope_items_are_refused(self):
        self.refused(self.path("items"), {"id": self.foreign.pk})
        self.assertFalse(self.pc.characteritem_set.exists())


class BodyModificationsTest(GearTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        implants = BodyModificationType.objects.create(
            name_de="Implants", name_en="Implants"
        )
        cls.head = SocketLocation.objects.create(
            name_de="Head", name_en="Head", identifier="head"
        )
        cls.torso = SocketLocation.objects.create(
            name_de="Torso", name_en="Torso", identifier="torso"
        )
        cls.eye = cls.scoped(cls.modification("Eye", implants, price=25))
        BodyModificationSocketLocation.objects.create(
            body_modification=cls.eye, socket_location=cls.head, socket_amount=2
        )
        cls.socketless = cls.scoped(cls.modification("Ghost", implants))

    @classmethod
    def modification(cls, name, mod_type, price=1):
        return BodyModification.objects.create(
            name_de=name,
            name_en=name,
            description_de=name,
            description_en=name,
            type=mod_type,
            price=price,
        )

    def test_available_lists_the_sockets(self):
        text = self.call("read", path=self.path("body-modifications", "available.md"))
        self.assertIn(
            f"Eye - id {self.eye.pk}; Implants, price 25.00; sockets: Head "
            f"(id {self.head.pk}, 2 sockets)",
            text,
        )
        self.assertNotIn("Ghost", text)

    def test_add_into_a_socket_and_switch_it_off(self):
        path = self.add(
            "body-modifications", id=self.eye.pk, socket_location=self.head.pk, buy=True
        )
        self.assertEqual(self.coins(), 75)
        row = self.pc.characterbodymodification_set.get()
        self.assertEqual((row.socket_location, row.socket_amount), (self.head, 2))
        self.call("write", path=path, fields={"is_active": False})
        row.refresh_from_db()
        self.assertFalse(row.is_active)
        text = self.call("read", path=path)
        self.assertIn('socket_location: "Head"', text)
        self.assertIn("is_active: false", text)
        text = self.refused(path, {"socket_location": self.torso.pk})
        self.assertIn("unknown field 'socket_location'", text)
        self.call("delete", path=path)
        self.assertFalse(self.pc.characterbodymodification_set.exists())

    def test_wrong_sockets_are_refused_with_the_choices(self):
        for socket in (self.torso.pk, None, "head"):
            with self.subTest(socket=socket):
                fields = {"id": self.eye.pk}
                if socket is not None:
                    fields["socket_location"] = socket
                text = self.refused(self.path("body-modifications"), fields)
                self.assertIn(
                    f"socket locations of Eye: Head (id {self.head.pk}, 2 sockets)",
                    text,
                )
        self.assertFalse(self.pc.characterbodymodification_set.exists())
        self.assertEqual(self.coins(), 100)


class CurrenciesTest(GearTestCase):
    def test_units_of_the_currency_map_are_added_and_set(self):
        foreign = CurrencyMapUnit.objects.create(
            currency_map=CurrencyMap.objects.create(name="Shells"), name_de="Shell"
        )
        text = self.call("read", path=self.path("currencies", "available.md"))
        self.assertIn(f"Gold - id {self.gold.pk}; worth 10.00", text)
        self.assertNotIn("Coin", text)
        self.assertNotIn("Shell", text)
        self.assertIn("100", self.call("read", path=self.path("currencies")))

        text = self.refused(
            self.path("currencies"), {"id": self.gold.pk, "quantity": 2**31}
        )
        self.assertIn("quantity: must be from 0 to 1000000", text)
        path = self.add("currencies", id=self.gold.pk, quantity=3)
        row = self.pc.charactercurrency_set.get(currency_map_unit=self.gold)
        self.assertEqual(row.quantity, 3)
        self.call("write", path=path, fields={"quantity": 0})
        row.refresh_from_db()
        self.assertEqual(row.quantity, 0)
        for quantity in (-1, 1_000_001):
            text = self.refused(path, {"quantity": quantity})
            self.assertIn("quantity: must be from 0 to 1000000", text)

        text = self.refused(self.path("currencies"), {"id": self.coin.pk})
        self.assertIn("already has this currency", text)
        self.refused(self.path("currencies"), {"id": foreign.pk})
        self.assertFalse(
            self.pc.charactercurrency_set.filter(currency_map_unit=foreign)
        )

        purse_path = self.path("currencies", f"{self.purse.pk}.md")
        text = self.call("read", path=purse_path)
        self.assertIn("is_common: true", text)
        self.call("write", path=purse_path, fields={"quantity": 7})
        self.assertEqual(self.coins(), 7)
        self.call("delete", path=purse_path)
        self.assertFalse(self.pc.charactercurrency_set.filter(pk=self.purse.pk))

    def test_only_editors_change_money(self):
        purse_path = self.path("currencies", f"{self.purse.pk}.md")
        self.refused(purse_path, {"quantity": 1}, token=self.outsider_token)
        self.refused(
            self.path("currencies"), {"id": self.gold.pk}, token=self.outsider_token
        )
        self.assertEqual(self.coins(), 100)
        self.assertEqual(self.pc.charactercurrency_set.count(), 1)

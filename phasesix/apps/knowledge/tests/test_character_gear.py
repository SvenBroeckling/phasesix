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
from apps.worlds.models import World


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
        cls.foreign = cls.scoped(cls.weapon("Laser", cls.blades), cls.elsewhere)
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

    def test_add_buy_read_and_remove_a_weapon(self):
        for pk in (self.foreign.pk, 0):
            with self.subTest(pk=pk):
                text = self.refused(self.path("weapons"), {"id": pk})
                self.assertIn("available.md", text)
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

    def test_modifications_replace_the_list_within_the_sheet_scope(self):
        row = self.pc.characterweapon_set.create(weapon=self.sword)
        path = self.path("weapons", f"{row.pk}.md")
        self.call(
            "write", path=path, fields={"modifications": [self.edge.pk, self.rune.pk]}
        )
        self.assertEqual(set(row.modifications.all()), {self.edge, self.rune})
        self.call("write", path=path, fields={"modifications": [self.mark.pk]})
        self.assertEqual(list(row.modifications.all()), [self.mark])
        # The gear's world has no page yet, so its documents are closed.
        document = f"/weapon-modifications/{self.mark.pk}.md"
        text = self.call("read", path=path)
        self.assertIn('modifications: ["Mark"]', text)
        self.assertIn("\n* Mark\n", text)
        self.assertNotIn("/weapon-modifications/", text)
        setting = World.objects.create(
            name_de="Welt",
            slug="gear-world",
            extension=self.mark.extensions.get(),
            visibility=World.Visibility.PUBLIC,
        )
        text = self.call("read", path=path)
        self.assertIn(f"\n* [Mark]({document})\n", text)
        self.assertIn(f"price 5.00): {document}", text)
        setting.visibility = World.Visibility.PRIVATE
        setting.save()
        self.assertNotIn("/weapon-modifications/", self.call("read", path=path))

        text = self.refused(path, {"modifications": [self.rune.pk, self.mark.pk]})
        self.assertIn("only one modification of the type Sight", text)
        for mod in (self.string, self.alien):
            with self.subTest(mod=str(mod)):
                text = self.refused(path, {"modifications": [mod.pk]})
                self.assertIn(f"no id {mod.pk}; use an id from", text)
        self.assertIn("expected a list", self.refused(path, {"modifications": 3}))
        self.assertEqual(list(row.modifications.all()), [self.mark])

        self.call("write", path=path, fields={"condition": 60})
        row.refresh_from_db()
        self.assertEqual(row.condition, 60)
        text = self.refused(path, {"condition": 101})
        self.assertIn("condition: must be from 0 to 100", text)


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
        self.assertIn(
            f"[Vest](/riot-gear/{self.vest.pk}.md) - id {self.vest.pk}; Vests, "
            "price 40.00",
            text,
        )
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
        self.refused(self.path("items"), {"id": self.foreign.pk})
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
        cls.eye = cls.scoped(
            cls.modification("Eye", implants, price=25, activation="a")
        )
        BodyModificationSocketLocation.objects.create(
            body_modification=cls.eye, socket_location=cls.head, socket_amount=2
        )
        cls.socketless = cls.scoped(cls.modification("Ghost", implants))
        # The sheet offers body modifications only with the extension bodymod.
        cls.bodymod = Extension.objects.create(
            name_de="Bodymod", name_en="Bodymod", identifier="bodymod", type="x"
        )
        cls.pc.extensions.add(cls.bodymod)

    @classmethod
    def modification(cls, name, mod_type, price=1, **fields):
        return BodyModification.objects.create(
            name_de=name,
            name_en=name,
            description_de=name,
            description_en=name,
            type=mod_type,
            price=price,
            **fields,
        )

    def test_available_lists_the_sockets(self):
        text = self.call("read", path=self.path("body-modifications", "available.md"))
        self.assertIn(
            f"[Eye](/body-modifications/{self.eye.pk}.md) - id {self.eye.pk}; "
            "Implants, price 25.00; sockets: Head "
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
        # An activatable modification comes switched off.
        self.assertFalse(row.is_active)
        self.call("write", path=path, fields={"is_active": True})
        row.refresh_from_db()
        self.assertTrue(row.is_active)
        self.call("write", path=path, fields={"is_active": False})
        row.refresh_from_db()
        self.assertFalse(row.is_active)
        text = self.call("read", path=path)
        self.assertIn('socket_location: "Head"', text)
        self.assertIn("is_active: false", text)
        self.assertIn('power: "off"', text)
        text = self.refused(path, {"socket_location": self.torso.pk})
        self.assertIn("unknown field 'socket_location'", text)
        self.call("delete", path=path)
        self.assertFalse(self.pc.characterbodymodification_set.exists())

    def test_without_bodymod_none_are_offered_and_held_ones_stay(self):
        self.pc.extensions.remove(self.bodymod)
        held = self.pc.characterbodymodification_set.create(
            body_modification=self.eye, socket_location=self.head, socket_amount=2
        )
        note = "that needs the extension bodymod"
        text = self.call("read", path=self.path("body-modifications"))
        self.assertIn(note, text)
        self.assertIn(f"/body-modifications/{held.pk}.md", text)
        text = self.call("read", path=self.path("body-modifications", "available.md"))
        self.assertIn(note, text)
        self.assertNotIn("Eye", text)
        text = self.refused(
            self.path("body-modifications"),
            {"id": self.eye.pk, "socket_location": self.head.pk},
        )
        self.assertIn(note, text)
        self.assertEqual(self.pc.characterbodymodification_set.count(), 1)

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

    def test_a_passive_modification_is_always_on(self):
        lung = self.scoped(self.modification("Lung", self.eye.type))
        BodyModificationSocketLocation.objects.create(
            body_modification=lung, socket_location=self.torso
        )
        path = self.add("body-modifications", id=lung.pk, socket_location=self.torso.pk)
        row = self.pc.characterbodymodification_set.get()
        self.assertTrue(row.is_active)
        text = self.refused(path, {"is_active": False})
        # Passive rows have no switch to write.
        self.assertIn("unknown field 'is_active'; writable: power_priority", text)
        row.refresh_from_db()
        self.assertTrue(row.is_active)

    def test_the_energy_deficit_takes_modifications_offline(self):
        generator = self.modification(
            "Generator", self.eye.type, energy_consumption_ma=-2
        )
        arm = self.modification("Arm", self.eye.type, energy_consumption_ma=2)
        leg = self.modification("Leg", self.eye.type, energy_consumption_ma=1)
        rows = {
            mod.name_en: self.pc.characterbodymodification_set.create(
                body_modification=mod, socket_location=self.torso
            )
            for mod in (generator, arm, leg)
        }
        # 2 mA for 3 wanted: the newest (leg) can't keep power, the arm fits.
        index = self.call("read", path=self.path("body-modifications"))
        self.assertIn(
            "Energy: 2 mA supplied, 2 mA drawn. Offline for lack of energy "
            "(1 mA short), so their modifiers don't count: Leg.",
            index,
        )
        self.assertIn("Torso, 1 mA, offline (not enough energy)", index)
        leg_path = self.path("body-modifications", f"{rows['Leg'].pk}.md")
        text = self.call("read", path=leg_path)
        self.assertIn('power: "offline"', text)
        self.assertIn("power_priority: 0", text)

        # Kept powered first, the leg takes the arm's place.
        self.call("write", path=leg_path, fields={"power_priority": 1})
        text = self.call("read", path=leg_path)
        self.assertIn('power: "on"', text)
        arm_text = self.call(
            "read", path=self.path("body-modifications", f"{rows['Arm'].pk}.md")
        )
        self.assertIn('power: "offline"', arm_text)
        text = self.refused(leg_path, {"power_priority": 5})
        self.assertIn("power_priority", text)


class VehiclesTest(GearTestCase):
    """A character's vehicles (extension vehicles): added and bought like gear, with their state in play,
    installed machinery and spent protection as the row's fields."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from apps.armory.models import ProtectionType
        from apps.vehicles.models import (
            Vehicle,
            VehicleMachinery,
            VehicleMount,
            VehicleType,
        )

        cls.vehicles = Extension.objects.create(
            name_de="Fahrzeuge", identifier="vehicles", type="x"
        )
        cls.pc.extensions.add(cls.vehicles)
        cars = cls.scoped(VehicleType.objects.create(name_de="Autos", name_en="Cars"))
        cls.car = cls.scoped(
            Vehicle.objects.create(
                name_de="Stadtauto",
                name_en="City car",
                type=cars,
                structure=12,
                shields=2,
                price=40,
            )
        )
        cls.normal = ProtectionType.objects.create(name_de="Normal", name_en="Normal")
        cls.car.vehicleprotection_set.create(protection_type=cls.normal, value=2)
        cls.roof = VehicleMount.objects.create(
            vehicle=cls.car, name_de="Dach", name_en="Roof", kind="weapon", size=2
        )
        cls.gun = cls.scoped(
            VehicleMachinery.objects.create(
                name_de="MG-Lafette", name_en="MG mount", kind="weapon", size=2
            )
        )
        cls.cannon = cls.scoped(
            VehicleMachinery.objects.create(
                name_de="Kanone", name_en="Cannon", kind="weapon", size=3
            )
        )

    def test_available_and_bought_with_a_name(self):
        text = self.call("read", path=self.path("vehicles", "available.md"))
        self.assertIn(
            f"[City car](/vehicles/{self.car.pk}.md) - id {self.car.pk}", text
        )
        self.assertIn("speed 3, handling +0, size 2, structure 12", text)
        path = self.add("vehicles", id=self.car.pk, name="Rostlaube", buy=True)
        self.assertEqual(self.coins(), 60)
        row = self.pc.charactervehicle_set.get()
        self.assertEqual((row.vehicle, row.name, row.fuel), (self.car, "Rostlaube", 3))
        text = self.call("read", path=path)
        self.assertIn("structure: 12\nstructure_max: 12", text)
        self.assertIn(f'"id": {self.roof.pk}, "mount": "Roof (Weapon, Medium)"', text)

    def test_the_state_in_play_is_written_within_the_vehicles_values(self):
        path = self.add("vehicles", id=self.car.pk)
        for fields, error in (
            ({"fuel": 4}, "fuel: must be one of 3, 2, 1, or 0"),
            ({"structure_damage": 13}, "structure_damage: must be from 0 to 12"),
            ({"shields_used": 3}, "shields_used: must be from 0 to 2"),
            # The current tempo goes up to the top speed, 3.
            ({"current_speed": 4}, "current_speed: must be from 0 to 3"),
            (
                {"protection_used": [{"protection_type": "Normal", "value": 3}]},
                "protection_used[1].value: must be from 0 to 2",
            ),
            (
                {"machinery": [{"mount": self.roof.pk, "machinery": "Cannon"}]},
                "does not fit the mount",
            ),
        ):
            with self.subTest(fields=fields):
                self.assertIn(error, self.refused(path, fields))
        self.call(
            "write",
            path=path,
            fields={
                "structure_damage": 6,
                "fuel": 1,
                # Checked against the top speed after this write's engine hit.
                "current_speed": 2,
                "engine_hits": 1,
                "is_burning": True,
                "protection_used": [{"protection_type": "Normal", "value": 2}],
                "machinery": [{"mount": self.roof.pk, "machinery": "MG mount"}],
            },
        )
        row = self.pc.charactervehicle_set.get()
        self.assertEqual(
            (row.structure, row.speed, row.fuel, row.is_burning), (6, 2, 1, True)
        )
        installed = row.charactervehiclemachinery_set.get()
        self.assertEqual((installed.mount, installed.machinery), (self.roof, self.gun))
        text = self.call("read", path=path)
        self.assertEqual((row.current_speed, row.current_tempo), (2, 2))
        for line in (
            "speed: 2\ncurrent_speed: 2",
            "is_badly_damaged: true",
            'fuel_gauge: "Reserve"',
            '"machinery": "MG mount", "is_operational": true',
        ):
            self.assertIn(line, text)

    def test_the_campaigns_hidden_machinery_only_for_its_game_master(self):
        from apps.vehicles.models import VehicleMachinery

        hidden = VehicleMachinery.objects.create(
            name_de="Geheimwaffe",
            name_en="Secret gun",
            kind="weapon",
            size=1,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
            visible_to_players=False,
        )
        path = self.add("vehicles", id=self.car.pk)
        install = {"machinery": [{"mount": self.roof.pk, "machinery": hidden.pk}]}
        # The player can neither install it by id nor by its exact name.
        for value in (hidden.pk, "Secret gun"):
            with self.subTest(value=value):
                install["machinery"][0]["machinery"] = value
                self.assertIn("no choice", self.refused(path, install))
        self.assertFalse(
            self.pc.charactervehicle_set.get().charactervehiclemachinery_set.exists()
        )
        self.call("write", token=self.gm_token, path=path, fields=install)
        self.assertEqual(
            self.pc.charactervehicle_set.get()
            .charactervehiclemachinery_set.get()
            .machinery,
            hidden,
        )

    def test_added_with_its_default_machinery_and_its_modifiers(self):
        from apps.vehicles.models import VehicleMachinery, VehicleMount

        plating = self.scoped(
            VehicleMachinery.objects.create(
                name_de="Zusatzpanzerung",
                name_en="Extra plating",
                kind="armor",
                size=1,
                handling_modifier=-1,
                structure_modifier=4,
            )
        )
        plating.vehiclemachineryprotection_set.create(
            protection_type=self.normal, value=2
        )
        hull = VehicleMount.objects.create(
            vehicle=self.car, kind="armor", size=1, default_machinery=plating
        )
        VehicleMount.objects.filter(pk=self.roof.pk).update(default_machinery=self.gun)
        path = self.add("vehicles", id=self.car.pk)
        row = self.pc.charactervehicle_set.get()
        self.assertEqual(
            dict(row.charactervehiclemachinery_set.values_list("mount", "machinery")),
            {self.roof.pk: self.gun.pk, hull.pk: plating.pk},
        )
        text = self.call("read", path=path)
        for line in (
            "handling: -1",
            "structure: 16\nstructure_max: 16",
            '"protection_type": "Normal", "value": 4',
            '"machinery": "Extra plating", "handling": -1, "structure": 4, '
            '"protection Normal": 2',
        ):
            with self.subTest(line=line):
                self.assertIn(line, text)
        # The plating's protection may be spent; the larger structure taken.
        self.call(
            "write",
            path=path,
            fields={
                "structure_damage": 15,
                "protection_used": [{"protection_type": "Normal", "value": 4}],
            },
        )
        self.assertIn(
            "structure_damage: must be from 0 to 16",
            self.refused(path, {"structure_damage": 17}),
        )

    def test_without_the_extension_none_are_offered(self):
        self.pc.extensions.remove(self.vehicles)
        text = self.refused(self.path("vehicles"), {"id": self.car.pk})
        self.assertIn("that needs the extension vehicles", text)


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

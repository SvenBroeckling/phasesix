from types import SimpleNamespace

from django.test import TestCase

from apps.rulebook.appendixes import FoesAppendix, QuirksAppendix


class AppendixTests(TestCase):
    def test_appendixes_list_canon_content_only(self):
        """A campaign's or character's homebrew and plot lore may carry the
        world's extensions, but the rulebook's appendixes leave them out."""
        from apps.horror.models import Quirk, QuirkCategory
        from apps.knowledge.tests.utils import create_campaign, create_user
        from apps.rules.models import Foe, FoeType

        campaign = create_campaign("Moor", create_user("appendix-gm"))
        world = campaign.world_extension
        beasts = FoeType.objects.create(name_de="Beasts")
        category = QuirkCategory.objects.create(name_de="Fears")
        for name, fields in (
            ("Canon", {}),
            ("Campaign", {"is_homebrew": True, "homebrew_campaign": campaign}),
            ("Hidden", {"is_homebrew": True, "visible_to_players": False}),
        ):
            foe = Foe.objects.create(name_de=name, type=beasts, **fields)
            foe.extensions.add(world)
            Quirk.objects.create(name_de=name, category=category, **fields)

        book = SimpleNamespace(world=SimpleNamespace(extension=world))
        for appendix in (FoesAppendix, QuirksAppendix):
            with self.subTest(appendix=appendix.name):
                self.assertEqual(
                    [obj.name_de for obj in appendix(book).get_queryset()], ["Canon"]
                )

    def test_the_foes_appendix_sorts_by_type_tier_role_and_name(self):
        from apps.knowledge.tests.utils import create_campaign, create_user
        from apps.rules.models import Extension, Foe, FoeType

        world = create_campaign("Heath", create_user("order-gm")).world_extension
        core = Extension.objects.create(
            name_de="Kern", identifier="order-core", is_mandatory=True
        )
        undead = FoeType.objects.create(name_de="Untote")
        beasts = FoeType.objects.create(name_de="Bestien")
        for name, foe_type, tier, role in (
            ("Zombie", undead, None, ""),
            ("Ghul", undead, 1, "standard"),
            ("Wolf", beasts, 2, "bruiser"),
            ("Ärgerling", beasts, 2, ""),
            ("Bär", beasts, None, "solo"),
            ("Ratte", beasts, 1, "horde"),
            ("Kobold", beasts, 2, "bruiser"),
            ("Alpha", beasts, 2, "minion"),
        ):
            foe = Foe.objects.create(name_de=name, type=foe_type, tier=tier, role=role)
            # In the world and the core: listed once.
            foe.extensions.add(world, core)
        foe.foefeature_set.create(name_de="Rudel", description_de=".")

        book = SimpleNamespace(world=SimpleNamespace(extension=world))
        foes = FoesAppendix(book).get_queryset()

        self.assertEqual(
            [foe.name_de for foe in foes],
            [
                # Bestien: tier 1, then 2 by role (minion, bruiser, none), no tier.
                "Ratte",
                "Alpha",
                "Kobold",
                "Wolf",
                "Ärgerling",
                "Bär",
                # Untote
                "Ghul",
                "Zombie",
            ],
        )
        # What the blocks show is loaded with them.
        with self.assertNumQueries(0):
            [
                (
                    foe.type.name,
                    list(foe.foefeature_set.all()),
                    [p.protection_type for p in foe.foeprotection_set.all()],
                    list(foe.foeaction_set.all()),
                    list(foe.resistances.all()),
                )
                for foe in foes
            ]

    def test_the_magic_appendixes_list_the_worlds_spells_once(self):
        from apps.magic.models import (
            BaseSpell,
            SpellTemplate,
            SpellTemplateCategory,
            SpellType,
            SpellVariant,
        )
        from apps.rulebook.appendixes import SpellsAppendix, SpellTemplatesAppendix
        from apps.rules.models import Attribute, Extension

        magic = Extension.objects.create(name_de="Magie", identifier="book-magic")
        world = Extension.objects.create(name_de="Welt", identifier="book-w", type="w")
        world.fixed_extensions.add(magic)
        elsewhere = Extension.objects.create(
            name_de="Anderswo", identifier="book-x", type="w"
        )
        spell_fields = {
            "type": SpellType.objects.create(
                name_de="Hexerei",
                reference_attribute=Attribute.objects.create(
                    name_de="Geist", identifier="mind", kind="per"
                ),
            ),
            "variant": SpellVariant.objects.create(name_de="Angriff"),
            "spell_point_cost": 1,
        }
        category = SpellTemplateCategory.objects.create(name_de="Form")
        for name, extensions, homebrew in (
            # In the world and in its magic: listed once.
            ("Both", (world, magic), False),
            ("Magic", (magic,), False),
            ("Elsewhere", (elsewhere,), False),
            ("Homebrew", (world,), True),
        ):
            BaseSpell.objects.create(
                name_de=name, rules_de=".", is_homebrew=homebrew, **spell_fields
            ).extensions.add(*extensions)
            if not homebrew:
                SpellTemplate.objects.create(
                    name_de=name, category=category
                ).extensions.add(*extensions)

        book = SimpleNamespace(world=SimpleNamespace(extension=world))
        for appendix in (SpellsAppendix, SpellTemplatesAppendix):
            with self.subTest(appendix=appendix.name):
                self.assertCountEqual(
                    [obj.name_de for obj in appendix(book).get_queryset()],
                    ["Both", "Magic"],
                )

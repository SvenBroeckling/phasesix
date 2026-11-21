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

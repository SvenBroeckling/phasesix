from django.test import SimpleTestCase, TestCase

from apps.rules.models import Extension, Lineage
from apps.rules.templatetags.rules_extras import replace_wiki_tags, to_first_linebreak
from apps.worlds.models import World


class ExtensionScopingTests(TestCase):
    """Characterize content scoping before consolidating the querysets."""

    @classmethod
    def setUpTestData(cls):
        # Some migrations seed extensions; start from a known set.
        Extension.objects.all().delete()
        cls.core = Extension.objects.create(
            name_de="Core", identifier="core", is_mandatory=True
        )
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="epoch", type="e"
        )
        cls.fixed = Extension.objects.create(name_de="Fixed", identifier="fixed")
        cls.other = Extension.objects.create(name_de="Other", identifier="other")
        cls.inactive = Extension.objects.create(
            name_de="Inactive", identifier="inactive", is_active=False
        )
        cls.world_extension = Extension.objects.create(
            name_de="World", identifier="world", type="w", fixed_epoch=cls.epoch
        )
        cls.world_extension.fixed_extensions.add(cls.fixed)
        cls.world = World.objects.create(
            name_de="World",
            brand_name_de="World",
            slug="world",
            extension=cls.world_extension,
        )

        Lineage.objects.all().delete()
        cls.lineages = {}
        for name, extensions in {
            "core": [cls.core],
            "epoch": [cls.epoch],
            "fixed": [cls.fixed],
            "other": [cls.other],
            "world": [cls.world_extension],
            "epoch+other": [cls.epoch, cls.other],
            "none": [],
        }.items():
            lineage = Lineage.objects.create(name_de=name)
            lineage.extensions.set(extensions)
            cls.lineages[name] = lineage

    def names(self, queryset):
        return sorted(lineage.name_de for lineage in queryset)

    def test_for_extensions_includes_selected_and_mandatory(self):
        queryset = Lineage.objects.for_extensions(
            Extension.objects.filter(pk=self.other.pk)
        )

        self.assertEqual(self.names(queryset), ["core", "epoch+other", "other"])

    def test_for_extensions_accepts_a_single_extension(self):
        queryset = Lineage.objects.for_extensions(self.epoch)

        self.assertEqual(self.names(queryset), ["core", "epoch", "epoch+other"])

    def test_for_extensions_returns_duplicates_for_multiple_matches(self):
        queryset = Lineage.objects.for_extensions(
            Extension.objects.filter(pk__in=[self.epoch.pk, self.other.pk])
        )

        self.assertEqual(
            self.names(queryset),
            ["core", "epoch", "epoch+other", "epoch+other", "other"],
        )

    def test_for_world_includes_world_epoch_fixed_and_core(self):
        queryset = Lineage.objects.for_world(self.world)

        self.assertEqual(
            self.names(queryset), ["core", "epoch", "epoch+other", "fixed", "world"]
        )

    def test_extension_for_world_none_returns_active_extensions(self):
        self.assertNotIn(self.inactive, Extension.objects.for_world(None))
        self.assertIn(self.other, Extension.objects.for_world(None))

    def test_extension_for_world_returns_world_content_extensions(self):
        self.assertEqual(
            set(Extension.objects.for_world(self.world)),
            {self.core, self.epoch, self.fixed, self.world_extension},
        )

    def test_selectable_returns_active_optional_extensions_of_one_type(self):
        self.assertEqual(
            set(Extension.objects.selectable(Extension.TYPE_EXTENSION)),
            {self.fixed, self.other},
        )
        self.assertEqual(
            list(Extension.objects.selectable(Extension.TYPE_EPOCH)), [self.epoch]
        )


class ToFirstLinebreakTests(SimpleTestCase):
    def test_returns_first_line(self):
        self.assertEqual(to_first_linebreak("First\nSecond"), "First")

    def test_empty_or_missing_text_gives_empty_string(self):
        for value in (None, ""):
            with self.subTest(value=value):
                self.assertEqual(to_first_linebreak(value), "")


class ReplaceWikiTagsTests(SimpleTestCase):
    def test_without_world_shows_link_label_as_text(self):
        self.assertEqual(
            replace_wiki_tags("Tiere der [[die-stamme-der-barbaren|Barbaren]]", None),
            "Tiere der Barbaren",
        )


class FoeWidgetRenderingTests(TestCase):
    def test_object_widget_renders_foe_description_without_request(self):
        from django.contrib.auth.models import AnonymousUser
        from django.template import Context, Template

        from apps.rules.models import Foe, FoeType

        foe = Foe.objects.create(
            name_de="Streifenpferd",
            short_description_de="Geritten von [[die-stamme-der-barbaren|Barbaren]]",
            type=FoeType.objects.create(name_de="Tiere"),
        )

        html = Template("{% load armory_extras %}{% object_widget foe %}").render(
            Context({"foe": foe, "user": AnonymousUser()})
        )

        self.assertIn("Geritten von Barbaren", html)
        self.assertNotIn("[[", html)

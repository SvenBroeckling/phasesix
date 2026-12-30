from io import StringIO

from django.contrib.auth.models import AnonymousUser, User
from django.core.management import call_command
from django.test import TestCase
from django.utils import translation

from apps.armory.models import Item, ItemType
from apps.characters.tests import make_character
from apps.forum.models import Board, Thread
from apps.pantheon.models import Entity, EntityCategory
from apps.rules.models import Extension, Foe, FoeAction, FoeFeature, FoeType
from apps.search.models import SearchDocument
from apps.search.service import rebuild, search
from apps.search.tests.utils import found
from apps.worlds.models import WikiPage, World
from apps.worlds.wiki_page_links import release_links
from phasesix.test_utils import illustrated_wiki_page
from phasesix.utils import plain_text


class SearchServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.core = Extension.objects.create(
            name_en="Core", identifier="core", is_mandatory=True
        )
        cls.world = World.objects.create(
            name_de="Tirakan", slug="tirakan", is_core=True
        )
        cls.realm = WikiPage.objects.create(
            name_de="Das Reich", slug="reich", world=cls.world, text_de="Ein Reich."
        )
        cls.orchid = WikiPage.objects.create(
            name_de="Die Silberorchidee",
            name_en="The silver orchid",
            slug="silberorchidee",
            world=cls.world,
            parent=cls.realm,
            text_de="Eine **seltene** Blume aus [[reich|dem Reich]].\n\nSie lockt Dämonen an.",
        )
        cls.item_type = ItemType.objects.create(name_de="Zutaten")
        cls.item = cls.add_item("Silberorchideenblatt", "Ein Blatt.")
        call_command("rebuild_search_index", stdout=StringIO())

    def setUp(self):
        # search() uses the active language; other tests may leave English active.
        self.enterContext(translation.override("de"))

    @classmethod
    def add_item(cls, name, description, **fields):
        item = Item.objects.create(
            name_de=name,
            description_de=description,
            type=cls.item_type,
            weight=1,
            price=1,
            **fields,
        )
        item.extensions.add(cls.core)
        return item

    def test_finds_prefixes_typos_and_umlauts_and_ranks_titles_first(self):
        anonymous = AnonymousUser()
        for query in ("silberorch", "Silberorchide", "die silberorchidee"):
            with self.subTest(query=query):
                results = search(query, user=anonymous)
                self.assertEqual(
                    [hit.title for hit in results.hits],
                    ["Die Silberorchidee", "Silberorchideenblatt"],
                )
        # "dämon" and "damon" match "Dämonen" in the body; the snippet is plain text.
        for query in ("dämon", "damon"):
            with self.subTest(query=query):
                (hit,) = search(query, user=anonymous).hits
                self.assertEqual(hit.context, "Tirakan › Das Reich")
                self.assertEqual(
                    hit.snippet,
                    "Eine seltene Blume aus dem Reich. Sie lockt Dämonen an.",
                )
        self.assertEqual(
            found("silver orchid", anonymous, lang="en"),
            {("wiki", "The silver orchid")},
        )
        results = search("orchideenblat", user=anonymous, syntax="websearch")
        self.assertEqual(results.total, 1)
        self.assertEqual(search("xyzzy", user=anonymous).total, 0)
        # Long input is cut to MAX_QUERY_LENGTH characters and MAX_TERMS words.
        flood = search(
            "silberorch " + " ".join(f"w{i}" for i in range(80)), user=anonymous
        )
        self.assertEqual((len(flood.query), len(flood.terms)), (200, 10))

    def test_saves_and_deletes_keep_the_index_up_to_date(self):
        anonymous = AnonymousUser()
        with self.captureOnCommitCallbacks(execute=True):
            item = self.add_item("Mondkraut", "Leuchtet.")
        self.assertEqual(found("mondkraut", anonymous), {("item", "Mondkraut")})

        with self.captureOnCommitCallbacks(execute=True):
            item.is_homebrew = True
            item.save()
        self.assertFalse(SearchDocument.objects.filter(kind="item", object_id=item.pk))

        # A renamed parent renames the context of its children.
        with self.captureOnCommitCallbacks(execute=True):
            self.realm.name_de = "Das Kaiserreich"
            self.realm.save()
        (hit,) = search("silberorchidee", user=anonymous, kinds=["wiki"]).hits
        self.assertEqual(hit.context, "Tirakan › Das Kaiserreich")

        # Its children lose it from their context when it is deleted, also those
        # below an inactive page.
        with self.captureOnCommitCallbacks(execute=True):
            hidden = WikiPage.objects.create(
                name_de="Kammer",
                world=self.realm.world,
                parent=self.realm,
                is_active=False,
            )
            WikiPage.objects.create(
                name_de="Truhe", world=self.realm.world, parent=hidden
            )
        contexts = SearchDocument.objects.filter(
            kind="wiki", lang="de", title__in=("Die Silberorchidee", "Truhe")
        ).values_list("context", flat=True)
        self.assertEqual(set(contexts.all()), {"Tirakan › Das Kaiserreich"})
        with self.captureOnCommitCallbacks(execute=True):
            WikiPage.objects.get(pk=self.realm.pk).delete()
        self.assertEqual(list(contexts.all()), ["Tirakan", "Tirakan"])
        self.orchid.refresh_from_db()

        # A foe whose wiki page is deleted is found on its own.
        foe = Foe.objects.create(
            name_de="Orchideenwächter",
            type=FoeType.objects.create(name_de="Pflanzen"),
            wiki_page=self.orchid,
        )
        foe.extensions.add(self.core)
        rebuild(["foe"])
        self.assertTrue(SearchDocument.objects.filter(twin_page=self.orchid).exists())
        with self.captureOnCommitCallbacks(execute=True):
            release_links([self.orchid.pk])
            self.orchid.delete()
        self.assertEqual(found("silberorchidee", anonymous, kinds=["wiki"]), set())
        self.assertEqual(
            found("orchideenwachter", anonymous), {("foe", "Orchideenwächter")}
        )
        self.assertFalse(
            SearchDocument.objects.filter(kind="foe", twin_page__isnull=False).exists()
        )

    def test_subpages_follow_a_page_that_goes_inactive_or_comes_back(self):
        """The index names only active pages, however many in a row are inactive."""
        world = self.realm.world

        def add(name, parent):
            return WikiPage.objects.create(name_de=name, world=world, parent=parent)

        hall = add("Quarzhalle", self.realm)
        shaft = add("Schacht", hall)
        path = add("Zwergenpfad", shaft)
        rebuild(["wiki"])

        def change(page, **values):
            with self.captureOnCommitCallbacks(execute=True):
                for name, value in values.items():
                    setattr(page, name, value)
                page.save()

        def contexts(page):
            return set(
                SearchDocument.objects.filter(
                    kind="wiki", object_id=page.pk
                ).values_list("context", flat=True)
            )

        realm = f"{world.name} › {self.realm.name}"
        steps = [
            (shaft, {"is_active": False}, f"{world.name} › Quarzhalle"),
            (hall, {"name_de": "Glashalle"}, f"{world.name} › Glashalle"),
            (hall, {"is_active": False}, realm),
            (hall, {"is_active": True}, f"{world.name} › Glashalle"),
            (shaft, {"is_active": True}, f"{world.name} › Schacht"),
        ]
        for page, values, expected in steps:
            with self.subTest(page=page.name_de, **values):
                change(page, **values)
                self.assertEqual(contexts(path), {expected})
                self.assertEqual(bool(contexts(page)), page.is_active)
        # Inactive pages that name each other as parent don't go on forever.
        WikiPage.objects.filter(pk=hall.pk).update(parent=shaft, is_active=False)
        change(shaft, is_active=False)
        self.assertEqual(contexts(path), {world.name})

    def test_a_new_post_or_foe_action_or_feature_reindexes_its_thread_or_foe(self):
        thread = Thread.objects.create(
            board=Board.objects.create(name="Allgemein", language="de"), name="Frage"
        )
        foe = Foe.objects.create(
            name_de="Moorhexe",
            type=FoeType.objects.create(name_de="Hexen"),
            motives_and_tactics_de="Lockt Wanderer ins Moor.",
        )
        foe.extensions.add(self.core)
        with self.captureOnCommitCallbacks(execute=True):
            thread.post_set.create(text="Wie zähme ich einen Greif?")
            FoeAction.objects.create(foe=foe, name_de="Flüche", effect_de="Verflucht.")
        anonymous = AnonymousUser()
        self.assertEqual(found("greif", anonymous), {("thread", "Frage")})
        self.assertEqual(found("verflucht", anonymous), {("foe", "Moorhexe")})
        self.assertEqual(found("wanderer", anonymous), {("foe", "Moorhexe")})

        # A feature is found by its name and text, and it goes with its foe's
        # document when it is changed or deleted.
        with self.captureOnCommitCallbacks(execute=True):
            feature = FoeFeature.objects.create(
                foe=foe, name_de="Irrlicht", description_de="Leuchtet im Nebel."
            )
        self.assertEqual(found("irrlicht", anonymous), {("foe", "Moorhexe")})
        self.assertEqual(found("nebel", anonymous), {("foe", "Moorhexe")})
        with self.captureOnCommitCallbacks(execute=True):
            feature.description_de = "Flackert."
            feature.save()
        self.assertEqual(found("nebel", anonymous), set())
        with self.captureOnCommitCallbacks(execute=True):
            feature.delete()
        self.assertEqual(found("irrlicht", anonymous), set())

    def test_foes_entities_and_characters_follow_the_wiki_page_they_show(self):
        """Without a text or image of their own they are found by the page's
        opening, while everyone may read the page (``apps.worlds.shown``)."""
        world = World.objects.create(
            name_de="Drachenland", slug="drachenland", is_core=True, brand_name_de="D"
        )
        page = illustrated_wiki_page(world, "reitdrache")
        foe = Foe.objects.create(
            name_de="Flugtier",
            type=FoeType.objects.create(name_de="Drachen"),
            wiki_page=page,
        )
        foe.extensions.add(self.core)
        Entity.objects.create(
            name_de="Drachengott",
            category=EntityCategory.objects.create(name_de="Götter"),
            wiki_page=page,
        )
        # A person's original and a player's copy of it.
        original = make_character(None, name="Reiterin", wiki_page=page)
        make_character(
            User.objects.create_user("reiterin"), name="Kopie", wiki_page=page
        )
        kinds = ["foe", "entity", "character"]
        both = {
            ("foe", "Flugtier"),
            ("entity", "Drachengott"),
            ("character", "Reiterin"),
            ("character", "Kopie"),
        }

        def change(obj, **values):
            with self.captureOnCommitCallbacks(execute=True):
                for name, value in values.items():
                    setattr(obj, name, value)
                obj.save()

        def indexed():
            return set(
                SearchDocument.objects.filter(
                    kind__in=kinds, lead__contains="Schuppentier"
                ).values_list("kind", "title")
            )

        change(page, text_de="Ein Schuppentier.")
        self.assertEqual(indexed(), both)
        self.assertEqual(
            found("schuppentier", AnonymousUser(), kinds=["foe"]),
            {("foe", "Flugtier")},
        )
        self.assertEqual(
            set(
                SearchDocument.objects.filter(kind__in=kinds, lang="de").values_list(
                    "image", flat=True
                )
            ),
            {page.image.name},
        )
        change(world, is_active=False)
        self.assertEqual(indexed(), set())
        change(world, is_active=True)
        self.assertEqual(indexed(), both)
        change(page, is_active=False)
        self.assertEqual(indexed(), set())
        change(page, is_active=True)
        # The original is listed under its page and moves with it to a world.
        originals = SearchDocument.objects.filter(
            kind="character", object_id=original.pk
        )
        self.assertEqual(
            set(originals.values_list("twin_page", "world")), {(page.pk, world.pk)}
        )
        other = World.objects.create(
            name_de="Nebenan", slug="nebenan", is_core=True, brand_name_de="N"
        )
        change(page, world=other)
        self.assertEqual(set(originals.values_list("world", flat=True)), {other.pk})
        # What the page gave stays findable without it.
        with self.captureOnCommitCallbacks(execute=True):
            release_links([page.pk])
            page.delete()
        self.assertEqual(
            indexed(), both - {("entity", "Drachengott"), ("character", "Reiterin")}
        )

    def test_plain_text_drops_markup_and_wiki_tags(self):
        self.assertEqual(
            plain_text(
                "# Titel\n\n**Fett** und [[seite|Label]] {{bild|float-end}} &amp; mehr"
            ),
            "Titel Fett und Label & mehr",
        )

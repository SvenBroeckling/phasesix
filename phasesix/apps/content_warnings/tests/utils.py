from django.contrib.auth.models import User

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.content_warnings.models import ContentWarning, ContentWarningCategory
from apps.plots.models import Plot
from apps.rules.models import Extension, Lineage


class ContentWarningFixtures:
    """A small catalogue, a campaign with a game master and two players, and
    an outsider. Mix into a ``TestCase`` and call ``create_fixtures`` from
    ``setUpTestData``; nothing relies on the seeded catalogue."""

    @classmethod
    def create_fixtures(cls):
        cls.phobias = ContentWarningCategory.objects.create(
            identifier="test-fears",
            name_de="Testängste",
            name_en="Test fears",
            ordering=1,
        )
        cls.real = ContentWarningCategory.objects.create(
            identifier="test-oddities",
            name_de="Testkuriositäten",
            name_en="Test oddities",
            ordering=2,
        )
        # Names the seeded catalogue lacks. Catalogue order: krakens,
        # glass eyes (phobias), then time loops.
        cls.time_loops = cls.warning(
            "test-time-loops", "Zeitschleifen", "Time loops", cls.real, 1
        )
        cls.glass_eyes = cls.warning(
            "test-glass-eyes", "Glasaugen", "Glass eyes", cls.phobias, 2
        )
        cls.krakens = cls.warning(
            "test-krakens", "Tiefseekraken", "Deep sea krakens", cls.phobias, 1
        )

        cls.game_master = User.objects.create_user("cw-gm")
        cls.player = User.objects.create_user("cw-player")
        cls.other_player = User.objects.create_user("cw-other-player")
        cls.outsider = User.objects.create_user("cw-outsider")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="cw-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="cw-world", type="w"
        )
        cls.pronoun = Pronoun.objects.create(nominative_de="sie", dative_de="ihr")
        cls.lineage = Lineage.objects.create(name_de="Mensch")
        cls.campaign = cls.create_campaign("Warned campaign")
        cls.character = cls.create_character(cls.player)
        cls.other_character = cls.create_character(cls.other_player)

    @classmethod
    def warning(cls, identifier, name_de, name_en, category, ordering):
        return ContentWarning.objects.create(
            identifier=identifier,
            name_de=name_de,
            name_en=name_en,
            category=category,
            ordering=ordering,
        )

    @classmethod
    def create_campaign(cls, name, game_master=None):
        return Campaign.objects.create(
            name=name,
            created_by=game_master or cls.game_master,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )

    @classmethod
    def create_character(cls, user, campaign=None, **kwargs):
        return Character.objects.create(
            name=f"{user.username}'s character",
            created_by=user,
            campaign=campaign or cls.campaign,
            pronoun=cls.pronoun,
            lineage=cls.lineage,
            currency_map=cls.currency,
            **kwargs,
        )

    @classmethod
    def create_plot(cls, name, campaign=None):
        return Plot.objects.create(
            name=name,
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.game_master,
            campaign=campaign,
        )

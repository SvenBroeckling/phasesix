import io

from django.contrib.auth.models import User
from PIL import Image
from taflor_server import api

from apps.campaigns.models import Campaign
from apps.plots.models import Plot
from apps.table_phasesix import bridge

#: Taflor's models by their labels, for the tests' queries.
Table = bridge.table_model()
TableObject = bridge.object_model()


class ScriptedRng:
    """Draws the given numbers in order, then 1s."""

    def __init__(self, *draws):
        self.draws = list(draws)
        self.sides = []

    def randint(self, low, high):
        self.sides.append(high)
        return self.draws.pop(0) if self.draws else 1


def create_table_world(test):
    """A campaign (only participants see it) with a GM, a player (one PC), a stranger and one
    table, and a master plot with a staff editor and one table."""
    from apps.armory.models import CurrencyMap
    from apps.characters.models import Character, Pronoun
    from apps.rules.models import Extension, Lineage

    test.gm = User.objects.create_user("table-gm")
    test.player = User.objects.create_user("table-player")
    test.stranger = User.objects.create_user("table-stranger")
    test.staff = User.objects.create_user("table-staff", is_staff=True)
    currency = CurrencyMap.objects.create(name="Coins")
    world = Extension.objects.create(name_de="World", identifier="world", type="w")
    epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
    test.campaign = Campaign.objects.create(
        name="Table campaign",
        created_by=test.gm,
        world_extension=world,
        epoch_extension=epoch,
        currency_map=currency,
        visibility=Campaign.Visibility.PARTICIPANTS,
    )
    pronoun = Pronoun.objects.create(
        nominative_de="they",
        dative_de="them",
        possessive_de="their",
        copula_verb_de="are",
    )
    test.character = Character.objects.create(
        name="Player character",
        created_by=test.player,
        campaign=test.campaign,
        lineage=Lineage.objects.create(name_de="Human"),
        pronoun=pronoun,
        currency_map=currency,
    )
    test.table = make_table(test.campaign, "Ruins")
    test.master = Plot.objects.create(
        name="Master plot",
        created_by=test.staff,
        world_extension=world,
        epoch_extension=epoch,
    )
    test.master_table = make_table(test.master, "Manor")


def image_bytes(size=(10, 10), image_format="PNG", mode="RGB", **options):
    buffer = io.BytesIO()
    Image.new(mode, size, "red").save(buffer, format=image_format, **options)
    return buffer.getvalue()


def make_table(record, name="Table", user=None):
    """A table of a campaign or plot (its game created on the way). With ``user`` a
    campaign table gets its starting layout (``defaults``), as when a GM creates it."""
    return api.create_table(bridge.game_for(record), name, user)


def make_token(table, name="Token", **target):
    """A table object on ``table`` that stands for one record: a token of a character,
    foe, pet or vehicle (``character=c``, ``foe=f``, ``character_foe=p``,
    ``character_vehicle=v``), or an image kept as a handout or location (``handout=h``,
    ``location=l``; ``ObjectLink``).

    A token whose source the table offers is placed through ``api.create_object``, as
    the picker places it. Taflor places no token of a source the provider doesn't
    resolve, yet tables hold such tokens (a character that left the campaign, a foe
    out of the campaign's scope), so for those the token is written with its
    ``source`` directly (``TableObject.source``, Taflor's private field)."""
    from apps.table_phasesix.providers.tokens import PhaseSixTokens

    ((field, record),) = target.items()
    kind = bridge.SOURCE_KINDS.get(field)
    values = {"x": 0, "y": 0, "name": name}
    if kind is None:
        obj = api.create_file_object(
            table, None, image_bytes(), "image/png", 0, 0, name=name
        )
        bridge.link_plot_item(obj, record)
        return obj
    ref = bridge.source_ref(kind, record.pk)
    try:
        PhaseSixTokens().resolve(table, ref)
    except LookupError:
        return TableObject.objects.create(
            table=table,
            kind=api.KIND_TOKEN,
            layer="tokens",
            name=name,
            source=ref.as_dict(),
        )
    return api.create_object(
        table, None, api.KIND_TOKEN, {**values, "source": ref.as_dict()}
    )


def linked_record(obj):
    """The record a table object stands for (``bridge.record_of`` its source, or the plot
    item it was kept as), read again from the database."""
    obj = TableObject.objects.get(pk=obj.pk)
    return bridge.record_of(api.source_of(obj)) or bridge.plot_item_of(obj)

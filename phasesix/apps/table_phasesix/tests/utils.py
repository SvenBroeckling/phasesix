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
    ``character_vehicle=v``; ``TableObject.source``), or an image kept as a handout or
    location (``handout=h``, ``location=l``; ``ObjectLink``).

    TODO(SW-tokens): through ``api.create_object`` once the token source provider resolves
    the source; ``source`` and ``layer`` are no stable fields to write."""
    ((field, record),) = target.items()
    kind = bridge.SOURCE_KINDS.get(field)
    obj = TableObject.objects.create(
        table=table,
        kind=api.KIND_TOKEN if kind else api.KIND_IMAGE,
        layer="tokens" if kind else "objects",
        name=name,
        source=bridge.source_ref(kind, record.pk).as_dict() if kind else None,
    )
    if kind is None:
        bridge.link_plot_item(obj, record)
    return obj


def linked_record(obj):
    """The record a table object stands for (``bridge.record_of`` its source, or the plot
    item it was kept as), read again from the database."""
    obj = TableObject.objects.get(pk=obj.pk)
    return bridge.record_of(api.source_of(obj)) or bridge.plot_item_of(obj)

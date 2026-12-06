"""Token sources for the SW4 tests: foes in and out of the campaign's scope, a pet, an
NPC, vehicles, a Sternlos character and status effects (on top of ``create_table_world``)."""

from contextlib import contextmanager
from unittest import mock

from taflor_server import api

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterFoe, CharacterVehicle
from apps.plots.models import PlotElement
from apps.rules.models import (
    Extension,
    Foe,
    FoeType,
    StatusEffect,
    Template,
    TemplateCategory,
    TemplateModifier,
)
from apps.table_phasesix.providers import tokens as sources
from apps.table_phasesix.tests.utils import create_table_world
from apps.vehicles.models import Vehicle, VehicleType

BLEEDING = {
    "name": {"de": "Blutend", "en": "Bleeding"},
    "icon": "fas fa-tint",
    "color": "danger",
    "value": 2,
}


def character(test, name, user, **fields):
    return Character.objects.create(
        name=name,
        created_by=user,
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
        **fields,
    )


def create_sources(test):
    """``create_table_world`` and, for its campaign:

    - foes in scope: the Sea serpent (its world, solo, tier 3), the Ghoul (core, minion,
      tier 1), the Kraken (its homebrew) and the Augura (its world and a plot foe); out of
      scope: the Wyvern (another world), the Wolf (no extension), the Imp (another
      campaign's homebrew);
    - the NPC Innkeeper, the player's pet Rex (a Ghoul, 3 of 5 health), a car of the
      player's character, a truck of the NPC and a stranger's bike;
    - a master pregen (Pregen) and a master NPC (Butler)."""
    create_table_world(test)
    foe_type = FoeType.objects.create(name_en="Beasts", name_de="Bestien")
    world = test.campaign.world_extension
    core = Extension.objects.create(
        name_de="Core", identifier="core", type="x", is_mandatory=True
    )
    other_world = Extension.objects.create(
        name_de="Elsewhere", identifier="elsewhere", type="w"
    )
    test.other_campaign = Campaign.objects.create(
        name="Other",
        created_by=test.gm,
        world_extension=world,
        epoch_extension=test.campaign.epoch_extension,
        currency_map=test.campaign.currency_map,
    )

    def foe(name_en, name_de, extension=None, health=6, **fields):
        created = Foe.objects.create(
            name_en=name_en, name_de=name_de, type=foe_type, health=health, **fields
        )
        if extension is not None:
            created.extensions.set([extension])
        return created

    test.serpent = foe("Sea serpent", "Seeschlange", world, 12, role="solo", tier=3)
    test.ghoul = foe("Ghoul", "Ghul", core, role="minion", tier=1)
    test.kraken = foe(
        "Kraken", "Krake", is_homebrew=True, homebrew_campaign=test.campaign
    )
    test.augura = foe("Augura", "Augura", world, health=9)
    test.wyvern = foe("Wyvern", "Lindwurm", other_world)
    test.wolf = foe("Wolf", "Wolf")
    test.imp = foe(
        "Imp", "Kobold", world, is_homebrew=True, homebrew_campaign=test.other_campaign
    )
    PlotElement.objects.create(
        plot=test.campaign.get_or_create_plot(), name="Scene"
    ).foes.set([test.augura])

    test.npc = character(
        test, "Innkeeper", test.gm, plot=test.campaign.get_or_create_plot()
    )
    test.pet = CharacterFoe.objects.create(
        character=test.character, foe=test.ghoul, name="Rex", health=3, max_health=5
    )
    cars = VehicleType.objects.create(name_de="Autos")
    test.car = CharacterVehicle.objects.create(
        character=test.character,
        vehicle=Vehicle.objects.create(
            name_de="Stadtauto", type=cars, size=2, structure=12
        ),
    )
    test.truck = CharacterVehicle.objects.create(
        character=test.npc,
        vehicle=Vehicle.objects.create(
            name_de="Laster", type=cars, size=5, structure=30
        ),
        name="Die Fuhre",
    )
    stranger = character(test, "Stranger", test.stranger)
    test.bike = CharacterVehicle.objects.create(
        character=stranger,
        vehicle=Vehicle.objects.create(name_de="Motorrad", type=cars, size=1),
    )
    test.pregen = character(
        test, "Pregen", test.staff, plot=test.master, is_pregen=True
    )
    test.butler = character(test, "Butler", test.staff, plot=test.master)


def create_status_effects(test):
    test.bleeding = StatusEffect.objects.create(
        name_de="Blutend",
        name_en="Bleeding",
        fa_icon_class="fas fa-tint",
        color_class="text-danger",
        ordering=1,
    )


def sternlos_extension():
    extension, _created = Extension.objects.get_or_create(
        identifier=sources.CIVIC_WORLD, defaults={"name_de": "Sternlos", "type": "w"}
    )
    return extension


def make_sternlos(character, civic_modifier=40):
    """Give ``character`` Sternlos and a template worth ``civic_modifier``; its campaign
    plays Sternlos (civic stars only show there)."""
    extension = sternlos_extension()
    character.extensions.add(extension)
    if character.campaign_id:
        character.campaign.world_extension = extension
        character.campaign.save()
    template = Template.objects.create(
        name_de="Bürger Basis",
        category=TemplateCategory.objects.create(name_de="Leben", sort_order=1),
    )
    TemplateModifier.objects.create(
        template=template, aspect="base_civic_score", aspect_modifier=civic_modifier
    )
    character.charactertemplate_set.create(template=template)
    return Character.objects.get(pk=character.pk)


def place(table, record, user=None, **values):
    """A token of ``record`` placed through Taflor, as the picker places it."""
    ref = sources.ref_of(record)
    return api.create_object(
        table, user, api.KIND_TOKEN, {"x": 0, "y": 0, "source": ref.as_dict(), **values}
    )


def ref(record):
    return sources.ref_of(record)


@contextmanager
def sent_tokens():
    """Collect the tokens Taflor sends to their tables (after the commit)."""
    sent = []
    # Taflor 0.7.1 passes the controllers along (G30): only the object counts here.
    with mock.patch(
        "taflor_server.api._broadcast_upserted",
        side_effect=lambda obj, *args, **kwargs: sent.append(obj),
    ):
        yield sent

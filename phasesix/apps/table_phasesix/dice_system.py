"""The ``phasesix`` dice system for Taflor (``DiceSystem``, SPEC §8.5): the rules of
``dice.py`` as ``RollResult`` and ``InitiativeSpec``."""

from django.apps import apps
from taflor_server import api
from taflor_server.host import DieFace, InitiativeSpec, RollResult

from apps.table_phasesix import bridge, dice

#: Models of the token sources a PhaseSix rule exists for, by ``source["kind"]``.
SOURCE_MODELS = {
    "character": "characters.Character",
    "foe": "rules.Foe",
    "pet": "characters.CharacterFoe",
}


def result_of(fields):
    """A ``RollResult`` from the fields ``dice.evaluate`` returns."""
    return RollResult(
        expression=fields["expression"],
        dice=[
            DieFace(face["sides"], face["value"], exploded=face["exploded"])
            for face in fields["dice"]
        ],
        total=fields["total"],
        classes=list(fields["classes"]),
        detail=dict(fields["detail"]),
        ext=fields["ext"],
    )


def source_record(source):
    """The PhaseSix record a token's ``source`` names (a character, foe or pet),
    None for another provider or kind and for a record that is gone."""
    # TODO(SW-tokens): bridge.record_of(ref) once SW3 has it.
    if not isinstance(source, dict) or source.get("provider") != bridge.PROVIDER_ID:
        return None
    label = SOURCE_MODELS.get(source.get("kind"))
    pk = str(source.get("id") or "")
    if label is None or not pk.isdigit():
        return None
    return apps.get_model(label).objects.filter(pk=pk).first()


class PhaseSixDice:
    """Exploding D6, crits at 11 and 17, the success minimum and initiative by
    quickness or dexterity, for the tables of ``campaign`` (None at a master
    plot's table, which always rolls on site)."""

    id = dice.SYSTEM_ID
    spec = dice.SPEC

    def __init__(self, campaign=None):
        self.campaign = campaign

    def parse(self, expression):
        return dice.parse(expression)

    def evaluate(self, plan, context, rng):
        return result_of(dice.evaluate(plan, context, rng))

    def initiative(self, record, token):
        ref = api.source_of(token)
        source = source_record(None if ref is None else ref.as_dict())
        roll_on_site = self.campaign is None or self.campaign.roll_on_site
        fields = dice.initiative(source, roll_on_site=roll_on_site)
        if fields is None:
            return None
        if "tiebreak" in fields:
            fields = {**fields, "tiebreak": tuple(fields["tiebreak"])}
        return InitiativeSpec(**fields)


def manual_rolls(campaign):
    """Which rolls the players enter by hand (``MANUAL_ROLLS``): all of them in a
    campaign that rolls with real dice (``roll_on_site`` off), as the old table, where
    no roll of such a campaign was made on the site."""
    if campaign is not None and not campaign.roll_on_site:
        return "all"
    return "none"

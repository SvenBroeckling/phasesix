"""The ``phasesix`` dice system for Taflor (``DiceSystem``, SPEC §8.5): the rules of
``dice.py`` as ``RollResult`` and ``InitiativeSpec``."""

from taflor_server import api
from taflor_server.host import DieFace, InitiativeSpec, RollResult, SourceRef

from apps.table_phasesix import bridge, dice

#: The token source kinds a PhaseSix rule exists for (``bridge.REF_MODELS`` but vehicles).
SOURCE_MODELS = ("character", "foe", "pet")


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
    None for another provider or kind, a malformed reference and a record that is
    gone."""
    try:
        ref = SourceRef.from_dict(source)
    except ValueError:
        return None
    if ref.kind not in SOURCE_MODELS:
        return None
    return bridge.record_of(ref)


def actor_minimum(actor):
    """The minimum roll of a roll's ``actor`` (a ``SourceRef`` dict or None): a
    character's or a pet's own (``CharacterFoe.minimum_roll``),
    ``dice.DEFAULT_MINIMUM`` for a foe, another provider's source and a roll for
    nobody."""
    from apps.characters.models import Character, CharacterFoe

    record = None if actor is None else source_record(actor)
    if isinstance(record, Character | CharacterFoe):
        return record.minimum_roll
    return dice.DEFAULT_MINIMUM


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
        """The sender's ``context`` may rule out crits, nothing else: the
        minimum is the checked actor's (``dice.roll_context``)."""
        minimum = actor_minimum(dice.context_actor(context))
        return result_of(dice.evaluate(plan, dice.roll_context(context, minimum), rng))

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

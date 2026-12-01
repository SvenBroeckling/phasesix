"""Character models, split by topic and re-exported here."""

from apps.characters.models.character import (  # noqa: F401
    CIVIC_SCORE_MAX,
    CIVIC_SCORE_MIN,
    CIVIC_SCORE_PER_STAR,
    CIVIC_SCORE_STEPS,
    CIVIC_STARS,
    Character,
    CharacterQuerySet,
    Contact,
    HealthTrackMixin,
    Pronoun,
    _copy_field_file,
    civic_stars_for,
)
from apps.characters.models.foes import CharacterFoe  # noqa: F401
from apps.characters.models.gear import (  # noqa: F401
    CharacterBodyModification,
    CharacterBodyModificationQuerySet,
    CharacterCurrency,
    CharacterItem,
    CharacterItemQuerySet,
    CharacterRiotGear,
    CharacterRiotGearProtectionUsed,
    CharacterRiotGearQuerySet,
    CharacterWeapon,
    CharacterWeaponQuerySet,
)
from apps.characters.models.magic import (  # noqa: F401
    CharacterSpell,
    CharacterSpellTemplate,
)
from apps.characters.models.notes import CharacterNote  # noqa: F401
from apps.characters.models.recipes import (  # noqa: F401
    CharacterRecipe,
    CharacterRecipeQuerySet,
)
from apps.characters.models.reputation import CharacterReputationAward  # noqa: F401
from apps.characters.models.traits import (  # noqa: F401
    CharacterAttribute,
    CharacterAttributeQuerySet,
    CharacterLanguage,
    CharacterQuirk,
    CharacterSkill,
    CharacterSkillQuerySet,
    CharacterStatusEffect,
    CharacterTemplate,
)
from apps.characters.models.vehicles import (  # noqa: F401
    CharacterVehicle,
    CharacterVehicleMachinery,
    CharacterVehicleProtectionUsed,
    CharacterVehicleQuerySet,
)

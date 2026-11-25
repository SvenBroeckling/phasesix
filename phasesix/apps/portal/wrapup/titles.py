"""WrapUp chapter with playful titles picked by threshold rules."""

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass

from django.utils.formats import number_format
from django.utils.translation import gettext_lazy as _

from apps.campaigns.statistics import LUCK_MIN_ROLLS
from apps.portal.wrapup.base import percentile
from apps.portal.wrapup.creator import WORLDBUILDING_KEYS

#: Rolls a user needs before a share of their rolls earns a title.
TITLE_MIN_ROLLS = 20

#: Rolls a user needs before their crit, explode or success rate earns a title;
#: more than for shares, so a few lucky rolls make no Crit Magnet.
RATE_TITLE_MIN_ROLLS = 50

#: Sessions (days with rolls at the user's own tables) a Storyteller needs.
STORYTELLER_MIN_SESSIONS = 3

# Thresholds tuned against the 2024 and 2025 production data (WU6): most
# active players get two or three titles, none goes to nearly everyone.

#: Share of rolls (0..1) for Night Owl, Weekend Warrior and Loyal Companion.
#: Groups play from about 20:00 to 23:00: active players roll 6-59 % of their
#: dice after 22:00, so 45 % marks the late tables. 50 % on weekends is twice
#: an even spread.
NIGHT_OWL_SHARE = 0.45
WEEKEND_WARRIOR_SHARE = 0.5
LOYAL_COMPANION_SHARE = 0.9

#: Share of players (percent) a user must beat for the rate-based titles. Only
#: about ten players a year are ranked, so the top 10 % would be one or none.
TOP_PERCENTILE = 75

ENSEMBLE_CAST_CHARACTERS = 4
WORLDBUILDER_CREATIONS = 5

#: Number of titles shown at most.
MAX_TITLES = 4


def _percent(share):
    return round(share * 100)


def _share_above(sorted_values, value):
    """Share (0..100) of ``sorted_values`` strictly above ``value``; see ``percentile``."""
    above = len(sorted_values) - bisect_right(sorted_values, value)
    return round(above / len(sorted_values) * 100)


def _ranked(wrapup):
    """Whether the user is in the community rate distributions with enough rolls."""
    return wrapup.dice is not None and wrapup.hero.rolls >= max(
        LUCK_MIN_ROLLS, RATE_TITLE_MIN_ROLLS
    )


def _active(wrapup):
    return wrapup.table_year is not None and wrapup.hero.rolls >= TITLE_MIN_ROLLS


def night_owl(wrapup, community):
    if _active(wrapup) and wrapup.table_year.night_share >= NIGHT_OWL_SHARE:
        return {"share": _percent(wrapup.table_year.night_share)}
    return None


def weekend_warrior(wrapup, community):
    if _active(wrapup) and wrapup.table_year.weekend_share >= WEEKEND_WARRIOR_SHARE:
        return {"share": _percent(wrapup.table_year.weekend_share)}
    return None


def _top_rate(rate, sorted_values):
    if rate is None or not sorted_values:
        return None
    share = percentile(sorted_values, rate)
    return {"percentile": share} if share >= TOP_PERCENTILE else None


def exploder(wrapup, community):
    if not _ranked(wrapup):
        return None
    return _top_rate(wrapup.dice.explode_rate, community.explode_rates)


def crit_magnet(wrapup, community):
    if not _ranked(wrapup):
        return None
    return _top_rate(wrapup.dice.crit_rate, community.crit_rates)


def cursed_soul(wrapup, community):
    rate = wrapup.dice.success_rate if _ranked(wrapup) else None
    if rate is None or not community.success_rates:
        return None
    share = _share_above(community.success_rates, rate)
    return {"percentile": share} if share >= TOP_PERCENTILE else None


def loyal_companion(wrapup, community):
    if not wrapup.cast.top or wrapup.hero.rolls < TITLE_MIN_ROLLS:
        return None
    favourite = wrapup.cast.top[0]
    share = favourite.rolls / wrapup.hero.rolls
    if share >= LOYAL_COMPANION_SHARE:
        return {"share": _percent(share), "character": favourite.character.name}
    return None


def ensemble_cast(wrapup, community):
    characters = wrapup.hero.characters_played
    if characters >= ENSEMBLE_CAST_CHARACTERS:
        return {"characters": characters}
    return None


def storyteller(wrapup, community):
    gm = wrapup.tables.gm
    if gm is None or gm.sessions < STORYTELLER_MIN_SESSIONS:
        return None
    player_rolls = wrapup.hero.rolls - gm.own_rolls
    if gm.rolls > player_rolls:
        return {"gm_rolls": gm.rolls, "player_rolls": player_rolls}
    return None


def worldbuilder(wrapup, community):
    if wrapup.creator is None:
        return None
    count = wrapup.creator.count(WORLDBUILDING_KEYS)
    return {"count": count} if count >= WORLDBUILDER_CREATIONS else None


@dataclass(frozen=True)
class TitleRule:
    key: str
    icon: str
    name: str
    own_reason: str
    visitor_reason: str
    #: ``(wrapup, community) -> params | None``; None when the title does not apply.
    match: Callable | None


#: Title rules, highest priority first. Reasons use the rule's params and ``name``.
TITLE_RULES = (
    TitleRule(
        "storyteller",
        "gi-lorc-open-book",
        _("Storyteller"),
        _("%(gm_rolls)s rolls at your own tables, %(player_rolls)s at other tables."),
        _("%(gm_rolls)s rolls at %(name)s's tables, %(player_rolls)s at other tables."),
        storyteller,
    ),
    TitleRule(
        "worldbuilder",
        "gi-lorc-world",
        _("Worldbuilder"),
        _("You wrote %(count)s wiki pages and homebrew entries."),
        _("%(name)s wrote %(count)s wiki pages and homebrew entries."),
        worldbuilder,
    ),
    TitleRule(
        "crit_magnet",
        "gi-lorc-star-swirl",
        _("Crit Magnet"),
        _("You rolled crits more often than %(percentile)s%% of players."),
        _("%(name)s rolled crits more often than %(percentile)s%% of players."),
        crit_magnet,
    ),
    TitleRule(
        "exploder",
        "gi-lorc-bright-explosion",
        _("Exploder"),
        _("Your dice exploded more often than those of %(percentile)s%% of players."),
        _(
            "%(name)s's dice exploded more often than those of %(percentile)s%% of "
            "players."
        ),
        exploder,
    ),
    TitleRule(
        "cursed_soul",
        "gi-lorc-cursed-star",
        _("Cursed Soul"),
        _("%(percentile)s%% of players had more luck with their dice than you."),
        _("%(percentile)s%% of players had more luck with their dice than %(name)s."),
        cursed_soul,
    ),
    TitleRule(
        "night_owl",
        "gi-lorc-owl",
        _("Night Owl"),
        _("%(share)s%% of your rolls happened between 10 p.m. and 4 a.m."),
        _("%(share)s%% of %(name)s's rolls happened between 10 p.m. and 4 a.m."),
        night_owl,
    ),
    TitleRule(
        "weekend_warrior",
        "gi-lorc-sword-clash",
        _("Weekend Warrior"),
        _("%(share)s%% of your rolls happened on a weekend."),
        _("%(share)s%% of %(name)s's rolls happened on a weekend."),
        weekend_warrior,
    ),
    TitleRule(
        "ensemble_cast",
        "gi-lorc-drama-masks",
        _("Ensemble Cast"),
        _("You rolled with %(characters)s different characters."),
        _("%(name)s rolled with %(characters)s different characters."),
        ensemble_cast,
    ),
    TitleRule(
        "loyal_companion",
        "gi-lorc-paw-heart",
        _("Loyal Companion"),
        _("%(share)s%% of your rolls were made with %(character)s."),
        _("%(share)s%% of %(name)s's rolls were made with %(character)s."),
        loyal_companion,
    ),
)

#: The title when no rule matches.
ADVENTURER = TitleRule(
    "adventurer",
    "gi-lorc-walking-boot",
    _("Adventurer"),
    _("You picked up the dice and set out on the road."),
    _("%(name)s picked up the dice and set out on the road."),
    None,
)

#: The title of a game master without own rolls when no rule matches.
GAME_MASTER = TitleRule(
    "game_master",
    "gi-lorc-crystal-ball",
    _("Game Master"),
    _("Sessions run at your tables: %(sessions)s."),
    _("Sessions run at %(name)s's tables: %(sessions)s."),
    None,
)

RULES_BY_KEY = {rule.key: rule for rule in (*TITLE_RULES, ADVENTURER, GAME_MASTER)}


@dataclass
class Title:
    key: str
    icon: str
    params: dict

    @property
    def rule(self):
        return RULES_BY_KEY[self.key]

    @property
    def name(self):
        return self.rule.name

    def reason(self, is_own, name):
        """The one-line reason, addressed to the user (``is_own``) or about ``name``."""
        template = self.rule.own_reason if is_own else self.rule.visitor_reason
        params = {
            key: number_format(value, force_grouping=True)
            if isinstance(value, int)
            else value
            for key, value in self.params.items()
        }
        return template % {**params, "name": name}


@dataclass
class Titles:
    titles: list[Title]


def fallback_title(wrapup):
    """The Game Master for a user who only ran tables, else the Adventurer."""
    gm = wrapup.tables.gm
    if not wrapup.hero.rolls and gm is not None:
        return Title(GAME_MASTER.key, GAME_MASTER.icon, {"sessions": gm.sessions})
    return Title(ADVENTURER.key, ADVENTURER.icon, {})


def titles(wrapup, community):
    """Up to ``MAX_TITLES`` matching titles by priority, or a fallback title."""
    picked = []
    for rule in TITLE_RULES:
        params = rule.match(wrapup, community)
        if params is not None:
            picked.append(Title(rule.key, rule.icon, params))
        if len(picked) == MAX_TITLES:
            break
    if not picked:
        picked = [fallback_title(wrapup)]
    return Titles(titles=picked)

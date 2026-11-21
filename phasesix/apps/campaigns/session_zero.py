"""The session zero checklist: what a group settles before the first session.

The game master ticks the points off on the campaign page; the ticked keys
are stored in ``Campaign.session_zero_done`` (``Campaign.session_zero_checklist``,
``Campaign.set_session_zero_point``). Keys are stable: they are stored, so
rename a title, never a key.
"""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class SessionZeroPoint:
    key: str
    title: str
    hint: str = ""
    # What on the campaign page the point refers to, if anything.
    link: str = ""


CONTENT_WARNINGS = "content_warnings"
LINES_AND_VEILS = "lines_and_veils"

POINTS = (
    SessionZeroPoint(
        "pitch",
        _("Pitch the campaign"),
        _("World, premise, what drives the group"),
    ),
    SessionZeroPoint(
        "tone",
        _("Agree on tone and play style"),
        _("Serious or light, share of combat, exploration and roleplay, lethality"),
    ),
    SessionZeroPoint(
        CONTENT_WARNINGS,
        _("Name the content warnings"),
        _("Sensitive topics the campaign will or may contain"),
        link=CONTENT_WARNINGS,
    ),
    SessionZeroPoint(
        LINES_AND_VEILS,
        _("Collect lines and veils"),
        _(
            "Everyone marks them in the campaign, anonymously, and all see the combined list"
        ),
        link=LINES_AND_VEILS,
    ),
    SessionZeroPoint(
        "safety_tools",
        _("Choose safety tools"),
        _("X-Card, pause, open door, and how to use them"),
    ),
    SessionZeroPoint(
        "table_rules",
        _("Set table rules"),
        _("Conduct, phones, alcohol, conflict between characters"),
    ),
    SessionZeroPoint(
        "scheduling",
        _("Settle scheduling"),
        _("Rhythm, length, place or platform, minimum attendance, cancellations"),
    ),
    SessionZeroPoint(
        "rules",
        _("Go through rules and house rules"),
        _("Including allowed sources and character options"),
    ),
    SessionZeroPoint(
        "group",
        _("Build characters together and link them"),
        _("How does the group know each other, why does it stay together?"),
    ),
    SessionZeroPoint(
        "ties",
        _("Tie characters to world and plot"),
        _("Patrons, factions, personal goals"),
    ),
    SessionZeroPoint(
        "advancement",
        _("Clarify advancement, rewards and character death"),
    ),
    SessionZeroPoint(
        "wishes",
        _("Ask for wishes"),
        _("What does each person want to experience?"),
    ),
    SessionZeroPoint(
        "feedback",
        _("Agree on feedback"),
        _(
            "A short round after each session (stars and wishes). Limits may "
            "change at any time."
        ),
    ),
)

KEYS = tuple(point.key for point in POINTS)

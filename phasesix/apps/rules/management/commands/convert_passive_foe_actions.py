"""Turn the canon foe actions without a roll (skill 0) into passive features.

Before ``FoeFeature`` existed, a foe's passive traits were actions with skill 0.
This command converts those of canon foes once: each becomes a
``FoeFeature`` of kind passive on the same foe, after the foe's existing
features and in the order of the actions, and the action is deleted. Homebrew
(a homebrew foe, or a homebrew action row) is left alone.

Without ``--apply`` it only lists what it would do. A row is skipped, and
listed with the reason, when the feature could not hold all of it: it is a
copy of another action or has copies (a feature cannot keep that link), its
name clashes with a feature the foe has, or the feature would not validate
(a name too long for a feature, no effect text). A second run converts
nothing new.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError
from django.db import transaction
from django.utils import translation
from transmeta import canonical_fieldname, get_real_fieldname_in_each_language

from apps.rules.models import FoeAction, FoeFeature

#: Translated action fields -> the feature field each becomes, per language.
TEXTS = {"name": "name", "effect": "description"}
#: Homebrew columns a feature has as well, copied as they are.
COPIED = (
    "is_homebrew",
    "keep_as_homebrew",
    "homebrew_campaign",
    "homebrew_character",
    "homebrew_plot",
    "visible_to_players",
)
#: Fields that select the row (``foe`` is the feature's foe too).
SELECTING = ("id", "foe", "skill")
#: Fields a feature cannot hold; a row with one of them set is skipped.
NOT_CARRIED = ("copied_from",)


def candidates():
    """The actions to convert: skill 0, canon foe, canon action row.

    A foe or row is canon when ``is_homebrew`` is false; a promoted foe keeps
    its campaign and author, so the owner columns do not decide it.
    """
    return (
        FoeAction.objects.filter(skill=0, is_homebrew=False, foe__is_homebrew=False)
        .select_related("foe")
        .order_by("foe__slug", "pk")
    )


def check_fields():
    """Refuse to run if ``FoeAction`` gained a field this command does not know."""
    known = set(TEXTS) | set(COPIED) | set(SELECTING) | set(NOT_CARRIED)
    unknown = sorted(
        f.name
        for f in FoeAction._meta.concrete_fields
        if canonical_fieldname(f) not in known
    )
    if unknown:
        raise CommandError(
            "FoeAction has fields this command does not carry over: "
            f"{', '.join(unknown)}. Extend the command before running it."
        )


def _translated(model_field):
    """``[(language, column)]`` of a translated field."""
    columns = get_real_fieldname_in_each_language(model_field)
    return [(column.rsplit("_", 1)[1], column) for column in columns]


def _names(row):
    """``{(language, casefolded name)}`` of a feature, empty names left out."""
    return {
        (language, value.strip().casefold())
        for language, column in _translated("name")
        if (value := getattr(row, column))
    }


@dataclass
class Row:
    action: FoeAction
    feature: FoeFeature
    reasons: list = field(default_factory=list)

    @property
    def converts(self):
        return not self.reasons


def _feature_for(action, ordering):
    values = {}
    for source, target in TEXTS.items():
        for (_, source_column), (_, target_column) in zip(
            _translated(source), _translated(target), strict=True
        ):
            values[target_column] = getattr(action, source_column)
    for name in COPIED:
        attname = FoeAction._meta.get_field(name).attname
        values[attname] = getattr(action, attname)
    return FoeFeature(
        foe=action.foe, kind=FoeFeature.Kind.PASSIVE, ordering=ordering, **values
    )


def plan(actions):
    """A ``Row`` per action: the unsaved feature and why it is skipped, if it is."""
    actions = list(actions)
    copies = {}
    for pk, source in FoeAction.objects.filter(
        copied_from__in=[a.pk for a in actions]
    ).values_list("pk", "copied_from"):
        copies.setdefault(source, []).append(pk)
    taken, next_ordering, rows = {}, {}, []
    for action in actions:
        foe_id = action.foe_id
        if foe_id not in taken:
            features = list(FoeFeature.objects.filter(foe_id=foe_id))
            taken[foe_id] = set().union(*(_names(f) for f in features))
            last = max((f.ordering for f in features), default=None)
            next_ordering[foe_id] = 0 if last is None else last + 1
        feature = _feature_for(action, next_ordering[foe_id])
        reasons = []
        if action.copied_from_id:
            reasons.append(
                f"it is a copy of action #{action.copied_from_id}, "
                "a feature cannot keep that link"
            )
        if action.pk in copies:
            ids = ", ".join(f"#{pk}" for pk in sorted(copies[action.pk]))
            reasons.append(f"actions {ids} are copies of it and would lose that link")
        clashes = _names(feature) & taken[foe_id]
        if clashes:
            names = ", ".join(sorted(f'"{name}" ({lang})' for lang, name in clashes))
            reasons.append(f"the foe has a feature named {names}")
        try:
            feature.full_clean()
        except ValidationError as error:
            reasons.extend(
                f"{name}: {' '.join(messages)}"
                for name, messages in error.message_dict.items()
            )
        if not reasons:
            next_ordering[foe_id] += 1
            taken[foe_id] |= _names(feature)
        rows.append(Row(action, feature, reasons))
    return rows


def _quoted(row, model_field):
    return " / ".join(
        f'"{getattr(row, column) or ""}"' for _, column in _translated(model_field)
    )


class Command(BaseCommand):
    help = (
        "Convert the actions with skill 0 of canon foes into passive features of "
        "the same foe, after its existing features, and delete the actions. "
        "Homebrew foes and homebrew action rows are left alone. Lists every row "
        "and changes nothing unless --apply is given. Rows a feature cannot hold "
        "completely (copies, name clashes, invalid values) are skipped and listed "
        "with the reason."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Convert the rows, in one transaction. Without it: a dry run.",
        )

    def handle(self, *args, apply=False, **options):
        check_fields()
        verbose = options["verbosity"] >= 2
        # Validation messages in English, like the rest of the output.
        with translation.override("en"), transaction.atomic():
            actions = candidates()
            if apply:
                actions = actions.select_for_update(of=("self",))
            rows = plan(actions)
            for row in rows:
                self._write(row, verbose)
            converted = [row for row in rows if row.converts]
            if apply:
                for row in converted:
                    row.feature.save()
                    row.action.delete()
        skipped = len(rows) - len(converted)
        if apply:
            summary = f"Converted {len(converted)} actions, skipped {skipped}."
        else:
            summary = (
                f"Dry run: {len(converted)} to convert, {skipped} skipped, nothing "
                "changed. Run with --apply to convert."
            )
        self.stdout.write(summary)

    def _write(self, row, verbose):
        action, feature, foe = row.action, row.feature, row.action.foe
        head = (
            f"{foe.slug} ({foe.name_de}), action #{action.pk} {_quoted(action, 'name')}"
        )
        if row.converts:
            self.stdout.write(
                f"convert  {head} -> passive feature {_quoted(feature, 'name')}, "
                f"ordering {feature.ordering}"
            )
        else:
            self.stdout.write(f"skip     {head}: {'; '.join(row.reasons)}")
        if verbose:
            for language, column in _translated("effect"):
                self.stdout.write(f"    effect {language}: {getattr(action, column)}")

from collections import Counter

from django.core.management import BaseCommand
from taflor_server import api

from apps.characters.models import Character
from apps.table_phasesix import bridge
from apps.table_phasesix.providers import tokens as sources
from apps.table_phasesix.signals.tokens import sync_tokens


def character_token_counts():
    """``{character pk: tokens}`` for the characters with a token on any table, read from
    the tokens' sources (``api.source_of``)."""
    counts = Counter()
    # TODO(SW-tokens): api.objects_with_sources(PROVIDER_ID, REF_CHARACTER) once G22 is
    # on Taflor's main; until then every token's source is read here.
    tokens = bridge.object_model().objects.filter(kind=api.KIND_TOKEN)
    for token in tokens.iterator():
        ref = api.source_of(token)
        if (
            ref is not None
            and ref.provider == sources.PROVIDER_ID
            and ref.kind == sources.REF_CHARACTER
        ):
            pk = sources.number(ref.id)
            if pk is not None:
                counts[pk] += 1
    return counts


class Command(BaseCommand):
    help = (
        "Bring the tokens of characters up to date with them, as the live sync does "
        "(signals.tokens.sync_tokens): the status effects, the civic score of Sternlos "
        "characters (on tables where Sternlos is played) and keys a token lacks. --health "
        "also sets every token's health to its character's (overwriting health set by hand "
        "on a table). Master plot tables keep their health. Writes and sends only tokens "
        "that change; changes no character. Run it after template modifiers changed."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--extension",
            metavar="IDENTIFIER",
            help="Only characters with this extension (e.g. project2070).",
        )
        parser.add_argument(
            "--health",
            action="store_true",
            help="Also set each token's health to its character's.",
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Only count what would change."
        )

    def handle(self, *args, extension=None, health=False, dry_run=False, **options):
        keys = {"civic", "status_effects"} | ({"health"} if health else set())
        counts = character_token_counts()
        characters = Character.objects.filter(pk__in=counts)
        if extension:
            characters = characters.filter(extensions__identifier=extension)
        synced = tokens = changed = 0
        for pk in characters.order_by("pk").values_list("pk", flat=True):
            synced += 1
            tokens += counts[pk]
            changed_tokens = sync_tokens(Character, pk, keys, dry_run=dry_run)
            changed += len(changed_tokens)
            if changed_tokens and options["verbosity"] > 1:
                self.stdout.write(f"{pk}: {len(changed_tokens)}")
        verb = "would change" if dry_run else "changed"
        self.stdout.write(
            f"{synced} characters with {tokens} tokens: {changed} tokens {verb}."
        )

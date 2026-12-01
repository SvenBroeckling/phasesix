from django.core.management import BaseCommand

from apps.characters.models import Character
from apps.table.models import TableObject
from apps.table.signals import sync_token_health


def characters_with_tokens(extension=None):
    """The characters with a token on any table; with ``extension`` (an
    identifier, such as project2070) only those that have it."""
    characters = Character.objects.filter(
        pk__in=TableObject.objects.filter(
            kind=TableObject.KIND_TOKEN, character__isnull=False
        ).values("character_id")
    )
    if extension:
        characters = characters.filter(extensions__identifier=extension)
    return characters.order_by("pk")


class Command(BaseCommand):
    help = (
        "Bring the tokens of characters up to date with them, as the live sync "
        "does (signals.sync_token_health): the civic score of Sternlos "
        "characters (on tables where Sternlos is played), the status effects, "
        "and keys a token lacks. --health also sets every token's "
        "health to its character's (overwriting health set by hand on a "
        "table). Writes and broadcasts only tokens that change; changes no "
        "character. Run it after template modifiers changed."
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
        keys = {"civic", "status_effects"}
        if health:
            keys.add("health")
        characters = 0
        tokens = 0
        changed = 0
        for character in characters_with_tokens(extension).iterator():
            characters += 1
            tokens += TableObject.objects.filter(
                kind=TableObject.KIND_TOKEN, character=character
            ).count()
            changed_tokens = sync_token_health(character, keys, dry_run=dry_run)
            changed += len(changed_tokens)
            if changed_tokens and options["verbosity"] > 1:
                self.stdout.write(f"{character.pk} {character}: {len(changed_tokens)}")
        verb = "would change" if dry_run else "changed"
        self.stdout.write(
            f"{characters} characters with {tokens} tokens: {changed} tokens {verb}."
        )

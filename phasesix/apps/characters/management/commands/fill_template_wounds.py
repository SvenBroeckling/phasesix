"""List the characters below their max health and fill them up (TW1).

Before TW1 a template's health bonus raised a character's max health without
raising its health, and new NPCs started at 6 health whatever their lineage's
base max. Such characters look wounded although they never took damage. This
command lists every character whose health is below its max health and, without
``--dry-run``, sets them to full health. It cannot tell such characters from
ones that really took damage in play, so list them first and choose with
``--character`` or ``--npcs``.
"""

from django.core.management import BaseCommand, CommandError

from apps.characters.models import Character


class Command(BaseCommand):
    help = (
        "List characters whose health is below their max health and set them to "
        "full health (with --dry-run only list them)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only list the characters, change nothing.",
        )
        parser.add_argument(
            "--character",
            action="append",
            dest="slugs",
            metavar="SLUG",
            help="Only this character (by slug); may be given several times.",
        )
        parser.add_argument(
            "--npcs",
            action="store_true",
            help="Only plot characters (plot NPCs and predefined characters).",
        )

    def handle(self, *args, dry_run=False, slugs=None, npcs=False, **options):
        characters = Character.objects.select_related(
            "created_by", "lineage", "plot", "campaign"
        ).order_by("pk")
        if slugs:
            characters = characters.filter(slug__in=slugs)
            missing = set(slugs) - set(characters.values_list("slug", flat=True))
            if missing:
                raise CommandError(f"No character with slug {', '.join(missing)}")
        if npcs:
            characters = characters.filter(campaign__isnull=True, plot__isnull=False)

        below = []
        for character in characters.iterator(chunk_size=200):
            maximum = character.max_health
            if character.health < maximum:
                below.append((character, maximum))
                self.stdout.write(self.describe(character, maximum))

        if dry_run:
            self.stdout.write(f"{len(below)} characters below their max health.")
            return
        for character, maximum in below:
            Character.objects.filter(pk=character.pk).update(health=maximum)
        self.stdout.write(f"{len(below)} characters set to full health.")

    @staticmethod
    def describe(character, maximum):
        if character.is_plot_npc:
            kind = "plot NPC"
        elif character.is_plot_character:
            kind = "pregen"
        else:
            kind = "PC"
        owner = character.created_by.username if character.created_by else "-"
        return (
            f"{character.slug}\t{character.name}\towner {owner}\t{kind}\t"
            f"health {character.health}/{maximum}\t"
            f"created {character.created_at:%Y-%m-%d}"
        )

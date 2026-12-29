from django.core.management.base import BaseCommand, CommandError

from apps.worlds.models import WikiPage, World
from apps.worlds.wiki_page_links import names_of, release_links


class Command(BaseCommand):
    help = (
        "Unlink the foes, gods and copies of characters from the wiki pages of a "
        "world, or from some of them, so the pages or the world can be deleted. "
        "Each one keeps the text and image it shows. If not everyone who sees it can "
        "read the page, as in a private or an inactive world, it stays linked. The "
        "originals of the pages' persons stay linked too; they are deleted with "
        "their page."
    )

    def add_arguments(self, parser):
        parser.add_argument("world", help="The slug of the world.")
        parser.add_argument(
            "pages", nargs="*", help="The slugs of its pages; without any, all of them."
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Only count the links."
        )
        parser.add_argument(
            "--publish",
            action="store_true",
            help=(
                "Also release the links to pages that not everyone can read. This "
                "PUBLISHES the first paragraph and the image of those pages: on "
                "foes and gods and on the sheets of player characters for "
                "everyone, without a login, and in the search; on the characters "
                "of a plot for its campaign."
            ),
        )

    def handle(self, *args, world, pages, dry_run, publish, **options):
        found = World.objects.filter(slug=world).first()
        if found is None:
            raise CommandError(f"No world has the slug {world!r}.")
        released_from = WikiPage.objects.filter(world=found)
        if pages:
            released_from = released_from.filter(slug__in=pages)
            missing = set(pages) - set(released_from.values_list("slug", flat=True))
            if missing:
                raise CommandError(
                    f"The world has no page {', '.join(sorted(missing))}."
                )
        counts, kept = release_links(released_from, publish=publish, dry_run=dry_run)
        verb = "Would unlink" if dry_run else "Unlinked"
        for model, count in counts.items():
            self.stdout.write(f"{verb} {count} {model._meta.verbose_name_plural}.")
        if kept:
            self.stdout.write(
                f"Still linked, as not everyone can read the page: {names_of(kept)}. "
                "--publish releases them as well and publishes its text and image."
            )

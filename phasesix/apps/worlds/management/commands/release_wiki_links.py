from django.core.management.base import BaseCommand, CommandError

from apps.worlds.models import WikiPage, World
from apps.worlds.wiki_page_links import linked_objects, release_links


class Command(BaseCommand):
    help = (
        "Unlink the foes, gods and copies of characters from the wiki pages of a "
        "world, or from some of them, so the pages or the world can be deleted. "
        "Each one keeps the text and image it shows. The originals of the pages' "
        "persons stay linked; they are deleted with their page."
    )

    def add_arguments(self, parser):
        parser.add_argument("world", help="The slug of the world.")
        parser.add_argument(
            "pages", nargs="*", help="The slugs of its pages; without any, all of them."
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Only count the links."
        )

    def handle(self, *args, world, pages, dry_run, **options):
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
        if dry_run:
            counts = {
                objects.model: objects.count()
                for objects in linked_objects(released_from)
            }
        else:
            counts = release_links(released_from)
        verb = "Would unlink" if dry_run else "Unlinked"
        for model, count in counts.items():
            self.stdout.write(f"{verb} {count} {model._meta.verbose_name_plural}.")

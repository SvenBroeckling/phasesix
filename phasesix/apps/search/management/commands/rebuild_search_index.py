import time

from django.core.management.base import BaseCommand

from apps.search import registry
from apps.search.service import rebuild


class Command(BaseCommand):
    help = "Rewrite the search index (all kinds, or those given with --kind)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--kind",
            action="append",
            choices=[provider.kind for provider in registry.providers()],
            help="Only this kind; may be repeated.",
        )

    def handle(self, *args, kind=None, **options):
        started = time.monotonic()
        counts = rebuild(kind)
        for name, count in counts.items():
            self.stdout.write(f"{name}: {count}")
        self.stdout.write(
            f"{sum(counts.values())} documents in {time.monotonic() - started:.1f}s"
        )

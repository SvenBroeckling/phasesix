from django.core.management import BaseCommand
from taflor_server import protocol

from apps.table_phasesix import bridge

#: What the server says first on every connection, with a version no client speaks: the
#: page then takes its JavaScript for outdated and reloads (Taflor's ``protocolVersion.js``).
#: The reloaded page hears the real version and stays.
OUTDATED = {"type": "protocol", "version": 0}


class Command(BaseCommand):
    help = (
        "Make every open table page reload once, to get the JavaScript of a new release. "
        "Taflor does that itself only when its protocol version changes. Run it once "
        "after a deploy, when all web and websocket containers run the new version. A "
        "browser that isn't connected at that moment doesn't get the message."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Only count the tables."
        )

    def handle(self, *args, dry_run=False, **options):
        # The groups and the message are no promised interface of Taflor:
        # test_reload_command checks them over a real connection.
        tables = bridge.table_model().objects.only("pk").order_by("pk")
        count = 0
        for table in tables:
            count += 1
            if not dry_run:
                protocol.group_send(table.gm_group, OUTDATED)
                protocol.group_send(table.players_group, OUTDATED)
        verb = "would be told" if dry_run else "told"
        self.stdout.write(f"{count} tables {verb} to reload their open pages.")

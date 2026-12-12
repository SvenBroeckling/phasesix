"""The beat task that keeps Taflor's audit log at 365 days (``tasks.prune_table_audit``)."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from taflor_server.models import AuditEntry

from apps.table_phasesix.tasks import prune_table_audit


class PruneTableAuditTests(TestCase):
    def test_rows_older_than_a_year_go_and_the_others_stay(self):
        now = timezone.now()
        old = AuditEntry.objects.create(
            action="game.archive", at=now - timedelta(days=366)
        )
        recent = AuditEntry.objects.create(
            action="game.archive", at=now - timedelta(days=364)
        )
        prune_table_audit.delay()
        self.assertFalse(AuditEntry.objects.filter(pk=old.pk).exists())
        self.assertTrue(AuditEntry.objects.filter(pk=recent.pk).exists())

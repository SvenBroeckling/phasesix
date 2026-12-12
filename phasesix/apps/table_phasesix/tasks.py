from celery import shared_task
from django.core.management import call_command


@shared_task
def prune_table_audit():
    """Daily: delete the table's audit rows older than Taflor's default of 365 days. Taflor's
    standalone server prunes at each start, a host like PhaseSix from its own scheduler."""
    call_command("taflor_audit_prune")

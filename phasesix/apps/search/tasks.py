from celery import shared_task
from django.core.management import call_command


@shared_task
def rebuild_search_index():
    """Nightly safety net: ``update()`` calls and related edits leave texts stale."""
    call_command("rebuild_search_index")

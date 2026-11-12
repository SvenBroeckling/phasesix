from celery import shared_task
from django.core.management import call_command


@shared_task
def delete_anonymous_characters():
    """Daily: the characters of visitors without an account, after 24 hours."""
    call_command("delete_anonymous_characters")

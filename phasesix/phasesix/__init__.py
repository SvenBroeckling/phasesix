# The Celery app is set up with Django, so @shared_task binds to it.
from phasesix.celery import app as celery_app

__all__ = ("celery_app",)

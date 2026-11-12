"""The Celery app. Workers run the tasks of every app's ``tasks.py``, one beat
enqueues ``CELERY_BEAT_SCHEDULE``. All settings are the ``CELERY_*`` ones in
``phasesix/settings.py``; conventions for tasks are in AGENTS.md.

    celery -A phasesix worker -l info     # runs tasks
    celery -A phasesix beat -l info       # the schedule; exactly one
    celery -A phasesix inspect ping       # is a worker alive?
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "phasesix.settings")

app = Celery("phasesix")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

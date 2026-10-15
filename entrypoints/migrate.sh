#!/bin/sh

/app/.venv/bin/python manage.py migrate
/app/.venv/bin/python manage.py remove_stale_contenttypes --include-stale-apps --noinput
# /app/.venv/bin/python manage.py clear_unused_images
# The virtual table's offline dev harness is not needed in production.
/app/.venv/bin/python manage.py collectstatic --noinput \
    --ignore "table/dev.html" --ignore "table/dev-media/*" --ignore "table/js/dev/*"
/app/.venv/bin/python manage.py compress -f


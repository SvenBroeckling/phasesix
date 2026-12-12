#!/bin/sh

# Taflor takes over the tables of the retired apps.table: record table.0001_taflor_initial
# once (does nothing after that and on a fresh database). Without it migrate fails.
/app/.venv/bin/python manage.py taflor_adopt_tables || exit 1
/app/.venv/bin/python manage.py migrate
# Taflor: install the plugins of TABLE_PLUGINS' `preinstalled` list that aren't installed
# yet (none while it is empty). Logs a failure and goes on.
/app/.venv/bin/python manage.py taflor_plugins_preinstall
/app/.venv/bin/python manage.py remove_stale_contenttypes --include-stale-apps --noinput
# /app/.venv/bin/python manage.py clear_unused_images
# Taflor's offline dev harness and its type-check config are not needed in production.
/app/.venv/bin/python manage.py collectstatic --noinput \
    --ignore "table/dev.html" --ignore "table/dev-media/*" --ignore "table/js/dev/*" \
    --ignore "table/tsconfig.json"


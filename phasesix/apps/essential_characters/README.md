# Retired Tirakan Essential app

This package exists only to load migrations. Keep its installed-app entry,
AppConfig, empty models module, and historical migrations until a coordinated
migration squash removes cross-app dependencies.

Migration 0006 deletes the Essential character, skill, and bond tables and their
relations. Companion migrations remove the campaign/plot ruleset fields and
Essential catalog fields. Campaigns, plots, ordinary characters, and shared
catalog records survive; Essential statistics are not converted. Uploaded files
are not deleted.

Back up the database before deployment and stop application workers while
applying the migrations. Reversing the schema cannot restore deleted data or
permissions.

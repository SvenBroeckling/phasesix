"""``ObjectLink`` loses the four token foreign keys (character, foe, pet, vehicle), which
nothing writes since 0004, and its check allows only a handout or a location. The
reverse brings the columns back empty."""

from django.db import migrations, models
from django.db.models import Q

TOKEN_FIELDS = ("character", "foe", "character_foe", "character_vehicle")
PLOT_ITEM_FIELDS = ("handout", "location")


def exactly_one(fields):
    """``table_links.models.exactly_one``, frozen for this migration."""
    return Q.create(
        [
            Q(**{f"{field}__isnull": field != chosen for field in fields})
            for chosen in fields
        ],
        connector=Q.OR,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("table_links", "0004_drop_token_links"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="objectlink",
            name="table_links_objectlink_one_target",
        ),
        *(
            migrations.RemoveField(model_name="objectlink", name=field)
            for field in TOKEN_FIELDS
        ),
        migrations.AddConstraint(
            model_name="objectlink",
            constraint=models.CheckConstraint(
                condition=exactly_one(PLOT_ITEM_FIELDS),
                name="table_links_objectlink_one_target",
            ),
        ),
    ]

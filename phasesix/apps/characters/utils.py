from django.urls import reverse


def is_tirakan_world(world):
    return bool(world and world.extension and world.extension.identifier == "tirakan")


def phasesix_character_creation_url(world):
    if not world or not world.extension:
        return reverse("characters:create_character")

    if not world.extension.fixed_epoch:
        return reverse(
            "characters:create_character_epoch", kwargs={"world_pk": world.extension.id}
        )

    if not world.extension.fixed_extensions.exists():
        return reverse(
            "characters:create_character_extensions",
            kwargs={
                "world_pk": world.extension.id,
                "epoch_pk": world.extension.fixed_epoch.id,
            },
        )

    return reverse(
        "characters:create_character_data",
        kwargs={
            "world_pk": world.extension.id,
            "epoch_pk": world.extension.fixed_epoch.id,
        },
    )


def crit_successes(value, crit_threshold=11):
    """Returns the number of additional successes caused by crits"""
    ca = 0
    while value > crit_threshold - 1:
        value -= 6
        ca += 1
    return ca

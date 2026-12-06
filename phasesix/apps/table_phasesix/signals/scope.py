"""A campaign's or plot's table game follows the record (``bridge.update_game``), its
tables learn when the people at them change (``api.members_changed``), and what table
instances keep (``bridge.table_memo``) is forgotten when a record it holds changes."""

from django.db import transaction
from django.db.models.signals import post_delete, post_init, post_save
from django.dispatch import receiver
from taflor_server import api

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.plots.models import Handout, Location, Plot
from apps.rules.models import Foe
from apps.table_links.models import GameLink, ObjectLink
from apps.table_phasesix import bridge


@receiver(post_save, sender=Campaign)
@receiver(post_delete, sender=Campaign)
@receiver(post_save, sender=Plot)
@receiver(post_delete, sender=Plot)
@receiver(post_save, sender=GameLink)
@receiver(post_delete, sender=GameLink)
@receiver(post_save, sender=Foe)
@receiver(post_delete, sender=Foe)
@receiver(post_save, sender=ObjectLink)
@receiver(post_delete, sender=ObjectLink)
@receiver(post_save, sender=Handout)
@receiver(post_delete, sender=Handout)
@receiver(post_save, sender=Location)
@receiver(post_delete, sender=Location)
def forget_table_memos(sender, **kwargs):
    bridge.table_records_changed()


def members_changed(campaign_id):
    """Tell the tables of the campaign ``campaign_id`` that their members changed."""
    if campaign_id is None:
        return
    campaign = Campaign.objects.filter(pk=campaign_id).first()
    if campaign is None:
        return
    for table in bridge.tables_of(campaign):
        api.members_changed(table)


def _game_key(campaign):
    """What the game and the members follow, from the loaded fields only: reading a
    deferred one in ``post_init`` would load it and recurse."""
    loaded = campaign.__dict__
    return (loaded.get("name"), loaded.get("visibility"), loaded.get("created_by_id"))


@receiver(post_init, sender=Campaign)
def remember_campaign(sender, instance, **kwargs):
    instance._table_game_key = _game_key(instance)


@receiver(post_save, sender=Campaign)
def campaign_saved(sender, instance, created, **kwargs):
    """A renamed campaign renames its game, a visibility change reaches its game and
    its plots' games, a new game master the tables' members."""
    before = getattr(instance, "_table_game_key", None)
    instance._table_game_key = after = _game_key(instance)
    if created or before is None or before == after:
        return
    bridge.update_game(instance)
    for link in GameLink.objects.filter(plot__campaign=instance).select_related("plot"):
        bridge.update_game(link.plot)
    if before[2] != after[2]:
        members_changed(instance.pk)


@receiver(post_init, sender=Plot)
def remember_plot(sender, instance, **kwargs):
    instance._table_game_name = instance.__dict__.get("name")


@receiver(post_save, sender=Plot)
def plot_saved(sender, instance, created, **kwargs):
    """A renamed plot renames its game (a master's or a campaign's plot copy)."""
    before = getattr(instance, "_table_game_name", None)
    instance._table_game_name = instance.name
    if not created and before != instance.name:
        bridge.update_game(instance)


def _member_key(character):
    return (
        character.__dict__.get("campaign_id"),
        character.__dict__.get("created_by_id"),
        character.__dict__.get("name"),
    )


@receiver(post_init, sender=Character)
def remember_character(sender, instance, **kwargs):
    instance._table_member_key = _member_key(instance)


@receiver(post_save, sender=Character)
def character_saved(sender, instance, created, **kwargs):
    """A player character that joins, leaves, changes hands or gets a new name changes
    who sits at the campaign's tables (``PhaseSixHost.members`` names them)."""
    before = getattr(instance, "_table_member_key", (None, None, None))
    if created:
        before = (None, None, None)
    instance._table_member_key = after = _member_key(instance)
    if before == after:
        return
    campaigns = {before[0], after[0]} - {None}
    for campaign_id in campaigns:
        transaction.on_commit(lambda pk=campaign_id: members_changed(pk))


@receiver(post_delete, sender=Character)
def character_deleted(sender, instance, **kwargs):
    if instance.campaign_id is not None:
        campaign_id = instance.campaign_id
        transaction.on_commit(lambda: members_changed(campaign_id))

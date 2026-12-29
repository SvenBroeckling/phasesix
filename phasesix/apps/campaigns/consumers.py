import json
import logging
import random
from functools import cached_property

import requests
from asgiref.sync import async_to_sync
from channels.generic.websocket import WebsocketConsumer
from channels.layers import get_channel_layer
from django.contrib.auth.models import AnonymousUser
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils.translation import gettext as _

from apps.campaigns.models import Campaign, Roll
from apps.campaigns.templatetags.campaign_extras import int_with_sign
from apps.campaigns.ws_rooms import is_valid_room_name
from apps.characters.models import Character
from apps.plots.models import Handout, Location
from apps.rules.models import Foe
from apps.table_phasesix import dice, showcase
from apps.table_phasesix.rolls import broadcast_roll, landing_token, without_foe_name
from apps.worlds.shown import NO_VIEWER, Reader, shown_image_owner

logger = logging.getLogger(__name__)


def _send_roll_link_to_channel(ctx, roll_string, header):
    header_urlencoded = header.replace(" ", "%20").replace(":", "%3A")
    async_to_sync(get_channel_layer().group_send)(
        ctx["ws_room_name"],
        {
            "type": "tale_spire_roll_link",
            "message": {
                "url": f"talespire://dice/{header_urlencoded}:{roll_string}",
                "character": ctx["character_name"],
            },
        },
    )


def _send_to_channel(ctx, roll_obj, latest_initiative=None):
    """Announce a roll in its room. ``latest_initiative`` is the character's new
    latest initiative after an initiative roll: the sheets in the room show it
    at once (campaign_socket.js)."""
    message = {
        "roll": roll_obj.roll_string,
        "result_list": roll_obj.get_dice_list(),
        "result_html": render_to_string(
            "campaigns/_dice_socket_results.html", {"roll": roll_obj}
        ),
        "header": roll_obj.header,
        "description": roll_obj.description,
        "character": ctx["character_name"],
    }
    if latest_initiative is not None and ctx["character"]:
        message["character_id"] = ctx["character"].pk
        message["latest_initiative"] = latest_initiative
    async_to_sync(get_channel_layer().group_send)(
        ctx["ws_room_name"], {"type": "dice_roll", "message": message}
    )


def _send_to_discord(roll_obj, character_name, character=None, campaign=None):
    if not campaign or not campaign.discord_integration:
        return

    url = campaign.discord_webhook_url if campaign else None
    if not url:
        return

    dice_result = ", ".join(str(r) for r in roll_obj.get_dice_list())
    if roll_obj.modifier:
        dice_result += int_with_sign(roll_obj.modifier)
    dice_result += f" = {roll_obj.get_sum()}"

    json_data = {
        "content": f"**{roll_obj.header}** {dice_result}",
        "username": character_name,
    }
    if roll_obj.description:
        json_data["embeds"] = [{"description": roll_obj.description}]

    if character:
        json_data["avatar_url"] = character.get_image_url()
    elif campaign:
        json_data["avatar_url"] = campaign.get_image_url()

    headers = {"User-Agent": "PhaseSix Dice Roller (https://phasesix.org, v1.0)"}
    try:
        response = requests.post(url, json=json_data, headers=headers, timeout=10)
        response.raise_for_status()
    except Exception:
        logger.exception("Error sending to Discord")


def wants_discord(campaign):
    """Whether ``campaign`` posts its rolls to a Discord webhook."""
    return bool(
        campaign is not None
        and campaign.discord_integration
        and campaign.discord_webhook_url
    )


def queue_discord_post(roll_obj, header=None):
    """Post ``roll_obj`` to its campaign's Discord in a Celery task once committed
    (``tasks.post_roll_to_discord``), so a slow or failing Discord never holds up
    or breaks the roll. Without a broker the post is dropped at once and logged
    (no retries that would hold up each roll)."""
    from apps.campaigns.tasks import post_roll_to_discord

    if wants_discord(roll_obj.campaign):
        transaction.on_commit(
            lambda: post_roll_to_discord.apply_async(
                (roll_obj.pk, header), retry=False
            ),
            robust=True,
        )


def send_saved_roll_to_discord(roll_obj, header=None):
    """Post a saved roll as a roll of its character (a pet's roll is its owner's),
    else of its campaign; ``header`` instead of the roll's own."""
    if header is not None:
        roll_obj.header = header
    character = roll_obj.character
    name = character.name if character is not None else roll_obj.campaign.name
    _send_to_discord(roll_obj, name, character, roll_obj.campaign)


def _get_roll_context(character_id, campaign_id, minimum_roll):
    from apps.characters.models import Character

    if character_id:
        character = Character.objects.get(id=character_id)
        campaign = character.pc_or_npc_campaign
        return {
            "character": character,
            "campaign": campaign,
            "ws_room_name": character.ws_room_name,
            "character_name": character.name,
            "minimum_roll": minimum_roll or character.minimum_roll,
        }

    campaign = Campaign.objects.get(id=campaign_id)
    return {
        "character": None,
        "campaign": campaign,
        "ws_room_name": campaign.ws_room_name,
        "character_name": campaign.name,
        "minimum_roll": minimum_roll or 5,
    }


def roll_and_send(
    character_id,
    roll_string,
    header,
    description,
    campaign_id=None,
    save_to=None,
    minimum_roll=None,
    user=None,
    foe_token_id=None,
    can_crit=True,
) -> list[int] | None:
    """Roll, record and announce a roll of a character or a campaign.

    ``user`` is who rolled (their dice skin and effects show on the table),
    ``foe_token_id`` the foe token of a table the roll is for, if any;
    ``can_crit`` False for an attack mode without crits (burst fire). Returns
    the dice, or None when the campaign rolls with real dice; see
    ``send_roll`` for the saved ``Roll``.
    """
    if not character_id and not campaign_id:
        return []
    roll_obj = send_roll(
        character_id,
        roll_string,
        header,
        description,
        campaign_id=campaign_id,
        save_to=save_to,
        minimum_roll=minimum_roll,
        user=user,
        token_id=foe_token_id,
        can_crit=can_crit,
    )
    return roll_obj.get_dice_list() if roll_obj is not None else None


def send_roll(
    character_id,
    roll_string,
    header,
    description,
    campaign_id=None,
    save_to=None,
    minimum_roll=None,
    user=None,
    token_id=None,
    character_foe_id=None,
    can_crit=True,
) -> Roll | None:
    """``roll_and_send``, returning the saved ``Roll``.

    None means nothing was rolled: the campaign rolls with real dice
    (``roll_on_site`` is off). ``character_foe_id`` is the pet a roll of its
    owner's character is for (saved on the ``Roll``). ``token_id`` is the table
    token the dice land on: a foe token (``roll_and_send``'s ``foe_token_id``) or
    a token of that pet (its panel), checked by ``rolls.landing_token``. The dice follow the
    ``phasesix`` rules of the tables (``table_phasesix.dice``); the campaign
    page lists them highest first, as before.
    """
    ctx = _get_roll_context(character_id, campaign_id, minimum_roll)

    if not ctx["campaign"] or ctx["campaign"].roll_on_site:
        result = dice.evaluate(
            dice.parse(roll_string),
            {"minimum": ctx["minimum_roll"], "can_crit": can_crit},
            random,
        )
        values = sorted(dice.die_values(result["dice"]), reverse=True)
        roll_obj = Roll(
            campaign=ctx["campaign"],
            character=ctx["character"],
            description=description,
            roll_string=roll_string,
            results_csv=",".join(str(value) for value in values),
            modifier=result["detail"]["modifier"],
            minimum_roll=ctx["minimum_roll"],
            can_crit=can_crit,
            character_foe_id=character_foe_id,
        )
        roll_obj.header = _saved_header(roll_obj, header, token_id)
        roll_obj.save()

        latest_initiative = None
        # The original of a wiki page isn't played: its roll is only a roll.
        if (
            save_to == "initiative"
            and ctx["character"]
            and not ctx["character"].is_original
        ):
            latest_initiative = roll_obj.get_sum()
            ctx["character"].latest_initiative = latest_initiative
            ctx["character"].save()

        _send_to_channel(ctx, roll_obj, latest_initiative=latest_initiative)
        broadcast_roll(roll_obj, result, user=user, token_id=token_id)
        queue_discord_post(roll_obj)
        return roll_obj

    if ctx["campaign"] and ctx["campaign"].tale_spire_integration:
        _send_roll_link_to_channel(ctx, roll_string, header)

    return None


def _saved_header(roll_obj, header, token_id):
    """The header ``roll_obj`` is saved and announced with. A roll for a foe token
    hidden from the players leaves the foe's name out (``rolls.without_foe_name``):
    "Bite", not "Ghoul: Bite". The campaign page, its roll history and Discord show
    the header to everyone, the GM included. Cut to the field's length, so a long
    foe or action name doesn't break the roll."""
    if header and token_id is not None:
        token = landing_token(roll_obj, token_id)
        if token is not None and token.hidden_from_players:
            header = without_foe_name(header, token)
    return header[: Roll._meta.get_field("header").max_length] if header else header


class DiceConsumer(WebsocketConsumer):
    reveal_models = {
        "show_npc": Character,
        "show_handout": Handout,
        "show_location": Location,
        "show_foe": Foe,
    }
    # How each revealed model belongs to the campaign's plot: linked by an
    # element, or on the plot in no scene (its own NPCs, handouts, locations,
    # the foes of its pool).
    reveal_on_plot = {
        Character: "plot__campaign",
        Handout: "plot__campaign",
        Location: "plot__campaign",
        Foe: "plots__campaign",
    }
    # What the table's image showcase calls the revealed item.
    showcase_kinds = {
        "show_npc": showcase.KIND_NPC,
        "show_handout": showcase.KIND_HANDOUT,
        "show_location": showcase.KIND_LOCATION,
        "show_foe": showcase.KIND_PLOT_FOE,
    }

    def connect(self):
        self.room_name = self.scope["url_route"]["kwargs"]["room_name"]
        if not is_valid_room_name(self.room_name):
            self.close()
            return
        async_to_sync(self.channel_layer.group_add)(self.room_name, self.channel_name)
        self.accept()

    @cached_property
    def may_view_rolls(self):
        """Rolls in a campaign room reach only who may see the campaign's rolls.

        Checked once per connection; a character room (a character without a
        campaign) is open to everyone with its name.
        """
        kind, _, rest = self.room_name.partition("-")
        if kind != "campaign":
            return True
        campaign = self.room_campaign(rest.partition("-")[0])
        return campaign is not None and campaign.may_view_rolls(self.user)

    def disconnect(self, code):
        async_to_sync(self.channel_layer.group_discard)(
            self.room_name, self.channel_name
        )

    # websocket receive
    def receive(self, text_data=None, bytes_data=None):
        data = json.loads(text_data)
        if not isinstance(data, dict):
            return
        message_type = data.get("type")
        if message_type == "dice_roll" or (
            message_type is None and data.get("roll") is not None
        ):
            target = self.roll_target(data)
            if target is None:
                return
            if not self.may_roll(target):
                self.refuse(
                    _("You may not roll for this character.")
                    if isinstance(target, Character)
                    else _("Only the game master may roll for the campaign.")
                )
                return
            pet = self.roll_pet(target, data)
            if pet is False:
                return
            roll_and_send(
                data.get("character", None),
                data["roll"],
                data["header"],
                data.get("description"),
                data.get("campaign", None),
                data.get("save_to", None),
                # A pet rolls with its own minimum, not its owner's.
                minimum_roll=pet.minimum_roll if pet else None,
                user=self.user,
                # A foe roll is a campaign roll; only the GM makes those.
                foe_token_id=(
                    data.get("foe_token") if isinstance(target, Campaign) else None
                ),
                # Only an explicit false (an attack mode without crits) turns them off.
                can_crit=data.get("can_crit") is not False,
            )
            return

        if message_type in self.reveal_models:
            self.show_plot_item(message_type, data)

    @property
    def user(self):
        return self.scope.get("user") or AnonymousUser()

    def room_campaign(self, campaign_id):
        try:
            campaign = Campaign.objects.filter(id=campaign_id).first()
        except (TypeError, ValueError):
            return None
        if campaign is None or campaign.ws_room_name != self.room_name:
            return None
        return campaign

    def roll_target(self, data):
        """The character or campaign of this room the roll is for, else None."""
        if not data.get("character"):
            return self.room_campaign(data.get("campaign"))
        try:
            target = Character.objects.filter(id=data["character"]).first()
        except (TypeError, ValueError):
            return None
        if target is None or target.ws_room_name != self.room_name:
            return None
        return target

    def roll_pet(self, target, data):
        """The pet (``CharacterFoe``) of the roll's character that ``data["pet"]``
        names (its sidebar on the sheet), None for a roll that names none, False
        for a pet that isn't the character's: nothing is rolled then."""
        if not data.get("pet"):
            return None
        if not isinstance(target, Character):
            return False
        try:
            pet = target.characterfoe_set.filter(id=data["pet"]).first()
        except (TypeError, ValueError):
            return False
        return pet if pet is not None else False

    def may_roll(self, target):
        """Rolls follow the sheet's edit rights.

        A character's rolls follow ``Character.may_edit``, so anyone may roll
        for a character nobody owns, as anyone may edit it. Campaign and foe
        rolls need the logged-in game master.
        """
        user = self.user
        if isinstance(target, Character):
            return target.may_edit(user)
        return user.is_authenticated and target.may_edit(user)

    def refuse(self, message):
        """Tell this socket's user why nothing happened."""
        self.send(text_data=json.dumps({"type": "refused", "message": str(message)}))

    def show_plot_item(self, message_type, data):
        campaign = self.room_campaign(data.get("campaign"))
        if campaign is None:
            return
        user = self.user
        if not (user.is_authenticated and campaign.may_edit(user)):
            self.refuse(_("Only the game master may show this to the players."))
            return

        model = self.reveal_models[message_type]
        try:
            item = model.objects.filter(
                Q(plotelement__plot__campaign=campaign)
                | Q(**{self.reveal_on_plot[model]: campaign}),
                id=data.get("item"),
            ).first()
        except (TypeError, ValueError):
            return
        if item is None:
            return
        # What everyone in the campaign may see: a foe may show its wiki page's.
        pictured = shown_image_owner(item, Reader(NO_VIEWER, campaign=campaign))
        if pictured is None:
            return

        async_to_sync(self.channel_layer.group_send)(
            self.room_name,
            {
                "type": "plot_item_reveal",
                # Who sits at one of the campaign's tables sees it there.
                "table_user_ids": sorted(showcase.users_at_tables(campaign)),
                "message": {"image_url": pictured.image.url, "name": item.name},
            },
        )
        # The campaign's tables show it too, in their showcase; a failure there
        # must not cost the campaign page its reveal.
        try:
            showcase.show_on_campaign_tables(
                campaign,
                showcase.showcase(self.showcase_kinds[message_type], item, campaign),
            )
        except Exception:
            logger.exception("Could not show %s on the campaign's tables", item)

    # group receive
    def dice_roll(self, event):
        if self.may_view_rolls:
            self.send(text_data=json.dumps(event))

    def tale_spire_roll_link(self, event):
        self.send(text_data=json.dumps(event))

    def plot_item_reveal(self, event):
        user = self.user
        if user.is_authenticated and user.pk in event["table_user_ids"]:
            return
        self.send(
            text_data=json.dumps(
                {"type": "plot_item_reveal", "message": event["message"]}
            )
        )

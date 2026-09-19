import json
import logging

import requests
from asgiref.sync import async_to_sync
from channels.generic.websocket import WebsocketConsumer
from channels.layers import get_channel_layer
from django.template.loader import render_to_string

from campaigns.models import Campaign, Roll
from campaigns.templatetags.campaign_extras import int_with_sign
from campaigns.ws_rooms import is_valid_room_name
from characters.dice import roll
from characters.models import Character
from plots.models import Handout, Location
from rules.models import Foe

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


def _send_to_channel(ctx, roll_obj):
    async_to_sync(get_channel_layer().group_send)(
        ctx["ws_room_name"],
        {
            "type": "dice_roll",
            "message": {
                "roll": roll_obj.roll_string,
                "result_list": roll_obj.get_dice_list(),
                "result_html": render_to_string(
                    "campaigns/_dice_socket_results.html", {"roll": roll_obj}
                ),
                "header": roll_obj.header,
                "description": roll_obj.description,
                "character": ctx["character_name"],
            },
        },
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


def _get_roll_context(character_id, campaign_id, minimum_roll):
    from characters.models import Character

    if character_id:
        character = Character.objects.get(id=character_id)
        campaign = character.effective_campaign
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
) -> list[int] | None:

    if not character_id and not campaign_id:
        return []

    ctx = _get_roll_context(character_id, campaign_id, minimum_roll)

    if not ctx["campaign"] or ctx["campaign"].roll_on_site:
        result = roll(roll_string)
        roll_obj = Roll.objects.create(
            campaign=ctx["campaign"],
            character=ctx["character"],
            header=header,
            description=description,
            roll_string=roll_string,
            results_csv=",".join(str(i) for i in result["list"]),
            modifier=result["modifier"],
            minimum_roll=ctx["minimum_roll"],
        )

        if save_to == "initiative" and ctx["character"]:
            ctx["character"].latest_initiative = roll_obj.get_sum()
            ctx["character"].save()

        _send_to_channel(ctx, roll_obj)
        _send_to_discord(
            roll_obj, ctx["character_name"], ctx["character"], ctx["campaign"]
        )
        return roll_obj.get_dice_list()

    if ctx["campaign"] and ctx["campaign"].tale_spire_integration:
        _send_roll_link_to_channel(ctx, roll_string, header)

    return None


class DiceConsumer(WebsocketConsumer):
    pad_message_types = {
        "pad_object_create",
        "pad_object_update",
        "pad_object_delete",
    }
    reveal_models = {
        "show_npc": Character,
        "show_handout": Handout,
        "show_location": Location,
        "show_foe": Foe,
    }

    def connect(self):
        self.room_name = self.scope["url_route"]["kwargs"]["room_name"]
        if not is_valid_room_name(self.room_name):
            self.close()
            return
        async_to_sync(self.channel_layer.group_add)(self.room_name, self.channel_name)
        self.accept()

    def disconnect(self, code):
        async_to_sync(self.channel_layer.group_discard)(
            self.room_name, self.channel_name
        )

    # websocket receive
    def receive(self, text_data=None, bytes_data=None):
        data = json.loads(text_data)
        message_type = data.get("type")
        if message_type == "dice_roll" or (
            message_type is None and data.get("roll") is not None
        ):
            if not self.roll_target_in_room(data):
                return
            roll_and_send(
                data.get("character", None),
                data["roll"],
                data["header"],
                data.get("description"),
                data.get("campaign", None),
                data.get("save_to", None),
            )
            return

        if message_type in self.pad_message_types:
            async_to_sync(self.channel_layer.group_send)(
                self.room_name,
                {
                    "type": message_type,
                    "message": data.get("payload", {}),
                },
            )

        if message_type in self.reveal_models:
            self.show_plot_item(message_type, data)

    def roll_target_in_room(self, data):
        """Only allow rolls for the character or campaign of this room."""
        try:
            if data.get("character"):
                target = Character.objects.filter(id=data["character"]).first()
            else:
                target = Campaign.objects.filter(id=data.get("campaign")).first()
        except (TypeError, ValueError):
            return False
        return target is not None and target.ws_room_name == self.room_name

    def show_plot_item(self, message_type, data):
        campaign = Campaign.objects.filter(id=data.get("campaign")).first()
        if (
            campaign is None
            or campaign.ws_room_name != self.room_name
            or not campaign.may_edit(self.scope["user"])
        ):
            return

        model = self.reveal_models[message_type]
        item = model.objects.filter(
            id=data.get("item"), plotelement__plot__campaign=campaign
        ).first()
        if item is None or not item.image:
            return

        async_to_sync(self.channel_layer.group_send)(
            self.room_name,
            {
                "type": "plot_item_reveal",
                "message": {"image_url": item.image.url, "name": item.name},
            },
        )

    # group receive
    def dice_roll(self, event):
        self.send(text_data=json.dumps(event))

    def tale_spire_roll_link(self, event):
        self.send(text_data=json.dumps(event))

    def plot_item_reveal(self, event):
        self.send(text_data=json.dumps({"type": "plot_item_reveal", **event}))

    def pad_object_event(self, event):
        self.send(
            text_data=json.dumps({"type": event["type"], "payload": event["message"]})
        )

    pad_object_create = pad_object_update = pad_object_delete = pad_object_event

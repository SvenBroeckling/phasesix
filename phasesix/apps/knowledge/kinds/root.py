from django.urls import path

from apps.knowledge.docs import (
    Doc,
    Entry,
    frontmatter,
    index,
    link,
    participated_campaigns,
)
from apps.plots.models import Plot

OKF_VERSION = "0.2"


class RootIndex(Doc):
    """``/index.md``: the three entry points, matching the three prompts."""

    def read(self):
        sections = {
            "Plots": [
                Entry(
                    link("plots"),
                    "Plots",
                    "Plots you run or play in, with their scenes, handouts, "
                    "locations and NPCs.",
                ),
            ],
            "Worlds": [
                Entry(
                    link("worlds"),
                    "Worlds",
                    "The game worlds with their wiki and foes.",
                ),
                Entry(
                    link("extensions"),
                    "Extensions",
                    "The core, genre extensions, epochs and worlds, each with "
                    "its canon foes.",
                ),
            ],
            "Game data": [
                Entry(
                    link("characters"),
                    "Characters",
                    "Your characters, the characters of your campaigns and "
                    "the NPCs of your plots.",
                ),
                Entry(
                    link("campaigns"),
                    "Campaigns",
                    "The campaigns you run or play in.",
                ),
                Entry(
                    link("content-warnings"),
                    "Content warnings",
                    "The catalogue of content warnings for campaigns and master plots.",
                ),
            ],
        }
        intro = (
            f"PhaseSix content {self.user.username} may access. Every link is "
            "a path for the read tool."
        )
        body = index("PhaseSix", sections, intro=intro)
        return frontmatter(okf_version=OKF_VERSION) + "\n" + body


class PlotsIndex(Doc):
    """``/plots/index.md``: campaign plots by role, master plots for staff."""

    def read(self):
        campaigns = participated_campaigns(self.user)
        plots = (
            Plot.objects.filter(campaign__in=campaigns)
            .select_related("campaign")
            .order_by("name")
        )
        game_master, player = [], []
        for plot in plots:
            campaign_name = plot.campaign.name
            entry = Entry(
                link("plot", plot=plot.pk),
                plot.name,
                campaign_name if campaign_name != plot.name else None,
            )
            if plot.campaign.created_by_id == self.user.pk:
                game_master.append(entry)
            else:
                player.append(entry)
        sections = {"Game master": game_master, "Player": player}
        if self.user.is_staff:
            sections["Master plots"] = [
                Entry(link("plot", plot=plot.pk), plot.name, "Master plot")
                for plot in Plot.objects.templates().order_by("name")
            ]
        return index("Plots", sections)


patterns = [
    path("index.md", RootIndex, name="root"),
    path("plots/index.md", PlotsIndex, name="plots"),
]

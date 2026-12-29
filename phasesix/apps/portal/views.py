import random
import smtplib
from dataclasses import replace
from math import ceil
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.contrib.auth.views import PasswordResetView as BasePasswordResetView
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db import models, transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from django.db.models.functions import Length
from django.http import Http404, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.urls import Resolver404, resolve, reverse, reverse_lazy
from django.utils import timezone
from django.utils.cache import (
    get_conditional_response,
    patch_cache_control,
    patch_vary_headers,
)
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import DetailView, TemplateView
from django.views.generic.edit import FormView
from django_registration.backends.activation.views import (
    ActivationView as BaseActivationView,
)
from django_registration.backends.activation.views import (
    RegistrationView as BaseRegistrationView,
)

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.plots.visibility import players_see_campaign_plot
from apps.portal.email import activation_url, email_brand_context, send_templated_email
from apps.portal.forms import ProfileSettingsForm
from apps.portal.models import Profile
from apps.portal.profile import profile_lists
from apps.portal.templatetags.portal_extras import (
    focal_source_url,
    parse_focal_source,
    public_username,
)
from apps.portal.wrapup import (
    WRAPUP_FIRST_YEAR,
    banner_wrapup_year,
    local_today,
    platform_wrapup,
    user_wrapup,
    user_wrapup_years,
    wrapup_art,
    wrapup_cta_art,
)
from apps.portal.wrapup.og_image import (
    OG_HEIGHT,
    OG_WIDTH,
    og_brand,
    og_content,
    og_digest,
    og_image,
    og_stats,
)
from apps.table_phasesix import bridge
from apps.worlds.models import WikiPage, World, WorldLeadImage


class RegistrationView(BaseRegistrationView):
    """Preserve a safe on-site destination in an activation email.

    An address the mail server refuses (no MX record, unknown mailbox) is a
    form error: the new user is rolled back, so a corrected retry may take the
    same username.
    """

    def form_valid(self, form):
        try:
            with transaction.atomic():
                return super().form_valid(form)
        except smtplib.SMTPRecipientsRefused:
            form.add_error(
                "email", _("We cannot deliver email to this address. Please check it.")
            )
            return self.form_invalid(form)

    def get_next_url(self):
        next_url = self.request.POST.get("next") or self.request.GET.get("next", "")
        if url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            return next_url
        return ""

    def get_email_context(self, activation_key):
        context = super().get_email_context(activation_key)
        context["next"] = self.get_next_url()
        context.update(email_brand_context(self.request))
        context["activation_url"] = activation_url(
            self.request, activation_key, context["next"]
        )
        return context

    def send_activation_email(self, user):
        activation_key = self.get_activation_key(user)
        context = self.get_email_context(activation_key)
        context["user"] = user
        subject = render_to_string(
            self.email_subject_template, context=context, request=self.request
        )
        send_templated_email(
            "".join(subject.splitlines()),
            self.email_body_template,
            "django_registration/activation_email_body.html",
            context,
            [user.email],
        )

    def register(self, form):
        user = super().register(form)
        self.request.session["registration_pending_user_id"] = user.pk
        self.request.session["registration_email_sent_at"] = timezone.now().timestamp()
        return user


def joins_campaign(next_url):
    """Whether ``next_url`` is a campaign's invite link (``campaigns:detail``
    with its hash)."""
    try:
        match = resolve(urlsplit(next_url).path)
    except Resolver404:
        return False
    return match.view_name == "campaigns:detail" and "hash" in match.kwargs


class ActivationView(BaseActivationView):
    """Activate, sign in, and continue to a safe requested destination."""

    def get_next_url(self):
        next_url = self.request.POST.get("next") or self.request.GET.get("next", "")
        if url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            return next_url
        return ""

    def get_activation_data(self, request):
        data = super().get_activation_data(request)
        data["next"] = self.get_next_url()
        return data

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["next"] = self.get_next_url()
        # The invite link of a campaign brought the new player here.
        context["joins_campaign"] = joins_campaign(context["next"])
        lead_images = WorldLeadImage.objects.all()
        if self.request.world is not None:
            lead_images = lead_images.filter(world=self.request.world)
        context["lead_image"] = lead_images.order_by("?").first()
        return context

    def activate(self, form):
        user = super().activate(form)
        login(self.request, user)
        return user

    def get_success_url(self, user=None):
        return self.get_next_url() or super().get_success_url(user)


class ActivationCompleteView(TemplateView):
    template_name = "django_registration/activation_complete.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lead_images = WorldLeadImage.objects.all()
        if self.request.world is not None:
            lead_images = lead_images.filter(world=self.request.world)
        context["lead_image"] = lead_images.order_by("?").first()
        return context


class PasswordResetView(BasePasswordResetView):
    email_template_name = "registration/password_reset_email.html"
    html_email_template_name = "registration/password_reset_email_html.html"
    subject_template_name = "registration/password_reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")

    def form_valid(self, form):
        form.save(
            domain_override=self.request.get_host(),
            use_https=self.request.is_secure(),
            from_email=self.from_email,
            email_template_name=self.email_template_name,
            html_email_template_name=self.html_email_template_name,
            subject_template_name=self.subject_template_name,
            token_generator=self.token_generator,
            extra_email_context=email_brand_context(self.request),
        )
        return FormView.form_valid(self, form)


class RegistrationCompleteView(TemplateView):
    template_name = "django_registration/registration_complete.html"
    resend_cooldown_seconds = 30

    def get_pending_user(self):
        user_id = self.request.session.get("registration_pending_user_id")
        if not user_id:
            return None
        try:
            return User.objects.get(pk=user_id, is_active=False)
        except User.DoesNotExist:
            return None

    def get_resend_remaining_seconds(self):
        sent_at = self.request.session.get("registration_email_sent_at")
        if sent_at is None:
            return 0
        elapsed = timezone.now().timestamp() - float(sent_at)
        return max(0, ceil(self.resend_cooldown_seconds - elapsed))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lead_images = WorldLeadImage.objects.all()
        if self.request.world is not None:
            lead_images = lead_images.filter(world=self.request.world)
        context["lead_image"] = lead_images.order_by("?").first()
        context["can_resend_activation_email"] = self.get_pending_user() is not None
        context["resend_remaining_seconds"] = self.get_resend_remaining_seconds()
        context["resend_countdown_template"] = _(
            "You can request another email in %(seconds)s seconds."
        )
        return context

    def post(self, request, *args, **kwargs):
        user = self.get_pending_user()
        if user is None:
            return HttpResponseRedirect(request.path)

        remaining_seconds = self.get_resend_remaining_seconds()
        if remaining_seconds:
            return self.resend_response(remaining_seconds, status=429)

        registration_view = RegistrationView()
        registration_view.setup(request)
        try:
            registration_view.send_activation_email(user)
        except smtplib.SMTPRecipientsRefused:
            error = _("We could not deliver the activation email to %(email)s.") % {
                "email": user.email
            }
        else:
            error = None
        # A refused address waits out the cooldown too.
        request.session["registration_email_sent_at"] = timezone.now().timestamp()
        return self.resend_response(self.resend_cooldown_seconds, error=error)

    def resend_response(self, remaining_seconds, status=200, error=None):
        if self.request.headers.get("X-Requested-With") == "XMLHttpRequest":
            data = {"remaining_seconds": remaining_seconds}
            if error:
                data["error"] = error
            return JsonResponse(data, status=400 if error else status)
        if error:
            messages.error(self.request, error)
        elif status == 200:
            messages.success(self.request, _("A new activation email has been sent."))
        else:
            messages.info(
                self.request,
                _("Please wait before requesting another activation email."),
            )
        return HttpResponseRedirect(self.request.path)


class UpdateImageFocalPointView(View):
    """Staff set the focal point of a picture; the response has the new URLs
    of the picture's server-cropped renderings the page asked for."""

    # More different renderings of one picture than any page shows.
    MAX_SOURCES = 20

    def post(self, request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied()

        content_type = get_object_or_404(
            ContentType,
            app_label=request.POST.get("app_label"),
            model=request.POST.get("model"),
        )
        model = content_type.model_class()
        if model is None:
            return JsonResponse({"error": "Unsupported model."}, status=400)
        obj = get_object_or_404(model, pk=request.POST.get("pk"))
        field_name = request.POST.get("field_name", "image")

        try:
            image_field = model._meta.get_field(field_name)
            model._meta.get_field(f"{field_name}_focal_x")
            model._meta.get_field(f"{field_name}_focal_y")
            x = int(request.POST.get("x"))
            y = int(request.POST.get("y"))
        except (models.FieldDoesNotExist, TypeError, ValueError):
            return JsonResponse({"error": "Unsupported image field."}, status=400)

        if not isinstance(image_field, models.ImageField) or not getattr(
            obj, field_name, None
        ):
            return JsonResponse({"error": "Unsupported image field."}, status=400)
        if not 0 <= x <= 100 or not 0 <= y <= 100:
            return JsonResponse({"error": "Invalid focal point."}, status=400)
        # The pictures of this image the page shows, to render them anew
        # (focal_image_attrs).
        sources = set(request.POST.getlist("source"))
        parsed = {source: parse_focal_source(source) for source in sources}
        if len(sources) > self.MAX_SOURCES or None in parsed.values():
            return JsonResponse({"error": "Invalid image source."}, status=400)

        setattr(obj, f"{field_name}_focal_x", x)
        setattr(obj, f"{field_name}_focal_y", y)
        # Render the sources before saving: one that can't be rendered saves nothing.
        try:
            urls = {
                source: focal_source_url(obj, field_name, *parsed[source])
                for source in sorted(sources)
            }
        except Exception:
            return JsonResponse({"error": "Invalid image source."}, status=400)
        obj.save(update_fields=[f"{field_name}_focal_x", f"{field_name}_focal_y"])
        return JsonResponse({"x": x, "y": y, "sources": urls})


class IndexView(TemplateView):
    """The landing page of the brand.

    Visitors get a hero, a short introduction to role-playing games and a tour
    of the features, each card opening something real. Logged-in users get
    their characters and their campaigns (as game master and as player) first.
    Everything is scoped to the brand of the request.
    """

    template_name = "index.html"
    # Hero art for a brand without lead images.
    HERO_FALLBACK_IMAGES = (
        "img/index-gerion.png",
        "img/index-marcus.png",
        "img/index-thyria.png",
    )
    OWN_CHARACTERS = 3
    OWN_CAMPAIGNS = 6

    @staticmethod
    def newest_table_id():
        """The pk of a campaign's most recently modified table, for ``annotate``. None while
        its game is archived: its tables don't open then."""
        # ``Table.modified_at`` is stable for reading since Taflor G15 (the last save).
        tables = (
            bridge.table_model()
            .objects.filter(
                game__phasesix_scope__campaign=OuterRef("pk"),
                game__archived_at__isnull=True,
            )
            .order_by("-modified_at", "-pk")
        )
        return Subquery(tables.values("pk")[:1])

    def get_context_hero(self):
        lead_images = WorldLeadImage.objects.all()
        if self.request.world is not None:
            lead_images = lead_images.filter(world=self.request.world)
        lead_image = lead_images.order_by("?").first()
        return {
            "lead_image": lead_image,
            "hero_fallback_image": None
            if lead_image
            else random.choice(self.HERO_FALLBACK_IMAGES),
        }

    def get_context_showcase(self):
        """A public character and campaign of the brand for the feature tour.

        The campaign is a random one whose plot shows visitors something, as
        its page decides it. Without one, campaigns with a table come first,
        so visitors can at least watch it.
        """
        world = self.request.world
        character = (
            Character.objects.for_world(world)
            .without_plot_npcs()
            .filter(may_appear_on_start_page=True, image__isnull=False)
            .exclude(image="")
            .order_by("?")
            .first()
        )
        campaigns = (
            Campaign.objects.for_world(world)
            .filter(
                may_appear_on_start_page=True,
                visibility=Campaign.Visibility.PUBLIC,
            )
            .annotate(newest_table_id=self.newest_table_id())
        )
        campaign = (
            campaigns.filter(players_see_campaign_plot(OuterRef("pk")))
            .order_by("?")
            .first()
        ) or (
            campaigns.annotate(
                has_table=Exists(
                    bridge.table_model().objects.filter(
                        game__phasesix_scope__campaign=OuterRef("pk"),
                        game__archived_at__isnull=True,
                    )
                )
            )
            .order_by("-has_table", "?")
            .first()
        )
        return {"showcase_character": character, "showcase_campaign": campaign}

    def get_context_own(self):
        """The user's characters and the campaigns they run or play in, without
        the ones they archived."""
        user = self.request.user
        world = self.request.world
        characters = list(
            Character.objects.for_world(world)
            .pc()
            .not_archived()
            .filter(created_by=user)
            .select_related("campaign", "lineage", "wiki_page__world")
            .order_by("-is_favorite", "-modified_at")[: self.OWN_CHARACTERS + 1]
        )
        played = Character.objects.filter(
            created_by=user, campaign__isnull=False
        ).values("campaign")
        campaigns = (
            Campaign.objects.for_world(world)
            .filter(Q(created_by=user) | Q(pk__in=played))
            .not_archived_by(user)
            .select_related("world_extension")
            .annotate(newest_table_id=self.newest_table_id())
            .order_by("-is_favorite", "-created_at")[: self.OWN_CAMPAIGNS]
        )
        return {
            "own_characters": characters[: self.OWN_CHARACTERS],
            "more_own_characters": len(characters) > self.OWN_CHARACTERS,
            "own_campaigns": list(campaigns),
        }

    def get_context_worlds(self):
        """The worlds to discover on PhaseSix, and the world the tour shows."""
        if self.request.world is not None:
            return {"tour_world": self.request.world}
        worlds = list(World.objects.showcase())
        return {
            "worlds": worlds,
            "tour_world": next((world for world in worlds if world.image), None),
        }

    def get_context_wiki_pages(self):
        context = {}
        if self.request.world is not None:
            context["wiki_pages"] = list(
                WikiPage.objects.annotate(text_len=Length("text_de"))
                .filter(world=self.request.world, is_active=True, text_len__gte=30)
                .select_related("parent", "world")
                .order_by("?")[:3]
            )
        return context

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.user.is_authenticated:
            context.update(self.get_context_own())
        else:
            context.update(self.get_context_hero())
        context.update(self.get_context_showcase())
        context.update(self.get_context_worlds())
        context.update(self.get_context_wiki_pages())

        wrapup_year = banner_wrapup_year(self.request.user)
        context["wrapup_year"] = wrapup_year
        if wrapup_year is not None:
            context["wrapup_art_url"] = static(wrapup_art(wrapup_year))

        if self.request.world:
            world = self.request.world
            context["world"] = world
            context["may_edit"] = world.may_edit(self.request.user)
        else:
            context["world"] = None
            context["may_edit"] = False

        return context


class ProfileView(DetailView):
    template_name = "portal/profile.html"
    model = Profile

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        viewer = self.request.user
        if viewer == self.object.user:
            context.setdefault("form", ProfileSettingsForm(instance=self.object))
        owner = self.object.user
        # The header picture's caption; Profile's str() is the full username.
        context["in_page_image_label"] = public_username(owner)
        context.update(profile_lists(owner, viewer, self.request.world))
        # The user's own and shared worlds the viewer may see (the owner: all).
        context["worlds"] = (
            World.objects.of_user(owner)
            .filter(pk__in=World.objects.visible_to(viewer).values("pk"))
            .exclude(slug=None)
            .select_related("created_by")
            .for_cards(viewer)
            .order_by("name_de", "pk")
        )
        context["wrapups"] = [
            (year, static(wrapup_cta_art(year))) for year in user_wrapup_years(owner)
        ]
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if not self.object.user == request.user:
            raise PermissionDenied("You are not the owner of this profile.")
        form = ProfileSettingsForm(request.POST, request.FILES, instance=self.object)

        if form.is_valid():
            form.save()
            messages.success(request, "Profile settings saved.")
            return redirect(self.object.get_absolute_url())
        else:
            context = self.get_context_data(form=form)
            return self.render_to_response(context)


def wrapup_owner(pk, year):
    """The user whose WrapUp of ``year`` the page and its image show; 404
    for an unknown user or a year without a WrapUp.

    The current year opens by direct link before its release day
    (``WRAPUP_RELEASE``), so it can be previewed while the start page and the
    profile still leave it out.
    """
    if not WRAPUP_FIRST_YEAR <= year <= local_today().year:
        raise Http404("No WrapUp for this year.")
    return get_object_or_404(User.objects.select_related("profile"), pk=pk)


class YearlyWrapUpView(TemplateView):
    """A user's year in review. Public; visitors see only the details they
    could see elsewhere (``roll_detail_ids``, ``sheet_character_ids``,
    ``visible_played``). Plot NPCs show their name and portrait to everyone,
    but link their sheet only for those who may open it.

    The statistics are cached, so every privacy decision runs on campaigns
    and characters loaded fresh for the request, and the cast and the played
    campaigns drop what was deleted since (``fresh_wrapup``).
    """

    template_name = "portal/yearly_wrapup.html"

    def get(self, request, *args, **kwargs):
        # ``<int:...>`` also matches "02026": one URL per WrapUp, for sharing.
        canonical = reverse(
            "portal:wrapup", kwargs={"pk": kwargs["pk"], "year": kwargs["year"]}
        )
        if request.path != canonical:
            query = request.META.get("QUERY_STRING")
            return redirect(
                f"{canonical}?{query}" if query else canonical, permanent=True
            )
        return super().get(request, *args, **kwargs)

    @staticmethod
    def user_rolls(wrapup):
        """Rolls of the user's year a chapter may show with their details."""
        rolls = [record.roll for record in wrapup.records.records]
        if wrapup.records.worst is not None:
            rolls.append(wrapup.records.worst.roll)
        if wrapup.table_year is not None:
            rolls += [
                wrapup.table_year.first_roll,
                wrapup.table_year.last_roll,
                wrapup.table_year.latest_roll,
            ]
        if wrapup.dice is not None:
            rolls.append(wrapup.dice.cursed_roll)
        return [roll for roll in rolls if roll is not None]

    @staticmethod
    def fresh_campaigns(campaign_ids):
        """Campaigns by id as they are now: visibility, game master and what
        the campaign cards show."""
        return (
            Campaign.objects.select_related(
                "created_by", "epoch_extension", "world_extension"
            )
            .prefetch_related("character_set")
            .in_bulk(campaign_ids)
        )

    @staticmethod
    def fresh_characters(character_ids):
        """Characters by id with what ``may_view_sheet`` and the cast cards look at."""
        return Character.objects.select_related(
            "created_by",
            "lineage",
            "campaign__created_by",
            "plot__campaign__created_by",
            "wiki_page__world",
        ).in_bulk(character_ids)

    @staticmethod
    def fresh_wrapup(wrapup, characters, campaigns):
        """``wrapup`` without the cast members and played campaigns deleted
        since it was cached; both show their characters and campaigns as
        they are now."""
        cast = [
            replace(member, character=characters[member.character.pk])
            for member in wrapup.cast.top
            if member.character.pk in characters
        ]
        played = [
            replace(entry, campaign=campaigns[entry.campaign.pk])
            for entry in wrapup.tables.played
            if entry.campaign.pk in campaigns
        ]
        return replace(
            wrapup,
            cast=replace(wrapup.cast, top=cast),
            tables=replace(wrapup.tables, played=played),
        )

    def roll_detail_ids(self, own_rolls, community_rolls, campaigns, is_own):
        """Rolls whose header and dice the viewer may see; the owner sees
        every roll of their own year."""
        viewer = self.request.user
        decisions = {}

        def may_view_rolls(roll):
            if roll.campaign_id is None:
                return True
            if roll.campaign_id not in decisions:
                campaign = campaigns.get(roll.campaign_id)
                decisions[roll.campaign_id] = (
                    campaign is not None and campaign.may_view_rolls(viewer)
                )
            return decisions[roll.campaign_id]

        ids = {roll.pk for roll in own_rolls if is_own or may_view_rolls(roll)}
        ids |= {roll.pk for roll in community_rolls if may_view_rolls(roll)}
        return ids

    def visible_played(self, played, campaigns, is_own):
        """The played campaigns the viewer may see; ``played`` has only
        campaigns that still exist (``fresh_wrapup``)."""
        if is_own:
            return played
        viewer = self.request.user
        return [
            entry for entry in played if campaigns[entry.campaign.pk].may_view(viewer)
        ]

    def sheet_character_ids(self, characters):
        """Characters whose sheet the viewer may open; always their own."""
        viewer = self.request.user
        return {
            character.pk
            for character in characters.values()
            if (viewer.is_authenticated and character.created_by_id == viewer.pk)
            or character.may_view_sheet(viewer)
        }

    @staticmethod
    def titles_display(wrapup, name, is_own):
        """``(title, reason)`` pairs, the reasons worded for the viewer."""
        if wrapup.titles is None:
            return []
        return [(title, title.reason(is_own, name)) for title in wrapup.titles.titles]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        year = self.kwargs["year"]
        wrapup_user = wrapup_owner(self.kwargs["pk"], year)
        is_own = self.request.user == wrapup_user
        wrapup_name = public_username(wrapup_user)
        wrapup = user_wrapup(wrapup_user, year)
        community = platform_wrapup(year)

        own_rolls = self.user_rolls(wrapup)
        community_rolls = [record.roll for record in community.records]
        rolls = own_rolls + community_rolls
        played = wrapup.tables.played
        campaigns = self.fresh_campaigns(
            {entry.campaign.pk for entry in played}
            | {roll.campaign_id for roll in rolls if roll.campaign_id}
        )
        roll_character_ids = {roll.character_id for roll in rolls if roll.character_id}
        characters = self.fresh_characters(
            roll_character_ids | {member.character.pk for member in wrapup.cast.top}
        )
        wrapup = self.fresh_wrapup(wrapup, characters, campaigns)
        played = wrapup.tables.played
        sheet_character_ids = self.sheet_character_ids(characters)
        visible_played = self.visible_played(played, campaigns, is_own)
        dice_share = None
        if is_own and wrapup.hero.dice and community.dice:
            dice_share = wrapup.hero.dice / community.dice * 100

        context.update(
            {
                "wrapup_user": wrapup_user,
                "wrapup_name": wrapup_name,
                "year": year,
                "is_own": is_own,
                "wrapup": wrapup,
                "community": community,
                "art_url": static(wrapup_art(year)),
                # A year without headline numbers keeps the year's art.
                "og_image_url": reverse(
                    "portal:wrapup_image", kwargs={"pk": wrapup_user.pk, "year": year}
                )
                if og_stats(wrapup.hero)
                else None,
                "og_image_size": (OG_WIDTH, OG_HEIGHT),
                "other_years": [y for y in user_wrapup_years(wrapup_user) if y != year],
                "roll_detail_ids": self.roll_detail_ids(
                    own_rolls, community_rolls, campaigns, is_own
                ),
                "sheet_character_ids": sheet_character_ids,
                # Rolling characters deleted since the statistics were cached:
                # there is nothing left to show of them.
                "deleted_character_ids": roll_character_ids - characters.keys(),
                "visible_played": visible_played,
                "hidden_played_count": len(played) - len(visible_played),
                "dice_share": dice_share,
                "titles_display": self.titles_display(wrapup, wrapup_name, is_own),
            }
        )
        return context


class YearlyWrapUpImageView(View):
    """The Open Graph image of a WrapUp (``og_image``) in the request's
    language and brand. It 404s exactly where the page does and shows only
    what the page shows every visitor."""

    def get(self, request, pk, year):
        wrapup_user = wrapup_owner(pk, year)
        content = og_content(
            user_wrapup(wrapup_user, year), public_username(wrapup_user), year
        )
        brand = og_brand(request)
        etag = f'"{og_digest(content, brand)}"'
        response = get_conditional_response(request, etag=etag)
        if response is None:
            response = HttpResponse(
                og_image(wrapup_user, content, brand), content_type="image/jpeg"
            )
        response["ETag"] = etag
        # The current year's numbers change daily; a past year's only with
        # the name or the brand.
        current = year >= local_today().year
        patch_cache_control(response, public=True, max_age=3600 if current else 86400)
        patch_vary_headers(response, ("Accept-Language", "Cookie"))
        return response

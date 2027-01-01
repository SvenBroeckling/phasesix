import json
import os
import shutil
import smtplib
import tempfile
import time
import unicodedata
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import reversion
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.middleware import SessionMiddleware
from django.core import mail, signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django_registration.backends.activation import REGISTRATION_SALT
from sorl.thumbnail import get_thumbnail
from sorl.thumbnail.models import KVStore

from apps.forum.models import Board, Post, Thread
from apps.portal.email import (
    activation_url,
    email_brand_context,
    send_templated_email,
)
from apps.portal.models import Profile
from apps.portal.templatetags.portal_extras import (
    absolute_url,
    backdrop_image_source,
    focal_crop,
    focal_image_attrs,
    image_size_attrs,
    image_url,
)
from apps.portal.views import (
    ActivationCompleteView,
    ActivationView,
    PasswordResetView,
    RegistrationCompleteView,
    joins_campaign,
)
from apps.rulebook.models import Book, WorldBook
from apps.rules.models import (
    Extension,
    Foe,
    FoeProtection,
    Template,
    TemplateCategory,
)
from apps.worlds.models import WikiPage, WikiPageImage, World


class RegistrationCompleteViewTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def request_with_session(self):
        request = self.factory.post("/accounts/register/complete/")
        SessionMiddleware(lambda request: None).process_request(request)
        return request

    def test_registration_complete_uses_an_image_from_the_active_world(self):
        request = self.factory.get("/accounts/register/complete/")
        SessionMiddleware(lambda request: None).process_request(request)
        request.world = SimpleNamespace()
        lead_image = SimpleNamespace()
        view = RegistrationCompleteView()
        view.setup(request)

        with (
            patch("apps.portal.views.User.objects") as user_objects,
            patch("apps.portal.views.WorldLeadImage.objects") as objects,
        ):
            images = objects.all.return_value
            images.filter.return_value.order_by.return_value.first.return_value = (
                lead_image
            )
            user_objects.get.side_effect = User.DoesNotExist

            context = view.get_context_data()

        images.filter.assert_called_once_with(world=request.world)
        self.assertEqual(context["lead_image"], lead_image)

    def test_resend_activation_email_starts_a_new_cooldown(self):
        request = self.request_with_session()
        request.session["registration_email_sent_at"] = 0
        request.META["HTTP_X_REQUESTED_WITH"] = "XMLHttpRequest"
        view = RegistrationCompleteView()
        view.setup(request)

        with (
            patch.object(view, "get_pending_user", return_value=Mock()),
            patch(
                "apps.portal.views.RegistrationView.send_activation_email"
            ) as send_email,
        ):
            response = view.post(request)

        self.assertEqual(response.status_code, 200)
        send_email.assert_called_once()
        self.assertLessEqual(
            timezone.now().timestamp() - request.session["registration_email_sent_at"],
            1,
        )

    def test_resend_activation_email_respects_the_cooldown(self):
        request = self.request_with_session()
        request.session["registration_email_sent_at"] = timezone.now().timestamp()
        request.META["HTTP_X_REQUESTED_WITH"] = "XMLHttpRequest"
        view = RegistrationCompleteView()
        view.setup(request)

        with (
            patch.object(view, "get_pending_user", return_value=Mock()),
            patch(
                "apps.portal.views.RegistrationView.send_activation_email"
            ) as send_email,
        ):
            response = view.post(request)

        self.assertEqual(response.status_code, 429)
        send_email.assert_not_called()

    def test_resend_to_a_refused_address_answers_with_a_message(self):
        refused = smtplib.SMTPRecipientsRefused({"x@invalid.example": (550, b"no MX")})
        for xhr in (True, False):
            with self.subTest(xhr=xhr):
                request = self.request_with_session()
                request.session["registration_email_sent_at"] = 0
                request._messages = FallbackStorage(request)
                if xhr:
                    request.META["HTTP_X_REQUESTED_WITH"] = "XMLHttpRequest"
                view = RegistrationCompleteView()
                view.setup(request)

                with (
                    patch.object(
                        view,
                        "get_pending_user",
                        return_value=Mock(email="x@invalid.example"),
                    ),
                    patch(
                        "apps.portal.views.RegistrationView.send_activation_email",
                        side_effect=refused,
                    ),
                ):
                    response = view.post(request)

                if xhr:
                    self.assertEqual(response.status_code, 400)
                    error = json.loads(response.content)["error"]
                else:
                    self.assertEqual(response.status_code, 302)
                    [error] = [str(m) for m in get_messages(request)]
                self.assertIn("x@invalid.example", error)
                # The refused address waits out the cooldown like a sent mail.
                self.assertNotEqual(request.session["registration_email_sent_at"], 0)


class ActivationViewTests(SimpleTestCase):
    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_activation_page_uses_an_image_from_the_active_world(self):
        request = RequestFactory().get("/accounts/activate/?activation_key=token")
        request.world = SimpleNamespace()
        lead_image = SimpleNamespace()
        view = ActivationView()
        view.setup(request)

        with patch("apps.portal.views.WorldLeadImage.objects") as objects:
            images = objects.all.return_value
            images.filter.return_value.order_by.return_value.first.return_value = (
                lead_image
            )

            context = view.get_context_data()

        images.filter.assert_called_once_with(world=request.world)
        self.assertEqual(context["lead_image"], lead_image)

    def test_the_activation_page_knows_a_campaign_invite(self):
        # Its text then speaks of joining the campaign.
        for next_url, expected in (
            ("/campaigns/hausgeist-7/invite/abc123", True),
            ("/campaigns/hausgeist-7", False),
            ("/new/data/23/24/51/abc123/pc/", False),
            ("", False),
            ("/no/such/page/", False),
        ):
            with self.subTest(next_url=next_url):
                self.assertEqual(joins_campaign(next_url), expected)


class ActivationCompleteViewTests(SimpleTestCase):
    def test_activation_complete_uses_an_image_from_the_active_world(self):
        request = RequestFactory().get("/accounts/activate/complete/")
        request.world = SimpleNamespace()
        lead_image = SimpleNamespace()
        view = ActivationCompleteView()
        view.setup(request)

        with patch("apps.portal.views.WorldLeadImage.objects") as objects:
            images = objects.all.return_value
            images.filter.return_value.order_by.return_value.first.return_value = (
                lead_image
            )

            context = view.get_context_data()

        images.filter.assert_called_once_with(world=request.world)
        self.assertEqual(context["lead_image"], lead_image)


class EmailBrandingTests(SimpleTestCase):
    @override_settings(ALLOWED_HOSTS=["tirakans-reiche.de"])
    def test_password_reset_and_emails_use_the_request_world_and_domain(self):
        request = RequestFactory().post(
            "/accounts/password_reset/", secure=True, HTTP_HOST="tirakans-reiche.de"
        )
        request.world = SimpleNamespace(
            brand_name="Tirakan", extension=SimpleNamespace(identifier="tirakan")
        )
        view = PasswordResetView()
        view.setup(request)
        form = Mock()

        response = view.form_valid(form)

        self.assertEqual(response.status_code, 302)
        form.save.assert_called_once()
        self.assertEqual(
            form.save.call_args.kwargs["domain_override"], "tirakans-reiche.de"
        )
        self.assertEqual(
            form.save.call_args.kwargs["html_email_template_name"],
            "registration/password_reset_email_html.html",
        )
        context = email_brand_context(request)
        self.assertEqual(context["email_brand_name"], "Tirakan")
        self.assertEqual(context["email_theme"]["primary"], "#9f784f")
        self.assertEqual(
            activation_url(request, "activation-token", "/characters/new/"),
            "https://tirakans-reiche.de/accounts/activate/?activation_key=activation-token&next=%2Fcharacters%2Fnew%2F",
        )


class TemplatedEmailTests(SimpleTestCase):
    def test_it_goes_through_the_default_mailer_and_may_fail_silently(self):
        """fail_silently (the forum notification) swallows what Django's
        deprecated argument of the same name swallowed in the SMTP backend."""
        args = ("Subject", "a.txt", "a.html", {}, ["reader@example.com"])
        with patch("apps.portal.email.render_to_string", return_value="body"):
            self.assertEqual(send_templated_email(*args), 1)
            self.assertEqual(mail.outbox[0].to, ["reader@example.com"])
            self.assertEqual(mail.outbox[0].alternatives[0].mimetype, "text/html")

            refused = smtplib.SMTPRecipientsRefused({"reader@example.com": (550, b"")})
            with patch(
                "apps.portal.email.EmailMultiAlternatives.send", side_effect=refused
            ):
                with self.assertLogs("apps.portal.email", "WARNING"):
                    self.assertEqual(send_templated_email(*args, fail_silently=True), 0)
                with self.assertRaises(smtplib.SMTPRecipientsRefused):
                    send_templated_email(*args)


class ImageFocalPointHelperTests(SimpleTestCase):
    def test_crops_use_the_focal_point_of_their_image_field(self):
        profile = Profile(image_focal_x=25, image_focal_y=75)
        self.assertEqual(profile.get_image_crop(), "25% 75%")
        self.assertEqual(profile.get_image_crop("top"), "top")
        profile = Profile(backdrop_image_focal_x=10, backdrop_image_focal_y=90)
        self.assertEqual(profile.get_image_crop(field_name="backdrop_image"), "10% 90%")

        # focal_crop takes the unset crop until a focal point is set.
        self.assertEqual(focal_crop(Profile(), unset="50% 20%"), "50% 20%")
        self.assertEqual(focal_crop(Profile()), "50% 50%")
        focused = Profile(image_focal_x=25, image_focal_y=75)
        self.assertEqual(focal_crop(focused, unset="50% 20%"), "25% 75%")

        # The editor starts where the picture is cropped.
        context = {"user": User(is_staff=True)}
        profile = Profile(pk=1, image="profiles/face.png")
        attrs = focal_image_attrs(context, profile, unset="50% 20%")
        self.assertIn('data-focal-x="50" data-focal-y="20"', attrs)
        attrs = focal_image_attrs(context, profile)
        self.assertIn('data-focal-x="50" data-focal-y="50"', attrs)
        profile.image_focal_x, profile.image_focal_y = 25, 75
        attrs = focal_image_attrs(context, profile, unset="50% 20%")
        self.assertIn('data-focal-x="25" data-focal-y="75"', attrs)

        # A server-cropped rendering names its source; editor=False only marks it.
        attrs = focal_image_attrs(context, profile, editor=False, thumbnail="96x96")
        self.assertIn('data-focal-source="thumbnail 96x96"', attrs)
        self.assertIn('data-focal-pk="1"', attrs)
        self.assertNotIn("data-focal-editor", attrs)

        # The header backdrop's editor belongs to the picture it shows.
        self.assertIsNone(backdrop_image_source(Profile()))
        backdropped = Profile(backdrop_image="profiles/sky.png")
        self.assertEqual(
            backdrop_image_source(backdropped), (backdropped, "backdrop_image")
        )
        world = World()
        self.assertEqual(backdrop_image_source(world), (world, "image"))


class ImageFocalPointTests(TestCase):
    image = SimpleUploadedFile(
        "focus.gif",
        b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
        b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
        b"\x00\x02\x02D\x01\x00;",
        content_type="image/gif",
    )

    def setUp(self):
        self.staff = User.objects.create_user("staff", is_staff=True)
        self.user = User.objects.create_user("user")
        self.profile, _ = Profile.objects.get_or_create(user=self.staff)
        self.profile.image = self.image
        self.profile.save()
        self.url = reverse("portal:update_image_focal_point")
        self.payload = {
            "app_label": "portal",
            "model": "profile",
            "pk": self.profile.pk,
            "field_name": "image",
            "x": 25,
            "y": 75,
        }

    def test_image_size_attrs_reserve_the_space_of_readable_images(self):
        self.assertEqual(image_size_attrs(self.profile.image), ' width="1" height="1"')
        # A missing file or none at all gives no attributes instead of an error.
        for image in (Profile(image="profiles/missing.png").image, Profile().image):
            with self.subTest(image=image.name):
                self.assertEqual(image_size_attrs(image), "")

    def test_staff_can_update_image_focal_point(self):
        self.client.force_login(self.staff)
        sources = ["image_url 120x120", "thumbnail 96x96 50% 20%"]

        response = self.client.post(self.url, {**self.payload, "source": sources})

        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.get_image_crop(), "25% 75%")
        # The page gets the new URL of each rendering it shows.
        self.assertEqual(
            response.json()["sources"],
            {
                "image_url 120x120": image_url(self.profile, "120x120"),
                "thumbnail 96x96 50% 20%": get_thumbnail(
                    self.profile.image, "96x96", crop="25% 75%"
                ).url,
            },
        )

    def test_non_staff_cannot_update_image_focal_point(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 403)

    def test_invalid_focal_point_is_rejected(self):
        self.client.force_login(self.staff)
        for change in (
            {"x": 101},
            {"source": "thumbnail 9000x9000"},
            {"source": "image_url 0x0"},
            {"source": "get_thumbnail 96x96"},
            {"source": [f"image_url {size}x{size}" for size in range(1, 22)]},
        ):
            with self.subTest(change=change):
                response = self.client.post(self.url, {**self.payload, **change})

                self.assertEqual(response.status_code, 400)
                self.profile.refresh_from_db()
                self.assertEqual(self.profile.get_image_crop(), "50% 50%")


class PasswordResetConfirmTests(TestCase):
    def test_invalid_or_used_link_renders_without_a_form(self):
        user = User.objects.create_user("forgetful", "forgetful@example.com")
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))

        for token in ("invalid-token", "set-password"):
            with self.subTest(token=token):
                response = self.client.get(
                    reverse("password_reset_confirm", args=[uidb64, token]),
                    headers={"host": "phasesix.org"},
                )

                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["validlink"])


class RegistrationContinuationTests(TestCase):
    target_url = "/characters/create/invited-character/"

    def test_registration_email_preserves_safe_next_url(self):
        registration_url = reverse("django_registration_register")
        response = self.client.post(
            f"{registration_url}?next={self.target_url}",
            {
                "username": "new-invitee",
                "email": "new-invitee@example.com",
                "password1": "secure-password-123",
                "password2": "secure-password-123",
                "email2": "",
                "next": self.target_url,
            },
            headers={"host": "phasesix.org"},
        )

        self.assertRedirects(
            response,
            reverse("django_registration_complete"),
            fetch_redirect_response=False,
        )
        self.assertIn(
            "&next=%2Fcharacters%2Fcreate%2Finvited-character%2F",
            mail.outbox[0].body,
        )

    def test_a_refused_address_is_a_form_error_and_leaves_no_user(self):
        data = {
            "username": "typo-domain",
            "email": "typo@invalid.example",
            "password1": "secure-password-123",
            "password2": "secure-password-123",
            "email2": "",
        }
        refused = smtplib.SMTPRecipientsRefused(
            {data["email"]: (550, b"invalid DNS MX or A/AAAA resource record")}
        )
        with patch(
            "apps.portal.email.EmailMultiAlternatives.send", side_effect=refused
        ):
            response = self.client.post(
                reverse("django_registration_register"),
                data,
                headers={"host": "phasesix.org"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="typo-domain").exists())

        # The corrected retry may take the same username.
        response = self.client.post(
            reverse("django_registration_register"),
            {**data, "email": "typo@example.com"},
            headers={"host": "phasesix.org"},
        )
        self.assertRedirects(
            response,
            reverse("django_registration_complete"),
            fetch_redirect_response=False,
        )

    def test_activation_signs_in_and_redirects_to_safe_next_url(self):
        user = User.objects.create_user("new-invitee", is_active=False)
        activation_key = signing.dumps(user.username, salt=REGISTRATION_SALT)

        response = self.client.post(
            reverse("django_registration_activate"),
            {"activation_key": activation_key, "next": self.target_url},
            headers={"host": "phasesix.org"},
        )

        self.assertRedirects(response, self.target_url, fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        # Every new user gets a profile.
        self.assertTrue(Profile.objects.filter(user=user).exists())
        self.assertEqual(str(user.pk), self.client.session["_auth_user_id"])


class ClearUnusedImagesTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix="clear-unused-images-")
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media_root)
        override.enable()
        self.addCleanup(override.disable)

        world = World.objects.create(
            name_de="Media", brand_name_de="Media", slug="media"
        )
        WorldBook.objects.create(
            world=world,
            book=Book.objects.create(name_en="Rules"),
            book_title_en="Media",
            book_claim_en="Claim",
            book_title_image="rulebook_title_images/title.png",
            pdf_print_en="rulebook_pdf/print_en.pdf",
        )
        # The page's earlier image is only named in its revision history.
        with reversion.create_revision():
            page = WikiPage.objects.create(
                name_de="Page",
                slug="media-page",
                world=world,
                image="wiki_page_images/history.png",
            )
        page.image = "wiki_page_images/page.png"
        page.save()
        self.page = page
        WikiPageImage.objects.create(
            wiki_page=page, image="wiki_page_images/gallery.png"
        )

        variant = Template.objects.create(
            name_de="Variant",
            category=TemplateCategory.objects.create(name_de="Lineage"),
            image="template_images/variant.png",
        )
        variant.world_images.create(
            world=Extension.objects.create(
                name_de="Media", identifier="media", type="w"
            ),
            image="template_images/world.png",
        )

        # Only linked from a forum post, without a ForumImage row.
        Post.objects.create(
            thread=Thread.objects.create(
                board=Board.objects.create(name="General", language="de"), name="Map"
            ),
            text="![Map](https://phasesix.org/media/forum_images/linked.png)",
        )
        # The thumbnail index names files without keeping them in use.
        KVStore.objects.create(
            key="sorl-thumbnail||image||orphan",
            value='{"name": "wiki_page_images/orphan.png", "size": [1, 1]}',
        )

        for path in (
            "rulebook_pdf/print_en.pdf",
            "rulebook_pdf/orphan.pdf",
            "wiki_page_images/page.png",
            "wiki_page_images/gallery.png",
            "wiki_page_images/history.png",
            "wiki_page_images/orphan.png",
            "template_images/variant.png",
            "template_images/world.png",
            "template_images/orphan.png",
            "forum_images/linked.png",
            "table/7/orphan.png",
            "cache/ab/cd/thumbnail.jpg",
            "legacy_images/old.png",
        ):
            self.write_file(path)

    def write_file(self, path, age_hours=72):
        full_path = Path(self.media_root, path)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(b"data")
        mtime = time.time() - age_hours * 3600
        os.utime(full_path, (mtime, mtime))

    def exists(self, path):
        return Path(self.media_root, path).exists()

    def run_command(self, *args):
        out = StringIO()
        call_command("clear_unused_images", *args, stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_dry_run_reports_orphans_without_deleting(self):
        output = self.run_command()

        self.assertIn("Would delete: rulebook_pdf/orphan.pdf", output)
        self.assertIn("Would delete: wiki_page_images/orphan.png", output)
        self.assertNotIn("print_en.pdf", output)
        self.assertNotIn("page.png", output)
        self.assertNotIn("gallery.png", output)
        for path in ("rulebook_pdf/orphan.pdf", "wiki_page_images/orphan.png"):
            self.assertTrue(self.exists(path))
        # The summary lists the owning fields of shared directories.
        self.assertIn("worlds.WikiPage.image", output)
        self.assertIn("worlds.WikiPageImage.image", output)
        self.assertIn("rulebook.WorldBook.pdf_print_en", output)

    def test_delete_removes_only_unreferenced_files(self):
        output = self.run_command("--delete")

        self.assertFalse(self.exists("rulebook_pdf/orphan.pdf"))
        self.assertFalse(self.exists("wiki_page_images/orphan.png"))
        self.assertTrue(self.exists("rulebook_pdf/print_en.pdf"))
        self.assertTrue(self.exists("wiki_page_images/page.png"))
        self.assertTrue(self.exists("wiki_page_images/gallery.png"))
        self.assertTrue(self.exists("template_images/variant.png"))
        self.assertTrue(self.exists("template_images/world.png"))
        self.assertFalse(self.exists("template_images/orphan.png"))
        # Files named in text or JSON fields stay: a forum post's image link, an
        # image in revision history. The table's per-table directories are
        # scanned too.
        self.assertTrue(self.exists("forum_images/linked.png"))
        self.assertTrue(self.exists("wiki_page_images/history.png"))
        self.assertFalse(self.exists("table/7/orphan.png"))
        # Thumbnail caches and directories no field owns are left alone.

        self.assertTrue(self.exists("cache/ab/cd/thumbnail.jpg"))
        self.assertTrue(self.exists("legacy_images/old.png"))
        self.assertNotIn("thumbnail.jpg", output)
        self.assertNotIn("old.png", output)
        self.assertIn("legacy_images", output)

    def test_delete_keeps_young_files_and_matches_decomposed_names(self):
        self.write_file("wiki_page_images/fresh.png", age_hours=1)
        # Saved as "Mühle" (NFC), stored by the file system decomposed (NFD).
        self.page.image = "wiki_page_images/Mühle.png"
        self.page.save()
        self.write_file(unicodedata.normalize("NFD", "wiki_page_images/Mühle.png"))

        self.run_command("--delete")

        self.assertTrue(self.exists("wiki_page_images/fresh.png"))
        self.assertTrue(
            self.exists(unicodedata.normalize("NFD", "wiki_page_images/Mühle.png"))
        )
        self.run_command("--delete", "--min-age", "0")
        self.assertFalse(self.exists("wiki_page_images/fresh.png"))

    def test_the_brake_stops_a_run_that_would_delete_too_much(self):
        for number in range(60):
            self.write_file(f"wiki_page_images/stray-{number}.png")

        with self.assertRaisesMessage(CommandError, "Nothing was deleted"):
            self.run_command("--delete")
        self.assertTrue(self.exists("wiki_page_images/stray-0.png"))
        self.assertIn("--delete would refuse to run", self.run_command())

        self.run_command("--delete", "--max-share", "1")
        self.assertFalse(self.exists("wiki_page_images/stray-0.png"))
        self.assertTrue(self.exists("wiki_page_images/page.png"))


class AbsoluteUrlFilterTests(SimpleTestCase):
    def test_only_relative_urls_get_the_brand_domain(self):
        absolute = "https://media.example.org/media/cache/a.jpg"
        for url, expected in (
            ("/media/cache/a.jpg", "https://phasesix.org/media/cache/a.jpg"),
            (absolute, absolute),
            ("//media.example.org/a.jpg", "https://media.example.org/a.jpg"),
            ("", ""),
        ):
            with self.subTest(url=url):
                self.assertEqual(absolute_url(url, "phasesix.org"), expected)


class BlankChoiceLabelTests(SimpleTestCase):
    def test_the_empty_choice_of_a_select_follows_the_language(self):
        """Django's own German catalog lacks the empty choice; the portal app sets it."""
        role = Foe._meta.get_field("role").formfield()
        protection_type = FoeProtection._meta.get_field("protection_type").formfield()
        for language, label in (
            ("de", "- Bitte wählen -"),
            ("en", "- Select an option -"),
        ):
            with self.subTest(language=language), translation.override(language):
                self.assertEqual(str(role.choices[0][1]), label)
                self.assertEqual(str(protection_type.empty_label), label)


@override_settings(
    ADMINS=["admin@example.com"], MEDIA_ROOT="/srv/uploads", UPLOAD_MIN_FREE_GB=20
)
class CheckUploadSpaceTests(SimpleTestCase):
    def check(self, free, *args):
        """Run the command with ``free`` bytes left; the mails it sent."""
        mail.outbox.clear()
        usage = SimpleNamespace(total=500 * 10**9, used=0, free=free)
        with patch("shutil.disk_usage", return_value=usage) as disk_usage:
            call_command("check_upload_space", *args, stdout=StringIO())
        disk_usage.assert_called_once_with("/srv/uploads")
        return mail.outbox

    def test_the_admins_get_a_mail_below_the_threshold(self):
        self.assertEqual(self.check(20 * 10**9), [])
        [message] = self.check(20 * 10**9 - 1)
        self.assertEqual(message.to, ["admin@example.com"])
        self.assertNotIn("(test)", message.subject)
        [message] = self.check(12_340_000_000)
        for line in (
            "Free: 12.3 GB",
            "Total: 500.0 GB",
            "Threshold: 20 GB",
            "Path: /srv/uploads",
        ):
            self.assertIn(line, message.body)

    def test_a_test_mail_goes_out_with_enough_space_too(self):
        [message] = self.check(300 * 10**9, "--test-mail")
        self.assertIn("(test)", message.subject)
        self.assertIn("There is enough free space", message.body)

    @override_settings(ADMINS=[])
    def test_without_admins_it_only_logs_a_warning(self):
        with self.assertLogs("apps.portal", "WARNING") as logs:
            self.assertEqual(self.check(10**9), [])
        self.assertIn("ADMINS is empty", logs.output[0])

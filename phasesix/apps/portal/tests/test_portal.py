import shutil
import tempfile
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.contrib.sessions.middleware import SessionMiddleware
from django.core import mail, signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_registration.backends.activation import REGISTRATION_SALT

from apps.portal.email import activation_url, email_brand_context
from apps.portal.models import Profile
from apps.portal.templatetags.portal_extras import (
    absolute_url,
    focal_crop,
    focal_image_attrs,
)
from apps.portal.views import (
    ActivationCompleteView,
    ActivationView,
    PasswordResetView,
    ProfileView,
    RegistrationCompleteView,
)
from apps.rulebook.models import Book, WorldBook
from apps.worlds.models import WikiPage, WikiPageImage, World


class IndexTitleTests(TestCase):
    def test_default_domain_index_title_does_not_include_none(self):
        response = self.client.get(reverse("index"), headers={"host": "phasesix.org"})

        self.assertContains(response, "<title>Phase Six</title>", html=True)
        self.assertNotContains(response, " - None")


class ProfileContextTests(SimpleTestCase):
    def test_profile_context_has_no_retired_character_collections(self):
        for identifier in ("tirakan", "nexus", None):
            with self.subTest(world=identifier):
                user = Mock()
                request = RequestFactory().get("/portal/profile/sven")
                request.user = user
                request.world = (
                    SimpleNamespace(extension=SimpleNamespace(identifier=identifier))
                    if identifier
                    else None
                )
                view = ProfileView()
                view.setup(request)
                view.object = Mock(user=user)
                with patch("apps.portal.views.ProfileSettingsForm"):
                    context = view.get_context_data()
                self.assertTrue(context["may_edit"])
                self.assertFalse(any(key.startswith("essential_") for key in context))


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
    def test_email_branding_and_activation_url_use_the_request_world_domain(self):
        request = RequestFactory().get(
            "/accounts/register/", secure=True, HTTP_HOST="tirakans-reiche.de"
        )
        request.world = SimpleNamespace(
            brand_name="Tirakan", extension=SimpleNamespace(identifier="tirakan")
        )

        context = email_brand_context(request)

        self.assertEqual(context["email_brand_name"], "Tirakan")
        self.assertEqual(context["email_theme"]["primary"], "#9f784f")
        self.assertEqual(
            activation_url(request, "activation-token", "/characters/new/"),
            "https://tirakans-reiche.de/accounts/activate/?activation_key=activation-token&next=%2Fcharacters%2Fnew%2F",
        )

    @override_settings(ALLOWED_HOSTS=["tirakans-reiche.de"])
    def test_password_reset_uses_the_request_domain_and_html_template_once(self):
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


class ImageFocalPointHelperTests(SimpleTestCase):
    def test_center_crop_uses_focal_point(self):
        profile = Profile(image_focal_x=25, image_focal_y=75)

        self.assertEqual(profile.get_image_crop(), "25% 75%")
        self.assertEqual(profile.get_image_crop("top"), "top")

    def test_independent_image_field_uses_its_focal_point(self):
        profile = Profile(backdrop_image_focal_x=10, backdrop_image_focal_y=90)

        self.assertEqual(profile.get_image_crop(field_name="backdrop_image"), "10% 90%")

    def test_focal_crop_takes_the_unset_crop_until_a_focal_point_is_set(self):
        self.assertEqual(focal_crop(Profile(), unset="50% 20%"), "50% 20%")
        self.assertEqual(focal_crop(Profile()), "50% 50%")
        focused = Profile(image_focal_x=25, image_focal_y=75)
        self.assertEqual(focal_crop(focused, unset="50% 20%"), "25% 75%")

    def test_focal_image_attrs_start_the_editor_where_the_picture_is_cropped(self):
        context = {"user": User(is_staff=True)}
        profile = Profile(pk=1, image="profiles/face.png")

        attrs = focal_image_attrs(context, profile, unset="50% 20%")
        self.assertIn('data-focal-x="50" data-focal-y="20"', attrs)
        attrs = focal_image_attrs(context, profile)
        self.assertIn('data-focal-x="50" data-focal-y="50"', attrs)
        profile.image_focal_x, profile.image_focal_y = 25, 75
        attrs = focal_image_attrs(context, profile, unset="50% 20%")
        self.assertIn('data-focal-x="25" data-focal-y="75"', attrs)


class ProfileCreationTests(TestCase):
    def test_new_user_gets_a_profile(self):
        user = User.objects.create_user("fresh-user")

        self.assertTrue(Profile.objects.filter(user=user).exists())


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

    def test_staff_can_update_image_focal_point(self):
        self.client.force_login(self.staff)

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.get_image_crop(), "25% 75%")

    def test_non_staff_cannot_update_image_focal_point(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 403)

    def test_invalid_focal_point_is_rejected(self):
        self.client.force_login(self.staff)
        self.payload["x"] = 101

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 400)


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
        page = WikiPage.objects.create(
            name_de="Page",
            slug="media-page",
            world=world,
            image="wiki_page_images/page.png",
        )
        WikiPageImage.objects.create(
            wiki_page=page, image="wiki_page_images/gallery.png"
        )

        for path in (
            "rulebook_pdf/print_en.pdf",
            "rulebook_pdf/orphan.pdf",
            "wiki_page_images/page.png",
            "wiki_page_images/gallery.png",
            "wiki_page_images/orphan.png",
            "cache/ab/cd/thumbnail.jpg",
            "legacy_images/old.png",
        ):
            self.write_file(path)

    def write_file(self, path):
        full_path = Path(self.media_root, path)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(b"data")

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

    def test_delete_removes_only_unreferenced_files(self):
        self.run_command("--delete")

        self.assertFalse(self.exists("rulebook_pdf/orphan.pdf"))
        self.assertFalse(self.exists("wiki_page_images/orphan.png"))
        self.assertTrue(self.exists("rulebook_pdf/print_en.pdf"))
        self.assertTrue(self.exists("wiki_page_images/page.png"))
        self.assertTrue(self.exists("wiki_page_images/gallery.png"))

    def test_cache_and_unowned_directories_are_left_alone(self):
        output = self.run_command("--delete")

        self.assertTrue(self.exists("cache/ab/cd/thumbnail.jpg"))
        self.assertTrue(self.exists("legacy_images/old.png"))
        self.assertNotIn("thumbnail.jpg", output)
        self.assertNotIn("old.png", output)
        self.assertIn("legacy_images", output)

    def test_summary_lists_owning_fields_of_shared_directories(self):
        output = self.run_command()

        self.assertIn("worlds.WikiPage.image", output)
        self.assertIn("worlds.WikiPageImage.image", output)
        self.assertIn("rulebook.WorldBook.pdf_print_en", output)


class AbsoluteUrlFilterTests(SimpleTestCase):
    def test_relative_url_gets_brand_domain(self):
        self.assertEqual(
            absolute_url("/media/cache/a.jpg", "phasesix.org"),
            "https://phasesix.org/media/cache/a.jpg",
        )

    def test_absolute_url_is_unchanged(self):
        url = "https://media.example.org/media/cache/a.jpg"
        self.assertEqual(absolute_url(url, "phasesix.org"), url)

    def test_protocol_relative_url_gets_https(self):
        self.assertEqual(
            absolute_url("//media.example.org/a.jpg", "phasesix.org"),
            "https://media.example.org/a.jpg",
        )

    def test_empty_url_stays_empty(self):
        self.assertEqual(absolute_url("", "phasesix.org"), "")


class OpenGraphTemplateTests(SimpleTestCase):
    def render(self, **context):
        request = RequestFactory().get("/page")
        request.world = None
        return render_to_string(
            "shared/opengraph.html",
            {
                "brand_domain_name": "phasesix.org",
                "og_title": "Title",
                "og_description": "Description",
                **context,
            },
            request=request,
        )

    def test_relative_image_path_is_prefixed_with_brand_domain(self):
        html = self.render(og_image_path="/media/cache/a.jpg")

        self.assertIn(
            '<meta property="og:image" content="https://phasesix.org/media/cache/a.jpg"/>',
            html,
        )

    def test_absolute_image_path_is_not_prefixed(self):
        html = self.render(og_image_path="https://media.example.org/media/cache/a.jpg")

        self.assertIn(
            '<meta property="og:image" content="https://media.example.org/media/cache/a.jpg"/>',
            html,
        )
        self.assertNotIn("phasesix.orghttps", html)

    @override_settings(STATIC_URL="https://static.example.org/static/")
    def test_absolute_static_default_image_is_not_prefixed(self):
        html = self.render()

        self.assertIn(
            'content="https://static.example.org/static/img/default-background.jpg"',
            html,
        )
        self.assertNotIn("phasesix.orghttps", html)

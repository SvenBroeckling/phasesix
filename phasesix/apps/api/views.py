import hashlib
import io

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.utils.translation import override
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from pdf2image import convert_from_path

from apps.armory.models import (
    ItemType,
    RiotGearType,
    WeaponModificationType,
    WeaponType,
)
from apps.body_modifications.models import BodyModificationType
from apps.homebrew.models import exclude_homebrew
from apps.horror.models import QuirkCategory
from apps.magic.models import SpellOrigin, SpellTemplateCategory
from apps.pantheon.models import EntityCategory
from apps.portal.models import Profile
from apps.potions.models import RecipeCategory
from apps.rulebook.models import BOOK_VARIANTS, WorldBook
from apps.rulebook.sections import MAX_BYTES, InvalidSections, parse_sections
from apps.rules.models import Extension, FoeType, TemplateCategory
from apps.vehicles.models import VehicleMachinery, VehicleType
from apps.worlds.models import World
from phasesix.utils import name_sort_key, strip_wiki_tags


class ApiKeyView(View):
    """Authenticates with a profile's API key in the ``Authorization`` header.

    The key's user must be active, and staff where ``staff_only`` is set.
    """

    staff_only = False

    @method_decorator(csrf_exempt)
    def dispatch(self, request, *args, **kwargs):
        api_key = request.headers.get("Authorization")
        profiles = Profile.objects.filter(
            Q(api_key=api_key) & Q(api_key__isnull=False), user__is_active=True
        )
        if self.staff_only:
            profiles = profiles.filter(user__is_staff=True)
        if not api_key or not profiles.exists():
            raise PermissionDenied()
        # override() restores the previous language, so it does not leak past the request.
        with override(request.headers.get("Accept-Language") or "en"):
            return super().dispatch(request, *args, **kwargs)


def _strip_wiki_tags_recursive(value):
    if isinstance(value, dict):
        return {k: _strip_wiki_tags_recursive(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_strip_wiki_tags_recursive(v) for v in value]
    return strip_wiki_tags(value)


def generic_book_extensions():
    """The extensions of the generic PhaseSix book (decision 22, RB9): every
    active one except the world extensions of worlds without a rulebook (no
    ``WorldBook``, e.g. Froeleikrfold, Valken). The dump keeps an object when
    one of its extensions is among them (``extension_q``, the rule of every
    world's dump), so an object that only belongs to such worlds drops out,
    while one that also has a book world, the core, a genre extension or an
    epoch stays."""
    # A world without an extension has no content to keep; NULLs would empty a NOT IN.
    books = WorldBook.objects.filter(world__extension__isnull=False).values(
        "world__extension"
    )
    bookless = Extension.objects.filter(type=Extension.TYPE_WORLD).exclude(pk__in=books)
    return Extension.objects.active().exclude(pk__in=bookless)


class DumpApiView(ApiKeyView):
    def get(self, request, *args, **kwargs):
        model_map = {
            "templates": TemplateCategory,
            "weapons": WeaponType,
            "weapon_modifications": WeaponModificationType,
            "riot_gear": RiotGearType,
            "items": ItemType,
            "spells": SpellOrigin,
            "spell_templates": SpellTemplateCategory,
            "quirks": QuirkCategory,
            "body_modifications": BodyModificationType,
            "foes": FoeType,
            "recipes": RecipeCategory,
            # The gods and other entities by category, with their alignment (RB5).
            "entities": EntityCategory,
            # The vehicle types, each with its vehicles.
            "vehicles": VehicleType,
            # Machinery by mount kind (weapon, equipment, armour); it has no category model.
            "vehicle_machinery": VehicleMachinery,
        }
        if kwargs["model"] not in model_map:
            return JsonResponse(
                {"error": f"Unknown model '{kwargs['model']}'"}, status=404
            )
        model = model_map[kwargs["model"]]
        qs = model.objects.all()
        if kwargs["model"] == "vehicles":
            qs = exclude_homebrew(qs)

        # The PhaseSix rulebook is the generic book: everything but what only
        # worlds without a rulebook of their own have (RB9).
        world_identifier = request.GET.get("world") or "phasesix"
        if world_identifier == "phasesix":
            extensions = generic_book_extensions()
        else:
            try:
                world = World.objects.get(extension__identifier=world_identifier)
            except World.DoesNotExist:
                return JsonResponse(
                    {"error": f"World '{world_identifier}' not found"}, status=404
                )
            extensions = Extension.objects.for_world(world)

        if kwargs["model"] == "foes":
            # The rulebook prints the foe types in this order.
            qs = sorted(
                qs, key=lambda foe_type: (name_sort_key(foe_type.name), foe_type.pk)
            )
        if kwargs["model"] == "vehicle_machinery":
            categories = model.dump_categories(extensions)
        else:
            options = {}
            if kwargs["model"] == "templates":
                # The templates show their images of the book's world.
                options["world_id"] = (
                    Extension.objects.filter(
                        identifier=world_identifier, type=Extension.TYPE_WORLD
                    )
                    .values_list("pk", flat=True)
                    .first()
                )
            categories = [t.as_dict(extension_qs=extensions, **options) for t in qs]
        categories = [_strip_wiki_tags_recursive(c) for c in categories]
        return JsonResponse([c for c in categories if c["objects"]], safe=False)


UPLOAD_DOCUMENTS = ("rulebook", "character_sheet")


class UploadRulebooksView(ApiKeyView):
    """Store a PDF built by the rulebook project on the world's WorldBook.

    ``document`` is ``rulebook`` (the default; needs ``variant``) or
    ``character_sheet`` (one sheet per language, no variant). An online PDF
    may bring its ``sections``, the text for the search as a JSON file; both
    are stored or neither. It replaces files the whole site serves, so only a
    staff member's key may upload.
    """

    staff_only = True

    @method_decorator(csrf_exempt)
    def post(self, request, *args, **kwargs):
        world_identifier = request.POST.get("world_identifier")
        document = request.POST.get("document") or "rulebook"
        variant = request.POST.get("variant")
        language = request.POST.get("language")
        upload = request.FILES.get("file")
        sections_upload = request.FILES.get("sections")

        if "sections" in request.POST:
            return JsonResponse(
                {"error": "'sections' must be a file, not a form field"}, status=400
            )
        if not world_identifier:
            return JsonResponse(
                {"error": "Missing field: world_identifier"}, status=400
            )
        if document not in UPLOAD_DOCUMENTS:
            return JsonResponse(
                {
                    "error": f"Invalid document '{document}'. Must be one of {list(UPLOAD_DOCUMENTS)}"
                },
                status=400,
            )
        is_rulebook = document == "rulebook"
        if is_rulebook and not variant:
            return JsonResponse({"error": "Missing field: variant"}, status=400)
        if not language:
            return JsonResponse({"error": "Missing field: language"}, status=400)
        if upload is None:
            return JsonResponse(
                {"error": "Missing file upload under key 'file'"}, status=400
            )

        valid_variants = set(BOOK_VARIANTS)
        if is_rulebook and variant not in valid_variants:
            return JsonResponse(
                {
                    "error": f"Invalid variant '{variant}'. Must be one of {sorted(valid_variants)}"
                },
                status=400,
            )

        valid_language_codes = {code for code, _ in settings.LANGUAGES}
        if language not in valid_language_codes:
            return JsonResponse(
                {
                    "error": f"Invalid language '{language}'. Must be one of {sorted(valid_language_codes)}"
                },
                status=400,
            )

        try:
            world = World.objects.get(extension__identifier=world_identifier)
        except World.DoesNotExist:
            return JsonResponse(
                {"error": f"World with identifier '{world_identifier}' not found"},
                status=404,
            )

        world_book = WorldBook.objects.filter(world=world).first()
        if world_book is None:
            return JsonResponse(
                {"error": f"No WorldBook configured for world '{world_identifier}'"},
                status=404,
            )

        if is_rulebook:
            pdf_field_name = f"pdf_{variant}_{language}"
        else:
            pdf_field_name = f"character_sheet_pdf_{language}"
        if not hasattr(world_book, pdf_field_name):
            return JsonResponse(
                {"error": f"Unsupported field '{pdf_field_name}' on WorldBook"},
                status=400,
            )

        is_online = is_rulebook and variant == "online"
        sections = None
        pdf_sha256 = ""
        if sections_upload is not None:
            if not is_online:
                return JsonResponse(
                    {"error": "'sections' belong to an online rulebook only"},
                    status=400,
                )
            if sections_upload.size > MAX_BYTES:
                return JsonResponse(
                    {"error": f"'sections' is larger than {MAX_BYTES} bytes"},
                    status=400,
                )
            digest = hashlib.sha256()
            for chunk in upload.chunks():
                digest.update(chunk)
            pdf_sha256 = digest.hexdigest()
            try:
                sections = parse_sections(
                    sections_upload.read(),
                    world_identifier=world_identifier,
                    language=language,
                    pdf_sha256=pdf_sha256,
                )
            except InvalidSections as error:
                return JsonResponse({"error": str(error)}, status=400)

        if is_online:
            world_book.store_online_pdf(language, upload, pdf_sha256, sections)
        else:
            # Only this field: another upload may run at the same time.
            getattr(world_book, pdf_field_name).save(upload.name, upload, save=False)
            world_book.save(update_fields=[pdf_field_name])

        if not is_rulebook:
            return JsonResponse(
                {
                    "ok": True,
                    "world": world_identifier,
                    "book": str(world_book.book),
                    "field_updated": pdf_field_name,
                }
            )

        try:
            pdf_path = getattr(world_book, pdf_field_name).path
            image = convert_from_path(pdf_path, last_page=1, dpi=96)[0]

            preview_fields = []
            for lang_code in [code for code, _ in settings.LANGUAGES]:
                buf = io.BytesIO()
                image.save(buf, format="PNG")
                buf.seek(0)
                preview_field_name = f"preview_image_{lang_code}"
                getattr(world_book, preview_field_name).save(
                    f"{world_book.book_title}_{lang_code}.png", buf, save=False
                )
                preview_fields.append(preview_field_name)
            world_book.save(update_fields=preview_fields)
        except Exception as e:
            return JsonResponse(
                {
                    "ok": False,
                    "message": "PDF uploaded but failed to generate preview images",
                    "error": str(e),
                },
                status=500,
            )

        return JsonResponse(
            {
                "ok": True,
                "world": world_identifier,
                "book": str(world_book.book),
                "field_updated": pdf_field_name,
                "previews": {
                    code: (
                        getattr(world_book, f"preview_image_{code}").url
                        if getattr(world_book, f"preview_image_{code}")
                        else None
                    )
                    for code, _ in settings.LANGUAGES
                },
                **({} if sections is None else {"sections": len(sections)}),
            }
        )

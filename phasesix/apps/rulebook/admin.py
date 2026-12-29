from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin

from apps.rulebook.models import Book, WorldBook


@admin.register(WorldBook)
class WorldBookAdmin(ModelAdmin):
    list_display = "world", "book", "book_title", "ordering"
    list_editable = ("ordering",)
    list_filter = ("world", "book")
    search_fields = (
        "book_title_de",
        "book_title_en",
        "book_claim_de",
        "book_claim_en",
        "description_de",
        "description_en",
    )
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("world", "book", "ordering"),
                    ("book_title_de", "book_title_en"),
                    ("book_claim_de", "book_claim_en"),
                    ("description_de", "description_en"),
                )
            },
        ),
        (
            _("Downloads"),
            {
                "fields": (
                    ("pdf_online_de", "pdf_online_en"),
                    ("pdf_print_de", "pdf_print_en"),
                    ("character_sheet_pdf_de", "character_sheet_pdf_en"),
                    ("preview_image_de", "preview_image_en"),
                ),
                "classes": ("collapse",),
            },
        ),
        (
            _("Presentation"),
            {
                "fields": (
                    "book_title_image",
                    "book_website",
                    ("book_heading_font", "book_body_font"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


admin.site.register(Book, ModelAdmin)

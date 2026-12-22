"""The Open Graph image of a user's WrapUp: the year's art with the brand, the
title and the headline numbers, drawn with Pillow in the brand's fonts and
colours.

It shows only what the WrapUp page shows every visitor: the public name, the
headline numbers and the first title.
"""

import hashlib
import io
import logging
import re
from dataclasses import dataclass
from functools import lru_cache

from django.contrib.staticfiles import finders
from django.utils.formats import number_format
from django.utils.translation import get_language, npgettext
from django.utils.translation import gettext as _
from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from apps.portal.wrapup.base import cache_key, cached, wrapup_art

logger = logging.getLogger(__name__)

OG_WIDTH = 1200
OG_HEIGHT = 630
#: Bump after a change to the drawing code, so cached images are drawn again. A changed art file or brand logo needs
#: no bump: the digest covers the art's content (``_art_fingerprint``) and the logo's file name.
OG_VERSION = 1

PADDING = 64
LOGO_SIZE = 56
BODY_FONT = "theme/fonts/NotoSans/noto-sans-v28-latin-regular.ttf"
LABEL_FONT = "theme/fonts/NotoSans/noto-sans-v28-latin-600.ttf"
FALLBACK_HEADING_FONT = "theme/fonts/NotoSans/noto-sans-v28-latin-700.ttf"
ICON_FONT = "theme/fonts/game-icons/gameicons.ttf"
ICON_CSS = "theme/fonts/game-icons/stylesheet.css"
PHASESIX_LOGO = "img/phasesix_logo_2.png"


@dataclass(frozen=True)
class OgStyle:
    """A theme's fonts and colours (``_palette_*.scss``)."""

    heading_font: str
    #: Borders and the title's icon (``$primary``).
    primary: str
    #: The title's name, lighter than ``primary`` so it reads on the dark art.
    accent: str
    #: Title and numbers (``$headings-color-dark``).
    text: str
    #: Brand name and labels (``$body-color-dark``).
    muted: str
    #: The page behind everything (``$body-tertiary-bg-dark``).
    background: str


#: Styles by ``World.scss_file``.
OG_STYLES = {
    "theme/phasesix.scss": OgStyle(
        heading_font="theme/fonts/NotoSans/noto-sans-v28-latin-700.ttf",
        primary="#5e86ba",
        accent="#82a4ce",
        text="#edf5fc",
        muted="#d8e1eb",
        background="#10151b",
    ),
    "theme/tirakan.scss": OgStyle(
        heading_font="theme/fonts/MorrisRoman/MorrisRoman-Black.woff2",
        primary="#9f784f",
        accent="#bea078",
        text="#e2d8c9",
        muted="#d2ccc3",
        background="#101112",
    ),
    "theme/nexus.scss": OgStyle(
        heading_font="theme/fonts/Oxanium/oxanium-v14-latin-700.ttf",
        primary="#267e89",
        accent="#3db7e8",
        text="#eef6f8",
        muted="#dee2e6",
        background="#0e1113",
    ),
    "theme/sternlos.scss": OgStyle(
        heading_font="theme/fonts/BarlowCondensed/barlow-condensed-v13-latin-700italic.ttf",
        primary="#c577a2",
        accent="#56bfc6",
        text="#fff5fb",
        muted="#e2dfea",
        background="#15121c",
    ),
}
DEFAULT_STYLE = OG_STYLES["theme/phasesix.scss"]


@dataclass(frozen=True)
class OgBrand:
    """The brand of the requesting host: its name, domain, logo and style."""

    key: str
    name: str
    domain: str
    style: OgStyle
    #: Something ``Image.open`` reads, or None to show only the name.
    logo: object = None
    #: Changes when the logo file does; part of the cache key.
    logo_name: str = ""


@lru_cache(maxsize=1)
def _phasesix_logo():
    """The static Phase Six logo's path, looked up once per process."""
    return finders.find(PHASESIX_LOGO)


def og_brand(request):
    """The brand ``request.world`` stands for; PhaseSix without a world."""
    world = request.world
    if world is None:
        return OgBrand(
            key="phasesix",
            name="Phase Six",
            domain="phasesix.org",
            style=DEFAULT_STYLE,
            logo=_phasesix_logo(),
            logo_name=PHASESIX_LOGO,
        )
    logo = world.brand_logo
    return OgBrand(
        key=f"world-{world.pk}",
        name=world.brand_name,
        domain=world.dns_domain_name or "phasesix.org",
        style=OG_STYLES.get(world.scss_file, DEFAULT_STYLE),
        logo=logo if logo else None,
        logo_name=logo.name if logo else "",
    )


@dataclass(frozen=True)
class OgContent:
    """Everything the image shows, in the active language."""

    title: str
    stats: tuple[tuple[str, str], ...]
    #: ``(icon class, name)`` of the first WrapUp title, or None.
    badge: tuple[str, str] | None
    year: int


def og_stats(hero):
    """``(number, label)`` of the headline numbers the page shows; empty when
    the year has none (the page then shows no headline strip)."""
    stats = (
        (hero.rolls, "Roll", "Rolls"),
        (hero.dice, "Die thrown", "Dice thrown"),
        (hero.play_days, "Play day", "Play days"),
        (hero.characters_played, "Character played", "Characters played"),
    )
    # The same msgids as the headline strip of _hero.html.
    return tuple(
        (
            number_format(value, force_grouping=True),
            npgettext("wrapup stat", singular, plural, value),
        )
        for value, singular, plural in stats
        if value
    )


def og_content(wrapup, name, year):
    badge = None
    if wrapup.titles is not None and wrapup.titles.titles:
        title = wrapup.titles.titles[0]
        badge = (title.icon, str(title.name))
    return OgContent(
        title=_("%(t_name)s's WrapUp %(t_year)s") % {"t_name": name, "t_year": year},
        stats=og_stats(wrapup.hero),
        badge=badge,
        year=year,
    )


def og_digest(content, brand):
    """Short hash of what the image shows: the ETag and part of the cache key."""
    source = repr(
        (
            OG_VERSION,
            get_language(),
            content,
            brand.key,
            brand.name,
            _art_fingerprint(wrapup_art(content.year)),
        )
    )
    source += brand.domain + brand.logo_name
    return hashlib.sha256(source.encode()).hexdigest()[:20]


@lru_cache(maxsize=16)
def _art_fingerprint(static_path):
    """Hash of a year's art file, so new art draws new images without bumping ``OG_VERSION``.

    Read once per process and file (the art is a static file, replaced only by a deploy).
    """
    path = finders.find(static_path)
    if not path:
        return ""
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()[:12]


def og_image(user, content, brand):
    """JPEG bytes, cached like the WrapUp and keyed by what the image shows."""
    return cached(
        cache_key("og", user.pk, content.year, og_digest(content, brand)),
        content.year,
        lambda: render_og_image(content, brand),
    )


# Drawing


@lru_cache(maxsize=32)
def _font_path(static_path):
    path = finders.find(static_path)
    if path is None:
        raise FileNotFoundError(static_path)
    return path


@lru_cache(maxsize=64)
def _font(static_path, size):
    return ImageFont.truetype(_font_path(static_path), size)


@lru_cache(maxsize=16)
def _codepoints(static_path):
    return frozenset(TTFont(_font_path(static_path)).getBestCmap())


def _covers(static_path, text):
    codepoints = _codepoints(static_path)
    return all(ord(char) in codepoints for char in text if not char.isspace())


@lru_cache(maxsize=1)
def _icon_codepoints():
    """``{"gi-lorc-owl": "\\uf657", ...}`` from the game icon stylesheet."""
    with open(_font_path(ICON_CSS), encoding="utf-8") as css:
        pairs = re.findall(
            r'\.(gi-[\w-]+):before\s*{\s*content:\s*"\\([0-9a-f]+)"', css.read()
        )
    return {name: chr(int(code, 16)) for name, code in pairs}


def _rgb(color, alpha=255):
    color = color.lstrip("#")
    return (*(int(color[i : i + 2], 16) for i in (0, 2, 4)), alpha)


def _cover(image, width, height):
    """``image`` scaled and centre-cropped to fill ``width`` x ``height``."""
    return ImageOps.fit(image.convert("RGB"), (width, height), Image.Resampling.LANCZOS)


def _background(year):
    with Image.open(finders.find(wrapup_art(year))) as art:
        canvas = _cover(art, OG_WIDTH, OG_HEIGHT).convert("RGBA")
    # The text sits on the left and along the bottom: darken those parts and
    # leave the art's right side readable.
    horizontal = Image.new("L", (OG_WIDTH, 1))
    horizontal.putdata(
        [int(255 * (0.8 - 0.7 * (x / OG_WIDTH) ** 1.2)) for x in range(OG_WIDTH)]
    )
    vertical = Image.new("L", (1, OG_HEIGHT))
    vertical.putdata(
        [
            int(255 * 0.8 * max(0.0, (y - 330) / (OG_HEIGHT - 330)) ** 1.4)
            for y in range(OG_HEIGHT)
        ]
    )
    shade = ImageChops.lighter(
        horizontal.resize((OG_WIDTH, OG_HEIGHT)),
        vertical.resize((OG_WIDTH, OG_HEIGHT)),
    ).point(lambda value: min(225, max(30, value)))
    black = Image.new("RGBA", (OG_WIDTH, OG_HEIGHT), (0, 0, 0, 255))
    return Image.composite(black, canvas, shade)


def _shadowed(canvas, draw_text, radius=10, opacity=200):
    """Run ``draw_text(draw, fill)`` once blurred in black, then sharp."""
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw_text(ImageDraw.Draw(shadow), (0, 0, 0, opacity))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(radius)))
    draw_text(ImageDraw.Draw(canvas), None)


def _spaced(draw, xy, text, font, fill, spacing):
    """Letter-spaced text, like the page's uppercase eyebrows and labels."""
    x, y = xy
    for char in text:
        draw.text((x, y), char, font=font, fill=fill)
        x += font.getlength(char) + spacing
    return x - spacing


def _spaced_length(text, font, spacing):
    return sum(font.getlength(char) for char in text) + spacing * (len(text) - 1)


def _balanced(text, font):
    """``text`` in two lines of about equal width, broken at a space."""
    words = text.split(" ")
    if len(words) < 2:
        return [text]
    splits = (
        [" ".join(words[:index]), " ".join(words[index:])]
        for index in range(1, len(words))
    )
    return min(splits, key=lambda lines: max(map(font.getlength, lines)))


def _heading_font(style, text):
    """The theme's heading font, or Noto Sans for text it has no glyphs for."""
    if _covers(style.heading_font, text):
        return style.heading_font
    return FALLBACK_HEADING_FONT


def _fit_title(style, text, width):
    """``(font, lines)``: one line if it fits at a large size, else two
    balanced lines at the largest size that fits."""
    path = _heading_font(style, text)
    for size in range(76, 59, -4):
        font = _font(path, size)
        if font.getlength(text) <= width:
            return font, [text]
    for size in range(76, 35, -4):
        font = _font(path, size)
        lines = _balanced(text, font)
        if max(map(font.getlength, lines)) <= width:
            return font, lines
    return font, lines


def _logo(brand):
    if brand.logo is None:
        return None
    try:
        if hasattr(brand.logo, "open"):
            with brand.logo.open("rb") as file:
                image = Image.open(io.BytesIO(file.read()))
        else:
            image = Image.open(brand.logo)
        image = image.convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        # An unreadable, truncated or huge logo (admin upload): show only the brand name.
        logger.warning(
            "Brand logo %s not usable for the WrapUp image",
            brand.logo_name,
            exc_info=True,
        )
        return None
    image.thumbnail((LOGO_SIZE * 4, LOGO_SIZE), Image.Resampling.LANCZOS)
    return image


def _draw_brand(canvas, brand):
    style = brand.style
    draw = ImageDraw.Draw(canvas)
    x = PADDING
    logo = _logo(brand)
    if logo is not None:
        canvas.alpha_composite(logo, (x, PADDING + (LOGO_SIZE - logo.height) // 2))
        x += logo.width + 18
    font = _font(LABEL_FONT, 22)
    name = brand.name.upper()
    if not _covers(LABEL_FONT, name):
        name = brand.name
    top = PADDING + (LOGO_SIZE - 22) // 2 - 6
    _spaced(draw, (x, top), name, font, _rgb(style.muted, 235), 4)

    domain_font = _font(BODY_FONT, 20)
    width = domain_font.getlength(brand.domain)
    draw.text(
        (OG_WIDTH - PADDING - width, top + 2),
        brand.domain,
        font=domain_font,
        fill=_rgb(style.muted, 190),
    )


def _draw_title(canvas, style, content, top):
    font, lines = _fit_title(style, content.title, OG_WIDTH - 2 * PADDING - 120)
    line_height = int(font.size * 1.08)

    def draw_lines(draw, fill):
        for index, line in enumerate(lines):
            draw.text(
                (PADDING, top + index * line_height),
                line,
                font=font,
                fill=fill or _rgb(style.text),
            )

    _shadowed(canvas, draw_lines)
    return top + len(lines) * line_height


def _draw_badge(canvas, style, badge, top):
    icon_class, name = badge
    draw = ImageDraw.Draw(canvas)
    x = PADDING
    glyph = _icon_codepoints().get(icon_class)
    if glyph is not None:
        draw.text((x, top), glyph, font=_font(ICON_FONT, 34), fill=_rgb(style.primary))
        x += 34 + 14
    path = _heading_font(style, name)
    font = _font(path, 32)
    _shadowed(
        canvas,
        lambda draw, fill: draw.text(
            (x, top - 2), name, font=font, fill=fill or _rgb(style.accent)
        ),
        radius=6,
    )


def _draw_stats(canvas, style, stats):
    if not stats:
        return
    draw = ImageDraw.Draw(canvas)
    column = (OG_WIDTH - 2 * PADDING) // 4
    number_height, label_size = 62, 17
    top = OG_HEIGHT - PADDING - number_height - label_size - 18
    label_font = _font(LABEL_FONT, label_size)
    for index, (number, label) in enumerate(stats):
        x = PADDING + index * column
        draw.rectangle(
            (x, top + 6, x + 2, OG_HEIGHT - PADDING), fill=_rgb(style.primary, 200)
        )
        number_font = _font(_heading_font(style, number), 60)
        draw.text((x + 20, top), number, font=number_font, fill=_rgb(style.text))
        text = label.upper()
        size = label_size
        while (
            _spaced_length(text, _font(LABEL_FONT, size), 2) > column - 36 and size > 12
        ):
            size -= 1
        label_font = _font(LABEL_FONT, size)
        _spaced(
            draw,
            (x + 20, OG_HEIGHT - PADDING - label_size - 2),
            text,
            label_font,
            _rgb(style.muted, 210),
            2,
        )


def render_og_image(content, brand):
    """JPEG bytes of the image for ``content`` in ``brand``'s style."""
    style = brand.style
    canvas = _background(content.year)
    _draw_brand(canvas, brand)
    bottom = _draw_title(canvas, style, content, PADDING + LOGO_SIZE + 44)
    if content.badge is not None:
        _draw_badge(canvas, style, content.badge, bottom + 18)
    _draw_stats(canvas, style, content.stats)

    output = io.BytesIO()
    canvas.convert("RGB").save(output, "JPEG", quality=88, optimize=True)
    return output.getvalue()

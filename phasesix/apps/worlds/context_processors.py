from django.templatetags.static import static
from django.utils.translation import gettext as _

from phasesix.utils import plain_text

# Default Open Graph image (1200x630) of each brand world by slug; PhaseSix and
# every other world use the PhaseSix image.
BRAND_OG_IMAGES = {
    "tirakans-reiche": "img/og/tirakans-reiche.jpg",
    "nexus": "img/og/nexus.jpg",
    "projekt-2070": "img/og/sternlos.jpg",
}
DEFAULT_OG_IMAGE = "img/og/phasesix.jpg"


def brand_og_image(world):
    """The static URL of the default og:image for ``world`` (``None``: PhaseSix)."""
    slug = world.slug if world is not None else None
    return static(BRAND_OG_IMAGES.get(slug, DEFAULT_OG_IMAGE))


def brand_information(request):
    if request.world is not None:
        return {
            "brand_name": request.world.brand_name,
            "brand_domain_name": request.world.dns_domain_name,
            # Meta and OG tags: the labels of its wiki links, no markup (WD1).
            "brand_description": plain_text(request.world.description_1),
            "brand_logo": request.world.brand_logo.url,
            "brand_og_image": brand_og_image(request.world),
        }
    return {
        "brand_name": "Phase Six",
        "brand_domain_name": "phasesix.org",
        "brand_description": _(
            "Phase Six is a simple, adaptable set of rules for roleplaying adventures, designed to suit a wide variety "
            "of settings and themes. The system requires only a few standard six-sided dice and some paper. You can "
            "start by exploring the rules or creating your own character."
        ),
        "brand_logo": static("img/phasesix_logo_2.png"),
        "brand_og_image": brand_og_image(None),
    }

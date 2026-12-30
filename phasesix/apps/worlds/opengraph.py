"""Share previews of worlds and wiki pages (``phasesix.opengraph``)."""

from phasesix.opengraph import OpenGraph, first_image, summary


def world_images(world):
    """The images a world's preview may show, best first: its own image, then
    its lead images (one query, only when it has no image)."""
    yield world, "image", world
    for lead in world.worldleadimage_set.order_by("pk"):
        yield lead, "image", world


def world_opengraph(world):
    """A world: its first description and its image."""
    image, alt = first_image(world_images(world))
    return OpenGraph(
        description=summary(world.description_1), image=image, image_alt=alt
    )


def wiki_page_images(page):
    """A page's own image, then its active parent pages', nearest first."""
    seen = set()
    while page is not None and page.pk not in seen:
        seen.add(page.pk)
        yield page, "image", page
        page = page.active_parent


def wiki_page_opengraph(page):
    """A wiki page: its text's first paragraph and its image or the nearest
    parent page's; the world's description and image stand in for what it
    lacks."""
    description = summary(page.text)
    image, alt = first_image(wiki_page_images(page))
    if not description or image is None:
        world = world_opengraph(page.world)
        description = description or world.description
        if image is None:
            image, alt = world.image, world.image_alt
    return OpenGraph(description=description, image=image, image_alt=alt)

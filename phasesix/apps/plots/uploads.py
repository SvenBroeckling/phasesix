"""Random names for the images of plots, locations and handouts.

The media folder asks nobody for permission, so the address of a hidden image must
not follow from the name of the uploaded file.
"""

import os
import re
import uuid

from django.utils.deconstruct import deconstructible

# With dashes, so names from before can be told apart: copies and images kept from a
# table also had a UUID, without dashes, and that one could be an id players know.
RANDOM_NAME = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}(\.\w+)?"
)


def random_name(filename):
    """A random file name that keeps only the extension of ``filename``."""
    return f"{uuid.uuid4()}{os.path.splitext(filename)[1].lower()}"


def has_random_name(path):
    """Whether ``random_name`` made the file name of ``path``."""
    return RANDOM_NAME.fullmatch(os.path.basename(path)) is not None


@deconstructible
class RandomUploadPath:
    """``upload_to`` of a file field: a random name in ``directory``."""

    def __init__(self, directory):
        self.directory = directory

    def __call__(self, instance, filename):
        return f"{self.directory}/{random_name(filename)}"

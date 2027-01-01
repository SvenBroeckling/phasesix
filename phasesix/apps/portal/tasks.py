from celery import shared_task
from django.core.management import call_command


@shared_task
def clear_unused_images():
    """Nightly: delete media files nothing references, then the thumbnails of
    deleted images.

    Each file is deleted on its own once it is known to be unused and older
    than --min-age, so a run that dies half way leaves only used files and
    unused ones for the next run; a repeated run (acks_late) finds less. The
    brake makes the command fail without deleting anything if a run would
    delete too much; the failure shows in the worker log.
    """
    call_command("clear_unused_images", "--delete")
    # sorl-thumbnail: drops the index entries and thumbnail files of source
    # images that no longer exist. It never touches source images.
    call_command("thumbnail", "cleanup")


@shared_task
def check_upload_space():
    """Daily: mail the ADMINS while the uploads' file system is short of space."""
    call_command("check_upload_space")

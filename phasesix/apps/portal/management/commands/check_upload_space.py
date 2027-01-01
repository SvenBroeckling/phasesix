import logging
import shutil

from django.conf import settings
from django.core.mail import mail_admins
from django.core.management.base import BaseCommand

logger = logging.getLogger(__name__)

GB = 10**9


class Command(BaseCommand):
    help = (
        "Mail the ADMINS when the file system of the uploads (MEDIA_ROOT) has less "
        "free space than UPLOAD_MIN_FREE_GB."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--test-mail",
            action="store_true",
            help="Send the mail even if there is enough space, marked as a test.",
        )

    def handle(self, *args, test_mail=False, **options):
        path = settings.MEDIA_ROOT
        minimum = settings.UPLOAD_MIN_FREE_GB
        usage = shutil.disk_usage(path)
        low = usage.free < minimum * GB
        report = (
            f"Free: {usage.free / GB:.1f} GB\n"
            f"Total: {usage.total / GB:.1f} GB\n"
            f"Threshold: {minimum:g} GB\n"
            f"Path: {path}"
        )
        self.stdout.write(report)
        if not low and not test_mail:
            return
        if not settings.ADMINS:
            logger.warning(
                "No mail about the upload space: ADMINS is empty.\n%s", report
            )
            return

        if low:
            subject = "PhaseSix: Little space left for uploads"
            text = (
                "The file system of the uploads has less free space than the "
                "threshold. This mail comes every day until there is more."
            )
        else:
            subject = "PhaseSix: Space for uploads"
            text = "There is enough free space for uploads."
        if test_mail:
            subject += " (test)"
            text = f"This is a test mail. {text}"
        mail_admins(subject, f"{text}\n\n{report}\n")
        self.stdout.write("Mail sent to the ADMINS.")

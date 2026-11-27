import sys

from django.utils import log


class AdminEmailHandler(log.AdminEmailHandler):
    """Django's error mails to ADMINS, which may fail without breaking what
    logged the error.

    With MAILERS, Django's handler lets SMTP errors out of ``emit()``: a
    server error would lose its error page whenever the mail server is down,
    and so would the health check's 503 and every ERROR log of the websocket
    and Celery processes. The deprecated EMAIL_* settings sent these mails
    with ``fail_silently=True``; this swallows the same errors.
    """

    def send_mail(self, subject, message, *args, **kwargs):
        try:
            super().send_mail(subject, message, *args, **kwargs)
        except OSError as error:
            # To stderr, not to a logger, which could lead back here. Only the
            # type: SMTP errors carry the recipients' addresses.
            print(
                f"Could not mail the error to the admins: {type(error).__name__}",
                file=sys.stderr,
            )

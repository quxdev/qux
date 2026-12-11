"""qux.auth's only ORM model is ``MagicLinkRequest`` (a log of magic-link requests).
Earlier versions hosted ``Service`` and ``Preference`` models here. Both were
project-specific (general key/value-by-name storage; only one downstream
consumer in production). They were removed in May 2026 — qux.auth is now
authentication views, forms, tokens and the magic-link request log.

Downstream apps that need a key/value preference store should define their
own ``Preference`` model in their own app rather than reaching into a
shared library namespace. The original migration history (``0002_preference_service``,
etc.) and the ``qux_preference`` / ``qux_service`` tables remain in place so
existing data is queryable; only the ORM model classes are gone.
"""

from django.conf import settings
from django.db import models

from qux.models import QuxModel


class MagicLinkRequest(QuxModel):
    """One row per honoured magic-link request, whether or not a User exists yet.

    This is the record of who asked to sign in and who never did. A request for an
    address with no account does not create a User; the User is created when the
    emailed link is confirmed, and ``consumed_at`` / ``user`` are set then. Requests that
    were never confirmed keep ``consumed_at`` null. The request time is ``dtm_created``.
    """

    email = models.EmailField(db_index=True)
    # Where the request was made from: whoever typed the address, who may not own the
    # mailbox. It is the address ``qux.auth.clientip`` trusts, so behind a proxy it is the
    # proxy's own address until QUX_TRUSTED_PROXY_COUNT is set.
    requested_from_ip = models.GenericIPAddressField(null=True, blank=True)
    requested_from_user_agent = models.CharField(max_length=255, blank=True, default="")
    # Where the link was confirmed from: the person who read the mailbox.
    consumed_from_ip = models.GenericIPAddressField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        db_table = "qux_magic_link_request"
        ordering = ["-dtm_created"]
        indexes = [models.Index(fields=["dtm_created"], name="qux_mlr_created_idx")]

    def __str__(self):
        state = "consumed" if self.consumed_at else "pending"
        return f"{self.email} ({state})"

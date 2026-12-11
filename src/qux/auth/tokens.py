from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import signing


class TokenGenerator(PasswordResetTokenGenerator):
    def _make_hash_value(self, user, timestamp):
        return str(user.pk) + str(timestamp) + str(user.is_active) + str(user.password)


account_activation_token = TokenGenerator()


class MagicLinkTokenGenerator(PasswordResetTokenGenerator):
    """Single-use: Django's hash covers last_login, which login() moves.

    Safe only because a GET signs in only the browser that requested the link (session
    binding in MagicLinkLoginView); anyone else gets a confirm page and a POST is
    needed. A mail scanner fetching the URL therefore cannot use it up.
    """

    def _make_hash_value(self, user, timestamp):
        return super()._make_hash_value(user, timestamp) + str(user.is_active)


magic_link_token = MagicLinkTokenGenerator()


NEW_ADDRESS_SALT = "qux.auth.magic_link.new_address"


def make_new_address_token(email: str) -> str:
    """Signed, expiring proof that this address was asked to confirm.

    Used when no User exists for the address yet. Carries only the address; the User
    is created when the link is confirmed, and the link is spent once that User exists.
    """
    return signing.dumps({"email": email}, salt=NEW_ADDRESS_SALT)


def read_new_address_token(token: str) -> tuple[str | None, str]:
    """Return ``(email, status)`` with status "valid", "expired" or "invalid"."""
    try:
        data = signing.loads(token, salt=NEW_ADDRESS_SALT, max_age=settings.PASSWORD_RESET_TIMEOUT)
    except signing.SignatureExpired:
        return None, "expired"
    except signing.BadSignature:
        return None, "invalid"
    email = data.get("email") if isinstance(data, dict) else None
    return (email, "valid") if email else (None, "invalid")

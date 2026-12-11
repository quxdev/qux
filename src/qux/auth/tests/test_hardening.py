"""#13: magic-link flow, message rendering, redirect safety and client address."""

import re
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from qux.auth.clientip import client_ip
from qux.auth.models import MagicLinkRequest
from qux.auth.redirects import safe_next
from qux.auth.tokens import magic_link_token, make_new_address_token

User = get_user_model()
PW = {"new_password1": "Zq9!longpass77", "new_password2": "Zq9!longpass77"}


def link(user, token=None):
    return reverse(
        "qux_auth:login_link",
        kwargs={
            "uidb64": urlsafe_base64_encode(force_bytes(user.pk)),
            "token": token or magic_link_token.make_token(user),
        },
    )


class MagicLinkFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ml", "ml@x.com", "pw")
        self.url = link(self.user)

    def authed(self):
        return "_auth_user_id" in self.client.session

    def test_get_does_not_authenticate(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self.authed())

    def test_get_does_not_consume_token(self):
        self.client.get(self.url)
        self.client.get(self.url)
        self.client.post(self.url)
        self.assertTrue(self.authed())

    def test_post_logs_in_once_then_replay_fails(self):
        r = self.client.post(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.authed())
        self.client.logout()
        r = self.client.post(self.url)
        self.assertEqual(r.status_code, 200)  # "Invalid link" page
        self.assertFalse(self.authed())

    def test_other_login_invalidates_outstanding_link(self):
        self.client.login(username="ml", password="pw")
        self.client.logout()
        self.client.post(self.url)
        self.assertFalse(self.authed())

    def test_post_requires_csrf(self):
        mw = [*settings.MIDDLEWARE, "django.middleware.csrf.CsrfViewMiddleware"]
        with override_settings(MIDDLEWARE=mw):
            c = Client(enforce_csrf_checks=True)
            self.assertEqual(c.post(self.url).status_code, 403)
            self.assertFalse("_auth_user_id" in c.session)

    def test_post_next_offsite_falls_back(self):
        r = self.client.post(self.url + "?next=https://evil.example")
        self.assertNotIn("evil.example", r["Location"])

    def test_post_next_same_site_is_kept(self):
        r = self.client.post(self.url + "?next=/o/authorize/%3Fclient_id%3D1")
        self.assertEqual(r["Location"], "/o/authorize/?client_id=1")


@override_settings(USE_MAGIC_LINK=True)
class BrowserBindingTests(TestCase):
    """The requesting browser signs in on GET; every other client needs a POST."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("bnd", "bnd@x.com", "pw")

    def request_link(self, client, next_path=None):
        mail.outbox.clear()
        url = reverse("qux_auth:magic_link") + (f"?next={next_path}" if next_path else "")
        client.post(url, {"email": "bnd@x.com", "render_ts": 1})
        m = re.search(r"Sign in: https?://[^/]+(\S+) \(", mail.outbox[0].body)
        return m.group(1)

    @staticmethod
    def authed(client):
        return "_auth_user_id" in client.session

    def test_requesting_browser_signs_in_on_get(self):
        url = self.request_link(self.client)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.authed(self.client))

    def test_other_client_gets_confirm_page_and_no_login(self):
        url = self.request_link(self.client)
        other = Client()
        r = other.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self.authed(other))
        self.assertIn("bnd@x.com", r.content.decode())

    def test_scanner_fetch_does_not_use_up_the_link(self):
        url = self.request_link(self.client)
        Client().get(url)  # scanner: no session binding
        Client().get(url)
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertTrue(self.authed(self.client))

    def test_other_device_can_still_confirm_by_post(self):
        url = self.request_link(self.client)
        other = Client()
        other.post(url)
        self.assertTrue(self.authed(other))

    def test_link_is_single_use_for_the_bound_browser_too(self):
        url = self.request_link(self.client)
        self.client.get(url)
        self.client.logout()
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)  # invalid-link page
        self.assertFalse(self.authed(self.client))

    def test_bound_get_keeps_same_site_next(self):
        url = self.request_link(self.client, next_path="/o/authorize/")
        r = self.client.get(url)
        self.assertEqual(r["Location"], "/o/authorize/")


class InvalidLinkPageTests(TestCase):
    def test_next_is_escaped_and_email_not_leaked(self):
        u = User.objects.create_user("v", "victim@x.com", "pw")
        r = self.client.get(link(u, "bad-token") + '?next="><script>alert(1)</script>')
        body = r.content.decode()
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertNotIn("victim@x.com", body)

    def test_offsite_next_not_offered_in_new_link(self):
        u = User.objects.create_user("v2", "v2@x.com", "pw")
        r = self.client.get(link(u, "bad-token") + "?next=https://evil.example")
        self.assertNotIn("evil.example", r.content.decode())

    @override_settings(USE_MAGIC_LINK=True)
    def test_submitted_email_is_escaped_on_success_page(self):
        cache.clear()
        r = self.client.post(
            reverse("qux_auth:magic_link"),
            {"email": '"<script>x</script>"@example.com', "render_ts": 1},
        )
        self.assertNotIn("<script>x</script>", r.content.decode())


class RedirectSafetyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username="r", email="r@x.com", is_active=True)
        self.client.force_login(self.user)

    def test_set_password_post_offsite_next(self):
        r = self.client.post(reverse("qux_auth:set_password") + "?next=//evil.example", PW)
        self.assertNotIn("evil.example", r["Location"])

    def test_complete_profile_offsite_next(self):
        r = self.client.post(
            reverse("qux_auth:update_profile") + "?next=https://evil.example",
            {"first_name": "A", "last_name": "B"},
        )
        self.assertNotIn("evil.example", r["Location"])

    def test_password_login_offsite_next(self):
        User.objects.create_user("p", "p@x.com", "pw")
        self.client.logout()
        r = self.client.post(
            reverse("qux_auth:login") + "?next=https://evil.example",
            {"username": "p", "password": "pw"},
        )
        self.assertNotIn("evil.example", r["Location"])

    def test_safe_next_cases(self):
        rf = RequestFactory()
        for bad in (
            "https://evil.example",
            "//evil.example",
            "javascript:alert(1)",
            "\\\\evil.example",
        ):
            self.assertIsNone(safe_next(rf.get("/", {"next": bad})), bad)
        self.assertEqual(safe_next(rf.get("/", {"next": "/a/?b=1"})), "/a/?b=1")
        self.assertEqual(safe_next(rf.get("/"), "/dflt"), "/dflt")


@override_settings(USE_MAGIC_LINK=True, MAGIC_LINK_RATE_LIMIT=10)
class RateLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    def _spam(self, n, extra):
        for i in range(n):
            self.client.post(
                reverse("qux_auth:magic_link"),
                {"email": f"n{i}@corp{i}.com", "render_ts": 1},
                REMOTE_ADDR="9.9.9.9",
                **extra(i),
            )

    def test_rotating_xff_does_not_bypass_limit(self):
        self._spam(15, extra=lambda i: {"HTTP_X_FORWARDED_FOR": f"1.2.3.{i}"})
        self.assertEqual(len(mail.outbox), 10)

    def test_rotating_user_agent_does_not_bypass_limit(self):
        self._spam(15, extra=lambda i: {"HTTP_USER_AGENT": f"ua{i}"})
        self.assertEqual(len(mail.outbox), 10)

    @override_settings(QUX_TRUSTED_PROXY_COUNT=1)
    def test_trusted_proxy_separates_real_clients(self):
        self._spam(15, extra=lambda i: {"HTTP_X_FORWARDED_FOR": f"spoof{i}, 1.2.3.{i}"})
        self.assertEqual(len(mail.outbox), 15)


class ClientIpTests(TestCase):
    def ip(self, xff, **kw):
        req = RequestFactory().get("/", HTTP_X_FORWARDED_FOR=xff, REMOTE_ADDR="10.0.0.1")
        with override_settings(**kw):
            return client_ip(req)

    def test_ignored_by_default(self):
        self.assertEqual(self.ip("6.6.6.6"), "10.0.0.1")

    def test_nth_from_right(self):
        self.assertEqual(self.ip("spoof, 1.1.1.1, 2.2.2.2", QUX_TRUSTED_PROXY_COUNT=1), "2.2.2.2")
        self.assertEqual(self.ip("spoof, 1.1.1.1, 2.2.2.2", QUX_TRUSTED_PROXY_COUNT=2), "1.1.1.1")

    def test_short_header_falls_back_to_remote(self):
        self.assertEqual(self.ip("1.1.1.1", QUX_TRUSTED_PROXY_COUNT=2), "10.0.0.1")


@override_settings(USE_MAGIC_LINK=True)
class NewAddressFlowTests(TestCase):
    """#13 4b: no User exists until the emailed link is confirmed."""

    EMAIL = "fresh@corp.example"

    def setUp(self):
        cache.clear()

    def request_link(self, client, email=None):
        mail.outbox.clear()
        client.post(reverse("qux_auth:magic_link"), {"email": email or self.EMAIL, "render_ts": 1})
        m = re.search(r"Sign in: https?://[^/]+(\S+) \(", mail.outbox[0].body)
        return m.group(1)

    def test_request_creates_no_user_but_logs_the_request(self):
        self.request_link(self.client)
        self.assertFalse(User.objects.filter(email=self.EMAIL).exists())
        row = MagicLinkRequest.objects.get(email=self.EMAIL)
        self.assertIsNone(row.consumed_at)
        self.assertIsNone(row.user)

    def test_unconfirmed_requests_stay_pending_and_are_countable(self):
        for i in range(3):
            self.request_link(self.client, f"p{i}@corp.example")
        self.assertEqual(MagicLinkRequest.objects.filter(consumed_at__isnull=True).count(), 3)
        self.assertEqual(User.objects.filter(email__endswith="@corp.example").count(), 0)

    def test_bound_get_creates_user_logs_in_and_marks_consumed(self):
        url = self.request_link(self.client)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 302)
        user = User.objects.get(email=self.EMAIL)
        self.assertTrue(user.is_active)
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))
        row = MagicLinkRequest.objects.get(email=self.EMAIL)
        self.assertIsNotNone(row.consumed_at)
        self.assertEqual(row.user, user)

    def test_other_client_get_creates_nothing(self):
        url = self.request_link(self.client)
        r = Client().get(url)
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.EMAIL, r.content.decode())
        self.assertFalse(User.objects.filter(email=self.EMAIL).exists())

    def test_other_client_post_confirms(self):
        url = self.request_link(self.client)
        other = Client()
        other.post(url)
        self.assertTrue(User.objects.filter(email=self.EMAIL).exists())
        self.assertIn("_auth_user_id", other.session)

    def test_link_is_spent_once_the_account_exists(self):
        url = self.request_link(self.client)
        self.client.get(url)
        self.client.logout()
        for c in (self.client, Client()):
            c.post(url)
            self.assertNotIn("_auth_user_id", c.session)
        self.assertEqual(User.objects.filter(email=self.EMAIL).count(), 1)

    def test_tampered_or_expired_token_is_refused(self):
        bad = reverse("qux_auth:login_link_new_address", kwargs={"token": "garbage"})
        self.client.post(bad)
        self.assertFalse(User.objects.filter(email=self.EMAIL).exists())
        tok = make_new_address_token(self.EMAIL)
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            self.client.post(reverse("qux_auth:login_link_new_address", kwargs={"token": tok}))
        self.assertFalse(User.objects.filter(email=self.EMAIL).exists())

    def test_taken_username_is_neither_suffixed_nor_signed_in_to(self):
        victim_name = "held@corp.example"
        squatter = User.objects.create_user(victim_name, "squatter@x.com", "pw")
        mail.outbox.clear()
        r = self.client.post(reverse("qux_auth:magic_link"), {"email": victim_name, "render_ts": 1})
        self.assertEqual(r.status_code, 200)  # same page as any request
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(MagicLinkRequest.objects.count(), 0)
        self.assertEqual(list(User.objects.filter(username__startswith="held")), [squatter])

    def test_username_taken_after_request_blocks_creation_on_confirm(self):
        url = self.request_link(self.client)
        User.objects.create_user(self.EMAIL, "squatter@x.com", "pw")  # appears afterwards
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(User.objects.filter(username__startswith="fresh").count(), 1)

    def test_existing_user_request_is_logged_and_marked_consumed_on_login(self):
        u = User.objects.create_user("old", "old@corp.example", "pw")
        url = self.request_link(self.client, "old@corp.example")
        self.assertIsNone(MagicLinkRequest.objects.get(email="old@corp.example").consumed_at)
        self.client.get(url)
        row = MagicLinkRequest.objects.get(email="old@corp.example")
        self.assertIsNotNone(row.consumed_at)
        self.assertEqual(row.user, u)

    def test_new_route_is_not_shadowed_by_pk_route(self):
        match = resolve(reverse("qux_auth:login_link_new_address", kwargs={"token": "abc"}))
        self.assertEqual(match.url_name, "login_link_new_address")


class PurgeCommandTests(TestCase):
    def test_purges_only_old_rows(self):
        old = MagicLinkRequest.objects.create(email="o@x.com")
        MagicLinkRequest.objects.create(email="n@x.com")
        MagicLinkRequest.objects.filter(pk=old.pk).update(
            dtm_created=timezone.now() - timedelta(days=100)
        )
        call_command("purge_magic_link_requests", "--days", "90", stdout=StringIO())
        self.assertEqual(
            list(MagicLinkRequest.objects.values_list("email", flat=True)), ["n@x.com"]
        )


@override_settings(USE_MAGIC_LINK=True)
class RequestViewEdgeTests(TestCase):
    """Review follow-ups: email case, ambiguity, send failure, next, log forging."""

    def setUp(self):
        cache.clear()

    def post(self, email, query=""):
        mail.outbox.clear()
        return self.client.post(
            reverse("qux_auth:magic_link") + query, {"email": email, "render_ts": 1}
        )

    def test_mixed_case_stored_email_gets_the_existing_account_link_not_a_second_user(self):
        u = User.objects.create_user("alice", "Alice@Corp.example", "pw")
        self.post("alice@corp.example")
        self.assertIn(
            f"/login/link/{urlsafe_base64_encode(force_bytes(u.pk))}/", mail.outbox[0].body
        )
        self.assertEqual(User.objects.filter(email__iexact="alice@corp.example").count(), 1)

    def test_two_accounts_for_one_address_refuse_instead_of_guessing(self):
        User.objects.create_user("a1", "dup@corp.example", "pw")
        User.objects.create_user("a2", "Dup@corp.example", "pw")
        r = self.post("dup@corp.example")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(MagicLinkRequest.objects.count(), 0)

    def test_confirm_does_not_duplicate_a_mixed_case_account(self):
        User.objects.create_user("bob", "Bob@Corp.example", "pw")
        url = reverse(
            "qux_auth:login_link_new_address",
            kwargs={"token": make_new_address_token("bob@corp.example")},
        )
        self.client.post(url)
        self.assertEqual(User.objects.filter(email__iexact="bob@corp.example").count(), 1)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_failed_send_leaves_no_pending_row(self):
        self.client.raise_request_exception = False
        with patch("qux.auth.views.appviews.send_mail", side_effect=OSError("smtp down")):
            r = self.post("nosend@corp.example")
        self.assertEqual(r.status_code, 500)
        self.assertEqual(MagicLinkRequest.objects.count(), 0)

    def test_offsite_next_is_not_put_in_the_emailed_link(self):
        self.post("nx@corp.example", "?next=https://evil.example")
        self.assertNotIn("evil.example", mail.outbox[0].body)
        self.assertNotIn("next=", mail.outbox[0].body)

    def test_same_site_next_is_put_in_the_emailed_link(self):
        self.post("ok@corp.example", "?next=/o/authorize/")
        self.assertIn("next=%2Fo%2Fauthorize%2F", mail.outbox[0].body)

    def test_newline_in_next_cannot_forge_a_log_line(self):
        u = User.objects.create_user("lg", "lg@corp.example", "pw")
        with self.assertLogs("qux", level="INFO") as logs:
            self.client.get(link(u, "bad-token") + "?next=/x%0AFORGED%20line")
        self.assertTrue(all("\n" not in m for m in logs.output))
        self.assertTrue(any("magic_link_login" in m for m in logs.output))


class SafeNextOnGetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            username="gn", email="gn@x.com", first_name="A", last_name="B"
        )
        self.client.force_login(self.user)

    def test_complete_profile_get_offsite_next(self):
        r = self.client.get(reverse("qux_auth:update_profile") + "?next=https://evil.example")
        self.assertNotIn("evil.example", r.get("Location", ""))

    def test_set_password_get_offsite_next(self):
        self.user.set_password("pw12345!x")
        self.user.save()
        self.client.force_login(self.user)
        r = self.client.get(reverse("qux_auth:set_password") + "?next=//evil.example")
        self.assertNotIn("evil.example", r.get("Location", ""))


@override_settings(USE_MAGIC_LINK=True)
class RequestMetadataTests(TestCase):
    """The log records where a request came from and where it was confirmed."""

    EMAIL = "meta@corp.example"

    def setUp(self):
        cache.clear()

    def request_link(self, client=None, **extra):
        mail.outbox.clear()
        (client or self.client).post(
            reverse("qux_auth:magic_link"), {"email": self.EMAIL, "render_ts": 1}, **extra
        )
        return re.search(r"Sign in: https?://[^/]+(\S+) \(", mail.outbox[0].body).group(1)

    def test_request_records_address_and_user_agent(self):
        self.request_link(REMOTE_ADDR="203.0.113.7", HTTP_USER_AGENT="Probe/1.0")
        row = MagicLinkRequest.objects.get(email=self.EMAIL)
        self.assertEqual(row.requested_from_ip, "203.0.113.7")
        self.assertEqual(row.requested_from_user_agent, "Probe/1.0")
        self.assertIsNone(row.consumed_from_ip)

    def test_long_user_agent_is_truncated_not_rejected(self):
        self.request_link(HTTP_USER_AGENT="x" * 5000)
        self.assertEqual(len(MagicLinkRequest.objects.get().requested_from_user_agent), 255)

    def test_confirming_from_another_address_records_both(self):
        url = self.request_link(REMOTE_ADDR="203.0.113.7")
        Client().post(url, REMOTE_ADDR="198.51.100.9")
        row = MagicLinkRequest.objects.get(email=self.EMAIL)
        self.assertEqual(row.requested_from_ip, "203.0.113.7")
        self.assertEqual(row.consumed_from_ip, "198.51.100.9")
        self.assertIsNotNone(row.consumed_at)

    def test_ipv6_is_stored(self):
        self.request_link(REMOTE_ADDR="2001:db8::1")
        self.assertEqual(MagicLinkRequest.objects.get().requested_from_ip, "2001:db8::1")

    @override_settings(QUX_TRUSTED_PROXY_COUNT=1)
    def test_trusted_proxy_address_is_what_is_stored(self):
        self.request_link(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="spoof, 203.0.113.7")
        self.assertEqual(MagicLinkRequest.objects.get().requested_from_ip, "203.0.113.7")

    @override_settings(QUX_TRUSTED_PROXY_COUNT=1)
    def test_unparseable_forwarded_address_is_not_stored_and_does_not_fail_the_request(self):
        for bad in ("unknown", "203.0.113.7:8080", ""):
            MagicLinkRequest.objects.all().delete()
            cache.clear()
            self.request_link(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR=f"x, {bad}")
            self.assertIsNone(MagicLinkRequest.objects.get().requested_from_ip, bad)


class PurgeGuardTests(TestCase):
    def test_refuses_a_period_shorter_than_the_link_lifetime(self):
        MagicLinkRequest.objects.create(email="live@x.com")
        with override_settings(PASSWORD_RESET_TIMEOUT=3 * 24 * 3600):
            with self.assertRaises(CommandError):
                call_command("purge_magic_link_requests", "--days", "1", stdout=StringIO())
        self.assertEqual(MagicLinkRequest.objects.count(), 1)

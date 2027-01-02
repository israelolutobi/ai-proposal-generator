"""Mocked tests for optional LinkedIn OpenID Connect identity import.

No live LinkedIn or OpenAI requests. The standard OIDC product provides
limited identity details, not CV/job history or skills.
"""
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from proposal_ai.models import ConnectedProfile, FreelancerProfile, WorkExperience
from proposal_ai.profile_connections import selected_profile_context


@override_settings(
    PROFILE_CONNECTIONS_ENABLED=True,
    LINKEDIN_CONNECTIONS_ENABLED=True,
    LINKEDIN_CLIENT_ID="linked-test-client",
    LINKEDIN_CLIENT_SECRET="linked-test-secret",
)
class LinkedInConnectionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="linked-test-user", password="test-password"
        )
        self.client.force_login(self.user)

    def _start(self):
        response = self.client.get(
            reverse("profile_connection_start", args=["linkedin"]), secure=True
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("https://www.linkedin.com/oauth/v2/authorization"))
        params = parse_qs(urlsplit(response.url).query)
        return params

    def _complete(self, *, subject="member-001", display="Sample Professional"):
        params = self._start()
        with (
            patch("proposal_ai.profile_connections.requests.post") as exchange,
            patch("proposal_ai.profile_connections.requests.get") as userinfo,
        ):
            exchange.return_value = Mock()
            exchange.return_value.json.return_value = {
                "access_token": "never-persist-access-token",
                "id_token": "never-persist-id-token",
            }
            userinfo.return_value = Mock()
            userinfo.return_value.json.return_value = {
                "sub": subject, "name": display,
                "email": "never-save@example.com",
                "picture": "https://example.org/private-photo",
                "given_name": "Sample", "family_name": "Professional",
            }
            result = self.client.get(
                reverse("profile_connection_callback", args=["linkedin"]),
                {"state": params["state"][0], "code": "one-use-code"},
                secure=True,
            )
        return result, exchange, userinfo

    def test_disabled_by_default_for_new_and_previously_imported_profiles(self):
        source = ConnectedProfile.objects.create(
            user=self.user, provider="linkedin",
            provider_user_id="previous-member", display_name="Previous",
            facts=[{"id": "name", "text": "LinkedIn display name: Previous"}],
            selected_ids=["name"], include_in_proposals=True,
        )
        with override_settings(LINKEDIN_CONNECTIONS_ENABLED=False):
            page = self.client.get(reverse("profile_connections"))
            self.assertContains(page, "Not enabled yet")
            self.assertEqual(
                self.client.get(
                    reverse("profile_connection_start", args=["linkedin"]), secure=True
                ).status_code, 404
            )
            self.assertEqual(
                self.client.get(
                    reverse("profile_connection_callback", args=["linkedin"]), secure=True
                ).status_code, 404
            )
            self.assertNotIn("Previous", selected_profile_context(self.user))
            # Users can still delete imported data even if a connection is paused.
            response = self.client.post(
                reverse("profile_connection_disconnect", args=["linkedin"]),
                {"confirm_disconnect": "delete"}
            )
            self.assertEqual(response.status_code, 302)
            self.assertFalse(ConnectedProfile.objects.filter(pk=source.pk).exists())

    def test_authorization_uses_minimal_scopes_and_https(self):
        params = self._start()
        self.assertEqual(params["scope"], ["openid profile"])
        self.assertNotIn("email", params["scope"][0])
        self.assertEqual(params["response_type"], ["code"])
        self.assertIn("https://testserver/connections/callback/linkedin/", params["redirect_uri"][0])
        self.assertTrue(params["state"][0])
        self.assertNotIn("linked-test-secret", str(params))
        page = self.client.get(reverse("profile_connections"))
        self.assertContains(page, "Connect LinkedIn")
        self.assertNotContains(page, "Coming later")

    @override_settings(ALLOWED_HOSTS=["localhost", "127.0.0.1", "testserver"])
    def test_local_http_works_only_on_loopback_in_development(self):
        with override_settings(APP_ENV="development"):
            local = self.client.get(
                reverse("profile_connection_start", args=["linkedin"]),
                HTTP_HOST="localhost:8000",
            )
            self.assertEqual(local.status_code, 302)
            params = parse_qs(urlsplit(local.url).query)
            self.assertEqual(
                params["redirect_uri"][0],
                "http://localhost:8000/connections/callback/linkedin/",
            )
            with (
                patch("proposal_ai.profile_connections.requests.post") as exchange,
                patch("proposal_ai.profile_connections.requests.get") as fetch,
            ):
                exchange.return_value = Mock()
                exchange.return_value.json.return_value = {"access_token": "test-access-token"}
                fetch.return_value = Mock()
                fetch.return_value.json.return_value = {
                    "sub": "test-member", "name": "Local Developer"
                }
                cb = self.client.get(
                    reverse("profile_connection_callback", args=["linkedin"]),
                    {"state": params["state"][0], "code": "test-local-code"},
                    HTTP_HOST="localhost:8000",
                )
            self.assertEqual(cb.status_code, 302)
            self.assertEqual(
                ConnectedProfile.objects.get(user=self.user, provider="linkedin").display_name,
                "Local Developer",
            )
        with override_settings(APP_ENV="production"):
            denied = self.client.get(
                reverse("profile_connection_start", args=["linkedin"]),
                HTTP_HOST="localhost:8000",
            )
            self.assertRedirects(
                denied, reverse("profile_connection_linkedin_setup"),
                fetch_redirect_response=False,
            )

    def test_insecure_callback_is_not_started_and_setup_has_no_secret(self):
        start = self.client.get(reverse("profile_connection_start", args=["linkedin"]))
        self.assertRedirects(start, reverse("profile_connection_linkedin_setup"))
        self.assertNotIn("profile_oauth_state", self.client.session)
        page = self.client.get(reverse("profile_connection_linkedin_setup"))
        self.assertContains(page, "HTTPS")
        self.assertContains(page, "LINKEDIN_CONNECTIONS_ENABLED=True")
        self.assertNotContains(page, "linked-test-secret")

    @override_settings(LINKEDIN_CLIENT_ID="", LINKEDIN_CLIENT_SECRET="")
    def test_unconfigured_connection_opens_setup(self):
        response = self.client.get(
            reverse("profile_connection_start", args=["linkedin"]), secure=True,
        )
        self.assertRedirects(
            response, reverse("profile_connection_linkedin_setup"),
            fetch_redirect_response=False,
        )

    def test_complete_import_only_name_after_explicit_review(self):
        response, exchange, userinfo = self._complete()
        self.assertRedirects(response, reverse("profile_connection_review", args=["linkedin"]))
        token_form = exchange.call_args.kwargs["data"]
        self.assertEqual(token_form["redirect_uri"], "https://testserver/connections/callback/linkedin/")
        self.assertEqual(token_form["grant_type"], "authorization_code")
        self.assertEqual(userinfo.call_args.args[0], "https://api.linkedin.com/v2/userinfo")
        source = ConnectedProfile.objects.get(user=self.user, provider="linkedin")
        self.assertEqual(source.provider_user_id, "member-001")
        self.assertEqual(source.display_name, "Sample Professional")
        self.assertEqual(len(source.facts), 1)
        self.assertEqual(source.facts[0]["text"], "LinkedIn display name: Sample Professional")
        self.assertFalse(source.include_in_proposals)
        self.assertEqual(source.selected_ids, [])
        self.assertNotIn("never-save@example.com", str(source.__dict__))
        self.assertNotIn("never-persist-access-token", str(source.__dict__))
        self.assertNotIn("never-persist-id-token", str(source.__dict__))
        self.assertNotIn("private-photo", str(source.__dict__))
        review = self.client.get(reverse("profile_connection_review", args=["linkedin"]))
        self.assertContains(review, "LinkedIn display name")
        self.assertContains(review, "does not share employment history")
        self.assertNotContains(review, "never-save@example.com")
        self.assertRedirects(
            self.client.post(
                reverse("profile_connection_review", args=["linkedin"]),
                {"selected_facts": ["name"]},
            ),
            reverse("profile_library")
        )
        source.refresh_from_db()
        self.assertTrue(source.include_in_proposals)
        self.assertEqual(source.selected_ids, ["name"])
        self.assertIn("LinkedIn display name: Sample Professional",
                      selected_profile_context(self.user))
        library = self.client.get(reverse("profile_library"))
        self.assertContains(library, "LinkedIn display name")

    def test_invalid_state_and_replay_cannot_exchange_token(self):
        params = self._start()
        url = reverse("profile_connection_callback", args=["linkedin"])
        with patch("proposal_ai.profile_connections.requests.post") as exchange:
            rejected = self.client.get(
                url, {"state": "forged", "code": "fake-code"}, secure=True
            )
            self.assertRedirects(rejected, reverse("profile_connections"))
            exchange.assert_not_called()
            replay = self.client.get(
                url, {"state": params["state"][0], "code": "fake-code"}, secure=True
            )
            self.assertRedirects(replay, reverse("profile_connections"))
            exchange.assert_not_called()
        self.assertFalse(ConnectedProfile.objects.filter(provider="linkedin").exists())

    def test_changed_account_or_name_requires_fresh_consent(self):
        self._complete(subject="member-001", display="Sample Professional")
        self.client.post(reverse("profile_connection_review", args=["linkedin"]),
                         {"selected_facts": ["name"]})
        first = ConnectedProfile.objects.get(user=self.user, provider="linkedin")
        self.assertTrue(first.include_in_proposals)
        self._complete(subject="member-001", display="Updated Name")
        first.refresh_from_db()
        self.assertFalse(first.include_in_proposals)
        self.assertEqual(first.selected_ids, [])
        self.client.post(reverse("profile_connection_review", args=["linkedin"]),
                         {"selected_facts": ["name"]})
        self._complete(subject="another-member", display="Another Professional")
        first.refresh_from_db()
        self.assertEqual(first.provider_user_id, "another-member")
        self.assertFalse(first.include_in_proposals)

    def test_user_cannot_review_other_persons_linked_account(self):
        other = get_user_model().objects.create_user(username="other-linked")
        ConnectedProfile.objects.create(
            user=other, provider="linkedin", provider_user_id="someone",
            display_name="Not This User",
            facts=[{"id": "name", "text": "LinkedIn display name: Not This User"}],
        )
        self.assertEqual(
            self.client.get(reverse("profile_connection_review", args=["linkedin"])).status_code,
            404,
        )
        self.assertNotContains(self.client.get(reverse("profile_library")), "Not This User")

    def test_disconnect_preserves_manually_entered_experience(self):
        FreelancerProfile.objects.create(user=self.user, professional_title="Developer")
        WorkExperience.objects.create(
            user=self.user, job_title="Independent contract",
            tasks="Backend development",
        )
        self._complete()
        self.client.post(reverse("profile_connection_review", args=["linkedin"]),
                         {"selected_facts": ["name"]})
        url = reverse("profile_connection_disconnect", args=["linkedin"])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url, {}), reverse("profile_connections"))
        self.assertTrue(ConnectedProfile.objects.filter(user=self.user, provider="linkedin").exists())
        self.assertRedirects(self.client.post(url, {"confirm_disconnect": "delete"}),
                             reverse("profile_connections"))
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user, provider="linkedin").exists())
        self.assertTrue(WorkExperience.objects.filter(user=self.user, job_title="Independent contract").exists())
        self.assertTrue(FreelancerProfile.objects.filter(user=self.user).exists())

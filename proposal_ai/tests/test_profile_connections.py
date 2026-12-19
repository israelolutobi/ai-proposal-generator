from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from proposal_ai.models import ConnectedProfile, FreelancerProfile
from proposal_ai.profile_connections import selected_profile_context

@override_settings(PROFILE_CONNECTIONS_ENABLED=True,
                   GITHUB_OAUTH_CLIENT_ID="test-client",
                   GITHUB_OAUTH_CLIENT_SECRET="test-secret")
class ConnectedProfileTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="tester", password="test-pass")
        self.client.force_login(self.user)

    def test_optional_and_upwork_disabled(self):
        res = self.client.get(reverse("profile_connections"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "awaiting Upwork approval")
        self.assertEqual(selected_profile_context(self.user), "")

    def test_connection_link_returns_to_connections_after_login(self):
        self.client.logout()
        self.assertEqual(
            self.client.get(reverse("profile_connections")).status_code, 302,
        )
        login_url = reverse("login") + "?next=" + reverse("profile_connections")
        page = self.client.get(login_url)
        self.assertContains(page, 'name="next"')
        result = self.client.post(reverse("login"), {
            "username": "tester", "password": "test-pass",
            "next": reverse("profile_connections"),
        })
        self.assertRedirects(result, reverse("profile_connections"))

    def test_invalid_oauth_state_cannot_import(self):
        response = self.client.get(reverse("profile_connection_callback", args=["github"]),
                                   {"code": "bogus", "state": "bad"})
        self.assertRedirects(response, reverse("profile_connections"))
        self.assertFalse(ConnectedProfile.objects.exists())

    @patch("proposal_ai.profile_connections.requests.get")
    @patch("proposal_ai.profile_connections.requests.post")
    def test_import_needs_manual_review_and_does_not_keep_tokens(self, post, get):
        token_response = Mock()
        token_response.json.return_value = {"access_token": "test-token-never-save"}
        post.return_value = token_response
        user_response = Mock()
        user_response.json.return_value = {"id": 42, "login": "someone",
                                           "name": "Developer", "bio": "Builds Django APIs"}
        repos_response = Mock()
        repos_response.json.return_value = [
            {"private": False, "full_name": "someone/open", "language": "Python",
             "description": "Example API"},
            {"private": True, "full_name": "someone/secret", "language": "Python"},
        ]
        get.side_effect = [user_response, repos_response]
        start = self.client.get(reverse("profile_connection_start", args=["github"]))
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        callback = self.client.get(reverse("profile_connection_callback", args=["github"]),
                                   {"state": state, "code": "test-code"})
        self.assertRedirects(callback, reverse("profile_connection_review", args=["github"]))
        profile = ConnectedProfile.objects.get(user=self.user)
        self.assertFalse(profile.include_in_proposals)
        self.assertNotIn("test-token-never-save", str(profile.__dict__))
        self.assertNotIn("someone/secret", str(profile.facts))
        self.assertEqual(selected_profile_context(self.user), "")
        self.client.post(reverse("profile_connection_review", args=["github"]),
                         {"selected_facts": ["bio"], "allow_proposals": "on"})
        profile.refresh_from_db()
        self.assertTrue(profile.include_in_proposals)
        self.assertIn("Django APIs", selected_profile_context(self.user))
        self.assertTrue(FreelancerProfile.objects.filter(user=self.user).exists())
        self.assertNotIn("someone/open", selected_profile_context(self.user))

    def test_cross_user_read_denied_and_disconnect_post_only(self):
        other = get_user_model().objects.create_user(username="other", password="test-pass")
        ConnectedProfile.objects.create(user=other, provider="github", provider_user_id="9",
                                        display_name="Other")
        self.assertEqual(self.client.get(reverse("profile_connection_review", args=["github"])).status_code, 404)
        url = reverse("profile_connection_disconnect", args=["github"])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.assertTrue(ConnectedProfile.objects.filter(user=other).exists())

    @override_settings(PROFILE_CONNECTIONS_ENABLED=False)
    def test_disabled_flag_blocks_connections(self):
        self.assertEqual(self.client.get(reverse("profile_connections")).status_code, 404)

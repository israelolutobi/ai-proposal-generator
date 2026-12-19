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

    def test_review_all_combines_multiple_consented_sources(self):
        github = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="11", display_name="Dev",
            facts=[{"id":"repo","text":"Public Python Django project"}, {"id":"bio","text":"Unrelated bio"}],
        )
        linkedin = ConnectedProfile.objects.create(
            user=self.user, provider="linkedin", provider_user_id="12", display_name="Member",
            facts=[{"id":"name","text":"LinkedIn member display name: Ada"}],
        )
        page = self.client.get(reverse("profile_connections_review_all"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Public Python Django project")
        self.assertContains(page, "LinkedIn member display name: Ada")
        response = self.client.post(reverse("profile_connections_review_all"), {
            "selected_github": ["repo"], "enable_github": "on",
            "selected_linkedin": ["name"], "enable_linkedin": "on",
        })
        self.assertRedirects(response, reverse("profile_connections"))
        github.refresh_from_db()
        linkedin.refresh_from_db()
        self.assertTrue(github.include_in_proposals)
        self.assertTrue(linkedin.include_in_proposals)
        self.assertTrue(FreelancerProfile.objects.filter(user=self.user).exists())
        context = selected_profile_context(self.user)
        self.assertIn("Public Python Django project", context)
        self.assertIn("LinkedIn member display name", context)
        self.assertNotIn("Unrelated bio", context)
        self.client.post(reverse("profile_connections_review_all"), {
            "selected_github": ["repo"], "enable_github": "on",
        })
        linkedin.refresh_from_db()
        self.assertFalse(linkedin.include_in_proposals)
        self.assertNotIn("LinkedIn member display name", selected_profile_context(self.user))

    def test_combined_review_rejects_invalid_fact_without_partial_changes(self):
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="11",
            display_name="Dev", facts=[{"id":"real","text":"Verified as imported only"}],
            selected_ids=["real"], include_in_proposals=True,
        )
        response = self.client.post(reverse("profile_connections_review_all"), {
            "selected_github": ["invented"], "enable_github": "on",
        })
        self.assertRedirects(response, reverse("profile_connections_review_all"))
        source.refresh_from_db()
        self.assertEqual(source.selected_ids, ["real"])
        self.assertTrue(source.include_in_proposals)

    def test_connected_facts_disabled_by_feature_flag(self):
        ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="11",
            display_name="Dev", facts=[{"id":"bio","text":"Django"}],
            selected_ids=["bio"], include_in_proposals=True,
        )
        self.assertIn("Django", selected_profile_context(self.user))
        with override_settings(PROFILE_CONNECTIONS_ENABLED=False):
            self.assertEqual(selected_profile_context(self.user), "")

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

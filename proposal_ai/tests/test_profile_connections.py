from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from proposal_ai.models import ConnectedProfile, FreelancerProfile, JobPost, WorkExperience
from proposal_ai.forms import ProposalGenerationForm
from proposal_ai.profile_connections import pkce_challenge, public_github_facts, selected_profile_context, selected_profile_evidence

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

    @override_settings(GITHUB_OAUTH_CLIENT_ID="", GITHUB_OAUTH_CLIENT_SECRET="")
    def test_github_setup_is_clickable_when_not_configured(self):
        page = self.client.get(reverse("profile_connections"))
        # Developer setup must NOT appear in customer onboarding.
        self.assertNotContains(page, reverse("profile_connection_github_setup"))
        self.assertContains(page, "Developer configuration pending")
        self.assertContains(page, "Connection is not configured in this environment yet.")
        self.assertContains(page, "LinkedIn")
        self.assertContains(page, "Not enabled yet")
        self.assertContains(page, 'data-pq-source="upwork"')
        self.assertContains(page, "disabled")
        start = self.client.get(reverse("profile_connection_start", args=["github"]))
        self.assertRedirects(start, reverse("profile_connection_github_setup"))
        response = self.client.get(reverse("profile_connection_github_setup"), secure=True,
                                   HTTP_HOST="localhost:8000")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "https://localhost:8000/connections/callback/github/")
        self.assertNotContains(response, "test-secret")

    def test_github_start_uses_pkce_and_callback_is_one_time(self):
        start = self.client.get(reverse("profile_connection_start", args=["github"]))
        args = parse_qs(urlsplit(start.url).query)
        self.assertEqual(args["code_challenge_method"], ["S256"])
        self.assertEqual(args["code_challenge"], [
            pkce_challenge(self.client.session["profile_oauth_state"]["verifier"])
        ])
        with patch("proposal_ai.profile_connections.requests.post") as token:
            self.client.get(reverse("profile_connection_callback", args=["github"]), {
                "state": "bad", "code": "unexpected"
            })
            self.assertNotIn("profile_oauth_state", self.client.session)
            self.assertFalse(token.called)

    def test_profile_library_preserves_manual_and_imported_information(self):
        FreelancerProfile.objects.create(user=self.user, professional_title="Python freelancer",
                                         profile_summary="API backend development")
        WorkExperience.objects.create(user=self.user, job_title="Sample project",
                                      tasks="Built an internal API")
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="10",
            display_name="Coder", facts=[
                {"id":"one","text":"First public repository"},
                {"id":"two","text":"Second public repository"},
            ])
        url = reverse("profile_library")
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "My Profile Library")
        self.assertContains(page, "Sample project")
        self.assertContains(page, "First public repository")
        self.assertContains(page, "Choose all from GitHub")
        saved = self.client.post(url, {
            "selected_github": ["one", "two"],
        })
        self.assertRedirects(saved, url)
        source.refresh_from_db()
        self.assertTrue(source.include_in_proposals)
        self.assertEqual(source.selected_ids, ["one", "two"])
        self.assertIn("Second public repository", selected_profile_context(self.user))
        self.assertTrue(WorkExperience.objects.filter(user=self.user, job_title="Sample project").exists())

    def test_profile_library_is_isolated_from_other_users(self):
        other = get_user_model().objects.create_user(username="other-library", password="test-pass")
        ConnectedProfile.objects.create(user=other, provider="github", provider_user_id="99",
                                        display_name="Hidden person",
                                        facts=[{"id":"secret","text":"Never public data"}],
                                        selected_ids=["secret"], include_in_proposals=True)
        page=self.client.get(reverse("profile_library"))
        self.assertNotContains(page, "Never public data")
        self.client.post(reverse("profile_library"), {"selected_github":["secret"], "enable_github":"on"})
        source = ConnectedProfile.objects.get(user=other)
        self.assertEqual(source.selected_ids, ["secret"])
        self.assertTrue(source.include_in_proposals)

    def test_manual_experience_pages_link_back_to_library(self):
        form = self.client.get(reverse("add_work_experience"))
        self.assertContains(form, reverse("profile_library"))
        list_page = self.client.get(reverse("my_experiences"))
        self.assertContains(list_page, reverse("profile_library"))

    def test_manual_editor_does_not_embed_external_connections(self):
        page = self.client.get(reverse("create_freelancer_profile"))
        self.assertContains(page, 'id="pq-profile-form"')
        self.assertContains(page, "Back to Profile Library")
        self.assertNotContains(page, 'data-pq-source-picker')
        self.assertNotContains(page, "Connect GitHub")
        sources = self.client.get(reverse("profile_connections"))
        self.assertContains(sources, "Connected accounts")
        self.assertContains(sources, "LinkedIn")
        self.assertContains(sources, 'data-pq-source="upwork"')
        self.assertNotContains(sources, 'data-pq-source="manual"')

    def test_github_picker_goes_directly_to_authorisation_when_ready(self):
        page = self.client.get(reverse("profile_connections"))
        self.assertContains(page, 'data-pq-github-popup')
        self.assertContains(page, "GitHub")
        self.assertNotContains(page, "Developer configuration pending")

    def test_source_toggle_requires_imported_and_reviewed_facts(self):
        url = reverse("profile_connection_toggle", args=["github"])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 404)
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="2",
            display_name="Test", facts=[{"id":"bio","text":"Python"}],
        )
        self.assertRedirects(self.client.post(url, {"enabled": "on"}),
                             reverse("profile_connection_review", args=["github"]))
        source.refresh_from_db()
        self.assertFalse(source.include_in_proposals)
        source.selected_ids = ["bio"]
        source.save(update_fields=["selected_ids"])
        self.assertRedirects(self.client.post(url, {"enabled": "on"}),
                             reverse("profile_connections"))
        source.refresh_from_db()
        self.assertTrue(source.include_in_proposals)
        self.assertRedirects(self.client.post(url), reverse("profile_connections"))
        source.refresh_from_db()
        self.assertFalse(source.include_in_proposals)
        self.assertEqual(source.selected_ids, ["bio"])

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
        args = parse_qs(urlsplit(start.url).query)
        state = args["state"][0]
        self.assertEqual(args["code_challenge_method"], ["S256"])
        session_state = self.client.session["profile_oauth_state"]
        self.assertEqual(args["code_challenge"], [pkce_challenge(session_state["verifier"])])
        callback = self.client.get(reverse("profile_connection_callback", args=["github"]),
                                   {"state": state, "code": "test-code"})
        self.assertRedirects(callback, reverse("profile_connection_review", args=["github"]))
        self.assertIn("code_verifier", post.call_args.kwargs["data"])
        self.assertEqual(get.call_args_list[1].args[0], "https://api.github.com/users/someone/repos")
        self.assertNotIn("repo", args.get("scope", [""])[0].split())
        self.assertNotIn("profile_oauth_state", self.client.session)
        profile = ConnectedProfile.objects.get(user=self.user)
        self.assertFalse(profile.include_in_proposals)
        self.assertNotIn("test-token-never-save", str(profile.__dict__))
        self.assertNotIn("someone/secret", str(profile.facts))
        self.assertEqual(selected_profile_context(self.user), "")
        self.client.post(reverse("profile_connection_review", args=["github"]),
                         {"selected_facts": ["bio"]})
        profile.refresh_from_db()
        self.assertTrue(profile.include_in_proposals)
        self.assertIn("Django APIs", selected_profile_context(self.user))
        self.assertTrue(FreelancerProfile.objects.filter(user=self.user).exists())
        self.assertNotIn("someone/open", selected_profile_context(self.user))

    def test_github_fact_ids_stable_when_repository_order_changes(self):
        repo_a = {"id": 100, "private": False, "full_name": "owner/alpha",
                  "language": "Python", "description": "API"}
        repo_b = {"id": 200, "private": False, "full_name": "owner/beta",
                  "language": "Python", "description": "CLI"}
        first = public_github_facts({"id": 42, "bio": "Python"}, [repo_a, repo_b])
        second = public_github_facts({"id": 42, "bio": "Python"}, [repo_b, repo_a])
        self.assertEqual({x["id"] for x in first}, {x["id"] for x in second})
        self.assertIn("repo:100", {x["id"] for x in first})

    @patch("proposal_ai.profile_connections.requests.get")
    @patch("proposal_ai.profile_connections.requests.post")
    def test_refresh_preserves_approval_only_for_same_github_account(self, post, get):
        profile = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="42",
            display_name="Owner",
            facts=[{"id": "bio", "text": "GitHub self-described biography: Updated biography"}],
            selected_ids=["bio"], include_in_proposals=True,
        )
        post.return_value = Mock(json=Mock(return_value={"access_token": "temporary"}))
        def api_response(user_id):
            return [
                Mock(json=Mock(return_value={"id": user_id, "login": "owner",
                                             "name": "Owner", "bio": "Updated biography"})),
                Mock(json=Mock(return_value=[
                    {"id": 800, "private": False, "full_name": "owner/new",
                     "language": "Python", "description": "New project"},
                ])),
            ]
        get.side_effect = api_response(42)
        start = self.client.get(reverse("profile_connection_start", args=["github"]))
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        self.client.get(reverse("profile_connection_callback", args=["github"]),
                        {"state": state, "code": "token-a"})
        profile.refresh_from_db()
        self.assertEqual(profile.selected_ids, ["bio"])
        self.assertTrue(profile.include_in_proposals)
        self.assertNotIn("New project", selected_profile_context(self.user))
        # A change in the imported biography must revoke that individual
        # selection instead of silently approving modified third-party text.
        get.side_effect = [
            Mock(json=Mock(return_value={"id": 42, "login": "owner",
                                         "name": "Owner", "bio": "Changed again"})),
            Mock(json=Mock(return_value=[])),
        ]
        start = self.client.get(reverse("profile_connection_start", args=["github"]))
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        self.client.get(reverse("profile_connection_callback", args=["github"]),
                        {"state": state, "code": "token-b"})
        profile.refresh_from_db()
        self.assertEqual(profile.selected_ids, [])
        self.assertFalse(profile.include_in_proposals)
        get.side_effect = api_response(999)
        start = self.client.get(reverse("profile_connection_start", args=["github"]))
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        self.client.get(reverse("profile_connection_callback", args=["github"]),
                        {"state": state, "code": "token-b"})
        profile.refresh_from_db()
        self.assertEqual(profile.provider_user_id, "999")
        self.assertFalse(profile.include_in_proposals)
        self.assertEqual(profile.selected_ids, [])

    @override_settings(LINKEDIN_CONNECTIONS_ENABLED=True)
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
            "selected_github": ["repo"],
            "selected_linkedin": ["name"],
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
            "selected_github": ["repo"],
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

    def test_confirm_job_previews_combined_approved_context(self):
        FreelancerProfile.objects.create(user=self.user, professional_title="Backend Freelancer")
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="8",
            display_name="Tester",
            facts=[{"id": "bio", "text": "Python Django backend developer"}],
            selected_ids=["bio"], include_in_proposals=True,
        )
        job = JobPost.objects.create(user=self.user, platform="Upwork",
                                     job_title="Django REST API",
                                     job_description="Develop a Django REST API.")
        url = reverse("confirm_job_features", args=[job.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Python Django backend developer")
        self.assertContains(response, "use_connected_facts")
        source.selected_ids = []
        source.include_in_proposals = False
        source.save()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Connected professional information (optional)")

    def test_job_form_connection_consent_is_optional(self):
        profile = FreelancerProfile.objects.create(user=self.user, professional_title="Freelancer")
        job = JobPost.objects.create(user=self.user, job_title="API",
                                     job_description="Build an API.")
        payload = {
            "job_title": "API", "job_description": "Build an API.",
            "experience_selection_submitted": "1",
        }
        opted_out = ProposalGenerationForm(payload, instance=job, user=self.user, profile=profile)
        self.assertTrue(opted_out.is_valid(), opted_out.errors)
        self.assertFalse(opted_out.cleaned_data["use_connected_facts"])
        opted_in = ProposalGenerationForm(
            dict(payload, use_connected_facts="on"), instance=job,
            user=self.user, profile=profile,
        )
        self.assertTrue(opted_in.is_valid(), opted_in.errors)
        self.assertTrue(opted_in.cleaned_data["use_connected_facts"])

    @patch("proposal_ai.profile_connections.requests.get")
    @patch("proposal_ai.profile_connections.requests.post")
    def test_popup_oauth_returns_safe_same_origin_completion(self, post, get):
        post.return_value = Mock(json=Mock(return_value={"access_token": "only-in-memory"}))
        get.side_effect = [
            Mock(json=Mock(return_value={"id": 77, "login": "tester",
                                        "name": "Tester", "bio": "Python"})),
            Mock(json=Mock(return_value=[])),
        ]
        start = self.client.get(reverse("profile_connection_start", args=["github"])+"?popup=1")
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        callback = self.client.get(reverse("profile_connection_callback", args=["github"]),
                                   {"state":state, "code":"valid-test"})
        self.assertEqual(callback.status_code, 200)
        self.assertContains(callback, "proposalq:oauth-complete")
        self.assertNotContains(callback, "only-in-memory")
        source = ConnectedProfile.objects.get(user=self.user)
        self.assertFalse(source.include_in_proposals)
        self.assertEqual(source.selected_ids, [])

    def test_manual_profile_entry_is_available_alongside_connections(self):
        page = self.client.get(reverse("create_freelancer_profile"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Edit your professional title")
        self.assertContains(page, 'id="pq-profile-form"')
        self.assertContains(page, reverse("profile_library"))
        self.assertNotContains(page, "Connect GitHub")

    def test_combined_review_cannot_edit_other_account_imports(self):
        other = get_user_model().objects.create_user(username="external-owner", password="test-pass")
        record = ConnectedProfile.objects.create(
            user=other, provider="linkedin", provider_user_id="other-id",
            display_name="Private Member",
            facts=[{"id": "name", "text": "Do not expose"}],
            selected_ids=["name"], include_in_proposals=True,
        )
        self.client.post(reverse("profile_connections_review_all"), {
            "selected_linkedin": ["name"], "enable_linkedin": "on",
        })
        record.refresh_from_db()
        self.assertTrue(record.include_in_proposals)
        self.assertEqual(record.selected_ids, ["name"])
        page = self.client.get(reverse("profile_connections_review_all"))
        self.assertNotContains(page, "Do not expose")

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

    def test_library_selected_items_need_no_second_permission_checkbox(self):
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="101",
            display_name="Owner", facts=[
                {"id": "repo:1", "kind": "repository", "name": "owner/api",
                 "description": "API service", "language": "Python",
                 "url": "https://github.com/owner/api",
                 "text": "Public repository owner/api; language: Python; description: API service."},
            ],
        )
        url = reverse("profile_library")
        page = self.client.get(url)
        self.assertNotContains(page, 'name="enable_github"')
        self.assertContains(page, "pc-repo-card")
        self.assertContains(page, "View repository")
        self.assertContains(page, 'data-pc-next-page')
        self.client.post(url, {"selected_github": ["repo:1"]})
        source.refresh_from_db()
        self.assertEqual(source.selected_ids, ["repo:1"])
        self.assertTrue(source.include_in_proposals)
        self.assertIn("owner/api", selected_profile_context(self.user))
        self.client.post(url, {})
        source.refresh_from_db()
        self.assertEqual(source.selected_ids, [])
        self.assertFalse(source.include_in_proposals)
        self.assertEqual(selected_profile_context(self.user), "")

    def test_new_github_import_does_not_preselect_anything(self):
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="42",
            display_name="Owner", facts=[
                {"id": "repo:2", "kind": "repository", "name": "owner/new",
                 "description": "", "language": "Python",
                 "url": "https://github.com/owner/new", "text": "New repository"},
            ],
        )
        url = reverse("profile_connection_review", args=["github"])
        page = self.client.get(url)
        self.assertContains(page, 'value="repo:2"')
        self.assertNotContains(page, 'name="allow_proposals"')
        self.assertNotContains(page, 'value="repo:2" checked')
        self.client.post(url, {"selected_facts": ["repo:2"]})
        source.refresh_from_db()
        self.assertTrue(source.include_in_proposals)

    def test_many_public_repositories_are_individual_structured_items(self):
        repos = [
            {"id": n, "private": False, "full_name": "owner/repo-" + str(n),
             "description": "Sample project", "language": "Python"}
            for n in range(1, 152)
        ]
        repos.append({"id": 999, "private": True, "full_name": "owner/private"})
        facts = public_github_facts({"id": 42, "name": "Owner"}, repos)
        repository_facts = [f for f in facts if f.get("kind") == "repository"]
        self.assertEqual(len(repository_facts), 151)
        self.assertEqual(repository_facts[0]["name"], "owner/repo-1")
        self.assertEqual(repository_facts[0]["language"], "Python")
        self.assertEqual(repository_facts[0]["url"], "https://github.com/owner/repo-1")
        self.assertNotIn("owner/private", str(facts))

    @patch("proposal_ai.profile_connections.requests.get")
    @patch("proposal_ai.profile_connections.requests.post")
    def test_github_oauth_fetches_more_than_first_20_repositories(self, post, get):
        post.return_value = Mock(json=Mock(return_value={"access_token": "temporary-token"}))
        page_one = [
            {"id": n, "private": False, "full_name": "owner/repo-" + str(n),
             "language": "Python", "description": "Sample"}
            for n in range(1, 101)
        ]
        page_two = [
            {"id": 101, "private": False, "full_name": "owner/last",
             "language": "Python", "description": "Sample"}
        ]
        get.side_effect = [
            Mock(json=Mock(return_value={"id": 42, "login": "owner", "name": "Owner"})),
            Mock(json=Mock(return_value=page_one)),
            Mock(json=Mock(return_value=page_two)),
        ]
        start = self.client.get(reverse("profile_connection_start", args=["github"]))
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        self.client.get(reverse("profile_connection_callback", args=["github"]),
                        {"state": state, "code": "test"})
        source = ConnectedProfile.objects.get(user=self.user)
        self.assertEqual(len([f for f in source.facts if f.get("kind") == "repository"]), 101)
        self.assertFalse(source.include_in_proposals)
        self.assertEqual(source.selected_ids, [])
        self.assertEqual(get.call_args_list[1].kwargs["params"]["per_page"], 100)
        self.assertEqual(get.call_args_list[2].kwargs["params"]["page"], 2)

    def test_profile_library_has_distinct_manual_actions(self):
        page = self.client.get(reverse("profile_library"))
        self.assertContains(page, "About me")
        self.assertContains(page, "Projects &amp; work experience")
        self.assertContains(page, reverse("create_freelancer_profile"))
        self.assertContains(page, reverse("add_work_experience"))
        self.assertContains(page, "pc-manual-grid")

    def test_dashboard_has_styled_profile_buttons(self):
        FreelancerProfile.objects.create(user=self.user, professional_title="Test Freelancer")
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Your Profile Library")
        self.assertContains(page, 'class="pc-btn pc-btn--outline"')
        self.assertContains(page, reverse("profile_connections"))

    def test_github_library_has_independent_scroll_and_no_repeated_labels(self):
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="88",
            display_name="Sample Coder", facts=[
                {"id": "name", "kind": "profile", "title": "GitHub profile name",
                 "text": "GitHub profile name: Sample Coder"},
                {"id": "bio", "kind": "profile", "title": "GitHub biography",
                 "text": "GitHub self-described biography: Builds Python APIs"},
                {"id": "repo:88", "kind": "repository", "name": "coder/python-api",
                 "description": "Sample backend", "language": "Python",
                 "url": "https://github.com/coder/python-api",
                 "text": "Public repository coder/python-api"},
            ],
        )
        response = self.client.get(reverse("profile_library"))
        self.assertContains(response, 'data-pc-scroll-list')
        self.assertContains(response, 'class="pc-scroll-list"')
        self.assertContains(response, 'data-pc-filter')
        self.assertContains(response, 'data-pc-list-status')
        self.assertContains(response, 'id="pc-library-form"')
        self.assertContains(response, 'pc-repo-kind')
        self.assertContains(response, 'GitHub repository')
        self.assertContains(response, 'class="pc-profile-content"><strong>GitHub profile name</strong><span>Sample Coder</span>', count=1)
        self.assertContains(response, 'class="pc-profile-content"><strong>GitHub self-described biography</strong><span>Builds Python APIs</span>', count=1)
        self.assertNotContains(response, "GitHub biography: GitHub self-described biography:")
        self.assertNotContains(response, "GitHub profile name: GitHub profile name:")
        self.client.post(reverse("profile_library"), {"selected_github": ["repo:88", "bio"]})
        source.refresh_from_db()
        self.assertEqual(source.selected_ids, ["repo:88", "bio"])
        self.assertTrue(source.include_in_proposals)
        again = self.client.get(reverse("profile_library"))
        self.assertContains(again, 'value="repo:88" checked')
        self.assertContains(again, 'value="bio" checked')

    def test_github_single_review_has_scroll_filter_and_clean_labels(self):
        ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="7",
            display_name="Sample", facts=[
                {"id": "bio", "text": "GitHub self-described biography: Builds Django"},
                {"id": "repo:7", "kind": "repository", "name": "coder/django-app",
                 "url": "https://github.com/coder/django-app",
                 "language": "Python", "description": "Web application",
                 "text": "Public repository coder/django-app"},
            ],
        )
        page = self.client.get(reverse("profile_connection_review", args=["github"]))
        self.assertContains(page, 'data-pc-review-list')
        self.assertContains(page, 'data-pc-review-filter')
        self.assertContains(page, 'data-pc-review-item')
        self.assertContains(page, 'GitHub repository')
        self.assertContains(page, 'class="pc-profile-content"><strong>GitHub self-described biography</strong><span>Builds Django</span>', count=1)
        self.assertNotContains(page, 'GitHub self-described biography: GitHub self-described biography:')

    def test_relevance_prioritises_selected_project_matching_job_over_older_repos(self):
        projects = [
            {"id": "repo:1", "kind": "repository", "name": "coder/portfolio",
             "description": "Personal CSS portfolio site", "language": "HTML",
             "url": "https://github.com/coder/portfolio",
             "text": "Public repository coder/portfolio; language: HTML; description: CSS site."},
            {"id": "repo:2", "kind": "repository", "name": "coder/fastapi-task-workflow",
             "description": "FastAPI REST API with PostgreSQL integration and authentication.",
             "language": "Python", "url": "https://github.com/coder/fastapi-task-workflow",
             "text": "Public repository coder/fastapi-task-workflow; language: Python; description: FastAPI REST API with PostgreSQL authentication."},
            {"id": "repo:3", "kind": "repository", "name": "coder/django-project",
             "description": "Django web application", "language": "Python",
             "url": "https://github.com/coder/django-project",
             "text": "Public repository coder/django-project; language: Python; description: Django web application."},
        ]
        ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="1", display_name="Coder",
            facts=projects, selected_ids=["repo:1", "repo:2", "repo:3"],
            include_in_proposals=True,
        )
        job = JobPost.objects.create(user=self.user, job_title="Python FastAPI REST API",
                                     job_description="Build API authentication with PostgreSQL.",
                                     skills_required="FastAPI, PostgreSQL, Python")
        evidence = selected_profile_evidence(self.user, job)
        self.assertEqual([r["name"] for r in evidence["repositories"]],
                         ["coder/fastapi-task-workflow", "coder/django-project"])
        self.assertIn("fastapi-task-workflow", evidence["context"])
        self.assertNotIn("coder/portfolio", evidence["context"])
        self.assertEqual(evidence["context"], selected_profile_context(self.user, job))

    def test_unselected_or_unrelated_projects_never_enter_job_context(self):
        projects = [
            {"id": "repo:1", "kind": "repository", "name": "coder/fastapi",
             "description": "FastAPI Python backend", "language": "Python",
             "text": "Private fact: FastAPI Python backend"},
            {"id": "repo:2", "kind": "repository", "name": "coder/css-site",
             "description": "CSS portfolio", "language": "HTML",
             "text": "Public repository coder/css-site; HTML CSS"},
        ]
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="5", display_name="Coder",
            facts=projects, selected_ids=["repo:2"], include_in_proposals=True,
        )
        job = JobPost.objects.create(user=self.user, job_title="FastAPI backend",
                                     job_description="Python API development.",
                                     skills_required="Python, FastAPI")
        evidence = selected_profile_evidence(self.user, job)
        self.assertEqual(evidence["context"], "")
        self.assertEqual(evidence["repositories"], [])
        source.selected_ids = ["repo:1"]
        source.save(update_fields=["selected_ids"])
        evidence = selected_profile_evidence(self.user, job)
        self.assertEqual([r["name"] for r in evidence["repositories"]], ["coder/fastapi"])
        source.include_in_proposals = False
        source.save(update_fields=["include_in_proposals"])
        self.assertEqual(selected_profile_context(self.user, job), "")

    def test_profile_evidence_is_bounded_for_large_selected_github_account(self):
        facts = [
            {"id": "repo:" + str(n), "kind": "repository",
             "name": "coder/python-fastapi-" + str(n), "language": "Python",
             "description": "Python FastAPI API backend with authentication",
             "text": "Public repository coder/python-fastapi-" + str(n)
                     + "; language: Python; description: " + "API " * 80}
            for n in range(150)
        ]
        ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="50", display_name="Coder",
            facts=facts, selected_ids=[f["id"] for f in facts],
            include_in_proposals=True,
        )
        job = JobPost.objects.create(user=self.user, job_title="FastAPI Python developer",
                                     job_description="REST API", skills_required="FastAPI")
        evidence = selected_profile_evidence(self.user, job)
        self.assertGreater(len(evidence["repositories"]), 0)
        self.assertLess(len(evidence["repositories"]), len(facts))
        self.assertEqual(len(evidence["repositories"]),
                         sum(1 for line in evidence["context"].splitlines()
                             if line.startswith("- [GitHub]")))
        rendered_lines = [line for line in evidence["context"].splitlines()
                          if line.startswith("- [GitHub]")]
        self.assertLessEqual(sum(len(line) + 1 for line in rendered_lines), 1700)

    def test_opportunity_preview_shows_same_ranked_evidence_used_by_generation(self):
        FreelancerProfile.objects.create(user=self.user, professional_title="Freelancer")
        ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="33", display_name="Coder",
            facts=[
                {"id": "repo:1", "kind": "repository", "name": "coder/python-api",
                 "description": "FastAPI backend", "language": "Python",
                 "url": "https://github.com/coder/python-api",
                 "text": "Public repository coder/python-api; language: Python; description: FastAPI backend"},
                {"id": "repo:2", "kind": "repository", "name": "coder/website",
                 "description": "CSS design", "language": "HTML",
                 "url": "https://github.com/coder/website",
                 "text": "Public repository coder/website; language: HTML; description: CSS design"},
            ],
            selected_ids=["repo:1", "repo:2"], include_in_proposals=True,
        )
        job = JobPost.objects.create(user=self.user, job_title="Python FastAPI API",
                                     job_description="FastAPI REST API", skills_required="Python")
        page = self.client.get(reverse("confirm_job_features", args=[job.pk]))
        expected = selected_profile_evidence(self.user, job)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["connected_context_preview"], expected["context"])
        self.assertEqual(page.context["connected_repositories_preview"], expected["repositories"])
        self.assertContains(page, "coder/python-api")
        # All globally approved projects are now visible as manual choices,
        # but only recommended projects appear in the generation context.
        self.assertContains(page, "coder/website")
        self.assertNotIn("coder/website", page.context["connected_context_preview"])
        self.assertContains(page, 'name="use_connected_facts"')
        with override_settings(PROFILE_CONNECTIONS_ENABLED=False):
            self.assertEqual(selected_profile_evidence(self.user, job)["repositories"], [])
            self.assertEqual(selected_profile_evidence(self.user, job)["context"], "")

    def test_library_pagination_hidden_until_more_than_one_page(self):
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="67", display_name="Coder",
            facts=[{"id": "bio", "text": "GitHub self-described biography: Python"}],
        )
        library = self.client.get(reverse("profile_library"))
        self.assertContains(library, 'data-pc-empty')
        self.assertContains(library, 'pagination.hidden = pages <= 1')
        self.assertContains(library, "pc-profile-fact")
        self.assertContains(library, "pc-profile-symbol")
        self.assertContains(library, "data-pc-list-status")
        self.assertContains(library, "Save my Profile Library choices")
        detail = self.client.get(reverse("profile_connection_review", args=["github"]))
        self.assertContains(detail, "pc-profile-fact")
        self.assertContains(detail, 'data-pc-review-empty')

    def test_settings_is_private_and_password_change_is_inside_settings(self):
        page = self.client.get(reverse("account_settings"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Security")
        self.assertContains(page, reverse("password_change"))
        self.assertContains(page, "Back to Dashboard")
        self.assertContains(page, "<h1>Settings</h1>")
        self.assertNotContains(page, "My Experience</a>")
        self.client.logout()
        self.assertEqual(self.client.get(reverse("account_settings")).status_code, 302)
        self.client.login(username="tester", password="test-pass")
        with override_settings(PROFILE_CONNECTIONS_ENABLED=False):
            fallback = self.client.get(reverse("account_settings"))
            self.assertContains(fallback, reverse("create_freelancer_profile"))
            self.assertContains(fallback, "My Experience")
            self.assertNotContains(fallback, 'href="' + reverse("profile_library") + '"')

    def test_github_disconnect_requires_explicit_confirmation_and_keeps_manual_profile(self):
        FreelancerProfile.objects.create(
            user=self.user, professional_title="Backend Developer",
        )
        source = ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="42",
            display_name="Developer", facts=[{"id":"repo:1", "text":"GitHub project"}],
            selected_ids=["repo:1"], include_in_proposals=True,
        )
        url = reverse("profile_connection_disconnect", args=["github"])
        response = self.client.get(reverse("profile_connections"))
        self.assertContains(response, "Disconnect GitHub")
        self.assertContains(response, 'name="confirm_disconnect"')
        self.assertContains(response, "Yes, disconnect and delete imported data")
        self.client.post(url, {})
        self.assertTrue(ConnectedProfile.objects.filter(pk=source.pk).exists())
        self.client.post(url, {"confirm_disconnect": "wrong"})
        self.assertTrue(ConnectedProfile.objects.filter(pk=source.pk).exists())
        self.client.post(url, {"confirm_disconnect": "delete"})
        self.assertFalse(ConnectedProfile.objects.filter(pk=source.pk).exists())
        self.assertEqual(FreelancerProfile.objects.get(user=self.user).professional_title,
                         "Backend Developer")

    def test_dashboard_guidance_example_and_library_no_debug_evidence(self):
        FreelancerProfile.objects.create(
            user=self.user, professional_title="Backend Developer",
        )
        dash = self.client.get(reverse("dashboard"))
        self.assertContains(dash, 'id="pq-try-job-example"')
        self.assertContains(dash, 'type="button" id="pq-try-job-example"')
        self.assertContains(dash, "Python FastAPI Developer for Task Management API")
        self.assertContains(dash, "Nothing is sent until you click Extract Opportunity Details.")
        self.assertContains(dash, 'id="raw_job_text"')
        self.assertContains(dash, 'href="' + reverse("profile_library") + '"')
        library = self.client.get(reverse("profile_library"))
        self.assertContains(library, "Manage all experience")
        self.assertNotContains(library, "Preview currently approved imported facts")

    @patch("proposal_ai.views.build_research_context", return_value=None)
    @patch("proposal_ai.views.ai_control.succeed")
    @patch("proposal_ai.views.ai_control.call_provider")
    @patch("proposal_ai.views.ai_control.admit")
    @patch("proposal_ai.views.services.generate_proposal")
    def test_approved_github_evidence_reaches_generation_adapter_and_opt_out_excludes_it(
        self, mock_generation, mock_admit, mock_dispatch, mock_succeed, _research,
    ):
        """No paid API calls; assert the exact application context passed to the adapter."""
        FreelancerProfile.objects.create(
            user=self.user, professional_title="Backend Developer",
        )
        ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="77",
            display_name="Developer",
            facts=[
                {"id": "repo:api", "kind": "repository", "name": "dev/fastapi-api",
                 "description": "FastAPI REST API authentication service",
                 "language": "Python",
                 "text": "Public repository dev/fastapi-api; language: Python; "
                         "description: FastAPI REST API authentication service."},
                {"id": "repo:site", "kind": "repository", "name": "dev/css-portfolio",
                 "description": "CSS portfolio", "language": "HTML",
                 "text": "Public repository dev/css-portfolio; language: HTML."},
            ], selected_ids=["repo:api", "repo:site"], include_in_proposals=True,
        )
        job = JobPost.objects.create(user=self.user, platform="Upwork",
                                     job_title="Python FastAPI REST API",
                                     job_description="Develop API authentication in FastAPI.",
                                     skills_required="Python, FastAPI")
        mock_admit.return_value = Mock(replay=False, request=Mock())
        mock_dispatch.side_effect = lambda row, fn, **kwargs: fn()
        mock_generation.return_value = Mock(value="Test proposal draft")
        mock_succeed.return_value = Mock(pk=123)
        endpoint = reverse("confirm_job_features", args=[job.pk])
        payload = {
            "job_title": job.job_title,
            "job_description": job.job_description,
            "experience_selection_submitted": "1",
            "generation_mode": "quick",
            "use_connected_facts": "on",
        }
        first = self.client.post(endpoint, payload)
        self.assertEqual(first.status_code, 302, getattr(first, "context", None))
        self.assertTrue(mock_generation.called)
        sent = mock_generation.call_args.args[1]
        self.assertIn("dev/fastapi-api", sent)
        self.assertNotIn("dev/css-portfolio", sent)
        mock_generation.reset_mock()
        second = self.client.post(endpoint, dict(payload, use_connected_facts=""))
        self.assertEqual(second.status_code, 302)
        self.assertTrue(mock_generation.called)
        sent_opt_out = mock_generation.call_args.args[1]
        self.assertNotIn("dev/fastapi-api", sent_opt_out)

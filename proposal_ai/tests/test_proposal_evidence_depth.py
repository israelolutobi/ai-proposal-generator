"""Regression checks for proposal evidence explanation and optional GitHub depth.

All provider calls are mocked. Tests never consume OpenAI API credits.
"""
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from proposal_ai.forms import ProposalGenerationForm
from proposal_ai.models import (
    ConnectedProfile, FreelancerProfile, JobPost, Proposal, ProposalOutcome,
    ProposalUseConfirmation,
)
from proposal_ai.profile_connections import public_repository_details
from proposal_ai.proposal_explanation import build_generation_explanation


class PublicGitHubDepthTests(SimpleTestCase):
    def test_metadata_does_not_make_public_network_requests(self):
        with patch("proposal_ai.profile_connections._github_public_read") as reader:
            result = public_repository_details(
                [{"name": "owner/repo"}], "metadata"
            )
        self.assertEqual(result, {"context": "", "inspected": []})
        reader.assert_not_called()

    def test_readme_and_file_layout_are_opt_in_and_bounded(self):
        def fake(url, *, raw=False):
            if url.endswith("/readme"):
                return "# My FastAPI API\nHandles auth and PostgreSQL."
            if url.endswith("/contents"):
                return json.dumps([{"name": "pyproject.toml", "type": "file"},
                                   {"name": "src", "type": "dir"}])
            return ""
        repos = [{"name": "owner/project-a"}, {"name": "owner/project-b"},
                 {"name": "owner/project-c"}]
        with patch("proposal_ai.profile_connections._github_public_read",
                   side_effect=fake) as reader:
            result = public_repository_details(repos, "technical")
        self.assertEqual(len(result["inspected"]), 2)
        self.assertIn("pyproject.toml", result["context"])
        self.assertIn("My FastAPI API", result["context"])
        self.assertEqual(reader.call_count, 4)
        self.assertLessEqual(len(result["context"]), 3001)

    def test_rejects_untrusted_repository_urls_without_network(self):
        with patch("proposal_ai.profile_connections._github_public_read") as reader:
            result = public_repository_details(
                [{"name": "../private"}, {"name": "host/path/extra"},
                 {"name": "https://evil.example/repo"}], "technical"
            )
        self.assertEqual(result["inspected"], [])
        reader.assert_not_called()

    def test_explanation_flags_unrelated_work_without_claiming_ai_reasoning(self):
        job = SimpleNamespace(skills_required="AutoCAD, land surveying, drafting",
                              job_title="CAD drawings")
        profile = SimpleNamespace(professional_title="Python developer",
                                  profile_summary="Django API specialist")
        evidence = {"context": "", "repositories": []}
        summary = build_generation_explanation(job, profile, [], evidence)
        self.assertTrue(summary["warning"])
        self.assertFalse(summary["manual_matches"])
        self.assertIn("not proof", summary["notice"])
        self.assertEqual(summary["repository_sources"], [])


@override_settings(PROFILE_CONNECTIONS_ENABLED=True)
class ProposalFlowDepthTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="depth-user", password="test-password"
        )
        self.client.force_login(self.user)
        self.profile = FreelancerProfile.objects.create(
            user=self.user, professional_title="Python developer",
            profile_summary="Django FastAPI API development",
        )
        self.job = JobPost.objects.create(
            user=self.user, job_title="FastAPI Python API",
            job_description="Build a FastAPI Python backend.",
            skills_required="Python, FastAPI",
        )

    def test_repository_depth_choices_are_validated(self):
        payload = {"job_title": self.job.job_title,
                   "job_description": self.job.job_description,
                   "experience_selection_submitted": "1",
                   "repository_depth": "arbitrary"}
        form = ProposalGenerationForm(payload, instance=self.job,
                                      user=self.user, profile=self.profile)
        self.assertFalse(form.is_valid())
        self.assertIn("repository_depth", form.errors)
        payload["repository_depth"] = "technical"
        form = ProposalGenerationForm(payload, instance=self.job,
                                      user=self.user, profile=self.profile)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["repository_depth"], "technical")

    def test_profile_library_resume_link_is_owned_and_temporary(self):
        url = reverse("confirm_job_features", args=[self.job.pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        library = self.client.get(reverse("profile_library"))
        self.assertContains(library, "Return to current application")
        self.assertContains(library, url)
        self.client.logout()
        other = get_user_model().objects.create_user(username="other-depth-user")
        self.client.force_login(other)
        library = self.client.get(reverse("profile_library"))
        self.assertNotContains(library, 'href="' + url + '"')

    def test_dashboard_shows_awaiting_outcome_then_recorded_outcome(self):
        proposal = Proposal.objects.create(
            user=self.user, job_post=self.job,
            final_text="I can build FastAPI services.",
            generation_explanation={
                "depth_label": "Project overview",
                "manual_sources": [],
                "repository_sources": [],
                "inspected_repositories": [],
                "manual_matches": ["fastapi"],
                "repository_matches": [],
                "unmatched_terms": [],
                "warning": False,
                "notice": "These are literal keyword overlaps.",
            },
        )
        ProposalUseConfirmation.objects.create(
            proposal=proposal, platform="Upwork", submitted_proposal_text=proposal.final_text
        )
        dash = self.client.get(reverse("dashboard"))
        self.assertContains(dash, "Submitted — Awaiting outcome")
        self.assertContains(dash, "How this proposal was prepared")
        ProposalOutcome.objects.create(proposal=proposal, status="reply")
        proposal.status = "reply"
        proposal.save(update_fields=["status"])
        dash = self.client.get(reverse("dashboard"))
        self.assertContains(dash, "Outcome: Reply")
        self.assertNotContains(dash, "Submitted — Awaiting outcome")

    def test_technical_depth_added_to_one_generation_without_extra_ai_call(self):
        ConnectedProfile.objects.create(
            user=self.user, provider="github", provider_user_id="id7",
            display_name="Dev", include_in_proposals=True,
            selected_ids=["repo:17"], facts=[{
                "id": "repo:17", "kind": "repository", "name": "owner/fastapi-service",
                "language": "Python", "description": "FastAPI backend",
                "text": "Public repository owner/fastapi-service; language: Python; description: FastAPI backend",
            }],
        )
        fake_result = {"context": "\nREADME excerpt: public project docs", "inspected": ["owner/fastapi-service"]}
        with (
            patch("proposal_ai.views.profile_connections.public_repository_details", return_value=fake_result) as fetch,
            patch("proposal_ai.views.build_research_context", return_value=None),
            patch("proposal_ai.views.ai_control.admit", return_value=Mock(replay=False, request=Mock())),
            patch("proposal_ai.views.ai_control.call_provider", side_effect=lambda row, fn, **kw: fn()),
            patch("proposal_ai.views.ai_control.succeed", return_value=Mock(pk=100)),
            patch("proposal_ai.views.services.generate_proposal", return_value=Mock(value="A truthful draft")) as generator,
        ):
            response = self.client.post(reverse("confirm_job_features", args=[self.job.pk]), {
                "job_title": self.job.job_title,
                "job_description": self.job.job_description,
                "experience_selection_submitted": "1",
                "generation_mode": "quick",
                "use_connected_facts": "on",
                "repository_depth": "technical",
            })
        self.assertEqual(response.status_code, 302)
        fetch.assert_called_once()
        generator.assert_called_once()
        self.assertIn("public project docs", generator.call_args.args[1])

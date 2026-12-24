"""Security and accounting regression tests for deleting saved proposals."""
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from proposal_ai.models import (
    AIRequest,
    JobPost,
    Proposal,
    ProposalOutcome,
    ProposalUseConfirmation,
)
from proposal_ai import subscriptions


@override_settings(BILLING_ENABLED=False, STRIPE_MODE="test")
class DeleteProposalTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="delete-owner", password="test-password-123")
        self.other = User.objects.create_user(username="delete-other", password="test-password-123")
        self.job = JobPost.objects.create(
            user=self.owner,
            job_title="Sample opportunity",
            job_description="A sample project for deletion tests.",
            platform="Upwork",
        )
        self.proposal = Proposal.objects.create(
            user=self.owner,
            job_post=self.job,
            final_text="Saved proposal text",
        )
        self.url = reverse("delete_proposal", kwargs={"proposal_id": self.proposal.pk})

    def test_owner_can_delete_proposal(self):
        self.client.force_login(self.owner)
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertFalse(Proposal.objects.filter(pk=self.proposal.pk).exists())

    def test_other_user_cannot_delete_proposal(self):
        self.client.force_login(self.other)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Proposal.objects.filter(pk=self.proposal.pk).exists())

    def test_anonymous_user_cannot_delete_proposal(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
        self.assertTrue(Proposal.objects.filter(pk=self.proposal.pk).exists())

    def test_get_and_head_cannot_delete_proposal(self):
        self.client.force_login(self.owner)
        for method in ("get", "head"):
            with self.subTest(method=method):
                response = getattr(self.client, method)(self.url)
                self.assertEqual(response.status_code, 405)
                self.assertTrue(Proposal.objects.filter(pk=self.proposal.pk).exists())

    def test_csrf_token_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        response = client.post(self.url)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Proposal.objects.filter(pk=self.proposal.pk).exists())

    def test_deletion_removes_submission_and_outcome_but_preserves_job(self):
        confirmation = ProposalUseConfirmation.objects.create(
            proposal=self.proposal,
            platform="Upwork",
            submitted_proposal_text="Submitted text",
        )
        outcome = ProposalOutcome.objects.create(
            proposal=self.proposal,
            status="reply",
        )
        self.client.force_login(self.owner)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ProposalUseConfirmation.objects.filter(pk=confirmation.pk).exists())
        self.assertFalse(ProposalOutcome.objects.filter(pk=outcome.pk).exists())
        self.assertTrue(JobPost.objects.filter(pk=self.job.pk).exists())

    def test_ai_ledger_and_monthly_allowance_survive_deletion(self):
        now = timezone.now()
        request_row = AIRequest.objects.create(
            user=self.owner,
            operation=AIRequest.Operation.PROPOSAL_GENERATION,
            nonce=uuid.uuid4(),
            intent=AIRequest.Intent.GENERATE,
            submitted_fingerprint="a" * 64,
            effective_fingerprint="b" * 64,
            lifecycle=AIRequest.Lifecycle.SUCCEEDED,
            quota_state=AIRequest.Quota.CONSUMED,
            quota_units=3,
            admitted_at=now,
            completed_at=now,
            lease_expires_at=now + timedelta(minutes=5),
            job_post=self.job,
            proposal=self.proposal,
        )
        before = subscriptions.usage(self.owner, moment=now)
        self.assertEqual(before["used"], 1)
        self.client.force_login(self.owner)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        request_row.refresh_from_db()
        self.assertIsNone(request_row.proposal_id)
        self.assertEqual(request_row.lifecycle, AIRequest.Lifecycle.SUCCEEDED)
        self.assertEqual(request_row.quota_state, AIRequest.Quota.CONSUMED)
        after = subscriptions.usage(self.owner, moment=now)
        self.assertEqual(after["used"], before["used"])
        self.assertEqual(after["remaining"], before["remaining"])

    def test_deleting_missing_proposal_returns_404(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("delete_proposal", kwargs={"proposal_id": 99999999}))
        self.assertEqual(response.status_code, 404)

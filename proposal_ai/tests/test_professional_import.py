"""User-supplied LinkedIn professional CSV and CV text imports.

All data is synthetic. No LinkedIn API/AI calls, real personal information or
raw file persistence in the database.
"""
from io import BytesIO
from pypdf import PdfWriter
from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse

from proposal_ai.models import ConnectedProfile, FreelancerProfile, JobPost, WorkExperience
from proposal_ai.profile_connections import selected_profile_evidence
from proposal_ai.proposal_explanation import build_generation_explanation
from proposal_ai.professional_import import parse_cv_text, parse_linkedin_csv_files


def csv_upload(name, data):
    return SimpleUploadedFile(name, data.encode("utf-8"), content_type="text/csv")


def profile_pdf(text="Python developer with Django skills"):
    """Make a native-text PDF using pypdf only; no private data or OCR."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
    })
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 12 Tf 72 720 Td (" + text.encode("ascii") + b") Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return SimpleUploadedFile("my-linkedin-profile.pdf", output.getvalue(),
                              content_type="application/pdf")


class ProfessionalParsingTests(SimpleTestCase):
    def test_multiple_csv_categories_import_useful_fields_only(self):
        files = [
            csv_upload("Positions.csv",
                'Title,Company Name,Started On,Finished On,Description,Email Address\n'
                '"Backend Engineer",Independent,2024,,'
                '"Built Django APIs, then tested OAuth.",private@example.test\n'),
            csv_upload("Skills.csv", "Name,Email\nPython,private@example.test\nAzure,private@example.test\n"),
            csv_upload("Education.csv", "School Name,Degree Name,Field Of Study\nExample University,BSc,Computing\n"),
            csv_upload("Certifications.csv", "Name,Authority,License Number\nSecurity+,CompTIA,SECRET-ID\n"),
            csv_upload("Projects.csv", "Title,Description,Contact\nProposalQ,AI proposal generator,private@example.test\n"),
            csv_upload("Profile.csv", "First Name,Headline,Summary,Email Address\nJane,Software Engineer,Python APIs,private@example.test\n"),
        ]
        facts = parse_linkedin_csv_files(files)
        self.assertEqual(len(facts), 7)
        combined = " ".join(item["text"] for item in facts)
        for term in ("Backend Engineer", "Python", "Azure", "Example University", "Security+", "ProposalQ"):
            self.assertIn(term, combined)
        for private in ("private@example.test", "SECRET-ID", "Jane"):
            self.assertNotIn(private, combined)
        self.assertTrue(all(item["id"].startswith("import:") for item in facts))

    def test_rejects_archive_and_contact_files_without_reading_them(self):
        files = [
            SimpleUploadedFile("LinkedInData.zip", b"PK\\x03\\x04", content_type="application/zip"),
            csv_upload("Connections.csv", "First Name,Email\nPerson,other@example.org"),
            csv_upload("Messages.csv", "Message,Date\nSecret,2026"),
        ]
        for f in files:
            with self.assertRaises(ValidationError):
                parse_linkedin_csv_files([f])

    def test_rejects_overlarge_csv_and_unrecognised_fields(self):
        large = SimpleUploadedFile("Skills.csv", b"x" * 750_001)
        with self.assertRaises(ValidationError):
            parse_linkedin_csv_files([large])
        with self.assertRaises(ValidationError):
            parse_linkedin_csv_files([csv_upload("Positions.csv", "NotRole,Email\nthing,x@example.test\n")])
        with self.assertRaises(ValidationError):
            parse_linkedin_csv_files([csv_upload("Skills.csv", "Name\nPython\n"),
                                      csv_upload("Skills.csv", "Name\nDjango\n")])

    def test_cv_excerpts_are_bounded_and_not_invented(self):
        text = "Backend Engineer at Sample Co\nBuilt Django REST APIs.\n\nAzure certification and Python"
        facts = parse_cv_text(text)
        self.assertEqual(len(facts), 2)
        self.assertIn("Backend Engineer", facts[0]["text"])
        self.assertNotIn("verified", str(facts))
        with self.assertRaises(ValidationError):
            parse_cv_text("x" * 12001)
        with self.assertRaises(ValidationError):
            parse_cv_text("\x00")


@override_settings(
    PROFILE_CONNECTIONS_ENABLED=True,
    PROFESSIONAL_IMPORT_ENABLED=True,
    APP_ENV="development",
)
class ProfessionalImportFlowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="import-test-user", password="test-password"
        )
        self.client.force_login(self.user)
        self.url = reverse("professional_import")

    def preview_csv(self):
        return self.client.post(self.url, {
            "action": "preview", "source": "linkedin_export",
            "csv_files": [csv_upload("Positions.csv",
                "Title,Company Name,Description,Contact\n"
                "Python Developer,ExampleCo,Developed FastAPI API,contact@example.test\n")],
        })

    def test_preview_never_saves_and_requires_selected_fact(self):
        response = self.preview_csv()
        self.assertRedirects(response, self.url)
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user).exists())
        page = self.client.get(self.url)
        self.assertContains(page, "Python Developer")
        self.assertContains(page, "Nothing has been saved")
        self.assertNotContains(page, "contact@example.test")
        selection = self.client.session["proposalq_professional_import_preview"]["facts"]
        self.assertEqual(len(selection), 1)
        self.assertNotIn("contact@example.test", str(self.client.session.items()))
        refused = self.client.post(self.url, {"action": "save"})
        self.assertEqual(refused.status_code, 200)
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user).exists())
        fake = self.client.post(self.url, {"action": "save", "selected_facts": ["forged-id"]})
        self.assertEqual(fake.status_code, 200)
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user).exists())
        done = self.client.post(self.url, {"action": "save", "selected_facts": [selection[0]["id"]]})
        self.assertRedirects(done, reverse("profile_library"))
        imported = ConnectedProfile.objects.get(user=self.user, provider="linkedin_export")
        self.assertTrue(imported.include_in_proposals)
        self.assertEqual(imported.selected_ids, [selection[0]["id"]])
        self.assertNotIn("proposalq_professional_import_preview", self.client.session)
        self.assertNotIn("contact@example.test", str(imported.facts))
        job = JobPost.objects.create(
            user=self.user, job_title="Python FastAPI API",
            job_description="Build secure FastAPI services", skills_required="Python FastAPI",
        )
        evidence = selected_profile_evidence(self.user, job)
        self.assertIn("Python Developer", evidence["context"])
        profile = FreelancerProfile.objects.get(user=self.user)
        explanation = build_generation_explanation(
            job, profile, [], evidence, include_connected=True,
        )
        self.assertTrue(explanation["imported_sources"])
        self.assertIn("python", explanation["imported_matches"])
        self.assertNotIn("python", explanation["repository_matches"])

    def test_cv_text_approval_and_source_review(self):
        page = self.client.get(reverse("profile_library"))
        self.assertContains(page, "Import LinkedIn experience or CV")
        response = self.client.post(self.url, {
            "action": "preview", "source": "cv_import",
            "cv_text": "Python developer\n\nBuilt Django web applications.",
        })
        self.assertRedirects(response, self.url)
        facts = self.client.session["proposalq_professional_import_preview"]["facts"]
        chosen = facts[1]["id"]
        done = self.client.post(self.url, {"action": "save", "selected_facts": [chosen]})
        self.assertRedirects(done, reverse("profile_library"))
        imported = ConnectedProfile.objects.get(user=self.user, provider="cv_import")
        self.assertEqual(imported.selected_ids, [chosen])
        review = self.client.get(reverse("profile_connection_review", args=["cv_import"]))
        self.assertContains(review, "Built Django")
        self.assertContains(self.client.get(reverse("profile_library")), "CV excerpts (user-uploaded)")

    def test_cancel_and_reimport_never_affect_other_sources(self):
        oauth = ConnectedProfile.objects.create(
            user=self.user, provider="linkedin", provider_user_id="subject",
            display_name="LinkedIn Name", facts=[{"id": "name", "text": "LinkedIn display name: Example"}],
            selected_ids=["name"], include_in_proposals=True,
        )
        FreelancerProfile.objects.create(user=self.user, professional_title="Developer")
        WorkExperience.objects.create(user=self.user, job_title="Manual work", tasks="Own experience")
        self.preview_csv()
        self.client.post(self.url, {"action": "cancel"})
        self.assertNotIn("proposalq_professional_import_preview", self.client.session)
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user, provider="linkedin_export").exists())
        self.preview_csv()
        chosen = self.client.session["proposalq_professional_import_preview"]["facts"][0]["id"]
        self.client.post(self.url, {"action": "save", "selected_facts": [chosen]})
        self.client.post(self.url, {"action": "preview", "source": "linkedin_export",
                                   "csv_files": [csv_upload("Skills.csv", "Name\nSQL\n")]})
        new_id = self.client.session["proposalq_professional_import_preview"]["facts"][0]["id"]
        self.client.post(self.url, {"action": "save", "selected_facts": [new_id]})
        source = ConnectedProfile.objects.get(user=self.user, provider="linkedin_export")
        self.assertEqual(source.selected_ids, [new_id])
        self.assertNotIn("Python Developer", str(source.facts))
        self.assertTrue(ConnectedProfile.objects.filter(pk=oauth.pk).exists())
        self.assertTrue(WorkExperience.objects.filter(user=self.user, job_title="Manual work").exists())
        delete = self.client.post(
            reverse("profile_connection_disconnect", args=["linkedin_export"]),
            {"confirm_disconnect": "delete"},
        )
        self.assertRedirects(delete, reverse("profile_connections"))
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user, provider="linkedin_export").exists())
        self.assertTrue(ConnectedProfile.objects.filter(pk=oauth.pk).exists())

    def test_feature_can_be_disabled_without_leaking_saved_evidence(self):
        self.preview_csv()
        chosen = self.client.session["proposalq_professional_import_preview"]["facts"][0]["id"]
        self.client.post(self.url, {"action": "save", "selected_facts": [chosen]})
        with override_settings(PROFESSIONAL_IMPORT_ENABLED=False):
            self.assertEqual(self.client.get(self.url).status_code, 404)
            evidence = selected_profile_evidence(self.user)
            self.assertNotIn("Python Developer", evidence["context"])
            self.assertNotContains(self.client.get(reverse("profile_library")),
                                   "Import LinkedIn experience or CV")

    def test_one_file_pdf_import_preview_then_approval(self):
        page = self.client.get(self.url)
        self.assertContains(page, "No LinkedIn data archive or CSV download needed")
        self.assertContains(page, "application/pdf")
        response = self.client.post(self.url, {
            "action": "preview",
            "source": "cv_import",
            "cv_file": profile_pdf(),
        })
        self.assertRedirects(response, self.url)
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user).exists())
        preview = self.client.session["proposalq_professional_import_preview"]
        self.assertEqual(preview["source"], "cv_import")
        self.assertIn("Django skills", preview["facts"][0]["text"])
        selected = preview["facts"][0]["id"]
        self.assertRedirects(
            self.client.post(self.url, {"action": "save", "selected_facts": [selected]}),
            reverse("profile_library"),
        )
        source = ConnectedProfile.objects.get(user=self.user, provider="cv_import")
        self.assertEqual(source.selected_ids, [selected])
        self.assertNotIn("%PDF", str(source.facts))
        self.assertNotIn("proposalq_professional_import_preview", self.client.session)

    def test_invalid_and_image_only_pdfs_are_not_imported(self):
        from pypdf import PdfWriter
        for upload in (
            SimpleUploadedFile("invalid.pdf", b"%PDF-not-really-a-document"),
            SimpleUploadedFile("large.pdf", b"%PDF-" + b"0" * 1_500_001),
        ):
            result = self.client.post(self.url, {
                "action": "preview", "source": "cv_import",
                "cv_file": upload,
            })
            self.assertEqual(result.status_code, 200)
            self.assertFalse(ConnectedProfile.objects.filter(user=self.user).exists())
        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)
        output = BytesIO()
        writer.write(output)
        result = self.client.post(self.url, {
            "action": "preview", "source": "cv_import",
            "cv_file": SimpleUploadedFile("blank.pdf", output.getvalue()),
        })
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("proposalq_professional_import_preview", self.client.session)

    def test_unsafe_upload_is_rejected_and_never_kept(self):
        response = self.client.post(self.url, {
            "action": "preview", "source": "linkedin_export",
            "csv_files": [csv_upload("Connections.csv", "Email\nprivate@example.test")],
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("proposalq_professional_import_preview", self.client.session)
        self.assertFalse(ConnectedProfile.objects.filter(user=self.user).exists())
        response = self.client.post(self.url, {
            "action": "preview", "source": "cv_import",
            "cv_file": SimpleUploadedFile("cv.pdf", b"%PDF-1.4"),
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("proposalq_professional_import_preview", self.client.session)

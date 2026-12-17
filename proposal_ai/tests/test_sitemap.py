from django.test import SimpleTestCase, override_settings
from django.urls import reverse


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class PublicSitemapTests(SimpleTestCase):

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_sitemap_contains_only_public_product_pages(self):
        response = self.client.get(
            reverse("django.contrib.sitemaps.views.sitemap"),
            HTTP_HOST="proposalq.com",
            secure=True,
        )

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()

        expected_paths = ["/", "/pricing/", "/demo/", "/upwork-proposal-generator/"]
        for path in expected_paths:
            self.assertIn(f"<loc>https://proposalq.com{path}</loc>", content)
        self.assertEqual(content.count("<loc>"), len(expected_paths))

        for path in [
            "/dashboard/",
            "/my-experiences/",
            "/use-proposal/",
            "/login/",
            "/register/",
            "/billing/checkout/",
            "/billing/webhook/",
        ]:
            self.assertNotIn(f"<loc>https://proposalq.com{path}</loc>", content)

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_public_product_pages_are_accessible_and_self_canonical(self):
        for name, path in [
            ("public_home", "/"),
            ("pricing", "/pricing/"),
            ("public_demo", "/demo/"),
            ("upwork_proposal_generator", "/upwork-proposal-generator/"),
        ]:
            with self.subTest(page=name):
                self.assertEqual(reverse(name), path)
                response = self.client.get(
                    path,
                    HTTP_HOST="proposalq.com",
                    secure=True,
                )
                self.assertEqual(response.status_code, 200)
                content = response.content.decode()
                canonical = f'<link rel="canonical" href="https://proposalq.com{path}">'
                self.assertIn(canonical, content)
                self.assertEqual(content.count('rel="canonical"'), 1)
                self.assertNotIn('name="robots" content="noindex"', content.lower())
                self.assertNotIn("noindex", response.get("X-Robots-Tag", "").lower())

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_homepage_explains_product_and_links_to_demo(self):
        response = self.client.get("/", HTTP_HOST="proposalq.com", secure=True)
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("AI proposal generator for Python developers", content)
        self.assertIn("Analyse technical job descriptions", content)
        self.assertIn('href="/demo/"', content)
        self.assertEqual(content.count('<link rel="canonical"'), 1)

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_upwork_landing_page_has_useful_content_and_internal_links(self):
        response = self.client.get(
            reverse("upwork_proposal_generator"),
            HTTP_HOST="proposalq.com",
            secure=True,
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("<h1>Upwork proposal generator for Python developers", content)
        self.assertIn("Example: proposal for a Django API project", content)
        self.assertIn('href="/demo/"', content)
        self.assertIn('href="/pricing/"', content)
        self.assertIn("not affiliated with or endorsed by Upwork", content)
        self.assertIn(
            '<link rel="canonical" href="https://proposalq.com/upwork-proposal-generator/">',
            content,
        )
        self.assertEqual(content.count('rel="canonical"'), 1)

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_homepage_links_to_upwork_page(self):
        response = self.client.get("/", HTTP_HOST="proposalq.com", secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="/upwork-proposal-generator/"')

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_homepage_primary_niche_is_python_developers(self):
        response = self.client.get("/", HTTP_HOST="proposalq.com", secure=True)
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn(
            "<title>ProposalQ | AI Proposal Generator for Python Developers</title>",
            content,
        )
        self.assertIn("Built primarily for Python and Django freelancers.", content)
        self.assertIn("Built primarily for Python &amp; Django freelancers", content)
        self.assertIn("Applying for Python or Django jobs on Upwork?", content)
        self.assertIn('href="/upwork-proposal-generator/"', content)
        self.assertEqual(content.count('<link rel="canonical"'), 1)

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_python_positioning_across_public_product_pages(self):
        cases = [
            ("/", "Python developers"),
            ("/pricing/", "Proposal plans for Python developers"),
            ("/demo/", "Python developer proposal walkthrough"),
            ("/upwork-proposal-generator/", "Upwork proposal generator for Python developers"),
        ]
        for url, marker in cases:
            with self.subTest(url=url):
                response = self.client.get(url, HTTP_HOST="proposalq.com", secure=True)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assertIn(marker, html)
                self.assertIn("Python", html)
                self.assertEqual(html.count('rel="canonical"'), 1)

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_demo_examples_are_technical_python_projects(self):
        response = self.client.get("/demo/", HTTP_HOST="proposalq.com", secure=True)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for marker in [
            'name: "Django SaaS Development"',
            'name: "Python API Automation"',
            'name: "Python Data Pipeline"',
        ]:
            self.assertIn(marker, html)
        self.assertNotIn('name: "UI/UX Dashboard Design"', html)
        self.assertNotIn('name: "AI Automation"', html)

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_developer_onboarding_text_is_present(self):
        response = self.client.get("/register/", HTTP_HOST="proposalq.com", secure=True)
        self.assertEqual(response.status_code, 200)
        registration_html = response.content.decode()
        self.assertTrue(
            "Create your developer account" in registration_html
            or "Beta registration is currently closed." in registration_html
        )

        response = self.client.get("/login/", HTTP_HOST="proposalq.com", secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Your workspace for Python development opportunities",
            response.content.decode(),
        )

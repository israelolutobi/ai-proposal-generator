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

        expected_paths = ["/", "/pricing/", "/demo/", "/freelance-proposal-example/"]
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
            ("freelance_proposal_example", "/freelance-proposal-example/"),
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

    def test_example_and_demo_have_crawlable_contextual_links(self):
        example = reverse("freelance_proposal_example")
        demo = reverse("public_demo")
        home_response = self.client.get(reverse("public_home"))
        demo_response = self.client.get(demo)
        example_response = self.client.get(example)

        self.assertContains(
            home_response,
            f'<a href="{example}">Read a complete freelance proposal example</a>',
            html=True,
        )
        self.assertContains(
            home_response,
            f'<a href="{demo}">try the interactive proposal demo</a>',
            html=True,
        )
        self.assertContains(
            demo_response,
            f'<a href="{example}">Read an annotated freelance proposal example</a>',
            html=True,
        )
        self.assertContains(
            example_response,
            '<h2 id="sample-proposal">Example proposal for the bike repair shop</h2>',
            html=True,
        )
        self.assertContains(example_response, "<h3>Copy and adapt this outline</h3>", html=True)
        self.assertContains(
            example_response, f'<a href="{demo}">Try the interactive proposal demo</a>', html=True
        )

    @override_settings(ALLOWED_HOSTS=["proposalq.com"])
    def test_robots_advertises_canonical_sitemap(self):
        response = self.client.get(
            reverse("robots_txt"), HTTP_HOST="proposalq.com", secure=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"].split(";")[0], "text/plain")
        lines = response.content.decode().splitlines()
        self.assertIn("User-agent: *", lines)
        self.assertIn("Allow: /", lines)
        self.assertEqual(
            [line for line in lines if line.startswith("Sitemap:")],
            ["Sitemap: https://proposalq.com/sitemap.xml"],
        )

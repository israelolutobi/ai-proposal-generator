# ProposalQ optional profile connections (experimental, not production)

Prototype scope: the home page and dashboard advertise optional connections;
signed-in users have a separate review page. Manual entry remains unchanged.

- GitHub: OAuth app, read:user only, public owned repositories. Store an
  allowlisted set of basic facts. No private repository access or proof claims.
- LinkedIn: OpenID Connect basic sign-in identity only. It does not provide a
  complete CV or work experience through standard sign-in access.
- Upwork: no integration until commercial API partner approval and scopes.
  No browser scraping, password collection or unauthorised automation.

Local environment variables:
  PROFILE_CONNECTIONS_ENABLED=True
  GITHUB_OAUTH_CLIENT_ID=...
  GITHUB_OAUTH_CLIENT_SECRET=...
  LINKEDIN_CLIENT_ID=...
  LINKEDIN_CLIENT_SECRET=...

Register these local callback URLs when creating developer apps:
  http://127.0.0.1:8000/connections/callback/github/
  http://127.0.0.1:8000/connections/callback/linkedin/

Provider consoles may require approved HTTPS callbacks and extra verification.
Production defaults to PROFILE_CONNECTIONS_ENABLED=False.
Never commit secrets or enable production until the user approves testing,
data protection review, integration scopes and deployment.

Imported data is disabled by default. User selects individual facts and opts
them into proposal generation, and may delete the imported snapshot. Tokens
are not stored and are not used for background synchronisation.

Local test command:
  python manage.py test proposal_ai.tests.test_profile_connections

Tests mock provider calls and must not contact third-party services.

A user who reviews and enables connected facts can proceed with a neutral
minimal freelancer profile instead of completing the manual experience fields.

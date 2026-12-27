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


## Combined, reviewable profile — second development iteration

- `/connections/review-all/`: one screen shows both imported sources and
  offers independent per-provider opt-in and individual fact selection.
  Inactive/unselected provider facts cannot reach the generator.
- `/confirm-job/<id>/`: after proposal details are extracted, users can preview
  selected facts and disable external information for **that proposal** without
  disconnecting any account.
- The model is instructed to treat connected facts as unverified reference
  material and only use details relevant to the job. We do not claim any
  automatic external validation, job-success guarantee or proven authorship.
- Disabling the feature globally also stops previously imported facts from
  entering prompts. Disconnecting deletes the import snapshot, but previously
  generated proposal documents may still contain text that used those facts.
- No Upwork OAuth or broader LinkedIn work-history import is enabled: approval
  and permitted scopes are required first.


## GitHub-first OAuth and UX test (19 Dec 2026)

- GitHub is Phase 1. When credentials are absent, the connection CTA opens a developer setup page (not a misleading external authorisation). Existing manual profile and work experience can be used alongside approved imports.
- GitHub OAuth now uses session-bound state and S256 PKCE, requests read:user and imports from the public /users/{login}/repos endpoint only. Tokens are discarded after one-time import.
- LinkedIn is next phase; Upwork remains blocked on commercial API permissions.
- Register your OAuth app through https://github.com/settings/developers and use the exact callback URL displayed in the running development environment. Never put OAuth secrets in chat, customer forms, repository files or screenshots.
- Production remains disabled by default and the PR remains a draft.

## Multi-source profile creation UX (19 December 2026, experimental)

- Customers see **How would you like to build your profile?** with a
  multi-choice picker on both account connections and manual onboarding.
- **Write it myself** toggles visibility of the manual editor in onboarding.
  Existing manually entered data is always preserved; unchecking this UI
  option does not delete it or change generation consent.
- **GitHub**: when OAuth credentials are configured, clicking its checkbox
  or Connect GitHub immediately opens GitHub's authorisation in a popup,
  falling back to the same tab if popups are blocked. No developer setup
  screen appears in the customer journey.
- The popup callback notifies the same-origin opener to refresh the chooser;
  the user then explicitly approves imported facts on a review page.
- Already-imported GitHub facts can be included/excluded with a checkbox
  without deleting the import. Enabling requires facts to have been reviewed.
- LinkedIn and Upwork are visibly future sources and cannot be selected
  until those providers' permissions and functionality are ready.
- The separate developer-only setup guide remains available at
  `/connections/setup/github/` for the ProposalQ owner, not as part of
  customer onboarding.
- GitHub OAuth credentials must still be registered and verified in a
  non-production environment. None are committed or embedded in templates.


## Persistent Profile Library — initial implementation
- The profile collection lives at `/connections/library/`, available regardless
  of whether the freelancer starts with manual entry or an account connection.
- Manual profile fields and work-experience records remain in their existing
  tables; provider imported snapshots remain source-labelled in ConnectedProfile.
- The library displays saved information together, per-provider selected item
  counts, individually selectable imported facts, source-wide choose all / clear,
  and source-level consent. All updates remain server-validated and user-scoped.
- After choosing facts the user returns to their library, and can add another
  connection, enter more manual details, or continue to the generator.
- The library uses simple client-side filtering for the small GitHub prototype
  only; it is NOT an architecture for thousands of Upwork/LinkedIn records.
- Before importing large histories, replace the per-provider JSON snapshot
  with a normalised evidence table with stable external IDs, source provenance,
  types, categories, pagination, deduplication, incremental fetch, and explicit
  reviewed/selected/ignored state. Never silently overwrite user decisions on
  refresh. Data import volume and provider scopes must be independently approved.
- Developer-only GitHub setup link appears when OAuth credentials are absent
  and DEBUG is on and the test user is staff. Customers will not see developer
  setup instructions. GitHub OAuth cannot run until the app is registered and
  its client credentials configured.

## Repository-first MVP refinement (25 December 2026)

- GitHub repositories are individual selectable project records in the Profile Library:
  name, description, primary language and GitHub URL. Public profile name and
  biography remain separately selectable basic information.
- OAuth still requests `read:user`, imports only public owned repositories,
  retains no access token, and never downloads source-code contents. Up to
  ten pages of 100 repositories (1,000 total) are fetched per connection.
  This is a deliberate safety/performance cap, not an unlimited import.
- The library shows compact repository cards, search and 20-at-a-time
  pagination. Filtering or paging doesn't change saved selections.
- Selecting items and saving is the approval for future proposals.
  No second provider-wide consent checkbox is required. Selecting none
  excludes the provider; per-proposal exclusion remains available.
- Navigation on connection, setup and library pages uses the same styled
  outline button pattern. OAuth functionality and production feature flag
  are otherwise unchanged.
- Repository authorship/skill and delivery outcomes are not inferred.
  Advanced project analysis, commit history, private repos, LinkedIn and
  Upwork integration remain out of scope.
- JSON snapshot storage and the 1,700-character prompt evidence limit remain
  MVP constraints; do not claim that every selected repository reaches every
  generated proposal.

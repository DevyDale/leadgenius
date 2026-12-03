# LeadGenius

LeadGenius is an AI receptionist and lead follow-up application. A business automatically stores information learned from its website, installs a chat widget, and manages enquiries from a web dashboard or Flutter companion app.

The primary workflow is: **add business → crawl website → store knowledge → test answers → install widget → go live → capture enquiry → staff reply → follow up**.

## Implemented in this repository

- Django REST API with business access scoped to account owners and active team members.
- Website crawler, fast lexical knowledge retrieval, and editable knowledge passages. Every bot uses the knowledge stored for its own business automatically; corrections take effect immediately. Chat retrieval does not load an embedding model.
- Groq-powered replies with human handoff on missing knowledge, model failure, or an explicit request for a person. AI answers still need real-world evaluation; prompting does not guarantee accuracy.
- Embeddable website chat. Escalated conversations stay together, staff replies pause AI responses, and the widget polls for staff messages.
- Private transcripts: staff need business access; visitors need their server-generated visitor key in the `X-Visitor-ID` header.
- Lead stages: New, Contacted, Qualified, Booked, Won, Lost. The web dashboard supports notes, team assignment, follow-up dates, and overdue counts.
- Web Push delivery through LeadPulse, with conversation links, retries for temporary delivery failures, and expired-subscription cleanup.
- Existing outbound lead/campaign modules and a Flutter companion app. These are separate from the receptionist acceptance flow and do not imply every external integration is complete.

## Local setup

Prerequisites: Docker with Compose. The initial dependency build and embedding model download require internet access.

1. Copy `backend/project/.env.example` to `backend/project/.env` **if you do not already have an environment file**. Set a unique `SECRET_KEY`. Add `GROQ_API_KEY` for AI answers; without it, enquiries hand off to staff.
2. From the repository root:

   ```sh
   docker compose up -d db redis
   docker compose build
   docker compose run --rm web python manage.py migrate
   docker compose up -d
   ```

3. Open `http://localhost:8000/auth1.html`, register an account, then open `http://localhost:8000/receptionist.html`. Django admin is optional; create its user with `docker compose exec web python manage.py createsuperuser`.
4. Add a business using a public website URL. In **Knowledge Base**, crawl the site, view or correct the stored passages. They are automatically available to that business’s bots.
5. Test questions in **Chatbot Manager** while signed in. The sandbox immediately previews unsaved tone/name/greeting settings without creating conversations, leads, or staff notifications. Sandbox and live answers use the same business knowledge base. Use **Check AI connection** to diagnose provider failures.
6. Open **Connect Website**, enter your site's address, and click **Connect my website**. For WordPress, preview the colour, download the installation file, and click **Continue to WordPress**. Upload the file under Plugins → Add New → Upload Plugin, install, and activate. The plugin links itself to the selected business without asking for WordPress credentials. Return to LeadGenius, check the installation, then activate the receptionist. Both the WordPress server and visitors' browsers must reach LeadGenius; use a public HTTPS deployment for external sites.

   Shopify/Wix native apps are not configured in this repository. The screen identifies them and explains that automatic connection is unavailable, with an administrator-only snippet fallback.
7. For browser notifications, configure matching `VAPID_PUBLIC_KEY`/`VAPID_PRIVATE_KEY` and `VAPID_SUBJECT`, restart the services, and enable notifications in the dashboard. Push support and permission must be tested on each target device.

Compose sets the internal database, Redis, and LeadPulse hostnames. Native development uses PostgreSQL/Redis with the same `.env` keys, `python manage.py migrate`, `python manage.py runserver`, and `celery -A project worker -l info` from `backend/project`.

## Updating an existing installation

Run `python manage.py migrate` before starting the updated app. This includes `receptionist.0010` (website connections), `receptionist.0009` and migrations bringing existing campaign, Dale AI, and interaction models into sync. The migrations add website connection records, lead ownership/follow-up dates, conversation staff ownership, and knowledge approval.

**Knowledge is automatically available.** Migration `receptionist.0011` enables existing stored passages. A successful recrawl replaces passages, preserves LIVE/PAUSED status, and makes the replacement information available immediately. New businesses become READY after learning. A failed recrawl preserves the previous knowledge and business status.

Deploy the backend, dashboard, and widget together: transcript polling now requires the visitor key. Public chat accepts messages only for LIVE businesses; signed-in team members can preview drafts. Resolving a conversation closes it; the visitor's next message starts a new thread.

## Tests

Using an environment with `backend/project/requirements.txt` installed:

```sh
cd backend/project
python manage.py test receptionist accounts lead campaign interaction --settings=project.test_settings
python manage.py makemigrations --check --dry-run --settings=project.test_settings
```

The test settings use an in-memory SQLite database and a memory task broker, without sending email. AI, crawling, and push transports are mocked in receptionist regression tests. These tests do not validate production PostgreSQL concurrency or delivery to real devices.

Manual acceptance check:

1. Crawl a business website; confirm stored content is immediately available only to that business’s bots.
2. Correct its opening hours; test both an hours question and a question the website cannot answer.
3. Go live, open the installed widget in a separate browser, request a human, and leave an email.
4. Open the conversation from the dashboard/notification, reply as staff, and confirm the visitor receives it while the AI remains paused.
5. Assign the lead, save a note and follow-up date, refresh, and confirm they persist. Mark it Won and confirm it leaves overdue follow-ups.
6. Sign in as a different account and confirm it cannot open the first business's transcript or edit its knowledge/leads.

## Boundaries and remaining deployment work

This is an actively developed application, not a verified production deployment. Older `*_COMPLETE.md` and production-summary documents describe earlier milestones and may overstate readiness; use this README and passing checks for current behavior.

- Configure HTTPS, production secrets, allowed hosts, database backups, monitoring, and shared rate limits before public deployment.
- The crawler accepts only public HTTP(S) addresses on ports 80/443, pins connections to validated IP addresses, revalidates redirects, limits HTML responses to 2 MB, and crawls at most eight pages. JavaScript-rendered sites and compressed-only responses may require another ingestion path.
- Crawling is synchronous. Large ingestion jobs should move to background workers with progress reporting.
- Notifications retry temporary delivery errors after they reach Celery. A broker outage is logged and does not lose the conversation/lead, but failed publication currently needs operator recovery; there is no durable task outbox.
- LeadPulse should stay on a private service network in production. The public chat API and assisted WordPress installation need a separate abuse/security review before exposure at scale.
- Booking, email/SMS/WhatsApp outreach, billing, native push, and external calendar integrations require their own configured-provider acceptance tests. Full mobile parity for website installation, knowledge review, and follow-up editing is not included in this iteration.


## WordPress connection lifecycle

- The generated ZIP is scoped to one business and its exact website URL (including a subdirectory, if applicable). It contains an installation token valid for one hour. Downloading a replacement invalidates the previous unused token.
- WordPress generates a private connection credential and exchanges the token on activation. LeadGenius stores only credential/token hashes. Retry after a lost response is supported without replaying a token for another credential.
- An already active plugin replaced through WordPress's upload flow detects its new installation package on the next administrator visit. Settings → LeadGenius also provides retry and disconnect controls with WordPress capability and nonce checks.
- Installation checks fetch the public homepage through the restricted crawler and look for the exact widget script and installation ID. Browser render acknowledgements are tracked separately. The connection screen never treats a plugin download as proof the widget is live.
- Disconnect revokes the installation credential and pauses the receptionist while preserving conversations and leads. Connected open widgets recheck every 30 seconds; cached pages cannot use a revoked connection to show the widget. Reconnecting requires a fresh installation file.
- Website colours can be updated in LeadGenius without reinstalling the plugin. Platform detection suggests a valid HTML theme colour when available; it does not infer an entire brand design.
- This is a downloadable plugin, not a published WordPress marketplace listing. WordPress admin upload/activation is still a first-install requirement. Native Shopify/Wix installation needs separately registered platform apps and platform approval; those flows are not implemented here.
- The previous application-password injection endpoints remain for compatibility, but are no longer presented in the client installation screen.

Additional checks:

```sh
cd backend/project
python manage.py test receptionist.test_installations --settings=project.test_settings
node --test receptionist/frontend_tests/*.test.cjs
```

Automated tests cover the connection protocol and widget behaviour with mocked website/provider responses. A real WordPress installation, website cache, and production HTTPS endpoint still need a deployment acceptance check.

## Chat response configuration

Groq defaults to `openai/gpt-oss-20b`, with `openai/gpt-oss-120b` as a fallback when the primary model is unavailable. Override these with `RECEPTIONIST_FAST_MODEL` and `RECEPTIONIST_FALLBACK_MODEL`. `RECEPTIONIST_AI_TIMEOUT_SECONDS` defaults to 5 seconds per response read. The client reuses connections and reports missing credentials, timeouts, unavailable models, and rate limits in the sandbox. Greetings and short acknowledgements use immediate tone-specific replies without an external request. Business answers use bounded recent conversation history and retrieved passages; lexical matching can miss paraphrases, so evaluate representative customer questions before going live.

## Dashboard workspace

Home combines accessible businesses and offers a searchable performance table. Business workspaces use compact controls, responsive layouts and the existing visual theme. The lead pipeline supports overdue/unscheduled follow-up views and sorting by newest, next follow-up or value. Knowledge source controls sit beside optional saved content; no passage approval is required. Bot configuration includes unsaved-change feedback and suggested sandbox questions. Analytics groups outcome and pipeline statistics, Settings uses category navigation, and installation/billing cards use responsive columns.

Run `node --test receptionist/frontend_tests/*.test.cjs` from `backend/project` for the sandbox, lead-view, business-search and widget regression checks.

The public welcome, walkthrough and account screens share responsive journey layouts; account fields have visible labels and configured social providers are shown only when available. The visitor widget includes suggested opening questions, keyboard close/focus handling and small-screen sizing. The Flutter companion uses tablet rail navigation, a searchable business picker and lead search while retaining its existing theme. Policy-page changes are navigation/printing only; policy content is unchanged. Native changes require rebuilding the companion app.

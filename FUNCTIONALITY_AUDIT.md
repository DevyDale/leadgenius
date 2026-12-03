# Functionality audit — 26 September 2026

This is a verification record, not a claim that every production integration is complete.

## Implemented in this pass

- Password and Google/Apple login enforce enabled authenticator codes before returning credentials. Web and mobile password login accept the code.
- New logins receive independent device tokens. Revoking a device invalidates its API access; other devices remain signed in. Older shared tokens remain compatible until superseded or revoked.
- Logout revokes API credentials on the server. Session identifiers returned to the UI do not expose device tokens.
- Session deletion checks ownership. Re-running 2FA setup cannot silently disable an enabled factor.
- Integration creation assigns an owned workspace instead of failing with a missing tenant.
- Team invitations produce shareable links; the dashboard preserves the invitation through authentication and lets the invited account accept it. Web/mobile no longer claim an email was sent.
- Invitation email validation and matching prevent acceptance by a different email address.
- Mobile sandbox API uses the isolated preview endpoint and bounded history instead of live customer chat.
- Browser push subscriptions are separate for each business and user. Disabling one business no longer removes the browser subscription for every business.
- Duplicate account test class renamed so previously hidden tests execute.

## Local runtime

- Applied `accounts.0007_devicetoken` and `receptionist.0012_alter_pushsubscription_endpoint_and_more`.
- Local `.env` now uses Redis on 127.0.0.1:6379 and LeadPulse on 127.0.0.1:9000. Credential values were not changed.
- Celery uses the dedicated `leadgenius` queue. Unrelated jobs in the shared Redis default queue were left untouched.
- Local web server, LeadPulse and worker started. These are development processes, not managed production services.
- AI health check returned a reply in 343 ms. This is one small synthetic request, not a general latency guarantee.
- Stripe credential check returned HTTP 200. All three configured recurring price IDs returned 404; the account has no active recurring prices.
- LeadPulse health returned 200; VAPID public/private keys match; worker responds to ping. Actual browser notification delivery has not been tested.

## Remaining configuration and verification

- Billing: currency and test/live mode for the displayed $49/$149/$349 monthly plans need confirmation before creating Stripe prices. Webhook delivery and full checkout still need an end-to-end test.
- Apple sign-in has no configured client ID. Google authentication requires a real authorized browser test; automated verification uses mocked provider tokens.
- WordPress installation has automated coverage, but installation on an actual customer website requires that site's administrator and a publicly reachable deployment.
- Native Shopify/Wix connections are not implemented. The existing manual instructions do not constitute a one-click integration.
- Account deletion still blocks owners with owned workspaces; its complete ownership/subscription cleanup workflow needs further work.
- Mobile has not been rebuilt or installed on a device. Analysis and widget tests do not prove all native workflows.

## Validation results

- 162 backend tests pass using an isolated in-memory database.
- 11 frontend regression tests pass.
- Flutter analysis reports no issues; the existing widget test passes.
- Dashboard, login, welcome, onboarding and terms render at desktop and mobile widths without browser errors.

## Repeatable checks

From `backend/project`:

```sh
../venv/bin/python manage.py test --settings=project.test_settings --noinput
../venv/bin/python manage.py migrate --check
../venv/bin/celery -A project worker --loglevel=warning --queues=leadgenius
```

From the repository root:

```sh
node --test backend/project/receptionist/frontend_tests/*.test.cjs
```

From `mobile`:

```sh
flutter analyze --no-pub
flutter test --no-pub
```

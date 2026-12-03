# leadgenius_mobile

A new Flutter project.

## Getting Started

This project is a starting point for a Flutter application.

A few resources to get you started if this is your first Flutter project:

- [Learn Flutter](https://docs.flutter.dev/get-started/learn-flutter)
- [Write your first Flutter app](https://docs.flutter.dev/get-started/codelab)
- [Flutter learning resources](https://docs.flutter.dev/reference/learning-resources)

For help getting started with Flutter development, view the
[online documentation](https://docs.flutter.dev/), which offers tutorials,
samples, guidance on mobile development, and a full API reference.

## Authentication

The native authentication screens use the same Django endpoints and signup
consent rules as `backend/project/frontend/static/html/auth1.html`. They support
username/password, conditional authenticator challenges, Google, Apple,
password reset, and email verification. Email verification remains informational,
matching the website; it does not block login.

- Configure the API origin with `--dart-define=API_BASE_URL=https://your-server`.
  Local Android defaults to `http://10.0.2.2:8000`.
- Social buttons are discovered from `/api/auth/social-config/`. Register Google
  Android package/SHA credentials and iOS client/URL scheme in the same project
  as the returned web client ID. These provider-console settings are external.
- Apple uses the website's Services ID in a system browser authentication session.
  Register `https://your-server/api/auth/apple/mobile/callback/` as an Apple return
  URL. Deploy the callback endpoint with the backend. Local HTTP is not a valid
  Apple return URL. The app checks a random state and submits the signed identity
  token to the existing server verifier, including an authenticator code if needed.
- Existing email links continue to work on the website. The app's **Have an email
  link?** action accepts the complete reset or verification URL. It also handles
  `leadgenius://auth?reset_token=...` and `leadgenius://auth?verify_token=...` links.
  HTTPS universal/app links require a finalized domain and association files;
  no production domain is assumed here.
- Policies are bundled offline, preserving the website's current wording and
  version. After editing website terms, run `python3 mobile/tool/sync_legal.py`
  from the repository root; `--check` verifies that the bundled copy is current.

Validation: `flutter analyze`, `flutter test test/auth_test.dart`, and
`python manage.py test accounts.test_mobile_auth --settings=project.test_settings`
(from `backend/project`, with its virtual environment active).

Provider integration references: [browser authentication plugin](https://pub.dev/packages/flutter_web_auth_2),
[Apple web configuration](https://developer.apple.com/documentation/signinwithapple/configuring-your-webpage-for-sign-in-with-apple).

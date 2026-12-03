"""
Verification helpers for "Sign in with Google" and "Sign in with Apple".

Both providers hand the browser a signed identity token (a JWT) instead of
LeadGenius doing a server-side OAuth code exchange, so there is no client
secret to store here. We just check the token's signature against the
provider's own public keys (JWKS) and that it was issued for *this* app
(the "aud" claim, which must match GOOGLE_OAUTH_CLIENT_ID / APPLE_OAUTH_CLIENT_ID).
"""

import jwt
from jwt import PyJWKClient

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ["accounts.google.com", "https://accounts.google.com"]

APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
APPLE_ISSUER = "https://appleid.apple.com"

# PyJWKClient caches fetched keys in memory, so module-level clients avoid
# re-fetching the provider's JWKS on every login request.
_google_jwk_client = PyJWKClient(GOOGLE_JWKS_URL)
_apple_jwk_client = PyJWKClient(APPLE_JWKS_URL)


class SocialTokenError(Exception):
    """Raised whenever a provided Google/Apple token can't be trusted."""


def verify_google_id_token(id_token, expected_audience):
    if not expected_audience:
        raise SocialTokenError("Google sign-in is not configured yet (missing GOOGLE_OAUTH_CLIENT_ID).")
    try:
        signing_key = _google_jwk_client.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=expected_audience,
            issuer=GOOGLE_ISSUERS,
        )
    except jwt.PyJWTError as exc:
        raise SocialTokenError(f"Invalid Google token: {exc}")

    email = claims.get("email")
    if not email:
        raise SocialTokenError("Google did not return an email address for this account.")
    return {
        "email": email,
        "name": claims.get("name") or email.split("@")[0],
        "provider_id": claims.get("sub"),
    }


def verify_apple_id_token(id_token, expected_audience):
    if not expected_audience:
        raise SocialTokenError("Apple sign-in is not configured yet (missing APPLE_OAUTH_CLIENT_ID).")
    try:
        signing_key = _apple_jwk_client.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=expected_audience,
            issuer=APPLE_ISSUER,
        )
    except jwt.PyJWTError as exc:
        raise SocialTokenError(f"Invalid Apple token: {exc}")

    email = claims.get("email")
    if not email:
        raise SocialTokenError(
            "Apple did not share an email address for this account. "
            "The 'email' scope must be requested in the Sign in with Apple button config."
        )
    return {
        "email": email,
        # Apple only ever sends the user's name once, in the client-side
        # AppleID.auth.signIn() response on first authorization - never in
        # the identity token itself - so the view accepts it separately.
        "name": None,
        "provider_id": claims.get("sub"),
    }

"""
Security headers for the HTML pages this server renders (staff workspace,
sign-in, onboarding, the public customer page). Production readiness audit
SEC-12 / SEC-11.

Scripts may only come from this origin (the libraries are vendored under
/static/vendor/, see its README) and Google / Apple sign-in. `connect-src`
and `img-src` keep a script that did get in from sending the session token
anywhere else, which is the main risk of keeping it in localStorage.

'unsafe-inline' and 'unsafe-eval' remain because the pages are built with
inline scripts and Vue's in-browser template compiler (and Tailwind's
in-browser build). Removing them needs a build step; see KNOWN_LIMITATIONS.md.
"""
PAGE_CSP = '; '.join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' https://accounts.google.com "
    "https://appleid.cdn-apple.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com",
    "font-src 'self' data: https://fonts.gstatic.com",
    "img-src 'self' data: blob: https://*.googleusercontent.com https://*.gstatic.com",
    "connect-src 'self' https://accounts.google.com",
    "frame-src https://accounts.google.com https://appleid.apple.com",
    "worker-src 'self' blob:",
    "manifest-src 'self'",
    "media-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self' https://appleid.apple.com",
    "frame-ancestors 'none'",
])


def apply_page_headers(response):
    """Content-Security-Policy and framing/referrer rules for an HTML page."""
    response['Content-Security-Policy'] = PAGE_CSP
    response['X-Frame-Options'] = 'DENY'
    response.setdefault('Referrer-Policy', 'same-origin')
    # Pages change with every release: the browser must ask again each time
    # (a cheap 304 when nothing changed) instead of showing an old copy.
    response.setdefault('Cache-Control', 'no-cache')
    return response

"""
LeadPulse: the push-notification microservice for Phase 5 ("A new
high-urgency conversation triggers push notification to a subscribed
browser and a subscribed phone within seconds").

Deliberately dumb and stateless: Django owns the "who to notify" business
logic (PushSubscription rows, urgency rules); LeadPulse only knows "how to
deliver a Web Push message" given a subscription + payload. That split is
why it's a separate service instead of just another Django view.

POST /notify
  {"subscription": {"endpoint": "...", "keys": {"p256dh": "...", "auth": "..."}},
   "payload": {"title": "...", "body": "...", "url": "..."},
   "headers": {"Urgency": "high"}}   # optional, see receptionist/push.py
"""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

from pywebpush import WebPushException, webpush

# Raw base64url-encoded EC private key (py_vapid's Vapid.from_string format),
# NOT a PEM block - see py_vapid.Vapid.from_string, which pywebpush uses
# internally whenever vapid_private_key is passed as a plain string.
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "mailto:admin@example.com")


class Handler(BaseHTTPRequestHandler):
    def _json(self, status, body):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"status": "ok", "service": "leadpulse"})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/notify":
            self._json(404, {"error": "not found"})
            return

        length = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"error": "invalid JSON"})
            return

        subscription = data.get("subscription")
        payload = data.get("payload", {})
        headers = data.get("headers")  # e.g. {"Urgency": "high"} - see receptionist/push.py
        if not subscription or not VAPID_PRIVATE_KEY:
            self._json(400, {"error": "subscription and a configured VAPID key are required"})
            return

        try:
            webpush(
                subscription_info=subscription,
                data=json.dumps(payload),
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims={"sub": VAPID_SUBJECT},
                headers=headers,
                # TTL=0 (pywebpush's default) means "now or never" - if the
                # push service can't reach the device instantly it drops the
                # message. A short-but-nonzero TTL keeps a real retry window
                # without letting messages go stale.
                ttl=60,
            )
            self._json(200, {"delivered": True})
        except WebPushException as exc:
            status = exc.response.status_code if exc.response is not None else 502
            self._json(status, {"delivered": False, "error": str(exc)})

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 9000), Handler).serve_forever()

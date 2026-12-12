# Zero-touch website install

The goal: a business owner never handles code. They see the end result: their
chat answering customers, on a link they can share today and on their website
soon after. This document lists what LeadGenius does now and the options that
would close the remaining gap, with what each one needs.

## What is built (December 2026)

| Piece | What the owner sees | Where |
|---|---|---|
| **Chat link** | "Your chat link" with Copy, Share (WhatsApp) and Open. Works as soon as the assistant is live, with no website at all. | `/chat/<id>-<name>/`, `receptionist/install_public.py`, `frontend/static/html/chat.html`, widget `data-mode="page"` |
| **Automatic detection** | "Watching yoursite.com", which turns into "On yoursite.com" with a notification. Nobody presses "check". | `receptionist/install_watch.py` |
| **Hand-off to the web person** | "Who runs your website?": name + email, then "Send the steps". The list shows Emailed, Opened and Done. The link can also be sent on WhatsApp. | `InstallInvite` model, `install-invites/` endpoints, `/install/<token>/` page, `tasks.send_install_invite` |
| **Steps per platform** | The web person (and "Do it myself") gets steps for the detected platform: WordPress, Shopify, Wix, Webflow, Squarespace, GoDaddy, Framer, Square Online / Weebly, HubSpot, Ghost, Joomla, Drupal, or a generic fallback. | `installations/detector.py`, `installations/guides.py` |
| **Connectors** (unchanged) | WordPress plugin pairing, Webflow OAuth. | `installations/connectors/` |

### How detection works

The chat is noticed in three ways, all ending in `install_watch.mark_seen()`:

1. **The widget reports itself.** On a pasted-code install the widget POSTs
   `businesses/<id>/widget-seen/` at most once a day per visitor. It counts
   only when the request's `Origin` is the business's own website (www. and
   http/https are treated as the same site). The answer is always 204, so the
   endpoint reveals nothing. This catches sites that add the code through a tag
   manager, which a homepage scrape cannot see.
2. **"Check now"** on the owner's page, or the web person's install page,
   reads the homepage. That page checks every 20 seconds while open, and again
   as soon as its tab is visible.
3. **Hourly beat task** `watch_new_installs` reads the homepage of every
   business that is still waiting: added in the last 30 days or with an open
   invite, not paused, not connected. At most 200 per run.

The first sighting creates one `WEBSITE` alert for each owner and admin
(push, plus the in-app copy that opens Website chat) and marks open invites as
done. "Check now" always looks again, so code that was removed shows as
missing. The background sighting stays recorded in `chat_seen_at` and
`chat_last_seen_at`.

### Security notes

- **Invite tokens.** Each is 24 random bytes (url-safe) and expires after 30
  days. The owner can cancel one, which deletes it. The page shows only what
  any site running the widget already shows (business name, website, widget
  code) and the inviter's name, never their email. The email's Reply-To is the
  owner's address.
- **Rate limits.** 10 invites per business per day. The public install API is
  throttled to 60 reads/min and 6 checks/min per IP. `widget-seen` shares
  `ConnectionThrottle`.
- **Who can invite.** Sending and cancelling invites is for the owner or an
  admin (`_require_owner`). Members can see the list.
- **Chat origin rule (changed).** Chats from LeadGenius's own origin are now
  always accepted, including for businesses with a connected website. Before,
  only a published customer page with chat switched on counted. The chat link
  page lives on that origin, and other sites are still refused
  (`test_own_pages_allowed_other_sites_refused`).
- **Spoofed sightings.** A faked `Origin` from a script can mark a site "seen".
  The only effect is an early notification; nothing is unlocked by it.

## Options that need an outside account or a decision

Ranked by how many owners each would take from "send the steps" to "nothing to do".

### 1. WordPress: approve once, installed for you (high impact)

WordPress runs a large share of small-business sites. Since 5.6, WordPress can
issue an Application Password through an approval screen. The owner signs in to
their own wp-admin and clicks **Approve**:
`https://site/wp-admin/authorize-application.php?app_name=LeadGenius&success_url=https://app/...`.
WordPress then redirects back with a username and password scoped to our app.

With that we can:
- **Classic themes:** add a Custom HTML widget through `wp/v2/widgets` and
  `wp/v2/sidebars`.
- **Block themes** (no widget areas): append an HTML block to the footer
  template part through `wp/v2/template-parts`.
- **Best option, if our plugin is listed on wordpress.org:** install and
  activate it with `POST wp/v2/plugins {"slug": "...", "status": "active"}`.
  It then pairs with the existing connector, so there is one approve click and
  nothing else.

Needs:
- a public HTTPS domain for `success_url` (also blocks Apple sign-in; see
  `apple_signin_deferred`);
- optionally, the plugin published on wordpress.org (review takes about 1–4
  weeks).

Existing code: `views.py` already has `wp-inject/test` and `wp-inject/apply`,
which ask the owner to paste an Application Password. They are **not used by
any screen**, and they call `requests` on a user-supplied URL directly. Before
any reuse they must go through `safe_fetch` (SSRF) and store nothing in
plaintext. Replace them with the approval flow above rather than reviving them.

### 2. Google Tag Manager: one Google sign-in (medium–high)

Many small sites built by agencies already load GTM. After a Google OAuth
consent with the Tag Manager scopes for editing and publishing containers, the
Tag Manager API can:
1. create a Custom HTML tag holding the widget code, with an All Pages trigger;
2. create a container version;
3. publish it.

The widget's self-report (detection 1) then confirms it.

Needs: a Google Cloud OAuth app with those scopes verified by Google (sensitive
scopes; verification can take weeks), and a public HTTPS domain.

### 3. Shopify app with a theme app embed (medium)

A Shopify app can ship a Theme App Extension "app embed" that loads the widget
on every page. The merchant installs the app and turns the embed on. We can
deep-link straight to the theme editor with it pre-selected:
`/admin/themes/current/editor?context=apps&activateAppId=<api_key>/<handle>`.
No theme code is edited, and uninstalling the app removes it cleanly.

Needs: a Shopify Partner account, an app (custom distribution per store, or a
public listing with review), and a public HTTPS domain for OAuth.

### 4. Wix app with an embedded script (medium)

A Wix app can declare an Embedded Script extension, which Wix injects
site-wide when the app is installed. Needs: a Wix Dev Center app and Wix's
review for the App Market. Check the current Wix rules on which plans allow
app scripts before committing.

### 5. Done for you (works for every platform, no outside account)

A "Let LeadGenius do it" button opens a support request. The owner adds
LeadGenius as a collaborator on their site; Wix, Squarespace, Shopify,
Webflow, GoDaddy and WordPress all support this. The team then pastes the code,
and detection closes the request automatically. This covers Squarespace,
GoDaddy, Framer and Square Online, which have no install API. It needs a
staffed process and a decision on price (free on paid plans?). The existing
support requests can carry it.

### 6. No website at all (built, can go further)

- **Chat link:** built. Next: a printable **QR code** for the counter and
  flyers. Generating it server-side needs a small pure-Python library such as
  `segno` (MIT, no dependencies). That's a new dependency, so it's a decision
  for the owner.
- **Customer page** (`/b/<slug>/`, built) already includes the chat. Letting a
  business use its own domain (CNAME) needs automated TLS certificates at the
  host (for example Fly certificates or Caddy on-demand TLS).
- **Messaging channels:** WhatsApp, Instagram and Facebook Messenger through
  Meta Embedded Signup put the same assistant where customers already are; see
  `OMNICHANNEL.md`. Meta app review and a business verification are needed for
  production.

### Not recommended

- **Cloudflare edge injection.** It needs the owner to create an API token and
  a Worker, which is more technical than pasting the code.
- **Asking for the owner's website password.** It is unsafe and breaks
  platform terms. The approval flows above get the same result with a revocable
  scoped credential.

## Suggested order

1. A public HTTPS domain. It unblocks options 1–4, Apple sign-in and real email.
2. The WordPress approval flow (option 1), then the wordpress.org plugin listing.
3. The done-for-you request (option 5). It's cheap to build and covers
   everything else.
4. GTM (option 2) and the Shopify app (option 3), as volume justifies.
5. QR code for the chat link, if the `segno` dependency is approved.

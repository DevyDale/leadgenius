"""
The contract every platform connector implements. The rest of LeadGenius
(views, the progress UI) only ever talks to this interface - it never needs
to know whether a given business is on WordPress, Webflow, Shopify, Wix or
Squarespace under the hood.
"""


class WebsiteConnector:
    def start_authorization(self, connection):
        """
        Kick off getting permission to act on the owner's site. For an
        OAuth-based platform (Webflow, Shopify, Wix) this returns an
        authorize URL to redirect the owner to. WordPress has no external
        OAuth step of its own - the already-installed plugin initiates the
        outbound leg itself, so this instead mints the one-time secret the
        plugin will exchange (see WordPressConnector).
        """
        raise NotImplementedError

    def handle_callback(self, connection, request):
        """
        Completes authorization: validates whatever the platform (or, for
        WordPress, the plugin) sent back, and stores what's needed to act on
        the site going forward. Moves the connection to CONNECTED on success.
        """
        raise NotImplementedError

    def install_widget(self, connection):
        """
        Gets leadgenius-widget.js actually loading on every page of the
        site, however this platform requires it (a script injected via API,
        a theme app extension, or - for WordPress - nothing at all, since
        the plugin's own wp_footer hook already does it once connected).
        """
        raise NotImplementedError

    def check_installation(self, connection):
        """
        Never trust that install_widget's own success response means the
        widget is really there - independently confirm it against the real,
        public website. Returns True/False.
        """
        raise NotImplementedError

    def disconnect(self, connection):
        """
        Revokes whatever access this connector was granted and leaves the
        site clean where the platform allows it (removing injected code,
        revoking an OAuth grant, etc.) - always ends with the connection
        marked DISCONNECTED regardless of whether platform-side cleanup
        fully succeeded.
        """
        raise NotImplementedError

"""
Re-exports the flat surface the rest of the app already imports as
`from . import installations; installations.normalize_site(...)` etc., so
splitting this into a real package (security/detector/verifier/service +
connectors/) needed zero call-site changes anywhere else in the codebase.
"""
from .detector import detect_site
from .security import COLOR_RE, digest, normalize_site, origin
from .service import build_plugin_archive, connection_data, create_pending_connection, get_connector, start_connection
from .verifier import verify_installation

__all__ = [
    'COLOR_RE', 'digest', 'normalize_site', 'origin',
    'detect_site', 'verify_installation',
    'create_pending_connection', 'build_plugin_archive', 'connection_data', 'get_connector', 'start_connection',
]

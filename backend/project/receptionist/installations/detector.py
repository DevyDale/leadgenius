"""Sniffs which platform a business's website is built on, from its homepage HTML."""
from bs4 import BeautifulSoup

from ..safe_fetch import fetch_html
from .security import COLOR_RE


def detect_site(site_url):
    html = fetch_html(site_url, 'LeadGeniusInstaller/1.0')
    soup = BeautifulSoup(html, 'html.parser')
    generator = ' '.join(str(tag.get('content', '')) for tag in soup.select('meta[name="generator"]')).lower()
    sources = ' '.join(str(tag.get('src', tag.get('href', ''))) for tag in soup.select('script[src], link[href]')).lower()
    has_wf_attr = bool(soup.select_one('html[data-wf-domain], html[data-wf-site], html[data-wf-page]'))
    if 'wordpress' in generator or '/wp-content/' in sources or '/wp-includes/' in sources:
        platform = 'wordpress'
    elif 'shopify' in generator or 'cdn.shopify.com' in sources:
        platform = 'shopify'
    elif 'wix' in generator or 'wixstatic.com' in sources or 'parastorage.com' in sources:
        platform = 'wix'
    elif 'webflow' in generator or 'website-files.com' in sources or 'webflow.io' in sources or has_wf_attr:
        platform = 'webflow'
    else:
        platform = _other_platform(generator, sources)
    theme = soup.select_one('meta[name="theme-color"]')
    color = theme.get('content', '').strip() if theme else ''
    return {'platform': platform, 'brand_color': color if COLOR_RE.fullmatch(color) else '#06b6d4'}


# Platforms with no connector yet: knowing which one it is lets the install
# guide show that platform's own steps (installations/guides.py). Checked in
# order; the first match wins.
_SIGNS = [
    ('squarespace', ('squarespace',), ('squarespace.com', 'squarespace-cdn.com')),
    ('godaddy', ('go daddy', 'godaddy', 'starfield'), ('img1.wsimg.com', 'websites.godaddy.com')),
    ('framer', ('framer',), ('framerusercontent.com', 'framer.com/', 'framer.website')),
    ('weebly', ('weebly', 'square online'), ('editmysite.com', 'weebly.com')),
    ('hubspot', ('hubspot',), ('hs-scripts.com', 'hubspot.net', 'hs-sites.com')),
    ('ghost', ('ghost',), ('/ghost/',)),
    ('joomla', ('joomla',), ('/media/jui/', '/media/system/js/')),
    ('drupal', ('drupal',), ('/sites/default/files/', '/core/misc/drupal')),
]


def _other_platform(generator, sources):
    for name, generator_signs, source_signs in _SIGNS:
        if any(sign in generator for sign in generator_signs) or any(sign in sources for sign in source_signs):
            return name
    return 'unknown'

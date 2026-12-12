"""
Where the chat code goes on each website platform, in plain steps. Shown on
the owner's Install page and on the page emailed to their web person
(install_public.py). Menu names change now and then, so every guide ends
with the same fallback: the code goes just before </body> on every page.
"""

LABELS = {
    'wordpress': 'WordPress', 'shopify': 'Shopify', 'wix': 'Wix', 'webflow': 'Webflow',
    'squarespace': 'Squarespace', 'godaddy': 'GoDaddy', 'framer': 'Framer', 'weebly': 'Square Online / Weebly',
    'hubspot': 'HubSpot', 'ghost': 'Ghost', 'joomla': 'Joomla', 'drupal': 'Drupal', 'unknown': 'Your website',
}

STEPS = {
    'wordpress': [
        'Sign in to WordPress and go to Plugins → Add New.',
        'Search for "WPCode" (Insert Headers and Footers), install it and activate it.',
        'Open Code Snippets → Header & Footer.',
        'Paste the code into the Footer box and click Save Changes.',
    ],
    'shopify': [
        'In Shopify admin open Online Store → Themes.',
        'Next to your live theme click ⋯ → Edit code.',
        'Open layout/theme.liquid.',
        'Paste the code on the line just above </body> and click Save.',
    ],
    'wix': [
        'In your Wix dashboard open Settings → Custom code (under Development & integrations).',
        'Click + Add Custom Code and paste the code.',
        'Choose All pages, Load code once, and place it in Body - end.',
        'Click Apply. (Custom code needs a Wix premium plan with a connected domain.)',
    ],
    'webflow': [
        'Open the site in Webflow and go to Site settings → Custom code.',
        'Paste the code into Footer code and click Save.',
        'Publish the site. (Custom code needs a paid Webflow site plan.)',
    ],
    'squarespace': [
        'In Squarespace open Website → Pages → Website Tools → Code Injection (older sites: Settings → Advanced → Code Injection).',
        'Paste the code into the Footer box.',
        'Click Save. (Code injection needs a Core plan or higher.)',
    ],
    'godaddy': [
        'Open your GoDaddy website editor and go to Settings → Site-wide code.',
        'Paste the code and save, then click Publish.',
        'No Site-wide code option? Add an HTML section to your footer and paste the code there.',
    ],
    'framer': [
        'Open the project in Framer and go to Site Settings → General → Custom Code.',
        'Paste the code into End of <body> tag.',
        'Click Publish.',
    ],
    'weebly': [
        'Open your site editor and go to Settings → SEO.',
        'Paste the code into Footer Code.',
        'Click Save, then Publish.',
    ],
    'hubspot': [
        'In HubSpot open Settings → Content → Pages.',
        'Choose the domain, then paste the code into Site footer HTML.',
        'Click Save.',
    ],
    'ghost': [
        'In Ghost admin open Settings → Code injection.',
        'Paste the code into Site footer and click Save.',
    ],
    'joomla': [
        'In Joomla admin open Content → Site Modules → New → Custom.',
        'Switch the editor to code view, paste the code, and assign the module to all pages in a footer position.',
        'Save and close.',
    ],
    'drupal': [
        'In Drupal open Structure → Block layout and place a Custom block in the Footer region.',
        'Set the text format to Full HTML, paste the code, and show the block on all pages.',
        'Save.',
    ],
    'unknown': [
        'Open the template or footer file that every page of the website shares.',
        'Paste the code on the line just above </body>.',
        'Save and publish (or upload) the website.',
    ],
}

FALLBACK = 'Anywhere else: the code goes just before </body> on every page.'


def guide(platform):
    platform = platform if platform in STEPS else 'unknown'
    return {'platform': platform, 'label': LABELS[platform], 'steps': STEPS[platform], 'fallback': FALLBACK}


def snippet(api_base, business_id):
    return (f'<script src="{api_base}/static/js/leadgenius-widget.js" '
            f'data-business-id="{business_id}" data-api-base="{api_base}" async></script>')

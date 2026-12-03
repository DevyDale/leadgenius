"""Generate native-readable policy text from the website. Run with --check in CI."""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

root = Path(__file__).resolve().parents[2]

class PolicyParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.section = None
        self.block = None
        self.depth = 0
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'div' and attrs.get('class') == 'doc-content':
            self.active = True
        if not self.active:
            return
        if tag == 'section':
            self.section = attrs.get('id')
        if self.block is not None:
            self.depth += 1
        elif tag in ('h1', 'h2', 'h3', 'p', 'li') or attrs.get('class') == 'disclaimer':
            self.block = {'type': tag, 'section': self.section, 'text': ''}
            self.depth = 1

    def handle_endtag(self, tag):
        if self.block is not None:
            self.depth -= 1
            if self.depth == 0:
                self.block['text'] = re.sub(r'\s+', ' ', self.block['text']).strip()
                self.blocks.append(self.block)
                self.block = None
        if tag == 'section':
            if self.section == 'doc-control':
                self.active = False
            self.section = None

    def handle_data(self, data):
        if self.block is not None:
            self.block['text'] += data

parser = PolicyParser()
parser.feed((root / 'backend/project/frontend/static/html/terms.html').read_text())
assert len(parser.blocks) > 100, 'Policy extraction unexpectedly incomplete'
text = json.dumps(parser.blocks, ensure_ascii=False, indent=2) + '\n'
output = root / 'mobile/assets/legal.json'
if '--check' in sys.argv:
    if output.read_text() != text:
        sys.exit('Run python3 mobile/tool/sync_legal.py to update bundled policies.')
else:
    output.write_text(text)
print(f'Legal policies synchronized: {len(parser.blocks)} blocks.')

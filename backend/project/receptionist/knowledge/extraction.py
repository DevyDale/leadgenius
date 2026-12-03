"""
Content extraction and normalisation.

Every source type is converted to the same intermediate form, "structured
text": one block per line, headings written markdown-style ("## Pricing"),
list items as "- item", table rows as "cell | cell", and a form feed (\\f)
between PDF pages. The chunker (chunking.py) understands this form, and it
is what KnowledgeSource.raw_text stores, so a source can be re-chunked and
re-embedded later without re-crawling or keeping the uploaded file.
"""
import hashlib
import io
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.element import PreformattedString  # Comment, Doctype, CData, ...

PAGE_BREAK = "\f"

# Removed before reading text: never business content, or navigation chrome
# repeated on every page.
_STRIP_TAGS = ("script", "style", "noscript", "nav", "footer", "header", "svg", "form", "iframe", "template", "button")
_BLOCK_TAGS = {"p", "li", "td", "th", "dt", "dd", "blockquote", "pre", "figcaption", "caption", "address"}
_HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
_SKIP_EXTENSIONS = re.compile(r"\.(pdf|jpe?g|png|gif|svg|webp|zip|css|js|json|xml|mp4|mp3|ico|woff2?)$", re.I)
# Query parameters that only track a click and never change page content.
_TRACKING_PARAMS = re.compile(r"^(utm_[a-z]+|gclid|fbclid|mc_cid|mc_eid|ref)$", re.I)

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_SOURCE_CHARS = 400_000


class ExtractionError(Exception):
    """The content could not be turned into usable text. The message is shown to the owner."""


@dataclass
class ExtractedPage:
    url: str
    title: str = ""
    text: str = ""  # structured text
    metadata: dict = field(default_factory=dict)
    links: list = field(default_factory=list)
    canonical_url: str = ""


def normalize_url(url):
    """Canonical form used to recognise the same page reached two ways:
    lowercase scheme/host, no fragment, no tracking parameters, no
    trailing slash (so https://x.com and https://x.com/ are one page)."""
    parsed = urlparse(url.strip())
    query = "&".join(
        part for part in parsed.query.split("&")
        if part and not _TRACKING_PARAMS.match(part.split("=", 1)[0])
    )
    path = parsed.path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", query, ""))


def normalize_text(text):
    """Unicode-normalise and collapse whitespace within lines, keeping line
    and page structure."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    pages = []
    for page in text.split(PAGE_BREAK):
        lines = [re.sub(r"[ \t​]+", " ", line).strip() for line in page.split("\n")]
        pages.append("\n".join(line for line in lines if line))
    return PAGE_BREAK.join(pages).strip()


def content_hash(text):
    """Hash of meaning-bearing content: case, whitespace and punctuation
    differences do not create a "new" version or a duplicate chunk."""
    canonical = re.sub(r"[^\w]+", " ", (text or "").lower()).strip()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _text_of(node):
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def _walk_blocks(node, out):
    """Depth-first walk emitting structured-text lines in document order."""
    for child in node.children:
        if isinstance(child, PreformattedString):
            continue
        if isinstance(child, NavigableString):
            text = str(child).strip()
            if text and node.name not in ("html", "head", "table", "tr", "ul", "ol"):
                out.append(("text", re.sub(r"\s+", " ", text)))
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name
        if name in _HEADING_TAGS:
            text = _text_of(child)
            if text:
                out.append(("heading", "#" * _HEADING_TAGS[name] + " " + text))
        elif name == "tr":
            cells = [_text_of(cell) for cell in child.find_all(["td", "th"], recursive=False)]
            cells = [c for c in cells if c]
            if cells:
                out.append(("block", " | ".join(cells)))
        elif name == "li":
            # A list item may itself hold a nested list: keep its own text
            # as one item, then recurse into nested lists.
            nested = child.find_all(["ul", "ol"], recursive=False)
            for sub in nested:
                sub.extract()
            text = _text_of(child)
            if text:
                out.append(("block", "- " + text))
            for sub in nested:
                _walk_blocks(sub, out)
        elif name in _BLOCK_TAGS:
            text = _text_of(child)
            if text:
                out.append(("block", text))
        elif name == "br":
            out.append(("break", ""))
        else:
            _walk_blocks(child, out)


def _merge_inline(blocks):
    """Inline text fragments directly inside a container (e.g. <div>Open
    <b>9-5</b> daily</div>) arrive as separate pieces: join consecutive
    fragments into one line."""
    lines, buffer = [], []
    for kind, text in blocks:
        if kind == "text":
            buffer.append(text)
            continue
        if buffer:
            lines.append(" ".join(buffer))
            buffer = []
        if kind != "break":
            lines.append(text)
    if buffer:
        lines.append(" ".join(buffer))
    return lines


def extract_html(html, url):
    """HTML page -> ExtractedPage with structured text, metadata and links."""
    soup = BeautifulSoup(html or "", "html.parser")
    title = _text_of(soup.title) if soup.title else ""
    meta = {}
    description = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    if description and description.get("content"):
        meta["description"] = description["content"].strip()[:500]
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        meta["language"] = html_tag["lang"][:20]
    canonical = ""
    link = soup.find("link", rel=lambda value: value and "canonical" in value)
    if link and link.get("href"):
        canonical = normalize_url(urljoin(url, link["href"]))

    links = []
    for anchor in soup.find_all("a", href=True):
        links.append(urljoin(url, anchor["href"].split("#")[0]))

    for tag in soup(list(_STRIP_TAGS)):
        tag.decompose()
    # Elements explicitly marked as hidden or as cookie/consent chrome.
    for tag in soup.select('[aria-hidden="true"], [hidden], .cookie, #cookie, .cookie-banner, [role="navigation"]'):
        tag.decompose()

    root = soup.body or soup
    blocks = []
    _walk_blocks(root, blocks)
    text = normalize_text("\n".join(_merge_inline(blocks)))
    if not title:
        first_heading = next((line for line in text.split("\n") if line.startswith("#")), "")
        title = first_heading.lstrip("# ").strip()
    return ExtractedPage(url=url, title=title[:300], text=text[:MAX_SOURCE_CHARS], metadata=meta,
                         links=links, canonical_url=canonical)


def internal_links(page_url, links, limit=None):
    """Same-host http(s) links to likely HTML pages, normalised and de-duplicated."""
    home = urlparse(page_url).netloc.lower()
    seen, result = set(), []
    for href in links:
        parsed = urlparse(href)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != home:
            continue
        if _SKIP_EXTENSIONS.search(parsed.path):
            continue
        normalized = normalize_url(href)
        if normalized in seen:
            continue
        seen.add(normalized)
        result.append(href)
        if limit and len(result) >= limit:
            break
    return result


def strip_boilerplate(pages, min_pages=3, share=0.6):
    """
    Remove non-heading lines that repeat across most pages of the same site
    (calls to action, address blocks, cookie text the HTML didn't mark up):
    they would otherwise be embedded once per page, crowd out real answers
    in retrieval, and count as "agreement" between sources. Only applied
    when there are enough pages to tell boilerplate from content.
    Mutates and returns the given ExtractedPage objects.
    """
    if len(pages) < min_pages:
        return pages
    counts = Counter()
    for page in pages:
        counts.update({line for line in page.text.split("\n") if line and not line.startswith("#")})
    threshold = max(min_pages, int(len(pages) * share + 0.999))
    repeated = {line for line, count in counts.items() if count >= threshold}
    if repeated:
        for page in pages:
            page.text = "\n".join(line for line in page.text.split("\n") if line not in repeated)
    return pages


def _looks_like_heading(line):
    """Heuristic for plain-text/PDF headings, which carry no markup: short,
    no sentence punctuation at the end, and title-case or upper-case."""
    stripped = line.strip()
    if not 2 < len(stripped) <= 80 or stripped.endswith((".", ",", ";", ":", "?", "!")):
        return False
    if stripped.startswith(("-", "*", "•")) or re.search(r"\d+[.,]\d{2}\b", stripped):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'&-]*", stripped)
    if not words or len(words) > 10:
        return False
    if stripped.isupper():
        return True
    significant = [w for w in words if len(w) > 3]
    return bool(significant) and all(w[0].isupper() for w in significant)


def structure_plain_text(text):
    """Plain text / PDF text -> structured text: detect headings, keep
    markdown headings, bullets and page breaks."""
    pages = []
    for page in normalize_text(text).split(PAGE_BREAK):
        lines = []
        for line in page.split("\n"):
            if line.startswith("#"):
                lines.append(line)
            elif re.match(r"^[•*·▪]\s*", line):
                lines.append("- " + re.sub(r"^[•*·▪]\s*", "", line))
            elif _looks_like_heading(line):
                lines.append("## " + line)
            else:
                lines.append(line)
        pages.append("\n".join(lines))
    return PAGE_BREAK.join(pages)


def _repair_pdf_lines(page_text):
    """PDF text extraction hard-wraps paragraphs at the visual line end.
    Re-join a line onto the previous one when the previous line does not
    end a sentence and this one starts in lowercase."""
    out = []
    for line in page_text.split("\n"):
        line = line.strip()
        if not line:
            out.append("")
            continue
        if out and out[-1] and not out[-1].endswith((".", ":", "?", "!")) and line[:1].islower():
            out[-1] = out[-1] + " " + line
        else:
            out.append(line)
    return "\n".join(out)


def extract_pdf(data):
    """PDF bytes -> (structured text with \\f page breaks, page_count, metadata)."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:  # pragma: no cover - dependency is in requirements.txt
        raise ExtractionError("PDF support is not installed on this server.") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise ExtractionError("This PDF is password-protected. Upload an unlocked copy.") from exc
        page_count = len(reader.pages)
        if page_count > MAX_PDF_PAGES:
            raise ExtractionError(f"PDFs are limited to {MAX_PDF_PAGES} pages.")
        pages = [_repair_pdf_lines(page.extract_text() or "") for page in reader.pages]
    except ExtractionError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise ExtractionError("This file could not be read as a PDF.") from exc
    text = structure_plain_text(PAGE_BREAK.join(pages))
    if not re.sub(r"\s+", "", text):
        raise ExtractionError("No selectable text was found in this PDF (it may be a scanned image).")
    meta = {}
    try:
        info = reader.metadata or {}
        if info.get("/Title"):
            meta["title"] = str(info["/Title"])[:300]
    except Exception:
        pass
    return text[:MAX_SOURCE_CHARS], page_count, meta


def decode_text_file(data):
    for encoding in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if encoding == "utf-16" and "\x00" in text:
            continue
        return text
    raise ExtractionError("This text file's encoding could not be read.")


SUPPORTED_UPLOADS = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".html": "text/html",
    ".htm": "text/html",
}


def extract_upload(file_name, data):
    """Uploaded file -> (structured text, page_count or None, mime_type, metadata)."""
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ExtractionError("Files are limited to 10 MB.")
    extension = ("." + file_name.rsplit(".", 1)[-1].lower()) if "." in file_name else ""
    mime = SUPPORTED_UPLOADS.get(extension)
    if not mime:
        raise ExtractionError("Upload a PDF, TXT, Markdown, CSV or HTML file.")
    if extension == ".pdf" or data[:5] == b"%PDF-":
        text, pages, meta = extract_pdf(data)
        return text, pages, "application/pdf", meta
    decoded = decode_text_file(data)
    if mime == "text/html":
        page = extract_html(decoded, "")
        return page.text, None, mime, {"title": page.title} if page.title else {}
    if mime == "text/csv":
        decoded = "\n".join(" | ".join(cell.strip() for cell in row.split(",")) for row in decoded.splitlines())
    text = structure_plain_text(decoded)
    if not re.sub(r"\s+", "", text):
        raise ExtractionError("This file has no readable text.")
    return text[:MAX_SOURCE_CHARS], None, mime, {}

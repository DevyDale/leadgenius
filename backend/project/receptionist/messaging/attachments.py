"""
Channel attachments (docs/OMNICHANNEL.md §15).

* Allowlist of types, checked against the file's own first bytes, not just
  the name or the type the sender claimed. Executables, scripts, HTML and SVG
  are refused (they can run code when opened in a browser).
* Size limit CHANNEL_MAX_ATTACHMENT_BYTES (10 MB by default).
* Stored outside MEDIA_ROOT under a random name, served only by the scoped
  download endpoint with Content-Disposition: attachment and nosniff.
* Malware scanning: not run yet (scan_status NOT_SCANNED is shown to staff).
  The intended scanner is a ClamAV sidecar called before a file becomes
  downloadable; see docs/OMNICHANNEL.md §15.
"""
import hashlib
import os
import re

from django.conf import settings
from django.core.files.base import ContentFile

ALLOWED = {
    'image/jpeg', 'image/png', 'image/gif', 'image/webp', 'application/pdf', 'text/plain', 'text/csv',
    'audio/ogg', 'audio/mpeg', 'audio/mp4', 'audio/aac', 'audio/amr', 'video/mp4', 'video/3gpp',
    'application/msword', 'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
DANGEROUS_PREFIXES = (b'MZ', b'\x7fELF', b'#!', b'\xca\xfe\xba\xbe', b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa')
TEXT_TYPES = {'text/plain', 'text/csv'}


def sniff(content):
    """The type the bytes themselves say, or '' when unknown."""
    head = content[:16]
    if head.startswith(b'%PDF-'):
        return 'application/pdf'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if head[:4] == b'RIFF' and content[8:12] == b'WEBP':
        return 'image/webp'
    if head.startswith(b'OggS'):
        return 'audio/ogg'
    if head.startswith(b'PK\x03\x04'):
        return 'zip'
    if head.startswith(b'\xd0\xcf\x11\xe0'):
        return 'ole'
    if content[4:8] == b'ftyp':
        return 'mp4'
    if head.startswith(b'ID3') or head[:2] in (b'\xff\xfb', b'\xff\xf3', b'\xff\xf2'):
        return 'audio/mpeg'
    if head.startswith(b'#!AMR'):
        return 'audio/amr'
    return ''


def _matches(claimed, sniffed, content):
    if claimed in TEXT_TYPES:
        sample = content[:4096].lower()
        return not sniffed and b'\x00' not in sample and b'<script' not in sample and b'<html' not in sample
    if sniffed == 'zip':
        return claimed.startswith('application/vnd.openxmlformats')
    if sniffed == 'ole':
        return claimed in ('application/msword', 'application/vnd.ms-excel')
    if sniffed == 'mp4':
        return claimed in ('video/mp4', 'audio/mp4', 'video/3gpp', 'audio/aac')
    return sniffed == claimed


def clean_filename(name):
    name = os.path.basename((name or '').replace('\\', '/'))
    name = re.sub(r'[\x00-\x1f<>:"|?*]', '', name).strip(' .') or 'attachment'
    return name[:150]


def check(content, claimed_type):
    """(content_type, '') when acceptable, else ('', reason)."""
    if len(content) > settings.CHANNEL_MAX_ATTACHMENT_BYTES:
        return '', f'Larger than {settings.CHANNEL_MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.'
    if not content:
        return '', 'Empty file.'
    if content.startswith(DANGEROUS_PREFIXES):
        return '', 'Programs and scripts are not accepted.'
    claimed = (claimed_type or '').split(';')[0].strip().lower()
    sniffed = sniff(content)
    if claimed not in ALLOWED:
        # Trust the bytes when the sender gave no useful type.
        if sniffed in ALLOWED:
            claimed = sniffed
        else:
            return '', 'This file type is not accepted.'
    if not _matches(claimed, sniffed, content):
        return '', 'The file does not match its type.'
    return claimed, ''


def store(message, filename, claimed_type, content, external_ref=''):
    from ..models import MessageAttachment
    content_type, reason = check(content, claimed_type)
    row = MessageAttachment(business_id=message.conversation.business_id, message=message,
                            filename=clean_filename(filename), content_type=content_type or (claimed_type or '')[:100],
                            size=len(content), external_ref='')
    if reason:
        row.status, row.reject_reason = 'REJECTED', reason
        row.save()
        return row
    row.sha256 = hashlib.sha256(content).hexdigest()
    row.file.save('f', ContentFile(content), save=False)
    row.status = 'STORED'
    row.save()
    return row


def pending(message, filename, claimed_type, external_ref):
    from ..models import MessageAttachment
    return MessageAttachment.objects.create(business_id=message.conversation.business_id, message=message,
                                            filename=clean_filename(filename), content_type=(claimed_type or '')[:100],
                                            status='PENDING', external_ref=external_ref[:500])


def fill(row, content, claimed_type, filename=''):
    """Complete a PENDING attachment with the fetched bytes."""
    content_type, reason = check(content, claimed_type or row.content_type)
    row.size, row.external_ref = len(content), ''
    if filename:
        row.filename = clean_filename(filename)
    if reason:
        row.status, row.reject_reason = 'REJECTED', reason
    else:
        row.content_type, row.sha256, row.status = content_type, hashlib.sha256(content).hexdigest(), 'STORED'
        row.file.save('f', ContentFile(content), save=False)
    row.save()
    return row

"""
Malware scanning for uploaded and received files (docs/CUSTOMER_EXPERIENCE.md
§16, docs/OMNICHANNEL.md §11).

Optional, off by default (ATTACHMENT_SCANNER=none): local development does not
need a scanner. With ATTACHMENT_SCANNER=clamd every file is streamed to a
ClamAV daemon (the plain clamd INSTREAM protocol over TCP - no extra Python
package) before it can be downloaded:

    CLEAN     -> the file is available (scan_status CLEAN)
    INFECTED  -> the file is refused and its bytes are never kept
    ERROR     -> the scanner did not answer: the file is HELD privately,
                 not downloadable, and rescanned by the periodic sweep.

A file is never treated as safe because the scanner was unavailable.
"""
import socket
import struct

from django.conf import settings

CHUNK = 64 * 1024


def enabled():
    return getattr(settings, 'ATTACHMENT_SCANNER', 'none') == 'clamd'


def scan(content, host=None, port=None, timeout=None):
    """('CLEAN' | 'INFECTED' | 'ERROR', detail). Never raises."""
    host = host or settings.CLAMD_HOST
    port = port or settings.CLAMD_PORT
    timeout = timeout or settings.CLAMD_TIMEOUT
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(b'zINSTREAM\0')
            for start in range(0, len(content), CHUNK):
                chunk = content[start:start + CHUNK]
                sock.sendall(struct.pack('!L', len(chunk)) + chunk)
            sock.sendall(struct.pack('!L', 0))
            reply = b''
            while not reply.endswith(b'\0') and len(reply) < 4096:
                part = sock.recv(4096)
                if not part:
                    break
                reply += part
    except OSError as exc:
        return 'ERROR', f'Scanner unavailable ({exc.__class__.__name__})'
    text = reply.rstrip(b'\0').decode('utf-8', 'replace').strip()
    if text.endswith('OK'):
        return 'CLEAN', ''
    if text.endswith('FOUND'):
        signature = text.split(':', 1)[-1].rsplit('FOUND', 1)[0].strip()
        return 'INFECTED', signature[:150]
    return 'ERROR', (text or 'Empty answer from the scanner')[:150]

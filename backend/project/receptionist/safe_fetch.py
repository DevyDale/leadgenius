"""Bounded public-web fetching with DNS pinning and redirect revalidation.

TLS/Host pinning follows https://urllib3.readthedocs.io/en/stable/advanced-usage.html#custom-sni-hostname
"""
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import certifi
import requests
import urllib3

MAX_BYTES = 2 * 1024 * 1024


def public_target(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('Use a public HTTP or HTTPS website without credentials.')
        port = parsed.port or (443 if parsed.scheme == 'https' else 80)
        if port not in (80, 443):
            raise ValueError('Only standard web ports are supported.')
        addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
        ips = [item[4][0] for item in addresses]
        if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
            raise ValueError('Private and internal network addresses are not allowed.')
        return parsed, port, ips[0]
    except (ValueError, OSError) as exc:
        raise requests.RequestException('Website must resolve to a public internet address.') from exc


def fetch_html(url, user_agent, timeout=8):
    for _ in range(5):
        parsed, port, ip = public_target(url)
        options = dict(port=port, timeout=urllib3.Timeout(connect=timeout, read=timeout), retries=False)
        if parsed.scheme == 'https':
            pool = urllib3.HTTPSConnectionPool(ip, server_hostname=parsed.hostname,
                assert_hostname=parsed.hostname, cert_reqs='CERT_REQUIRED', ca_certs=certifi.where(), **options)
        else:
            pool = urllib3.HTTPConnectionPool(ip, **options)
        response = None
        try:
            path = parsed.path or '/'
            if parsed.query:
                path += '?' + parsed.query
            response = pool.request('GET', path, headers={'Host': parsed.netloc, 'User-Agent': user_agent,
                'Accept-Encoding': 'identity'}, redirect=False, preload_content=False, assert_same_host=False)
            if response.status in (301, 302, 303, 307, 308):
                location = response.headers.get('Location')
                if not location:
                    raise requests.RequestException('Invalid website redirect.')
                url = urljoin(url, location)
                continue
            if response.status >= 400:
                raise requests.RequestException(f'Website returned HTTP {response.status}.')
            if 'text/html' not in response.headers.get('Content-Type', '').lower():
                raise requests.RequestException('Website did not return HTML.')
            if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
                raise requests.RequestException('Compressed responses are not accepted by the crawler.')
            body = response.read(MAX_BYTES + 1, decode_content=False)
            if len(body) > MAX_BYTES:
                raise requests.RequestException('Website page exceeds the 2 MB limit.')
            return body.decode('utf-8', errors='replace')
        except urllib3.exceptions.HTTPError as exc:
            raise requests.RequestException('Could not fetch website.') from exc
        finally:
            if response is not None:
                response.close()
            pool.close()
    raise requests.RequestException('Too many website redirects.')

"""Notifications to client systems: signed, tried again for 24 hours, then marked failed (ARCHITECTURE 10)."""

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from datetime import timedelta
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core import events, jobs

from .models import WebhookDelivery, WebhookEndpoint

# 30 s, 2 min, 10 min, 1 h, 3 h, 6 h, then two more: a little over 24 hours in all.
DELAYS = (30, 120, 600, 3600, 10800, 21600, 25200, 25200)
TIMEOUT = 10


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"webhook:" + settings.SECRET_KEY.encode()).digest()))


def seal(secret: str) -> str:
    return _box().encrypt(secret.encode()).decode()


def opens(sealed: str) -> bool:
    try:
        return bool(_box().decrypt(sealed.encode()))
    except InvalidToken:
        return False


class Refused(Exception):
    """The address may not be called from this server."""


def _private_allowed() -> bool:
    return settings.DEBUG  # a developer's own machine only


def check_url(url: str) -> tuple[str, str, int, str]:
    parts = urlsplit(url)
    allowed = ("https", "http") if _private_allowed() else ("https",)
    if parts.scheme not in allowed or not parts.hostname or parts.username or parts.password:
        raise Refused("scheme")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.scheme, parts.hostname, port, path


# Forms that carry an IPv4 address inside, which may be a private one.
_CARRIERS = [ipaddress.ip_network(n) for n in ("::/96", "::ffff:0:0/96", "64:ff9b::/96", "64:ff9b:1::/48", "2002::/16")]


def _public(ip: str) -> bool:
    address = ipaddress.ip_address(ip)
    return address.is_global and not address.is_multicast and not any(address in net for net in _CARRIERS)


def _addresses(host: str, port: int) -> list[str]:
    """The IPs to connect to, IPv4 first. Checked here and then used, so the name cannot change in between."""
    found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not _private_allowed() and not all(_public(ip) for ip in found):
        raise Refused("private address")
    return sorted(found, key=lambda ip: (":" in ip, ip))


def _connect(host: str, port: int, ends: float) -> socket.socket:
    """The first address that answers: a server without IPv6 cannot reach all of them."""
    problem: Exception = TimeoutError()
    for ip in _addresses(host, port)[:4]:
        if (left := ends - time.monotonic()) <= 0:
            break
        try:
            return socket.create_connection((ip, port), timeout=min(left, TIMEOUT / 2))
        except OSError as why:
            problem = why
    raise problem


def _status(sock, ends: float) -> int:
    """The first line of the answer, and no more of it."""
    line = b""
    while b"\n" not in line and len(line) < 1000:
        if (left := ends - time.monotonic()) <= 0:
            raise TimeoutError
        sock.settimeout(left)
        if not (more := sock.recv(200)):
            break
        line += more
    if not (found := re.match(rb"HTTP/1\.[01] (\d{3})\b", line)):
        raise ConnectionError("no_answer")
    return int(found[1])


def send(url: str, body: bytes, headers: dict) -> int:
    """One time limit for the whole call: a receiver that answers a byte at a time would hold the worker."""
    ends = time.monotonic() + TIMEOUT
    scheme, host, port, path = check_url(url)
    sock = _connect(host, port, ends)
    try:
        sock.settimeout(max(0.1, ends - time.monotonic()))
        if scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        connection = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
        connection.sock = sock
        connection.request("POST", path, body, headers)
        return _status(sock, ends)  # redirects are not followed
    finally:
        sock.close()


def signature(secret: str, stamp: str, body: bytes) -> str:
    return hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def queue(name: str, data: dict) -> None:
    for endpoint in WebhookEndpoint.objects.filter(active=True, events__contains=[name]):
        row = WebhookDelivery(endpoint=endpoint, event=name, data=data)
        row.save()
        jobs.enqueue("webhook.deliver", row.id)


events.listeners.append(queue)


def _failed(delivery_id, code: str) -> None:
    WebhookDelivery.objects.filter(id=delivery_id).update(status=WebhookDelivery.Status.FAILED)


@jobs.job("webhook.deliver", queue="webhooks", delays=DELAYS, failed=_failed)
def deliver(delivery_id) -> None:
    row = WebhookDelivery.objects.select_related("endpoint").filter(id=delivery_id).first()
    if row is None or row.status == WebhookDelivery.Status.DELIVERED:  # none: its document was deleted for good
        return
    if not row.endpoint.active:
        raise jobs.GiveUp("endpoint_off")
    body = json.dumps(
        {"id": str(row.id), "event": row.event, "created_at": row.created_at.isoformat(), "data": row.data},
        ensure_ascii=False,
    ).encode()
    stamp = str(int(timezone.now().timestamp()))
    secret = _box().decrypt(row.endpoint.secret.encode()).decode()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Archivah-Webhooks/1",
        "Archivah-Delivery": str(row.id),  # the same on every try: the receiver drops repeats by it
        "Archivah-Timestamp": stamp,
        "Archivah-Signature": f"sha256={signature(secret, stamp, body)}",
    }
    answer = "error"
    try:
        status = send(row.endpoint.url, body, headers)
        answer = str(status)
        if not 200 <= status < 300:
            raise ConnectionError("bad_answer")
    except Exception as why:
        if answer == "error":
            answer = type(why).__name__
        raise
    finally:
        row.tries, row.answer = row.tries + 1, answer
        if answer.startswith("2"):
            row.status, row.delivered_at = WebhookDelivery.Status.DELIVERED, timezone.now()
        row.save(update_fields=["tries", "answer", "status", "delivered_at"])


def retry(row: WebhookDelivery) -> None:
    with transaction.atomic():
        row.status = WebhookDelivery.Status.WAITING
        row.save(update_fields=["status"])
        jobs.enqueue("webhook.deliver", row.id)


def drop_old() -> None:
    """Delivered notifications carry client data; 30 days is enough to answer a question about them."""
    WebhookDelivery.unscoped.filter(
        status=WebhookDelivery.Status.DELIVERED, delivered_at__lt=timezone.now() - timedelta(days=30)
    ).delete()

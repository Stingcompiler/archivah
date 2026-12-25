"""Notifications to client systems: signed, tried again for 24 hours, then marked failed (ARCHITECTURE 10)."""

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import socket
import ssl
from datetime import timedelta
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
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


def _address(host: str, port: int) -> str:
    """The IP to connect to. Checked here and then used, so the name cannot change in between."""
    found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not _private_allowed() and any(not ipaddress.ip_address(ip).is_global for ip in found):
        raise Refused("private address")
    return sorted(found)[0]


def send(url: str, body: bytes, headers: dict) -> int:
    scheme, host, port, path = check_url(url)
    sock = socket.create_connection((_address(host, port), port), timeout=TIMEOUT)
    try:
        if scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        connection = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
        connection.sock = sock
        connection.request("POST", path, body, headers)
        return connection.getresponse().status  # redirects are not followed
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
    row = WebhookDelivery.objects.select_related("endpoint").get(id=delivery_id)
    if row.status == WebhookDelivery.Status.DELIVERED:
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

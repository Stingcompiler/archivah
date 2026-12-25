import hashlib
import uuid

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from core import jobs
from core.models import FeatureGrant, Membership, Role, Tenant, User
from core.tenancy import tenant_context

PASSWORD = "a long test password"


class Client(APIClient):
    """A signed-in device. `push` and `pull` are what the app does."""

    device_id = tenant = user = None

    def push(self, *ops, status=200):
        response = self.post("/api/v1/sync/push", {"ops": list(ops)}, format="json")
        assert response.status_code == status, response.content
        return response.json().get("results")

    def ask(self, method, path, body=None, status=200, **headers):
        """A JSON request. A create gets an idempotency key unless the test gives one."""
        headers = {"Idempotency-Key": str(uuid.uuid4())} | {k.replace("_", "-"): v for k, v in headers.items()}
        response = getattr(self, method)(f"/api/v1/{path}", body, format="json", headers=headers)
        assert response.status_code == status, (response.status_code, response.content.decode()[:500])
        return response.json() if response["Content-Type"].startswith("application/json") else response.content

    def upload(self, content, purpose="", status=200, key=None):
        """The whole upload conversation. Returns (file id, the capture's id)."""
        key = str(key or uuid.uuid7())
        mark = hashlib.sha256(content).hexdigest()
        start = self.ask(
            "post", "uploads", {"size": len(content), "sha256": mark, "purpose": purpose}, 201, Idempotency_Key=key
        )
        for n in range(start["parts"]):
            part = content[n * start["part_size"] : (n + 1) * start["part_size"]]
            self.put(f"/api/v1/uploads/{start['id']}/parts/{n}", part, content_type="application/octet-stream")
        return self.ask("post", f"uploads/{start['id']}/complete", status=status).get("file_id"), key

    def pull(self, scope="notes", since=0):
        response = self.get("/api/v1/sync/pull", {"scope": scope, "since": since})
        assert response.status_code == 200, response.content
        return response.json()


def op(kind, entity_id=None, op_id=None, **payload):
    return {
        "op_id": str(op_id or uuid.uuid7()),
        "type": kind,
        "entity_id": str(entity_id or uuid.uuid7()),
        "payload": payload,
        "created_at_device": "2026-12-25T08:00:00Z",
    }


@pytest.fixture(autouse=True)
def _fresh(settings, tmp_path):
    cache.clear()  # rate limits
    settings.MEDIA_ROOT = tmp_path
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def sign_in(db):
    """sign_in("a", "sara", role) -> Client, creating the tenant and the user when new."""
    tenants = {}

    def make(tenant="a", name="sara", role=Role.ADMIN, client_id=None):
        if tenant not in tenants:
            tenants[tenant] = Tenant.objects.create(name=tenant)
            with tenant_context(tenants[tenant].id):
                for key in ("payments", "documents", "invoices"):
                    FeatureGrant(key=key).save()
        home = tenants[tenant]
        login = f"{name}@example.test"
        user = User.objects.filter(login=login).first() or User.objects.create_user(login, PASSWORD, name)
        with tenant_context(home.id):
            if not Membership.objects.filter(user=user).exists():
                Membership(user=user, role=role).save()
        client = Client()
        response = client.post(
            "/api/v1/session",
            {
                "login": login,
                "password": PASSWORD,
                "client_id": str(client_id or uuid.uuid7()),
                "tenant_id": str(home.id),
            },
            format="json",
        )
        assert response.status_code == 200, response.content
        client.device_id, client.tenant, client.user = response.json()["device_id"], home, user
        return client

    return make


@pytest.fixture
def work(django_capture_on_commit_callbacks):
    """Runs every waiting job, as the workers would."""
    return jobs.run_all

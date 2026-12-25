import uuid

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from core.models import Membership, Role, Tenant, User
from core.tenancy import tenant_context

PASSWORD = "a long test password"


class Client(APIClient):
    """A signed-in device. `push` and `pull` are what the app does."""

    device_id = tenant = user = None

    def push(self, *ops, status=200):
        response = self.post("/api/v1/sync/push", {"ops": list(ops)}, format="json")
        assert response.status_code == status, response.content
        return response.json().get("results")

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
        home = tenants.get(tenant) or tenants.setdefault(tenant, Tenant.objects.create(name=tenant))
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

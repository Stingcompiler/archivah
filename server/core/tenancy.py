"""Tenant isolation (D9, R9). Queries fail closed: no current tenant, no rows and no query."""

import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import models

_tenant: ContextVar[uuid.UUID | None] = ContextVar("tenant", default=None)


class NoTenant(RuntimeError):
    """A tenant table was used outside a tenant context."""


class WrongTenant(RuntimeError):
    """A row of one tenant was written inside another tenant's context."""


def current_tenant_id() -> uuid.UUID:
    if (tenant_id := _tenant.get()) is None:
        raise NoTenant
    return tenant_id


def enter_tenant(tenant_id):
    return _tenant.set(tenant_id)


def leave_tenant(token) -> None:
    _tenant.reset(token)


@contextmanager
def tenant_context(tenant_id):
    token = enter_tenant(tenant_id)
    try:
        yield
    finally:
        leave_tenant(token)


class TenantManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(tenant_id=current_tenant_id())


class TenantModel(models.Model):
    """Every business table: a UUIDv7 id and its tenant (I4)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    tenant = models.ForeignKey("core.Tenant", on_delete=models.PROTECT, related_name="+")

    objects = TenantManager()
    # For work that is about no single tenant: login, invariant checks. Never in an endpoint.
    unscoped = models.Manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.tenant_id is None:
            self.tenant_id = current_tenant_id()
        elif self.tenant_id != current_tenant_id():
            raise WrongTenant
        super().save(*args, **kwargs)

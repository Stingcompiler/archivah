import io

import pytest
from django.core.management import CommandError, call_command

from core.models import Membership, User


def add(monkeypatch, password="a long test password", **options):
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    out = io.StringIO()
    call_command(
        "add_member",
        **({"tenant": "مؤسسة", "login": "Sara@Example.test", "name": "سارة", "password_stdin": True} | options),
        stdout=out,
    )
    return out.getvalue().split()[-1]


def test_add_member(db, monkeypatch):
    tenant = add(monkeypatch)
    assert User.objects.get().login == "sara@example.test"
    with pytest.raises(CommandError):
        add(monkeypatch, tenant=tenant)  # twice in one tenant
    add(monkeypatch, tenant=tenant, login="٠٩١٢٣٤٥٦٧٨", role="entry")
    assert sorted(Membership.unscoped.values_list("role", flat=True)) == ["admin", "entry"]
    with pytest.raises(CommandError):
        add(monkeypatch, tenant=tenant, login="x@example.test", password="short")
    assert User.objects.count() == 2


def test_check_invariants(db, capsys):
    call_command("check_invariants")
    assert capsys.readouterr().out.count("ok") == 3

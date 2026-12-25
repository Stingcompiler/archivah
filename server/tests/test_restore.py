"""What must be true of a database that came back from a backup. The scripts themselves: tools/backup/test.sh."""

import pytest
from django.contrib.sessions.models import Session
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command

from core.models import AuditEntry, FileObject, Restoration
from core.tenancy import tenant_context
from links.models import WebhookEndpoint
from links.webhooks import seal

from .conftest import op

TAKEN = "2026-12-24T02:30:00.123456+03:00"


def restore():
    call_command("after_restore", taken_at=TAKEN)


def test_everyone_signs_in_again_and_devices_see_another_server(sign_in):
    phone = sign_in()
    assert phone.ask("get", "session")["epoch"] == ""
    phone.push(op("note.create", body="x"))
    restore()
    assert not Session.objects.exists()
    assert phone.ask("get", "session")["signed_in"] is False
    first = sign_in().ask("get", "session")["epoch"]
    restore()  # from the same backup, and still not the same server
    assert sign_in().ask("get", "session")["epoch"] not in ("", first)
    assert Restoration.objects.count() == 2
    assert AuditEntry.unscoped.filter(action="server.restored", tenant=phone.tenant).count() == 2


def test_a_missing_or_changed_file_is_found(sign_in, capsys):
    phone = sign_in()
    phone.upload(b"%PDF-1.4\n%%EOF\n" + b"0" * 50, "document", status=200)
    file = FileObject.unscoped.get()
    restore()
    assert "files checked: 1" in capsys.readouterr().out
    was = default_storage.open(file.storage_key).read()
    path = default_storage.path(file.storage_key)
    with open(path, "wb") as f:
        f.write(was[:-1] + b"!")  # the same size
    with pytest.raises(CommandError, match="1 files"):
        restore()
    default_storage.delete(file.storage_key)
    with pytest.raises(CommandError, match="1 files"):
        restore()


def test_another_secret_key_is_noticed(sign_in, settings):
    with tenant_context(sign_in().tenant.id):
        WebhookEndpoint(url="https://example.test/", secret=seal("s"), events=[]).save()
    restore()
    settings.SECRET_KEY = "another key, as when the old one was lost"
    with pytest.raises(CommandError, match="ARCHIVAH_SECRET_KEY"):
        restore()


@pytest.mark.parametrize("bad", ["yesterday", "2026-12-24T02:30:00"])
def test_the_time_of_the_backup_is_exact(db, bad):
    with pytest.raises(CommandError):
        call_command("after_restore", taken_at=bad)

"""tools/backup, run as cron runs it: its own database, its own repository, and then things go wrong."""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

SERVER = Path(__file__).resolve().parent.parent
TOOLS = SERVER.parent / "tools" / "backup"
pytestmark = pytest.mark.skipif(not shutil.which("restic"), reason="restic is not installed")

SEED = """
import hashlib, uuid
from rest_framework.test import APIClient
from core.models import Tenant, User, Membership
from core.tenancy import tenant_context
client = APIClient(HTTP_HOST="localhost")
tenant = Tenant.objects.create(name="مؤسسة")
user = User.objects.create_user("backup@example.test", "a long test password", "سارة")
with tenant_context(tenant.id):
    Membership(user=user, role="admin").save()
def ask(method, path, body, **more):
    r = getattr(client, method)("/api/v1/" + path, body, **({"format": "json"} | more))
    assert r.status_code < 300, r.content
    return r.json()
ask("post", "session", {"login": user.login, "password": "a long test password", "client_id": str(uuid.uuid7())})
for n in range(3):
    content = b"%PDF-1.4\\n%%EOF\\n" + str(n).encode() * 300_000
    key = {"Idempotency-Key": str(uuid.uuid7())}
    mark = hashlib.sha256(content).hexdigest()
    up = ask("post", "uploads", {"size": len(content), "sha256": mark, "purpose": "document"}, headers=key)
    ask("put", f"uploads/{up['id']}/parts/0", content, format=None, content_type="application/octet-stream")
    ask("post", f"uploads/{up['id']}/complete", {})
ask("post", "sync/push", {"ops": [{"op_id": str(uuid.uuid7()), "type": "note.create", "entity_id": str(uuid.uuid7()),
    "payload": {"body": "ملاحظة"}, "created_at_device": "2026-12-25T08:00:00Z"}]})
"""


@pytest.fixture
def site(tmp_path):
    """A server with data, and a repository with one backup of it."""
    name = f"archivah_backup_{os.getpid()}_{time.monotonic_ns() % 10**6}"
    media, repository, work = tmp_path / "media", tmp_path / "repository", tmp_path / "work"
    media.mkdir()
    env = os.environ | {
        "ARCHIVAH_DB_NAME": name,
        "ARCHIVAH_MEDIA": str(media),
        "ARCHIVAH_BACKUP_WORK": str(work),
        "RESTIC_REPOSITORY": str(repository),
        "RESTIC_PASSWORD": "tests only",
        "RESTIC_CACHE_DIR": str(tmp_path / "cache"),
        "PGHOST": "127.0.0.1",
        "PGPORT": os.environ.get("ARCHIVAH_DB_PORT", "54330"),
        "PGUSER": "archivah",
        "LC_ALL": "C",
    }

    def run(*command, code=0, **more):
        done = subprocess.run([str(c) for c in command], env=env | more, cwd=SERVER, capture_output=True, text=True)
        assert bool(done.returncode) == bool(code), done.stdout + done.stderr
        return done.stdout + done.stderr

    def sql(query, database=name):
        return run("psql", "-XqtA", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", query).strip()

    made = [name]
    run("createdb", name)
    try:
        run("uv", "run", "python", "manage.py", "migrate", "-v", "0")
        run("uv", "run", "python", "manage.py", "shell", "-v", "0", "-c", SEED)
        run(TOOLS / "backup.sh", "init")
        run(TOOLS / "backup.sh")
        yield SimpleNamespace(name=name, media=media, repository=repository, work=work, run=run, sql=sql, made=made)
    finally:
        for database in made:
            run("dropdb", "--if-exists", "--force", database)


def contents(site, database):
    """Every table's rows, but for those a restore changes on purpose, and the note that the backup is done."""
    tables = site.sql("select tablename from pg_tables where schemaname = 'public' order by 1", database).split()
    skip = {"django_session", "core_restoration", "core_auditentry", "core_pulse"}
    return {
        t: site.sql(f"select count(*), md5(string_agg(t::text, '|' order by t::text)) from {t} t", database)
        for t in tables if t not in skip
    }  # fmt: skip


def schema(site, database):
    """PostgreSQL writes the casts of a reloaded rule in another place: they are left out, the rules are not."""
    said = site.run("pg_dump", "--schema-only", "--no-owner", database)
    return re.sub(r"(?m)^\\(un)?restrict .*$|::character varying|::text|[()\[\]]", "", said)


def files(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def pulse(site, name):
    """What monitoring sees: did it ever go well, and is the last word a failure?"""
    return site.sql(
        "select ok_at is not null, coalesce(failed_at > ok_at, failed_at is not null) "
        f"from core_pulse where name = '{name}'"
    )


def test_everything_comes_back_and_nothing_is_written_over(site, tmp_path):
    new, media = site.name + "_new", tmp_path / "restored"
    site.made.append(new)
    said = site.run(TOOLS / "restore.sh", "to", new, media)
    assert "files checked: 3" in said and "I12: ok" in said
    assert len(files(site.media)) >= 3 and files(media) == files(site.media)
    assert contents(site, new) == contents(site, site.name)
    assert schema(site, new) == schema(site, site.name)  # the triggers and constraints too
    assert site.sql("select count(*) from django_session", new) == "0"
    assert not list(site.work.iterdir())  # the dump is not left lying in the open

    before = contents(site, new)
    assert "Nothing was changed" in site.run(TOOLS / "restore.sh", "to", new, tmp_path / "other", code=1)
    assert "Nothing was changed" in site.run(TOOLS / "restore.sh", "to", site.name + "_x", site.media, code=1)
    assert contents(site, new) == before and not (tmp_path / "other").exists()
    assert site.sql(f"select count(*) from pg_database where datname = '{site.name}_x'") == "0"


def test_the_drill_leaves_nothing_and_finds_a_lost_file(site):
    assert (pulse(site, "backup"), pulse(site, "drill")) == ("t|f", "")
    drills = "select count(*) from pg_database where datname like 'archivah_drill_%'"
    assert "drill passed" in site.run(TOOLS / "restore.sh", "drill")
    next(p for p in site.media.rglob("*") if p.is_file()).unlink()
    site.run(TOOLS / "backup.sh")
    assert pulse(site, "drill") == "t|f"
    said = site.run(TOOLS / "restore.sh", "drill", code=1)
    assert pulse(site, "drill") == "t|t"
    assert "1 files are missing or damaged" in said and "drill passed" not in said
    assert "drill passed" in site.run(TOOLS / "restore.sh", "drill", first(site))  # the earlier one is still whole
    assert not list(site.work.iterdir())
    assert site.sql(drills + f" and datname like '%{os.getpid()}%'") == "0"


def first(site):
    return json.loads(site.run("restic", "snapshots", "--json"))[0]["id"]


def test_damage_and_a_wrong_password_are_failures(site):
    site.run(TOOLS / "backup.sh", code=1, RESTIC_PASSWORD="wrong")
    assert pulse(site, "backup") == "t|t"
    site.run(TOOLS / "restore.sh", "drill", code=1, RESTIC_PASSWORD="wrong")
    for pack in (site.repository / "data").rglob("*"):
        if pack.is_file():
            pack.chmod(0o600)
            broken = bytearray(pack.read_bytes())
            broken[len(broken) // 2] ^= 0xFF
            pack.write_bytes(broken)
    said = site.run(TOOLS / "restore.sh", "drill", code=1)
    assert "drill passed" not in said
    assert not list(site.work.iterdir())


def test_a_failed_backup_is_not_taken_for_a_good_one(site):
    assert "no backup found" in site.run(TOOLS / "restore.sh", "drill", "0123456789", code=1)
    before = first(site)
    site.run(TOOLS / "backup.sh", code=1, ARCHIVAH_DB_NAME="no_such_database")
    site.run(TOOLS / "backup.sh", code=1, ARCHIVAH_MEDIA="/no/such/folder")
    (site.work / "empty").mkdir()
    assert "names some" in site.run(TOOLS / "backup.sh", code=1, ARCHIVAH_MEDIA=str(site.work / "empty"))
    unreadable = next(p for p in site.media.rglob("*") if p.is_file())
    unreadable.chmod(0)
    assert "not complete" in site.run(TOOLS / "backup.sh", code=1)
    unreadable.chmod(0o600)
    assert pulse(site, "backup") == "t|t"
    site.run(TOOLS / "backup.sh")
    assert pulse(site, "backup") == "t|f"
    assert "hours ago" in site.run(TOOLS / "backup.sh", "status")
    assert first(site) == before  # the good one was kept


def test_what_production_refuses(site):
    production = {"ARCHIVAH_ENV": "production", "ARCHIVAH_DB_USER": "archivah", "ARCHIVAH_DB_HOST": "127.0.0.1",
                  "ARCHIVAH_DB_PORT": os.environ.get("ARCHIVAH_DB_PORT", "54330")}  # fmt: skip
    assert "on this machine" in site.run(TOOLS / "backup.sh", code=1, **production)
    site.run(TOOLS / "backup.sh", ARCHIVAH_BACKUP_LOCAL="1", **production)
    assert "ARCHIVAH_DB_NAME is required" in site.run(
        TOOLS / "backup.sh", code=1, **production | {"ARCHIVAH_DB_NAME": ""}
    )

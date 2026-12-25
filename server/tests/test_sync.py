import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection

from core.models import AuditEntry, ChangeLog, Note, Role, SyncConflict

from .conftest import op


def bodies(client):
    return [c["data"]["body"] for c in client.pull()["changes"]]


def open_conflicts(client):
    return [c["data"] for c in client.pull("conflicts:mine")["changes"] if c["data"]["status"] == "open"]


def test_a_note_reaches_another_device_once(sign_in):
    phone, desk = sign_in(), sign_in()
    create = op("note.create", body="  من المخزن  ")
    [first] = phone.push(create)
    assert (first["status"], first["entity"]["version"], first["entity"]["body"]) == ("applied", 1, "من المخزن")
    [again] = phone.push(create)  # the answer was lost, so the phone sends it again
    assert (again["status"], again["original"]) == ("duplicate", "applied")
    assert again["entity"] == first["entity"]
    assert bodies(desk) == ["من المخزن"]


def test_a_cut_batch_keeps_what_it_finished(sign_in, monkeypatch):
    phone = sign_in()
    phone.raise_request_exception = False
    ops = [op("note.create", body=str(n)) for n in range(3)]
    real = Note.save

    def fail_on_last(self, *args, **kwargs):
        if self.body == "2":
            raise RuntimeError("power cut")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Note, "save", fail_on_last)
    phone.push(*ops, status=500)
    monkeypatch.undo()
    assert [r["status"] for r in phone.push(*ops)] == ["duplicate", "duplicate", "applied"]
    assert bodies(phone) == ["0", "1", "2"]


def test_a_reused_op_id_with_other_content_is_refused(sign_in):
    phone, shared = sign_in(), uuid.uuid7()
    phone.push(op("note.create", op_id=shared, body="one"))
    [answer] = phone.push(op("note.create", op_id=shared, body="two"))
    assert (answer["status"], answer["code"]) == ("rejected", "op_id_reused")
    assert bodies(phone) == ["one"]


@pytest.mark.parametrize(
    "bad, code",
    [
        (op("note.create", body=""), "invalid_payload"),
        (op("note.create", body="a\x00b"), "invalid_payload"),
        (op("note.create", body="x" * 4001), "invalid_payload"),
        (op("note.update", body="x"), "invalid_payload"),
        (op("note.update", body="x", base_version=1), "not_found"),
        (op("claim.confirm"), "unknown_op"),
        (op("note.create", uuid.uuid4(), body="x"), "invalid_op"),
    ],
)
def test_bad_operations_are_refused_one_by_one(sign_in, bad, code):
    phone = sign_in()
    results = phone.push(bad, op("note.create", body="good"))
    assert [(r["status"], r.get("code")) for r in results] == [("rejected", code), ("applied", None)]
    assert bodies(phone) == ["good"]


@pytest.mark.parametrize("ops", [None, "x", [1], [{}], [{"op_id": "x"}]])
def test_unreadable_batches_answer_with_an_error(sign_in, ops):
    response = sign_in().post("/api/v1/sync/push", {"ops": ops}, format="json")
    assert response.status_code == 400 and response.json()["code"] == "invalid"


def test_a_reviewer_reads_and_cannot_write(sign_in):
    sign_in().push(op("note.create", body="x"))
    reviewer = sign_in(name="huda", role=Role.REVIEWER)
    assert bodies(reviewer) == ["x"]
    assert reviewer.push(op("note.create", body="y"))[0]["code"] == "permission_denied"


def test_pull_after_a_long_absence_comes_in_pages(sign_in, settings):
    settings.ARCHIVAH = settings.ARCHIVAH | {"SYNC_PAGE": 2}
    phone, desk = sign_in(), sign_in()
    creates = [op("note.create", body=str(n)) for n in range(5)]
    phone.push(*creates, op("note.update", creates[0]["entity_id"], body="0b", base_version=1))
    seen, since, pages = {}, 0, 0
    while True:
        page = desk.pull(since=since)
        seen |= {c["id"]: c["data"]["body"] for c in page["changes"]}
        since, pages = page["next"], pages + 1
        if not page["more"]:
            break
    assert sorted(seen.values()) == ["0b", "1", "2", "3", "4"] and pages == 3
    assert desk.pull(since=since) == {"changes": [], "next": since, "more": False}


def test_offline_edits_of_one_note_follow_each_other(sign_in):
    phone = sign_in()
    create = op("note.create", body="1")
    second = op("note.update", create["entity_id"], body="2", after_op=create["op_id"])
    third = op("note.update", create["entity_id"], body="3", after_op=second["op_id"])
    assert [r["status"] for r in phone.push(create, second, third)] == ["applied"] * 3
    assert Note.unscoped.get().version == 3
    assert not SyncConflict.unscoped.exists()


def conflict(sign_in):
    """The desk changed the note while the phone was offline."""
    phone, desk = sign_in(), sign_in(name="omar")
    create = op("note.create", body="old")
    phone.push(create)
    note = create["entity_id"]
    desk.push(op("note.update", note, body="desk", base_version=1))
    late = op("note.update", note, body="phone", base_version=1)
    [answer] = phone.push(late)
    assert (answer["status"], answer["entity"]["body"]) == ("conflict", "desk")
    return phone, desk, note, late


def test_a_conflict_is_kept_for_its_user_and_nothing_is_overwritten(sign_in):
    phone, desk, _, late = conflict(sign_in)
    [mine] = open_conflicts(phone)
    assert (mine["mine"], mine["server"]) == ("phone", "desk")
    assert open_conflicts(desk) == []
    assert phone.push(late)[0]["original"] == "conflict"
    assert len(open_conflicts(phone)) == 1


@pytest.mark.parametrize("choice, body, status", [("mine", "phone", "kept_mine"), ("server", "desk", "took_server")])
def test_the_user_resolves_a_conflict(sign_in, choice, body, status):
    phone, desk, *_ = conflict(sign_in)
    [open_one] = open_conflicts(phone)
    assert desk.push(op("conflict.resolve", open_one["id"], choice=choice))[0]["code"] == "not_found"
    [answer] = phone.push(op("conflict.resolve", open_one["id"], choice=choice))
    assert (answer["status"], answer["entity"]["status"]) == ("applied", status)
    assert bodies(desk) == [body] and open_conflicts(phone) == []
    assert phone.push(op("conflict.resolve", open_one["id"], choice=choice))[0]["code"] == "already_resolved"


def test_keeping_mine_over_a_value_never_seen_asks_again(sign_in):
    phone, desk, note, _ = conflict(sign_in)
    [first] = open_conflicts(phone)
    desk.push(op("note.update", note, body="desk again", base_version=2))
    assert phone.push(op("conflict.resolve", first["id"], choice="mine"))[0]["status"] == "conflict"
    [second] = open_conflicts(phone)
    assert (second["mine"], second["server"]) == ("phone", "desk again") and second["id"] != first["id"]
    assert bodies(desk) == ["desk again"]


def test_an_edit_after_a_conflicted_one_leaves_one_question(sign_in):
    phone, _, note, late = conflict(sign_in)
    assert phone.push(op("note.update", note, body="phone 2", after_op=late["op_id"]))[0]["status"] == "conflict"
    [only] = open_conflicts(phone)
    assert only["mine"] == "phone 2"
    assert set(AuditEntry.unscoped.filter(entity_type="syncconflict").values_list("action", flat=True)) == {
        "conflict.opened",
        "conflict.superseded",
    }


def test_the_same_change_from_two_people_is_not_a_conflict(sign_in):
    phone, desk = sign_in(), sign_in(name="omar")
    create = op("note.create", body="old")
    phone.push(create)
    for client in (desk, phone):
        assert client.push(op("note.update", create["entity_id"], body="new", base_version=1))[0]["status"] == "applied"
    assert Note.unscoped.get().version == 2


@pytest.mark.django_db(transaction=True)
def test_parallel_copies_run_once_and_numbers_have_no_gap(sign_in):
    devices = [sign_in() for _ in range(6)]
    same = op("note.create", body="same")

    def send(client):
        try:
            return client.push(same, *[op("note.create", body="own") for _ in range(5)])
        finally:
            connection.close()

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(send, devices))
    assert sorted(r[0]["status"] for r in results) == ["applied"] + ["duplicate"] * 5
    assert Note.unscoped.count() == 31
    seqs = list(ChangeLog.unscoped.order_by("seq").values_list("seq", flat=True))
    assert seqs == list(range(1, 32))


@pytest.mark.django_db(transaction=True)
def test_parallel_edits_never_overwrite_each_other(sign_in):
    devices = [sign_in(name=f"user{n}") for n in range(6)]
    create = op("note.create", body="0")
    devices[0].push(create)

    def edit(pair):
        try:
            return pair[1].push(op("note.update", create["entity_id"], body=f"by {pair[0]}", base_version=1))
        finally:
            connection.close()

    with ThreadPoolExecutor(6) as pool:
        statuses = sorted(r[0]["status"] for r in pool.map(edit, enumerate(devices)))
    assert statuses == ["applied"] + ["conflict"] * 5
    assert Note.unscoped.get().version == 2 and SyncConflict.unscoped.count() == 5


def test_half_an_emoji_is_refused_alone(sign_in):
    a = sign_in()
    good, bad = op("note.create", body="سليمة"), op("note.create", body="\ud83d")
    sent = a.post("/api/v1/sync/push", json.dumps({"ops": [bad, good]}), content_type="application/json")
    assert [r["status"] for r in sent.json()["results"]] == ["rejected", "applied"]

import hashlib
import io

import pytest
from django.core.files.storage import default_storage
from PIL import Image

from core.models import AuditEntry, FileObject, Role

API = "/api/v1/uploads"


def begin(client, data, key="key-0000001"):
    return client.post(
        API,
        {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        format="json",
        headers={"Idempotency-Key": key},
    )


def send(client, upload, data, number):
    size = upload["part_size"]
    return client.put(
        f"{API}/{upload['id']}/parts/{number}",
        data=data[number * size : (number + 1) * size],
        content_type="application/octet-stream",
    )


def store(client, data, key="key-0000001"):
    upload = begin(client, data, key).json()
    for number in range(upload["parts"]):
        assert send(client, upload, data, number).status_code == 200
    response = client.post(f"{API}/{upload['id']}/complete")
    assert response.status_code == 200, response.content
    return response.json()


def photo(kind="JPEG", size=(60, 30), **save):
    out = io.BytesIO()
    Image.effect_noise(size, 60).convert("RGB").save(out, kind, **save)
    return out.getvalue()


def read(client, file_id):
    link = client.get(f"/api/v1/files/{file_id}/link").json()["url"]
    return client.get(link), link


def test_an_upload_continues_where_it_stopped(sign_in, settings):
    settings.ARCHIVAH["UPLOAD_PART_BYTES"], before = 1000, settings.ARCHIVAH["UPLOAD_PART_BYTES"]
    try:
        phone, data = sign_in(), b"%PDF-1.4 " + bytes(range(256)) * 10
        upload = begin(phone, data).json()
        assert upload["parts"] == 3
        send(phone, upload, data, 0), send(phone, upload, data, 2)
        early = phone.post(f"{API}/{upload['id']}/complete")
        assert (early.status_code, early.json()["details"]["received"]) == (409, [0, 2])
        again = begin(phone, data)  # the app restarted: same key, same upload
        assert (again.status_code, again.json()["id"], again.json()["received"]) == (200, upload["id"], [0, 2])
        assert send(phone, upload, b"short", 1).status_code == 400
        send(phone, upload, data, 1)
        done = phone.post(f"{API}/{upload['id']}/complete").json()
        assert phone.post(f"{API}/{upload['id']}/complete").json() == done
        assert FileObject.unscoped.count() == 1
        assert AuditEntry.unscoped.filter(action="file.stored").count() == 1
        response, _ = read(phone, done["file_id"])
        assert b"".join(response.streaming_content) == data
    finally:
        settings.ARCHIVAH["UPLOAD_PART_BYTES"] = before


def test_a_photo_loses_its_metadata_and_keeps_its_direction(sign_in):
    exif = Image.Exif()
    exif[0x0112] = 6  # rotated by the camera
    exif[0x010E] = "SECRET-PLACE"
    exif.get_ifd(0x8825)[1] = "N"
    data = photo(exif=exif)
    assert b"SECRET-PLACE" in data
    phone = sign_in()
    response, _ = read(phone, store(phone, data)["file_id"])
    clean = b"".join(response.streaming_content)
    image = Image.open(io.BytesIO(clean))
    assert b"SECRET-PLACE" not in clean and not image.getexif()
    assert image.size == (30, 60)


def test_a_screenshot_stays_exact(sign_in):
    data = photo("PNG")
    phone = sign_in()
    response, _ = read(phone, store(phone, data)["file_id"])
    clean = Image.open(io.BytesIO(b"".join(response.streaming_content)))
    assert clean.format == "PNG" and clean.tobytes() == Image.open(io.BytesIO(data)).tobytes()


@pytest.mark.parametrize("data", [b"hello", b"<svg onload='x'/>", photo()[:200], photo("GIF")])
def test_other_files_are_refused(sign_in, data):
    phone = sign_in()
    upload = begin(phone, data).json()
    send(phone, upload, data, 0)
    response = phone.post(f"{API}/{upload['id']}/complete")
    assert (response.status_code, response.json()["code"]) == (422, "unreadable_file")
    assert not FileObject.unscoped.exists()


def test_a_huge_image_is_refused_before_it_is_opened(sign_in, settings, monkeypatch):
    monkeypatch.setitem(settings.ARCHIVAH, "IMAGE_MAX_PIXELS", 100)
    phone, data = sign_in(), photo()
    upload = begin(phone, data).json()
    send(phone, upload, data, 0)
    assert phone.post(f"{API}/{upload['id']}/complete").json()["code"] == "unreadable_file"


def test_a_damaged_upload_is_refused(sign_in):
    phone, data = sign_in(), photo()
    upload = begin(phone, data).json()
    send(phone, upload, data[:-1] + b"x", 0)
    assert phone.post(f"{API}/{upload['id']}/complete").json()["code"] == "checksum_mismatch"
    send(phone, upload, data, 0)  # sending the part again repairs it
    assert phone.post(f"{API}/{upload['id']}/complete").status_code == 200


def test_upload_rules(sign_in):
    phone, data = sign_in(), photo()
    assert phone.post(API, {"size": 1, "sha256": "0" * 64}, format="json").json()["code"] == "idempotency_key_required"
    begin(phone, data)
    assert begin(phone, data + b"x").json()["code"] == "idempotency_key_reused"
    big = phone.post(API, {"size": 10**9, "sha256": "0" * 64}, format="json", headers={"Idempotency-Key": "k" * 9})
    assert big.json()["code"] == "invalid"
    assert begin(sign_in(name="huda", role=Role.REVIEWER), data, "key-0000002").status_code == 403
    other = sign_in(name="omar")  # same tenant, not their upload
    upload = begin(phone, data).json()
    assert other.get(f"{API}/{upload['id']}").status_code == 404


def test_links_are_short_lived(sign_in, monkeypatch, settings):
    phone = sign_in()
    file_id = store(phone, photo())["file_id"]
    response, link = read(phone, file_id)
    assert response["Cache-Control"] == "private, no-store" and response["X-Content-Type-Options"] == "nosniff"
    assert phone.get(link[:-1] + ("a" if link[-1] != "a" else "b")).status_code == 403
    monkeypatch.setitem(settings.ARCHIVAH, "FILE_LINK_SECONDS", -1)
    assert phone.get(link).json()["code"] == "link_expired"


@pytest.mark.django_db(transaction=True)
def test_parts_are_cleared_after_completion(sign_in):
    phone, data = sign_in(), photo()
    upload = begin(phone, data).json()
    send(phone, upload, data, 0)
    folder = f"{phone.tenant.id}/parts/{upload['id']}"
    assert default_storage.listdir(folder)[1] == ["0"]
    phone.post(f"{API}/{upload['id']}/complete")
    assert default_storage.listdir(folder)[1] == []

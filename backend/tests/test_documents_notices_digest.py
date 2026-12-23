"""Document vault, notice read receipts, and the morning admin digest."""
import asyncio
import base64
import os
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi import HTTPException

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_docs_digest_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:docs-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "docs-digest-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-docs-uploads")

from conftest import TINY_JPEG_B64

IST = ZoneInfo("Asia/Kolkata")
DAY = datetime.now(IST).date()
TINY_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"
TINY_WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"test"
PDF_B64 = base64.b64encode(TINY_PDF).decode()
WEBP_B64 = base64.b64encode(TINY_WEBP).decode()


def _at(hour, minute):
    return datetime.combine(DAY, time(hour, minute), IST).astimezone(timezone.utc).isoformat()


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


async def _seed(database):
    now = datetime.now(timezone.utc).isoformat()
    people = [
        ("ada", "employee", "DocAlpha", "Ada Alpha", {"shift_start": "09:00", "shift_end": "18:00"}),
        ("noa", "employee", "DocAlpha", "Noa Alpha", {"shift_start": "09:00", "shift_end": "18:00"}),
        ("avi", "employee", "DocAlpha", "Avi Alpha", {"shift_start": "09:00", "shift_end": "18:00"}),
        ("ben", "employee", "DocBeta", "Ben Beta", {"shift_start": "09:00", "shift_end": "18:00"}),
        ("pat", "employee", "DocAlpha", "Pat Pending", {"pending_invite": True}),
        ("sam", "sub_admin", "DocAlpha", "Sam Alpha", {"managed_sites": ["DocAlpha"]}),
        ("sid", "sub_admin", "DocBeta", "Sid Beta", {"managed_sites": ["DocBeta"]}),
        ("amy", "admin", None, "Amy Admin", {}),
    ]
    for user_id, role, site, name, extra in people:
        await database.users.insert_one({
            "user_id": user_id,
            "email": f"{user_id}@docs.example",
            "name": name,
            "role": role,
            "site": site,
            "timezone": "Asia/Kolkata",
            "managed_sites": extra.get("managed_sites") or [],
            "managed_departments": [],
            "pending_invite": extra.get("pending_invite", False),
            "shift_start": extra.get("shift_start"),
            "shift_end": extra.get("shift_end"),
            "created_at": now,
            "must_change_password": False,
        })
        await database.user_sessions.insert_one({
            "user_id": user_id,
            "session_token": f"tok_{user_id}",
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            "created_at": now,
        })
    for name in ("DocAlpha", "DocBeta"):
        await database.sites.insert_one({"unit_id": f"site_{name}", "name": name, "created_at": now})
    week = {str(i): {"working": True, "start": "09:00", "end": "18:00", "break_minutes": 60} for i in range(7)}
    await database.work_schedules.insert_one({
        "user_id": "ada", "grace_minutes": 5, "week": week, "updated_at": now,
    })
    await database.attendance.insert_many([
        {
            "record_id": "att_ada", "user_id": "ada", "date": DAY.isoformat(),
            "check_in": _at(9, 25), "check_out": None, "late_by_minutes": 99, "status": "on_duty",
        },
        {
            "record_id": "att_noa", "user_id": "noa", "date": DAY.isoformat(),
            "check_in": _at(9, 20), "check_out": None, "late_by_minutes": 99, "status": "on_duty",
        },
    ])
    await database.leave_requests.insert_many([
        {
            "leave_id": "lv_ben", "user_id": "ben", "status": "approved",
            "start_date": DAY.isoformat(), "end_date": DAY.isoformat(), "type_name": "Leave",
        },
        {
            "leave_id": "lv_avi", "user_id": "avi", "status": "pending",
            "start_date": DAY.isoformat(), "end_date": DAY.isoformat(), "type_name": "Leave",
        },
    ])
    await database.regularizations.insert_one({
        "request_id": "reg_ben", "user_id": "ben", "date": DAY.isoformat(),
        "status": "pending", "check_in": "09:00", "check_out": "18:00", "reason": "Forgot",
    })
    await database.bank_change_requests.insert_one({
        "request_id": "bank_ada", "user_id": "ada", "status": "pending",
        "account_number": "1234567890", "ifsc": "HDFC0001234",
    })
    for user_id, endpoint in (("amy", "https://push.example/amy"), ("sam", "https://push.example/sam"), ("sid", "https://push.example/sid")):
        await database.push_subscriptions.insert_one({
            "user_id": user_id, "endpoint": endpoint, "keys": {"p256dh": "k", "auth": "a"},
        })


@pytest.fixture(scope="module")
def api():
    from mongomock_motor import AsyncMongoMockClient
    import server
    server.LOCAL_STORAGE_DIR = Path("/tmp/kelasa-docs-uploads")
    server.LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    server.db = AsyncMongoMockClient()["kelasa_docs_digest_test"]
    asyncio.run(_seed(server.db))
    from fastapi.testclient import TestClient
    original_push = server.push_to_subscriptions
    sent = []

    async def capture(subs, payload):
        sent.append({"users": [sub.get("user_id") for sub in subs], "payload": payload})
        return len(subs)

    server.push_to_subscriptions = capture
    server._test_pushes = sent
    with TestClient(server.app) as client:
        yield client
    server.push_to_subscriptions = original_push


def _pdf_data(raw=TINY_PDF):
    return "data:application/pdf;base64," + base64.b64encode(raw).decode()


def _upload(api, token, doc_type, file_b64, filename, content_type=None, user_id=None):
    body = {"doc_type": doc_type, "file_b64": file_b64, "filename": filename, "content_type": content_type}
    path = f"/api/admin/employees/{user_id}/documents" if user_id else "/api/profile/me/documents"
    return api.post(path, headers=_headers(token), json=body)


def test_sniff_rejects_oversize_wrong_mime_and_non_pdf_bytes():
    import server
    with pytest.raises(HTTPException) as big:
        server.sniff_document(b"%PDF" + b"0" * (server.MAX_DOCUMENT_BYTES), "application/pdf")
    assert big.value.status_code == 400
    assert "10 MB" in big.value.detail
    with pytest.raises(HTTPException) as gif:
        server.sniff_document(b"GIF89a" + b"not-an-image", "image/gif")
    assert gif.value.status_code == 400
    with pytest.raises(HTTPException) as declared:
        server.sniff_document(TINY_PDF, "image/jpeg")
    assert declared.value.status_code == 400
    with pytest.raises(HTTPException) as magic:
        server.sniff_document(b"\xff\xd8\xff" + b"not-a-pdf", "application/pdf")
    assert magic.value.status_code == 400
    assert server.sniff_document(TINY_PDF, "application/pdf") == ("pdf", "application/pdf")


def test_document_upload_download_scope_and_missing(api):
    own = _upload(api, "tok_ada", "aadhaar", _pdf_data(), "aadhaar.pdf")
    assert own.status_code == 200, own.text
    doc = own.json()["document"]
    assert doc["doc_type"] == "aadhaar"
    assert doc["path"].startswith("gtg-attendance/documents/ada/")
    assert doc["path"].endswith(".pdf")
    assert doc["note"] is None and doc["label"] is None

    other = _upload(api, "tok_ada", "other", "data:image/webp;base64," + WEBP_B64, "note.webp")
    assert other.status_code == 400, other.text

    jpeg = _upload(api, "tok_sam", "pan", _pdf_data(), "pan.pdf", user_id="ada")
    assert jpeg.status_code == 200, jpeg.text
    image = _upload(api, "tok_sam", "pan", "data:image/jpeg;base64," + TINY_JPEG_B64, "pan.jpg", user_id="ada")
    assert image.status_code == 400, image.text
    assert _upload(api, "tok_sid", "pan", TINY_JPEG_B64, "pan.jpg", user_id="ada").status_code == 403
    assert _upload(api, "tok_ada", "offer_letter", PDF_B64, "offer.pdf", user_id="ben").status_code == 403
    assert api.get("/api/admin/employees/ben/documents", headers=_headers("tok_ada")).status_code == 403
    assert api.get("/api/admin/documents/missing", headers=_headers("tok_ada")).status_code == 403

    path = doc["path"]
    downloaded = api.get(f"/api/files/{path}", headers=_headers("tok_ada"))
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"%PDF")
    assert downloaded.headers["content-type"].startswith("application/pdf")
    assert api.get(f"/api/files/{path}").status_code == 401
    assert api.get(f"/api/files/{path}", headers=_headers("tok_ben")).status_code == 403
    assert api.get(f"/api/files/{path}", headers=_headers("tok_sid")).status_code == 403
    assert api.get(f"/api/files/{path}", headers=_headers("tok_sam")).status_code == 200
    assert api.get(f"/api/files/{path}", headers=_headers("tok_amy")).status_code == 200

    listed = api.get("/api/profile/me/documents", headers=_headers("tok_ada"))
    assert listed.status_code == 200
    kinds = {row["doc_type"] for row in listed.json()["documents"]}
    assert {"aadhaar", "pan"} <= kinds
    assert "other" not in kinds
    assert any(item["key"] == "aadhaar" for item in listed.json()["requirements"])

    assert api.post("/api/profile/me/documents", headers=_headers("tok_ada"), json={
        "doc_type": "certificate", "file_b64": "data:application/pdf;base64," + base64.b64encode(b"hello").decode(),
        "filename": "x.pdf", "content_type": "application/pdf",
    }).status_code == 400

    missing = api.get("/api/admin/documents/missing", headers=_headers("tok_amy"))
    assert missing.status_code == 200, missing.text
    body = missing.json()
    ids = {row["user_id"] for row in body["employees"]}
    assert "ada" in ids and "ben" in ids and "pat" not in ids
    ada = next(row for row in body["employees"] if row["user_id"] == "ada")
    assert "offer_letter" in ada["missing"]
    assert "aadhaar" not in ada["missing"] and "pan" not in ada["missing"]

    scoped = api.get("/api/admin/documents/missing", headers=_headers("tok_sam"))
    scoped_ids = {row["user_id"] for row in scoped.json()["employees"]}
    assert "ada" in scoped_ids and "ben" not in scoped_ids and "sid" not in scoped_ids

    beta = api.get("/api/admin/documents/missing", params={"branch": "DocBeta"}, headers=_headers("tok_amy"))
    beta_ids = {row["user_id"] for row in beta.json()["employees"]}
    assert "ben" in beta_ids and "ada" not in beta_ids

    offer = _upload(api, "tok_amy", "offer_letter", _pdf_data(), "offer.pdf", user_id="ada")
    assert offer.status_code == 200, offer.text
    after = api.get("/api/admin/documents/missing", params={"branch": "DocAlpha"}, headers=_headers("tok_amy"))
    assert "ada" not in {row["user_id"] for row in after.json()["employees"]}

    assert api.delete(f"/api/admin/employees/ada/documents/{doc['document_id']}", headers=_headers("tok_sam")).status_code == 403
    assert api.get(f"/api/files/{path}", headers=_headers("tok_ada")).status_code == 200
    removed = api.delete(f"/api/admin/employees/ada/documents/{doc['document_id']}", headers=_headers("tok_amy"))
    assert removed.status_code == 200, removed.text
    assert api.get(f"/api/files/{path}", headers=_headers("tok_ada")).status_code == 404
    assert api.delete(f"/api/admin/employees/ada/documents/{doc['document_id']}", headers=_headers("tok_ben")).status_code == 403


def test_admin_defines_required_documents_and_missing_view_uses_them(api):
    assert api.post("/api/admin/document-requirements", headers=_headers("tok_ada"), json={"name": "Degree certificate"}).status_code == 403
    created = api.post("/api/admin/document-requirements", headers=_headers("tok_amy"), json={
        "name": "Degree certificate", "roles": ["employee"], "branches": ["DocBeta"],
    })
    assert created.status_code == 200, created.text
    requirement = created.json()["requirement"]
    assert requirement["key"] == "degree_certificate"
    assert requirement["roles"] == ["employee"] and requirement["branches"] == ["DocBeta"]

    renamed = api.patch(f"/api/admin/document-requirements/{requirement['requirement_id']}", headers=_headers("tok_amy"), json={"name": "Degree"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["requirement"]["name"] == "Degree"
    assert renamed.json()["requirement"]["key"] == "degree_certificate"

    missing = api.get("/api/admin/documents/missing", headers=_headers("tok_amy")).json()
    ben = next(row for row in missing["employees"] if row["user_id"] == "ben")
    ada_rows = [row for row in missing["employees"] if row["user_id"] == "ada"]
    assert "degree_certificate" in ben["missing"]
    assert all("degree_certificate" not in row["missing"] for row in ada_rows)
    assert any(item["name"] == "Degree" for item in missing["requirements"])

    denied = _upload(api, "tok_ada", "degree_certificate", _pdf_data(), "degree.pdf")
    assert denied.status_code == 400
    uploaded = _upload(api, "tok_ben", "degree_certificate", _pdf_data(), "degree.pdf")
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["document"]["label"] is None

    removed = api.delete(f"/api/admin/document-requirements/{requirement['requirement_id']}", headers=_headers("tok_amy"))
    assert removed.status_code == 200, removed.text
    again = api.get("/api/admin/document-requirements", headers=_headers("tok_amy")).json()["requirements"]
    assert all(item["key"] != "degree_certificate" for item in again)
    keys = {item["key"] for item in again}
    assert {"aadhaar", "pan", "offer_letter"} <= keys


def test_admin_insights_split_today_by_branch(api):
    admin = api.get("/api/admin/insights", headers=_headers("tok_amy"))
    assert admin.status_code == 200, admin.text
    body = admin.json()
    by_branch = {row["branch"]: row for row in body["branches"]}
    assert by_branch["DocAlpha"]["late"] == 2
    assert by_branch["DocAlpha"]["present"] == 0
    assert by_branch["DocAlpha"]["absent"] == 2  # Avi and Sam have not checked in
    assert by_branch["DocBeta"]["on_leave"] == 1
    assert by_branch["DocBeta"]["absent"] == 1  # Sid has not checked in
    assert by_branch["Unassigned"]["absent"] == 1
    assert body["pending"]["leave"] == 1
    assert body["pending"]["regularisations"] == 1
    assert body["pending"]["face_checks"] == 0
    assert body["visits"]["total"] == 0
    assert {row["user_id"] for row in body["top_late"]} == {"ada", "noa"}
    assert body["documents"]["staff"] >= 4
    assert api.get("/api/admin/insights", headers=_headers("tok_ada")).status_code == 403

    sam = api.get("/api/admin/insights", headers=_headers("tok_sam")).json()
    assert [row["branch"] for row in sam["branches"]] == ["DocAlpha"]
    assert sam["pending"]["regularisations"] == 0
    assert sam["pending"]["leave"] == 1


def test_notice_read_receipts_and_unread_counts(api):
    company = api.post("/api/admin/announcements", headers=_headers("tok_amy"), json={
        "title": "All hands today", "body": "Please read", "audience": "all", "notify_phones": False,
    })
    assert company.status_code == 200, company.text
    company_id = company.json()["announcement"]["announcement_id"]
    second = api.post("/api/admin/announcements", headers=_headers("tok_amy"), json={
        "title": "Second note", "body": "Also read", "audience": "all", "notify_phones": False,
    })
    second_id = second.json()["announcement"]["announcement_id"]
    beta = api.post("/api/admin/announcements", headers=_headers("tok_amy"), json={
        "title": "Beta only", "body": "Branch", "audience": "branches", "branches": ["DocBeta"], "notify_phones": False,
    })
    assert beta.status_code == 200, beta.text
    beta_id = beta.json()["announcement"]["announcement_id"]

    ada = api.get("/api/announcements", params={"limit": 100}, headers=_headers("tok_ada"))
    assert ada.status_code == 200, ada.text
    ada_ids = {row["announcement_id"] for row in ada.json()["announcements"]}
    assert company_id in ada_ids and second_id in ada_ids and beta_id not in ada_ids
    assert ada.json()["unread_count"] >= 2
    assert all(row["unread"] for row in ada.json()["announcements"] if row["announcement_id"] in {company_id, second_id})

    denied = api.post(f"/api/announcements/{beta_id}/read", headers=_headers("tok_ada"))
    assert denied.status_code == 404

    first = api.post(f"/api/announcements/{company_id}/read", headers=_headers("tok_ada"))
    assert first.status_code == 200, first.text
    again = api.post(f"/api/announcements/{company_id}/read", headers=_headers("tok_ada"))
    assert again.status_code == 200
    assert again.json()["read_at"] == first.json()["read_at"]

    refreshed = api.get("/api/announcements", params={"limit": 100}, headers=_headers("tok_ada"))
    mine = {row["announcement_id"]: row for row in refreshed.json()["announcements"]}
    assert mine[company_id]["unread"] is False
    assert mine[second_id]["unread"] is True
    assert refreshed.json()["unread_count"] == sum(1 for row in refreshed.json()["announcements"] if row["unread"])

    ben_still = api.get("/api/announcements", params={"limit": 100}, headers=_headers("tok_ben"))
    ben_rows = {row["announcement_id"]: row for row in ben_still.json()["announcements"]}
    assert ben_rows[company_id]["unread"] is True
    assert beta_id in ben_rows

    admin = api.get(f"/api/admin/announcements/{company_id}/receipts", headers=_headers("tok_amy"))
    assert admin.status_code == 200, admin.text
    read_ids = {row["user_id"] for row in admin.json()["read"]}
    unread_ids = {row["user_id"] for row in admin.json()["unread"]}
    assert "ada" in read_ids and "ben" in unread_ids and "pat" not in read_ids | unread_ids
    ada_row = next(row for row in admin.json()["read"] if row["user_id"] == "ada")
    assert ada_row["read_at"] == first.json()["read_at"]
    assert admin.json()["read_count"] == len(admin.json()["read"])
    assert admin.json()["target_count"] == admin.json()["read_count"] + admin.json()["unread"].__len__()

    sam = api.get(f"/api/admin/announcements/{company_id}/receipts", headers=_headers("tok_sam"))
    assert sam.status_code == 200, sam.text
    sam_people = {row["user_id"] for row in sam.json()["read"] + sam.json()["unread"]}
    assert "ada" in sam_people and "ben" not in sam_people and "sid" not in sam_people
    assert api.get(f"/api/admin/announcements/{beta_id}/receipts", headers=_headers("tok_sam")).status_code == 404
    sid = api.get(f"/api/admin/announcements/{beta_id}/receipts", headers=_headers("tok_sid"))
    assert sid.status_code == 200, sid.text
    sid_people = {row["user_id"] for row in sid.json()["read"] + sid.json()["unread"]}
    assert "ben" in sid_people and "ada" not in sid_people
    assert api.get(f"/api/admin/announcements/{company_id}/receipts", headers=_headers("tok_ada")).status_code == 403


def _branch(body, name):
    return next(row for row in body["branches"] if row["branch"] == name)


def test_morning_digest_aggregation_and_scoped_push(api):
    import server
    admin = api.get("/api/admin/morning-digest", params={"date": DAY.isoformat()}, headers=_headers("tok_amy"))
    assert admin.status_code == 200, admin.text
    body = admin.json()
    alpha = _branch(body, "DocAlpha")
    beta = _branch(body, "DocBeta")
    unassigned = _branch(body, "Unassigned")
    # Employees plus the branch sub-admin; pending invites stay out.
    assert (alpha["checked_in"], alpha["on_leave"], alpha["not_checked_in"], alpha["headcount"]) == (2, 0, 2, 4)
    # Ben on leave, plus Sid who has not checked in.
    assert (beta["checked_in"], beta["on_leave"], beta["not_checked_in"], beta["headcount"]) == (0, 1, 1, 2)
    # Admin with no branch is listed instead of being dropped.
    assert (unassigned["checked_in"], unassigned["on_leave"], unassigned["not_checked_in"], unassigned["headcount"]) == (0, 0, 1, 1)
    assert body["totals"]["checked_in"] == 2
    assert body["totals"]["on_leave"] == 1
    assert body["totals"]["not_checked_in"] == 4
    assert body["totals"]["headcount"] == 7
    stats = api.get("/api/admin/stats", headers=_headers("tok_amy")).json()
    assert stats["total_employees"] == body["totals"]["headcount"]
    assert stats["today_checkins"] == body["totals"]["checked_in"]
    assert stats["late_today"] == len(body["late"])
    late = {row["user_id"]: row["late_by_minutes"] for row in body["late"]}
    assert late == {"ada": 25, "noa": 20}
    assert body["pending"] == {"leave": 1, "corrections": 1, "bank": 1}

    sam = api.get("/api/admin/morning-digest", params={"date": DAY.isoformat()}, headers=_headers("tok_sam")).json()
    assert [row["branch"] for row in sam["branches"]] == ["DocAlpha"]
    assert sam["totals"]["on_leave"] == 0
    assert {row["user_id"] for row in sam["late"]} == {"ada", "noa"}
    assert sam["pending"]["leave"] == 1
    assert sam["pending"]["corrections"] == 0
    assert sam["pending"]["bank"] == 0

    sid = api.get("/api/admin/morning-digest", params={"date": DAY.isoformat()}, headers=_headers("tok_sid")).json()
    assert [row["branch"] for row in sid["branches"]] == ["DocBeta"]
    assert sid["late"] == []
    assert sid["pending"]["corrections"] == 1
    assert sid["pending"]["leave"] == 0
    assert api.get("/api/admin/morning-digest", headers=_headers("tok_ada")).status_code == 403

    server._test_pushes.clear()
    asyncio.run(server.run_morning_digest(DAY.isoformat()))
    notes = [item for item in server._test_pushes if str(item["payload"].get("tag", "")).startswith("morning-digest")]
    by_user = {}
    for item in notes:
        for user_id in item["users"]:
            by_user[user_id] = item["payload"]["body"]
    assert "DocAlpha" in by_user["amy"] and "DocBeta" in by_user["amy"]
    assert "Ada Alpha 25m" in by_user["amy"]
    assert "bank" in by_user["amy"]
    assert "DocAlpha" in by_user["sam"] and "DocBeta" not in by_user["sam"]
    assert "DocBeta" in by_user["sid"] and "DocAlpha" not in by_user["sid"]
    assert "Ada Alpha" not in by_user["sid"]
    assert by_user["amy"].startswith("Morning digest") is False
    assert item_title(notes, "amy").startswith("Morning digest")


def item_title(notes, user_id):
    for item in notes:
        if user_id in item["users"]:
            return item["payload"]["title"]
    raise AssertionError(user_id)


def test_morning_digest_cron_is_idempotent_per_day(api):
    import server
    secret = os.environ["WEBHOOK_CRON_SECRET"]
    url = "/api/cron/morning-digest"
    assert api.post(url).status_code == 401
    assert api.post(url, headers={"Authorization": "Bearer nope"}).status_code == 401
    day = datetime.now(IST).date().isoformat()
    key = f"morning-digest-{day}"
    asyncio.run(server.db.cron_runs.delete_one({"key": key}))
    headers = {"Authorization": f"Bearer {secret}"}
    first = api.post(url, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json() == {"ok": True, "queued": day}
    second = api.post(url, headers=headers)
    assert second.status_code == 200, second.text
    assert second.json() == {"ok": True, "duplicate": True}
    assert api.post(url, headers=headers, json=[1]).status_code == 400
    count = asyncio.run(server.db.cron_runs.count_documents({"key": key}))
    assert count == 1

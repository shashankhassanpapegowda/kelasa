"""1:1 chat from the directory, unioned with wishes.

Uses an in-memory Mongo and the FastAPI app, same as the directory tests.
"""
import asyncio
import base64
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_chat_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:chat-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "chat-test-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-chat-uploads")

TINY_JPEG = (
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
    "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIy"
    "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIA"
    "AhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQA"
    "AAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3"
    "ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWm"
    "p6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEA"
    "AwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSEx"
    "BhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElK"
    "U1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3"
    "uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD8/wAo"
    "oooA/9k="
)
SECRET_UAN = "SECRET_UAN_CHAT"
SECRET_ESI = "SECRET_ESI_CHAT"
SECRET_BANK = "SECRET_BANK_CHAT"
SECRET_HASH = "SECRET_HASH_CHAT"


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _born_on(today):
    year = today.year - 30
    try:
        return today.replace(year=year).isoformat()
    except ValueError:
        return today.replace(year=year, day=28).isoformat()


TODAY = datetime.now(ZoneInfo("Asia/Kolkata")).date()


def _users():
    rows = [
        ("talk_a", "employee", "Alpha", "Talk Asha", {}),
        ("talk_b", "employee", "Alpha", "Talk Bala", {
            "uan": SECRET_UAN, "esi": SECRET_ESI, "pan": "ABCDE1234F", "salary": 99999,
            "bank": {"account_number": SECRET_BANK}, "password_hash": SECRET_HASH,
        }),
        ("hidden_c", "employee", "Gamma", "Hidden Chaya", {}),
        ("invite_p", "employee", "Alpha", "Invite Person", {"pending_invite": True}),
        ("boss", "admin", None, "Boss Admin", {}),
        ("sub_far", "sub_admin", "Gamma", "Far Sub", {"managed_sites": ["Gamma"]}),
        ("block_a", "employee", "Alpha", "Block Asha", {}),
        ("block_b", "employee", "Alpha", "Block Bala", {}),
        ("photo_a", "employee", "Alpha", "Photo Asha", {}),
        ("photo_b", "employee", "Alpha", "Photo Bala", {}),
        ("wish_a", "employee", "Alpha", "Wish Asha", {}),
        ("wish_b", "employee", "Alpha", "Wish Bala", {}),
        ("rate_a", "employee", "Alpha", "Rate Asha", {}),
        ("rate_b", "employee", "Alpha", "Rate Bala", {}),
        ("dis_a", "employee", "Alpha", "Dis Asha", {}),
        ("dis_b", "employee", "Alpha", "Dis Bala", {}),
        ("west_e", "employee", "West", "West Asha", {}),
        ("east_e", "employee", "East", "East Bala", {}),
        ("host", "employee", "Alpha", "Host Asha", {}),
        ("purge_a", "employee", "Alpha", "Purge Asha", {}),
        ("purge_b", "employee", "Alpha", "Purge Bala", {}),
    ]
    for index in range(1, 12):
        rows.append((f"peer_{index}", "employee", "Alpha", f"Peer {index}", {}))
    return rows


async def _seed(database):
    now = datetime.now(timezone.utc).isoformat()
    for user_id, role, site, name, extra in _users():
        await database.users.insert_one({
            "user_id": user_id,
            "email": f"{user_id}@chat.example",
            "name": name,
            "role": role,
            "site": site,
            "timezone": "Asia/Kolkata",
            "created_at": now,
            **extra,
        })
        await database.user_sessions.insert_one({
            "user_id": user_id,
            "session_token": f"tok_{user_id}",
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            "created_at": now,
        })
    await database.employee_profiles.insert_one({"user_id": "wish_b", "dob": _born_on(TODAY)})
    for name in ("Alpha", "Gamma", "West", "East"):
        await database.sites.insert_one({"unit_id": f"site_{name.lower()}", "name": name, "created_at": now})


@pytest.fixture(scope="module")
def api():
    from mongomock_motor import AsyncMongoMockClient
    import server
    server.db = AsyncMongoMockClient()["kelasa_chat_test"]
    asyncio.run(_seed(server.db))
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        yield client


def _open(api, token, other_id):
    response = api.post("/api/chat/open", headers=_headers(token), json={"user_id": other_id})
    return response


def _send(api, token, thread_id, body="Hello", image_b64=None):
    payload = {"body": body}
    if image_b64 is not None:
        payload["image_b64"] = image_b64
    return api.post(f"/api/chat/threads/{thread_id}/messages", headers=_headers(token), json=payload)


def test_visible_colleague_hidden_branch_and_pending_invite(api):
    opened = _open(api, "tok_talk_a", "talk_b")
    assert opened.status_code == 200, opened.text
    assert opened.json()["created"] is True
    thread_id = opened.json()["thread"]["thread_id"]
    sent = _send(api, "tok_talk_a", thread_id, "Hello Bala")
    assert sent.status_code == 200, sent.text
    assert _send(api, "tok_talk_b", thread_id, "Hello Asha").status_code == 200

    hidden = _open(api, "tok_talk_a", "hidden_c")
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Not found"
    assert api.get("/api/directory/hidden_c", headers=_headers("tok_talk_a")).status_code == 404

    pending = _open(api, "tok_talk_a", "invite_p")
    assert pending.status_code == 403
    assert "joined" in pending.json()["detail"].lower()

    mine = api.get("/api/directory/talk_b", headers=_headers("tok_talk_a"))
    assert mine.status_code == 200 and mine.json()["can_message"] is True
    invited = api.get("/api/directory/invite_p", headers=_headers("tok_talk_a"))
    assert invited.status_code == 200 and invited.json()["can_message"] is False
    assert _open(api, "tok_talk_a", "talk_a").status_code == 400


def test_block_stops_both_sides_and_hides_message_but_history_stays(api):
    opened = _open(api, "tok_block_a", "block_b")
    assert opened.status_code == 200, opened.text
    thread_id = opened.json()["thread"]["thread_id"]
    assert _send(api, "tok_block_a", thread_id, "Before the block").status_code == 200
    blocked = api.post("/api/chat/blocks", headers=_headers("tok_block_a"), json={"user_id": "block_b"})
    assert blocked.status_code == 200, blocked.text
    from_a = _send(api, "tok_block_a", thread_id, "Still me")
    from_b = _send(api, "tok_block_b", thread_id, "And me")
    assert from_a.status_code == 403 and from_b.status_code == 403
    assert "blocked" in from_a.json()["detail"].lower()

    for token in ("tok_block_a", "tok_block_b", "tok_boss"):
        seen = api.get(f"/api/chat/threads/{thread_id}", headers=_headers(token))
        assert seen.status_code == 200, seen.text
        assert any(message["body"] == "Before the block" for message in seen.json()["messages"])
    assert api.get("/api/directory/block_b", headers=_headers("tok_block_a")).json()["can_message"] is False
    assert api.get("/api/directory/block_a", headers=_headers("tok_block_b")).json()["can_message"] is False

    outsider = api.get(f"/api/chat/threads/{thread_id}", headers=_headers("tok_hidden_c"))
    assert outsider.status_code == 403
    assert api.get(f"/api/chat/threads/{thread_id}", headers=_headers("tok_sub_far")).status_code == 403


def test_photo_access_admin_and_rejects(api):
    opened = _open(api, "tok_photo_a", "photo_b")
    thread_id = opened.json()["thread"]["thread_id"]
    sent = _send(api, "tok_photo_a", thread_id, "", TINY_JPEG)
    assert sent.status_code == 200, sent.text
    path = sent.json()["message"]["photo_path"]
    assert path.startswith("gtg-attendance/chat/")
    own = api.get(f"/api/files/{path}", headers=_headers("tok_photo_b"))
    assert own.status_code == 200 and own.content[:3] == b"\xff\xd8\xff"
    assert api.get(f"/api/files/{path}", headers=_headers("tok_hidden_c")).status_code == 403
    assert api.get(f"/api/files/{path}", headers=_headers("tok_sub_far")).status_code == 403
    assert api.get(f"/api/files/{path}", headers=_headers("tok_boss")).status_code == 200
    assert api.get(f"/api/chat/threads/{thread_id}", headers=_headers("tok_hidden_c")).status_code == 403
    assert api.get(f"/api/chat/threads/{thread_id}", headers=_headers("tok_sub_far")).status_code == 403

    listed = api.get("/api/admin/chats", headers=_headers("tok_boss"))
    assert listed.status_code == 200
    assert any(row["thread_id"] == thread_id for row in listed.json()["threads"])
    detail = api.get(f"/api/admin/chats/{thread_id}", headers=_headers("tok_boss"))
    assert detail.status_code == 200
    assert any(message.get("photo_path") == path for message in detail.json()["messages"])
    for token in ("tok_sub_far", "tok_talk_a"):
        assert api.get("/api/admin/chats", headers=_headers(token)).status_code == 403
        assert api.get(f"/api/admin/chats/{thread_id}", headers=_headers(token)).status_code == 403
        assert api.patch("/api/admin/chat/settings", headers=_headers(token), json={"chat_enabled": False}).status_code == 403
        assert api.get("/api/admin/chat/reports", headers=_headers(token)).status_code == 403

    missing = _send(api, "tok_photo_a", thread_id, "   ")
    assert missing.status_code == 400
    invalid = _send(api, "tok_photo_a", thread_id, "nope", base64.b64encode(b"not-an-image").decode())
    assert invalid.status_code == 400 and "JPG" in invalid.json()["detail"]
    huge = base64.b64encode(b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024)).decode()
    over = _send(api, "tok_photo_a", thread_id, "", huge)
    assert over.status_code == 400 and "2 MB" in over.json()["detail"]

    message_id = sent.json()["message"]["message_id"]
    report = api.post("/api/chat/reports", headers=_headers("tok_photo_b"), json={
        "thread_id": thread_id, "reason": "Unkind", "message_ids": [message_id],
    })
    assert report.status_code == 200, report.text
    report_id = report.json()["report_id"]
    reports = api.get("/api/admin/chat/reports", headers=_headers("tok_boss")).json()["reports"]
    saved = next(row for row in reports if row["report_id"] == report_id)
    assert saved["snapshot"][0]["body"] == "" or saved["snapshot"][0].get("photo_path") == path
    assert saved["snapshot"][0]["photo_path"] == path
    handled = api.post(f"/api/admin/chat/reports/{report_id}/handle", headers=_headers("tok_boss"), json={"status": "handled"})
    assert handled.status_code == 200


def test_wish_threads_stay_in_the_shared_inbox(api):
    direct = _open(api, "tok_wish_a", "wish_b")
    assert direct.status_code == 200 and direct.json()["thread"]["thread_type"] == "direct"
    direct_id = direct.json()["thread"]["thread_id"]
    assert _send(api, "tok_wish_a", direct_id, "From the directory").status_code == 200

    import server
    legacy_time = datetime.now(timezone.utc).isoformat()

    async def plant_legacy():
        await server.db.wishes.insert_one({
            "wish_id": "wish_legacy",
            "to_user_id": "wish_b", "to_name": "Wish Bala",
            "from_user_id": "wish_a", "from_name": "Wish Asha",
            "kind": "work_anniversary", "occasion_date": "2019-01-01",
            "messages": [{
                "from_user_id": "wish_a", "from_name": "Wish Asha",
                "message": "Legacy hello", "created_at": legacy_time,
            }],
            "created_at": legacy_time, "updated_at": legacy_time,
            "read_by_from": True, "read_by_to": False,
        })

    asyncio.run(plant_legacy())
    before = api.get("/api/wishes/unread-count", headers=_headers("tok_wish_b")).json()["unread"]
    sent = api.post("/api/wishes", headers=_headers("tok_wish_a"), json={
        "to_user_id": "wish_b", "kind": "birthday", "message": "Happy birthday",
    })
    assert sent.status_code == 200, sent.text
    wish_id = sent.json()["wish"]["wish_id"]
    assert sent.json()["wish"]["direction"] == "sent"
    reply = api.post(f"/api/wishes/{wish_id}/reply", headers=_headers("tok_wish_b"), json={
        "message": "Thank you", "image_b64": TINY_JPEG,
    })
    assert reply.status_code == 200, reply.text
    assert reply.json()["message"]["photo_path"].startswith("gtg-attendance/chat/")
    photo = api.get(f"/api/files/{reply.json()['message']['photo_path']}", headers=_headers("tok_wish_a"))
    assert photo.status_code == 200
    assert api.get(f"/api/files/{reply.json()['message']['photo_path']}", headers=_headers("tok_hidden_c")).status_code == 403

    inbox = api.get("/api/wishes", headers=_headers("tok_wish_b")).json()["wishes"]
    ids = {item.get("wish_id") or item.get("thread_id") for item in inbox}
    assert wish_id in ids and direct_id in ids and "wish_legacy" in ids
    legacy = next(item for item in inbox if item.get("wish_id") == "wish_legacy")
    assert legacy["messages"][-1]["message"] == "Legacy hello"
    assert "photo_path" not in legacy["messages"][-1]
    assert api.get("/api/wishes/unread-count", headers=_headers("tok_wish_a")).json()["unread"] >= 1
    assert api.get("/api/wishes/unread-count", headers=_headers("tok_wish_b")).json()["unread"] >= before

    assert api.post(f"/api/wishes/{wish_id}/reply", headers=_headers("tok_boss"), json={"message": "hijack"}).status_code == 404
    assert api.post(f"/api/wishes/{wish_id}/read", headers=_headers("tok_sub_far")).status_code == 404
    assert api.get(f"/api/chat/threads/{wish_id}", headers=_headers("tok_boss")).status_code == 200
    assert api.get(f"/api/chat/threads/{wish_id}", headers=_headers("tok_sub_far")).status_code == 403
    assert api.post(f"/api/wishes/{wish_id}/read", headers=_headers("tok_wish_a")).status_code == 200
    boss_inbox = api.get("/api/wishes", headers=_headers("tok_boss")).json()["wishes"]
    assert all((item.get("wish_id") or item.get("thread_id")) != wish_id for item in boss_inbox)


def test_message_rate_limit(api):
    opened = _open(api, "tok_rate_a", "rate_b")
    thread_id = opened.json()["thread"]["thread_id"]
    for index in range(20):
        sent = _send(api, "tok_rate_a", thread_id, f"n{index}")
        assert sent.status_code == 200, sent.text
    limited = _send(api, "tok_rate_a", thread_id, "too many")
    assert limited.status_code == 429
    assert isinstance(limited.json()["detail"], str) and limited.json()["detail"]


def test_new_conversation_rate_limit(api):
    for index in range(1, 11):
        opened = _open(api, "tok_host", f"peer_{index}")
        assert opened.status_code == 200, opened.text
        assert opened.json()["created"] is True
    limited = _open(api, "tok_host", "peer_11")
    assert limited.status_code == 429
    again = _open(api, "tok_host", "peer_1")
    assert again.status_code == 200 and again.json()["created"] is False


def test_user_and_company_chat_can_be_turned_off(api):
    opened = _open(api, "tok_dis_a", "dis_b")
    thread_id = opened.json()["thread"]["thread_id"]
    assert _send(api, "tok_dis_a", thread_id, "before").status_code == 200
    off = api.patch("/api/admin/users/dis_a/chat", headers=_headers("tok_boss"), json={"chat_disabled": True})
    assert off.status_code == 200, off.text
    assert _send(api, "tok_dis_a", thread_id, "nope").status_code == 403
    assert _send(api, "tok_dis_b", thread_id, "nope").status_code == 403
    assert api.get(f"/api/chat/threads/{thread_id}", headers=_headers("tok_dis_a")).status_code == 200
    assert api.patch("/api/admin/users/dis_a/chat", headers=_headers("tok_boss"), json={"chat_disabled": False}).status_code == 200
    try:
        company = api.patch("/api/admin/chat/settings", headers=_headers("tok_boss"), json={"chat_enabled": False})
        assert company.status_code == 200
        blocked = _send(api, "tok_dis_b", thread_id, "company off")
        assert blocked.status_code == 403
        assert "company" in blocked.json()["detail"].lower()
        assert api.get(f"/api/chat/threads/{thread_id}", headers=_headers("tok_boss")).status_code == 200
    finally:
        api.patch("/api/admin/chat/settings", headers=_headers("tok_boss"), json={"chat_enabled": True})
    assert _send(api, "tok_dis_b", thread_id, "back").status_code == 200


def test_visibility_removed_still_allows_reading(api):
    linked = api.post("/api/admin/directory/groups", headers=_headers("tok_boss"), json={"name": "Coasts", "branches": ["West", "East"]})
    assert linked.status_code == 200, linked.text
    group_id = linked.json()["group"]["group_id"]
    opened = _open(api, "tok_west_e", "east_e")
    assert opened.status_code == 200, opened.text
    thread_id = opened.json()["thread"]["thread_id"]
    assert _send(api, "tok_west_e", thread_id, "Across the coast").status_code == 200
    assert api.delete(f"/api/admin/directory/groups/{group_id}", headers=_headers("tok_boss")).status_code == 200
    assert _open(api, "tok_west_e", "hidden_c").status_code == 404
    seen = api.get(f"/api/chat/threads/{thread_id}", headers=_headers("tok_west_e"))
    assert seen.status_code == 200
    assert any(message["body"] == "Across the coast" for message in seen.json()["messages"])
    blocked = _send(api, "tok_west_e", thread_id, "after")
    assert blocked.status_code == 403
    assert "no longer" in blocked.json()["detail"].lower()
    inbox = api.get("/api/wishes", headers=_headers("tok_east_e")).json()["wishes"]
    assert any((item.get("thread_id") or item.get("wish_id")) == thread_id for item in inbox)


def test_directory_responses_leave_out_payroll(api):
    listing = api.get("/api/directory", headers=_headers("tok_boss"))
    assert listing.status_code == 200
    blob = str(listing.json())
    for secret in (SECRET_UAN, SECRET_ESI, SECRET_BANK, SECRET_HASH):
        assert secret not in blob
    person = api.get("/api/directory/talk_b", headers=_headers("tok_talk_a")).json()
    assert "can_message" in person
    for key in ("uan", "esi", "pan", "salary", "password_hash", "bank", "ifsc", "face_descriptor"):
        assert key not in person
    for secret in (SECRET_UAN, SECRET_ESI, SECRET_BANK, SECRET_HASH):
        assert secret not in str(person)


def test_purge_drops_old_messages_and_chat_photos_only(api):
    import server
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    now = datetime.now(timezone.utc).isoformat()
    avatar = f"{server.APP_NAME}/avatars/purge_a/keep.jpg"
    selfie = f"{server.APP_NAME}/checkin/purge_a/keep.jpg"
    chat_old = f"{server.APP_NAME}/chat/chat_purge/old.jpg"
    wish_photo = f"{server.APP_NAME}/chat/wish_purge/old.jpg"
    server.put_object(avatar, b"avatar-bytes", "image/jpeg")
    server.put_object(selfie, b"selfie-bytes", "image/jpeg")
    server.put_object(chat_old, b"chat-old", "image/jpeg")
    server.put_object(wish_photo, b"wish-old", "image/jpeg")

    async def plant_and_purge():
        await server.db.chat_conversations.insert_many([
            {
                "conversation_id": "chat_purge", "type": "direct", "pair_key": "purge_a|purge_b",
                "participant_ids": ["purge_a", "purge_b"],
                "participant_names": {"purge_a": "Purge Asha", "purge_b": "Purge Bala"},
                "created_at": old, "updated_at": now,
                "last_message": {"body": "fresh line", "from_user_id": "purge_b", "created_at": now},
                "last_read_at": {},
            },
            {
                "conversation_id": "chat_empty", "type": "direct", "pair_key": "empty_a|empty_b",
                "participant_ids": ["purge_a", "purge_b"],
                "participant_names": {"purge_a": "Purge Asha", "purge_b": "Purge Bala"},
                "created_at": old, "updated_at": old,
                "last_message": {"body": "bye", "created_at": old},
                "last_read_at": {},
            },
        ])
        await server.db.chat_messages.insert_many([
            {"message_id": "oldm", "conversation_id": "chat_purge", "from_user_id": "purge_a", "from_name": "Purge Asha", "body": "old line", "photo_path": chat_old, "created_at": old},
            {"message_id": "newm", "conversation_id": "chat_purge", "from_user_id": "purge_b", "from_name": "Purge Bala", "body": "fresh line", "created_at": now},
            {"message_id": "decoy", "conversation_id": "chat_purge", "from_user_id": "purge_a", "from_name": "Purge Asha", "body": "decoy", "photo_path": avatar, "created_at": old},
            {"message_id": "onlyold", "conversation_id": "chat_empty", "from_user_id": "purge_a", "from_name": "Purge Asha", "body": "bye", "photo_path": selfie, "created_at": old},
        ])
        await server.db.wishes.insert_many([
            {
                "wish_id": "wish_purge", "from_user_id": "purge_a", "to_user_id": "purge_b",
                "from_name": "Purge Asha", "to_name": "Purge Bala", "kind": "birthday",
                "occasion_date": "2000-01-01", "created_at": old, "updated_at": now,
                "read_by_from": True, "read_by_to": True,
                "messages": [
                    {"message_id": "wold", "from_user_id": "purge_a", "from_name": "Purge Asha", "message": "old wish", "photo_path": wish_photo, "created_at": old},
                    {"message_id": "wnew", "from_user_id": "purge_b", "from_name": "Purge Bala", "message": "new wish", "created_at": now},
                ],
            },
            {
                "wish_id": "wish_gone", "from_user_id": "purge_a", "to_user_id": "purge_b",
                "from_name": "Purge Asha", "to_name": "Purge Bala", "kind": "work_anniversary",
                "occasion_date": "2001-01-01", "created_at": old, "updated_at": old,
                "read_by_from": True, "read_by_to": True,
                "messages": [{"message": "ancient", "created_at": old, "from_user_id": "purge_a", "from_name": "Purge Asha"}],
            },
        ])
        await server.db.chat_reports.insert_one({
            "report_id": "rpt_purge", "thread_id": "chat_purge", "thread_type": "direct",
            "reporter_id": "purge_b", "reporter_name": "Purge Bala", "reason": "kept",
            "snapshot": [{"body": "old line", "photo_path": chat_old}],
            "status": "open", "created_at": now,
        })
        return await server.run_chat_purge()

    first = asyncio.run(plant_and_purge())
    assert first["messages"] >= 3
    assert first["wish_messages"] >= 2
    assert first["threads"] >= 2
    second = asyncio.run(server.run_chat_purge())
    assert second == {"messages": 0, "wish_messages": 0, "threads": 0}

    inbox = api.get("/api/wishes", headers=_headers("tok_purge_a")).json()["wishes"]
    ids = {item.get("thread_id") or item.get("wish_id") for item in inbox}
    assert "chat_purge" in ids and "wish_purge" in ids
    assert "chat_empty" not in ids and "wish_gone" not in ids
    kept = api.get("/api/chat/threads/chat_purge", headers=_headers("tok_purge_a")).json()["messages"]
    assert [message["body"] for message in kept] == ["fresh line"]
    wish = api.get("/api/chat/threads/wish_purge", headers=_headers("tok_purge_b")).json()["messages"]
    assert [message["body"] for message in wish] == ["new wish"]
    assert server.get_object(avatar)[0] == b"avatar-bytes"
    assert server.get_object(selfie)[0] == b"selfie-bytes"
    with pytest.raises(FileNotFoundError):
        server.get_object(chat_old)
    with pytest.raises(FileNotFoundError):
        server.get_object(wish_photo)
    report = asyncio.run(server.db.chat_reports.find_one({"report_id": "rpt_purge"}))
    assert report["snapshot"][0]["body"] == "old line"


def test_chat_purge_cron_rejects_a_missing_secret_and_queues_when_authorized(api):
    secret = os.environ["WEBHOOK_CRON_SECRET"]
    assert api.post("/api/cron/chat-purge").status_code == 401
    assert api.post("/api/cron/chat-purge", headers={"Authorization": "Bearer nope"}).status_code == 401
    queued = api.post("/api/cron/chat-purge", headers={"Authorization": f"Bearer {secret}"})
    assert queued.status_code == 200, queued.text
    assert queued.json()["ok"] is True and queued.json()["queued"] is True
    again = api.post("/api/cron/chat-purge", headers={"Authorization": f"Bearer {secret}"})
    assert again.status_code == 200 and again.json()["queued"] is True

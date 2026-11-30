"""1:1 directory chat, shared with the wishes inbox.

Messages live for 7 days. Wish threads stay in `wishes` (embedded messages).
General chat uses `chat_conversations` plus `chat_messages`. Photos stay on the
local disk under `{APP_NAME}/chat/`. No websockets: clients poll.
"""
import asyncio
import base64
import binascii
import logging
import uuid
from datetime import timedelta
from typing import Optional

from fastapi import Depends, HTTPException, Request
from pymongo.errors import DuplicateKeyError

from staff_rules import can_see_person

logger = logging.getLogger(__name__)

D = {}
WISH_MAX = 500
CHAT_PHOTO_MAX_BYTES = 2 * 1024 * 1024
CHAT_MSG_LIMIT = 20
CHAT_NEW_LIMIT = 10
MSG_RATE_DETAIL = "You're sending messages too quickly. Try again in a minute."
NEW_RATE_DETAIL = "You've started too many conversations this hour. Try again later."
CHAT_PERSON_FIELDS = {
    "_id": 0, "user_id": 1, "name": 1, "role": 1, "site": 1, "managed_sites": 1,
    "chat_disabled": 1, "pending_invite": 1,
}


def configure(deps: dict):
    D.update(deps)
    router = deps["router"]
    user_dep = Depends(deps["get_current_user"])
    admin_dep = Depends(deps["require_admin"])

    @router.post("/wishes")
    async def send_wish(payload: deps["WishIn"], user: dict = user_dep):
        return await send_wish_message(payload, user)

    @router.get("/wishes")
    async def my_wishes(user: dict = user_dep):
        return await inbox_for(user)

    @router.get("/wishes/unread-count")
    async def wishes_unread(user: dict = user_dep):
        payload = await inbox_for(user)
        return {"unread": payload["unread"]}

    @router.post("/wishes/{wish_id}/read")
    async def read_wish(wish_id: str, user: dict = user_dep):
        return await mark_wish_read(wish_id, user)

    @router.post("/wishes/{wish_id}/reply")
    async def reply_wish(wish_id: str, payload: deps["WishReply"], user: dict = user_dep):
        wish = await wish_for_participant(wish_id, user["user_id"], user)
        if user["user_id"] not in (wish.get("to_user_id"), wish.get("from_user_id")):
            raise HTTPException(status_code=404, detail="Conversation not found")
        return await append_wish_message(wish, user, payload.message, payload.image_b64)

    @router.post("/chat/open")
    async def open_chat(payload: deps["ChatOpenIn"], user: dict = user_dep):
        kind, doc, created = await open_conversation(user, payload.user_id)
        thread_id = doc["wish_id"] if kind == "wish" else doc["conversation_id"]
        return {
            "ok": True, "created": created,
            "thread": {"thread_id": thread_id, "thread_type": kind, "wish_id": doc.get("wish_id")},
        }

    @router.get("/chat/threads/{thread_id}")
    async def get_thread(thread_id: str, user: dict = user_dep):
        return await thread_payload(thread_id, user)

    @router.post("/chat/threads/{thread_id}/messages")
    async def post_thread_message(thread_id: str, payload: deps["ChatMessageIn"], user: dict = user_dep):
        kind, doc, _messages = await load_thread(thread_id)
        if not kind:
            raise HTTPException(status_code=404, detail="Conversation not found")
        if user["user_id"] not in participant_ids(kind, doc):
            raise HTTPException(status_code=403, detail="Only the two people in this conversation can send.")
        if kind == "wish":
            return await append_wish_message(doc, user, payload.body, payload.image_b64)
        return await append_direct_message(doc, user, payload.body, payload.image_b64)

    @router.post("/chat/threads/{thread_id}/read")
    async def read_thread(thread_id: str, user: dict = user_dep):
        kind, doc, _messages = await load_thread(thread_id)
        if not kind:
            raise HTTPException(status_code=404, detail="Conversation not found")
        if user.get("role") != "admin" and user["user_id"] not in participant_ids(kind, doc):
            raise HTTPException(status_code=403, detail="Not allowed")
        if kind == "wish":
            return await mark_wish_read(doc["wish_id"], user)
        return await mark_direct_read(doc, user)

    @router.post("/chat/blocks")
    async def create_block(payload: deps["ChatBlockIn"], user: dict = user_dep):
        return await block_person(user, payload.user_id)

    @router.delete("/chat/blocks/{user_id}")
    async def remove_block(user_id: str, user: dict = user_dep):
        await db().chat_blocks.delete_one({"blocker_id": user["user_id"], "blocked_id": user_id})
        return {"ok": True}

    @router.post("/chat/reports")
    async def create_report(payload: deps["ChatReportIn"], user: dict = user_dep):
        return await report_thread(user, payload.thread_id, payload.reason, payload.message_ids)

    @router.get("/admin/chats")
    async def admin_chats(q: str = "", user: dict = admin_dep):
        return {"threads": await admin_thread_list(q)}

    @router.get("/admin/chats/{thread_id}")
    async def admin_chat(thread_id: str, user: dict = admin_dep):
        return await admin_thread_detail(thread_id)

    @router.get("/admin/chat/settings")
    async def admin_chat_settings(user: dict = admin_dep):
        return {"chat_enabled": await company_chat_enabled()}

    @router.patch("/admin/chat/settings")
    async def admin_chat_settings_update(payload: deps["ChatCompanyToggle"], user: dict = admin_dep):
        await db().settings.update_one(
            {"key": "chat"},
            {"$set": {"key": "chat", "chat_enabled": payload.chat_enabled, "updated_at": D["now_utc"]().isoformat()}},
            upsert=True,
        )
        await D["log_activity"](
            user,
            "chat_company_disabled" if not payload.chat_enabled else "chat_company_enabled",
            "Company",
            "nobody can send" if not payload.chat_enabled else "chat is on",
        )
        return {"ok": True, "chat_enabled": payload.chat_enabled}

    @router.get("/admin/chat/people")
    async def admin_chat_people(q: str = "", user: dict = admin_dep):
        return {"people": await admin_people(q)}

    @router.patch("/admin/users/{user_id}/chat")
    async def admin_user_chat(user_id: str, payload: deps["ChatUserToggle"], user: dict = admin_dep):
        target = await db().users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1, "name": 1})
        if not target:
            raise HTTPException(status_code=404, detail="Employee not found")
        await db().users.update_one({"user_id": user_id}, {"$set": {"chat_disabled": payload.chat_disabled}})
        await D["log_activity"](
            user,
            "chat_disabled" if payload.chat_disabled else "chat_enabled",
            target.get("name") or user_id,
            "cannot send" if payload.chat_disabled else "can send",
        )
        return {"ok": True, "user_id": user_id, "chat_disabled": payload.chat_disabled}

    @router.get("/admin/chat/reports")
    async def admin_reports(user: dict = admin_dep):
        docs = await db().chat_reports.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
        return {"reports": docs}

    @router.post("/admin/chat/reports/{report_id}/handle")
    async def admin_handle_report(report_id: str, payload: deps["ChatReportDecision"], user: dict = admin_dep):
        report = await db().chat_reports.find_one({"report_id": report_id}, {"_id": 0, "report_id": 1, "reporter_name": 1})
        if not report:
            raise HTTPException(status_code=404, detail="Report not found")
        now_iso = D["now_utc"]().isoformat()
        await db().chat_reports.update_one({"report_id": report_id}, {"$set": {
            "status": payload.status,
            "handled_at": now_iso if payload.status == "handled" else None,
            "handled_by": user.get("name") if payload.status == "handled" else None,
        }})
        await D["log_activity"](user, "chat_report_handled", report.get("reporter_name") or "", report_id)
        return {"ok": True, "status": payload.status}


def db():
    # Read the server global so tests can swap in an in-memory database.
    import server
    return server.db


def pair_key(a: str, b: str) -> str:
    left, right = sorted([a, b])
    return f"{left}|{right}"


def participant_ids(kind: str, doc: dict) -> list:
    if kind == "direct":
        return [uid for uid in (doc.get("participant_ids") or []) if uid]
    return [uid for uid in (doc.get("from_user_id"), doc.get("to_user_id")) if uid]


def message_text(message: dict) -> str:
    if message.get("message") is not None and "body" not in message:
        return message.get("message") or ""
    if message.get("body") is not None:
        return message.get("body") or ""
    return message.get("message") or ""


def message_key(message: dict) -> Optional[str]:
    return message.get("message_id") or message.get("created_at")


def public_message(message: dict) -> dict:
    text = message_text(message)
    return {
        "message_id": message_key(message),
        "from_user_id": message.get("from_user_id"),
        "from_name": message.get("from_name"),
        "message": text,
        "body": text,
        "photo_path": message.get("photo_path"),
        "created_at": message.get("created_at"),
    }


def prepare_chat_photo(image_b64: Optional[str]):
    if image_b64 is None or not str(image_b64).strip():
        return None
    raw = image_b64.split(",", 1)[1] if str(image_b64).startswith("data:") else image_b64
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(status_code=400, detail="Use a JPG or PNG photo") from None
    if len(data) > CHAT_PHOTO_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Photo is still over 2 MB")
    if data[:3] == b"\xff\xd8\xff":
        return data, "jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return data, "png", "image/png"
    raise HTTPException(status_code=400, detail="Use a JPG or PNG photo")


def save_chat_photo(thread_id: str, prepared) -> str:
    data, ext, content_type = prepared
    path = f"{D['APP_NAME']}/chat/{thread_id}/{uuid.uuid4().hex}.{ext}"
    D["put_object"](path, data, content_type)
    return path


async def store_chat_photo(thread_id: str, image_b64: Optional[str]) -> Optional[str]:
    prepared = prepare_chat_photo(image_b64)
    if not prepared:
        return None
    return await asyncio.to_thread(save_chat_photo, thread_id, prepared)


def checked_text(text: Optional[str]) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) > WISH_MAX:
        raise HTTPException(status_code=400, detail=f"Keep it under {WISH_MAX} characters")
    return cleaned


async def charge_rate(user_id: str, kind: str, limit: int, window: timedelta, detail: str):
    since = (D["now_utc"]() - window).isoformat()
    await db().chat_rate_events.delete_many({"user_id": user_id, "kind": kind, "created_at": {"$lt": since}})
    count = await db().chat_rate_events.count_documents({"user_id": user_id, "kind": kind, "created_at": {"$gte": since}})
    if count >= limit:
        raise HTTPException(status_code=429, detail=detail)
    await db().chat_rate_events.insert_one({"user_id": user_id, "kind": kind, "created_at": D["now_utc"]().isoformat()})


async def company_chat_enabled() -> bool:
    doc = await db().settings.find_one({"key": "chat"}, {"_id": 0, "chat_enabled": 1})
    if not doc or "chat_enabled" not in doc:
        return True
    return doc.get("chat_enabled") is not False


async def block_sets(me: str, other_ids: list):
    """peer ids blocked in either direction, and the subset this person blocked."""
    peers, mine = set(), set()
    ids = [uid for uid in other_ids if uid and uid != me]
    if not ids:
        return peers, mine
    docs = await db().chat_blocks.find(
        {"$or": [
            {"blocker_id": me, "blocked_id": {"$in": ids}},
            {"blocked_id": me, "blocker_id": {"$in": ids}},
        ]},
        {"_id": 0, "blocker_id": 1, "blocked_id": 1},
    ).to_list(2000)
    for doc in docs:
        if doc.get("blocker_id") == me:
            peers.add(doc.get("blocked_id"))
            mine.add(doc.get("blocked_id"))
        else:
            peers.add(doc.get("blocker_id"))
    return peers, mine


def send_denial(sender: dict, recipient: Optional[dict], company_on: bool, blocked: bool, groups, scoped) -> Optional[str]:
    if not company_on:
        return "Chat is turned off for the company."
    if sender.get("chat_disabled"):
        return "Chat is turned off for your account."
    if blocked:
        return "Messaging is blocked between you."
    if not recipient or not can_see_person(sender, recipient, groups, scoped):
        return "You can no longer message this person."
    if recipient.get("chat_disabled"):
        return "Chat is turned off for this person."
    if recipient.get("pending_invite"):
        return "They haven't joined Kelasa yet."
    return None


async def gate_context(sender: dict, other_ids: list):
    groups = await D["load_visibility_groups"]()
    scoped = await D["scoped_ids_for_directory"](sender)
    company_on = await company_chat_enabled()
    blocked, mine = await block_sets(sender["user_id"], other_ids)
    return groups, scoped, company_on, blocked, mine


async def can_message_map(viewer: dict, people: list) -> dict:
    ids = [person.get("user_id") for person in people if person.get("user_id")]
    groups, scoped, company_on, blocked, _mine = await gate_context(viewer, ids)
    flags = {}
    for person in people:
        uid = person.get("user_id")
        if not uid or uid == viewer.get("user_id"):
            flags[uid] = False
            continue
        flags[uid] = send_denial(viewer, person, company_on, uid in blocked, groups, scoped) is None
    return flags


async def load_people(ids: list) -> dict:
    wanted = [uid for uid in ids if uid]
    if not wanted:
        return {}
    found = await db().users.find({"user_id": {"$in": wanted}}, CHAT_PERSON_FIELDS).to_list(len(wanted))
    return {person["user_id"]: person for person in found}


def wish_view(wish: dict, me: str) -> dict:
    mine_is_to = wish.get("to_user_id") == me
    wish["direction"] = "received" if mine_is_to else "sent"
    wish["unread"] = not wish.get("read_by_to" if mine_is_to else "read_by_from", False)
    wish["messages"] = wish.get("messages") or []
    wish["thread_id"] = wish.get("wish_id")
    wish["thread_type"] = "wish"
    wish["other_user_id"] = wish.get("from_user_id") if mine_is_to else wish.get("to_user_id")
    wish["other_name"] = wish.get("from_name") if mine_is_to else wish.get("to_name")
    return wish


def direct_is_unread(conv: dict, me: str) -> bool:
    last = conv.get("last_message") or {}
    created = last.get("created_at")
    if not created or last.get("from_user_id") == me:
        return False
    seen = (conv.get("last_read_at") or {}).get(me)
    if not seen:
        return True
    return seen < created


def direct_list_item(conv: dict, me: str, denial: Optional[str], blocked_by_me: bool) -> dict:
    others = [uid for uid in (conv.get("participant_ids") or []) if uid != me]
    other_id = others[0] if others else None
    names = conv.get("participant_names") or {}
    return {
        "thread_id": conv.get("conversation_id"),
        "thread_type": "direct",
        "wish_id": None,
        "conversation_id": conv.get("conversation_id"),
        "type": "direct",
        "direction": "sent",
        "unread": direct_is_unread(conv, me),
        "other_user_id": other_id,
        "other_name": names.get(other_id),
        "from_name": names.get(me),
        "to_name": names.get(other_id),
        "from_user_id": me,
        "to_user_id": other_id,
        "messages": [],
        "last_message": conv.get("last_message"),
        "created_at": conv.get("created_at"),
        "updated_at": conv.get("updated_at"),
        "can_send": denial is None,
        "send_block": denial,
        "blocked_by_me": blocked_by_me,
        "kind": None,
    }


async def inbox_for(user: dict) -> dict:
    me = user["user_id"]
    wishes = await db().wishes.find(
        {"$or": [{"to_user_id": me}, {"from_user_id": me}]}, {"_id": 0},
    ).sort("updated_at", -1).to_list(500)
    directs = await db().chat_conversations.find({"participant_ids": me}, {"_id": 0}).sort("updated_at", -1).to_list(500)
    other_ids = []
    for wish in wishes:
        other_ids.append(wish.get("from_user_id") if wish.get("to_user_id") == me else wish.get("to_user_id"))
    for conv in directs:
        other_ids.extend(uid for uid in (conv.get("participant_ids") or []) if uid != me)
    people = await load_people(other_ids)
    groups, scoped, company_on, blocked, mine = await gate_context(user, other_ids)
    items = []
    for wish in wishes:
        view = wish_view(wish, me)
        other_id = view.get("other_user_id")
        denial = send_denial(user, people.get(other_id), company_on, other_id in blocked, groups, scoped)
        view["can_send"] = denial is None
        view["send_block"] = denial
        view["blocked_by_me"] = other_id in mine
        items.append(view)
    for conv in directs:
        others = [uid for uid in (conv.get("participant_ids") or []) if uid != me]
        other_id = others[0] if others else None
        denial = send_denial(user, people.get(other_id), company_on, other_id in blocked, groups, scoped)
        items.append(direct_list_item(conv, me, denial, other_id in mine))
    items.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return {
        "wishes": items,
        "unread": sum(1 for item in items if item.get("unread")),
        "chat_enabled": company_on,
        "chat_disabled": user.get("chat_disabled") is True,
    }


async def wish_for_participant(wish_id: str, me: str, actor: Optional[dict] = None) -> dict:
    """Participants, and an admin who is only reading. Sending is checked by the caller."""
    wish = await db().wishes.find_one({"wish_id": wish_id}, {"_id": 0})
    if not wish:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if me in (wish.get("to_user_id"), wish.get("from_user_id")):
        return wish
    if actor and actor.get("role") == "admin":
        return wish
    raise HTTPException(status_code=404, detail="Conversation not found")


async def mark_wish_read(wish_id: str, user: dict):
    wish = await wish_for_participant(wish_id, user["user_id"], user)
    if user["user_id"] not in (wish.get("to_user_id"), wish.get("from_user_id")):
        return {"ok": True}
    field = "read_by_to" if wish.get("to_user_id") == user["user_id"] else "read_by_from"
    await db().wishes.update_one({"wish_id": wish_id}, {"$set": {field: True}})
    return {"ok": True}


async def mark_direct_read(conv: dict, user: dict):
    if user["user_id"] not in participant_ids("direct", conv):
        return {"ok": True}
    last_read = dict(conv.get("last_read_at") or {})
    last_read[user["user_id"]] = D["now_utc"]().isoformat()
    await db().chat_conversations.update_one(
        {"conversation_id": conv["conversation_id"]},
        {"$set": {"last_read_at": last_read}},
    )
    return {"ok": True}


async def push_wish(user_id: str, payload: dict):
    subs = await db().push_subscriptions.find({"user_id": user_id, "celebrations": {"$ne": False}}, {"_id": 0}).to_list(50)
    if subs:
        await D["push_to_subscriptions"](subs, payload)


async def push_direct(user_id: str, sender_name: str, preview: str, thread_id: str):
    subs = await db().push_subscriptions.find({"user_id": user_id, "messages": {"$ne": False}}, {"_id": 0}).to_list(50)
    if not subs:
        return
    await D["push_to_subscriptions"](subs, {
        "title": f"{sender_name or 'Someone'} sent a message",
        "body": (preview or "Photo")[:180],
        "tag": thread_id,
        "url": f"/wishes?open={thread_id}",
    })


def preview_of(text: str, photo_path: Optional[str]) -> str:
    return text or ("Photo" if photo_path else "")


async def denial_against(sender: dict, other_id: str) -> Optional[str]:
    people = await load_people([other_id])
    groups, scoped, company_on, blocked, _mine = await gate_context(sender, [other_id])
    return send_denial(sender, people.get(other_id), company_on, other_id in blocked, groups, scoped)


async def send_wish_message(payload, user: dict):
    msg = checked_text(payload.message)
    prepared = prepare_chat_photo(payload.image_b64)
    if not msg and not prepared:
        raise HTTPException(status_code=400, detail="Write a message or attach a photo")
    if payload.to_user_id == user["user_id"]:
        raise HTTPException(status_code=400, detail="You can't wish yourself")
    today = D["local_today_date"](user)
    occasion = next((
        item for item in await D["compute_celebrations"](today, 7, back=3)
        if item["user_id"] == payload.to_user_id and item["kind"] == payload.kind
    ), None)
    if not occasion:
        raise HTTPException(status_code=400, detail="There's no celebration to wish them for right now")
    target = await db().users.find_one({"user_id": payload.to_user_id}, CHAT_PERSON_FIELDS)
    groups = await D["load_visibility_groups"]()
    scoped = await D["scoped_ids_for_directory"](user)
    if not target or not can_see_person(user, target, groups, scoped):
        raise HTTPException(status_code=403, detail="You can only wish someone you can see in the directory.")
    denial = await denial_against(user, payload.to_user_id)
    if denial and denial != "You can no longer message this person.":
        raise HTTPException(status_code=403, detail=denial)
    existing = await db().wishes.find_one(
        {"from_user_id": user["user_id"], "to_user_id": payload.to_user_id, "kind": payload.kind, "occasion_date": occasion["date"]},
        {"_id": 0, "wish_id": 1},
    )
    if existing:
        raise HTTPException(status_code=400, detail="You already sent a wish — reply in the conversation instead")
    await charge_rate(user["user_id"], "message", CHAT_MSG_LIMIT, timedelta(minutes=1), MSG_RATE_DETAIL)
    now_iso = D["now_utc"]().isoformat()
    wish_id = f"wish_{uuid.uuid4().hex[:12]}"
    entry = {
        "message_id": f"msg_{uuid.uuid4().hex[:12]}",
        "from_user_id": user["user_id"], "from_name": user.get("name"),
        "message": msg, "created_at": now_iso,
    }
    if prepared:
        entry["photo_path"] = await asyncio.to_thread(save_chat_photo, wish_id, prepared)
    doc = {
        "wish_id": wish_id, "to_user_id": payload.to_user_id, "to_name": occasion["name"],
        "from_user_id": user["user_id"], "from_name": user.get("name"), "kind": payload.kind,
        "occasion_date": occasion["date"], "years": occasion.get("years"),
        "messages": [entry],
        "created_at": now_iso, "updated_at": now_iso, "read_by_from": True, "read_by_to": False,
    }
    await db().wishes.insert_one(dict(doc))
    D["track"](asyncio.create_task(push_wish(payload.to_user_id, {
        "title": f"{user.get('name')} sent you a {D['KIND_LABEL'][payload.kind]} wish",
        "body": preview_of(msg, entry.get("photo_path"))[:180],
        "tag": wish_id, "url": f"/wishes?open={wish_id}",
    })))
    return {"ok": True, "wish": wish_view(doc, user["user_id"])}


async def append_wish_message(wish: dict, user: dict, text: str, image_b64: Optional[str]):
    msg = checked_text(text)
    prepared = prepare_chat_photo(image_b64)
    if not msg and not prepared:
        raise HTTPException(status_code=400, detail="Write a message or attach a photo")
    other_id = wish["from_user_id"] if wish.get("to_user_id") == user["user_id"] else wish.get("to_user_id")
    denial = await denial_against(user, other_id)
    if denial:
        raise HTTPException(status_code=403, detail=denial)
    await charge_rate(user["user_id"], "message", CHAT_MSG_LIMIT, timedelta(minutes=1), MSG_RATE_DETAIL)
    now_iso = D["now_utc"]().isoformat()
    entry = {
        "message_id": f"msg_{uuid.uuid4().hex[:12]}",
        "from_user_id": user["user_id"], "from_name": user.get("name"),
        "message": msg, "created_at": now_iso,
    }
    if prepared:
        entry["photo_path"] = await asyncio.to_thread(save_chat_photo, wish["wish_id"], prepared)
    i_am_to = wish.get("to_user_id") == user["user_id"]
    await db().wishes.update_one({"wish_id": wish["wish_id"]}, {
        "$push": {"messages": entry},
        "$set": {"updated_at": now_iso, "read_by_to": i_am_to, "read_by_from": not i_am_to},
    })
    D["track"](asyncio.create_task(push_wish(other_id, {
        "title": f"{user.get('name')} replied",
        "body": preview_of(msg, entry.get("photo_path"))[:180],
        "tag": wish["wish_id"], "url": f"/wishes?open={wish['wish_id']}",
    })))
    return {"ok": True, "message": entry}


async def latest_between(me: str, other_id: str):
    direct = await db().chat_conversations.find_one({"pair_key": pair_key(me, other_id)}, {"_id": 0})
    wishes = await db().wishes.find(
        {"$or": [
            {"from_user_id": me, "to_user_id": other_id},
            {"from_user_id": other_id, "to_user_id": me},
        ]},
        {"_id": 0},
    ).sort("updated_at", -1).to_list(1)
    wish = wishes[0] if wishes else None
    if direct and wish:
        if (direct.get("updated_at") or "") >= (wish.get("updated_at") or ""):
            return "direct", direct
        return "wish", wish
    if direct:
        return "direct", direct
    if wish:
        return "wish", wish
    return None, None


async def open_conversation(user: dict, other_id: str):
    if other_id == user["user_id"]:
        raise HTTPException(status_code=400, detail="You can't message yourself.")
    other = await db().users.find_one({"user_id": other_id}, CHAT_PERSON_FIELDS)
    kind, existing = await latest_between(user["user_id"], other_id)
    groups = await D["load_visibility_groups"]()
    scoped = await D["scoped_ids_for_directory"](user)
    visible = bool(other) and can_see_person(user, other, groups, scoped)
    if not visible:
        if existing:
            return kind, existing, False
        raise HTTPException(status_code=404, detail="Not found")
    if existing:
        return kind, existing, False
    denial = await denial_against(user, other_id)
    if denial:
        raise HTTPException(status_code=403, detail=denial)
    await charge_rate(user["user_id"], "conversation", CHAT_NEW_LIMIT, timedelta(hours=1), NEW_RATE_DETAIL)
    now_iso = D["now_utc"]().isoformat()
    doc = {
        "conversation_id": f"chat_{uuid.uuid4().hex[:12]}",
        "type": "direct",
        "pair_key": pair_key(user["user_id"], other_id),
        "participant_ids": sorted([user["user_id"], other_id]),
        "participant_names": {user["user_id"]: user.get("name"), other_id: other.get("name")},
        "created_at": now_iso,
        "updated_at": now_iso,
        "last_message": None,
        "last_read_at": {user["user_id"]: now_iso},
    }
    try:
        await db().chat_conversations.insert_one(dict(doc))
    except DuplicateKeyError:
        saved = await db().chat_conversations.find_one({"pair_key": doc["pair_key"]}, {"_id": 0})
        return "direct", saved, False
    return "direct", doc, True


async def append_direct_message(conv: dict, user: dict, text: str, image_b64: Optional[str]):
    msg = checked_text(text)
    prepared = prepare_chat_photo(image_b64)
    if not msg and not prepared:
        raise HTTPException(status_code=400, detail="Write a message or attach a photo")
    others = [uid for uid in participant_ids("direct", conv) if uid != user["user_id"]]
    other_id = others[0] if others else None
    denial = await denial_against(user, other_id)
    if denial:
        raise HTTPException(status_code=403, detail=denial)
    await charge_rate(user["user_id"], "message", CHAT_MSG_LIMIT, timedelta(minutes=1), MSG_RATE_DETAIL)
    now_iso = D["now_utc"]().isoformat()
    photo_path = await asyncio.to_thread(save_chat_photo, conv["conversation_id"], prepared) if prepared else None
    entry = {
        "message_id": f"msg_{uuid.uuid4().hex[:12]}",
        "conversation_id": conv["conversation_id"],
        "from_user_id": user["user_id"],
        "from_name": user.get("name"),
        "body": msg,
        "created_at": now_iso,
    }
    if photo_path:
        entry["photo_path"] = photo_path
    await db().chat_messages.insert_one(dict(entry))
    names = dict(conv.get("participant_names") or {})
    names[user["user_id"]] = user.get("name")
    last_read = dict(conv.get("last_read_at") or {})
    last_read[user["user_id"]] = now_iso
    await db().chat_conversations.update_one({"conversation_id": conv["conversation_id"]}, {"$set": {
        "updated_at": now_iso,
        "last_message": public_message(entry),
        "last_read_at": last_read,
        "participant_names": names,
    }})
    if other_id:
        D["track"](asyncio.create_task(push_direct(other_id, user.get("name"), preview_of(msg, photo_path), conv["conversation_id"])))
    return {"ok": True, "message": public_message(entry)}


async def load_thread(thread_id: str):
    direct = await db().chat_conversations.find_one({"conversation_id": thread_id}, {"_id": 0})
    if direct:
        messages = await db().chat_messages.find({"conversation_id": thread_id}, {"_id": 0}).sort("created_at", 1).to_list(1000)
        return "direct", direct, messages
    wish = await db().wishes.find_one({"wish_id": thread_id}, {"_id": 0})
    if wish:
        return "wish", wish, wish.get("messages") or []
    return None, None, []


async def thread_payload(thread_id: str, user: dict) -> dict:
    kind, doc, messages = await load_thread(thread_id)
    if not kind:
        raise HTTPException(status_code=404, detail="Conversation not found")
    people_ids = participant_ids(kind, doc)
    if user.get("role") != "admin" and user["user_id"] not in people_ids:
        raise HTTPException(status_code=403, detail="Not allowed")
    other_id = next((uid for uid in people_ids if uid != user["user_id"]), None)
    denial = None
    blocked_by_me = False
    if other_id and user["user_id"] in people_ids:
        _groups, _scoped, _company, blocked, mine = await gate_context(user, [other_id])
        blocked_by_me = other_id in mine
        denial = await denial_against(user, other_id)
    elif user["user_id"] not in people_ids:
        denial = "Only the two people in this conversation can send."
    names = {}
    if kind == "direct":
        names = doc.get("participant_names") or {}
        other_name = names.get(other_id)
    else:
        view = wish_view(dict(doc), user["user_id"])
        other_name = view.get("other_name")
        other_id = view.get("other_user_id")
    return {
        "thread_id": thread_id,
        "thread_type": kind,
        "wish_id": doc.get("wish_id"),
        "kind": doc.get("kind"),
        "years": doc.get("years"),
        "occasion_date": doc.get("occasion_date"),
        "other_user_id": other_id,
        "other_name": other_name,
        "from_name": doc.get("from_name") or names.get(doc.get("from_user_id")),
        "to_name": doc.get("to_name") or names.get(doc.get("to_user_id")),
        "direction": "received" if kind == "wish" and doc.get("to_user_id") == user["user_id"] else "sent",
        "messages": [public_message(message) for message in messages],
        "can_send": denial is None and user["user_id"] in people_ids,
        "send_block": denial,
        "blocked_by_me": blocked_by_me,
        "updated_at": doc.get("updated_at"),
    }


async def block_person(user: dict, other_id: str):
    if other_id == user["user_id"]:
        raise HTTPException(status_code=400, detail="You can't block yourself.")
    other = await db().users.find_one({"user_id": other_id}, CHAT_PERSON_FIELDS)
    _kind, existing = await latest_between(user["user_id"], other_id)
    groups = await D["load_visibility_groups"]()
    scoped = await D["scoped_ids_for_directory"](user)
    visible = bool(other) and can_see_person(user, other, groups, scoped)
    if not other or (not visible and not existing):
        raise HTTPException(status_code=404, detail="Not found")
    now_iso = D["now_utc"]().isoformat()
    try:
        await db().chat_blocks.update_one(
            {"blocker_id": user["user_id"], "blocked_id": other_id},
            {"$setOnInsert": {
                "block_id": f"blk_{uuid.uuid4().hex[:12]}",
                "blocker_id": user["user_id"],
                "blocked_id": other_id,
                "created_at": now_iso,
            }},
            upsert=True,
        )
    except DuplicateKeyError:
        pass
    return {"ok": True}


async def report_thread(user: dict, thread_id: str, reason: str, message_ids: Optional[list]):
    cleaned = (reason or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Say why you're reporting this")
    if len(cleaned) > WISH_MAX:
        raise HTTPException(status_code=400, detail=f"Keep it under {WISH_MAX} characters")
    kind, doc, messages = await load_thread(thread_id)
    if not kind:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if user["user_id"] not in participant_ids(kind, doc):
        raise HTTPException(status_code=403, detail="Not allowed")
    if message_ids:
        wanted = set(message_ids)
        chosen = [message for message in messages if message_key(message) in wanted or message.get("created_at") in wanted]
        if not chosen:
            raise HTTPException(status_code=400, detail="Those messages are no longer in this conversation.")
    else:
        chosen = list(messages)
        if not chosen:
            raise HTTPException(status_code=400, detail="There's nothing to report.")
    snapshot = []
    for message in chosen:
        item = public_message(message)
        snapshot.append({
            "message_id": item.get("message_id"),
            "from_user_id": item.get("from_user_id"),
            "from_name": item.get("from_name"),
            "body": item.get("body") or "",
            "photo_path": item.get("photo_path"),
            "created_at": item.get("created_at"),
        })
    report_id = f"rpt_{uuid.uuid4().hex[:12]}"
    await db().chat_reports.insert_one({
        "report_id": report_id,
        "thread_id": thread_id,
        "thread_type": kind,
        "reporter_id": user["user_id"],
        "reporter_name": user.get("name"),
        "reason": cleaned,
        "message_ids": [item.get("message_id") for item in snapshot],
        "snapshot": snapshot,
        "status": "open",
        "created_at": D["now_utc"]().isoformat(),
    })
    return {"ok": True, "report_id": report_id}


def thread_title(kind: str, doc: dict) -> str:
    if kind == "wish":
        return " · ".join(part for part in (doc.get("from_name"), doc.get("to_name")) if part)
    names = [name for name in (doc.get("participant_names") or {}).values() if name]
    return " · ".join(names)


def thread_preview(kind: str, doc: dict, messages: list) -> str:
    if kind == "direct":
        last = doc.get("last_message") or {}
    else:
        last = messages[-1] if messages else {}
    return preview_of(message_text(last), last.get("photo_path"))


async def admin_thread_list(q: str) -> list:
    wishes = await db().wishes.find({}, {"_id": 0}).sort("updated_at", -1).to_list(500)
    directs = await db().chat_conversations.find({}, {"_id": 0}).sort("updated_at", -1).to_list(500)
    rows = []
    for wish in wishes:
        rows.append({
            "thread_id": wish.get("wish_id"),
            "thread_type": "wish",
            "title": thread_title("wish", wish),
            "participants": [
                {"user_id": wish.get("from_user_id"), "name": wish.get("from_name")},
                {"user_id": wish.get("to_user_id"), "name": wish.get("to_name")},
            ],
            "updated_at": wish.get("updated_at"),
            "preview": thread_preview("wish", wish, wish.get("messages") or []),
            "kind": wish.get("kind"),
        })
    for conv in directs:
        names = conv.get("participant_names") or {}
        rows.append({
            "thread_id": conv.get("conversation_id"),
            "thread_type": "direct",
            "title": thread_title("direct", conv),
            "participants": [{"user_id": uid, "name": names.get(uid)} for uid in (conv.get("participant_ids") or [])],
            "updated_at": conv.get("updated_at"),
            "preview": thread_preview("direct", conv, []),
            "kind": None,
        })
    rows.sort(key=lambda row: row.get("updated_at") or "", reverse=True)
    query = (q or "").strip().lower()
    if query:
        rows = [row for row in rows if query in (row.get("title") or "").lower()]
    return rows[:200]


async def admin_thread_detail(thread_id: str) -> dict:
    kind, doc, messages = await load_thread(thread_id)
    if not kind:
        raise HTTPException(status_code=404, detail="Conversation not found")
    ids = participant_ids(kind, doc)
    people = await load_people(ids)
    if kind == "direct":
        names = doc.get("participant_names") or {}
    else:
        names = {doc.get("from_user_id"): doc.get("from_name"), doc.get("to_user_id"): doc.get("to_name")}
    return {
        "thread_id": thread_id,
        "thread_type": kind,
        "kind": doc.get("kind"),
        "years": doc.get("years"),
        "occasion_date": doc.get("occasion_date"),
        "updated_at": doc.get("updated_at"),
        "participants": [
            {
                "user_id": uid,
                "name": (people.get(uid) or {}).get("name") or names.get(uid),
                "chat_disabled": (people.get(uid) or {}).get("chat_disabled") is True,
            }
            for uid in ids
        ],
        "messages": [public_message(message) for message in messages],
    }


async def admin_people(q: str) -> list:
    people = await db().users.find({}, {"_id": 0, "user_id": 1, "name": 1, "site": 1, "role": 1, "chat_disabled": 1}).sort("name", 1).to_list(2000)
    query = (q or "").strip().lower()
    rows = []
    for person in people:
        name = person.get("name") or ""
        if query and query not in name.lower() and query not in (person.get("site") or "").lower():
            continue
        rows.append({
            "user_id": person.get("user_id"),
            "name": name,
            "site": person.get("site"),
            "role": person.get("role"),
            "chat_disabled": person.get("chat_disabled") is True,
        })
        if len(rows) >= 30:
            break
    return rows


async def authorize_chat_photo(user_id: str, thread_id: str):
    viewer = await db().users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1, "role": 1})
    if not viewer:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if viewer.get("role") == "admin":
        return
    direct = await db().chat_conversations.find_one({"conversation_id": thread_id}, {"_id": 0, "participant_ids": 1})
    if direct and user_id in (direct.get("participant_ids") or []):
        return
    wish = await db().wishes.find_one({"wish_id": thread_id}, {"_id": 0, "from_user_id": 1, "to_user_id": 1})
    if wish and user_id in (wish.get("from_user_id"), wish.get("to_user_id")):
        return
    raise HTTPException(status_code=403, detail="Not allowed")


def discard_chat_photo(path) -> None:
    """Delete a chat image. Anything outside the chat prefix, including a missing file, is left alone."""
    app_name = D.get("APP_NAME") or ""
    if not isinstance(path, str) or not path.startswith(f"{app_name}/chat/"):
        return
    try:
        D["scrub_object"](path)
    except Exception:
        logger.warning("Chat purge left a photo file in place")


async def run_chat_purge(run_key: Optional[str] = None) -> dict:
    cutoff = (D["now_utc"]() - timedelta(days=7)).isoformat()
    removed_messages = 0
    removed_wish_messages = 0
    removed_threads = 0
    old_messages = await db().chat_messages.find({"created_at": {"$lt": cutoff}}, {"_id": 0}).to_list(10000)
    touched = set()
    for message in old_messages:
        discard_chat_photo(message.get("photo_path"))
        if message.get("conversation_id"):
            touched.add(message["conversation_id"])
    if old_messages:
        await db().chat_messages.delete_many({"created_at": {"$lt": cutoff}})
        removed_messages = len(old_messages)
    for conversation_id in touched:
        remaining = await db().chat_messages.count_documents({"conversation_id": conversation_id})
        if remaining == 0:
            await db().chat_conversations.delete_one({"conversation_id": conversation_id})
            removed_threads += 1
            continue
        newest = await db().chat_messages.find(
            {"conversation_id": conversation_id}, {"_id": 0},
        ).sort("created_at", -1).to_list(1)
        last = newest[0] if newest else None
        await db().chat_conversations.update_one(
            {"conversation_id": conversation_id},
            {"$set": {"last_message": public_message(last) if last else None}},
        )
    wishes = await db().wishes.find({}, {"_id": 0, "wish_id": 1, "messages": 1}).to_list(5000)
    for wish in wishes:
        kept, dropped = [], []
        for message in wish.get("messages") or []:
            created = message.get("created_at") or ""
            if created and created < cutoff:
                dropped.append(message)
            else:
                kept.append(message)
        if not dropped:
            continue
        for message in dropped:
            discard_chat_photo(message.get("photo_path"))
        removed_wish_messages += len(dropped)
        if kept:
            await db().wishes.update_one({"wish_id": wish["wish_id"]}, {"$set": {"messages": kept}})
        else:
            await db().wishes.delete_one({"wish_id": wish["wish_id"]})
            removed_threads += 1
    result = {"messages": removed_messages, "wish_messages": removed_wish_messages, "threads": removed_threads}
    if run_key:
        await db().cron_runs.update_one({"key": run_key}, {"$set": {"status": "done", **result}})
    if removed_messages or removed_wish_messages:
        logger.info("Chat purge removed %s chat messages and %s wish messages", removed_messages, removed_wish_messages)
    return result


def mount_cron(router, authorized):
    @router.post("/cron/chat-purge")
    async def cron_chat_purge(request: Request):
        if not authorized(request):
            raise HTTPException(status_code=401, detail="Unauthorized")
        try:
            envelope = await request.json()
        except ValueError:
            envelope = None
        if envelope is not None and not isinstance(envelope, dict):
            raise HTTPException(status_code=400, detail="Invalid body")
        run_id = request.headers.get("X-Webhook-Id") or (envelope or {}).get("run_id") or uuid.uuid4().hex
        run_key = f"chat-purge-{uuid.uuid4().hex}"
        await db().cron_runs.insert_one({
            "key": run_key, "run_id": run_id, "status": "queued", "created_at": D["now_utc"]().isoformat(),
        })
        D["track"](asyncio.create_task(run_chat_purge(run_key)))
        return {"ok": True, "queued": True}

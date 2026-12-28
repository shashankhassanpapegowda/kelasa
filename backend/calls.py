"""1:1 WebRTC call signaling.

The server authenticates each peer, relays call lifecycle and SDP/ICE
messages, and stores call metadata. Audio and video stay on a DTLS-SRTP
peer connection between the two browsers; this module never inspects,
terminates, or records media.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, HTTPException, WebSocket, WebSocketDisconnect
from starlette.requests import Request as StarletteRequest
from starlette.websockets import WebSocketState

import directory_chat

logger = logging.getLogger(__name__)

D: dict = {}

def ring_timeout_seconds() -> float:
    try:
        return float(os.environ.get("CALL_RING_TIMEOUT_SECONDS", "45"))
    except (TypeError, ValueError):
        return 45.0
MAX_SIGNAL_BYTES = 64 * 1024
DEFAULT_STUN = "stun:stun.l.google.com:19302"
HISTORY_LIMIT = 50


def disconnect_grace_seconds() -> float:
    try:
        return float(os.environ.get("CALL_DISCONNECT_GRACE_SECONDS", "20"))
    except (TypeError, ValueError):
        return 20.0

MEDIA_KINDS = {"audio", "video"}
CLIENT_TYPES = {
    "call.invite",
    "call.ringing",
    "call.accept",
    "call.decline",
    "call.cancel",
    "call.busy",
    "call.hangup",
    "webrtc.offer",
    "webrtc.answer",
    "webrtc.ice",
    "ping",
}

# In-memory signaling state. Media never lands here.
_connections: dict[str, set] = {}
_calls: dict[str, dict] = {}
_user_call: dict[str, str] = {}
_disconnect_tasks: dict[str, asyncio.Task] = {}
_lock = asyncio.Lock()


def configure(deps: dict):
    D.update(deps)
    router = deps["router"]
    user_dep = Depends(deps["get_current_user"])

    @router.get("/calls/ice-config")
    async def ice_config(user: dict = user_dep):
        return ice_servers(user.get("user_id") or "")

    @router.get("/calls/history")
    async def call_history(user: dict = user_dep):
        return {"calls": await history_for(user["user_id"])}

    @router.websocket("/calls/ws")
    async def calls_ws(websocket: WebSocket):
        await signaling_socket(websocket)


def reset_state():
    """Drop in-memory sockets and calls. Tests use this between cases."""
    for call in list(_calls.values()):
        task = call.get("timeout_task")
        if task and not task.done():
            task.cancel()
    for task in list(_disconnect_tasks.values()):
        if task and not task.done():
            task.cancel()
    _connections.clear()
    _calls.clear()
    _user_call.clear()
    _disconnect_tasks.clear()


def turn_credential_ttl() -> int:
    try:
        return int(os.environ.get("TURN_CREDENTIAL_TTL", "3600"))
    except (TypeError, ValueError):
        return 3600


def ephemeral_turn_credentials(user_id: str, secret: str) -> tuple[str, str]:
    ttl = turn_credential_ttl()
    username = f"{int(time.time()) + ttl}:{user_id}"
    digest = hmac.new(secret.encode(), username.encode(), hashlib.sha1).digest()
    credential = base64.b64encode(digest).decode()
    return username, credential


def ice_servers(user_id: str = "") -> dict:
    servers = [{"urls": DEFAULT_STUN}]
    raw = (os.environ.get("TURN_URLS") or "").strip()
    urls = [part.strip() for part in raw.split(",") if part.strip()]
    if urls:
        entry: dict = {"urls": urls if len(urls) > 1 else urls[0]}
        secret = (os.environ.get("TURN_AUTH_SECRET") or "").strip()
        if secret:
            username, credential = ephemeral_turn_credentials(user_id, secret)
            entry["username"] = username
            entry["credential"] = credential
        else:
            username = (os.environ.get("TURN_USERNAME") or "").strip()
            credential = (os.environ.get("TURN_CREDENTIAL") or "").strip()
            if username:
                entry["username"] = username
            if credential:
                entry["credential"] = credential
        servers.append(entry)
    return {"iceServers": servers}


def db():
    import server
    return server.db


def now_utc() -> datetime:
    if D.get("now_utc"):
        return D["now_utc"]()
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat()


async def ensure_indexes():
    await db().call_history.create_index("call_id", unique=True)
    await db().call_history.create_index([("caller_id", 1), ("created_at", -1)])
    await db().call_history.create_index([("callee_id", 1), ("created_at", -1)])


async def history_for(user_id: str) -> list:
    docs = await db().call_history.find(
        {"$or": [{"caller_id": user_id}, {"callee_id": user_id}]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(HISTORY_LIMIT)
    rows = []
    for doc in docs:
        outgoing = doc.get("caller_id") == user_id
        rows.append({
            "call_id": doc.get("call_id"),
            "peer_user_id": doc.get("callee_id") if outgoing else doc.get("caller_id"),
            "peer_name": doc.get("callee_name") if outgoing else doc.get("caller_name"),
            "direction": "outgoing" if outgoing else "incoming",
            "media": doc.get("media") or "audio",
            "status": doc.get("status"),
            "duration_seconds": int(doc.get("duration_seconds") or 0),
            "created_at": doc.get("created_at"),
            "ended_at": doc.get("ended_at"),
        })
    return rows


async def authenticate_socket(websocket: WebSocket) -> dict:
    """Reuse the HTTP session helper so cookie, expiry, and password gates match."""
    scope = dict(websocket.scope)
    # Starlette Request only accepts HTTP scopes; cookies and headers are the same on WS.
    scope["type"] = "http"
    scope.setdefault("method", "GET")
    request = StarletteRequest(scope, receive=websocket.receive)
    return await D["get_session_user"](request)


def websocket_origin_allowed(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    if D.get("origin_is_allowed"):
        return bool(D["origin_is_allowed"](origin))
    import server
    return server.origin_is_allowed(origin)


async def signaling_socket(websocket: WebSocket):
    await websocket.accept()
    if not websocket_origin_allowed(websocket):
        await _safe_send(websocket, {"type": "error", "code": "forbidden", "detail": "Origin not allowed"})
        await _safe_close(websocket, 1008)
        return
    user = None
    try:
        user = await authenticate_socket(websocket)
    except HTTPException as exc:
        code = 4401 if exc.status_code == 401 else 4403
        await _safe_send(websocket, {"type": "error", "code": "unauthorized", "detail": exc.detail})
        await _safe_close(websocket, code)
        return

    user_id = user["user_id"]
    await register(user_id, websocket)
    await _safe_send(websocket, {"type": "ready", "user_id": user_id})
    await replay_pending(user_id, websocket)
    try:
        while True:
            message = await websocket.receive_json()
            if not isinstance(message, dict):
                await _safe_send(websocket, {"type": "error", "code": "bad_message", "detail": "Expected an object"})
                continue
            await handle_message(user, websocket, message)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.info("Call socket closed for %s: %s", user_id, exc)
    finally:
        await unregister(user_id, websocket)


def _cancel_disconnect_task(user_id: str):
    task = _disconnect_tasks.pop(user_id, None)
    if task and not task.done():
        task.cancel()


async def register(user_id: str, websocket: WebSocket):
    async with _lock:
        _connections.setdefault(user_id, set()).add(websocket)
        _cancel_disconnect_task(user_id)


async def _finish_after_disconnect(user_id: str, call_id: str):
    try:
        await asyncio.sleep(disconnect_grace_seconds())
    except asyncio.CancelledError:
        return
    if _connections.get(user_id):
        return
    call = _calls.get(call_id)
    if not call or _user_call.get(user_id) != call_id:
        return
    if call["state"] == "ringing":
        if user_id == call["caller_id"]:
            await finish_call(call_id, "cancelled", "caller_disconnected")
        else:
            await finish_call(call_id, "missed", "callee_disconnected")
    elif call["state"] == "active":
        await finish_call(call_id, "answered", "peer_disconnected")


async def unregister(user_id: str, websocket: WebSocket):
    drop_call_id = None
    async with _lock:
        sockets = _connections.get(user_id)
        if sockets:
            sockets.discard(websocket)
            if not sockets:
                _connections.pop(user_id, None)
                drop_call_id = _user_call.get(user_id)
                if drop_call_id:
                    _cancel_disconnect_task(user_id)
                    _disconnect_tasks[user_id] = asyncio.create_task(
                        _finish_after_disconnect(user_id, drop_call_id)
                    )


async def replay_pending(user_id: str, websocket: WebSocket):
    call_id = _user_call.get(user_id)
    call = _calls.get(call_id) if call_id else None
    if not call:
        return
    if call["state"] == "ringing" and user_id == call["callee_id"]:
        await _safe_send(websocket, incoming_payload(call))
    elif call["state"] == "ringing" and user_id == call["caller_id"]:
        await _safe_send(websocket, ringing_payload(call))
    elif call["state"] == "active":
        await _safe_send(websocket, accepted_payload(call, user_id))


async def handle_message(user: dict, websocket: WebSocket, message: dict):
    kind = message.get("type")
    if kind not in CLIENT_TYPES:
        await _safe_send(websocket, {"type": "error", "code": "unknown_type", "detail": "Unknown signaling type"})
        return
    if kind == "ping":
        await _safe_send(websocket, {"type": "pong"})
        return
    if _payload_too_big(message):
        await _safe_send(websocket, {"type": "error", "code": "too_large", "detail": "Signaling payload is too large"})
        return
    if kind == "call.invite":
        await on_invite(user, websocket, message)
        return
    call_id = message.get("call_id")
    call = _calls.get(call_id) if call_id else None
    if not call or user["user_id"] not in (call["caller_id"], call["callee_id"]):
        await _safe_send(websocket, {"type": "error", "code": "no_call", "detail": "That call is not active"})
        return
    if kind == "call.ringing":
        await on_ringing(user, call)
    elif kind == "call.accept":
        await on_accept(user, call)
    elif kind == "call.decline":
        await on_decline(user, call)
    elif kind == "call.cancel":
        await on_cancel(user, call)
    elif kind == "call.busy":
        await on_busy(user, call)
    elif kind == "call.hangup":
        await on_hangup(user, call)
    elif kind in ("webrtc.offer", "webrtc.answer", "webrtc.ice"):
        await relay_webrtc(user, call, message)


async def on_invite(user: dict, websocket: WebSocket, message: dict):
    to_user_id = (message.get("to_user_id") or "").strip()
    media = message.get("media") if message.get("media") in MEDIA_KINDS else "audio"
    if not to_user_id or to_user_id == user["user_id"]:
        await _safe_send(websocket, {"type": "error", "code": "bad_peer", "detail": "Pick someone else to call"})
        return

    denial = await call_denial(user, to_user_id)
    if denial:
        await _safe_send(websocket, {"type": "error", "code": "forbidden", "detail": denial})
        return

    async with _lock:
        if user["user_id"] in _user_call:
            busy_self = True
        elif to_user_id in _user_call:
            busy_self = False
            peer_busy = True
        else:
            busy_self = False
            peer_busy = False
            call_id = f"call_{uuid.uuid4().hex[:16]}"
            callee = await load_person(to_user_id)
            caller = await load_person(user["user_id"])
            call = {
                "call_id": call_id,
                "caller_id": user["user_id"],
                "callee_id": to_user_id,
                "caller_name": (caller or {}).get("name") or user.get("name") or "Someone",
                "callee_name": (callee or {}).get("name") or "Someone",
                "caller_avatar": (caller or {}).get("avatar_path"),
                "callee_avatar": (callee or {}).get("avatar_path"),
                "media": media,
                "state": "ringing",
                "created_at": now_iso(),
                "accepted_at": None,
                "timeout_task": None,
            }
            _calls[call_id] = call
            _user_call[user["user_id"]] = call_id
            _user_call[to_user_id] = call_id

    if busy_self:
        await _safe_send(websocket, {"type": "error", "code": "busy", "detail": "You are already in a call"})
        return
    if peer_busy:
        await _safe_send(websocket, {
            "type": "call.busy",
            "to_user_id": to_user_id,
            "detail": "They are already in a call",
        })
        return

    call["timeout_task"] = asyncio.create_task(ring_timeout(call["call_id"]))
    await send_user(call["caller_id"], ringing_payload(call))
    await send_user(call["callee_id"], incoming_payload(call))
    spawn_incoming_push(call)


async def on_ringing(user: dict, call: dict):
    if user["user_id"] != call["callee_id"] or call["state"] != "ringing":
        return
    await send_user(call["caller_id"], {"type": "call.ringing", "call_id": call["call_id"]})


async def on_accept(user: dict, call: dict):
    if user["user_id"] != call["callee_id"] or call["state"] != "ringing":
        await send_user(user["user_id"], {"type": "error", "code": "bad_state", "detail": "This call cannot be accepted"})
        return
    async with _lock:
        if call["state"] != "ringing":
            return
        call["state"] = "active"
        call["accepted_at"] = now_iso()
        task = call.get("timeout_task")
        if task and not task.done():
            task.cancel()
    await send_user(call["caller_id"], accepted_payload(call, call["caller_id"]))
    await send_user(call["callee_id"], accepted_payload(call, call["callee_id"]))


async def on_decline(user: dict, call: dict):
    if user["user_id"] != call["callee_id"] or call["state"] != "ringing":
        return
    await finish_call(call["call_id"], "declined", "declined")


async def on_cancel(user: dict, call: dict):
    if user["user_id"] != call["caller_id"] or call["state"] != "ringing":
        return
    await finish_call(call["call_id"], "cancelled", "cancelled")


async def on_busy(user: dict, call: dict):
    if user["user_id"] != call["callee_id"] or call["state"] != "ringing":
        return
    await finish_call(call["call_id"], "declined", "busy")
    await send_user(call["caller_id"], {"type": "call.busy", "call_id": call["call_id"], "detail": "They are already in a call"})


async def on_hangup(user: dict, call: dict):
    if call["state"] == "ringing":
        if user["user_id"] == call["caller_id"]:
            await finish_call(call["call_id"], "cancelled", "cancelled")
        else:
            await finish_call(call["call_id"], "declined", "declined")
        return
    if call["state"] == "active":
        await finish_call(call["call_id"], "answered", "hangup")


async def relay_webrtc(user: dict, call: dict, message: dict):
    if call["state"] != "active":
        await send_user(user["user_id"], {"type": "error", "code": "bad_state", "detail": "Accept the call before sending media signaling"})
        return
    peer_id = call["callee_id"] if user["user_id"] == call["caller_id"] else call["caller_id"]
    payload = {"type": message["type"], "call_id": call["call_id"], "from_user_id": user["user_id"]}
    if message["type"] == "webrtc.ice":
        payload["candidate"] = message.get("candidate")
    else:
        payload["sdp"] = message.get("sdp")
    await send_user(peer_id, payload)


async def ring_timeout(call_id: str):
    try:
        await asyncio.sleep(ring_timeout_seconds())
    except asyncio.CancelledError:
        return
    call = _calls.get(call_id)
    if call and call["state"] == "ringing":
        await finish_call(call_id, "missed", "timeout")


async def finish_call(call_id: str, status: str, reason: str):
    async with _lock:
        call = _calls.pop(call_id, None)
        if not call:
            return
        _user_call.pop(call["caller_id"], None)
        _user_call.pop(call["callee_id"], None)
        _cancel_disconnect_task(call["caller_id"])
        _cancel_disconnect_task(call["callee_id"])
        task = call.get("timeout_task")
        if task and not task.done():
            task.cancel()
    duration = 0
    if call.get("accepted_at"):
        try:
            started = datetime.fromisoformat(call["accepted_at"])
            duration = max(0, int((now_utc() - started).total_seconds()))
        except (TypeError, ValueError):
            duration = 0
        if status != "answered":
            status = "answered"
    ended = {
        "type": "call.ended",
        "call_id": call_id,
        "status": status,
        "reason": reason,
        "duration_seconds": duration,
    }
    if status == "declined":
        ended["type"] = "call.declined"
    elif status == "cancelled":
        ended["type"] = "call.cancelled"
    elif status == "missed":
        ended["type"] = "call.missed"
    await send_user(call["caller_id"], ended)
    await send_user(call["callee_id"], ended)
    await write_history(call, status, duration)


async def write_history(call: dict, status: str, duration: int):
    try:
        await db().call_history.insert_one({
            "call_id": call["call_id"],
            "caller_id": call["caller_id"],
            "callee_id": call["callee_id"],
            "caller_name": call.get("caller_name"),
            "callee_name": call.get("callee_name"),
            "media": call.get("media") or "audio",
            "status": status,
            "duration_seconds": duration,
            "created_at": call.get("created_at") or now_iso(),
            "ended_at": now_iso(),
        })
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not write call history: %s", exc)


async def call_denial(caller: dict, callee_id: str) -> Optional[str]:
    people = await directory_chat.load_people([callee_id, caller["user_id"]])
    callee = people.get(callee_id)
    groups, scoped, company_on, blocked, _mine = await directory_chat.gate_context(caller, [callee_id])
    denial = directory_chat.send_denial(caller, callee, company_on, callee_id in blocked, groups, scoped)
    if denial:
        return denial.replace("message", "call").replace("Messaging", "Calling").replace("Chat", "Calls")
    return None


async def load_person(user_id: str) -> Optional[dict]:
    return await db().users.find_one(
        {"user_id": user_id},
        {"_id": 0, "user_id": 1, "name": 1, "avatar_path": 1, "chat_disabled": 1, "pending_invite": 1, "role": 1, "site": 1},
    )


def incoming_payload(call: dict) -> dict:
    return {
        "type": "call.incoming",
        "call_id": call["call_id"],
        "from_user_id": call["caller_id"],
        "from_name": call.get("caller_name"),
        "from_avatar": call.get("caller_avatar"),
        "media": call.get("media") or "audio",
    }


def ringing_payload(call: dict) -> dict:
    return {
        "type": "call.ringing",
        "call_id": call["call_id"],
        "to_user_id": call["callee_id"],
        "to_name": call.get("callee_name"),
        "to_avatar": call.get("callee_avatar"),
        "media": call.get("media") or "audio",
    }


def accepted_payload(call: dict, viewer_id: str) -> dict:
    outgoing = viewer_id == call["caller_id"]
    return {
        "type": "call.accepted",
        "call_id": call["call_id"],
        "media": call.get("media") or "audio",
        "role": "caller" if outgoing else "callee",
        "peer_user_id": call["callee_id"] if outgoing else call["caller_id"],
        "peer_name": call.get("callee_name") if outgoing else call.get("caller_name"),
        "peer_avatar": call.get("callee_avatar") if outgoing else call.get("caller_avatar"),
        "accepted_at": call.get("accepted_at"),
    }


def spawn_incoming_push(call: dict):
    spawn = D.get("spawn_user_push")
    if not spawn:
        return
    name = call.get("caller_name") or "Someone"
    media = "Video" if call.get("media") == "video" else "Audio"
    try:
        spawn(call["callee_id"], {
            "title": f"Incoming call from {name}",
            "body": f"{media} call",
            "tag": f"call_{call['call_id']}",
            "url": "/wishes",
            "_preference": "messages",
            "_urgency": "high",
            "_ttl": 60,
        })
    except Exception as exc:  # noqa: BLE001
        logger.info("Incoming call push skipped: %s", exc)


async def send_user(user_id: str, payload: dict):
    sockets = list(_connections.get(user_id) or [])
    for websocket in sockets:
        await _safe_send(websocket, payload)


async def _safe_send(websocket: WebSocket, payload: dict):
    if websocket.client_state != WebSocketState.CONNECTED:
        return
    try:
        await websocket.send_json(payload)
    except Exception:  # noqa: BLE001
        return


async def _safe_close(websocket: WebSocket, code: int):
    try:
        await websocket.close(code=code)
    except Exception:  # noqa: BLE001
        return


def _payload_too_big(message: dict) -> bool:
    try:
        return len(str(message)) > MAX_SIGNAL_BYTES
    except Exception:  # noqa: BLE001
        return True

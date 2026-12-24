"""Authenticated WebRTC signaling, ICE config, and call history."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_calls_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:calls-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "calls-test-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-calls-uploads")
os.environ.setdefault("FACE_RECOGNITION_ENABLED", "false")


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _users():
    return [
        ("call_a", "employee", "Alpha", "Call Asha", {}),
        ("call_b", "employee", "Alpha", "Call Bala", {}),
        ("call_c", "employee", "Alpha", "Call Chaya", {}),
        ("call_block_a", "employee", "Alpha", "Block Asha", {}),
        ("call_block_b", "employee", "Alpha", "Block Bala", {}),
        ("call_hidden", "employee", "Gamma", "Hidden Hari", {}),
        ("call_off", "employee", "Alpha", "Off Omar", {"chat_disabled": True}),
        ("call_pw", "employee", "Alpha", "Password Pia", {"must_change_password": True}),
        ("boss", "admin", None, "Boss Admin", {}),
    ]


async def _seed(database):
    now = datetime.now(timezone.utc)
    for user_id, role, site, name, extra in _users():
        await database.users.insert_one({
            "user_id": user_id,
            "email": f"{user_id}@calls.example",
            "name": name,
            "role": role,
            "site": site,
            "timezone": "Asia/Kolkata",
            "created_at": now.isoformat(),
            **extra,
        })
        await database.user_sessions.insert_one({
            "user_id": user_id,
            "session_token": f"tok_{user_id}",
            "expires_at": (now + timedelta(days=2)).isoformat(),
            "created_at": now.isoformat(),
        })
    await database.user_sessions.insert_one({
        "user_id": "call_a",
        "session_token": "tok_expired_call",
        "expires_at": (now - timedelta(minutes=5)).isoformat(),
        "created_at": now.isoformat(),
    })
    for name in ("Alpha", "Gamma"):
        await database.sites.insert_one({"unit_id": f"site_{name.lower()}", "name": name, "created_at": now.isoformat()})


@pytest.fixture(scope="module")
def api():
    from mongomock_motor import AsyncMongoMockClient
    import server
    import calls
    server.db = AsyncMongoMockClient()["kelasa_calls_test"]
    asyncio.run(_seed(server.db))
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        yield client
    calls.reset_state()


@pytest.fixture(autouse=True)
def _clean_calls():
    import calls
    calls.reset_state()
    yield
    calls.reset_state()


def _recv_until(ws, wanted, limit=8):
    seen = []
    for _ in range(limit):
        message = ws.receive_json()
        seen.append(message)
        if message.get("type") == wanted:
            return message
    raise AssertionError(f"did not receive {wanted}: {seen}")


def test_ice_config_requires_auth_and_never_hardcodes_turn_secrets(api, monkeypatch):
    assert api.get("/api/calls/ice-config").status_code == 401
    monkeypatch.delenv("TURN_URLS", raising=False)
    monkeypatch.delenv("TURN_USERNAME", raising=False)
    monkeypatch.delenv("TURN_CREDENTIAL", raising=False)
    plain = api.get("/api/calls/ice-config", headers=_headers("tok_call_a"))
    assert plain.status_code == 200
    servers = plain.json()["iceServers"]
    assert servers[0]["urls"] == "stun:stun.l.google.com:19302"
    assert all("credential" not in row for row in servers)

    monkeypatch.setenv("TURN_URLS", "turn:turn.example:3478,turns:turn.example:5349")
    monkeypatch.setenv("TURN_USERNAME", "kelasa")
    monkeypatch.setenv("TURN_CREDENTIAL", "from-env")
    turned = api.get("/api/calls/ice-config", headers=_headers("tok_call_a")).json()["iceServers"]
    assert turned[1]["urls"] == ["turn:turn.example:3478", "turns:turn.example:5349"]
    assert turned[1]["username"] == "kelasa"
    assert turned[1]["credential"] == "from-env"


def test_history_requires_auth_and_is_isolated(api):
    assert api.get("/api/calls/history").status_code == 401
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a")) as caller:
        with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_b")) as callee:
            caller.receive_json()
            callee.receive_json()
            caller.send_json({"type": "call.invite", "to_user_id": "call_b", "media": "audio"})
            ringing = _recv_until(caller, "call.ringing")
            incoming = _recv_until(callee, "call.incoming")
            assert incoming["from_name"] == "Call Asha"
            callee.send_json({"type": "call.accept", "call_id": incoming["call_id"]})
            _recv_until(caller, "call.accepted")
            _recv_until(callee, "call.accepted")
            caller.send_json({"type": "call.hangup", "call_id": ringing["call_id"]})
            _recv_until(caller, "call.ended")

    mine = api.get("/api/calls/history", headers=_headers("tok_call_a")).json()["calls"]
    theirs = api.get("/api/calls/history", headers=_headers("tok_call_b")).json()["calls"]
    outsider = api.get("/api/calls/history", headers=_headers("tok_call_c")).json()["calls"]
    assert mine and mine[0]["peer_user_id"] == "call_b"
    assert mine[0]["status"] == "answered"
    assert "sdp" not in mine[0] and "media_bytes" not in mine[0]
    assert theirs and theirs[0]["peer_user_id"] == "call_a"
    assert outsider == []


def test_websocket_rejects_missing_and_expired_sessions(api):
    with api.websocket_connect("/api/calls/ws") as ws:
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == "unauthorized"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_expired_call")) as ws:
        err = ws.receive_json()
        assert err["code"] == "unauthorized"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    with api.websocket_connect("/api/calls/ws", headers={"Cookie": "session_token=tok_expired_call"}) as ws:
        err = ws.receive_json()
        assert err["code"] == "unauthorized"


def test_websocket_accepts_session_cookie(api):
    with api.websocket_connect("/api/calls/ws", headers={"Cookie": "session_token=tok_call_a"}) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["user_id"] == "call_a"


def test_invite_accept_sdp_ice_hangup_flow(api):
    offer = {"type": "offer", "sdp": "v=0\r\na=fingerprint:sha-256 AA:BB\r\n"}
    answer = {"type": "answer", "sdp": "v=0\r\na=fingerprint:sha-256 CC:DD\r\n"}
    candidate = {"candidate": "candidate:1 1 UDP 1 127.0.0.1 9 typ host", "sdpMid": "0", "sdpMLineIndex": 0}
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a")) as caller:
        with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_b")) as callee:
            caller.receive_json()
            callee.receive_json()
            caller.send_json({"type": "call.invite", "to_user_id": "call_b", "media": "video"})
            ringing = _recv_until(caller, "call.ringing")
            incoming = _recv_until(callee, "call.incoming")
            assert incoming["media"] == "video"
            callee.send_json({"type": "call.ringing", "call_id": incoming["call_id"]})
            callee.send_json({"type": "call.accept", "call_id": incoming["call_id"]})
            accepted = _recv_until(caller, "call.accepted")
            _recv_until(callee, "call.accepted")
            assert accepted["role"] == "caller"
            caller.send_json({"type": "webrtc.offer", "call_id": ringing["call_id"], "sdp": offer})
            relayed_offer = _recv_until(callee, "webrtc.offer")
            assert relayed_offer["sdp"] == offer
            callee.send_json({"type": "webrtc.answer", "call_id": ringing["call_id"], "sdp": answer})
            relayed_answer = _recv_until(caller, "webrtc.answer")
            assert relayed_answer["sdp"] == answer
            caller.send_json({"type": "webrtc.ice", "call_id": ringing["call_id"], "candidate": candidate})
            relayed_ice = _recv_until(callee, "webrtc.ice")
            assert relayed_ice["candidate"] == candidate
            caller.send_json({"type": "call.hangup", "call_id": ringing["call_id"]})
            ended = _recv_until(callee, "call.ended")
            assert ended["status"] == "answered"


def test_busy_and_block_enforcement(api):
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a")) as caller:
        with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_b")) as callee:
            with api.websocket_connect("/api/calls/ws", headers=_headers("tok_boss")) as other:
                caller.receive_json()
                callee.receive_json()
                other.receive_json()
                caller.send_json({"type": "call.invite", "to_user_id": "call_b", "media": "audio"})
                incoming = _recv_until(callee, "call.incoming")
                callee.send_json({"type": "call.accept", "call_id": incoming["call_id"]})
                _recv_until(caller, "call.accepted")
                _recv_until(callee, "call.accepted")
                other.send_json({"type": "call.invite", "to_user_id": "call_b", "media": "audio"})
                busy = _recv_until(other, "call.busy")
                assert busy["type"] == "call.busy"
                caller.send_json({"type": "call.hangup", "call_id": incoming["call_id"]})
                _recv_until(caller, "call.ended")

    blocked = api.post("/api/chat/blocks", headers=_headers("tok_call_block_a"), json={"user_id": "call_block_b"})
    assert blocked.status_code == 200, blocked.text
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_block_a")) as caller:
        with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_block_b")) as callee:
            caller.receive_json()
            callee.receive_json()
            caller.send_json({"type": "call.invite", "to_user_id": "call_block_b", "media": "audio"})
            err = _recv_until(caller, "error")
            assert err["code"] == "forbidden"


def test_chat_disabled_cannot_place_a_call(api):
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_off")) as caller:
        caller.receive_json()
        caller.send_json({"type": "call.invite", "to_user_id": "call_a", "media": "audio"})
        err = _recv_until(caller, "error")
        assert err["code"] == "forbidden"


def test_ring_timeout_marks_missed(api, monkeypatch):
    monkeypatch.setenv("CALL_RING_TIMEOUT_SECONDS", "0.2")
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a")) as caller:
        with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_b")) as callee:
            caller.receive_json()
            callee.receive_json()
            caller.send_json({"type": "call.invite", "to_user_id": "call_b", "media": "audio"})
            _recv_until(callee, "call.incoming")
            missed = _recv_until(caller, "call.missed")
            assert missed["status"] == "missed"


def test_must_change_password_cannot_open_signaling(api):
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_pw")) as ws:
        err = ws.receive_json()
        assert err["code"] == "unauthorized"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_websocket_ping_pong(api):
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a")) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        ws.send_json({"type": "ping"})
        pong = ws.receive_json()
        assert pong["type"] == "pong"


def test_active_call_survives_brief_signaling_drop(api, monkeypatch):
    monkeypatch.setenv("CALL_DISCONNECT_GRACE_SECONDS", "2")
    callee_cm = api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_b"))
    caller_cm = api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a"))
    caller = caller_cm.__enter__()
    callee = callee_cm.__enter__()
    try:
        caller.receive_json()
        callee.receive_json()
        caller.send_json({"type": "call.invite", "to_user_id": "call_b", "media": "audio"})
        incoming = _recv_until(callee, "call.incoming")
        callee.send_json({"type": "call.accept", "call_id": incoming["call_id"]})
        _recv_until(caller, "call.accepted")
        _recv_until(callee, "call.accepted")
        caller_cm.__exit__(None, None, None)
        caller_cm = api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a"))
        caller = caller_cm.__enter__()
        ready = caller.receive_json()
        assert ready["type"] == "ready"
        replayed = _recv_until(caller, "call.accepted")
        assert replayed["call_id"] == incoming["call_id"]
        caller.send_json({"type": "webrtc.ice", "call_id": incoming["call_id"], "candidate": {"candidate": "candidate:1"}})
        relayed = _recv_until(callee, "webrtc.ice")
        assert relayed["candidate"]["candidate"] == "candidate:1"
        caller.send_json({"type": "call.hangup", "call_id": incoming["call_id"]})
        _recv_until(callee, "call.ended")
    finally:
        try:
            caller_cm.__exit__(None, None, None)
        except Exception:
            pass
        try:
            callee_cm.__exit__(None, None, None)
        except Exception:
            pass


def test_active_call_ends_after_disconnect_grace(api, monkeypatch):
    monkeypatch.setenv("CALL_DISCONNECT_GRACE_SECONDS", "0.2")
    with api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_b")) as callee:
        caller_cm = api.websocket_connect("/api/calls/ws", headers=_headers("tok_call_a"))
        caller = caller_cm.__enter__()
        caller.receive_json()
        callee.receive_json()
        caller.send_json({"type": "call.invite", "to_user_id": "call_b", "media": "video"})
        incoming = _recv_until(callee, "call.incoming")
        callee.send_json({"type": "call.accept", "call_id": incoming["call_id"]})
        _recv_until(caller, "call.accepted")
        _recv_until(callee, "call.accepted")
        caller_cm.__exit__(None, None, None)
        ended = _recv_until(callee, "call.ended")
        assert ended["reason"] == "peer_disconnected"

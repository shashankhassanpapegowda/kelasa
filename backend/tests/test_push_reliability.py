"""Push reliability: click URLs, preference gating, TTL and dead-subscription pruning."""
import asyncio
import inspect
import json
import os
import struct
from pathlib import Path

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "test_database")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:test@example.com")

from pywebpush import WebPushException

import push_delivery
import server

APPLE = "https://web.push.apple.com/3/device/abc"
FCM = "https://fcm.googleapis.com/fcm/send/abc"
MOZILLA = "https://updates.push.services.mozilla.com/wpush/v2/abc"


def _match(doc, query):
    if not query:
        return True
    for key, expected in query.items():
        value = doc.get(key)
        if isinstance(expected, dict) and "$ne" in expected:
            if value == expected["$ne"]:
                return False
            continue
        if isinstance(expected, dict) and "$in" in expected:
            if value not in expected["$in"]:
                return False
            continue
        if value != expected:
            return False
    return True


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    async def to_list(self, limit):
        return [dict(d) for d in self.docs[:limit]]


class _Collection:
    def __init__(self):
        self.docs = []

    def find(self, query, projection=None):
        return _Cursor([d for d in self.docs if _match(d, query)])

    async def delete_many(self, query):
        endpoints = set((query.get("endpoint") or {}).get("$in") or [])
        self.docs[:] = [d for d in self.docs if d.get("endpoint") not in endpoints]


class _DB:
    def __init__(self):
        self.push_subscriptions = _Collection()


class _Resp:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


def _gone(code, body):
    return WebPushException("push failed", response=_Resp(code, body))


# ---------- click URLs ----------
class TestPushUrls:
    def test_every_catalog_url_is_a_real_route(self):
        assert push_delivery.PUSH_URL
        for name, url in push_delivery.PUSH_URL.items():
            assert push_delivery.url_is_app_route(url), name

    def test_missed_checkout_digest_opens_admin_reports(self):
        assert push_delivery.PUSH_URL["missed_digest"] == "/admin/reports"
        assert "/reports" not in push_delivery.PUSH_URL.values()
        assert push_delivery.url_is_app_route("/reports") is False

    def test_known_destinations(self):
        assert push_delivery.PUSH_URL["payslip"] == "/salary"
        assert push_delivery.PUSH_URL["bank_decision"] == "/profile"
        assert push_delivery.PUSH_URL["bank_filed"] == "/admin#team"
        assert push_delivery.PUSH_URL["correction_decision"] == "/calendar"
        assert push_delivery.PUSH_URL["correction_filed"] == "/admin#corrections"
        assert push_delivery.PUSH_URL["leave_decision"] == "/leave"
        assert push_delivery.PUSH_URL["leave_filed"] == "/admin#leave"
        assert push_delivery.PUSH_URL["geofence_live"] == "/admin#live"
        assert push_delivery.PUSH_URL["geofence_alerts"] == "/admin#alerts"
        assert push_delivery.PUSH_URL["checkout_reminder"] == "/dashboard"
        assert push_delivery.PUSH_URL["wish"] == "/wishes"

    def test_unknown_admin_tab_is_not_a_route(self):
        assert push_delivery.url_is_app_route("/admin#not-a-tab") is False
        assert push_delivery.url_is_app_route("/admin#payroll") is True

    def test_server_uses_the_catalog_for_the_digest_and_leave(self):
        assert "PUSH_URL[\"missed_digest\"]" in inspect.getsource(server.run_missed_checkout_digest)
        payload = server.leave_push_payload(
            {"type_name": "Leave", "start_date": "2026-12-01", "end_date": "2026-12-01", "leave_id": "lv"},
            "approved", "", "Boss",
        )
        assert payload["url"] == push_delivery.PUSH_URL["leave_decision"] == "/leave"


# ---------- preferences ----------
class TestPreferenceGating:
    def test_decision_pushes_use_their_own_keys(self):
        assert push_delivery.preference_for_user_push({"url": "/salary"}) == "payslips"
        assert push_delivery.preference_for_user_push({"url": "/profile"}) == "bank_updates"
        assert push_delivery.preference_for_user_push({"url": "/calendar"}) == "attendance_corrections"
        assert push_delivery.preference_for_user_push({"url": "/leave"}) == "leave_updates"

    def test_unknown_url_stays_on_leave_updates(self):
        assert push_delivery.preference_for_user_push({"url": "/wishes"}) == "leave_updates"
        assert push_delivery.preference_for_user_push({}) == "leave_updates"

    def test_explicit_preference_overrides_the_url(self):
        assert push_delivery.preference_for_user_push({"url": "/salary", "_preference": "reminders"}) == "reminders"
        assert push_delivery.preference_for_user_push({"url": "/salary", "_preference": "nope"}) == "payslips"

    def test_missing_keys_default_on(self):
        flags = push_delivery.preference_flags({})
        assert set(flags) == set(push_delivery.PUSH_PREF_KEYS)
        assert all(flags.values())
        legacy = push_delivery.preference_flags({"leave_updates": False, "silent": True})
        assert legacy["leave_updates"] is False
        assert legacy["payslips"] is True
        assert legacy["bank_updates"] is True
        assert legacy["attendance_corrections"] is True
        assert push_delivery.preference_flags({"payslips": False})["payslips"] is False
        assert push_delivery.preference_flags(None)["reminders"] is True

    def _install(self, monkeypatch):
        db = _DB()
        sent = []

        async def capture(subs, payload):
            sent.append({"endpoints": [s["endpoint"] for s in subs], "payload": payload})
            return len(subs)

        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server, "push_to_subscriptions", capture)
        return db, sent

    def test_payslip_ignores_the_leave_toggle(self, monkeypatch):
        db, sent = self._install(monkeypatch)
        db.push_subscriptions.docs = [
            {"user_id": "u", "endpoint": "https://push/leave-off", "leave_updates": False},
            {"user_id": "u", "endpoint": "https://push/payslip-off", "payslips": False, "leave_updates": True},
            {"user_id": "u", "endpoint": "https://push/legacy"},
            {"user_id": "other", "endpoint": "https://push/other"},
        ]
        asyncio.run(server.push_to_user("u", {"title": "Payslip", "url": "/salary", "tag": "payslip-2026-11"}))
        assert sent[0]["endpoints"] == ["https://push/leave-off", "https://push/legacy"]

    def test_bank_and_correction_decisions_use_their_toggles(self, monkeypatch):
        db, sent = self._install(monkeypatch)
        db.push_subscriptions.docs = [
            {"user_id": "u", "endpoint": "https://push/bank-off", "bank_updates": False, "leave_updates": True},
            {"user_id": "u", "endpoint": "https://push/legacy-bank"},
        ]
        asyncio.run(server.push_to_user("u", {"title": "Bank details approved", "url": "/profile", "tag": "bank_1"}))
        assert sent[0]["endpoints"] == ["https://push/legacy-bank"]

        db.push_subscriptions.docs = [
            {"user_id": "u", "endpoint": "https://push/fix-off", "attendance_corrections": False},
            {"user_id": "u", "endpoint": "https://push/leave-off", "leave_updates": False},
        ]
        asyncio.run(server.push_to_user("u", {"title": "Correction approved", "url": "/calendar", "tag": "reg_1"}))
        assert sent[1]["endpoints"] == ["https://push/leave-off"]

    def test_leave_decision_still_follows_leave_updates(self, monkeypatch):
        db, sent = self._install(monkeypatch)
        db.push_subscriptions.docs = [
            {"user_id": "u", "endpoint": "https://push/off", "leave_updates": False, "payslips": True},
            {"user_id": "u", "endpoint": "https://push/on", "payslips": False},
        ]
        asyncio.run(server.push_to_user("u", server.leave_push_payload(
            {"type_name": "Leave", "start_date": "2026-12-01", "end_date": "2026-12-01", "leave_id": "lv"},
            "approved", "", None,
        )))
        assert sent[0]["endpoints"] == ["https://push/on"]


# ---------- TTL, urgency, pruning ----------
class TestDeliveryAndPruning:
    def test_ttl_and_urgency(self):
        assert push_delivery.PUSH_TTL_NORMAL == 24 * 60 * 60
        assert 0 < push_delivery.PUSH_TTL_LIVE < push_delivery.PUSH_TTL_NORMAL
        assert push_delivery.PUSH_TTL_LIVE <= 60 * 60

        normal = {"title": "Notice", "url": "/", "tag": "ann_1"}
        assert push_delivery.delivery_for(normal) == (push_delivery.PUSH_TTL_NORMAL, "normal")

        live = {"title": "Left", "url": "/admin#live", "tag": "gfa_1"}
        alerts = {"title": "Still out", "url": "/admin#alerts", "tag": "gfa_1"}
        assert push_delivery.delivery_for(live) == (push_delivery.PUSH_TTL_LIVE, "high")
        assert push_delivery.delivery_for(alerts) == (push_delivery.PUSH_TTL_LIVE, "high")

        # A test tap uses the alerts URL but must not expire in half an hour.
        test = {"title": "Test", "url": "/admin#alerts", "tag": "kelasa-test"}
        assert push_delivery.delivery_for(test) == (push_delivery.PUSH_TTL_NORMAL, "normal")

        checkout = {"title": "Check out", "url": "/dashboard", "tag": "checkout_att_1"}
        over = {"title": "Break", "url": "/admin#live", "tag": "over-break-u-2026-11-30"}
        assert push_delivery.delivery_for(checkout) == (push_delivery.PUSH_TTL_NORMAL, "high")
        assert push_delivery.delivery_for(over) == (push_delivery.PUSH_TTL_NORMAL, "high")

        payslip = {"title": "Payslip", "url": "/salary", "tag": "payslip-2026-11"}
        assert push_delivery.delivery_for(payslip) == (push_delivery.PUSH_TTL_NORMAL, "normal")

    def test_public_payload_hides_delivery_hints(self):
        body = push_delivery.public_payload({"title": "Hi", "_ttl": 1, "_preference": "payslips"}, False)
        assert body == {
            "title": "Hi", "silent": False,
            "icon": push_delivery.PUSH_ICON, "badge": push_delivery.PUSH_BADGE,
        }
        custom = push_delivery.public_payload({"title": "Hi", "icon": "/icons/other.png"}, True)
        assert custom["icon"] == "/icons/other.png"
        assert custom["badge"] == push_delivery.PUSH_BADGE
        assert custom["silent"] is True

    def test_dead_subscription_matrix(self):
        dead = push_delivery.subscription_is_dead
        assert dead(FCM, 404, "") is True
        assert dead(FCM, 410, "") is True
        assert dead(FCM, 403, "") is True
        assert dead(FCM, 403, "Forbidden") is True
        assert dead(MOZILLA, 410, "push subscription has unsubscribed or expired") is True

        # VAPID / auth failures are not dead tokens, whatever the status.
        jwt = '{"reason":"BadJwtToken"}'
        assert dead(APPLE, 403, jwt) is False
        assert dead(APPLE, 400, jwt) is False
        assert dead(APPLE, 404, jwt) is False
        assert dead(FCM, 403, '{"error":"MismatchSenderId"}') is False
        assert dead(FCM, 401, "Unauthorized: invalid JWT") is False
        assert dead(FCM, 400, "VAPID key mismatch") is False

        # Apple 400: invalid device, or an empty body, goes. A bad message does not.
        assert dead(APPLE, 400, '{"reason":"BadDeviceToken"}') is True
        assert dead(APPLE, 400, "") is True
        assert dead("https://foo.push.apple.com/x", 400, "") is True
        assert dead(APPLE, 400, '{"reason":"BadExpirationDate"}') is False
        assert dead(APPLE, 400, '{"reason":"PayloadTooLarge"}') is False
        assert dead("https://web.push.apple.com.evil.example/x", 400, "") is False

        # Other providers: only a clearly invalid subscription, not a generic 400.
        assert dead(FCM, 400, '{"error":"NotRegistered"}') is True
        assert dead(FCM, 400, '{"error":"InvalidRegistration"}') is True
        assert dead(FCM, 400, "INVALID_ARGUMENT") is False
        assert dead(FCM, 500, "") is False
        assert dead(FCM, None, "") is False

    def test_pruning_deletes_only_dead_endpoints_and_sets_ttl(self, monkeypatch):
        db = _DB()
        subs = [
            {"user_id": "a", "endpoint": FCM + "gone", "keys": {}, "silent": False},
            {"user_id": "b", "endpoint": APPLE + "bad", "keys": {}, "silent": True},
            {"user_id": "c", "endpoint": APPLE + "jwt", "keys": {}, "silent": False},
            {"user_id": "d", "endpoint": FCM + "ok", "keys": {}, "silent": False},
            {"user_id": "e", "endpoint": MOZILLA + "forbid", "keys": {}, "silent": False},
            {"user_id": "f", "endpoint": FCM + "argument", "keys": {}, "silent": False},
        ]
        db.push_subscriptions.docs = [dict(s) for s in subs]
        failures = {
            subs[0]["endpoint"]: _gone(410, ""),
            subs[1]["endpoint"]: _gone(400, '{"reason":"BadDeviceToken"}'),
            subs[2]["endpoint"]: _gone(403, '{"reason":"BadJwtToken"}'),
            subs[4]["endpoint"]: _gone(403, "Forbidden"),
            subs[5]["endpoint"]: _gone(400, "INVALID_ARGUMENT"),
        }
        seen = []

        def send(sub, body, ttl, urgency):
            seen.append((ttl, urgency, json.loads(body)))
            failure = failures.get(sub["endpoint"])
            if failure:
                raise failure

        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server, "_send_webpush", send)
        payload = {
            "title": "Left the branch", "body": "30 m outside HQ",
            "tag": "gfa_1", "url": "/admin#live", "_ttl": 999, "_preference": "leave_updates",
        }
        sent = asyncio.run(server.push_to_subscriptions(subs, payload))
        assert sent == 1
        kept = {d["endpoint"] for d in db.push_subscriptions.docs}
        assert subs[2]["endpoint"] in kept  # BadJwtToken
        assert subs[3]["endpoint"] in kept  # delivered
        assert subs[5]["endpoint"] in kept  # generic 400
        assert subs[0]["endpoint"] not in kept
        assert subs[1]["endpoint"] not in kept
        assert subs[4]["endpoint"] not in kept
        # Explicit _ttl is honoured; the live URL still sets high urgency.
        assert [item[0] for item in seen] == [999] * len(subs)
        assert {item[1] for item in seen} == {"high"}
        bodies = [item[2] for item in seen]
        assert bodies[0] == {
            "title": "Left the branch", "body": "30 m outside HQ",
            "tag": "gfa_1", "url": "/admin#live", "silent": False,
            "icon": push_delivery.PUSH_ICON, "badge": push_delivery.PUSH_BADGE,
        }
        assert bodies[1]["silent"] is True
        assert all("_preference" not in body and "_ttl" not in body for body in bodies)
        assert all(body["icon"] == push_delivery.PUSH_ICON and body["badge"] == push_delivery.PUSH_BADGE for body in bodies)


PUBLIC = Path(__file__).resolve().parents[2] / "frontend" / "public"


def _png(path):
    from PIL import Image
    return Image.open(path)


class TestNotificationAndFaviconArt:
    def test_push_icons_are_static_and_not_cached_or_authed(self):
        for url in (push_delivery.PUSH_ICON, push_delivery.PUSH_BADGE):
            path, _, query = url.partition("?")
            assert path.startswith("/icons/")
            assert not path.startswith("/api")
            assert not path.startswith("/models")
            assert query == "v=2"
            assert (PUBLIC / path.lstrip("/")).is_file()
        sw = (PUBLIC / "sw.js").read_text()
        assert push_delivery.PUSH_ICON in sw and push_delivery.PUSH_BADGE in sw
        assert "data.icon ||" in sw and "data.badge ||" in sw
        # The only cache-first route is the face-model directory.
        assert 'startsWith("/models/")' in sw

    def test_push_icon_and_badge_pixels(self):
        icon = _png(PUBLIC / "icons" / "push-icon-192.png")
        assert icon.mode == "RGBA" and icon.size == (192, 192)
        assert icon.getpixel((0, 0))[3] == 0
        assert any(px[3] > 200 and px[0] < 80 for px in icon.getdata())

        badge = _png(PUBLIC / "icons" / "push-badge-96.png")
        assert badge.mode == "RGBA" and badge.size == (96, 96)
        assert badge.getpixel((0, 0)) == (0, 0, 0, 0)
        opaque = [px for px in badge.getdata() if px[3] > 200]
        assert opaque
        assert all(px[0] > 250 and px[1] > 250 and px[2] > 250 for px in opaque)

    def test_home_icons_are_white_and_favicons_stay_transparent(self):
        for name in ("favicon-32.png", "favicon-48.png"):
            im = _png(PUBLIC / "icons" / name)
            assert im.mode == "RGBA"
            assert im.getpixel((0, 0))[3] == 0

        ico = (PUBLIC / "favicon.ico").read_bytes()
        count = struct.unpack_from("<HHH", ico, 0)[2]
        assert count == 3
        sizes = set()
        for i in range(count):
            w, h, _pal, _res, _planes, bpp, _size, _off = struct.unpack_from("<BBBBHHII", ico, 6 + i * 16)
            sizes.add((w, h))
            assert bpp == 32
        assert sizes == {(16, 16), (32, 32), (48, 48)}

        # Home-screen and maskable icons: dark crest on solid white, not royal blue.
        # Maskable art sits inside an 18% safe zone; the others keep about 10% padding.
        for name, size, pad in (
            ("apple-touch-icon.png", 180, 0.10),
            ("icon-192.png", 192, 0.10),
            ("icon-512.png", 512, 0.10),
            ("maskable-192.png", 192, 0.18),
            ("maskable-512.png", 512, 0.18),
        ):
            im = _png(PUBLIC / "icons" / name).convert("RGB")
            assert im.size == (size, size)
            assert im.getpixel((0, 0)) == (255, 255, 255)
            margin = int(size * pad)
            outside = blue = dark = 0
            for y in range(size):
                for x in range(size):
                    px = im.getpixel((x, y))
                    if px[2] > 180 and px[0] < 40:
                        blue += 1
                    if px[0] < 80 and px[1] < 80 and px[2] < 80:
                        dark += 1
                    if px != (255, 255, 255) and (
                        x < margin or y < margin or x >= size - margin or y >= size - margin
                    ):
                        outside += 1
            assert blue == 0 and dark > 0 and outside == 0

        html = (PUBLIC / "index.html").read_text()
        assert "favicon.ico?v=3" in html
        assert "favicon-32.png?v=3" in html
        assert "apple-touch-icon.png?v=3" in html
        manifest = json.loads((PUBLIC / "manifest.json").read_text())
        srcs = [icon["src"] for icon in manifest["icons"]]
        assert all(src.endswith("?v=3") for src in srcs)
        assert "/icons/maskable-512.png?v=3" in srcs

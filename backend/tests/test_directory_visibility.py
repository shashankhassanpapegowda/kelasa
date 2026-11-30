"""Staff directory visibility, opt-in contact fields, and celebration tightening.

Helper tests call staff_rules directly. API tests use an in-memory Mongo so they
do not need a running server or the shared test database.
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_directory_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:directory-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "directory-test-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-directory-uploads")

from staff_rules import (  # noqa: E402
    branches_visible_from, can_see_person, celebration_kinds_on, celebrations_for_viewer,
    directory_card, directory_matches, morning_celebration_notices, visible_branch_names,
)

TODAY = datetime.now(ZoneInfo("Asia/Kolkata")).date()
SECRET_PHONE = "9000000001"
SECRET_EMAIL = "bala.secret@directory.example"
SECRET_UAN = "SECRET_UAN_999111"
SECRET_ESI = "SECRET_ESI_222"
SECRET_BANK = "SECRET_BANK_333444"
SECRET_HASH = "SECRET_HASH_VALUE"
SECRET_FACE = "gtg-attendance/faces/secret-selfie.jpg"


def _born_on(today):
    year = today.year - 30
    try:
        return today.replace(year=year).isoformat()
    except ValueError:
        return today.replace(year=year, day=28).isoformat()


DOB = _born_on(TODAY)


def _person(user_id, role="employee", site="Alpha", **extra):
    return {"user_id": user_id, "role": role, "site": site, "name": user_id, **extra}


# ---------- helpers ----------

def test_no_groups_means_own_branch_only():
    groups = []
    asha = _person("asha", site="Alpha")
    bala = _person("bala", site="Beta")
    assert visible_branch_names(asha, groups) == {"Alpha"}
    assert can_see_person(asha, bala, groups) is False
    assert can_see_person(asha, _person("mate", site="Alpha"), groups) is True
    assert branches_visible_from("Alpha", None) == {"Alpha"}
    assert branches_visible_from("", groups) == set()
    assert can_see_person(asha, _person("float", site=None), groups) is False
    assert can_see_person(asha, _person("float", site=""), groups) is False


def test_group_is_symmetric_and_leaves_outsiders_hidden():
    groups = [{"name": "Hubli", "branches": ["Alpha", "Beta"]}]
    asha = _person("asha", site="Alpha")
    bala = _person("bala", site="Beta")
    chaya = _person("chaya", site="Gamma")
    assert can_see_person(asha, bala, groups) is True
    assert can_see_person(bala, asha, groups) is True
    assert can_see_person(asha, chaya, groups) is False
    assert can_see_person(chaya, asha, groups) is False
    assert visible_branch_names(asha, groups) == {"Alpha", "Beta"}


def test_overlapping_groups_are_not_transitive():
    groups = [
        {"branches": ["Alpha", "Beta"]},
        {"branches": ["Alpha", "Gamma"]},
    ]
    asha = _person("asha", site="Alpha")
    bala = _person("bala", site="Beta")
    chaya = _person("chaya", site="Gamma")
    assert can_see_person(asha, bala, groups) and can_see_person(asha, chaya, groups)
    assert can_see_person(bala, asha, groups) is True
    assert can_see_person(bala, chaya, groups) is False
    assert can_see_person(chaya, bala, groups) is False


def test_admin_sees_everyone_including_no_home_branch():
    admin = {"role": "admin", "user_id": "boss", "site": None}
    floating = _person("float", site=None)
    assert visible_branch_names(admin, []) is None
    assert can_see_person(admin, floating, []) is True
    assert can_see_person(admin, _person("bala", site="Beta"), []) is True


def test_every_admin_account_is_visible_without_a_site():
    employee = _person("asha", site="Alpha")
    boss = {"role": "admin", "user_id": "boss", "site": None, "name": "Shashank"}
    assert can_see_person(employee, boss, []) is True
    sub = {"role": "sub_admin", "user_id": "sub", "managed_sites": ["Beta"], "site": "Beta"}
    assert can_see_person(sub, boss, []) is True


def test_sub_admin_sees_managed_branches_plus_grouped_ones_only():
    groups = [{"branches": ["Alpha", "Beta"]}]
    sub = {"role": "sub_admin", "user_id": "sub", "managed_sites": ["Alpha"], "site": "Gamma"}
    assert visible_branch_names(sub, groups) == {"Alpha", "Beta"}
    assert can_see_person(sub, _person("asha", site="Alpha"), groups)
    assert can_see_person(sub, _person("bala", site="Beta"), groups)
    assert can_see_person(sub, _person("chaya", site="Gamma"), groups, scoped_ids={"chaya", "sub"}) is False
    assert can_see_person(sub, _person("float", site=None), groups) is False


def test_sub_admin_without_managed_sites_matches_scoped_ids_plus_admins():
    sub = {"role": "sub_admin", "user_id": "loose", "site": "Alpha"}
    people = [
        _person("loose", role="sub_admin", site="Alpha"),
        _person("sci", site="Gamma"),
        _person("other", site="Beta"),
        _person("float", site=None),
        {"role": "admin", "user_id": "boss", "site": None},
    ]
    scoped = {"loose", "sci"}
    seen = {p["user_id"] for p in people if can_see_person(sub, p, [], scoped)}
    assert scoped <= seen
    assert "other" not in seen and "float" not in seen
    assert "boss" in seen
    assert visible_branch_names(sub, []) == set()


def test_missing_opt_in_hides_phone_and_email_and_never_copies_payroll():
    person = {
        "user_id": "bala", "name": "Bala", "site": "Beta", "role": "employee",
        "phone": SECRET_PHONE, "email": SECRET_EMAIL, "uan": SECRET_UAN, "esi": SECRET_ESI,
        "pan": "ABCDE1234F", "salary": 50000, "bank": {"account_number": SECRET_BANK},
        "password_hash": SECRET_HASH, "face_descriptor": [0.1], "face_photo_path": SECRET_FACE,
        "avatar_path": "gtg-attendance/avatars/bala/a.jpg", "designation": "Teacher",
        "department": "Teaching", "employee_code": "E-2",
    }
    hidden = directory_card(person)
    assert "phone" not in hidden and "email" not in hidden
    text = str(hidden)
    for secret in (SECRET_PHONE, SECRET_EMAIL, SECRET_UAN, SECRET_ESI, SECRET_BANK, SECRET_HASH, SECRET_FACE):
        assert secret not in text
    assert hidden["avatar_path"].endswith("a.jpg")
    assert "face_photo_path" not in hidden
    shown = directory_card({**person, "directory_show_phone": True, "directory_show_email": True})
    assert shown["phone"] == SECRET_PHONE and shown["email"] == SECRET_EMAIL
    off = directory_card({**person, "directory_show_phone": False, "directory_show_email": "yes"})
    assert "phone" not in off and "email" not in off


def test_directory_search_matches_every_word():
    person = {"name": "Bala Rao", "designation": "Teacher", "department": "Teaching", "site": "Beta", "employee_code": "E-2"}
    assert directory_matches(person, "bala beta")
    assert directory_matches(person, "e-2")
    assert directory_matches(person, "", site="Beta")
    assert directory_matches(person, "", site="Alpha") is False
    assert directory_matches(person, "", department="Office") is False


def test_celebrations_follow_the_same_visibility_and_keep_your_own():
    items = [
        {"user_id": "asha", "name": "Asha Rao", "kind": "birthday", "site": "Alpha"},
        {"user_id": "bala", "name": "Bala Rao", "kind": "birthday", "site": "Beta"},
        {"user_id": "float", "name": "Floating Rao", "kind": "birthday", "site": None},
    ]
    people = {item["user_id"]: {"user_id": item["user_id"], "role": "employee", "site": item["site"], "name": item["name"]} for item in items}
    asha = {"user_id": "asha", "role": "employee", "site": "Alpha", "name": "Asha Rao"}
    visible = celebrations_for_viewer(asha, items, people, [])
    assert {item["user_id"] for item in visible} == {"asha"}
    linked = celebrations_for_viewer(asha, items, people, [{"branches": ["Alpha", "Beta"]}])
    assert {item["user_id"] for item in linked} == {"asha", "bala"}
    admin = {"user_id": "boss", "role": "admin", "name": "Shashank"}
    assert {item["user_id"] for item in celebrations_for_viewer(admin, items, people, [])} == {"asha", "bala", "float"}


def test_morning_push_does_not_mention_a_hidden_branch():
    items = [
        {"user_id": "asha", "name": "Asha Rao", "kind": "birthday", "site": "Alpha", "years": None},
        {"user_id": "bala", "name": "Bala Rao", "kind": "birthday", "site": "Beta", "years": None},
    ]
    people = {
        "asha": {"user_id": "asha", "name": "Asha Rao", "role": "employee", "site": "Alpha"},
        "bala": {"user_id": "bala", "name": "Bala Rao", "role": "employee", "site": "Beta"},
        "boss": {"user_id": "boss", "name": "Shashank", "role": "admin", "site": None},
    }
    notices = {n["user_id"]: n for n in morning_celebration_notices(people.values(), items, people, [])}
    assert "Bala" not in notices["asha"]["title"] and "Bala" not in notices["asha"]["body"]
    assert "Asha" not in notices["bala"]["title"] and "Asha" not in notices["bala"]["body"]
    assert "Happy birthday, Asha!" == notices["asha"]["title"]
    assert "Bala" in notices["boss"]["body"] and "Asha" in notices["boss"]["body"]

    only_bala = [items[1]]
    hidden = {n["user_id"]: n for n in morning_celebration_notices(
        [people["asha"], people["bala"]], only_bala, people, [],
    )}
    assert "asha" not in hidden
    assert "Bala" in hidden["bala"]["title"]
    linked = {n["user_id"]: n for n in morning_celebration_notices(
        [people["asha"]], only_bala, people, [{"branches": ["Alpha", "Beta"]}],
    )}
    assert "Bala" in linked["asha"]["body"]


def test_celebration_kinds_skip_missing_dates():
    assert celebration_kinds_on({}, TODAY) == []
    assert celebration_kinds_on({"dob": DOB}, TODAY) == ["birthday"]
    assert celebration_kinds_on({"date_of_joining": TODAY.isoformat()}, TODAY) == []


# ---------- API ----------

def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _ids(payload):
    return {person["user_id"] for person in payload["people"]}


async def _seed(db):
    now = datetime.now(timezone.utc)
    users = [
        ("a_emp", "employee", "Alpha", "Asha Rao", {"department": "Teaching", "designation": "Teacher", "employee_code": "E-1"}),
        ("b_emp", "employee", "Beta", "Bala Rao", {
            "department": "Teaching", "designation": "Teacher", "employee_code": "E-2",
            "phone": SECRET_PHONE, "email": SECRET_EMAIL,
            "uan": SECRET_UAN, "esi": SECRET_ESI, "pan": "ABCDE1234F", "salary": 50000,
            "bank": {"account_number": SECRET_BANK}, "password_hash": SECRET_HASH,
            "face_descriptor": [0.2, 0.3], "face_photo_path": SECRET_FACE,
        }),
        ("c_emp", "employee", "Gamma", "Chaya Rao", {"department": "Office"}),
        ("sci_emp", "employee", "Gamma", "Science Rao", {"department": "Science"}),
        ("float_emp", "employee", None, "Floating Rao", {}),
        ("boss", "admin", None, "Shashank Admin", {}),
        ("sub_mgr", "sub_admin", "Alpha", "Sub Manager", {"managed_sites": ["Alpha"]}),
        ("loose_sub", "sub_admin", "Alpha", "Loose Lead", {"managed_departments": ["Science"]}),
        ("mentee", "employee", "Beta", "Mentee Rao", {"department": "Office", "manager_id": "loose_sub"}),
        ("invite_emp", "employee", "Alpha", "Invited Colleague", {"pending_invite": True}),
    ]
    for user_id, role, site, name, extra in users:
        doc = {
            "user_id": user_id,
            "email": extra.pop("email", f"{user_id}@directory.example"),
            "name": name, "role": role, "site": site, "created_at": now.isoformat(),
            **extra,
        }
        await db.users.insert_one(doc)
        await db.user_sessions.insert_one({
            "user_id": user_id, "session_token": f"tok_{user_id}",
            "expires_at": (now + timedelta(days=2)).isoformat(), "created_at": now.isoformat(),
        })
    await db.employee_profiles.insert_many([
        {"user_id": "b_emp", "dob": DOB, "uan": SECRET_UAN, "esi": SECRET_ESI, "bank": {"account_number": SECRET_BANK}},
        {"user_id": "float_emp", "dob": DOB, "uan": SECRET_UAN},
    ])
    for name in ("Alpha", "Beta", "Gamma"):
        await db.sites.insert_one({"unit_id": f"site_{name.lower()}", "name": name, "created_at": now.isoformat()})


@pytest.fixture(scope="module")
def api():
    from mongomock_motor import AsyncMongoMockClient
    import server
    server.db = AsyncMongoMockClient()["kelasa_directory_test"]
    asyncio.run(_seed(server.db))
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        yield client


def _wipe_groups(client):
    listed = client.get("/api/admin/directory/groups", headers=_headers("tok_boss"))
    assert listed.status_code == 200, listed.text
    for group in listed.json()["groups"]:
        deleted = client.delete(f"/api/admin/directory/groups/{group['group_id']}", headers=_headers("tok_boss"))
        assert deleted.status_code == 200, deleted.text


@pytest.fixture(autouse=True)
def _groups_reset(request, api):
    if request.node.get_closest_marker("directory_api") is None:
        yield
        return
    _wipe_groups(api)
    yield
    _wipe_groups(api)


def _link(client, name, branches):
    response = client.post(
        "/api/admin/directory/groups", headers=_headers("tok_boss"),
        json={"name": name, "branches": branches},
    )
    assert response.status_code == 200, response.text
    return response.json()["group"]


@pytest.mark.directory_api
def test_default_directory_hides_other_branches_and_profiles(api):
    listing = api.get("/api/directory", headers=_headers("tok_a_emp"))
    assert listing.status_code == 200, listing.text
    ids = _ids(listing.json())
    assert "a_emp" in ids and "invite_emp" in ids and "boss" in ids
    assert "b_emp" not in ids and "c_emp" not in ids and "float_emp" not in ids
    searched = api.get("/api/directory", headers=_headers("tok_a_emp"), params={"q": "invited alpha"})
    assert _ids(searched.json()) == {"invite_emp"}
    by_branch = api.get("/api/directory", headers=_headers("tok_a_emp"), params={"site": "Alpha", "department": "Teaching"})
    assert _ids(by_branch.json()) == {"a_emp"}
    hidden = api.get("/api/directory/b_emp", headers=_headers("tok_a_emp"))
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Not found"
    missing = api.get("/api/directory/user_does_not_exist", headers=_headers("tok_a_emp"))
    assert missing.status_code == 404 and missing.json() == hidden.json()


@pytest.mark.directory_api
def test_group_is_symmetric_over_http_and_overlap_does_not_reach_the_third_branch_until_linked(api):
    _link(api, "Hubli", ["Alpha", "Beta"])
    asha = _ids(api.get("/api/directory", headers=_headers("tok_a_emp")).json())
    bala = _ids(api.get("/api/directory", headers=_headers("tok_b_emp")).json())
    assert "b_emp" in asha and "a_emp" in bala
    assert "c_emp" not in asha and "c_emp" not in bala
    assert api.get("/api/directory/b_emp", headers=_headers("tok_a_emp")).status_code == 200
    assert api.get("/api/directory/c_emp", headers=_headers("tok_a_emp")).status_code == 404

    _link(api, "North", ["Alpha", "Gamma"])
    asha = _ids(api.get("/api/directory", headers=_headers("tok_a_emp")).json())
    bala = _ids(api.get("/api/directory", headers=_headers("tok_b_emp")).json())
    assert "c_emp" in asha and "sci_emp" in asha
    assert "c_emp" not in bala and "sci_emp" not in bala
    assert api.get("/api/directory/c_emp", headers=_headers("tok_b_emp")).status_code == 404


@pytest.mark.directory_api
def test_admin_sees_people_with_no_site_and_admins_show_up_for_staff(api):
    admin_ids = _ids(api.get("/api/directory", headers=_headers("tok_boss")).json())
    assert {"a_emp", "b_emp", "c_emp", "float_emp", "boss", "invite_emp"} <= admin_ids
    floating = api.get("/api/directory/float_emp", headers=_headers("tok_boss"))
    assert floating.status_code == 200 and floating.json()["site"] is None
    staff = api.get("/api/directory", headers=_headers("tok_a_emp")).json()
    boss = next(person for person in staff["people"] if person["user_id"] == "boss")
    assert boss["role"] == "admin"
    assert "phone" not in boss and "email" not in boss


@pytest.mark.directory_api
def test_sub_admin_scope_and_unmanaged_fallback(api):
    _link(api, "Hubli", ["Alpha", "Beta"])
    managed = _ids(api.get("/api/directory", headers=_headers("tok_sub_mgr")).json())
    assert "a_emp" in managed and "b_emp" in managed and "mentee" in managed and "boss" in managed
    assert "c_emp" not in managed and "sci_emp" not in managed and "float_emp" not in managed
    assert api.get("/api/directory/c_emp", headers=_headers("tok_sub_mgr")).status_code == 404

    loose = _ids(api.get("/api/directory", headers=_headers("tok_loose_sub")).json())
    assert {"loose_sub", "sci_emp", "mentee", "boss"} <= loose
    assert "b_emp" not in loose and "a_emp" not in loose and "float_emp" not in loose and "c_emp" not in loose


@pytest.mark.directory_api
def test_directory_hides_contact_and_payroll_until_opt_in(api):
    listing = api.get("/api/directory", headers=_headers("tok_boss")).json()
    bala = next(person for person in listing["people"] if person["user_id"] == "b_emp")
    blob = str(listing)
    assert "phone" not in bala and "email" not in bala
    for secret in (SECRET_PHONE, SECRET_EMAIL, SECRET_UAN, SECRET_ESI, SECRET_BANK, SECRET_HASH, SECRET_FACE):
        assert secret not in blob
    profile = api.get("/api/profile/me", headers=_headers("tok_b_emp"))
    assert profile.status_code == 200
    assert profile.json()["directory_show_phone"] is False
    assert profile.json()["directory_show_email"] is False

    turned_on = api.patch("/api/profile/me/directory", headers=_headers("tok_b_emp"), json={
        "directory_show_phone": True, "directory_show_email": True,
    })
    assert turned_on.status_code == 200
    assert turned_on.json()["directory_show_phone"] is True
    card = api.get("/api/directory/b_emp", headers=_headers("tok_boss")).json()
    assert card["phone"] == SECRET_PHONE and card["email"] == SECRET_EMAIL
    assert SECRET_UAN not in str(card) and SECRET_BANK not in str(card) and "uan" not in card and "bank" not in card

    turned_off = api.patch("/api/profile/me/directory", headers=_headers("tok_b_emp"), json={
        "directory_show_phone": False, "directory_show_email": False,
    })
    assert turned_off.json()["directory_show_phone"] is False
    hidden = api.get("/api/directory/b_emp", headers=_headers("tok_boss")).json()
    assert "phone" not in hidden and "email" not in hidden


@pytest.mark.directory_api
def test_employee_cannot_manage_visibility_groups(api):
    for token in ("tok_a_emp", "tok_sub_mgr"):
        assert api.get("/api/admin/directory/groups", headers=_headers(token)).status_code == 403
        created = api.post("/api/admin/directory/groups", headers=_headers(token), json={"name": "Nope", "branches": ["Alpha", "Beta"]})
        assert created.status_code == 403
    made = _link(api, "Hubli", ["Alpha", "Beta"])
    assert api.patch(
        f"/api/admin/directory/groups/{made['group_id']}", headers=_headers("tok_a_emp"), json={"name": "Hijack"},
    ).status_code == 403
    assert api.delete(
        f"/api/admin/directory/groups/{made['group_id']}", headers=_headers("tok_a_emp"),
    ).status_code == 403
    unknown = api.post("/api/admin/directory/groups", headers=_headers("tok_boss"), json={"name": "Bad", "branches": ["Alpha", "Not A Branch"]})
    assert unknown.status_code == 400 and "Unknown branch" in unknown.json()["detail"]


@pytest.mark.directory_api
def test_celebrations_and_wishes_use_visibility_but_old_threads_remain(api):
    asha = api.get("/api/celebrations", headers=_headers("tok_a_emp")).json()["celebrations"]
    assert all(item["user_id"] != "b_emp" for item in asha)
    assert all(item["user_id"] != "float_emp" for item in asha)
    admin_items = api.get("/api/celebrations", headers=_headers("tok_boss")).json()["celebrations"]
    assert any(item["user_id"] == "b_emp" and item["kind"] == "birthday" for item in admin_items)
    assert any(item["user_id"] == "float_emp" for item in admin_items)

    blocked = api.post("/api/wishes", headers=_headers("tok_a_emp"), json={
        "to_user_id": "b_emp", "kind": "birthday", "message": "Hidden wish",
    })
    assert blocked.status_code == 403
    assert "directory" in blocked.json()["detail"]

    _link(api, "Hubli", ["Alpha", "Beta"])
    opened = api.get("/api/celebrations", headers=_headers("tok_a_emp")).json()["celebrations"]
    assert any(item["user_id"] == "b_emp" for item in opened)
    assert all(item["user_id"] != "c_emp" for item in opened)

    self_wish = api.post("/api/wishes", headers=_headers("tok_b_emp"), json={
        "to_user_id": "b_emp", "kind": "birthday", "message": "me",
    })
    assert self_wish.status_code == 400 and "yourself" in self_wish.json()["detail"]
    too_long = api.post("/api/wishes", headers=_headers("tok_a_emp"), json={
        "to_user_id": "b_emp", "kind": "birthday", "message": "a" * 501,
    })
    assert too_long.status_code == 400
    sent = api.post("/api/wishes", headers=_headers("tok_a_emp"), json={
        "to_user_id": "b_emp", "kind": "birthday", "message": "Happy birthday Bala",
    })
    assert sent.status_code == 200, sent.text
    wish_id = sent.json()["wish"]["wish_id"]
    again = api.post("/api/wishes", headers=_headers("tok_a_emp"), json={
        "to_user_id": "b_emp", "kind": "birthday", "message": "once more",
    })
    assert again.status_code == 400 and "already" in again.json()["detail"]

    _wipe_groups(api)
    assert api.post("/api/wishes", headers=_headers("tok_a_emp"), json={
        "to_user_id": "b_emp", "kind": "birthday", "message": "after unlink",
    }).status_code == 403
    asha_threads = api.get("/api/wishes", headers=_headers("tok_a_emp")).json()["wishes"]
    bala_threads = api.get("/api/wishes", headers=_headers("tok_b_emp")).json()["wishes"]
    assert any(item["wish_id"] == wish_id for item in asha_threads)
    assert any(item["wish_id"] == wish_id for item in bala_threads)


@pytest.mark.directory_api
def test_deleting_a_branch_pulls_it_out_of_groups_and_rename_follows(api):
    created = api.post("/api/admin/org/sites", headers=_headers("tok_boss"), json={"name": "Temp North"})
    assert created.status_code == 200, created.text
    other = api.post("/api/admin/org/sites", headers=_headers("tok_boss"), json={"name": "Temp South"})
    assert other.status_code == 200, other.text
    north_id = created.json()["site"]["unit_id"]
    south_id = other.json()["site"]["unit_id"]
    group = _link(api, "Temps", ["Temp North", "Temp South"])
    removed = api.delete(f"/api/admin/org/sites/{north_id}", headers=_headers("tok_boss"))
    assert removed.status_code == 200, removed.text
    saved = api.get("/api/admin/directory/groups", headers=_headers("tok_boss")).json()["groups"]
    temps = next(item for item in saved if item["group_id"] == group["group_id"])
    assert temps["branches"] == ["Temp South"]

    renamed = api.patch(f"/api/admin/org/sites/{south_id}", headers=_headers("tok_boss"), json={"name": "Temp South Renamed"})
    assert renamed.status_code == 200, renamed.text
    saved = api.get("/api/admin/directory/groups", headers=_headers("tok_boss")).json()["groups"]
    temps = next(item for item in saved if item["group_id"] == group["group_id"])
    assert temps["branches"] == ["Temp South Renamed"]

    emptied = api.delete(f"/api/admin/org/sites/{south_id}", headers=_headers("tok_boss"))
    assert emptied.status_code == 200
    saved = api.get("/api/admin/directory/groups", headers=_headers("tok_boss")).json()["groups"]
    temps = next(item for item in saved if item["group_id"] == group["group_id"])
    assert temps["branches"] == []

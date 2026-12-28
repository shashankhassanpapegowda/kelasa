"""Who may see stored profile pictures and punch photos.

Super admin (``role == "admin"``) can. A sub-admin or an employee cannot,
including their own avatar, enrolment photo, punch selfie, visit photo,
out-of-office snapshot, and face-flagged photo.

Chat message photos and employee documents are not profile or punch photos.
Their existing access rules stay.
"""

from __future__ import annotations

APP_NAME = "gtg-attendance"

RESTRICTED_KINDS = frozenset({
    "avatars",
    "enrollment",
    "checkin",
    "checkout",
    "break_start",
    "break_end",
    "visit",
    "ooo",
    "flagged",
    "faces",
})

# Dropped from JSON responses unless the viewer is a super admin.
STRIP_KEYS = frozenset({
    "avatar_path",
    "picture",
    "face_photo_path",
    "profile_pic",
    "photo_url",
    "enrollment_photo_path",
    "check_in_photo_path",
    "check_out_photo_path",
    "start_photo_path",
    "end_photo_path",
    "flagged_photo_path",
    "image_b64",
})

PATH_KEYS = frozenset({"photo_path"})


def can_view_stored_photos(user) -> bool:
    return bool(user) and user.get("role") == "admin"


def kind_of(path) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    parts = [part for part in path.split("/") if part]
    if any(part == ".." for part in parts) or len(parts) < 2:
        return None
    if parts[0] == APP_NAME:
        return parts[1]
    return parts[0]


def is_restricted_photo_path(path) -> bool:
    return kind_of(path) in RESTRICTED_KINDS


def redact_stored_photos(value, user):
    """Remove profile and punch photo fields when the viewer is not a super admin."""
    if can_view_stored_photos(user):
        return value
    return _redact(value)


def _redact(value):
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if key in STRIP_KEYS:
                continue
            if key in PATH_KEYS and isinstance(item, str) and is_restricted_photo_path(item):
                continue
            cleaned[key] = _redact(item)
        return cleaned
    return value

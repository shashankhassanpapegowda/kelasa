"""Server-side face check using InsightFace buffalo_sc on CPU.

The model is loaded once, on the first real check, and never on import. Set
FACE_RECOGNITION_ENABLED=false to skip it and keep the selfie. Tests inject a
stand-in with set_verifier so they do not download or run the model.

INSIGHTFACE_HOME is where the buffalo_sc pack lives. The image build downloads
it there so a running container does not fetch anything.
"""

from __future__ import annotations

import logging
import os
import threading

logger = logging.getLogger(__name__)

_override = None
_singleton = None
_load_failed = False
_lock = threading.Lock()


def enabled() -> bool:
    raw = os.environ.get("FACE_RECOGNITION_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def min_brightness() -> float:
    try:
        return float(os.environ.get("FACE_MIN_BRIGHTNESS", "40"))
    except (TypeError, ValueError):
        return 40.0


def det_size() -> int:
    try:
        size = int(os.environ.get("FACE_DET_SIZE", "320"))
    except (TypeError, ValueError):
        return 320
    return size if size >= 128 else 320


def model_root() -> str:
    return os.environ.get("INSIGHTFACE_HOME", os.path.expanduser("~/.insightface"))


def set_verifier(verifier) -> None:
    """Install a test double. Pass None and then clear_verifier to go back."""
    global _override
    _override = verifier


def clear_verifier() -> None:
    global _override
    _override = None


def _gamma_lut(gamma: float):
    import numpy as np
    scale = max(0.4, min(gamma, 1.0))
    table = ((np.arange(256) / 255.0) ** scale * 255.0).astype("uint8")
    return table


def enhance_bgr(frame, brightness: float):
    """Lift a dark mobile selfie without changing a frame that is already bright.

    CLAHE on the lightness channel, then a small gamma lift when the original
    is dim. The enrolment template is unchanged; only the probe is easier to
    detect and embed.
    """
    import cv2
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    lightness, green, blue = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    lifted = clahe.apply(lightness)
    if brightness < 90:
        gamma = 0.55 if brightness < min_brightness() else 0.75
        lifted = cv2.LUT(lifted, _gamma_lut(gamma))
    return cv2.cvtColor(cv2.merge((lifted, green, blue)), cv2.COLOR_LAB2BGR)


def upscale_frame(frame):
    """Double a small frame once so a distant face is large enough to detect."""
    import cv2
    height, width = frame.shape[:2]
    if max(height, width) >= 1400:
        return None
    return cv2.resize(frame, (width * 2, height * 2), interpolation=cv2.INTER_CUBIC)


def _yaw_of(face):
    pose = getattr(face, "pose", None)
    if pose is None:
        return None
    try:
        values = [float(item) for item in pose]
    except (TypeError, ValueError):
        return None
    if len(values) < 2:
        return None
    return values[1]


def _embedding_of(face):
    embedding = getattr(face, "normed_embedding", None)
    if embedding is None:
        embedding = getattr(face, "embedding", None)
    if embedding is None:
        return None
    return [float(item) for item in embedding]


def image_bytes(image_b64: str) -> bytes:
    import base64
    import binascii
    raw = image_b64.split(",", 1)[1] if str(image_b64).startswith("data:") else image_b64
    try:
        return base64.b64decode(raw, validate=False)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid image") from exc


class InsightFaceVerifier:
    """One buffalo_sc session, shared by every request."""

    def __init__(self):
        self._app = None

    def _model(self):
        if self._app is not None:
            return self._app
        with _lock:
            if self._app is None:
                os.environ.setdefault("OMP_NUM_THREADS", "1")
                from insightface.app import FaceAnalysis
                app = FaceAnalysis(
                    name="buffalo_sc",
                    root=model_root(),
                    providers=["CPUExecutionProvider"],
                )
                side = det_size()
                # ctx_id < 0 selects CPU. buffalo_sc at 320px stays inside a 1536 MB container.
                app.prepare(ctx_id=-1, det_size=(side, side))
                self._app = app
        return self._app

    def _look(self, frame) -> dict:
        faces = self._model().get(frame)
        if not faces:
            return {"face_count": 0, "embedding": None, "det_score": None, "yaw": None}
        best = max(faces, key=lambda face: float(getattr(face, "det_score", 0) or 0))
        single = len(faces) == 1
        return {
            "face_count": len(faces),
            "embedding": _embedding_of(best) if single else None,
            "det_score": float(getattr(best, "det_score", 0) or 0) if single else None,
            "yaw": _yaw_of(best) if single else None,
        }

    def inspect(self, data: bytes) -> dict:
        import cv2
        import numpy as np
        frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            return {
                "face_count": 0, "low_light": False, "embedding": None,
                "det_score": None, "unreadable": True, "alternates": [], "yaw": None,
            }
        brightness = float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean())
        enhanced = enhance_bgr(frame, brightness)
        primary = self._look(enhanced)
        alternates = []
        weak = primary["face_count"] == 0 or (
            primary["face_count"] == 1 and (primary.get("det_score") or 0) < 0.65
        )
        if brightness < 80 or weak:
            second = self._look(frame)
            if primary["face_count"] == 0 and second["face_count"]:
                primary = second
            elif second.get("embedding") and primary.get("embedding"):
                alternates.append(second["embedding"])
        if primary["face_count"] == 0:
            larger = upscale_frame(enhanced)
            if larger is not None:
                third = self._look(larger)
                if third["face_count"]:
                    primary = third
        clear = primary["face_count"] == 1 and (primary.get("det_score") or 0) >= 0.75
        # A corrected, clearly detected face is not failed just because the
        # original pixels were dim. A dark frame with no clear face still is.
        low_light = brightness < min_brightness() and not clear
        return {
            "face_count": primary["face_count"],
            "low_light": low_light,
            "embedding": primary.get("embedding") if primary["face_count"] == 1 else None,
            "det_score": primary.get("det_score") if primary["face_count"] == 1 else None,
            "brightness": brightness,
            "yaw": primary.get("yaw") if primary["face_count"] == 1 else None,
            "alternates": alternates if primary["face_count"] == 1 else [],
        }


def insightface_verifier() -> InsightFaceVerifier | None:
    """The shared engine, or None when it cannot be loaded. Never raises."""
    global _singleton, _load_failed
    if _singleton is not None:
        return _singleton
    if _load_failed:
        return None
    try:
        verifier = InsightFaceVerifier()
        verifier._model()
        _singleton = verifier
        return _singleton
    except Exception:
        _load_failed = True
        logger.warning("InsightFace buffalo_sc is unavailable; punches will keep the selfie", exc_info=True)
        return None


def current_verifier():
    """Test double, the real engine, or None when recognition is off."""
    if _override is not None:
        return _override
    if not enabled():
        return None
    return insightface_verifier()


def warmup() -> None:
    """Download and load buffalo_sc. The image build calls this; a failure fails the build."""
    if _override is not None:
        return
    InsightFaceVerifier()._model()

"""تخزين صور الفحص في مجلد دائم يحدد من متغير البيئة.

على Docker يُربط `/app/uploads` بوحدة تخزين دائمة. ويمكن توجيهه إلى
قرص مشترك عبر WETHAQ_UPLOAD_DIR. بيانات الصور الوصفية والبصمات تحفظ في
قاعدة البيانات؛ نقل الملفات إلى Supabase Storage خطوة نشر مستقلة.
"""

import hashlib
import os

UPLOAD_DIR = os.getenv(
    "WETHAQ_UPLOAD_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads"),
)


def save_photo_bytes(session_id: str, angle_key: str, raw_bytes: bytes, ext: str = "jpg") -> tuple[str, str]:
    """يحفظ الصورة على القرص ويرجّع (المسار الكامل, بصمة SHA-256)."""
    session_dir = os.path.join(UPLOAD_DIR, session_id)
    os.makedirs(session_dir, exist_ok=True)

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    file_path = os.path.join(session_dir, f"{angle_key}.{ext}")

    with open(file_path, "wb") as f:
        f.write(raw_bytes)

    return file_path, sha256


def combined_session_fingerprint(session_id: str) -> str | None:
    """بصمة SHA-256 مجمّعة لكل صور الجلسة (تُستخدم في تقرير الفحص)."""
    session_dir = os.path.join(UPLOAD_DIR, session_id)
    if not os.path.isdir(session_dir):
        return None

    hasher = hashlib.sha256()
    for fname in sorted(os.listdir(session_dir)):
        with open(os.path.join(session_dir, fname), "rb") as f:
            hasher.update(f.read())
    return hasher.hexdigest()

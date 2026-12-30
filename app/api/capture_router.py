import base64

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import check_asset_access, get_current_user, require_role
from app.config import ANGLE_DISPLAY_CONFIG, InspectionAngle, REQUIRED_ANGLES
from app.core.storage import save_photo_bytes
from app.db import get_db
from app.models_db import Asset, InspectionSession, Photo
from app.quality.image_quality import get_quality_criteria_ar, run_quality_gate

router = APIRouter(tags=["capture"])


@router.get("/capture/quality-criteria")
def get_quality_criteria():
    """المعايير الفعلية المستخدمة لقبول/رفض صور الفحص."""
    return {"criteria": get_quality_criteria_ar()}


@router.get("/capture/angles")
def get_angle_config():
    """
    مطابق تمامًا لمصفوفة `angles` في wethaq-site/js/app.js — يمكن للواجهة
    جلبها من هنا بدل تكرارها محليًا، فتبقى مصدر الحقيقة الوحيد بالباك إند.
    """
    return ANGLE_DISPLAY_CONFIG


class CreateSessionRequest(BaseModel):
    stage: str  # "initial" | "delivery"


@router.post("/assets/{asset_id}/sessions")
def create_session(
    asset_id: str,
    payload: CreateSessionRequest,
    db: Session = Depends(get_db),
    current: dict = Depends(require_role("inspector", "supervisor")),
):
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="الأصل غير موجود")
    check_asset_access(asset, current)

    if payload.stage not in ("initial", "delivery"):
        raise HTTPException(status_code=400, detail="stage يجب أن تكون initial أو delivery")

    session = InspectionSession(asset_id=asset_id, stage=payload.stage, created_by=current["sub"])
    db.add(session)
    asset.status = "قيد التصوير"
    asset.status_type = "warn"
    db.commit()
    db.refresh(session)
    return {"session_id": session.id, "asset_id": asset_id, "stage": session.stage}


class PhotoUploadRequest(BaseModel):
    angle_key: str
    image_base64: str
    source: str = "unknown"  # camera | upload


@router.post("/sessions/{session_id}/photos")
def upload_photo(
    session_id: str,
    payload: PhotoUploadRequest,
    db: Session = Depends(get_db),
    current: dict = Depends(require_role("inspector", "supervisor")),
):
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)

    # نقبل مفاتيح النسخ القديمة لاستمرارية السجلات، لكن الواجهة الجديدة
    # لا تطلب من الفاحص تحديد «موضع الضرر» يدويًا.
    valid_keys = {a["key"] for a in ANGLE_DISPLAY_CONFIG} | {a.value for a in InspectionAngle}
    if payload.angle_key not in valid_keys:
        raise HTTPException(status_code=400, detail=f"زاوية غير معروفة: {payload.angle_key}")

    try:
        raw = base64.b64decode(payload.image_base64.split(",")[-1])
        arr = np.frombuffer(raw, dtype=np.uint8)
        image_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if image_bgr is None:
            raise ValueError("تعذر فك ترميز الصورة")
        image_rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    except Exception:
        raise HTTPException(status_code=400, detail="ملف الصورة غير صالح")

    quality = run_quality_gate(image_rgb)
    file_path, sha256 = save_photo_bytes(session_id, payload.angle_key, raw)

    # لو فيه صورة سابقة لنفس الزاوية بنفس الجلسة، نستبدلها (إعادة تصوير)
    existing = (
        db.query(Photo)
        .filter(Photo.session_id == session_id, Photo.angle_key == payload.angle_key)
        .first()
    )
    if existing:
        existing.file_path = file_path
        existing.source = payload.source
        existing.sha256 = sha256
        existing.quality_accepted = quality.accepted
        existing.quality_report = [
            {"name": c.name, "passed": c.passed, "value": c.value, "score": c.score, "message_ar": c.message_ar}
            for c in quality.checks
        ]
        existing.uploaded_by = current["sub"]
    else:
        photo = Photo(
            session_id=session_id, angle_key=payload.angle_key, file_path=file_path,
            source=payload.source, sha256=sha256, quality_accepted=quality.accepted,
            quality_report=[
                {"name": c.name, "passed": c.passed, "value": c.value, "score": c.score, "message_ar": c.message_ar}
                for c in quality.checks
            ],
            uploaded_by=current["sub"],
        )
        db.add(photo)

    db.commit()

    return {
        "angle_key": payload.angle_key,
        "accepted": quality.accepted,
        "quality_score": quality.score,
        "checks": [
            {"name": c.name, "passed": c.passed, "value": c.value, "score": c.score, "message_ar": c.message_ar}
            for c in quality.checks
        ],
        "image_url": f"/files/{session_id}/{payload.angle_key}.jpg",
    }


@router.delete("/sessions/{session_id}/photos/{angle_key}")
def delete_photo(
    session_id: str,
    angle_key: str,
    db: Session = Depends(get_db),
    current: dict = Depends(require_role("inspector", "supervisor")),
):
    """يحذف صورة زاوية قبل التحليل حتى يمكن رفع/تصوير بديل لها."""
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)
    if session.analyzed_at is not None:
        raise HTTPException(status_code=409, detail="تم تحليل الجلسة بالفعل؛ لا يمكن حذف صورة من تقرير محلل. أنشئي جلسة فحص جديدة أو أعيدي الفحص.")

    photo = (
        db.query(Photo)
        .filter(Photo.session_id == session_id, Photo.angle_key == angle_key)
        .first()
    )
    if not photo:
        raise HTTPException(status_code=404, detail="الصورة غير موجودة")

    # نحذف الملف من التخزين المحلي ثم السجل من قاعدة البيانات.
    import os
    try:
        if photo.file_path and os.path.isfile(photo.file_path):
            os.remove(photo.file_path)
    except OSError:
        # لا نمنع تنظيف سجل قاعدة البيانات إذا تعذر حذف الملف فعليًا.
        pass

    db.delete(photo)
    db.commit()
    return {"deleted": True, "angle_key": angle_key}


@router.get("/sessions/{session_id}/progress")
def get_progress(session_id: str, db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)

    photos = {p.angle_key: p for p in session.photos}

    grid = []
    for angle in ANGLE_DISPLAY_CONFIG:
        photo = photos.get(angle["key"])
        grid.append({
            **angle,
            "done": bool(photo and photo.quality_accepted),
            "uploaded": bool(photo),
            "quality_accepted": photo.quality_accepted if photo else None,
            "quality_report": photo.quality_report if photo else [],
            "quality_score": (
                round(sum(
                    float(c["score"]) * {"blur": 0.35, "brightness": 0.25, "resolution": 0.20, "framing": 0.20}.get(c.get("name"), 0.0)
                    for c in (photo.quality_report or [])
                )) if photo and photo.quality_report and all("score" in c for c in photo.quality_report) else None
            ),
            "image_url": f"/files/{session_id}/{angle['key']}.jpg" if photo else None,
        })

    done_count = sum(1 for g in grid if g["done"])
    return {
        "session_id": session_id, "grid": grid,
        "done_count": done_count, "total": len(grid),
        "ready_for_analysis": done_count == len(grid),
        "analyzed": session.analyzed_at is not None,
    }

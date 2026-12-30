import cv2
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import check_asset_access, require_role
from app.config import ANALYZABLE_ANGLES
from app.core.storage import combined_session_fingerprint
from app.db import get_db
from app.detectors.damage_detector import aggregate_findings, get_active_damage_model
from app.labels_ar import ANGLE_LABELS_AR, DAMAGE_TYPE_SUMMARY_AR, SEVERITY_LABELS_AR
from app.models_db import Asset, Finding as FindingDB, InspectionSession
from app.schemas import Finding as FindingSchema
from app.scoring.damage_score import compute_damage_score
from app.scoring.reliability_score import compute_reliability_score
from app.scoring.market_pricing import estimate_for_asset

router = APIRouter(tags=["analysis"])


def _run_detectors_for_photo(image_bgr, angle_key: str) -> list[FindingSchema]:
    """
    يوزّع كل صورة على الكاشف المناسب لزاويتها:
    - الزوايا الخارجية: النموذج المدرَّب فعليًا (TrainedYoloDamageModel إن وُجد
      ملف الوزن، وإلا StubDamageModel تلقائيًا - راجعي damage_detector.py)
    - المقصورة والعداد: لا تمران على نموذج ضرر الهيكل لتقليل الإنذارات الكاذبة
    - الزوايا التقنية الاختيارية (front_left_45 وأخواتها، إن وُجدت لاحقًا):
      كاشفي اختلاف اللون وعدم تطابق الفجوات (غير مفعّلين هنا لأن الرحلة
      الحالية بالواجهة لا تصوّرهما - جاهزين للتفعيل عند إضافتهما)
    """
    if angle_key not in ANALYZABLE_ANGLES:
        return []
    image_rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)

    findings = get_active_damage_model().predict(image_rgb, panel=angle_key)

    return findings


@router.post("/sessions/{session_id}/analyze")
def analyze_session(
    session_id: str,
    db: Session = Depends(get_db),
    current: dict = Depends(require_role("inspector", "supervisor")),
):
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)
    if not session.photos:
        raise HTTPException(status_code=400, detail="لا توجد صور مرفوعة لهذه الجلسة بعد")

    all_findings: list[FindingSchema] = []
    quality_flags: list[bool] = []
    angles_captured: list[str] = []

    for photo in session.photos:
        angles_captured.append(photo.angle_key)
        quality_flags.append(bool(photo.quality_accepted))

        image_bgr = cv2.imread(photo.file_path)
        if image_bgr is None:
            continue
        all_findings.extend(_run_detectors_for_photo(image_bgr, photo.angle_key))

    reportable, overall_confidence = aggregate_findings(all_findings)

    damage_result = compute_damage_score(reportable)
    reliability = compute_reliability_score(angles_captured, quality_flags, overall_confidence)
    fingerprint = combined_session_fingerprint(session_id)

    # امسحي كشوفات أي تحليل سابق لهذي الجلسة قبل تخزين النتيجة الجديدة
    db.query(FindingDB).filter(FindingDB.session_id == session_id).delete()

    pricing_by_key = {}
    for f in reportable:
        estimate = estimate_for_asset(
            db, asset, f.damage_type, f.severity, f.panel,
            current.get("organization_id"),
        ) if asset else None
        if estimate is None:
            continue
        pricing_by_key[(f.panel, f.damage_type.value, f.severity, round(float(f.confidence), 6))] = estimate
        db.add(FindingDB(
            session_id=session_id, panel=f.panel, damage_type=f.damage_type.value,
            confidence=f.confidence, severity=f.severity, detail_ar=f.detail,
            bbox=f.bbox.model_dump() if f.bbox else None,
            recommended_action_ar=estimate.action_ar,
            estimated_cost_min=estimate.cost_min, estimated_cost_max=estimate.cost_max,
            estimate_currency=estimate.currency, estimate_basis=estimate.basis,
            estimate_rule_id=estimate.rule_id, estimate_part_key=estimate.part_key,
            estimate_match_level=estimate.match_level,
            estimate_part_cost_min=estimate.part_cost_min, estimate_part_cost_max=estimate.part_cost_max,
            estimate_labor_cost_min=estimate.labor_cost_min, estimate_labor_cost_max=estimate.labor_cost_max,
            estimate_materials_cost_min=estimate.materials_cost_min, estimate_materials_cost_max=estimate.materials_cost_max,
            estimate_source_name=estimate.source_name, estimate_source_url=estimate.source_url,
            estimate_source_checked_at=estimate.source_checked_at,
            estimate_confidence_level=estimate.confidence_level,
        ))

    session.damage_score = damage_result.score
    session.damage_grade = damage_result.grade
    session.formula_breakdown = damage_result.formula_lines
    session.reliability_score = reliability
    session.fingerprint_sha256 = fingerprint
    session.analyzed_at = datetime.now(timezone.utc)

    if asset:
        asset.status = "بانتظار اعتماد المشرف"
        asset.status_type = "warn"

    db.commit()

    return {
        "session_id": session_id,
        "damage_score": damage_result.score,
        "damage_grade": damage_result.grade,
        "grade_message_ar": damage_result.grade_message_ar,
        "reliability_score": reliability,
        "fingerprint_sha256": fingerprint,
        "findings": [
            {
                "panel": f.panel,
                "panel_ar": ANGLE_LABELS_AR.get(f.panel, f.panel),
                "damage_type": f.damage_type.value,
                "damage_type_ar": DAMAGE_TYPE_SUMMARY_AR.get(f.damage_type.value, f.damage_type.value),
                "confidence": f.confidence,
                "severity": f.severity,
                "severity_ar": SEVERITY_LABELS_AR.get(f.severity),
                "detail": f.detail,
                "repair_estimate": (lambda e: {
                    "action_ar": e.action_ar, "cost_min": e.cost_min, "cost_max": e.cost_max,
                    "currency": e.currency, "is_final_quote": False,
                    "part_key": e.part_key, "basis": e.basis, "match_level": e.match_level,
                    "breakdown": {
                        "part_min": e.part_cost_min, "part_max": e.part_cost_max,
                        "service_min": e.labor_cost_min, "service_max": e.labor_cost_max,
                        "materials_min": e.materials_cost_min, "materials_max": e.materials_cost_max,
                    },
                    "source": {
                        "name": e.source_name, "url": e.source_url,
                        "checked_at": e.source_checked_at.isoformat() if e.source_checked_at else None,
                        "confidence": e.confidence_level,
                    },
                })(pricing_by_key[(f.panel, f.damage_type.value, f.severity, round(float(f.confidence), 6))]),
            }
            for f in reportable
        ],
        "formula_lines": damage_result.formula_lines,
    }

"""
دوال مشتركة لبناء InspectionReport و DamageScoreResult من سجلات قاعدة
البيانات — تُستخدم في أكثر من مكان (تقرير الفحص JSON وPDF والمقارنة)
فوُضعت هنا لتفادي التكرار والاستيراد الدائري بين الراوترات.
"""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import ANGLE_DISPLAY_CONFIG
from app.models_db import Asset, Finding as FindingDB, InspectionSession, Photo
from app.schemas import BoundingBox, DamageType, Finding as FindingSchema, InspectionReport, InspectionStage
from app.scoring.damage_score import DamageScoreResult

GRADE_MESSAGES_AR = {
    "A": "السيارة بحالة ممتازة — لا توجد أضرار جوهرية موثقة.",
    "B": "حالة جيدة — أضرار طفيفة لا تؤثر على القيمة بشكل كبير.",
    "C": "أضرار متوسطة — يُنصح بمراجعة تفصيلية قبل الشراء/التسليم.",
    "D": "أضرار كبيرة — يتطلب تقييم فني إضافي قبل أي قرار.",
}


def build_inspection_report_public(session: InspectionSession, db: Session) -> InspectionReport:
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    findings_db = db.query(FindingDB).filter(FindingDB.session_id == session.id).all()
    photos = db.query(Photo).filter(Photo.session_id == session.id).all()

    findings = [
        FindingSchema(
            panel=f.panel,
            damage_type=DamageType(f.damage_type),
            confidence=f.confidence,
            severity=f.severity,
            detail=f.edited_detail_ar or f.detail_ar,
            bbox=BoundingBox(**f.bbox) if f.bbox else None,
            recommended_action_ar=f.recommended_action_ar,
            estimated_cost_min=f.estimated_cost_min,
            estimated_cost_max=f.estimated_cost_max,
            estimate_currency=f.estimate_currency or "SAR",
            estimate_basis=f.estimate_basis,
            estimate_part_key=f.estimate_part_key, estimate_match_level=f.estimate_match_level,
            estimate_part_cost_min=f.estimate_part_cost_min, estimate_part_cost_max=f.estimate_part_cost_max,
            estimate_labor_cost_min=f.estimate_labor_cost_min, estimate_labor_cost_max=f.estimate_labor_cost_max,
            estimate_materials_cost_min=f.estimate_materials_cost_min, estimate_materials_cost_max=f.estimate_materials_cost_max,
            estimate_source_name=f.estimate_source_name, estimate_source_url=f.estimate_source_url,
            estimate_source_checked_at=f.estimate_source_checked_at, estimate_confidence_level=f.estimate_confidence_level,
        )
        for f in findings_db
    ]
    angles_captured = [p.angle_key for p in photos]
    required_keys = {a["key"] for a in ANGLE_DISPLAY_CONFIG}
    missing = [k for k in required_keys if k not in angles_captured]

    return InspectionReport(
        inspection_id=session.id,
        asset_number=asset.asset_number if asset else None,
        vehicle_name=f"{asset.manufacturer} {asset.model}" if asset else None,
        vehicle_plate=asset.plate if asset else None,
        vehicle_vin=asset.vin if asset else None,
        stage=InspectionStage.INITIAL if session.stage == "initial" else InspectionStage.DELIVERY,
        timestamp=session.created_at or datetime.now(timezone.utc),
        angles_captured=angles_captured,
        missing_required_angles=missing,
        findings=findings,
        overall_confidence=(session.reliability_score or 0.0) / 100.0,
    )


def build_damage_score_result_public(session: InspectionSession) -> DamageScoreResult:
    lines = session.formula_breakdown or []
    grade = session.damage_grade or "D"
    return DamageScoreResult(
        score=session.damage_score or 0.0,
        grade=grade,
        grade_message_ar=GRADE_MESSAGES_AR.get(grade, GRADE_MESSAGES_AR["D"]),
        per_panel_deduction={l["panel"]: l["deduction"] for l in lines},
        formula_lines=lines,
    )

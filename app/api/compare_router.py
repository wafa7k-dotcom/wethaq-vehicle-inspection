import cv2
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import check_asset_access, get_current_user
from app.db import get_db
from app.detectors.temporal_diff import compare_angle_photos
from app.labels_ar import ANGLE_LABELS_AR, DAMAGE_TYPE_SUMMARY_AR
from app.models_db import Asset, InspectionSession, Photo
from app.reports.report_generator import compare_reports
from app.reports.session_report_builder import build_inspection_report_public

router = APIRouter(tags=["compare"])


@router.get("/assets/{asset_id}/compare")
def compare_asset(asset_id: str, db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="الأصل غير موجود")
    check_asset_access(asset, current)

    initial_session = (
        db.query(InspectionSession)
        .filter(InspectionSession.asset_id == asset_id, InspectionSession.stage == "initial")
        .order_by(InspectionSession.created_at.desc())
        .first()
    )
    delivery_session = (
        db.query(InspectionSession)
        .filter(InspectionSession.asset_id == asset_id, InspectionSession.stage == "delivery")
        .order_by(InspectionSession.created_at.desc())
        .first()
    )

    if not initial_session or not delivery_session:
        raise HTTPException(
            status_code=400,
            detail="تحتاجين معاينة أولية ومعاينة تسليم مكتملتين على الأقل للمقارنة",
        )
    if not initial_session.analyzed_at or not delivery_session.analyzed_at:
        raise HTTPException(status_code=400, detail="يجب تحليل الجلستين قبل المقارنة")

    # 1) مقارنة الكشوفات المخزّنة من التحليل الأصلي لكل جلسة (كما كانت)
    initial_report = build_inspection_report_public(initial_session, db)
    delivery_report = build_inspection_report_public(delivery_session, db)
    comparison = compare_reports(initial_report, delivery_report)

    all_panels = {f.panel for f in initial_report.findings} | {f.panel for f in delivery_report.findings}
    initial_by_panel = {f.panel: f for f in initial_report.findings}
    delivery_by_panel = {f.panel: f for f in delivery_report.findings}

    rows = []
    for panel in sorted(all_panels):
        in_initial = panel in initial_by_panel
        in_delivery = panel in delivery_by_panel
        if in_delivery and not in_initial:
            result_ar, pill = "ضرر جديد — يحتاج مراجعة", "danger"
        elif in_initial and not in_delivery:
            result_ar, pill = "زال (مراجعة يدوية موصى بها)", "warn"
        else:
            result_ar, pill = "بلا تغيير", "ok"
        rows.append({
            "panel": panel,
            "panel_ar": ANGLE_LABELS_AR.get(panel, panel),
            "initial_state_ar": "ضرر موثّق" if in_initial else "سليم",
            "delivery_state_ar": "ضرر موثّق" if in_delivery else "سليم",
            "result_ar": result_ar,
            "pill_type": pill,
            "source": "stored_findings",
        })

    # 2) المقارنة التقنية الحقيقية: فرق لون + فرق بنية/فجوة بين صورة كل
    # زاوية بالمعاينة الأولى مقابل نفس الزاوية بالتسليم - هذا هو التحليل
    # الفعلي المطلوب (لون مختلف / ألواح غير متطابقة) بدل الاعتماد فقط
    # على كاشف موضع الضرر
    initial_photos = {p.angle_key: p for p in db.query(Photo).filter(Photo.session_id == initial_session.id).all()}
    delivery_photos = {p.angle_key: p for p in db.query(Photo).filter(Photo.session_id == delivery_session.id).all()}
    shared_angles = set(initial_photos) & set(delivery_photos)

    technical_findings = []
    for angle in sorted(shared_angles):
        before_img = cv2.imread(initial_photos[angle].file_path)
        after_img = cv2.imread(delivery_photos[angle].file_path)
        if before_img is None or after_img is None:
            continue
        before_rgb = cv2.cvtColor(before_img, cv2.COLOR_BGR2RGB)
        after_rgb = cv2.cvtColor(after_img, cv2.COLOR_BGR2RGB)

        for f in compare_angle_photos(before_rgb, after_rgb, angle):
            technical_findings.append({
                "angle_key": angle,
                "angle_ar": ANGLE_LABELS_AR.get(angle, angle),
                "damage_type": f.damage_type.value,
                "damage_type_ar": DAMAGE_TYPE_SUMMARY_AR.get(f.damage_type.value, f.damage_type.value),
                "confidence": f.confidence,
                "severity": f.severity,
                "detail_ar": f.detail,
                "region": f.bbox.model_dump() if f.bbox else None,
            })

    # يظهر بشاشة "مقارنة الحالة" كصف إضافي لكل زاوية فيها اشتباه تقني،
    # حتى لو ما كان هناك Finding مخزّن أصلاً بتحليل الجلستين المنفصل
    angles_with_technical_flags = {tf["angle_key"] for tf in technical_findings}
    for angle in sorted(angles_with_technical_flags - {r["panel"] for r in rows}):
        rows.append({
            "panel": angle,
            "panel_ar": ANGLE_LABELS_AR.get(angle, angle),
            "initial_state_ar": "—",
            "delivery_state_ar": "—",
            "result_ar": "اشتباه تقني (لون/محاذاة) — يحتاج مراجعة",
            "pill_type": "danger",
            "source": "technical_diff",
        })

    overall_new_count = len(comparison.new_findings) + len(technical_findings)
    if overall_new_count > 0:
        verdict_ar = (
            f"ظهر {len(comparison.new_findings)} ضرر جديد مباشر و{len(technical_findings)} "
            f"اشتباه تقني (فرق لون/محاذاة) لم يكونا موثّقين بالمعاينة الأولى — يستدعي مراجعة."
        )
        suggested_action_ar = "يوصى بتحويل الحالة لشاشة اعتماد المعاين قبل أي قرار نهائي بخصوص المسؤولية عن الضرر الجديد."
    else:
        verdict_ar = "لا توجد أضرار جديدة ولا اشتباهات تقنية مقارنة بالمعاينة الأولى."
        suggested_action_ar = "لا يوجد ما يستدعي إجراءً إضافيًا."

    preview_angle = next(
        (angle for angle in ("left_side", "right_side", "front", "rear", "tires", "damage_spot") if angle in shared_angles),
        None,
    )
    before_photo = initial_photos.get(preview_angle) if preview_angle else None
    after_photo = delivery_photos.get(preview_angle) if preview_angle else None

    return {
        "asset_id": asset_id,
        "initial_session_id": initial_session.id,
        "delivery_session_id": delivery_session.id,
        "verdict_ar": verdict_ar,
        "risk_score": comparison.risk_score,
        "rows": rows,
        "technical_findings": technical_findings,
        "before_image_url": f"/files/{initial_session.id}/{preview_angle}.jpg" if before_photo else None,
        "after_image_url": f"/files/{delivery_session.id}/{preview_angle}.jpg" if after_photo else None,
        "suggested_action_ar": suggested_action_ar,
    }

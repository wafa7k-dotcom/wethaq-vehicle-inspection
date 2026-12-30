import hashlib
import io
import os
import html
from datetime import datetime, timezone

import qrcode
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.auth import check_asset_access, get_current_user
from app.config import ANGLE_DISPLAY_CONFIG
from app.db import get_db
from app.labels_ar import ANGLE_LABELS_AR, DAMAGE_TYPE_SUMMARY_AR, SEVERITY_LABELS_AR
from app.models_db import Asset, Finding as FindingDB, InspectionSession, Photo, User
from app.reports.vehicle_report_pdf import generate_vehicle_report
from app.reports.session_report_builder import build_damage_score_result_public, build_inspection_report_public
from app.schemas import BoundingBox, DamageType, Finding as FindingSchema, InspectionReport, InspectionStage
from app.scoring.damage_score import DamageScoreResult

router = APIRouter(tags=["vehicle-report"])


def _public_base_url() -> str:
    # في الإنتاج اضبطي WETHAQ_PUBLIC_BASE_URL على دومين الباك إند الفعلي.
    return os.getenv("WETHAQ_PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")


def _qr_grid_9x9(seed_text: str) -> list[int]:
    """
    شبكة 9×9 زخرفية (مو رمز QR فعلي قابل للمسح - الفرونت إند يرسمها
    كنقاط فقط) مُشتقّة بشكل ثابت (deterministic) من بصمة الجلسة، بحيث
    تبقى نفس الشكل لنفس الجلسة دائمًا. للمسح الفعلي استخدمي /qr.png.
    """
    digest = hashlib.sha256(seed_text.encode()).digest()
    bits = []
    for byte in digest:
        for i in range(8):
            bits.append((byte >> i) & 1)
            if len(bits) >= 81:
                return bits
    return bits


def _decision_summary(session: InspectionSession, findings: list[FindingDB]) -> dict:
    """
    ملخص تشغيلي للتقرير وليس قرار شراء/بيع. الهدف أن يفهم مركز الفحص
    بسرعة هل التقرير جاهز للاعتماد أم يحتاج مراجعة فنية إضافية.
    """
    high_count = sum(1 for f in findings if f.severity == "high")
    medium_count = sum(1 for f in findings if f.severity == "medium")
    pending_count = sum(1 for f in findings if (f.review_status or "pending") == "pending")
    score = float(session.damage_score or 0.0)
    reliability = float(session.reliability_score or 0.0)

    if not session.analyzed_at:
        code, label, tone = "not_analyzed", "بانتظار اكتمال التحليل", "muted"
        note = "أكملي الصور المطلوبة وشغّلي التحليل قبل إصدار التقرير."
    elif pending_count:
        code, label, tone = "needs_review", "يحتاج مراجعة الفاحص", "warn"
        note = f"يوجد {pending_count} كشف/كشوفات لم تُراجع بعد؛ التقرير ما زال مسودة."
    elif high_count:
        code, label, tone = "technical_review", "يتطلب تقييمًا فنيًا إضافيًا", "danger"
        note = "تم رصد ضرر عالي الشدة؛ راجعيه ميدانيًا قبل اعتماد التقرير النهائي."
    elif reliability < 70:
        code, label, tone = "low_reliability", "موثوقية المعاينة تحتاج تحسينًا", "warn"
        note = "تغطية الصور/الجودة أو ثقة الكشف أقل من المستوى المفضل للاعتماد."
    elif score >= 85:
        code, label, tone = "good_external", "حالة خارجية جيدة", "ok"
        note = "الأضرار الظاهرة محدودة وفق الصور الحالية، مع بقاء الاعتماد للمختص."
    elif score >= 65:
        code, label, tone = "moderate_external", "أضرار خارجية متوسطة", "warn"
        note = "يوصى بمراجعة تفاصيل الضرر والتكلفة قبل إغلاق التقرير."
    else:
        code, label, tone = "significant_external", "أضرار خارجية واضحة", "danger"
        note = "توجد أضرار مؤثرة وفق الصور الحالية وتحتاج مراجعة فنية دقيقة."

    if session.approved:
        label = "تقرير معتمد — " + label
        note = "اعتمد المشرف التقرير بعد المراجعة البشرية. " + note

    return {
        "code": code, "label_ar": label, "tone": tone, "note_ar": note,
        "high_count": high_count, "medium_count": medium_count,
        "pending_review_count": pending_count,
        "reviewed_count": len(findings) - pending_count,
    }


@router.get("/sessions/{session_id}/report")
def get_report(session_id: str, db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)
    findings = db.query(FindingDB).filter(FindingDB.session_id == session_id).all()
    photos = db.query(Photo).filter(Photo.session_id == session_id).all()
    inspector = db.query(User).filter(User.id == session.created_by).first() if session.created_by else None
    approver = db.query(User).filter(User.id == session.approved_by).first() if session.approved_by else None

    approval_status_ar = (
        "معتمد ✓" if session.approved else
        ("بانتظار مراجعة الفاحص واعتماد المشرف" if session.analyzed_at else "بانتظار اكتمال التصوير والتحليل")
    )

    fingerprint = session.fingerprint_sha256 or "—"

    return {
        "session_id": session.id,
        "asset": {
            "name": f"{asset.manufacturer} {asset.model}" if asset else "—",
            "manufacturer": asset.manufacturer if asset else None,
            "model": asset.model if asset else None,
            "year": asset.year if asset else None,
            "asset_number": asset.asset_number if asset else None,
            "plate": asset.plate if asset else None,
            "vin": asset.vin if asset else None,
            "odometer": asset.odometer if asset else None,
            "inspection_type": asset.inspection_type if asset else None,
            "status": asset.status if asset else None,
        },
        "inspection": {
            "stage": session.stage,
            "created_at": session.created_at.isoformat() if session.created_at else None,
            "analyzed_at": session.analyzed_at.isoformat() if session.analyzed_at else None,
            "approved": bool(session.approved),
            "approved_at": session.approved_at.isoformat() if session.approved_at else None,
            "approved_by": approver.name if approver else None,
        },
        "reliability_score": session.reliability_score or 0.0,
        "damage_score": session.damage_score or 0.0,
        "damage_grade": session.damage_grade,
        "damages": [
            {
                "id": f.id,
                "panel": f.panel,
                "panel_ar": ANGLE_LABELS_AR.get(f.panel, f.panel),
                "damage_type": f.damage_type,
                "damage_type_ar": DAMAGE_TYPE_SUMMARY_AR.get(f.damage_type, f.damage_type),
                "confidence": f.confidence,
                "severity": f.severity,
                "severity_ar": SEVERITY_LABELS_AR.get(f.severity),
                "bbox": f.bbox,
                "review_status": f.review_status,
                "recommended_action_ar": f.recommended_action_ar,
                "estimated_cost_min": f.estimated_cost_min,
                "estimated_cost_max": f.estimated_cost_max,
                "currency": f.estimate_currency or "SAR",
                "pricing": {
                    "basis": f.estimate_basis, "rule_id": f.estimate_rule_id,
                    "part_key": f.estimate_part_key, "match_level": f.estimate_match_level,
                    "breakdown": {
                        "part_min": f.estimate_part_cost_min or 0, "part_max": f.estimate_part_cost_max or 0,
                        "service_min": f.estimate_labor_cost_min or 0, "service_max": f.estimate_labor_cost_max or 0,
                        "materials_min": f.estimate_materials_cost_min or 0, "materials_max": f.estimate_materials_cost_max or 0,
                    },
                    "source_name": f.estimate_source_name, "source_url": f.estimate_source_url,
                    "source_checked_at": f.estimate_source_checked_at.isoformat() if f.estimate_source_checked_at else None,
                    "confidence_level": f.estimate_confidence_level or ("high" if f.estimate_basis == "inspector_review" else "low"),
                },
            }
            for f in findings
        ] or None,
        "repair_estimate": {
            "total_min": sum((f.estimated_cost_min or 0) for f in findings),
            "total_max": sum((f.estimated_cost_max or 0) for f in findings),
            "currency": "SAR",
            "market_sourced_count": sum(1 for f in findings if f.estimate_basis in ("market_price_rule", "organization_price_rule")),
            "fallback_count": sum(1 for f in findings if f.estimate_basis == "prototype_fallback"),
            "reviewed_count": sum(1 for f in findings if f.estimate_basis == "inspector_review"),
            "status": "مرجعي — أسعار العقود/المصادر الموثقة تُستخدم عند توفرها، والبقية تحتاج مراجعة الفاحص",
        },
        "summary": {
            "damage_count": len(findings),
            "reviewed_count": sum(1 for f in findings if (f.review_status or "pending") != "pending"),
            "pending_review_count": sum(1 for f in findings if (f.review_status or "pending") == "pending"),
            "high_severity_count": sum(1 for f in findings if f.severity == "high"),
            "medium_severity_count": sum(1 for f in findings if f.severity == "medium"),
            "low_severity_count": sum(1 for f in findings if f.severity == "low"),
            "max_confidence": max([float(f.confidence or 0) for f in findings], default=0.0),
        },
        "decision": _decision_summary(session, findings),
        "photos": [
            {
                "angle_key": p.angle_key,
                "label_ar": ANGLE_LABELS_AR.get(p.angle_key, p.angle_key),
                "image_url": f"/files/{session_id}/{p.angle_key}.jpg",
            }
            for p in photos
        ],
        "formula": {
            "equation_ar": "الدرجة = 100 − مجموع(وزن الضرر × شدة الضرر)",
            "lines": session.formula_breakdown or [],
            "final_score": session.damage_score or 0.0,
        },
        "fingerprint": {
            "sha256": fingerprint,
            "inspected_at": session.created_at.isoformat() if session.created_at else None,
            "location_approx": session.location_approx or "غير متوفر",
            "inspector_name": inspector.name if inspector else "—",
            "approval_status_ar": approval_status_ar,
            "approved_by": approver.name if approver else None,
            "approved_at": session.approved_at.isoformat() if session.approved_at else None,
        },
        "qr_grid_9x9": _qr_grid_9x9(fingerprint if fingerprint != "—" else session_id),
        "qr_verification_url": f"/verify/{session_id}",
    }


@router.get("/sessions/{session_id}/qr.png")
def get_qr_png(session_id: str, db: Session = Depends(get_db)):
    """رمز QR فعلي قابل للمسح (بخلاف الشبكة الزخرفية 9×9 في /report)."""
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")

    verification_url = f"{_public_base_url()}/verify/{session_id}"
    img = qrcode.make(verification_url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@router.get("/verify/{session_id}", response_class=HTMLResponse)
def verify_report(session_id: str, db: Session = Depends(get_db)):
    """صفحة تحقق عامة مختصرة؛ لا تعرض صور الفحص أو تفاصيل الأضرار."""
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="تقرير الفحص غير موجود")
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    status = "معتمد" if session.approved else "مسودة غير معتمدة"
    status_class = "approved" if session.approved else "draft"
    vehicle_name = f"{asset.manufacturer} {asset.model}" if asset else "—"
    report_no = f"WTH-{session.id[:8].upper()}"
    fingerprint = (session.fingerprint_sha256 or "—")
    fingerprint_short = fingerprint[:20] + ("…" if len(fingerprint) > 20 else "")
    inspected_at = session.created_at.strftime("%Y-%m-%d %H:%M") if session.created_at else "—"

    safe_vehicle = html.escape(vehicle_name)
    safe_asset = html.escape(asset.asset_number if asset else "—")
    safe_report = html.escape(report_no)
    safe_fp = html.escape(fingerprint_short)
    safe_date = html.escape(inspected_at)
    safe_status = html.escape(status)
    return HTMLResponse(f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>التحقق من تقرير وِثاق</title><style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:#f3f8f5;color:#0e1613;margin:0;display:grid;place-items:center;min-height:100vh;padding:24px}}
.card{{width:min(560px,100%);background:#fff;border:1px solid #e2e8e4;border-radius:20px;box-shadow:0 18px 50px rgba(11,42,32,.12);overflow:hidden}}
.head{{background:#0f3d2e;color:#fff;padding:28px}}.head h1{{margin:0 0 6px;font-size:25px}}.head p{{margin:0;color:#cfe0d6}}
.body{{padding:24px}}.status{{display:inline-block;padding:7px 12px;border-radius:999px;font-weight:700;font-size:13px;margin-bottom:18px}}
.status.approved{{background:#e7f3ec;color:#1f6e4a}}.status.draft{{background:#fbf1de;color:#9b6818}}
dl{{margin:0}}.row{{display:flex;justify-content:space-between;gap:16px;padding:12px 0;border-bottom:1px dashed #e2e8e4}}dt{{color:#5c6b63}}dd{{margin:0;font-weight:700;text-align:left;overflow-wrap:anywhere}}
.note{{margin-top:18px;font-size:12px;color:#5c6b63;line-height:1.8}}
</style></head><body><main class="card"><div class="head"><h1>وِثاق · التحقق من التقرير</h1><p>Wethaq Vehicle Inspection Verification</p></div><div class="body">
<span class="status {status_class}">{safe_status}</span><dl>
<div class="row"><dt>رقم التقرير</dt><dd>{safe_report}</dd></div>
<div class="row"><dt>المركبة</dt><dd>{safe_vehicle}</dd></div>
<div class="row"><dt>معرّف المركبة</dt><dd>{safe_asset}</dd></div>
<div class="row"><dt>تاريخ الفحص</dt><dd>{safe_date}</dd></div>
<div class="row"><dt>بصمة التوثيق</dt><dd>{safe_fp}</dd></div>
</dl><p class="note">هذه الصفحة للتحقق من وجود التقرير وحالة اعتماده فقط. تفاصيل الفحص والصور لا تظهر في صفحة التحقق العامة.</p>
</div></main></body></html>""")


@router.get("/sessions/{session_id}/report.pdf")
def get_report_pdf(session_id: str, db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    asset_check = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset_check:
        check_asset_access(asset_check, current)

    report = build_inspection_report_public(session, db)
    score = build_damage_score_result_public(session)

    output_path = f"/tmp/wethaq_vehicle_report_{session_id}.pdf"
    generate_vehicle_report(output_path, report, score, comparison=None)
    return FileResponse(output_path, media_type="application/pdf",
                         filename=f"wethaq_vehicle_report_{session_id[:8]}.pdf")

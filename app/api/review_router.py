from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import check_asset_access, require_role
from app.db import get_db
from app.labels_ar import ANGLE_LABELS_AR, DAMAGE_TYPE_SUMMARY_AR, SEVERITY_LABELS_AR
from app.models_db import Asset, Finding, InspectionSession

router = APIRouter(tags=["review"])


@router.get("/sessions/{session_id}/review")
def get_review_list(
    session_id: str, db: Session = Depends(get_db),
    current: dict = Depends(require_role("inspector", "supervisor")),
):
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)

    findings = db.query(Finding).filter(Finding.session_id == session_id).all()
    reviewed = sum(1 for f in findings if f.review_status != "pending")

    return {
        "session_id": session_id,
        "total": len(findings),
        "reviewed": reviewed,
        "ready_for_final_approve": session.analyzed_at is not None and reviewed == len(findings),
        "approved": session.approved,
        "approval_history": session.approval_history or [],
        "items": [
            {
                "id": f.id,
                "panel": f.panel,
                "panel_ar": ANGLE_LABELS_AR.get(f.panel, f.panel),
                "damage_type_ar": DAMAGE_TYPE_SUMMARY_AR.get(f.damage_type, f.damage_type),
                "confidence": f.confidence,
                "severity_ar": SEVERITY_LABELS_AR.get(f.severity),
                "detail_ar": f.detail_ar,
                "review_status": f.review_status,
                "edited_detail_ar": f.edited_detail_ar,
                "recommended_action_ar": f.recommended_action_ar,
                "estimated_cost_min": f.estimated_cost_min,
                "estimated_cost_max": f.estimated_cost_max,
                "estimate_basis": f.estimate_basis,
                "estimate_source_name": f.estimate_source_name,
                "estimate_source_checked_at": f.estimate_source_checked_at.isoformat() if f.estimate_source_checked_at else None,
                "estimate_confidence_level": f.estimate_confidence_level,
            }
            for f in findings
        ],
    }


class ReviewDecisionRequest(BaseModel):
    decision: str  # "accept" | "edit" | "reject" (false positive)
    edited_detail_ar: str | None = None
    estimated_cost_min: float | None = None
    estimated_cost_max: float | None = None


@router.post("/findings/{finding_id}/review")
def submit_review(
    finding_id: str, payload: ReviewDecisionRequest, db: Session = Depends(get_db),
    current: dict = Depends(require_role("inspector", "supervisor")),
):
    """
    مراجعة كشف فردي (اعتماد/تعديل) - متاحة للمعاين والمشرف معًا، لأن
    المعاين هو أقرب لتفاصيل التصوير. الاعتماد النهائي وحده مقيّد بالمشرف
    (راجع final_approve أدناه) - هذا هو الفرق الفعلي بين الدورين.
    """
    finding = db.query(Finding).filter(Finding.id == finding_id).first()
    if not finding:
        raise HTTPException(status_code=404, detail="الكشف غير موجود")

    session = db.query(InspectionSession).filter(InspectionSession.id == finding.session_id).first()
    asset = db.query(Asset).filter(Asset.id == session.asset_id).first() if session else None
    if asset:
        check_asset_access(asset, current)

    if payload.decision not in ("accept", "edit", "reject"):
        raise HTTPException(status_code=400, detail="decision يجب أن تكون accept أو edit أو reject")
    if payload.decision == "edit" and not payload.edited_detail_ar:
        raise HTTPException(status_code=400, detail="edited_detail_ar مطلوب عند اختيار تعديل")

    finding.review_status = {"accept": "accept", "edit": "edited", "reject": "rejected"}[payload.decision]
    finding.reviewed_by = current["sub"]
    finding.reviewed_at = datetime.now(timezone.utc)
    if payload.decision == "edit":
        finding.edited_detail_ar = payload.edited_detail_ar
        if payload.estimated_cost_min is not None:
            finding.estimated_cost_min = payload.estimated_cost_min
        if payload.estimated_cost_max is not None:
            finding.estimated_cost_max = payload.estimated_cost_max
        if (finding.estimated_cost_min or 0) > (finding.estimated_cost_max or 0):
            raise HTTPException(status_code=400, detail="الحد الأدنى للتكلفة يجب ألا يتجاوز الحد الأعلى")
        finding.estimate_basis = "inspector_review"
        finding.estimate_source_name = f"مراجعة بشرية — {current.get('name') or 'الفاحص'}"
        finding.estimate_source_url = None
        finding.estimate_source_checked_at = datetime.now(timezone.utc)
        finding.estimate_confidence_level = "high"
        finding.estimate_match_level = "human_override"
    elif payload.decision == "reject":
        # رفض الكشف يعني أن الفاحص اعتبر نتيجة AI إيجابية كاذبة؛ لا تدخل في تكلفة الإصلاح.
        finding.edited_detail_ar = payload.edited_detail_ar or "اعتبرها الفاحص نتيجة إيجابية كاذبة"
        finding.estimated_cost_min = 0
        finding.estimated_cost_max = 0
        finding.estimate_basis = "inspector_rejected_ai"
        finding.estimate_source_name = f"رفض بشري — {current.get('name') or 'الفاحص'}"
        finding.estimate_confidence_level = "high"
        finding.estimate_match_level = "human_false_positive"

    db.commit()
    return {"id": finding.id, "review_status": finding.review_status}


def _log_history(session: InspectionSession, action: str, current: dict, reason: str | None = None):
    history = list(session.approval_history or [])
    history.append({
        "action": action,
        "by": current["sub"],
        "by_name": current.get("name"),
        "at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
    })
    session.approval_history = history


@router.post("/sessions/{session_id}/approve")
def final_approve(
    session_id: str, db: Session = Depends(get_db),
    current: dict = Depends(require_role("supervisor")),
):
    """
    الاعتماد النهائي **مقيّد بدور المشرف فقط** - المعاين يراجع الكشوفات
    الفردية (accept/edit) لكن لا يملك صلاحية إصدار التقرير النهائي.
    """
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")

    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)

    findings = db.query(Finding).filter(Finding.session_id == session_id).all()
    if findings and any(f.review_status == "pending" for f in findings):
        raise HTTPException(status_code=400, detail="لا يمكن الاعتماد قبل مراجعة كل الكشوفات")

    session.approved = True
    session.approved_by = current["sub"]
    session.approved_at = datetime.now(timezone.utc)
    session.completed_at = session.approved_at
    _log_history(session, "approved", current)

    if asset:
        asset.status = "معتمد"
        asset.status_type = "ok"

    db.commit()
    return {"session_id": session_id, "approved": True, "approved_at": session.approved_at}


class RejectRequest(BaseModel):
    reason: str


@router.post("/sessions/{session_id}/reject")
def reject_or_override(
    session_id: str, payload: RejectRequest, db: Session = Depends(get_db),
    current: dict = Depends(require_role("supervisor")),
):
    """
    تجاوز/إلغاء اعتماد سابق (أو رفض جلسة قبل اعتمادها) - مقيّد بالمشرف
    فقط. يعيد الجلسة لحالة "بحاجة مراجعة" ويطلب سببًا صريحًا يُسجَّل في
    approval_history لأغراض التدقيق.
    """
    session = db.query(InspectionSession).filter(InspectionSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="جلسة المعاينة غير موجودة")
    if not payload.reason.strip():
        raise HTTPException(status_code=400, detail="سبب الرفض/التجاوز مطلوب للتدقيق")

    asset = db.query(Asset).filter(Asset.id == session.asset_id).first()
    if asset:
        check_asset_access(asset, current)

    was_approved = session.approved
    session.approved = False
    session.approved_by = None
    session.approved_at = None
    session.completed_at = None
    _log_history(session, "overridden" if was_approved else "rejected", current, reason=payload.reason)

    if asset:
        asset.status = "مرفوض من المشرف - يحتاج إعادة مراجعة"
        asset.status_type = "danger"

    db.commit()
    return {
        "session_id": session_id, "approved": False,
        "action": "overridden" if was_approved else "rejected",
        "reason": payload.reason,
    }

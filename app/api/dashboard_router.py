from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.models_db import Asset, Finding, InspectionSession, Photo

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/stats")
def get_dashboard_stats(db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    organization_id = current.get("organization_id")
    assets = db.query(Asset).filter(Asset.organization_id == organization_id).all()
    asset_ids = [a.id for a in assets]
    sessions = db.query(InspectionSession).filter(InspectionSession.asset_id.in_(asset_ids)).all() if asset_ids else []
    session_ids = [x.id for x in sessions]
    findings = db.query(Finding).filter(Finding.session_id.in_(session_ids)).all() if session_ids else []
    photos = db.query(Photo).filter(Photo.session_id.in_(session_ids)).all() if session_ids else []

    completed = sum(1 for x in sessions if x.approved)
    pending_review = sum(1 for x in sessions if x.analyzed_at is not None and not x.approved)
    reviewed_findings = [f for f in findings if f.review_status != "pending"]
    accepted_findings = [f for f in reviewed_findings if f.review_status == "accept"]
    edited_findings = [f for f in reviewed_findings if f.review_status == "edited"]
    rejected_findings = [f for f in reviewed_findings if f.review_status == "rejected"]
    ai_agreement_rate = round(100.0 * len(accepted_findings) / len(reviewed_findings), 1) if reviewed_findings else 0.0

    quality_scores = []
    rejected_photos = 0
    for photo in photos:
        report = photo.quality_report or []
        if not photo.quality_accepted:
            rejected_photos += 1
        if isinstance(report, list) and report and all("score" in c for c in report):
            weights = {"blur": 0.35, "brightness": 0.25, "resolution": 0.20, "framing": 0.20}
            quality_scores.append(sum(float(c["score"]) * weights.get(c.get("name"), 0.0) for c in report))
    avg_photo_quality = round(sum(quality_scores)/len(quality_scores), 1) if quality_scores else 0.0

    reliability = [x.reliability_score for x in sessions if x.reliability_score is not None]
    avg_reliability = round(sum(reliability)/len(reliability), 1) if reliability else 0.0

    return {
        "total_assets": len(assets),
        "total_inspections": len(sessions),
        "completed_inspections": completed,
        "pending_review": pending_review,
        "avg_photo_quality": avg_photo_quality,
        "rejected_photos": rejected_photos,
        "ai_agreement_rate": ai_agreement_rate,
        "ai_accepted": len(accepted_findings),
        "ai_edited": len(edited_findings),
        "ai_rejected": len(rejected_findings),
        "avg_reliability": avg_reliability,
    }

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_role
from app.db import get_db
from app.models_db import Organization

router = APIRouter(prefix="/pilot", tags=["pilot"])
DEFAULT_FEATURES = {
    "image_quality": True,
    "ai_damage_detection": True,
    "severity_estimation": True,
    "repair_cost_estimation": True,
    "inspector_review": True,
    "digital_report": True,
}
ALLOWED_PRICING = {"pilot","per_inspection","monthly","per_branch","enterprise"}

class PilotConfigUpdate(BaseModel):
    feature_flags: dict[str, bool] | None = None
    pricing_model: str | None = None
    pilot_label: str | None = None

def _org(db, current):
    org=db.query(Organization).filter(Organization.id==current.get("organization_id")).first()
    if not org: raise HTTPException(404,"الشركة غير موجودة")
    return org

@router.get("/config")
def get_config(db: Session=Depends(get_db), current: dict=Depends(get_current_user)):
    org=_org(db,current)
    flags=dict(DEFAULT_FEATURES); flags.update(org.feature_flags or {})
    return {"organization_id":org.id,"organization_name":org.name,"pilot_label":org.pilot_label or "Wethaq Pilot","pricing_model":org.pricing_model or "pilot","feature_flags":flags,"integration_mode":"REST API ready"}

@router.patch("/config")
def update_config(payload: PilotConfigUpdate, db: Session=Depends(get_db), current: dict=Depends(require_role("supervisor"))):
    org=_org(db,current)
    if payload.pricing_model is not None:
        if payload.pricing_model not in ALLOWED_PRICING: raise HTTPException(400,"نموذج التسعير غير مدعوم")
        org.pricing_model=payload.pricing_model
    if payload.pilot_label is not None: org.pilot_label=payload.pilot_label.strip() or None
    if payload.feature_flags is not None:
        unknown=set(payload.feature_flags)-set(DEFAULT_FEATURES)
        if unknown: raise HTTPException(400,f"خصائص غير معروفة: {', '.join(sorted(unknown))}")
        flags=dict(DEFAULT_FEATURES); flags.update(org.feature_flags or {}); flags.update(payload.feature_flags); org.feature_flags=flags
    db.commit(); return get_config(db,current)

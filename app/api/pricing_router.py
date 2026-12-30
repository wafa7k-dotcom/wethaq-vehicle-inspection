from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import require_role
from app.db import get_db
from app.models_db import RepairPriceRule
from app.scoring.market_pricing import PART_LABELS_AR, is_market_rule_stale

router = APIRouter(prefix="/pricing", tags=["pricing"])


class PriceRulePayload(BaseModel):
    manufacturer: str | None = None
    model: str | None = None
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    part_key: str
    damage_type: str
    severity: str | None = None
    action_ar: str
    part_cost_min: float = Field(default=0, ge=0)
    part_cost_max: float = Field(default=0, ge=0)
    labor_cost_min: float = Field(default=0, ge=0)
    labor_cost_max: float = Field(default=0, ge=0)
    materials_cost_min: float = Field(default=0, ge=0)
    materials_cost_max: float = Field(default=0, ge=0)
    currency: str = "SAR"
    source_kind: str = "center_contract"
    source_name: str | None = None
    source_url: str | None = None
    source_checked_at: datetime | None = None
    confidence_level: str = "high"
    notes: str | None = None
    active: bool = True


def _validate_ranges(p: PriceRulePayload):
    pairs = [
        (p.part_cost_min, p.part_cost_max, "سعر القطعة"),
        (p.labor_cost_min, p.labor_cost_max, "أجرة الخدمة"),
        (p.materials_cost_min, p.materials_cost_max, "المواد"),
    ]
    for lo, hi, label in pairs:
        if hi < lo:
            raise HTTPException(status_code=400, detail=f"الحد الأعلى لـ{label} يجب ألا يقل عن الحد الأدنى")
    if p.year_from and p.year_to and p.year_to < p.year_from:
        raise HTTPException(status_code=400, detail="سنة النهاية يجب ألا تسبق سنة البداية")
    if p.severity not in (None, "low", "medium", "high"):
        raise HTTPException(status_code=400, detail="severity يجب أن تكون low/medium/high أو فارغة")
    if p.confidence_level not in ("low", "medium", "high"):
        raise HTTPException(status_code=400, detail="confidence_level يجب أن تكون low/medium/high")


def _to_dict(r: RepairPriceRule):
    return {
        "id": r.id,
        "scope": "company" if r.organization_id else "market",
        "manufacturer": r.manufacturer,
        "model": r.model,
        "year_from": r.year_from,
        "year_to": r.year_to,
        "part_key": r.part_key,
        "part_label_ar": PART_LABELS_AR.get(r.part_key, r.part_key),
        "damage_type": r.damage_type,
        "severity": r.severity,
        "action_ar": r.action_ar,
        "part_cost_min": r.part_cost_min,
        "part_cost_max": r.part_cost_max,
        "labor_cost_min": r.labor_cost_min,
        "labor_cost_max": r.labor_cost_max,
        "materials_cost_min": r.materials_cost_min,
        "materials_cost_max": r.materials_cost_max,
        "total_min": (r.part_cost_min or 0) + (r.labor_cost_min or 0) + (r.materials_cost_min or 0),
        "total_max": (r.part_cost_max or 0) + (r.labor_cost_max or 0) + (r.materials_cost_max or 0),
        "currency": r.currency,
        "source_kind": r.source_kind,
        "source_name": r.source_name,
        "source_url": r.source_url,
        "source_checked_at": r.source_checked_at.isoformat() if r.source_checked_at else None,
        "confidence_level": r.confidence_level,
        "notes": r.notes,
        "active": r.active,
        "stale": is_market_rule_stale(r) if r.organization_id is None else False,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


@router.get("/rules")
def list_rules(db: Session = Depends(get_db), current: dict = Depends(require_role("supervisor"))):
    org_id = current.get("organization_id")
    rules = db.query(RepairPriceRule).filter(
        (RepairPriceRule.organization_id == org_id) | (RepairPriceRule.organization_id.is_(None))
    ).order_by(desc(RepairPriceRule.updated_at), desc(RepairPriceRule.created_at)).all()
    return {"items": [_to_dict(r) for r in rules], "count": len(rules)}


@router.post("/rules")
def create_rule(
    payload: PriceRulePayload,
    db: Session = Depends(get_db),
    current: dict = Depends(require_role("supervisor")),
):
    _validate_ranges(payload)
    data = payload.model_dump()
    data["organization_id"] = current.get("organization_id")
    data["created_by"] = current["sub"]
    data["source_checked_at"] = payload.source_checked_at or datetime.now(timezone.utc)
    rule = RepairPriceRule(**data)
    db.add(rule); db.commit(); db.refresh(rule)
    return _to_dict(rule)


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: str, payload: PriceRulePayload,
    db: Session = Depends(get_db),
    current: dict = Depends(require_role("supervisor")),
):
    _validate_ranges(payload)
    rule = db.query(RepairPriceRule).filter(RepairPriceRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="قاعدة السعر غير موجودة")
    if rule.organization_id is None:
        raise HTTPException(status_code=403, detail="مراجع السوق العامة للقراءة فقط؛ أنشئي قاعدة خاصة بالشركة لتجاوزها")
    if rule.organization_id != current.get("organization_id"):
        raise HTTPException(status_code=403, detail="لا يمكنك تعديل قاعدة سعر تابعة لشركة أخرى")
    for key, value in payload.model_dump().items():
        setattr(rule, key, value)
    rule.source_checked_at = payload.source_checked_at or datetime.now(timezone.utc)
    rule.updated_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(rule)
    return _to_dict(rule)


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str, db: Session = Depends(get_db),
    current: dict = Depends(require_role("supervisor")),
):
    rule = db.query(RepairPriceRule).filter(RepairPriceRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="قاعدة السعر غير موجودة")
    if rule.organization_id is None:
        raise HTTPException(status_code=403, detail="مراجع السوق العامة لا تُحذف من حساب الشركة")
    if rule.organization_id != current.get("organization_id"):
        raise HTTPException(status_code=403, detail="لا يمكنك حذف قاعدة سعر تابعة لشركة أخرى")
    db.delete(rule); db.commit()
    return {"deleted": True, "id": rule_id}

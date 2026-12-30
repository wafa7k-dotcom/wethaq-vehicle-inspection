from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import check_asset_access, get_current_user, require_role
from app.db import get_db
from app.models_db import Asset, Branch, InspectionSession

router = APIRouter(prefix="/assets", tags=["assets"])


class RegisterAssetRequest(BaseModel):
    asset_type: str = "مركبة"
    manufacturer: str
    model: str
    year: str | None = None
    plate: str | None = None
    vin: str | None = None
    odometer: str | None = None
    inspection_type: str = "فحص مركبة"
    notes: str | None = None


class AssetRow(BaseModel):
    id: str
    name: str
    asset_number: str
    plate: str | None
    odo: str | None
    vin: str | None
    inspection_type: str
    status: str
    status_type: str
    reliability: float
    score: float
    latest_session_id: str | None


def _asset_to_row(asset: Asset, db: Session) -> AssetRow:
    latest_session = (
        db.query(InspectionSession)
        .filter(InspectionSession.asset_id == asset.id)
        .order_by(desc(InspectionSession.created_at))
        .first()
    )
    return AssetRow(
        id=asset.id,
        name=f"{asset.manufacturer} {asset.model}".strip(),
        asset_number=asset.asset_number,
        plate=asset.plate,
        odo=asset.odometer,
        vin=asset.vin,
        inspection_type=asset.inspection_type,
        status=asset.status,
        status_type=asset.status_type,
        reliability=latest_session.reliability_score if latest_session and latest_session.reliability_score is not None else 0.0,
        score=latest_session.damage_score if latest_session and latest_session.damage_score is not None else 0.0,
        latest_session_id=latest_session.id if latest_session else None,
    )


@router.post("", response_model=AssetRow)
def register_asset(
    payload: RegisterAssetRequest,
    db: Session = Depends(get_db),
    current: dict = Depends(require_role("inspector", "supervisor")),
):
    normalized_vin = "".join((payload.vin or "").upper().split()) or None
    if normalized_vin:
        duplicate = db.query(Asset).filter(
            Asset.organization_id == current.get("organization_id"), Asset.vin == normalized_vin
        ).first()
        if duplicate:
            # في بيئة مركز فحص، تكرار VIN يعني غالبًا فحصًا جديدًا لنفس المركبة،
            # وليس خطأ إدخال. نعيد استخدام سجل المركبة بدل إنشاء أصل مكرر،
            # والواجهة تنشئ جلسة فحص جديدة مباشرة بعد هذه الاستجابة.
            if payload.plate:
                duplicate.plate = payload.plate
            if payload.odometer:
                duplicate.odometer = payload.odometer
            if payload.inspection_type:
                duplicate.inspection_type = payload.inspection_type
            if payload.notes is not None:
                duplicate.notes = payload.notes
            duplicate.status = "بانتظار التصوير"
            duplicate.status_type = "warn"
            db.commit()
            db.refresh(duplicate)
            return _asset_to_row(duplicate, db)

    branch = db.query(Branch).filter(Branch.id == current.get("branch_id")).first()
    branch_code = (branch.code if branch else "HQ").upper().replace(" ", "-")[:8]
    from datetime import datetime, timezone
    import uuid
    year = datetime.now(timezone.utc).year
    asset_number = f"WTH-{branch_code}-{year}-{uuid.uuid4().hex[:6].upper()}"

    asset = Asset(
        asset_number=asset_number,
        organization_id=current.get("organization_id"),
        branch_id=current.get("branch_id"),
        asset_type=payload.asset_type,
        manufacturer=payload.manufacturer,
        model=payload.model,
        year=payload.year,
        plate=payload.plate,
        vin=normalized_vin,
        odometer=payload.odometer,
        inspection_type=payload.inspection_type,
        notes=payload.notes,
        status="بانتظار التصوير",
        status_type="warn",
        created_by=current["sub"],
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return _asset_to_row(asset, db)


@router.get("", response_model=list[AssetRow])
def list_assets(db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    query = db.query(Asset).filter(Asset.organization_id == current.get("organization_id"))
    # المعاين يشوف فقط الأصول اللي سجّلها بنفسه؛ المشرف يشوف كل أصول الشركة
    if current.get("role") == "inspector":
        query = query.filter(Asset.created_by == current["sub"])
    assets = query.order_by(desc(Asset.created_at)).all()
    return [_asset_to_row(a, db) for a in assets]


@router.get("/{asset_id}", response_model=AssetRow)
def get_asset(asset_id: str, db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="الأصل غير موجود")
    check_asset_access(asset, current)
    return _asset_to_row(asset, db)

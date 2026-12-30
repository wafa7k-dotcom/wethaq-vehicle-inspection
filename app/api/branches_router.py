from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_role
from app.db import get_db
from app.models_db import Branch

router = APIRouter(prefix="/branches", tags=["branches"])

class BranchCreate(BaseModel):
    name: str
    code: str
    city: str | None = None

class BranchStatus(BaseModel):
    active: bool

@router.get("")
def list_branches(db: Session = Depends(get_db), current: dict = Depends(get_current_user)):
    rows = db.query(Branch).filter(Branch.organization_id == current.get("organization_id")).order_by(Branch.created_at).all()
    return [{"id":b.id,"name":b.name,"code":b.code,"city":b.city,"active":bool(b.active)} for b in rows]

@router.post("")
def create_branch(payload: BranchCreate, db: Session = Depends(get_db), current: dict = Depends(require_role("supervisor"))):
    code = payload.code.strip().upper().replace(" ", "-")[:12]
    if not payload.name.strip() or not code:
        raise HTTPException(400, "اسم الفرع ورمزه مطلوبان")
    exists = db.query(Branch).filter(Branch.organization_id == current.get("organization_id"), Branch.code == code).first()
    if exists:
        raise HTTPException(409, "رمز الفرع مستخدم مسبقًا")
    row = Branch(organization_id=current.get("organization_id"), name=payload.name.strip(), code=code, city=(payload.city or "").strip() or None)
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"name":row.name,"code":row.code,"city":row.city,"active":True}

@router.patch("/{branch_id}/status")
def branch_status(branch_id: str, payload: BranchStatus, db: Session = Depends(get_db), current: dict = Depends(require_role("supervisor"))):
    row = db.query(Branch).filter(Branch.id == branch_id, Branch.organization_id == current.get("organization_id")).first()
    if not row: raise HTTPException(404, "الفرع غير موجود")
    row.active = payload.active; db.commit()
    return {"id":row.id,"active":bool(row.active)}

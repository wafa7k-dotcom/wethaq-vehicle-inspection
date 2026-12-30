import os

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.auth import (
    ROLES, create_token, get_current_user, hash_password, require_role, verify_password,
)
from app.core.limiter import limiter
from app.db import get_db
from app.models_db import Branch, User

router = APIRouter(prefix="/auth", tags=["auth"])

# قابل للتعديل عبر متغيّر بيئة - افتراضيًا 5 محاولات/دقيقة لكل IP لمنع
# تخمين كلمات المرور. تُرفع هذي القيمة في بيئة الاختبار الآلي فقط
# (WETHAQ_LOGIN_RATE_LIMIT) حتى ما تتعارض مع سيناريوهات تسجّل دخول
# متكررة ضمن دقيقة واحدة (اختبارات Playwright مثلًا) - القيمة
# الافتراضية بالإنتاج تبقى صارمة.
LOGIN_RATE_LIMIT = os.getenv("WETHAQ_LOGIN_RATE_LIMIT", "5/minute")


class LoginRequest(BaseModel):
    email: str
    password: str
    # الدور المُختار بشاشة الدخول - تجريبي حاليًا (راجع تعليق auth.py)،
    # نتجاهله في القرار الفعلي ونعتمد الدور الحقيقي المخزّن للمستخدم
    role: str | None = None


class LoginResponse(BaseModel):
    token: str
    user_id: str
    name: str
    role: str
    role_label: str
    active: bool
    branch_id: str | None = None
    branch_name: str | None = None
    last_login_at: str | None = None
    avatar: str
    allowed_views: list[str]
    organization_id: str | None = None
    branch_id: str | None = None


@router.post("/login", response_model=LoginResponse)
@limiter.limit(LOGIN_RATE_LIMIT)
def login(request: Request, payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="البريد الإلكتروني أو كلمة المرور غير صحيحة")
    if not user.active:
        raise HTTPException(status_code=403, detail="هذا الحساب معطّل. تواصل مع المشرف.")

    from datetime import datetime, timezone
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    role_cfg = ROLES.get(user.role, ROLES["inspector"])
    token = create_token(user)
    return LoginResponse(
        token=token, user_id=user.id, name=user.name, role=user.role,
        role_label=role_cfg["label"], avatar=role_cfg["avatar"], allowed_views=role_cfg["views"],
        organization_id=user.organization_id, branch_id=user.branch_id,
    )


@router.get("/me")
def me(current: dict = Depends(get_current_user)):
    role_cfg = ROLES.get(current["role"], ROLES["inspector"])
    return {
        "user_id": current["sub"], "name": current["name"], "role": current["role"],
        "role_label": role_cfg["label"], "avatar": role_cfg["avatar"], "allowed_views": role_cfg["views"],
    }


# ---------------------------------------------------------------------
# إدارة المستخدمين - حصريًا للمشرف. هذا يحلّ محل الاعتماد الكامل على
# الحسابات التجريبية الثلاثة عند الانتقال لاستخدام حقيقي مع شركة فحص.
# ---------------------------------------------------------------------

class CreateUserRequest(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: str  # inspector | supervisor
    branch_id: str | None = None


class UserRow(BaseModel):
    id: str
    email: str
    name: str
    role: str
    role_label: str
    active: bool


def _user_to_row(user: User, db: Session | None = None) -> UserRow:
    role_cfg = ROLES.get(user.role, ROLES["inspector"])
    branch_name = None
    if db is not None and user.branch_id:
        branch = db.query(Branch).filter(Branch.id == user.branch_id).first()
        branch_name = branch.name if branch else None
    return UserRow(id=user.id, email=user.email, name=user.name, role=user.role, role_label=role_cfg["label"], active=bool(user.active), branch_id=user.branch_id, branch_name=branch_name, last_login_at=user.last_login_at.isoformat() if user.last_login_at else None)


@router.post("/users", response_model=UserRow)
def create_user(
    payload: CreateUserRequest, db: Session = Depends(get_db),
    current: dict = Depends(require_role("supervisor")),
):
    if payload.role not in ROLES:
        raise HTTPException(status_code=400, detail=f"دور غير معروف: {payload.role}")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="كلمة المرور يجب أن تكون 8 أحرف على الأقل")
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=409, detail="البريد الإلكتروني مستخدم مسبقًا")

    branch_id = payload.branch_id or current.get("branch_id")
    if branch_id:
        branch = db.query(Branch).filter(Branch.id == branch_id, Branch.organization_id == current.get("organization_id"), Branch.active.is_(True)).first()
        if not branch:
            raise HTTPException(status_code=400, detail="الفرع غير صالح أو غير نشط")
    user = User(
        email=payload.email, password_hash=hash_password(payload.password),
        name=payload.name, role=payload.role,
        organization_id=current.get("organization_id"), branch_id=branch_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _user_to_row(user, db)


@router.get("/users", response_model=list[UserRow])
def list_users(db: Session = Depends(get_db), current: dict = Depends(require_role("supervisor"))):
    users = db.query(User).filter(User.organization_id == current.get("organization_id")).order_by(User.created_at.desc()).all()
    return [_user_to_row(u, db) for u in users]


@router.patch("/users/{user_id}/status")
def set_user_status(
    user_id: str, active: bool, db: Session = Depends(get_db),
    current: dict = Depends(require_role("supervisor")),
):
    if user_id == current["sub"] and not active:
        raise HTTPException(status_code=400, detail="لا يمكنك تعطيل حسابك الخاص")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")
    if user.organization_id != current.get("organization_id"):
        raise HTTPException(status_code=403, detail="لا يمكنك إدارة مستخدم تابع لشركة أخرى")
    user.active = active
    db.commit()
    db.refresh(user)
    return _user_to_row(user, db)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    reset_code: str
    new_password: str


# أكواد استعادة مؤقتة للتشغيل المحلي/التجريبي. في الإنتاج يجب استبدال
# قناة الإرجاع بمزوّد بريد إلكتروني وعدم إعادة الرمز في الاستجابة.
_password_reset_codes: dict[str, str] = {}


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    import secrets
    user = db.query(User).filter(User.email == payload.email).first()
    # استجابة عامة حتى لا نكشف إن كان البريد مسجلًا أم لا.
    response = {"message": "إذا كان البريد مسجلًا فسيتم إنشاء رمز استعادة."}
    if user:
        code = f"{secrets.randbelow(1000000):06d}"
        _password_reset_codes[str(payload.email).lower()] = code
        # لا نعيد رمز الاستعادة للواجهة إلا إذا فُعّل ذلك صراحة لعرض محلي مغلق.
        if os.getenv("WETHAQ_EXPOSE_RESET_CODE", "false").lower() == "true":
            response["dev_reset_code"] = code
        else:
            print(f"[Wethaq password reset] {payload.email}: {code}")
    return response


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    key = str(payload.email).lower()
    if _password_reset_codes.get(key) != payload.reset_code:
        raise HTTPException(status_code=400, detail="رمز الاستعادة غير صحيح أو منتهي")
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل")
    user = db.query(User).filter(User.email == payload.email).first()
    if not user:
        raise HTTPException(status_code=400, detail="تعذر إعادة تعيين كلمة المرور")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    _password_reset_codes.pop(key, None)
    return {"changed": True}


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest, db: Session = Depends(get_db),
    current: dict = Depends(get_current_user),
):
    user = db.query(User).filter(User.id == current["sub"]).first()
    if not user or not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=401, detail="كلمة المرور الحالية غير صحيحة")
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل")

    user.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"changed": True}

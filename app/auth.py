"""مصادقة وِثاق B2B. الدور الحقيقي يُقرأ من قاعدة البيانات والتوكن،
ولا تعتمد الواجهة على اختيار دور يدوي من المستخدم."""

import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models_db import Asset, Branch, Organization, User

SECRET_KEY = os.getenv("WETHAQ_JWT_SECRET", "dev-secret-change-in-production")
ALGORITHM = "HS256"
TOKEN_EXPIRE_HOURS = 12

if os.getenv("WETHAQ_ENV", "development") == "production" and SECRET_KEY == "dev-secret-change-in-production":
    raise RuntimeError(
        "WETHAQ_JWT_SECRET غير مضبوط في بيئة الإنتاج (WETHAQ_ENV=production). "
        "ولّدي مفتاحًا عشوائيًا طويلًا وخزّنيه كمتغيّر بيئة قبل التشغيل، "
        "مثال: python3 -c \"import secrets; print(secrets.token_hex(32))\""
    )

bearer_scheme = HTTPBearer(auto_error=False)

ROLES = {
    "inspector": {"label": "معاين", "avatar": "م",
                  "views": ["dashboard", "assets", "register", "capture", "report", "compare", "review", "settings"]},
    "supervisor": {"label": "مشرف", "avatar": "ش",
                   "views": ["dashboard", "assets", "register", "capture", "report", "compare", "review", "users", "pricing", "settings"]},
}


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_token(user: User) -> str:
    payload = {
        "sub": user.id,
        "email": user.email,
        "role": user.role,
        "name": user.name,
        "organization_id": user.organization_id,
        "branch_id": user.branch_id,
        "exp": datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_HOURS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="انتهت صلاحية الجلسة - يرجى تسجيل الدخول مجددًا")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="جلسة غير صالحة")


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="مطلوب تسجيل الدخول")
    return decode_token(credentials.credentials)


def require_role(*allowed_roles: str):
    """
    Dependency تمنع الأدوار غير المصرّح لها.
    المعاين ينفذ الفحص والمراجعة، والمشرف يملك صلاحيات الإدارة والاعتماد النهائي.
    """
    def _dep(user: dict = Depends(get_current_user)) -> dict:
        if user.get("role") not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"هذا الإجراء غير متاح لدور '{ROLES.get(user.get('role'), {}).get('label', user.get('role'))}'",
            )
        return user
    return _dep


def check_asset_access(asset: Asset, current: dict) -> None:
    """
    قيد رؤية الأصول: المعاين يشوف فقط الأصول اللي سجّلها هو، بينما
    المشرف يشوف أصول الشركة. يُستدعى من أي نقطة تتعامل مع
    أصل أو جلسة معاينة تابعة له.
    """
    if asset.organization_id and asset.organization_id != current.get("organization_id"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="لا يمكنك الوصول إلى بيانات شركة أخرى",
        )
    if current.get("role") == "inspector" and asset.created_by != current.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="لا يمكنك الوصول لهذا الأصل - المعاين يرى فقط الأصول التي سجّلها بنفسه",
        )
DEMO_ACCOUNTS = [
    {"email": "inspector@wethaq.sa", "password": "wethaq2026", "name": "سارة المعاينة", "role": "inspector"},
    {"email": "supervisor@wethaq.sa", "password": "wethaq2026", "name": "خالد المشرف", "role": "supervisor"},
]


def seed_demo_accounts(db: Session):
    """
    يزرع حسابي تشغيل محلي للمعاين والمشرف إن لم تكن موجودة - للتجربة
    السريعة فقط. مُعطَّل تلقائيًا في بيئة الإنتاج ما لم تفعّليه صراحة،
    لأن كلمة المرور موحّدة ومعروفة (wethaq2026) لكل الحسابات التجريبية.
    """
    # لا ننشئ أي حسابات تلقائيًا إلا عند طلب ذلك صراحة.
    if os.getenv("WETHAQ_SEED_DEMO", "false").lower() != "true":
        return
    organization = db.query(Organization).filter(Organization.slug == "wethaq-demo").first()
    if not organization:
        organization = Organization(name="بيئة Pilot التجريبية", slug="wethaq-demo", pilot_label="Wethaq Pilot")
        db.add(organization)
        db.flush()
    branch = db.query(Branch).filter(
        Branch.organization_id == organization.id, Branch.code == "HQ"
    ).first()
    if not branch:
        branch = Branch(organization_id=organization.id, name="الفرع الرئيسي", code="HQ", city="الرياض")
        db.add(branch)
        db.flush()

    for acc in DEMO_ACCOUNTS:
        existing = db.query(User).filter(User.email == acc["email"]).first()
        if not existing:
            db.add(User(
                email=acc["email"],
                password_hash=hash_password(acc["password"]),
                name=acc["name"],
                role=acc["role"],
                organization_id=organization.id,
                branch_id=branch.id,
            ))
        else:
            existing.organization_id = existing.organization_id or organization.id
            existing.branch_id = existing.branch_id or branch.id
    # عند ترقية نسخة قديمة نحافظ على ظهور الأصول الحالية وننسبها للعميل
    # التجريبي بدل تركها بلا مستأجر فتختفي من القوائم.
    for asset in db.query(Asset).filter(Asset.organization_id.is_(None)).all():
        asset.organization_id = organization.id
        asset.branch_id = asset.branch_id or branch.id
    db.commit()

"""
وِثاق - Wethaq API (النسخة الكاملة المربوطة بواجهة wethaq-site)

تشغيل محلي:
    uvicorn app.main:app --reload

عند أول تشغيل تُنشأ قاعدة البيانات. الحسابات التجريبية لا تُزرع تلقائيًا
إلا عند ضبط WETHAQ_SEED_DEMO=true صراحة.
"""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api import (
    analysis_router, assets_router, auth_router, capture_router,
    compare_router, dashboard_router, report_router, review_router, pricing_router, branches_router, pilot_router,
)
from app.auth import seed_demo_accounts
from app.core.limiter import limiter
from app.core.storage import UPLOAD_DIR
from app.db import SessionLocal, init_db
from app.scoring.market_pricing import seed_demo_price_rules


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_demo_accounts(db)
        seed_demo_price_rules(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="Wethaq (وِثاق) API",
    description="واجهة وِثاق B2B لفحص المركبات: كشف أضرار، مراجعة بشرية، تقدير إصلاح، وتقرير معتمد.",
    version="1.0.0-pilot",
    lifespan=lifespan,
)

# مصادر CORS المسموحة - في التطوير تُقرأ "*" كافتراضي مريح؛ في الإنتاج
# لازم تحددي دومينات الواجهة الفعلية عبر WETHAQ_CORS_ORIGINS (مفصولة بفواصل)
_cors_env = os.getenv("WETHAQ_CORS_ORIGINS", "")
if os.getenv("WETHAQ_ENV", "development") == "production":
    if not _cors_env:
        raise RuntimeError(
            "WETHAQ_CORS_ORIGINS غير مضبوط في بيئة الإنتاج - حددي دومينات "
            "الواجهة المسموحة صراحة (مثال: https://app.wethaq.sa,https://wethaq.sa)"
        )
    allowed_origins = [o.strip() for o in _cors_env.split(",") if o.strip()]
else:
    allowed_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# حدّ معدّل الطلبات - يمنع محاولات تخمين كلمات المرور المتكررة على
# /auth/login بالذات (خمس محاولات كل دقيقة لكل عنوان IP)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(auth_router.router)
app.include_router(assets_router.router)
app.include_router(capture_router.router)
app.include_router(analysis_router.router)
app.include_router(review_router.router)
app.include_router(report_router.router)
app.include_router(compare_router.router)
app.include_router(dashboard_router.router)
app.include_router(pricing_router.router)
app.include_router(branches_router.router)
app.include_router(pilot_router.router)

# يخدم صور المعاينة المرفوعة على /files/{session_id}/{angle_key}.jpg
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/files", StaticFiles(directory=UPLOAD_DIR), name="files")


@app.get("/health")
def health():
    return {"status": "ok"}

"""
طبقة قاعدة البيانات — SQLite افتراضيًا (ملف واحد، صفر إعداد، مثالي
لمرحلة الـPilot والعرض).

للانتقال لاحقًا إلى Supabase (PostgreSQL): غيّري فقط DATABASE_URL في
متغيرات البيئة إلى connection string الخاص بـ Supabase — كل الكود
فوقها (ORM models والاستعلامات) يبقى كما هو بدون أي تعديل، لأن
SQLAlchemy يتعامل مع الاثنين بنفس الطريقة.

    DATABASE_URL=postgresql://postgres:[password]@[host]:5432/postgres
"""

import os

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./wethaq.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """ينشئ كل الجداول إن لم تكن موجودة. تُستدعى مرة عند بدء التشغيل."""
    from app import models_db  # noqa: F401  (يسجّل النماذج على Base قبل create_all)
    Base.metadata.create_all(bind=engine)
    _upgrade_legacy_schema()


def _upgrade_legacy_schema():
    """ترقية صغيرة وآمنة لنسخ SQLite/Postgres السابقة دون حذف بياناتها.

    create_all لا يضيف أعمدة جديدة إلى جدول موجود، لذلك نضيف أعمدة نسخة
    B2B فقط عندما تكون مفقودة. في مشروع أكبر تُستبدل هذه الدالة بـ Alembic.
    """
    additions = {
        "users": {
            "organization_id": "VARCHAR",
            "branch_id": "VARCHAR",
            "active": "BOOLEAN DEFAULT 1",
            "last_login_at": "TIMESTAMP",
        },
        "organizations": {
            "feature_flags": "JSON",
            "pricing_model": "VARCHAR DEFAULT 'pilot'",
            "pilot_label": "VARCHAR",
        },
        "branches": {
            "active": "BOOLEAN DEFAULT 1",
        },
        "assets": {
            "organization_id": "VARCHAR",
            "branch_id": "VARCHAR",
        },
        "findings": {
            "recommended_action_ar": "TEXT",
            "estimated_cost_min": "FLOAT",
            "estimated_cost_max": "FLOAT",
            "estimate_currency": "VARCHAR DEFAULT 'SAR'",
            "estimate_basis": "VARCHAR DEFAULT 'prototype_fallback'",
            "estimate_rule_id": "VARCHAR",
            "estimate_part_key": "VARCHAR",
            "estimate_match_level": "VARCHAR",
            "estimate_part_cost_min": "FLOAT",
            "estimate_part_cost_max": "FLOAT",
            "estimate_labor_cost_min": "FLOAT",
            "estimate_labor_cost_max": "FLOAT",
            "estimate_materials_cost_min": "FLOAT",
            "estimate_materials_cost_max": "FLOAT",
            "estimate_source_name": "VARCHAR",
            "estimate_source_url": "TEXT",
            "estimate_source_checked_at": "TIMESTAMP",
            "estimate_confidence_level": "VARCHAR",
        },
    }
    schema = inspect(engine)
    tables = set(schema.get_table_names())
    with engine.begin() as connection:
        for table, columns in additions.items():
            if table not in tables:
                continue
            existing = {column["name"] for column in schema.get_columns(table)}
            for name, sql_type in columns.items():
                if name not in existing:
                    connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {sql_type}'))

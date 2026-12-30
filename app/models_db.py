"""
نماذج قاعدة البيانات — مصمّمة لتطابق مباشرة الحقول اللي تستخدمها
الواجهة الأمامية (wethaq-site) في كل شاشة، حتى تكون استجابات الـ API
قريبة من drop-in بدون إعادة هيكلة جافاسكربت.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text,
)
from sqlalchemy.orm import relationship

from app.db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=_uuid)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    name = Column(String, nullable=False)
    # أدوار التشغيل في النسخة التجريبية: inspector / supervisor
    role = Column(String, nullable=False, default="inspector")
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=True, index=True)
    branch_id = Column(String, ForeignKey("branches.id"), nullable=True, index=True)
    active = Column(Boolean, nullable=False, default=True)
    last_login_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_now)


class Organization(Base):
    """عميل B2B مستقل (شركة فحص أو مجموعة فروع)."""
    __tablename__ = "organizations"

    id = Column(String, primary_key=True, default=_uuid)
    name = Column(String, nullable=False)
    slug = Column(String, unique=True, nullable=False, index=True)
    # إعدادات Pilot قابلة للتخصيص بدون تغيير الكود لكل جهة.
    feature_flags = Column(JSON, nullable=True)
    pricing_model = Column(String, nullable=False, default="pilot")  # pilot | per_inspection | monthly | per_branch | enterprise
    pilot_label = Column(String, nullable=True)
    created_at = Column(DateTime, default=_now)


class Branch(Base):
    __tablename__ = "branches"

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    code = Column(String, nullable=False, default="HQ")
    city = Column(String, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=_now)


class Asset(Base):
    __tablename__ = "assets"

    id = Column(String, primary_key=True, default=_uuid)
    asset_number = Column(String, unique=True, nullable=False)     # يُنشأ آليًا: WTH-HQ-2026-ABC123
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=True, index=True)
    branch_id = Column(String, ForeignKey("branches.id"), nullable=True, index=True)
    asset_type = Column(String, default="مركبة")
    manufacturer = Column(String, nullable=False)
    model = Column(String, nullable=False)
    year = Column(String, nullable=True)
    plate = Column(String, nullable=True)
    vin = Column(String, nullable=True, index=True)
    odometer = Column(String, nullable=True)
    # نوع الفحص التشغيلي؛ الافتراضي فحص مركبة عام عام للمركبات.
    inspection_type = Column(String, default="فحص مركبة")
    notes = Column(Text, nullable=True)

    # status/statusType تُحسب من حالة آخر جلسة معاينة، لكن نخزّن قيمة
    # مختصرة هنا لتسريع عرض جدول الأصول بدون joins معقّدة في كل طلب
    status = Column(String, default="بانتظار التصوير")
    status_type = Column(String, default="warn")  # ok | warn | danger

    created_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=_now)

    sessions = relationship("InspectionSession", back_populates="asset", cascade="all, delete-orphan")


class InspectionSession(Base):
    """جلسة معاينة واحدة (أولية أو تسليم) لأصل معيّن."""
    __tablename__ = "inspection_sessions"

    id = Column(String, primary_key=True, default=_uuid)
    asset_id = Column(String, ForeignKey("assets.id"), nullable=False)
    stage = Column(String, nullable=False)  # initial | delivery

    reliability_score = Column(Float, nullable=True)   # مؤشر موثوقية المعاينة (تغطية+ثقة+جودة)
    damage_score = Column(Float, nullable=True)         # درجة الحالة 0-100
    damage_grade = Column(String, nullable=True)        # A/B/C/D
    formula_breakdown = Column(JSON, nullable=True)      # لبناء formula-list بالواجهة

    fingerprint_sha256 = Column(String, nullable=True)  # بصمة مجمّعة لكل صور الجلسة
    location_approx = Column(String, nullable=True)

    approved = Column(Boolean, default=False)
    approved_by = Column(String, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    approval_history = Column(JSON, nullable=True)  # سجل تدقيق: كل اعتماد/تجاوز مع من ومتى ولماذا

    created_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=_now)
    completed_at = Column(DateTime, nullable=True)
    analyzed_at = Column(DateTime, nullable=True)

    asset = relationship("Asset", back_populates="sessions")
    photos = relationship("Photo", back_populates="session", cascade="all, delete-orphan")
    findings = relationship("Finding", back_populates="session", cascade="all, delete-orphan")


class Photo(Base):
    __tablename__ = "photos"

    id = Column(String, primary_key=True, default=_uuid)
    session_id = Column(String, ForeignKey("inspection_sessions.id"), nullable=False)
    angle_key = Column(String, nullable=False)   # front | rear | right_side | ... (راجع config.py)
    file_path = Column(String, nullable=False)
    source = Column(String, default="unknown")   # camera | upload
    sha256 = Column(String, nullable=True)

    quality_accepted = Column(Boolean, default=False)
    quality_report = Column(JSON, nullable=True)

    uploaded_by = Column(String, ForeignKey("users.id"), nullable=True)
    uploaded_at = Column(DateTime, default=_now)

    session = relationship("InspectionSession", back_populates="photos")


class Finding(Base):
    __tablename__ = "findings"

    id = Column(String, primary_key=True, default=_uuid)
    session_id = Column(String, ForeignKey("inspection_sessions.id"), nullable=False)

    panel = Column(String, nullable=False)         # اللوح أو الزاوية المرتبطة
    damage_type = Column(String, nullable=False)
    confidence = Column(Float, nullable=False)
    severity = Column(String, nullable=True)        # low | medium | high
    detail_ar = Column(Text, nullable=True)
    bbox = Column(JSON, nullable=True)

    # تقدير إصلاح استرشادي قابل للمراجعة من الفاحص. الأرقام لا تُعد عرض سعر.
    recommended_action_ar = Column(Text, nullable=True)
    estimated_cost_min = Column(Float, nullable=True)
    estimated_cost_max = Column(Float, nullable=True)
    estimate_currency = Column(String, default="SAR")
    estimate_basis = Column(String, default="prototype_fallback")
    estimate_rule_id = Column(String, nullable=True)
    estimate_part_key = Column(String, nullable=True)
    estimate_match_level = Column(String, nullable=True)
    estimate_part_cost_min = Column(Float, nullable=True)
    estimate_part_cost_max = Column(Float, nullable=True)
    estimate_labor_cost_min = Column(Float, nullable=True)
    estimate_labor_cost_max = Column(Float, nullable=True)
    estimate_materials_cost_min = Column(Float, nullable=True)
    estimate_materials_cost_max = Column(Float, nullable=True)
    estimate_source_name = Column(String, nullable=True)
    estimate_source_url = Column(Text, nullable=True)
    estimate_source_checked_at = Column(DateTime, nullable=True)
    estimate_confidence_level = Column(String, nullable=True)

    # Feedback الفاحص على نتيجة AI: pending -> accept | edited | rejected(false positive)
    review_status = Column(String, default="pending")
    reviewed_by = Column(String, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    edited_detail_ar = Column(Text, nullable=True)  # نص المعاين المعدَّل إن اختارت "تعديل"

    created_at = Column(DateTime, default=_now)

    session = relationship("InspectionSession", back_populates="findings")


class RepairPriceRule(Base):
    """قاعدة تسعير قابلة للتحديث لكل شركة/مركبة/ضرر.

    organization_id=None يعني مرجع سوق عام. إذا وُجدت قاعدة خاصة بالشركة
    تُفضّل تلقائيًا على المرجع العام.
    """
    __tablename__ = "repair_price_rules"

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=True, index=True)
    manufacturer = Column(String, nullable=True, index=True)
    model = Column(String, nullable=True, index=True)
    year_from = Column(Integer, nullable=True)
    year_to = Column(Integer, nullable=True)
    part_key = Column(String, nullable=False, default="body_panel", index=True)
    damage_type = Column(String, nullable=False, index=True)
    severity = Column(String, nullable=True, index=True)

    action_ar = Column(Text, nullable=False)
    part_cost_min = Column(Float, nullable=False, default=0)
    part_cost_max = Column(Float, nullable=False, default=0)
    labor_cost_min = Column(Float, nullable=False, default=0)
    labor_cost_max = Column(Float, nullable=False, default=0)
    materials_cost_min = Column(Float, nullable=False, default=0)
    materials_cost_max = Column(Float, nullable=False, default=0)
    currency = Column(String, nullable=False, default="SAR")

    source_kind = Column(String, nullable=False, default="manual")  # center_contract | official | marketplace | market_reference
    source_name = Column(String, nullable=True)
    source_url = Column(Text, nullable=True)
    source_checked_at = Column(DateTime, nullable=True)
    confidence_level = Column(String, nullable=False, default="medium")  # high | medium | low
    notes = Column(Text, nullable=True)
    active = Column(Boolean, nullable=False, default=True)

    created_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

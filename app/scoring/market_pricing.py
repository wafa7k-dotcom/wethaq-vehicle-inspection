"""محرك تسعير الإصلاح في وِثاق B2B.

الفكرة: لا نربط الذكاء الاصطناعي بسعر ثابت. كل كشف ضرر يمر على كتالوج
قواعد قابل للتحديث حسب الشركة، الماركة، الموديل، السنة، القطعة، الضرر،
والشدة. قواعد الشركة/العقد لها أولوية على مراجع السوق العامة. وإذا لم
توجد قاعدة مناسبة نرجع إلى قواعد prototype القديمة مع وسم واضح بأنها
fallback وليست سعرًا سوقيًا موثقًا.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
import os

from sqlalchemy.orm import Session

from app.models_db import Asset, RepairPriceRule
from app.schemas import DamageType
from app.scoring.repair_estimator import estimate_repair as fallback_estimate


PART_LABELS_AR = {
    "body_panel": "إصلاح/دهان جزء من الهيكل",
    "front_headlamp": "شمعة/مصباح أمامي",
    "rear_lamp": "مصباح خلفي",
    "windshield": "زجاج أمامي",
    "side_glass": "زجاج جانبي",
    "rear_glass": "زجاج خلفي",
    "tire": "إطار واحد",
    "tire_set_4": "طقم 4 إطارات",
    "panel_alignment": "ضبط محاذاة أجزاء الهيكل",
    "exterior_part": "قطعة خارجية",
    "manual": "تقييم يدوي",
}


@dataclass(frozen=True)
class MarketRepairEstimate:
    action_ar: str
    cost_min: float
    cost_max: float
    currency: str
    basis: str
    part_key: str
    match_level: str
    part_cost_min: float = 0.0
    part_cost_max: float = 0.0
    labor_cost_min: float = 0.0
    labor_cost_max: float = 0.0
    materials_cost_min: float = 0.0
    materials_cost_max: float = 0.0
    rule_id: Optional[str] = None
    source_name: Optional[str] = None
    source_url: Optional[str] = None
    source_checked_at: Optional[datetime] = None
    confidence_level: str = "low"
    notes: Optional[str] = None


def _norm(value: str | None) -> str:
    return " ".join((value or "").strip().lower().replace("-", " ").split())


def _year_int(value: str | None) -> int | None:
    try:
        year = int(str(value).strip())
        return year if 1900 <= year <= 2100 else None
    except (TypeError, ValueError):
        return None


def infer_part_key(damage_type: DamageType | str, panel: str | None) -> str:
    dtype = damage_type.value if isinstance(damage_type, DamageType) else str(damage_type)
    p = _norm(panel)
    if dtype == DamageType.LAMP_BROKEN.value:
        return "rear_lamp" if "rear" in p else "front_headlamp"
    if dtype == DamageType.GLASS_SHATTER.value:
        if "rear" in p:
            return "rear_glass"
        if "side" in p or "left" in p or "right" in p:
            return "side_glass"
        return "windshield"
    if dtype == DamageType.FLAT_TIRE.value:
        return "tire"
    if dtype == DamageType.PANEL_GAP_MISMATCH.value:
        return "panel_alignment"
    if dtype == DamageType.MISSING_PART.value:
        return "exterior_part"
    if dtype in {
        DamageType.SCRATCH.value, DamageType.DENT.value, DamageType.PAINT_MISMATCH.value,
        DamageType.RUST.value, DamageType.CRACK.value,
    }:
        return "body_panel"
    return "manual"


def is_market_rule_stale(rule: RepairPriceRule, now: datetime | None = None) -> bool:
    """مراجع السوق القديمة لا تدخل في التسعير التلقائي.

    السعر الخاص بالشركة لا يُعطّل هنا لأنه قد يكون عقدًا ساريًا طويل الأجل؛
    مسؤولية المركز تحديثه من لوحة الكتالوج.
    """
    if rule.organization_id is not None:
        return False
    if not rule.source_checked_at:
        return True
    max_age = int(os.getenv("WETHAQ_MARKET_PRICE_MAX_AGE_DAYS", "90"))
    current = now or datetime.now(timezone.utc)
    checked = rule.source_checked_at
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    return (current - checked).days > max_age


def _rule_matches(rule: RepairPriceRule, *, asset: Asset, part_key: str, damage_type: str, severity: str | None) -> tuple[bool, int, str]:
    if not rule.active or rule.damage_type != damage_type or rule.part_key != part_key:
        return False, 0, ""

    score = 0
    match_bits = []
    asset_make, asset_model = _norm(asset.manufacturer), _norm(asset.model)
    if rule.manufacturer:
        if _norm(rule.manufacturer) != asset_make:
            return False, 0, ""
        score += 30; match_bits.append("make")
    if rule.model:
        if _norm(rule.model) != asset_model:
            return False, 0, ""
        score += 30; match_bits.append("model")

    year = _year_int(asset.year)
    if rule.year_from is not None or rule.year_to is not None:
        if year is None:
            return False, 0, ""
        if rule.year_from is not None and year < rule.year_from:
            return False, 0, ""
        if rule.year_to is not None and year > rule.year_to:
            return False, 0, ""
        score += 15; match_bits.append("year")

    if rule.severity:
        if rule.severity != severity:
            return False, 0, ""
        score += 10; match_bits.append("severity")

    return True, score, "+".join(match_bits) or "generic"


def estimate_for_asset(
    db: Session,
    asset: Asset,
    damage_type: DamageType | str,
    severity: str | None,
    panel: str | None,
    organization_id: str | None,
) -> MarketRepairEstimate:
    dtype = damage_type.value if isinstance(damage_type, DamageType) else str(damage_type)
    part_key = infer_part_key(dtype, panel)

    rules = db.query(RepairPriceRule).filter(
        RepairPriceRule.active.is_(True),
        RepairPriceRule.damage_type == dtype,
        RepairPriceRule.part_key == part_key,
    ).all()

    best = None
    best_score = -1
    best_match = ""
    for rule in rules:
        # قاعدة شركة أخرى لا يجوز استخدامها. المرجع العام organization_id=None مسموح.
        if rule.organization_id is not None and rule.organization_id != organization_id:
            continue
        if rule.organization_id is None and is_market_rule_stale(rule):
            continue
        ok, score, match = _rule_matches(
            rule, asset=asset, part_key=part_key, damage_type=dtype, severity=severity,
        )
        if not ok:
            continue
        if rule.organization_id == organization_id and organization_id is not None:
            score += 100  # عقد/سعر المركز دائمًا أولى من مرجع السوق العام
            match = "organization+" + match
        else:
            score += 5
            match = "market+" + match
        if score > best_score:
            best, best_score, best_match = rule, score, match

    if best:
        part_min, part_max = float(best.part_cost_min or 0), float(best.part_cost_max or 0)
        labor_min, labor_max = float(best.labor_cost_min or 0), float(best.labor_cost_max or 0)
        mat_min, mat_max = float(best.materials_cost_min or 0), float(best.materials_cost_max or 0)
        return MarketRepairEstimate(
            action_ar=best.action_ar,
            cost_min=round(part_min + labor_min + mat_min, 2),
            cost_max=round(part_max + labor_max + mat_max, 2),
            currency=best.currency or "SAR",
            basis="organization_price_rule" if best.organization_id else "market_price_rule",
            part_key=part_key,
            match_level=best_match,
            part_cost_min=part_min, part_cost_max=part_max,
            labor_cost_min=labor_min, labor_cost_max=labor_max,
            materials_cost_min=mat_min, materials_cost_max=mat_max,
            rule_id=best.id,
            source_name=best.source_name,
            source_url=best.source_url,
            source_checked_at=best.source_checked_at,
            confidence_level=best.confidence_level or "medium",
            notes=best.notes,
        )

    # لا يوجد مرجع مناسب؛ نحتفظ بالـfallback كي لا تتوقف رحلة الفحص، لكن
    # نضع وسمًا صريحًا في التقرير بأنه تقدير قواعد عام وليس سعر سوق موثق.
    try:
        dtype_enum = damage_type if isinstance(damage_type, DamageType) else DamageType(dtype)
    except ValueError:
        dtype_enum = DamageType.UNKNOWN
    fb = fallback_estimate(dtype_enum, severity)
    return MarketRepairEstimate(
        action_ar=fb.action_ar,
        cost_min=float(fb.cost_min), cost_max=float(fb.cost_max), currency=fb.currency,
        basis="prototype_fallback", part_key=part_key, match_level="fallback",
        labor_cost_min=float(fb.cost_min), labor_cost_max=float(fb.cost_max),
        confidence_level="low",
        notes="لا توجد قاعدة سعر مطابقة للمركبة/القطعة؛ يلزم تحديث كتالوج أسعار المركز.",
    )


# مراجع عامة نزرعها للديمو فقط. في الإنتاج من الأفضل إدخال أسعار عقود
# المركز/الموردين من لوحة التسعير أو API داخلي، لأنها أدق من متوسطات السوق.
SEED_RULES = [
    {
        "manufacturer": None, "model": None, "part_key": "body_panel", "damage_type": "scratch", "severity": "low",
        "action_ar": "إصلاح طلاء/خدش الجزء المتضرر بعد المعاينة",
        "labor_cost_min": 599, "labor_cost_max": 690,
        "source_kind": "market_reference", "source_name": "سبيرو السعودية — إصلاح الطلاء والصدمات",
        "source_url": "https://www.speero.net.sa/car-services/category/denting-and-painting/", "confidence_level": "medium",
        "notes": "مرجع خدمات منشور: تعديل وطلاء الصدام 599 ر.س، وسمكرة ورش القطعة الواحدة 690 ر.س وقت التحقق؛ السعر النهائي يعتمد على الحالة.",
    },
    {
        "manufacturer": None, "model": None, "part_key": "body_panel", "damage_type": "dent", "severity": "low",
        "action_ar": "شفط طعجة بسيطة PDR، أو سمكرة/دهان عند الحاجة",
        "labor_cost_min": 199, "labor_cost_max": 690,
        "source_kind": "market_reference", "source_name": "سبيرو السعودية — إصلاح الطلاء والصدمات",
        "source_url": "https://www.speero.net.sa/car-services/category/denting-and-painting/", "confidence_level": "medium",
        "notes": "مرجع خدمات منشور: شفط الطعجات البسيطة 199 ر.س حتى سمكرة ورش قطعة واحدة 690 ر.س؛ يحدد الفاحص المسار المناسب.",
    },
    {
        "manufacturer": "Toyota", "model": "Camry", "year_from": 2018, "year_to": 2022,
        "part_key": "front_headlamp", "damage_type": "lamp_broken", "severity": None,
        "action_ar": "استبدال وحدة المصباح الأمامي المتوافقة؛ أجرة التركيب والمعايرة تُحدد بالمركز",
        "part_cost_min": 782, "part_cost_max": 782,
        "source_kind": "marketplace", "source_name": "نون السعودية — كشاف متوافق لكامري 2018–2022",
        "source_url": "https://www.noon.com/saudi-en/headlight-for-toyota-camry-2018-2022/Z1CCF2D15BB2E6CA15F76Z/p/",
        "confidence_level": "medium",
        "notes": "سعر منتج متوافق منشور وقت التحقق، وليس سعر قطعة وكالة مضمون. التركيب غير مشمول وقد يتغير السعر أو التوفر.",
    },
    {
        "manufacturer": "Toyota", "model": "Camry", "year_from": 2018, "year_to": 2026,
        "part_key": "tire_set_4", "damage_type": "flat_tire", "severity": None,
        "action_ar": "مرجع اختياري لطقم 4 إطارات؛ لا يُستخدم تلقائيًا لتسعير إطار واحد",
        "part_cost_min": 1394, "part_cost_max": 3267,
        "source_kind": "official", "source_name": "تويوتا السعودية / عبداللطيف جميل — حملة الإطارات",
        "source_url": "https://www.toyota.com.sa/en/offers/mbtires", "confidence_level": "high",
        "notes": "السعر المعلن لطقم 4 إطارات شامل الضريبة والتركيب والموازنة ضمن حملة 1 أغسطس–30 سبتمبر 2026.",
    },
]


def seed_demo_price_rules(db: Session) -> None:
    """يزرع مراجع تسعير عامة للديمو دون تكرارها عند كل تشغيل."""
    checked_at = datetime(2026, 9, 16, 0, 0, tzinfo=timezone.utc)
    for item in SEED_RULES:
        exists = db.query(RepairPriceRule).filter(
            RepairPriceRule.organization_id.is_(None),
            RepairPriceRule.damage_type == item["damage_type"],
            RepairPriceRule.part_key == item["part_key"],
            RepairPriceRule.manufacturer == item.get("manufacturer"),
            RepairPriceRule.model == item.get("model"),
            RepairPriceRule.severity == item.get("severity"),
            RepairPriceRule.source_name == item.get("source_name"),
        ).first()
        if exists:
            continue
        db.add(RepairPriceRule(
            organization_id=None,
            manufacturer=item.get("manufacturer"), model=item.get("model"),
            year_from=item.get("year_from"), year_to=item.get("year_to"),
            part_key=item["part_key"], damage_type=item["damage_type"], severity=item.get("severity"),
            action_ar=item["action_ar"],
            part_cost_min=item.get("part_cost_min", 0), part_cost_max=item.get("part_cost_max", 0),
            labor_cost_min=item.get("labor_cost_min", 0), labor_cost_max=item.get("labor_cost_max", 0),
            materials_cost_min=item.get("materials_cost_min", 0), materials_cost_max=item.get("materials_cost_max", 0),
            currency="SAR", source_kind=item.get("source_kind", "market_reference"),
            source_name=item.get("source_name"), source_url=item.get("source_url"), source_checked_at=checked_at,
            confidence_level=item.get("confidence_level", "medium"), notes=item.get("notes"), active=True,
        ))
    db.commit()

"""محرك تقدير إصلاح أولي مخصص للنسخة B2B.

القيم الافتراضية نطاقات تجريبية وليست أسعار سوق معتمدة. يمكن لاحقًا
استبدالها بقواعد كل شركة/فرع أو نموذج مدرّب على فواتير إصلاح فعلية.
"""

from dataclasses import dataclass

from app.schemas import DamageType


@dataclass(frozen=True)
class RepairEstimate:
    action_ar: str
    cost_min: float
    cost_max: float
    currency: str = "SAR"
    basis: str = "prototype_rules"


DEFAULT_RANGES = {
    DamageType.SCRATCH: {"action": "تلميع أو معالجة ودهان موضعي حسب عمق الخدش", "low": (200, 500), "medium": (450, 1000), "high": (900, 1800)},
    DamageType.DENT: {"action": "إصلاح الانبعاج ودهان القطعة عند الحاجة", "low": (300, 700), "medium": (650, 1500), "high": (1400, 3500)},
    DamageType.CRACK: {"action": "إصلاح متخصص أو استبدال القطعة بعد المعاينة", "low": (500, 1200), "medium": (1100, 2600), "high": (2400, 6000)},
    DamageType.GLASS_SHATTER: {"action": "استبدال الزجاج وفحص الحساسات أو المعايرة إن وجدت", "low": (500, 1200), "medium": (1000, 2500), "high": (2200, 5000)},
    DamageType.LAMP_BROKEN: {"action": "استبدال وحدة الإضاءة وفحص التوصيلات", "low": (450, 1200), "medium": (1000, 2800), "high": (2500, 6500)},
    DamageType.FLAT_TIRE: {"action": "فحص الإطار وإصلاحه أو استبداله بحسب موضع التلف", "low": (100, 350), "medium": (300, 900), "high": (800, 2000)},
}


def estimate_repair(damage_type: DamageType, severity: str | None) -> RepairEstimate:
    rule = DEFAULT_RANGES.get(damage_type)
    level = severity if severity in {"low", "medium", "high"} else "medium"
    if not rule:
        return RepairEstimate(
            action_ar="معاينة فنية لتحديد أسلوب الإصلاح المناسب",
            cost_min=0, cost_max=0, basis="manual_review_required",
        )
    low, high = rule[level]
    return RepairEstimate(action_ar=rule["action"], cost_min=low, cost_max=high)

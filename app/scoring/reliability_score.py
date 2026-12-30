"""
مؤشر موثوقية المعاينة (Reliability Score) — يختلف عن "درجة الحالة"
(damage score): درجة الحالة تقيس حالة السيارة نفسها، بينما هذا المؤشر
يقيس مدى إمكانية الوثوق بنتيجة *هذه المعاينة تحديدًا*.

المعادلة:

    Reliability = 100 × (0.40 × تغطية_الزوايا
                        + 0.30 × نسبة_نجاح_فحص_الجودة
                        + 0.30 × ثقة_النظام_الإجمالية)

- تغطية_الزوايا: عدد الزوايا المطلوبة المكتملة ÷ عددها المعرّف في الإعدادات
- نسبة_نجاح_فحص_الجودة: عدد الصور المقبولة (accepted=true) ÷ إجمالي الصور المرفوعة
- ثقة_النظام_الإجمالية: overall_confidence من aggregate_findings

الوزن الأكبر على تغطية الزوايا لأن معاينة ناقصة الزوايا لا يمكن الوثوق
بنتيجتها مهما كانت ثقة الكشف عالية على الزوايا المتوفرة.
"""

from app.config import REQUIRED_ANGLES


def compute_reliability_score(
    angles_captured: list[str],
    photos_quality_flags: list[bool],
    overall_confidence: float,
) -> float:
    total_required = len(REQUIRED_ANGLES)
    angle_coverage = len(set(angles_captured) & {a.value for a in REQUIRED_ANGLES}) / total_required

    if photos_quality_flags:
        quality_pass_rate = sum(1 for q in photos_quality_flags if q) / len(photos_quality_flags)
    else:
        quality_pass_rate = 0.0

    reliability = 100.0 * (
        0.40 * angle_coverage +
        0.30 * quality_pass_rate +
        0.30 * overall_confidence
    )
    return round(min(100.0, max(0.0, reliability)), 1)

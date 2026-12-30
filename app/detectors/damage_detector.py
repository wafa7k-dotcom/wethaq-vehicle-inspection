"""
واجهة كشف الأضرار العامة (خدوش، انبعاج، صدأ...) + دمج نتائج كل الكاشفات.

هذا الملف "plug-in point": واجهة مجردة (Protocol) لأي نموذج كشف أضرار.
**تحديث:** أول نسخة فعلية مدرَّبة صارت جاهزة (`TrainedYoloDamageModel`
في `trained_damage_model.py`) - مدرَّبة على 62 صورة فقط من مجموعة
بيانات صغيرة مفتوحة الترخيص، وليست بديلاً عن تدريب حقيقي على بيانات
CarDD أو بيانات شريك ميداني (راجعي docstring ذلك الملف للتفاصيل
والحدود الكاملة). `get_active_damage_model()` أدناه تختار النموذج
المدرَّب تلقائيًا إن وُجد ملف الوزن، وتتراجع لـ StubDamageModel لو غاب.

الدمج (aggregation) هنا يجمع بين:
  1. نتائج نموذج الكشف العام (خدوش/انبعاج/صدأ) - إذا متوفر
  2. نتائج كاشف اختلاف اللون (color_mismatch)
  3. نتائج كاشف عدم تطابق الفجوات (panel_gap)
وينتج تقرير موحد بثقة إجمالية.
"""

from typing import Protocol

import numpy as np

from app.config import THRESHOLDS
from app.schemas import Finding


class DamageModel(Protocol):
    """
    أي نموذج كشف أضرار عام لازم يطبق هذي الواجهة. لاحقًا يمكن ربطها بـ
    YOLOv8 مدرّب على داتاست أضرار سيارات، أو خدمة سحابية جاهزة.
    """

    def predict(self, image_rgb: np.ndarray, panel: str) -> list[Finding]:
        ...


class StubDamageModel:
    """
    نموذج placeholder إلى حين توفر بيانات تدريب حقيقية من مركز الفحص.
    يرجّع قائمة فارغة دائمًا - موجود فقط عشان الـ pipeline يشتغل كامل
    من طرف لطرف قبل ربط الموديل الحقيقي.
    """

    def predict(self, image_rgb: np.ndarray, panel: str) -> list[Finding]:
        return []


_active_model_cache = None


def get_active_damage_model() -> DamageModel:
    """
    ترجّع النموذج المدرَّب فعليًا (TrainedYoloDamageModel) لو ملف الوزن
    موجود، وإلا تتراجع تلقائيًا لـ StubDamageModel بدون أي كسر بالتشغيل.
    """
    global _active_model_cache
    if _active_model_cache is not None:
        return _active_model_cache

    try:
        from app.detectors.trained_damage_model import TrainedYoloDamageModel
        _active_model_cache = TrainedYoloDamageModel()
    except FileNotFoundError:
        _active_model_cache = StubDamageModel()

    return _active_model_cache


def aggregate_findings(all_findings: list[Finding]) -> tuple[list[Finding], float]:
    """
    يفلتر الكشوفات تحت الحد الأدنى للثقة، ويحسب ثقة إجمالية للتقرير.
    الثقة الإجمالية = متوسط مرجّح يعطي وزن أكبر للكشوفات عالية الثقة
    (عشان كشف واحد قوي ما يضيع وسط كشوفات ضعيفة كثيرة).
    """
    reportable = [
        f for f in all_findings
        if f.confidence >= THRESHOLDS["min_confidence_to_report"]
    ]

    if not reportable:
        return [], 1.0  # ما فيه كشوفات = ثقة عالية إن السيارة سليمة (بحدود ما تم فحصه)

    weights = np.array([f.confidence for f in reportable])
    overall = float(np.average(weights, weights=weights))
    return reportable, round(overall, 2)


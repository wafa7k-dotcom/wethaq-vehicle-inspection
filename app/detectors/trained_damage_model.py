"""
نموذج كشف أضرار حقيقي مدرَّب (YOLOv8n) على بيانات CarDD الحقيقية -
يميّز 6 أنواع ضرر فعلية، مو نموذج إثبات مفهوم بس.

## على أي بيانات دُرِّب؟
1,408 صورة (نصف مجموعة التدريب الرسمية لـ CarDD) + التحقق على مجموعة
CarDD val الكاملة، بست فئات دقيقة: dent, scratch, crack, glass shatter,
lamp broken, tire flat. دُرِّب محليًا على جهاز المؤسِّسة (CPU فقط -
Intel i7 بدون GPU) لمدة ~3.5 ساعة، توقف عند epoch 40 من أصل 60
المخطَّطة (انقطاع غير مقصود بالجلسة)، لكن الأوزان المحفوظة عند تلك
النقطة (`best.pt`) تعكس تحسّنًا مضطردًا وواضحًا بكل المقاييس.

هذي مرحلة انتقالية بين إثبات المفهوم الأول (77 صورة من مصدر بديل) وبين
التدريب الكامل على مجموعة CarDD الرسمية (4,000 صورة) اللي لسا بانتظار
رد فريق البحث على طلب الترخيص المُرسَل.

## ما مستوى الأداء الفعلي؟
على بيانات تحقق CarDD الرسمية (عند إيقاف التدريب - epoch 40):
    Precision  = 0.60
    Recall     = 0.62   (يكتشف أغلب حالات الضرر الفعلية)
    mAP50      = 0.62
    mAP50-95   = 0.49

مقارنة بالنسخة السابقة (77 صورة، فئة واحدة فقط):
    Recall تضاعف تقريبًا (0.31 → 0.62)
    mAP50 تضاعف تقريبًا (0.35 → 0.62)

هذا تحسّن جوهري لا هامشي - دليل واضح على أن حجم وجودة بيانات التدريب
هما العامل الحاسم، ويعزّز الثقة بأن التدريب على مجموعة CarDD الكاملة
(الضعف تقريبًا من حجم البيانات الحالي) سيرفع الأداء أكثر. **يبقى هذا
تحت الاعتماد المؤسسي الكامل** - لسا يحتاج تقييمًا أوسع (المجموعة
الكاملة، تدريب لعدد الـ epochs الكامل، ومعايرة على بيانات شريك فعلي)
قبل استخدامه كأساس وحيد لقرار تجاري.

## خطوة التالية
1. لما يوصل رد فريق CarDD بالترخيص الكامل: التدريب على المجموعة كاملة
   (4,000 صورة) بدل نصفها، وإكمال الـ 60 epoch كاملة (أو أكثر).
2. لما تتوفر بيانات شريك ميداني حقيقي: معايرة النموذج على صور فعلية
   من سياق الاستخدام (مراكز فحص، زوايا تصوير، إضاءة محلية).
3. استبدال MODEL_PATH أدناه بمسار الوزن الجديد - بقية الكود لا يتغيّر،
   بفضل قراءة أسماء الفئات ديناميكيًا من الموديل نفسه (راجعي القسم التالي).

## دعم متعدد الفئات (تلقائي)
الكود يقرأ أسماء الفئات من الموديل نفسه (`model.names`) بدل افتراض عدد
ثابت - فأي موديل ترجعينه لاحقًا (نفس الفئات الست أو مجموعة مختلفة)
يتكامل تلقائيًا بدون أي تعديل إضافي بالكود. أي اسم فئة غير معروف
يُصنَّف `DamageType.UNKNOWN` بدل ما يكسر التشغيل.
"""

from pathlib import Path

import numpy as np

from app.schemas import BoundingBox, DamageType, Finding

MODEL_PATH = Path(__file__).parent.parent / "models" / "damage_yolov8n_v1.pt"

# ثقة دنيا للعرض - أقل من هذا نتجاهل الصندوق تمامًا (ضوضاء على الأغلب)
MIN_CONFIDENCE = 0.15

# تطابق أسماء فئات YOLO (كما تُخزَّن داخل الموديل نفسه) مع DamageType.
# يغطي كل من: النموذج الحالي أحادي الفئة، وفئات CarDD الست الرسمية.
CLASS_NAME_TO_DAMAGE_TYPE = {
    "damage": DamageType.UNKNOWN,
    "dent": DamageType.DENT,
    "scratch": DamageType.SCRATCH,
    "crack": DamageType.CRACK,
    "glass shatter": DamageType.GLASS_SHATTER,
    "glass_shatter": DamageType.GLASS_SHATTER,
    "lamp broken": DamageType.LAMP_BROKEN,
    "lamp_broken": DamageType.LAMP_BROKEN,
    "tire flat": DamageType.FLAT_TIRE,
    "flat tire": DamageType.FLAT_TIRE,
    "flat_tire": DamageType.FLAT_TIRE,
}

_model_cache = None


def _load_model():
    global _model_cache
    if _model_cache is None:
        from ultralytics import YOLO
        _model_cache = YOLO(str(MODEL_PATH))
    return _model_cache


class TrainedYoloDamageModel:
    """
    تطبيق فعلي لواجهة DamageModel - يشغّل نموذج YOLOv8n مدرَّب فعليًا.
    كل كشف يُعلَّم دائمًا بأنه يتطلب مراجعة بشرية (requires_human_review)
    بغض النظر عن الثقة، لأن حجم بيانات التدريب لا يبرر ثقة كاملة.
    """

    def __init__(self):
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"ملف الوزن غير موجود: {MODEL_PATH} - "
                "هل نسيتِ تضمين app/models/damage_yolov8n_v1.pt بالنشر؟"
            )

    def predict(self, image_rgb: np.ndarray, panel: str) -> list[Finding]:
        # ⚠️ الموديل دُرِّب على صور OpenCV (ترتيب قنوات BGR)، بينما بقية
        # الكاشفات بالمشروع تتفق على تمرير RGB - لازم نعيد الترتيب هنا
        # وإلا تنخفض الثقة فعليًا (لاحظنا هذا بالاختبار: نفس الصورة أعطت
        # 0.43 بترتيب BGR الصحيح مقابل 0.28 فقط بـ RGB الخاطئ).
        import cv2
        image_bgr = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2BGR)

        model = _load_model()
        results = model.predict(image_bgr, conf=MIN_CONFIDENCE, verbose=False)

        findings: list[Finding] = []
        for r in results:
            for box in r.boxes:
                conf = float(box.conf[0])
                cls_id = int(box.cls[0])
                class_name = model.names.get(cls_id, "").strip().lower()
                damage_type = CLASS_NAME_TO_DAMAGE_TYPE.get(class_name, DamageType.UNKNOWN)

                x0, y0, x1, y1 = [float(v) for v in box.xyxy[0]]
                w, h = x1 - x0, y1 - y0

                damage_label = class_name if class_name in CLASS_NAME_TO_DAMAGE_TYPE else "ضرر"
                image_h, image_w = image_bgr.shape[:2]
                area_ratio = (w * h) / max(1.0, float(image_w * image_h))
                severity = "low" if area_ratio < 0.025 else ("medium" if area_ratio < 0.10 else "high")
                if damage_type in {DamageType.GLASS_SHATTER, DamageType.LAMP_BROKEN} and severity == "low":
                    severity = "medium"
                findings.append(Finding(
                    panel=panel,
                    damage_type=damage_type,
                    confidence=round(conf, 2),
                    bbox=BoundingBox(x=x0, y=y0, width=w, height=h),
                    severity=severity,
                    detail=f"اشتباه {damage_label} بثقة {conf:.0%} من نموذج مدرَّب أولي "
                           f"(بيانات تدريب محدودة - يتطلب مراجعة بشرية دائمًا)",
                    requires_human_review=True,
                ))

        return findings

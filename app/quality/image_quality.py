"""
بوابة جودة الصورة — تُطبّق على أي صورة سواء دخلت عبر "تصوير مباشر
بالكاميرا" أو "رفع من الاستديو/المعرض"، لأن مصدر الصورة لا يضمن جودتها.

الشروط المفحوصة:
1. الوضوح (Blur) — عبر تباين لابلاسيان (Laplacian variance). صورة
   مهزوزة/غير مركّزة تعطي قيمة منخفضة.
2. الإضاءة (Exposure) — متوسط السطوع؛ نرفض الصور المعتمة جدًا أو
   المحروقة (overexposed) لأنها تخفي تفاصيل الضرر الحقيقية.
3. الدقة (Resolution) — حد أدنى بالبكسل حتى يقدر كاشف الأضرار يرى
   التفاصيل الدقيقة (خدش رفيع، فرق لون طفيف).
4. نسبة السيارة داخل الإطار (Framing) — نتأكد إن السيارة تشغل مساحة
   كافية من الصورة (مو بعيدة جدًا) باستخدام نفس دالة عزل الخلفية.

كل شرط يرجّع (pass/fail, قيمة مقاسة, رسالة للمستخدم) — بحيث تطبيق
الجوال/الويب يقدر يعرض للمستخدم بالضبط شنو المشكلة ("الصورة مهزوزة،
صوّر مرة ثانية" مثلاً) بدل رفض عام غامض.
"""

from dataclasses import dataclass, field

import cv2
import numpy as np

from app.vision.image_pipeline import estimate_vehicle_bbox

# عتبات قابلة للمعايرة لاحقًا حسب تجربة الاستخدام الفعلي
QUALITY_THRESHOLDS = {
    "min_laplacian_variance": 80.0,     # أقل من هذا = صورة مهزوزة/غير مركزة
    "min_brightness": 40.0,             # 0-255، أقل من هذا = معتمة جدًا
    "max_brightness": 220.0,            # أعلى من هذا = محروقة (overexposed)
    "min_width_px": 1024,
    "min_height_px": 768,
    "min_vehicle_frame_ratio": 0.15,    # نسبة مساحة السيارة من مساحة الصورة
}

# وصف قابل للعرض في الواجهة؛ مصدر الحقيقة يبقى هنا حتى لا تختلف
# الأرقام بين الـ Backend والـ Frontend.
def get_quality_criteria_ar() -> list[dict]:
    return [
        {
            "key": "resolution", "label": "دقة الصورة", "weight": 20,
            "rule": f"الحد الأدنى {QUALITY_THRESHOLDS['min_width_px']}×{QUALITY_THRESHOLDS['min_height_px']} بكسل",
            "why": "حتى تظهر الخدوش والتفاصيل الصغيرة بوضوح للنموذج."
        },
        {
            "key": "blur", "label": "الوضوح والثبات", "weight": 35,
            "rule": f"Laplacian variance ≥ {QUALITY_THRESHOLDS['min_laplacian_variance']:.0f}",
            "why": "القيمة المنخفضة تعني غالبًا أن الصورة مهزوزة أو خارج التركيز."
        },
        {
            "key": "brightness", "label": "الإضاءة", "weight": 25,
            "rule": f"متوسط السطوع بين {QUALITY_THRESHOLDS['min_brightness']:.0f} و{QUALITY_THRESHOLDS['max_brightness']:.0f} من 255",
            "why": "الصورة شديدة الظلام أو شديدة السطوع قد تخفي الضرر الحقيقي."
        },
        {
            "key": "framing", "label": "حجم السيارة داخل الإطار", "weight": 20,
            "rule": f"السيارة تشغل ≥ {QUALITY_THRESHOLDS['min_vehicle_frame_ratio']*100:.0f}% من مساحة الصورة",
            "why": "لمنع الصور البعيدة جدًا أو التي لا تُظهر المركبة بحجم كافٍ."
        },
    ]


@dataclass
class QualityCheckItem:
    name: str
    passed: bool
    value: float
    message_ar: str
    score: int = 0


@dataclass
class QualityReport:
    accepted: bool
    score: int = 0
    checks: list[QualityCheckItem] = field(default_factory=list)

    @property
    def failed_checks(self) -> list[QualityCheckItem]:
        return [c for c in self.checks if not c.passed]


def _check_blur(gray: np.ndarray) -> QualityCheckItem:
    variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    passed = variance >= QUALITY_THRESHOLDS["min_laplacian_variance"]
    msg = (
        "الصورة واضحة." if passed else
        "الصورة تبدو مهزوزة أو غير مركّزة — يرجى إعادة التصوير مع تثبيت الكاميرا."
    )
    threshold = QUALITY_THRESHOLDS["min_laplacian_variance"]
    if variance < threshold:
        score = round(70 * max(0.0, variance) / threshold)
    else:
        score = round(70 + 30 * min((variance - threshold) / (threshold * 3), 1.0))
    return QualityCheckItem("blur", passed, round(variance, 1), msg, int(max(0, min(100, score))))


def _check_brightness(gray: np.ndarray) -> QualityCheckItem:
    brightness = float(np.mean(gray))
    too_dark = brightness < QUALITY_THRESHOLDS["min_brightness"]
    too_bright = brightness > QUALITY_THRESHOLDS["max_brightness"]
    passed = not (too_dark or too_bright)

    if too_dark:
        msg = "الإضاءة ضعيفة جدًا — يرجى التصوير في مكان أكثر إضاءة."
    elif too_bright:
        msg = "الإضاءة قوية جدًا (انعكاس/حرق ضوئي) — يرجى تجنب الإضاءة المباشرة الحادة."
    else:
        msg = "الإضاءة مناسبة."

    # 130 تقريبًا منتصف مجال الإضاءة المقبول. حدود القبول = 70/100،
    # والقيمة الأقرب للمنتصف تحصل على درجة أعلى.
    ideal = (QUALITY_THRESHOLDS["min_brightness"] + QUALITY_THRESHOLDS["max_brightness"]) / 2
    if brightness <= ideal:
        low = QUALITY_THRESHOLDS["min_brightness"]
        if brightness < low:
            score = 70 * max(0.0, brightness) / low
        else:
            score = 70 + 30 * (brightness - low) / (ideal - low)
    else:
        high = QUALITY_THRESHOLDS["max_brightness"]
        if brightness > high:
            score = 70 * max(0.0, (255.0 - brightness) / (255.0 - high))
        else:
            score = 70 + 30 * (high - brightness) / (high - ideal)
    return QualityCheckItem("brightness", passed, round(brightness, 1), msg, int(max(0, min(100, round(score)))))


def _check_resolution(image_rgb: np.ndarray) -> QualityCheckItem:
    h, w = image_rgb.shape[:2]
    passed = w >= QUALITY_THRESHOLDS["min_width_px"] and h >= QUALITY_THRESHOLDS["min_height_px"]
    msg = (
        f"الدقة كافية ({w}x{h})." if passed else
        f"دقة الصورة منخفضة ({w}x{h}) — الحد الأدنى المطلوب "
        f"{QUALITY_THRESHOLDS['min_width_px']}x{QUALITY_THRESHOLDS['min_height_px']}."
    )
    min_w = QUALITY_THRESHOLDS["min_width_px"]
    min_h = QUALITY_THRESHOLDS["min_height_px"]
    ratio = min(w / min_w, h / min_h)
    if ratio < 1.0:
        score = round(70 * max(0.0, ratio))
    else:
        score = round(70 + 30 * min((ratio - 1.0) / 0.5, 1.0))
    return QualityCheckItem("resolution", passed, float(w * h), msg, int(max(0, min(100, score))))


def _check_framing(image_rgb: np.ndarray) -> QualityCheckItem:
    bbox = estimate_vehicle_bbox(image_rgb)
    _, _, bw, bh = bbox
    img_area = image_rgb.shape[0] * image_rgb.shape[1]
    ratio = (bw * bh) / img_area if img_area else 0.0
    passed = ratio >= QUALITY_THRESHOLDS["min_vehicle_frame_ratio"]
    msg = (
        "السيارة تشغل مساحة كافية من الصورة." if passed else
        "السيارة بعيدة جدًا عن الكاميرا أو خارج الإطار — اقتربي أكثر وتأكدي إن السيارة كاملة بالصورة."
    )
    threshold = QUALITY_THRESHOLDS["min_vehicle_frame_ratio"]
    if ratio < threshold:
        score = round(70 * max(0.0, ratio) / threshold)
    else:
        # من 15% إلى 45% ترتفع الدرجة من 70 إلى 100.
        score = round(70 + 30 * min((ratio - threshold) / 0.30, 1.0))
    return QualityCheckItem("framing", passed, round(ratio, 2), msg, int(max(0, min(100, score))))


def run_quality_gate(image_rgb: np.ndarray) -> QualityReport:
    """يشغّل كل فحوصات الجودة على صورة واحدة ويرجّع تقرير شامل."""
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)

    checks = [
        _check_resolution(image_rgb),
        _check_blur(gray),
        _check_brightness(gray),
        _check_framing(image_rgb),
    ]

    accepted = all(c.passed for c in checks)

    # الدرجة الكلية من 100. الوضوح أهم لأن الضرر السطحي يعتمد على تفاصيل
    # الصورة، ثم الإضاءة، ثم الدقة وحجم السيارة داخل الإطار. القبول نفسه
    # يظل مشروطًا باجتياز جميع الشروط الإلزامية، حتى لو كان المتوسط مرتفعًا.
    weights = {"blur": 0.35, "brightness": 0.25, "resolution": 0.20, "framing": 0.20}
    score = round(sum(c.score * weights.get(c.name, 0.0) for c in checks))
    return QualityReport(accepted=accepted, score=int(max(0, min(100, score))), checks=checks)

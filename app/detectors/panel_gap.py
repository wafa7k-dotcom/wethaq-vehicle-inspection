"""
كاشف عدم تطابق الفجوات بين الألواح (Panel Gap Mismatch).

الفكرة الفنية:
1. لكل زوج ألواح متجاورة، نحدد خط الفصل بينهما (seam line) من صورة
   الزاوية 45 درجة (أفضل زاوية لرؤية الفجوة بوضوح).
2. نقيس عرض الفجوة بالبكسل عند عدة نقاط على طول الخط باستخدام كشف
   الحواف (Canny) + تحليل profile عمودي على الخط.
3. نحول القياس من بكسل إلى مليمتر تقريبي باستخدام مرجع معايرة معروف
   الحجم داخل الصورة (مثال: قطر الإطار أو لوحة الرقم - كلاهما أبعاد قياسية).
4. نقارن انتظام عرض الفجوة عبر طولها - فجوة سليمة تكون شبه ثابتة العرض،
   بينما لوح مُركّب بشكل خاطئ يعطي فجوة متفاوتة (ضيقة من جهة وواسعة من
   جهة أخرى) وهذا بالضبط ما يكشفه فاحص السيارات بخبرته.

هذا الكاشف تحديدًا هو ما يميّز "وِثاق" عن أي أداة كشف أضرار عامة، لأنه
يحاكي "فراسة الفاحص" المذكورة: عدم تطابق الألواح مو بالضرورة خدش أو صدمة
ظاهرة، لكنه مؤشر قوي على حادث سابق أو إصلاح غير احترافي.
"""

from dataclasses import dataclass

import cv2
import numpy as np

from app.config import THRESHOLDS
from app.schemas import DamageType, Finding


# مرجع معايرة قياسي: عرض لوحة الترقيم السعودية الخلفية (سم) - يُستخدم
# لتحويل البكسل إلى مليمتر عند توفر اللوحة في الصورة
PLATE_WIDTH_MM = 320.0


@dataclass
class GapMeasurement:
    seam_id: str          # مثال: "hood_front_bumper"
    widths_mm: list[float]
    mean_mm: float
    std_mm: float          # الانحراف المعياري = مقياس "الانتظام"


def _mm_per_pixel(plate_bbox_width_px: float) -> float:
    if plate_bbox_width_px <= 0:
        raise ValueError("عرض لوحة الترقيم المكتشف غير صالح للمعايرة")
    return PLATE_WIDTH_MM / plate_bbox_width_px


def measure_seam_widths(
    edge_mask: np.ndarray,
    seam_points: list[tuple[int, int]],
    mm_per_pixel: float,
    sample_window: int = 15,
) -> list[float]:
    """
    يقيس عرض الفجوة (بالمليمتر) عند كل نقطة من نقاط خط الفصل المُعطاة،
    بالبحث عن أقرب حافتين متوازيتين حول كل نقطة في edge_mask.
    """
    widths_mm: list[float] = []
    h, w = edge_mask.shape[:2]

    for (px, py) in seam_points:
        y0, y1 = max(0, py - sample_window), min(h, py + sample_window)
        x0, x1 = max(0, px - sample_window), min(w, px + sample_window)
        window = edge_mask[y0:y1, x0:x1]

        edge_pixels = np.column_stack(np.where(window > 0))
        if len(edge_pixels) < 2:
            continue

        # أبعد نقطتين حافة داخل النافذة تقريب لعرض الفجوة المحلي
        dists = np.linalg.norm(edge_pixels[:, None, :] - edge_pixels[None, :, :], axis=-1)
        gap_px = float(dists.max())
        widths_mm.append(gap_px * mm_per_pixel)

    return widths_mm


def detect_edges_for_seam(gray_image: np.ndarray) -> np.ndarray:
    """كشف حواف Canny بعد تنعيم خفيف لتقليل ضوضاء نسيج الطلاء."""
    blurred = cv2.GaussianBlur(gray_image, (5, 5), 0)
    return cv2.Canny(blurred, threshold1=50, threshold2=150)


def check_panel_gap_consistency(measurements: list[GapMeasurement]) -> list[Finding]:
    """
    يحوّل قياسات الفجوات إلى Findings: انحراف معياري عالٍ أو فرق كبير
    عن المتوسط المتوقع = اشتباه سوء تركيب/إصلاح غير احترافي.
    """
    findings: list[Finding] = []

    for m in measurements:
        if m.std_mm >= THRESHOLDS["panel_gap_flag_mm"]:
            confidence = min(0.9, 0.5 + (m.std_mm - THRESHOLDS["panel_gap_flag_mm"]) * 0.1)
            findings.append(Finding(
                panel=m.seam_id,
                damage_type=DamageType.PANEL_GAP_MISMATCH,
                confidence=round(confidence, 2),
                severity="high",
                detail=f"عدم انتظام واضح في الفجوة (انحراف معياري = {m.std_mm:.2f}مم، "
                       f"متوسط = {m.mean_mm:.2f}مم) — اشتباه إصلاح/تركيب غير احترافي",
                requires_human_review=True,
            ))
        elif m.std_mm >= THRESHOLDS["panel_gap_warning_mm"]:
            findings.append(Finding(
                panel=m.seam_id,
                damage_type=DamageType.PANEL_GAP_MISMATCH,
                confidence=round(0.3 + (m.std_mm - THRESHOLDS["panel_gap_warning_mm"]) * 0.1, 2),
                severity="low",
                detail=f"تفاوت طفيف في عرض الفجوة (انحراف = {m.std_mm:.2f}مم) — يستحق نظرة الفاحص",
                requires_human_review=True,
            ))

    return findings

"""
كاشف اختلاف اللون بين الألواح المتجاورة (Paint / Dye-lot Mismatch).

الفكرة الفنية:
1. لكل لوح (panel) نأخذ عينة لون ممثلة (median color) من منطقة "آمنة"
   وسط اللوح (بعيدة عن الحواف والانعكاسات الضوئية).
2. نحول اللون لفضاء CIE LAB (أقرب لإدراك العين البشرية من RGB).
3. نحسب فرق اللون Delta E (CIEDE2000) بين كل لوح وجيرانه المعرّفين
   في PANEL_ADJACENCY.
4. أي فرق يتجاوز العتبة المحددة = اشتباه دهان غير أصلي / لوح مستبدل.

ملاحظة: هذا الكاشف مستقل تمامًا عن نموذج كشف الأضرار (damage_detector)
لأن اختلاف اللون قد يكون طبيعيًا 100% ولا علاقة له بضرر ظاهر - وهذا بالضبط
ما يميزه عن "فحوصات الكمبيوتر" العامة.
"""

from dataclasses import dataclass

import numpy as np
from skimage import color as skcolor

from app.config import PANEL_ADJACENCY, THRESHOLDS
from app.schemas import DamageType, Finding


@dataclass
class PanelColorSample:
    panel: str
    lab_color: np.ndarray  # shape (3,) -> L, a, b


def extract_panel_color(image_rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """
    يستخرج لون ممثل (median) للوح معين من صورة RGB وقناع (mask) يحدد
    منطقة اللوح. استخدام median بدل mean يقلل تأثير الانعكاسات الضوئية
    والظلال الحادة.
    """
    if mask.sum() == 0:
        raise ValueError("قناع اللوح فارغ - تأكدي من segmentation صحيح")

    pixels = image_rgb[mask.astype(bool)].astype(np.float64) / 255.0
    lab_pixels = skcolor.rgb2lab(pixels.reshape(-1, 1, 3)).reshape(-1, 3)
    return np.median(lab_pixels, axis=0)


def delta_e_ciede2000(lab1: np.ndarray, lab2: np.ndarray) -> float:
    """Delta E بمعيار CIEDE2000 - المعيار الصناعي لمطابقة الطلاء في صناعة السيارات."""
    return float(skcolor.deltaE_ciede2000(lab1.reshape(1, 3), lab2.reshape(1, 3))[0])


def check_color_consistency(panel_samples: dict[str, np.ndarray]) -> list[Finding]:
    """
    يقارن كل لوح متوفر بجيرانه المتوفرين ويرجّع Findings لأي فرق لون
    يتجاوز عتبة التنبيه.

    panel_samples: dict مثل {"hood": lab_array, "front_bumper": lab_array, ...}
    """
    findings: list[Finding] = []
    checked_pairs: set[tuple[str, str]] = set()

    for panel, neighbors in PANEL_ADJACENCY.items():
        if panel not in panel_samples:
            continue
        for neighbor in neighbors:
            if neighbor not in panel_samples:
                continue
            pair_key = tuple(sorted([panel, neighbor]))
            if pair_key in checked_pairs:
                continue
            checked_pairs.add(pair_key)

            de = delta_e_ciede2000(panel_samples[panel], panel_samples[neighbor])

            if de >= THRESHOLDS["color_delta_e_flag"]:
                confidence = min(0.95, 0.5 + (de - THRESHOLDS["color_delta_e_flag"]) * 0.08)
                findings.append(Finding(
                    panel=f"{panel}/{neighbor}",
                    damage_type=DamageType.PAINT_MISMATCH,
                    confidence=round(confidence, 2),
                    severity="high",
                    detail=f"فرق لون Delta E = {de:.2f} بين {panel} و {neighbor} "
                           f"(العتبة: {THRESHOLDS['color_delta_e_flag']}) — اشتباه دهان/لوح مستبدل",
                    requires_human_review=de < THRESHOLDS["color_delta_e_flag"] + 1.5,
                ))
            elif de >= THRESHOLDS["color_delta_e_warning"]:
                findings.append(Finding(
                    panel=f"{panel}/{neighbor}",
                    damage_type=DamageType.PAINT_MISMATCH,
                    confidence=round(0.3 + (de - THRESHOLDS["color_delta_e_warning"]) * 0.1, 2),
                    severity="low",
                    detail=f"فرق لون طفيف Delta E = {de:.2f} بين {panel} و {neighbor} — يحتاج مراجعة بشرية",
                    requires_human_review=True,
                ))

    return findings

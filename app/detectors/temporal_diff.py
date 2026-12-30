"""
كاشف الفرق الزمني بين صورتين لنفس الزاوية (معاينة أولية ↔ تسليم).

هذا هو التطبيق التقني الحقيقي المطلوب لموضوع "لون مختلف ولا ألواح مو
متطابقة" ضمن شاشة "مقارنة الحالة" تحديدًا: بدل مقارنة لوحين متجاورين
داخل نفس الصورة (يحتاج زاوية 45° ما نصوّرها بالتدفق الحالي)، نقارن
*نفس الزاوية* بين وقتين مختلفين - وهذا فعليًا أدق لغرض "مقارنة الحالة"
لأنه يكشف أي تغيّر طرأ بين فحصين للمركبة مباشرة، بغض النظر عن الطلاء
الأصلي للسيارة (الذي قد يكون غير متجانس من المصنع أصلاً).

المنهجية (بدون حاجة لبيانات تدريب):
1. نقسّم كل صورة لشبكة 6×6 خلايا.
2. **فرق اللون**: نقارن متوسط لون كل خلية (LAB) بين الصورتين عبر
   Delta E (CIEDE2000) - فرق كبير = طلاء مختلف/قطعة مستبدلة.
3. **فرق البنية/الفجوة**: نقارن طاقة الحواف (|Laplacian|) لكل خلية بين
   الصورتين - فرق كبير = تغيّر في محاذاة لوح أو ظهور فجوة/انفصال لم يكن
   موجودًا بالمعاينة الأولى.
4. كلا الفحصين self-normalized إحصائيًا (z-score) بدل عتبات مطلقة، حتى
   يبقيان صالحين رغم اختلاف الإضاءة الطبيعي بين وقتي التصوير.

⚠️ يفترض أن الصورتين مؤطّرتان بنفس الطريقة تقريبًا (نفس الزاوية
والمسافة) بسبب إرشادات "التصوير الحي الموجّه" - أي انحراف كبير بالتأطير
بين الجلستين يرفع نسبة الإنذارات الكاذبة، ولهذا يُوسم كل كشف هنا بأنه
يتطلب مراجعة بشرية دائمًا.
"""

import cv2
import numpy as np
from skimage import color as skcolor

from app.schemas import BoundingBox, DamageType, Finding

GRID_SIZE = 6
COLOR_Z_THRESHOLD = 2.2
STRUCTURE_Z_THRESHOLD = 2.2


def _cell_slices(h: int, w: int, grid: int = GRID_SIZE):
    ch, cw = h // grid, w // grid
    for i in range(grid):
        for j in range(grid):
            yield i, j, slice(i * ch, (i + 1) * ch), slice(j * cw, (j + 1) * cw), ch, cw


def compare_angle_photos(before_rgb: np.ndarray, after_rgb: np.ndarray, angle_key: str) -> list[Finding]:
    if before_rgb.shape[:2] != after_rgb.shape[:2]:
        after_rgb = cv2.resize(after_rgb, (before_rgb.shape[1], before_rgb.shape[0]))

    h, w = before_rgb.shape[:2]

    before_lab = skcolor.rgb2lab(before_rgb.astype(np.float64) / 255.0)
    after_lab = skcolor.rgb2lab(after_rgb.astype(np.float64) / 255.0)

    before_gray = cv2.cvtColor(before_rgb, cv2.COLOR_RGB2GRAY)
    after_gray = cv2.cvtColor(after_rgb, cv2.COLOR_RGB2GRAY)
    before_edges = np.abs(cv2.Laplacian(before_gray, cv2.CV_64F))
    after_edges = np.abs(cv2.Laplacian(after_gray, cv2.CV_64F))

    color_deltas = np.zeros((GRID_SIZE, GRID_SIZE))
    structure_deltas = np.zeros((GRID_SIZE, GRID_SIZE))
    cells = list(_cell_slices(h, w))

    for i, j, ys, xs, ch, cw in cells:
        before_cell_lab = before_lab[ys, xs].reshape(-1, 3).mean(axis=0)
        after_cell_lab = after_lab[ys, xs].reshape(-1, 3).mean(axis=0)
        color_deltas[i, j] = skcolor.deltaE_ciede2000(
            before_cell_lab.reshape(1, 3), after_cell_lab.reshape(1, 3)
        )[0]

        structure_deltas[i, j] = abs(after_edges[ys, xs].mean() - before_edges[ys, xs].mean())

    findings: list[Finding] = []

    def _flag(deltas: np.ndarray, damage_type: DamageType, label: str):
        mu, sigma = deltas.mean(), deltas.std()
        if sigma < 1e-6:
            return
        z_scores = (deltas - mu) / sigma
        threshold = COLOR_Z_THRESHOLD if damage_type == DamageType.PAINT_MISMATCH else STRUCTURE_Z_THRESHOLD

        for i, j, _, _, ch, cw in cells:
            z = z_scores[i, j]
            if z >= threshold:
                confidence = min(0.7, 0.3 + (z - threshold) * 0.08)  # سقف متحفظ - كاشف heuristic
                severity = "medium" if z < threshold + 1.5 else "high"
                findings.append(Finding(
                    panel=f"{angle_key}_cell_{i}_{j}",
                    damage_type=damage_type,
                    confidence=round(confidence, 2),
                    bbox=BoundingBox(x=j * cw, y=i * ch, width=cw, height=ch),
                    severity=severity,
                    detail=f"{label} بين المعاينة الأولى والتسليم في نفس زاوية "
                           f"'{angle_key}' (z={z:.1f}) — يتطلب مراجعة بشرية",
                    requires_human_review=True,
                ))

    _flag(color_deltas, DamageType.PAINT_MISMATCH, "فرق لون ملحوظ")
    _flag(structure_deltas, DamageType.PANEL_GAP_MISMATCH, "فرق بنية/محاذاة ملحوظ")

    return findings

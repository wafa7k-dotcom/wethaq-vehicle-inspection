"""
كاشف اشتباه سطحي بسيط (heuristic) لصورة "موضع الضرر" تحديدًا.

⚠️ هذا **ليس نموذج تعلّم آلي مدرّب** — هو قاعدة إحصائية بسيطة self-
normalized (يقارن الصورة بنفسها، بدون عتبات خارجية ثابتة):

1. نحسب خريطة طاقة الحواف (|Laplacian|) لكامل الصورة.
2. نقسّم الصورة لشبكة خلايا 8×8 ونحسب متوسط طاقة الحواف بكل خلية.
3. أي خلية تتجاوز طاقتها (متوسط الصورة + 2×الانحراف المعياري) تُعتبر
   "منطقة شاذة" مرشّحة — لأن أسطح السيارة السليمة عادة ناعمة نسبيًا
   مقارنة بخدش/صدأ/كسر حاد.
4. الثقة تُحسب من *قوة* الشذوذ الإحصائي (z-score) لا من قيمة مطلقة،
   فتبقى صالحة بغض النظر عن الإضاءة أو نوع الكاميرا.

هذا كافٍ لإعطاء إشارة أولية أثناء العرض التوضيحي، لكنه **يجب أن يُستبدل
بموديل مدرّب فعليًا** بمجرد توفر بيانات حقيقية من مركز الفحص (نفس نقطة
النقاش المذكورة في StubDamageModel).
"""

import cv2
import numpy as np

from app.schemas import BoundingBox, DamageType, Finding

GRID_SIZE = 8
Z_SCORE_THRESHOLD = 2.0


def detect_surface_anomaly(image_rgb: np.ndarray, panel: str = "damage_spot") -> list[Finding]:
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    edge_energy = np.abs(cv2.Laplacian(gray, cv2.CV_64F))

    h, w = edge_energy.shape
    cell_h, cell_w = h // GRID_SIZE, w // GRID_SIZE
    if cell_h == 0 or cell_w == 0:
        return []

    cell_means = np.zeros((GRID_SIZE, GRID_SIZE))
    for i in range(GRID_SIZE):
        for j in range(GRID_SIZE):
            cell = edge_energy[i * cell_h:(i + 1) * cell_h, j * cell_w:(j + 1) * cell_w]
            cell_means[i, j] = cell.mean() if cell.size else 0.0

    mu, sigma = cell_means.mean(), cell_means.std()
    if sigma < 1e-6:
        return []  # صورة شبه مسطحة تمامًا (نادر) - لا يوجد أساس للمقارنة

    z_scores = (cell_means - mu) / sigma
    findings: list[Finding] = []

    max_i, max_j = np.unravel_index(np.argmax(z_scores), z_scores.shape)
    max_z = z_scores[max_i, max_j]

    if max_z >= Z_SCORE_THRESHOLD:
        confidence = min(0.75, 0.35 + (max_z - Z_SCORE_THRESHOLD) * 0.08)  # سقف متحفظ لأنه heuristic
        findings.append(Finding(
            panel=panel,
            damage_type=DamageType.UNKNOWN,
            confidence=round(confidence, 2),
            bbox=BoundingBox(
                x=max_j * cell_w, y=max_i * cell_h, width=cell_w, height=cell_h,
            ),
            severity="low" if max_z < 3.0 else "medium",
            detail=f"منطقة نشاط حواف شاذة إحصائيًا (z={max_z:.1f}) — اشتباه أولي غير مؤكد، "
                   f"يتطلب مراجعة بشرية إلزامية (كاشف قاعدي وليس نموذج مدرّب)",
            requires_human_review=True,
        ))

    return findings

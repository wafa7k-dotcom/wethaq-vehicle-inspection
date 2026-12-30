"""
خط الأنابيب من "صورة خام" إلى "بيانات قابلة للتحليل" (panel masks, seam points).

هذا هو الجزء اللي كان مفقود بين الصورة والكاشفات (color_mismatch,
panel_gap) — لأنهم يستقبلون قناع/عينة لون جاهزة، مو صورة خام.

الفكرة (بدون بيانات تدريب، لأنه ما نمتلكها بعد):
1. عزل السيارة عن الخلفية (vehicle bbox) — يشتغل جيدًا إذا التصوير
   على خلفية موحدة نسبيًا (استوديو/ساحة فحص بخلفية بسيطة) وهذا شائع
   في مراكز الفحص لأنه يسهّل عليهم هم كذلك الفحص البصري.
2. تقدير مناطق الألواح كنسب هندسية من صندوق السيارة (bbox) لكل زاوية
   تصوير ثابتة — هذا تقريب هندسي وليس segmentation ذكي، لكنه يعطي
   نتيجة مفيدة فورًا بدون داتا، ويكون نقطة انطلاق تُستبدل لاحقًا
   بموديل segmentation حقيقي (مثل موديل car-parts-segmentation).
3. من مناطق الألواح المتجاورة: نستخرج خط التماس (seam) بينها كنقاط
   على طول الحد المشترك.
4. النتيجة تُغذّى مباشرة لـ color_mismatch و panel_gap كما هي.

⚠️ القيد الأهم: تقدير الألواح هنا هندسي (نسب ثابتة) وليس ذكاء
اصطناعي حقيقي — دقته تعتمد كليًا على مدى التزام المصوّر بمسافة/زاوية
موحدة. أي انحراف بالتصوير = انحراف بمواقع الألواح المقدّرة. هذا بالضبط
سبب أهمية "التقاط الصور من زوايا محددة" اللي ذكرتيه بالفكرة الأصلية —
هو شرط تقني حقيقي، مو تفصيل شكلي.
"""

import cv2
import numpy as np

# نسب تقريبية لمناطق الألواح كجزء من صندوق السيارة (bbox)، لزاوية
# "أمامية يسار 45 درجة" (أكثر زاوية تُظهر hood + fender + door + bumper معًا)
FRONT_LEFT_45_PANEL_TEMPLATES = {
    # (x_start_ratio, y_start_ratio, x_end_ratio, y_end_ratio) نسبة من bbox السيارة
    "front_bumper":        (0.00, 0.65, 0.35, 1.00),
    "hood":                (0.10, 0.30, 0.55, 0.65),
    "front_left_fender":   (0.00, 0.35, 0.25, 0.75),
    "front_left_door":     (0.25, 0.35, 0.55, 0.80),
}

PANEL_TEMPLATES_BY_ANGLE = {
    "front_left_45": FRONT_LEFT_45_PANEL_TEMPLATES,
    # زوايا أخرى تُضاف بنفس الطريقة بعد تحديد قوالبها
}


def estimate_vehicle_bbox(image_rgb: np.ndarray) -> tuple[int, int, int, int]:
    """
    يعزل السيارة عن الخلفية بافتراض خلفية شبه موحدة (استوديو/ساحة فحص).
    يرجّع (x, y, w, h). لو فشل الكشف، يرجّع الصورة كاملة كـ fallback
    (مع تحذير أن هذا يقلل دقة تقدير الألواح).
    """
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)

    # عتبة Otsu تفصل الجسم (السيارة، غالبًا أغمق/أفتح تباينًا) عن خلفية موحدة
    _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        h, w = image_rgb.shape[:2]
        return (0, 0, w, h)

    largest = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(largest)

    # لو الكونتور صغير جدًا (فشل عزل حقيقي)، ارجعي الصورة كاملة
    img_area = image_rgb.shape[0] * image_rgb.shape[1]
    if w * h < 0.15 * img_area:
        ih, iw = image_rgb.shape[:2]
        return (0, 0, iw, ih)

    return (x, y, w, h)


def get_panel_masks(
    image_shape: tuple[int, int],
    vehicle_bbox: tuple[int, int, int, int],
    angle: str,
) -> dict[str, np.ndarray]:
    """يبني قناع (mask) لكل لوح معروف بناءً على قوالب النسب الهندسية للزاوية المعطاة."""
    templates = PANEL_TEMPLATES_BY_ANGLE.get(angle)
    if not templates:
        raise ValueError(f"لا يوجد قالب ألواح معرّف لزاوية: {angle}")

    h, w = image_shape[:2]
    bx, by, bw, bh = vehicle_bbox

    masks: dict[str, np.ndarray] = {}
    for panel, (rx0, ry0, rx1, ry1) in templates.items():
        mask = np.zeros((h, w), dtype=np.uint8)
        x0, x1 = int(bx + rx0 * bw), int(bx + rx1 * bw)
        y0, y1 = int(by + ry0 * bh), int(by + ry1 * bh)
        mask[y0:y1, x0:x1] = 1
        masks[panel] = mask

    return masks


def seam_points_between(mask_a: np.ndarray, mask_b: np.ndarray, n_points: int = 12) -> list[tuple[int, int]]:
    """
    يوجد نقاط على طول خط التماس بين لوحين متجاورين: يوسّع كل قناع بمقدار
    بكسلين ويأخذ تقاطع الحدود الموسّعة كمنطقة "التماس"، ثم يعيّن نقاط
    منتظمة عليها.
    """
    kernel = np.ones((5, 5), np.uint8)
    dilated_a = cv2.dilate(mask_a, kernel, iterations=1)
    dilated_b = cv2.dilate(mask_b, kernel, iterations=1)

    seam_region = np.logical_and(dilated_a, dilated_b).astype(np.uint8)
    ys, xs = np.where(seam_region > 0)
    if len(xs) == 0:
        return []

    points = list(zip(xs.tolist(), ys.tolist()))
    if len(points) <= n_points:
        return points

    # عينة منتظمة على طول النقاط لتغطية طول خط التماس كامل
    idx = np.linspace(0, len(points) - 1, n_points).astype(int)
    return [points[i] for i in idx]


def vehicle_bbox_reference_mm_per_pixel(vehicle_bbox_width_px: int, assumed_vehicle_width_mm: float = 1800.0) -> float:
    """
    تحويل تقريبي من بكسل إلى مليمتر، بافتراض عرض متوسط لسيارة سيدان
    (1800مم). هذا تقريب مؤقت فقط إلى حين توفر مرجع معايرة دقيق (مثل
    كشف موثوق للوحة الترقيم أو معرفة موديل السيارة وأبعاده الفعلية من
    قاعدة بيانات المصنّع).
    """
    return assumed_vehicle_width_mm / vehicle_bbox_width_px

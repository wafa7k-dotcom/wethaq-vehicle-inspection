"""
إعدادات وِثاق - نقاط الفحص والزوايا الثابتة
مبنية على معايير مراكز الفحص الفني المعتمدة (يمكن تعديلها لاحقًا حسب
شروط المركز الفعلي اللي بتتعاونين معه).
"""

from enum import Enum


class InspectionAngle(str, Enum):
    """
    زوايا التصوير المستخدمة في واجهة "التصوير الحي الموجّه"
    (مطابقة تمامًا لمصفوفة `angles` في wethaq-site/js/app.js حتى تقدر
    الواجهة الأمامية تربط مباشرة بدون تغيير ترتيب أو تسميات).
    """
    FRONT = "front"
    REAR = "rear"
    RIGHT_SIDE = "right_side"
    LEFT_SIDE = "left_side"
    INTERIOR_CABIN = "interior_cabin"
    ODOMETER_DASH = "odometer_dash"
    TIRES = "tires"
    DAMAGE_SPOT = "damage_spot"  # مدعوم للسجلات القديمة فقط؛ لم يعد خطوة إدخال يدوية

    # زوايا تقنية إضافية (اختيارية) تُستخدم فقط لتفعيل كاشفي اختلاف
    # اللون وعدم تطابق الفجوات (color_mismatch / panel_gap) اللذين
    # يحتاجان زاوية 45° لرؤية لوحين متجاورين معًا. الواجهة الحالية لا
    # تصوّرهما ضمن الرحلة الأساسية؛ يمكن إضافتهما لاحقًا كخطوة متقدمة
    # اختيارية دون كسر الزوايا الأساسية أعلاه.
    FRONT_LEFT_45 = "front_left_45"
    FRONT_RIGHT_45 = "front_right_45"
    REAR_LEFT_45 = "rear_left_45"
    REAR_RIGHT_45 = "rear_right_45"


# نفس بيانات مصفوفة `angles` في app.js حرفيًا - عنوان + نص إرشادي لكل
# زاوية - بحيث تقدر الواجهة تطلبها من الباك إند بدل تكرارها بالفرونت إند
ANGLE_DISPLAY_CONFIG = [
    {"key": "front", "label": "الأمام", "title": "صوّري الجزء الأمامي",
     "sub": "تأكدي من ظهور الشعار واللوحة الأمامية كاملة."},
    {"key": "rear", "label": "الخلف", "title": "صوّري الجزء الخلفي",
     "sub": "مع إظهار اللوحة الخلفية والمصدّات كاملة."},
    {"key": "right_side", "label": "الجانب الأيمن", "title": "صوّري الجانب الأيمن",
     "sub": "مع إظهار البابين كاملين داخل الإطار."},
    {"key": "left_side", "label": "الجانب الأيسر", "title": "صوّري الجانب الأيسر",
     "sub": "مع إظهار البابين كاملين، بإضاءة واضحة."},
    {"key": "interior_cabin", "label": "المقصورة", "title": "صوّري المقصورة الداخلية",
     "sub": "من الباب الأمامي، مع ظهور المقاعد ولوحة القيادة."},
    {"key": "odometer_dash", "label": "لوحة العدادات", "title": "صوّري لوحة العدادات",
     "sub": "تأكدي من وضوح قراءة العداد والتنبيهات."},
    {"key": "tires", "label": "الإطارات", "title": "صوّري الإطارات",
     "sub": "وثّقي حالة الإطارات الظاهرية من زاوية قريبة."},
]

# الزوايا الإلزامية للحد الأدنى من التوثيق المقبول
REQUIRED_ANGLES = [
    InspectionAngle.FRONT, InspectionAngle.REAR,
    InspectionAngle.RIGHT_SIDE, InspectionAngle.LEFT_SIDE,
    InspectionAngle.INTERIOR_CABIN, InspectionAngle.ODOMETER_DASH,
    InspectionAngle.TIRES,
]

# الصور التي تمر تلقائيًا على نموذج CarDD. تُستبعد المقصورة والعداد لتقليل الإنذارات الكاذبة.
ANALYZABLE_ANGLES = {
    "front", "rear", "right_side", "left_side", "tires",
    "front_left_45", "front_right_45", "rear_left_45", "rear_right_45",
}

# الألواح (Panels) القياسية على هيكل السيارة - تُستخدم في فحص تطابق
# اللون وفحص الفجوات بين الألواح
STANDARD_PANELS = [
    "front_bumper", "hood", "roof", "rear_bumper", "trunk",
    "front_left_door", "front_right_door",
    "rear_left_door", "rear_right_door",
    "front_left_fender", "front_right_fender",
    "rear_left_quarter", "rear_right_quarter",
]

# جيران كل لوح (الألواح المتاخمة له) - تُستخدم لمقارنة اللون والفجوة
PANEL_ADJACENCY = {
    "hood": ["front_bumper", "front_left_fender", "front_right_fender"],
    "front_left_fender": ["hood", "front_left_door", "front_bumper"],
    "front_right_fender": ["hood", "front_right_door", "front_bumper"],
    "front_left_door": ["front_left_fender", "rear_left_door"],
    "front_right_door": ["front_right_fender", "rear_right_door"],
    "rear_left_door": ["front_left_door", "rear_left_quarter"],
    "rear_right_door": ["front_right_door", "rear_right_quarter"],
    "rear_left_quarter": ["rear_left_door", "trunk"],
    "rear_right_quarter": ["rear_right_door", "trunk"],
    "trunk": ["rear_left_quarter", "rear_right_quarter", "rear_bumper"],
    "roof": ["front_left_door", "front_right_door", "rear_left_door", "rear_right_door"],
}

# عتبات القرار (Thresholds) - قابلة للمعايرة بعد جمع بيانات حقيقية
THRESHOLDS = {
    # فرق اللون بمعيار Delta E (CIEDE2000) بين لوحين متجاورين
    # > 2.0 يبدأ يكون ملحوظ للعين المدربة، > 3.5 ملحوظ لأي شخص
    "color_delta_e_warning": 2.0,
    "color_delta_e_flag": 3.5,

    # فرق عرض الفجوة بين الألواح (مم) عن المعدل الطبيعي للموديل
    "panel_gap_warning_mm": 1.5,
    "panel_gap_flag_mm": 3.0,

    # أقل نسبة ثقة يُعرض بها أي كشف ضرر للمستخدم
    "min_confidence_to_report": 0.35,

    # أقل نسبة ثقة لاعتبار الكشف "مؤكد" بدون مراجعة بشرية
    "auto_confirm_confidence": 0.80,
}

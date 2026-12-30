"""
معادلة الضرر — تحوّل قائمة الكشوفات (Findings) إلى درجة واحدة 0-100
ودرجة تصنيف (A-D)، تُستخدم في تقرير الفحص الرقمي.

المعادلة:

    Score = 100 − Σ (W(severity) × confidence × area_factor)   (محصورة بين 0 و 100)

حيث:
- W(severity): وزن ثابت لكل درجة خطورة (نقاط خصم أساسية)
      high   → 30
      medium → 15
      low    → 5
- confidence: ثقة الكشف (0-1) — كشف بثقة منخفضة يُخصم منه جزء أقل من النقاط،
  لأنه أقرب لاحتمال false positive.
- area_factor: نسبة مساحة الضرر إلى مساحة اللوح (إن توفر bbox)، وإلا
  يُستخدم 1.0 كافتراض متحفظ (نفترض المساحة كاملة لتفادي التقليل من
  خطورة ضرر لم تُقَس مساحته).

الخصومات تُجمع بشكل تراكمي بسيط لا مضاعف (عشان كشف خامس بنفس الخطورة
ما "يفرّغ" الدرجة كليًا بشكل غير واقعي)، لكن معدل الخصم يتناقص تدريجيًا
كل ما زاد عدد الكشوفات على نفس اللوح (diminishing returns) — لأن 3
كشوفات صغيرة على نفس اللوح غالبًا وجه واحد لنفس الضرر مش 3 أضرار مستقلة.

هذي المعادلة قابلة للمعايرة بالكامل (الأوزان + منطق التراكم) بعد نقاش
مع مركز الفحص حول كيف يقيّمون هم الضرر التراكمي فعليًا.
"""

from dataclasses import dataclass

from app.labels_ar import DAMAGE_TYPE_SUMMARY_AR
from app.schemas import Finding


SEVERITY_WEIGHTS = {
    "high": 30.0,
    "medium": 15.0,
    "low": 5.0,
    None: 10.0,   # لو ما تحدد severity، نفترض متوسط تحفظي
}

GRADE_BANDS = [
    (90.0, "A", "السيارة بحالة ممتازة — لا توجد أضرار جوهرية موثقة."),
    (75.0, "B", "حالة جيدة — أضرار طفيفة لا تؤثر على القيمة بشكل كبير."),
    (50.0, "C", "أضرار متوسطة — يُنصح بمراجعة تفصيلية قبل الشراء/التسليم."),
    (0.0,  "D", "أضرار كبيرة — يتطلب تقييم فني إضافي قبل أي قرار."),
]


@dataclass
class DamageScoreResult:
    score: float          # 0-100
    grade: str            # A/B/C/D
    grade_message_ar: str
    per_panel_deduction: dict[str, float]
    formula_lines: list[dict]  # لبناء formula-list في واجهة التقرير مباشرة


def _area_factor(finding: Finding) -> float:
    if finding.bbox is None:
        return 1.0
    # لو توفر bbox لاحقًا مع أبعاد اللوح الفعلية، تُحسب هنا نسبة مساحة
    # الضرر إلى مساحة اللوح بدل القيمة الثابتة أدناه.
    return min(1.0, (finding.bbox.width * finding.bbox.height) / (200.0 * 200.0))


def compute_damage_score(findings: list[Finding]) -> DamageScoreResult:
    per_panel_raw: dict[str, list[Finding]] = {}

    for f in findings:
        per_panel_raw.setdefault(f.panel, []).append(f)

    per_panel_deduction: dict[str, float] = {}
    formula_lines: list[dict] = []
    total_deduction = 0.0

    for panel, panel_findings in per_panel_raw.items():
        deductions = [
            SEVERITY_WEIGHTS.get(f.severity, SEVERITY_WEIGHTS[None]) * f.confidence * _area_factor(f)
            for f in panel_findings
        ]
        # diminishing returns: كل كشف إضافي على نفس اللوح يُحسب بوزن أقل
        # تدريجيًا (80% من الكشف السابق) لتفادي المبالغة في العقوبة
        order = sorted(range(len(deductions)), key=lambda i: deductions[i], reverse=True)
        panel_total = sum(deductions[i] * (0.8 ** rank) for rank, i in enumerate(order))
        per_panel_deduction[panel] = round(panel_total, 2)
        total_deduction += panel_total

        top_finding = panel_findings[order[0]]
        label = DAMAGE_TYPE_SUMMARY_AR.get(top_finding.damage_type.value, DAMAGE_TYPE_SUMMARY_AR["unknown"])
        formula_lines.append({
            "panel": panel,
            "label_ar": label,
            "findings_count": len(panel_findings),
            "deduction": round(panel_total, 1),
        })

    formula_lines.sort(key=lambda x: x["deduction"], reverse=True)
    score = max(0.0, min(100.0, 100.0 - total_deduction))

    for threshold, grade, message in GRADE_BANDS:
        if score >= threshold:
            return DamageScoreResult(
                score=round(score, 1),
                grade=grade,
                grade_message_ar=message,
                per_panel_deduction=per_panel_deduction,
                formula_lines=formula_lines,
            )

    # لن نصل هنا عمليًا لأن آخر عتبة = 0.0، لكن حماية إضافية
    return DamageScoreResult(
        score=round(score, 1), grade="D",
        grade_message_ar=GRADE_BANDS[-1][2],
        per_panel_deduction=per_panel_deduction,
        formula_lines=formula_lines,
    )

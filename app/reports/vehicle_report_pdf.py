"""
تقرير فحص المركبة — ملف PDF قابل للطباعة يلخّص:
- بيانات السيارة والمعاينة
- درجة الضرر الإجمالية (من معادلة الضرر) والتصنيف
- قائمة الكشوفات تفصيليًا
- مقارنة أولي/تسليم إن وجدت

يستخدم reportlab. النص العربي يحتاج معالجتين قبل الرسم:
1. arabic_reshaper: يحوّل الحروف لأشكالها الصحيحة حسب موقعها بالكلمة
   (الحرف العربي له شكل مختلف في البداية/الوسط/النهاية).
2. python-bidi: يعيد ترتيب الأحرف للعرض الصحيح من اليمين لليسار.

بدون هاتين الخطوتين، reportlab يرسم الأحرف العربية منفصلة وبترتيب
معكوس (غير مقروء).
"""

from datetime import datetime
from pathlib import Path
import textwrap

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from app.labels_ar import ANGLE_LABELS_AR, DAMAGE_TYPE_SUMMARY_AR
from app.reports.report_generator import ComparisonResult
from app.schemas import InspectionReport
from app.scoring.damage_score import DamageScoreResult

def _first_font(*candidates: str) -> str:
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    raise RuntimeError("لم يُعثر على خط عربي. ثبتي fonts-noto-core أو DejaVu Sans.")


ARABIC_FONT_REGULAR = _first_font(
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
)
ARABIC_FONT_BOLD = _first_font(
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoNaskhArabic-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)

pdfmetrics.registerFont(TTFont("Arabic", ARABIC_FONT_REGULAR))
pdfmetrics.registerFont(TTFont("Arabic-Bold", ARABIC_FONT_BOLD))

GRADE_COLORS = {
    "A": colors.HexColor("#1e8e3e"),
    "B": colors.HexColor("#188038"),
    "C": colors.HexColor("#e37400"),
    "D": colors.HexColor("#c5221f"),
}


def ar(text: str) -> str:
    """
    يهيئ نص عربي للرسم الصحيح داخل reportlab (تشكيل + اتجاه).
    ⚠️ يُستخدم فقط مع نص عربي خالص أو عربي ممزوج بأرقام/تواريخ ضمن نفس
    الجملة. لا يُستخدم أبدًا مع نص لاتيني خالص (VIN، أسماء الألواح
    بالإنجليزية، إلخ) — لأن خط Noto Naskh Arabic لا يحتوي أصلاً على
    حروف لاتينية (A-Z)، فأي نص لاتيني يُمرَّر له يظهر فارغًا تمامًا.
    النص اللاتيني/الأرقام المستقلة تُرسم بخط Helvetica مباشرة بدون ar().

    ⚠️ لا تستخدميها مباشرة مع أي جملة قد تمتد لأكثر من سطر واحد داخل
    عمود ضيق - استخدمي ar_wrapped() بدلًا منها (راجعي تعليقها للسبب).
    """
    reshaped = arabic_reshaper.reshape(text)
    return get_display(reshaped)


def ar_wrapped(text: str, width_chars: int = 60) -> str:
    """
    نسخة آمنة من ar() لأي جملة قد تمتد لأكثر من سطر.

    السبب: get_display() يعيد ترتيب النص العربي كسطر منطقي واحد. لو
    تركنا reportlab يلف (wrap) هذا النص المُعاد ترتيبه تلقائيًا على
    عدة أسطر لأنه أطول من عرض العمود، تظهر الأسطر بترتيب معكوس (آخر
    جزء من الجملة يظهر أولًا) - عيب واضح في أي مستند احترافي. الحل:
    نقسّم النص بأنفسنا لأسطر قصيرة على النص الأصلي (قبل إعادة الترتيب)،
    ثم نعيد ترتيب كل سطر على حدة ونربطها بـ <br/> صريحة.
    """
    lines = textwrap.wrap(text, width=width_chars, break_long_words=False)
    return "<br/>".join(ar(line) for line in lines)


def _style(name: str, size: int, bold: bool = False, color=colors.black, align=2, latin=False) -> ParagraphStyle:
    if latin:
        font = "Helvetica-Bold" if bold else "Helvetica"
    else:
        font = "Arabic-Bold" if bold else "Arabic"
    return ParagraphStyle(
        name=name,
        fontName=font,
        fontSize=size,
        leading=size * 1.5,
        alignment=align,  # 2 = يمين (RTL), 1 = وسط, 0 = يسار
        textColor=color,
    )


TITLE_STYLE = _style("title", 20, bold=True)
TITLE_LATIN_STYLE = _style("titleLatin", 11, color=colors.grey, align=1, latin=True)
SECTION_STYLE = _style("section", 14, bold=True, color=colors.HexColor("#1a1a2e"))
BODY_STYLE = _style("body", 11)
SMALL_STYLE = _style("small", 9, color=colors.grey)
LATIN_STYLE = _style("latin", 10, align=1, latin=True)
LATIN_BOLD_STYLE = _style("latinBold", 10, bold=True, align=1, latin=True)


# وصف عربي خالص لكل نوع ضرر مستورد من app.labels_ar (مشترك مع معادلة
# الضرر) — لا يُعرَّف هنا محليًا لتفادي ازدواج المصدر.
def _damage_table(findings) -> Table:
    header_style = _style("tblHeader", 9, bold=True, color=colors.white, align=1)
    header = [
        Paragraph(ar("الثقة"), header_style),
        Paragraph(ar("الشدة"), header_style),
        Paragraph(ar("التكلفة التقديرية"), header_style),
        Paragraph(ar("الإجراء المقترح"), header_style),
        Paragraph(ar("الضرر"), header_style),
        Paragraph(ar("اللوح"), header_style),
    ]
    rows = [header]

    detail_style = _style("detail", 9, align=2)

    for f in findings:
        severity_ar = {"high": "عالية", "medium": "متوسطة", "low": "منخفضة"}.get(f.severity, "-")
        summary_ar = DAMAGE_TYPE_SUMMARY_AR.get(f.damage_type.value, DAMAGE_TYPE_SUMMARY_AR["unknown"])
        detail_cell = Paragraph(ar_wrapped(summary_ar, width_chars=45), detail_style)
        cost_text = (
            f"{int(f.estimated_cost_min)} - {int(f.estimated_cost_max)} SAR"
            if f.estimated_cost_min is not None and f.estimated_cost_max is not None else "-"
        )
        rows.append([
            Paragraph(f"{int(f.confidence * 100)}%", LATIN_STYLE),
            Paragraph(ar(severity_ar), _style("sev", 9, align=1)),
            Paragraph(cost_text, _style("cost", 8, align=1, latin=True)),
            Paragraph(ar_wrapped(f.recommended_action_ar or "يحدد بعد المعاينة الفنية", width_chars=24), _style("action", 8, align=2)),
            detail_cell,
            Paragraph(ar_wrapped(ANGLE_LABELS_AR.get(f.panel, f.panel), width_chars=18), _style("panelAr", 8, align=2)),
        ])

    table = Table(rows, colWidths=[17 * mm, 18 * mm, 28 * mm, 47 * mm, 36 * mm, 28 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1a1a2e")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f5f7")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def generate_vehicle_report(
    output_path: str,
    report: InspectionReport,
    damage_score: DamageScoreResult,
    comparison: ComparisonResult | None = None,
) -> str:
    """يبني تقرير فحص المركبة كملف PDF ويرجّع مساره."""
    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        rightMargin=18 * mm, leftMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )
    story = []

    # الترويسة — عنوان عربي منفصل تمامًا عن العنوان الفرعي اللاتيني
    # (بدون دمج السطرين، لتفادي مشكلة الحروف اللاتينية داخل خط عربي)
    story.append(Paragraph(ar("تقرير فحص المركبة وتقدير الإصلاح"), TITLE_STYLE))
    story.append(Paragraph("Wethaq B2B Vehicle Inspection Report", TITLE_LATIN_STYLE))
    story.append(Spacer(1, 10))

    label_style = _style("metaLabel", 10, bold=True, align=2)

    def meta_row(value_text: str, label_ar: str, value_is_arabic: bool = False):
        if value_is_arabic:
            value_para = Paragraph(ar(value_text), _style("metaVal", 10, align=1))
        else:
            value_para = Paragraph(value_text, LATIN_STYLE)
        return [value_para, Paragraph(ar(label_ar), label_style)]

    stage_ar = {"initial": "المعاينة الأولى", "delivery": "مرحلة التسليم"}.get(report.stage.value, report.stage.value)

    meta_rows = [
        meta_row(report.asset_number or "-", "معرّف المركبة"),
        meta_row(report.inspection_id[:8], "رقم المعاينة"),
        meta_row(report.vehicle_name or "-", "المركبة"),
        meta_row(report.vehicle_plate or "-", "رقم اللوحة", value_is_arabic=True),
        meta_row(report.vehicle_vin or "-", "رقم الهيكل (VIN)"),
        meta_row(stage_ar, "المرحلة", value_is_arabic=True),
        meta_row(report.timestamp.strftime("%Y-%m-%d %H:%M UTC"), "تاريخ المعاينة"),
        meta_row(f"{int(report.overall_confidence * 100)}%", "ثقة النظام الإجمالية"),
    ]
    meta_table = Table(meta_rows, colWidths=[90 * mm, 60 * mm])
    meta_table.setStyle(TableStyle([
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 14))

    # درجة الضرر
    story.append(Paragraph(ar("الدرجة الإجمالية للسيارة"), SECTION_STYLE))
    grade_color = GRADE_COLORS.get(damage_score.grade, colors.black)
    score_style = _style("score", 32, bold=True, color=grade_color, align=1, latin=True)
    story.append(Paragraph(f"{damage_score.score} / 100  —  {damage_score.grade}", score_style))
    story.append(Paragraph(ar_wrapped(damage_score.grade_message_ar, width_chars=60), _style("gradeMsg", 11, align=1)))
    story.append(Spacer(1, 10))

    # ملخص تنفيذي مناسب لتقرير مركز فحص: أعداد + شدة + نطاق تكلفة،
    # بدون تحويله إلى قرار شراء/بيع آلي.
    high_n = sum(1 for f in report.findings if f.severity == "high")
    medium_n = sum(1 for f in report.findings if f.severity == "medium")
    estimates_summary = [f for f in report.findings if f.estimated_cost_min is not None and f.estimated_cost_max is not None]
    total_min_summary = sum(f.estimated_cost_min or 0 for f in estimates_summary)
    total_max_summary = sum(f.estimated_cost_max or 0 for f in estimates_summary)
    summary_rows = [
        [Paragraph(str(len(report.findings)), LATIN_BOLD_STYLE), Paragraph(ar("عدد الأضرار المرصودة"), BODY_STYLE)],
        [Paragraph(str(high_n), LATIN_BOLD_STYLE), Paragraph(ar("أضرار عالية الشدة"), BODY_STYLE)],
        [Paragraph(str(medium_n), LATIN_BOLD_STYLE), Paragraph(ar("أضرار متوسطة الشدة"), BODY_STYLE)],
        [Paragraph(f"{int(total_min_summary):,} - {int(total_max_summary):,} SAR", LATIN_BOLD_STYLE), Paragraph(ar("تقدير الإصلاح المرجعي"), BODY_STYLE)],
    ]
    summary_table = Table(summary_rows, colWidths=[70 * mm, 90 * mm])
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f3f8f5")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#dbe7df")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8e4")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(summary_table)
    story.append(Spacer(1, 14))

    # الزوايا الناقصة (إن وجدت) — العنوان عربي والقائمة لاتينية (أسماء
    # الزوايا مخزّنة بالإنجليزية: front_left_45 ...)، فنعرضهما كسطرين منفصلين
    if report.missing_required_angles:
        story.append(Paragraph(ar("تنبيه: زوايا تصوير إلزامية ناقصة:"),
                                _style("warnLabel", 10, bold=True, color=colors.HexColor("#c5221f"))))
        story.append(Paragraph(", ".join(a.replace("_", " ") for a in report.missing_required_angles),
                                _style("warnList", 10, color=colors.HexColor("#c5221f"), align=1, latin=True)))
        story.append(Spacer(1, 10))

    # الكشوفات — العدد يُعرض في خلية لاتينية منفصلة لتفادي أقواس/رموز
    # غير موجودة أصلاً في خط Noto Naskh Arabic ("(" ")" أو "%")
    header_row = Table(
        [[Paragraph(f"{len(report.findings)}", LATIN_BOLD_STYLE),
          Paragraph(ar("تفاصيل الكشوفات"), SECTION_STYLE)]],
        colWidths=[15 * mm, 160 * mm],
    )
    header_row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(header_row)
    story.append(Spacer(1, 6))
    if report.findings:
        story.append(_damage_table(report.findings))
        estimates = [f for f in report.findings if f.estimated_cost_min is not None and f.estimated_cost_max is not None]
        if estimates:
            total_min = sum(f.estimated_cost_min or 0 for f in estimates)
            total_max = sum(f.estimated_cost_max or 0 for f in estimates)
            story.append(Spacer(1, 8))
            story.append(Paragraph(
                ar("إجمالي تكلفة الإصلاح المرجعية"),
                _style("estimateTitle", 11, bold=True, color=colors.HexColor("#0F3D2E")),
            ))
            story.append(Paragraph(f"{int(total_min):,} - {int(total_max):,} SAR", _style("estimateTotal", 16, bold=True, align=1, latin=True)))
            source_rows = []
            seen_sources = set()
            for finding in estimates:
                source_name = finding.estimate_source_name
                if not source_name or source_name in seen_sources:
                    continue
                seen_sources.add(source_name)
                checked = finding.estimate_source_checked_at.strftime("%Y-%m-%d") if finding.estimate_source_checked_at else "غير مؤرخ"
                source_rows.append(f"{source_name} — تحقق: {checked}")
            if source_rows:
                story.append(Spacer(1, 6))
                story.append(Paragraph(ar("مرجعية الأسعار المستخدمة"), _style("pricingSourcesTitle", 10, bold=True, color=colors.HexColor("#0F3D2E"))))
                for row in source_rows:
                    story.append(Paragraph(ar_wrapped(row, width_chars=72), _style("pricingSource", 8, color=colors.grey)))
    else:
        story.append(Paragraph(ar("لا توجد كشوفات ضرر مسجّلة في هذه المعاينة."), BODY_STYLE))
    story.append(Spacer(1, 14))

    # مقارنة أولي/تسليم
    if comparison is not None:
        story.append(Paragraph(ar("مقارنة المعاينة الأولى بمرحلة التسليم"), SECTION_STYLE))
        story.append(Spacer(1, 6))
        story.append(Paragraph(ar_wrapped(comparison.verdict, width_chars=70), BODY_STYLE))
        story.append(Spacer(1, 6))
        if comparison.new_findings:
            new_header = Table(
                [[Paragraph(f"{len(comparison.new_findings)}", LATIN_BOLD_STYLE),
                  Paragraph(ar("أضرار جديدة ظهرت عند التسليم"), _style("subsection", 12, bold=True))]],
                colWidths=[15 * mm, 160 * mm],
            )
            new_header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            story.append(new_header)
            story.append(_damage_table(comparison.new_findings))
        story.append(Spacer(1, 10))

    story.append(Spacer(1, 20))
    story.append(Paragraph(ar_wrapped("تم إنشاء نتائج الكشف الأولية آليًا بواسطة منصة وِثاق. "
                              "تقديرات التكلفة مرجعية للأضرار الظاهرة فقط وليست عرض سعر. عند توفر قاعدة مطابقة للمركبة والقطعة تُستخدم أسعار المصدر المسجل وتاريخه، وإلا يظهر تقدير احتياطي يحتاج مراجعة. "
                              "لا تشمل النتائج الأضرار الداخلية غير الظاهرة، ويصبح التقرير نهائيًا بعد مراجعة الفاحص واعتماد المشرف.", width_chars=90), SMALL_STYLE))
    story.append(Paragraph(datetime.now().strftime("%Y-%m-%d %H:%M"), LATIN_STYLE))

    doc.build(story)
    return output_path

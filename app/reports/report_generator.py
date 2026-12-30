"""
مولّد التقارير: يبني تقرير معاينة واحد، ويقارن بين معاينتين (أولية/تسليم)
لنفس السيارة.
"""

import uuid
from datetime import datetime, timezone

from app.config import REQUIRED_ANGLES
from app.schemas import ComparisonResult, Finding, InspectionReport, InspectionStage


def build_inspection_report(
    vehicle_vin: str | None,
    stage: InspectionStage,
    angles_captured: list[str],
    findings: list[Finding],
    overall_confidence: float,
) -> InspectionReport:
    missing = [a.value for a in REQUIRED_ANGLES if a.value not in angles_captured]

    return InspectionReport(
        inspection_id=str(uuid.uuid4()),
        vehicle_vin=vehicle_vin,
        stage=stage,
        timestamp=datetime.now(timezone.utc),
        angles_captured=angles_captured,
        missing_required_angles=missing,
        findings=findings,
        overall_confidence=overall_confidence,
    )


def _finding_key(f: Finding) -> tuple:
    """مفتاح لمطابقة نفس الكشف بين تقريرين (نفس اللوح ونوع الضرر)."""
    return (f.panel, f.damage_type)


def compare_reports(initial: InspectionReport, delivery: InspectionReport) -> ComparisonResult:
    """
    يقارن تقرير المعاينة الأولى بتقرير التسليم لنفس السيارة، ويحدد:
    - new_findings: أضرار ظهرت وقت التسليم ولم تكن موجودة بالبداية (الأهم قانونيًا)
    - resolved_findings: كشوفات كانت موجودة واختفت (نادر - غالبًا false positive سابق)
    - unchanged_findings: موجودة بالحالتين (ليست مسؤولية الجهة الحالية)
    """
    initial_keys = {_finding_key(f): f for f in initial.findings}
    delivery_keys = {_finding_key(f): f for f in delivery.findings}

    new_findings = [f for k, f in delivery_keys.items() if k not in initial_keys]
    resolved_findings = [f for k, f in initial_keys.items() if k not in delivery_keys]
    unchanged_findings = [f for k, f in delivery_keys.items() if k in initial_keys]

    if new_findings:
        high_severity = [f for f in new_findings if f.severity == "high"]
        risk_score = min(1.0, 0.3 + 0.15 * len(new_findings) + 0.2 * len(high_severity))
        verdict = (
            f"ظهر {len(new_findings)} ضرر جديد لم يكن موثقًا في المعاينة الأولى "
            f"({len(high_severity)} منها بدرجة عالية) — يستدعي مراجعة قبل التسليم النهائي."
        )
    else:
        risk_score = 0.05
        verdict = "لا توجد أضرار جديدة مقارنة بالمعاينة الأولى."

    return ComparisonResult(
        vehicle_vin=initial.vehicle_vin,
        initial_report_id=initial.inspection_id,
        delivery_report_id=delivery.inspection_id,
        new_findings=new_findings,
        resolved_findings=resolved_findings,
        unchanged_findings=unchanged_findings,
        verdict=verdict,
        risk_score=round(risk_score, 2),
    )

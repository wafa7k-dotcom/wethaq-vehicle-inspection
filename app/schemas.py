from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class InspectionStage(str, Enum):
    INITIAL = "initial"      # الفحص الحالي/الأساسي
    DELIVERY = "delivery"    # مرحلة التسليم


class DamageType(str, Enum):
    SCRATCH = "scratch"
    DENT = "dent"
    PAINT_MISMATCH = "paint_mismatch"
    PANEL_GAP_MISMATCH = "panel_gap_mismatch"
    RUST = "rust"
    CRACK = "crack"
    MISSING_PART = "missing_part"
    GLASS_SHATTER = "glass_shatter"
    LAMP_BROKEN = "lamp_broken"
    FLAT_TIRE = "flat_tire"
    UNKNOWN = "unknown"


class BoundingBox(BaseModel):
    x: float
    y: float
    width: float
    height: float


class Finding(BaseModel):
    """كشف واحد (ضرر أو ملاحظة) على جزء من السيارة."""
    panel: str
    damage_type: DamageType
    confidence: float = Field(ge=0.0, le=1.0)
    bbox: Optional[BoundingBox] = None
    severity: Optional[str] = None          # low / medium / high
    detail: Optional[str] = None            # نص توضيحي، مثال: "Delta E = 4.1 عن اللوح المجاور"
    requires_human_review: bool = False
    recommended_action_ar: Optional[str] = None
    estimated_cost_min: Optional[float] = None
    estimated_cost_max: Optional[float] = None
    estimate_currency: str = "SAR"
    estimate_basis: Optional[str] = None
    estimate_part_key: Optional[str] = None
    estimate_match_level: Optional[str] = None
    estimate_part_cost_min: Optional[float] = None
    estimate_part_cost_max: Optional[float] = None
    estimate_labor_cost_min: Optional[float] = None
    estimate_labor_cost_max: Optional[float] = None
    estimate_materials_cost_min: Optional[float] = None
    estimate_materials_cost_max: Optional[float] = None
    estimate_source_name: Optional[str] = None
    estimate_source_url: Optional[str] = None
    estimate_source_checked_at: Optional[datetime] = None
    estimate_confidence_level: Optional[str] = None


class AngleImageResult(BaseModel):
    angle: str
    image_ref: str
    findings: list[Finding] = []


class InspectionReport(BaseModel):
    inspection_id: str
    asset_number: Optional[str] = None
    vehicle_name: Optional[str] = None
    vehicle_plate: Optional[str] = None
    vehicle_vin: Optional[str] = None
    stage: InspectionStage
    timestamp: datetime
    angles_captured: list[str]
    missing_required_angles: list[str] = []
    findings: list[Finding] = []
    overall_confidence: float = Field(ge=0.0, le=1.0)


class ComparisonResult(BaseModel):
    """مقارنة بين معاينة أولية وحالة التسليم لنفس السيارة."""
    vehicle_vin: Optional[str] = None
    initial_report_id: str
    delivery_report_id: str
    new_findings: list[Finding] = []        # ظهرت وقت التسليم ولم تكن موجودة بالبداية
    resolved_findings: list[Finding] = []   # كانت موجودة وزالت (نادر لكن ممكن)
    unchanged_findings: list[Finding] = []
    verdict: str                            # ملخص نصي قصير
    risk_score: float = Field(ge=0.0, le=1.0)

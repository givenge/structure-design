from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from typing import Annotated, Any, Literal, Union
from uuid import uuid4

from pydantic import Field, model_validator

from .base import StrictModel
from .materials import ManufacturingSettings, SheetMetalBendData

MAX_STEP_IMPORT_BYTES = 50 * 1024 * 1024


def brep_reference_id(design_version: int, part_id: str, kind: str, fingerprint: str) -> str:
    source = json.dumps([design_version, part_id, kind, fingerprint], separators=(",", ":"))
    return f"brep_{sha256(source.encode()).hexdigest()}"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Dimensions(StrictModel):
    length: float = Field(gt=0, le=1000)
    width: float = Field(gt=0, le=1000)
    height: float = Field(gt=0, le=1000)


class Material(StrictModel):
    name: str = Field(default="ABS", min_length=1, max_length=100)
    density_g_cm3: float | None = Field(default=1.04, gt=0, le=30)
    price_per_kg: float | None = Field(default=3.2, ge=0, le=100000)


class WallRange(StrictModel):
    min: float = Field(default=1.2, gt=0, le=100)
    max: float = Field(default=3.5, gt=0, le=100)

    @model_validator(mode="after")
    def ordered(self):
        if self.min > self.max:
            raise ValueError("wall_range.min must not exceed max")
        return self


class Objectives(StrictModel):
    mass: float = Field(default=0.6, ge=0, le=1)
    cost: float = Field(default=0.15, ge=0, le=1)
    space: float = Field(default=0.15, ge=0, le=1)
    complexity: float = Field(default=0.1, ge=0, le=1)

    @model_validator(mode="after")
    def nonzero(self):
        if sum(self.model_dump().values()) <= 0:
            raise ValueError("At least one objective must have positive weight")
        return self


class FdmPrintSettings(StrictModel):
    orientation: Literal["z_up", "x_up", "y_up"] = "z_up"
    build_volume_mm: Dimensions | None = None
    minimum_wall_thickness_mm: float | None = Field(default=None, gt=0, le=100)
    minimum_feature_size_mm: float | None = Field(default=None, gt=0, le=100)
    max_overhang_from_vertical_degrees: float | None = Field(default=None, ge=0, le=90)


class Specification(StrictModel):
    product_category: Literal["electronic_enclosure", "mechanical_assembly"] = "electronic_enclosure"
    process: Literal["injection_molding", "cnc", "sheet_metal", "fdm", "unspecified"] = "injection_molding"
    material: Material = Field(default_factory=Material)
    sheet_metal_bend_data: SheetMetalBendData | None = None
    fdm_print: FdmPrintSettings = Field(default_factory=FdmPrintSettings)
    max_dimensions: Dimensions = Field(default_factory=lambda: Dimensions(length=160, width=110, height=45))
    wall_range: WallRange = Field(default_factory=WallRange)
    min_clearance: float = Field(default=1, ge=0, le=50)
    objectives: Objectives = Field(default_factory=Objectives)
    unknowns: list[str] = Field(default_factory=lambda: ["脱模方向、模具、公差、结构强度与成型条件尚未确认"])
    confirmed_assumptions: list[str] = Field(default_factory=list)


class ExtractedRequirement(StrictModel):
    category: Literal["dimensions", "process", "material", "function", "other", "clarification"]
    value: str = Field(min_length=1, max_length=1000)


class DesignBrief(StrictModel):
    request_text: str = Field(default="", max_length=12000)
    extracted_requirements: list[ExtractedRequirement] = Field(default_factory=list, max_length=30)
    clarification_questions: list[str] = Field(default_factory=list, max_length=20)
    assumptions: list[str] = Field(default_factory=list, max_length=20)


def analyze_design_brief(request_text: str, template_id: str) -> DesignBrief:
    """Extract only explicit, recognizable request facts; never infer a material or process."""
    text = request_text.strip()
    extracted = []
    dimensions = re.search(r"\b(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米|m|米|inch|in|英寸)\b", text, re.I)
    if dimensions:
        extracted.append(ExtractedRequirement(category="dimensions", value=" × ".join(dimensions.group(i) for i in (1, 2, 3)) + " " + dimensions.group(4)))
    processes = [token for token in ("注塑", "CNC", "钣金", "FDM", "3D打印") if token.casefold() in text.casefold()]
    extracted.extend(ExtractedRequirement(category="process", value=token) for token in processes)
    material_tokens = ("PC/ABS", "ABS", "PC", "PA6", "POM", "PP", "6061-T6", "7075-T6", "304", "45钢", "SPCC", "SGCC", "5052-H32", "PLA", "PETG")
    material_pattern = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(map(re.escape, sorted(material_tokens, key=len, reverse=True))) + r")(?![A-Za-z0-9])", re.I)
    extracted.extend(ExtractedRequirement(category="material", value=token)
                     for token in dict.fromkeys(match.group(1) for match in material_pattern.finditer(text)))
    if any(token in text for token in ("用于", "支撑", "承载", "保护", "连接", "安装", "防护", "固定", "夹持", "防水", "防尘", "传动", "旋转", "运动", "散热", "定位")):
        extracted.append(ExtractedRequirement(category="function", value=text[:1000]))
    if text and not extracted:
        extracted.append(ExtractedRequirement(category="other", value=text[:1000]))

    questions = []
    if not any(item.category == "dimensions" for item in extracted):
        questions.append("主要外形尺寸和关键接口尺寸是什么？")
    if not any(item.category == "process" for item in extracted):
        questions.append("优先采用什么制造工艺？")
    if not any(item.category == "material" for item in extracted):
        questions.append("材料牌号或必须满足的材料性能是什么？")
    if not any(item.category == "function" for item in extracted):
        questions.append("零件的主要用途、连接方式和载荷是什么？")
    assumptions = ["按现有电子设备外壳模板开始：ABS、150 × 100 × 40 mm、注塑、1°拔模角；螺钉杆径/头径/长度、盖板孔隙和最小啮合长度，以及盖板定位销，均为可修改的示例值。以上参数尚未由需求确认；拔模角未按材料/纹理验证，螺纹强度与夹紧力也未计算。"] if template_id == "enclosure" else []
    return DesignBrief(request_text=text, extracted_requirements=extracted,
                        clarification_questions=questions, assumptions=assumptions)


class ManufacturingRuleSet(StrictModel):
    rule_set_id: str = "enclosure-basic"
    version: str = "1.0"
    source: str = "用户配置范围与解析几何边界检查；非供应商认证规则"
    process: str = "injection_molding"
    material: str = "ABS"
    wall_range: WallRange = Field(default_factory=WallRange)


class BoundingBox(StrictModel):
    min: list[float] = Field(min_length=3, max_length=3)
    max: list[float] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def ordered(self):
        if any(a > b for a, b in zip(self.min, self.max)):
            raise ValueError("Bounding box minimum exceeds maximum")
        return self


class PreviewMesh(StrictModel):
    vertices: list[float] = Field(min_length=9)
    triangles: list[int] = Field(min_length=3)
    triangle_reference_indices: list[int] = Field(default_factory=list)
    edge_segments: list[float] = Field(default_factory=list)
    edge_reference_indices: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def indexed_triangles(self):
        if len(self.vertices) % 3 or len(self.triangles) % 3:
            raise ValueError("Preview mesh requires XYZ vertices and triangle index triples")
        if any(index < 0 or index >= len(self.vertices) // 3 for index in self.triangles):
            raise ValueError("Preview mesh contains an invalid vertex reference")
        if self.triangle_reference_indices and len(self.triangle_reference_indices) != len(self.triangles) // 3:
            raise ValueError("Preview mesh triangle references must match its triangles")
        if len(self.edge_segments) % 6 or len(self.edge_reference_indices) != len(self.edge_segments) // 6:
            raise ValueError("Preview mesh edge references must match its line segments")
        return self


class MassProperties(StrictModel):
    center_of_mass_mm: list[float] = Field(min_length=3, max_length=3)
    inertia_tensor_mm5: list[list[float]] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def valid_inertia_tensor(self):
        if any(len(row) != 3 for row in self.inertia_tensor_mm5):
            raise ValueError("Inertia tensor must be 3 by 3")
        if any(not math.isfinite(value) for value in self.center_of_mass_mm + [value for row in self.inertia_tensor_mm5 for value in row]):
            raise ValueError("Mass properties must be finite")
        scale = max(1.0, *(abs(value) for row in self.inertia_tensor_mm5 for value in row))
        if any(abs(self.inertia_tensor_mm5[i][j] - self.inertia_tensor_mm5[j][i]) > 1e-10 * scale
               for i in range(3) for j in range(3)):
            raise ValueError("Inertia tensor must be symmetric")
        diagonal = [self.inertia_tensor_mm5[i][i] for i in range(3)]
        if any(value <= 0 for value in diagonal) or any(diagonal[i] > diagonal[(i + 1) % 3] + diagonal[(i + 2) % 3] + 1e-10 * scale
                                                        for i in range(3)):
            raise ValueError("Inertia tensor must have physically valid principal moments")
        return self


class BrepReference(StrictModel):
    reference_id: str = Field(min_length=69, max_length=69, pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")
    design_version: int = Field(ge=1)
    kind: Literal["face", "edge"]
    geometry_type: str = Field(min_length=1, max_length=32)
    point_mm: list[float] = Field(min_length=3, max_length=3)
    normal: list[float] | None = Field(default=None, min_length=3, max_length=3)
    area_mm2: float | None = Field(default=None, ge=0)
    length_mm: float | None = Field(default=None, ge=0)
    selectable: bool


class GeometryPart(StrictModel):
    part_id: str
    feature_ids: list[str]
    name: str
    kind: Literal["manufactured", "purchased", "envelope"]
    bbox: BoundingBox
    mesh: PreviewMesh
    topology_refs: list[BrepReference] = Field(default_factory=list, max_length=200_000)
    volume_mm3: float = Field(ge=0)
    solid_count: int = Field(default=1, ge=0)
    mass_properties: MassProperties | None = None
    local_bbox: BoundingBox | None = None

    @model_validator(mode="after")
    def valid_topology_references(self):
        references = self.topology_refs
        if len({item.reference_id for item in references}) != len(references):
            raise ValueError("B-rep reference IDs must be unique within a part")
        if any(item.reference_id != brep_reference_id(item.design_version, self.part_id, item.kind, item.fingerprint)
               for item in references):
            raise ValueError("B-rep reference ID does not match its version-bound fingerprint")
        if references:
            if any(index >= len(references) or references[index].kind != "face"
                   for index in self.mesh.triangle_reference_indices):
                raise ValueError("Preview triangles must reference a face in the same part")
            if any(index >= len(references) or references[index].kind != "edge"
                   for index in self.mesh.edge_reference_indices):
                raise ValueError("Preview edges must reference an edge in the same part")
        elif self.mesh.triangle_reference_indices or self.mesh.edge_reference_indices:
            raise ValueError("Preview topology maps require B-rep references")
        return self


class ExactGeometry(StrictModel):
    format: Literal["B-rep"]
    valid: bool
    solid_count: int = Field(ge=0)
    volume_mm3: float = Field(ge=0)


class Clearance(StrictModel):
    part_ids: list[str] = Field(min_length=2, max_length=2)
    feature_ids: list[str]
    distance_mm: float = Field(ge=0)


class Interference(StrictModel):
    part_ids: list[str] = Field(min_length=2, max_length=2)
    feature_ids: list[str]
    volume_mm3: float = Field(ge=0)


class SketchSolveReport(StrictModel):
    sketch_id: str
    plane: Literal["XY", "XZ", "YZ"]
    origin: list[float] = Field(min_length=3, max_length=3)
    status: Literal["fully_constrained", "underconstrained", "contradictory", "invalid_geometry"]
    degrees_of_freedom: int = Field(ge=0)
    entity_count: int = Field(ge=0)
    constraint_count: int = Field(ge=0)
    wire_count: int = Field(ge=0)
    closed_wire_count: int = Field(ge=0)
    diagnostics: list[str] = Field(default_factory=list)


class CadImportPose(StrictModel):
    translation_mm: list[float] = Field(min_length=3, max_length=3)
    rotation_xyzw: list[float] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def valid_pose(self):
        if any(abs(value) > 1_000_000 for value in self.translation_mm) or not math.isclose(math.hypot(*self.rotation_xyzw), 1, rel_tol=0, abs_tol=1e-8):
            raise ValueError("Imported CAD pose must be bounded with a unit quaternion")
        return self


class ImportedNodeResult(StrictModel):
    import_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    source_node_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    parent_source_node_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    parent_instance_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["purchased", "reference"]
    source_has_geometry: bool
    pose: CadImportPose


class ImportedFileResult(StrictModel):
    import_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    source_units: list[str] = Field(max_length=8)
    unit_assumed: bool


class BendAllowance(StrictModel):
    feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    angle_degrees: Literal[90] = 90
    inside_radius_mm: float = Field(gt=0)
    thickness_mm: float = Field(gt=0)
    k_factor: float = Field(gt=0, lt=1)
    allowance_mm: float = Field(gt=0)


class FlatPattern(StrictModel):
    design_version: int = Field(ge=1)
    status: Literal["available", "not_checked", "invalid_data", "overlap"]
    reason: Literal["missing_bend_data", "source_mismatch", "developed_overlap"] | None = None
    file_name: str | None = Field(default=None, pattern=r"^(?:model|part-sheet-[A-Za-z0-9_-]+)\.dxf$")
    size: int | None = Field(default=None, gt=0)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source: SheetMetalBendData | None = None
    bend_allowances: list[BendAllowance] = Field(default_factory=list)

    @model_validator(mode="after")
    def file_matches_status(self):
        has_file = self.file_name is not None and self.size is not None and self.sha256 is not None
        if (self.status == "available") != has_file:
            raise ValueError("Flat pattern file metadata must match its availability")
        if self.status == "available" and self.reason is not None:
            raise ValueError("An available flat pattern cannot have a failure reason")
        if self.status == "not_checked" and self.reason != "missing_bend_data":
            raise ValueError("An unchecked flat pattern must identify missing bend data")
        if self.status == "invalid_data" and self.reason != "source_mismatch":
            raise ValueError("An invalid flat pattern must identify its source mismatch")
        if self.status == "overlap" and self.reason != "developed_overlap":
            raise ValueError("An overlapping flat pattern must identify the developed overlap")
        if self.bend_allowances and self.source is None:
            raise ValueError("Bend allowances require their source record")
        if self.status == "available" and bool(self.source) != bool(self.bend_allowances):
            raise ValueError("Flat pattern bend data must match its bend allowances")
        if self.status != "available" and self.bend_allowances:
            raise ValueError("Unavailable flat patterns cannot report bend allowances")
        if self.source and any(
                not math.isclose(bend.thickness_mm, self.source.thickness_mm, rel_tol=0, abs_tol=1e-7)
                or not math.isclose(bend.inside_radius_mm, self.source.inside_radius_mm, rel_tol=0, abs_tol=1e-7)
                or bend.k_factor != self.source.k_factor
                or not math.isclose(bend.allowance_mm,
                                    math.pi / 2 * (bend.inside_radius_mm + bend.k_factor * bend.thickness_mm),
                                    rel_tol=1e-10, abs_tol=1e-10)
                for bend in self.bend_allowances):
            raise ValueError("Flat pattern bend allowance does not match its source record")
        return self


class PartSheetMetalExportResult(StrictModel):
    design_version: int = Field(ge=1)
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    flat_pattern: FlatPattern

    @model_validator(mode="after")
    def artifact_identity(self):
        if self.flat_pattern.design_version != self.design_version:
            raise ValueError("Part sheet pattern must use the export design version")
        if (self.flat_pattern.status == "available"
                and self.flat_pattern.file_name != f"part-sheet-{self.instance_id}.dxf"):
            raise ValueError("Sheet metal part export filename must match its instance ID")
        return self


class FdmPrintResult(StrictModel):
    design_version: int = Field(ge=1)
    orientation: Literal["z_up", "x_up", "y_up"]
    build_bbox: BoundingBox
    support_required: bool | None
    unsupported_triangle_count: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def support_count_matches(self):
        if (self.support_required is None) != (self.unsupported_triangle_count is None):
            raise ValueError("FDM support result must include both status and triangle count")
        if self.support_required != (self.unsupported_triangle_count > 0 if self.unsupported_triangle_count is not None else None):
            raise ValueError("FDM support status must match the unsupported triangle count")
        return self


class PartFdmExportResult(StrictModel):
    design_version: int = Field(ge=1)
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    file_name: str = Field(min_length=1, max_length=128, pattern=r"^part-fdm-[A-Za-z0-9_-]+\.stl$")
    size: int = Field(gt=0, le=50 * 1024 * 1024)
    sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    orientation: Literal["z_up", "x_up", "y_up"]
    build_bbox: BoundingBox
    support_required: bool | None = None
    unsupported_triangle_count: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def artifact_identity(self):
        if self.file_name != f"part-fdm-{self.instance_id}.stl":
            raise ValueError("FDM part export filename must match its instance ID")
        if (self.support_required is None) != (self.unsupported_triangle_count is None):
            raise ValueError("FDM part support result must include status and triangle count together")
        if self.support_required != (self.unsupported_triangle_count > 0 if self.unsupported_triangle_count is not None else None):
            raise ValueError("FDM part support status must match its triangle count")
        return self


class PartCncExportResult(StrictModel):
    design_version: int = Field(ge=1)
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    file_name: str = Field(min_length=1, max_length=128, pattern=r"^part-cnc-[A-Za-z0-9_-]+\.step$")
    size: int = Field(gt=0, le=50 * 1024 * 1024)
    sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def artifact_identity(self):
        if self.file_name != f"part-cnc-{self.instance_id}.step":
            raise ValueError("CNC part export filename must match its instance ID")
        return self


class GeometryResult(StrictModel):
    protocol_version: Literal["1"]
    design_version: int = Field(ge=1)
    status: Literal["success", "geometry_failure", "rule_failure", "internal_error"]
    kernel: dict[str, str]
    exact: ExactGeometry
    parts: list[GeometryPart]
    bounding_box: BoundingBox | None
    diagnostics: list[str]
    recomputed_feature_ids: list[str]
    sketch_reports: list["SketchSolveReport"] = Field(default_factory=list)
    topology: dict[str, int | str] | None = None
    interferences: list[Interference] | None = None
    clearances: list[Clearance] | None = None
    failed_feature_id: str | None = None
    imported_nodes: list[ImportedNodeResult] = Field(default_factory=list)
    imported_files: list[ImportedFileResult] = Field(default_factory=list)
    flat_pattern: FlatPattern | None = None
    fdm_print: FdmPrintResult | None = None
    part_fdm_exports: list[PartFdmExportResult] = Field(default_factory=list, max_length=128)
    part_cnc_exports: list[PartCncExportResult] = Field(default_factory=list, max_length=128)
    part_sheet_exports: list[PartSheetMetalExportResult] = Field(default_factory=list, max_length=128)


class Pose(StrictModel):
    translation_mm: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    rotation_xyzw: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0, 1.0], min_length=4, max_length=4)

    @model_validator(mode="after")
    def unit_quaternion(self):
        if any(abs(value) > 1_000_000 for value in self.translation_mm):
            raise ValueError("Pose translations cannot exceed 1,000,000 mm")
        if not math.isclose(math.hypot(*self.rotation_xyzw), 1.0, rel_tol=0, abs_tol=1e-8):
            raise ValueError("Pose rotation must be a unit quaternion")
        return self


class Datum(StrictModel):
    datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["point", "axis", "plane", "frame"]
    pose: Pose = Field(default_factory=Pose)
    status: Literal["valid", "invalid"] = "valid"
    invalid_reason: str | None = Field(default=None, min_length=1, max_length=1000)

    @model_validator(mode="after")
    def status_reason(self):
        if (self.status == "invalid") != bool(self.invalid_reason and self.invalid_reason.strip()):
            raise ValueError("Datum validity must match its invalid_reason")
        return self


class PartDefinition(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["manufactured", "purchased", "reference"]
    source_part_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    source_feature_ids: list[str] = Field(default_factory=list, max_length=100)
    import_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    source_node_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    source_has_geometry: bool = False
    manufacturing: ManufacturingSettings | None = None
    datums: list[Datum] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def source_and_datums(self):
        if (self.source_part_id is None) != (not self.source_feature_ids):
            raise ValueError("CAD part source ID and feature references must be set together")
        imported = self.import_id is not None or self.source_node_id is not None
        if (self.import_id is None) != (self.source_node_id is None) or (imported and self.source_part_id is not None):
            raise ValueError("Imported STEP source references must be complete and independent of feature sources")
        if self.source_has_geometry and (not imported or self.kind == "reference"):
            raise ValueError("Only a physical imported part can carry STEP geometry")
        if imported and not self.source_has_geometry and self.kind != "reference":
            raise ValueError("An imported assembly node without geometry must be a reference")
        if self.kind == "purchased" and self.source_part_id is not None:
            raise ValueError("Purchased parts cannot own generated CAD source geometry")
        if self.manufacturing is not None and (self.kind != "manufactured"
                                               or (self.source_part_id is None and not self.source_has_geometry)):
            raise ValueError("Manufacturing settings require a physical manufactured part")
        if len({datum.datum_id for datum in self.datums}) != len(self.datums):
            raise ValueError("Datum IDs must be unique within a part definition")
        if len(set(self.source_feature_ids)) != len(self.source_feature_ids):
            raise ValueError("Part source feature IDs must be unique")
        return self


class PartInstance(StrictModel):
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    pose: Pose = Field(default_factory=Pose)
    parent_instance_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class JointLimits(StrictModel):
    lower: float | None = Field(default=None, ge=-1e9, le=1e9)
    upper: float | None = Field(default=None, ge=-1e9, le=1e9)

    @model_validator(mode="after")
    def ordered_and_nonempty(self):
        if self.lower is None and self.upper is None:
            raise ValueError("At least one joint limit must be set")
        if self.lower is not None and self.upper is not None and self.lower >= self.upper:
            raise ValueError("Joint lower limit must be below its upper limit")
        return self


class JointDrive(StrictModel):
    mode: Literal["position", "velocity", "force", "torque"]
    value: float = Field(ge=-1e12, le=1e12)


class Joint(StrictModel):
    joint_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["fixed", "revolute", "prismatic"]
    parent_instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    child_instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    parent_datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    child_datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    limits: JointLimits | None = None
    drive: JointDrive | None = None
    status: Literal["valid", "invalid"] = "valid"
    invalid_reason: str | None = Field(default=None, min_length=1, max_length=1000)

    @model_validator(mode="after")
    def motion_and_status(self):
        if (self.status == "invalid") != bool(self.invalid_reason and self.invalid_reason.strip()):
            raise ValueError("Joint validity must match its invalid_reason")
        if self.kind == "fixed" and (self.limits is not None or self.drive is not None):
            raise ValueError("Fixed joints cannot have motion limits or drives")
        if self.drive is not None:
            allowed = {"position", "velocity", "torque"} if self.kind == "revolute" else {"position", "velocity", "force"}
            if self.kind == "fixed" or self.drive.mode not in allowed:
                raise ValueError("Joint drive mode does not match its joint type")
            position = self.drive.value if self.drive.mode == "position" else None
            if (position is not None and self.limits is not None
                    and ((self.limits.lower is not None and position < self.limits.lower)
                         or (self.limits.upper is not None and position > self.limits.upper))):
                raise ValueError("Joint position drive must remain inside its limits")
        return self


class StepImport(StrictModel):
    import_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    original_name: str = Field(min_length=1, max_length=128)
    file_name: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+\.step$")
    source_version: int = Field(ge=1)
    size: int = Field(gt=0, le=MAX_STEP_IMPORT_BYTES)
    sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    source_units: list[str] = Field(default_factory=list, max_length=8)
    assumed_unit: Literal["MM", "CM", "M", "KM", "INCH", "FT", "MI", "UM", "NM"] = "MM"
    unit_assumed: bool = True

    @model_validator(mode="after")
    def file_identity(self):
        if self.file_name != f"step-{self.import_id}.step":
            raise ValueError("Imported STEP file names must be derived from their import ID")
        if any(not name or len(name) > 40 for name in self.source_units) or len(set(self.source_units)) != len(self.source_units):
            raise ValueError("STEP source units must be unique non-empty names")
        if self.unit_assumed != (not self.source_units):
            raise ValueError("STEP unit assumption metadata must match its declared units")
        if any(ord(char) < 32 or ord(char) == 127 or char in "/\\" for char in self.original_name):
            raise ValueError("Original STEP filename cannot contain a path or control character")
        return self


class ShellParameters(Dimensions):
    wall_thickness: float = Field(default=2, gt=0, le=100)
    floor_thickness: float = Field(default=2, gt=0, le=100)
    corner_radius: float = Field(default=4, ge=0, le=100)
    draft_angle: float = Field(default=1, ge=0, le=10)

    @model_validator(mode="after")
    def cavity(self):
        if 2 * self.wall_thickness >= min(self.length, self.width) or self.floor_thickness >= self.height:
            raise ValueError("Wall/floor thickness leaves no internal cavity")
        if self.corner_radius >= min(self.length, self.width) / 2:
            raise ValueError("Corner radius must be smaller than half the shell width/length")
        return self


class LidParameters(StrictModel):
    thickness: float = Field(default=2, gt=0, le=100)
    gap: float = Field(default=0.2, ge=0, le=20)
    hole_clearance: float = Field(default=0.4, ge=0, le=10)
    seal_groove_width: float = Field(default=0, ge=0, le=20)
    seal_groove_depth: float = Field(default=0, ge=0, le=20)
    seal_groove_inset: float = Field(default=10, gt=0, le=100)

    @model_validator(mode="after")
    def seal_groove(self):
        if (self.seal_groove_width == 0) != (self.seal_groove_depth == 0):
            raise ValueError("Seal groove width and depth must both be zero or both be positive")
        if self.seal_groove_depth >= self.thickness:
            raise ValueError("Seal groove must not break through the lid")
        return self


class ComponentParameters(Dimensions):
    x: float = Field(ge=-1000, le=1000)
    y: float = Field(ge=-1000, le=1000)
    z: float = Field(ge=-1000, le=1000)


class BossParameters(StrictModel):
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)
    height: float = Field(gt=0, le=1000)
    outer_diameter: float = Field(gt=0, le=100)
    hole_diameter: float = Field(gt=0, le=100)
    screw_shank_diameter: float = Field(default=2.5, gt=0, le=30)
    screw_head_diameter: float = Field(default=5, gt=0, le=50)
    screw_length: float = Field(default=10, gt=0, le=1000)
    min_engagement_length: float = Field(default=6, ge=0, le=1000)

    @model_validator(mode="after")
    def ring(self):
        if self.hole_diameter >= self.outer_diameter:
            raise ValueError("Boss hole must be smaller than its outer diameter")
        if self.screw_head_diameter <= self.screw_shank_diameter:
            raise ValueError("Screw head must be wider than its shank")
        if self.min_engagement_length >= self.screw_length:
            raise ValueError("Minimum screw engagement must be shorter than the screw")
        return self


class RibParameters(StrictModel):
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)
    length: float = Field(gt=0, le=1000)
    thickness: float = Field(gt=0, le=100)
    height: float = Field(gt=0, le=1000)
    axis: Literal["x", "y"]


class OpeningParameters(StrictModel):
    x: float = Field(ge=0, le=1000)
    z: float = Field(ge=0, le=1000)
    width: float = Field(gt=0, le=1000)
    height: float = Field(gt=0, le=1000)
    side: Literal["front", "back"]


class LocatorParameters(StrictModel):
    side: Literal["front", "back", "left", "right"]
    position: float = Field(ge=0, le=1000)
    pin_diameter: float = Field(gt=0, le=20)
    pin_length: float = Field(gt=0, le=1000)
    clearance: float = Field(ge=0, le=5)


class SnapFitParameters(StrictModel):
    side: Literal["front", "back"]
    position: float = Field(ge=0, le=1000)
    beam_width: float = Field(gt=0, le=100)
    beam_thickness: float = Field(gt=0, le=20)
    beam_length: float = Field(gt=0, le=100)
    hook_depth: float = Field(gt=0, le=20)
    hook_height: float = Field(gt=0, le=20)
    hook_overhang: float = Field(gt=0, le=20)
    clearance: float = Field(gt=0, le=5)


class CncStockParameters(Dimensions):
    pass


class CncPocketParameters(StrictModel):
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)
    length: float = Field(gt=0, le=1000)
    width: float = Field(gt=0, le=1000)
    depth: float = Field(gt=0, le=1000)
    corner_radius: float = Field(ge=0, le=500)
    tool_diameter: float = Field(gt=0, le=100)
    tool_length: float = Field(gt=0, le=1000)
    min_wall_thickness: float = Field(gt=0, le=100)

    @model_validator(mode="after")
    def rounded_pocket(self):
        if self.corner_radius >= min(self.length, self.width) / 2:
            raise ValueError("Pocket corner radius must be smaller than half its shortest side")
        return self


class CncCounterboreParameters(StrictModel):
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)
    hole_diameter: float = Field(gt=0, le=100)
    depth: float = Field(gt=0, le=1000)
    tool_length: float = Field(gt=0, le=1000)
    counterbore_diameter: float = Field(default=0, ge=0, le=200)
    counterbore_depth: float = Field(default=0, ge=0, le=100)
    min_edge_distance: float = Field(default=2, ge=0, le=100)

    @model_validator(mode="after")
    def counterbore(self):
        if (self.counterbore_diameter == 0) != (self.counterbore_depth == 0):
            raise ValueError("Counterbore diameter and depth must both be zero or both be positive")
        if self.counterbore_diameter and self.counterbore_diameter <= self.hole_diameter:
            raise ValueError("Counterbore diameter must exceed the drill diameter")
        if self.counterbore_depth >= self.depth:
            raise ValueError("Counterbore depth must be less than the hole depth")
        return self


class SheetMetalBlankParameters(StrictModel):
    length: float = Field(gt=0, le=1000)
    width: float = Field(gt=0, le=1000)
    thickness: float = Field(gt=0, le=100)


class SheetMetalFlangeParameters(StrictModel):
    side: Literal["front", "back", "left", "right"]
    direction: Literal["up", "down"] = "up"
    position: float = Field(ge=0, le=1000)
    length: float = Field(gt=0, le=1000)
    height: float = Field(gt=0, le=1000)
    inside_radius: float = Field(gt=0, le=100)
    corner_relief: float = Field(default=4, ge=0, le=100)


class SheetMetalCutoutParameters(StrictModel):
    shape: Literal["hole", "slot"]
    x: float = Field(ge=0, le=1000)
    y: float = Field(ge=0, le=1000)
    length: float = Field(gt=0, le=1000)
    width: float = Field(gt=0, le=1000)
    corner_radius: float = Field(default=0, ge=0, le=500)
    min_edge_distance: float = Field(default=4, ge=0, le=100)

    @model_validator(mode="after")
    def profile(self):
        if self.shape == "hole" and (self.length != self.width or self.corner_radius != 0):
            raise ValueError("A sheet hole requires equal length and width and no slot corner radius")
        if self.shape == "slot" and (self.length < self.width or self.corner_radius >= self.width / 2):
            raise ValueError("A sheet slot must be longer than wide with a corner radius below half its width")
        return self


class SketchFeatureParameters(StrictModel):
    sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    length: float = Field(gt=0, le=10000)
    reverse: bool = False


class RevolveParameters(StrictModel):
    sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    angle_degrees: float = Field(gt=0, le=360)
    axis: Literal["x", "y"] = "y"
    axis_position: float = Field(ge=-10000, le=10000, default=0)


class EdgeTreatmentParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    size: float = Field(gt=0, le=1000)
    edge_set: Literal["all"] = "all"


class HollowParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    thickness: float = Field(gt=0, le=1000)


class PatternParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    count: int = Field(ge=2, le=100)
    spacing: float = Field(gt=0, le=10000)
    axis: Literal["x", "y", "z"] = "x"


class MirrorParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    plane: Literal["XY", "XZ", "YZ"]
    offset: float = Field(ge=-10000, le=10000, default=0)


class SweepParameters(StrictModel):
    profile_sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    path_sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class LoftParameters(StrictModel):
    section_sketch_ids: list[str] = Field(min_length=2, max_length=8)
    ruled: bool = False

    @model_validator(mode="after")
    def unique_sections(self):
        if len(self.section_sketch_ids) != len(set(self.section_sketch_ids)):
            raise ValueError("Loft section sketch IDs must be unique")
        return self


PARAMETERS = {
    "shell": ShellParameters, "lid": LidParameters, "component": ComponentParameters,
    "boss": BossParameters, "rib": RibParameters, "opening": OpeningParameters, "locator": LocatorParameters,
    "snap_fit": SnapFitParameters, "stock": CncStockParameters,
    "pocket": CncPocketParameters, "counterbore": CncCounterboreParameters,
    "sheet_blank": SheetMetalBlankParameters, "flange": SheetMetalFlangeParameters,
    "sheet_cutout": SheetMetalCutoutParameters,
    "extrude": SketchFeatureParameters, "cut": SketchFeatureParameters, "hole": SketchFeatureParameters,
    "revolve": RevolveParameters, "fillet": EdgeTreatmentParameters, "chamfer": EdgeTreatmentParameters,
    "hollow": HollowParameters,
    "pattern": PatternParameters, "mirror": MirrorParameters,
    "sweep": SweepParameters, "loft": LoftParameters,
}


SketchPoint2 = Annotated[list[float], Field(min_length=2, max_length=2)]


class SketchLine(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["line"]
    start: SketchPoint2
    end: SketchPoint2
    construction: bool = False

    @model_validator(mode="after")
    def valid_segment(self):
        if self.start == self.end or any(abs(v) > 10000 for v in (*self.start, *self.end)):
            raise ValueError("Sketch line must have distinct finite endpoints within ±10000 mm")
        return self


class SketchArc(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["arc"]
    start: SketchPoint2
    through: SketchPoint2
    end: SketchPoint2
    construction: bool = False

    @model_validator(mode="after")
    def valid_arc(self):
        points = (*self.start, *self.through, *self.end)
        area = (self.through[0] - self.start[0]) * (self.end[1] - self.start[1]) - (self.through[1] - self.start[1]) * (self.end[0] - self.start[0])
        if len({tuple(point) for point in (self.start, self.through, self.end)}) != 3 or abs(area) <= 1e-9 or any(abs(v) > 10000 for v in points):
            raise ValueError("Sketch arc requires three distinct non-collinear points within ±10000 mm")
        return self


class SketchCircle(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["circle"]
    center: SketchPoint2
    radius: float = Field(gt=0, le=10000)
    construction: bool = False

    @model_validator(mode="after")
    def valid_center(self):
        if any(abs(v) > 10000 for v in self.center):
            raise ValueError("Sketch circle center must be within ±10000 mm")
        return self


SketchEntity = Annotated[Union[SketchLine, SketchArc, SketchCircle], Field(discriminator="type")]


class SketchConstraint(StrictModel):
    constraint_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: Literal["fixed", "fixed_point", "coincident", "angle", "length", "distance", "radius", "orientation", "arc_angle"]
    entity_ids: list[str] = Field(min_length=1, max_length=2)
    value: float | None = None
    positions: SketchPoint2 | None = None

    @model_validator(mode="after")
    def valid_arguments(self):
        two_entities = self.kind in ("coincident", "angle", "distance")
        if len(self.entity_ids) != (2 if two_entities else 1) or len(set(self.entity_ids)) != len(self.entity_ids):
            raise ValueError("Sketch constraint has the wrong number of entity references")
        needs_value = self.kind in ("fixed_point", "angle", "length", "distance", "radius", "orientation", "arc_angle")
        if needs_value != (self.value is not None):
            raise ValueError("Sketch constraint requires a value only for dimensional constraints")
        if self.kind in ("length", "distance", "radius") and self.value is not None and self.value <= 0:
            raise ValueError("Sketch length, distance and radius must be positive")
        if self.kind == "fixed_point" and self.value is not None and not 0 <= self.value <= 1:
            raise ValueError("Fixed point position must be between 0 and 1")
        if self.kind == "distance" and self.positions is not None and any(not 0 <= p <= 1 for p in self.positions):
            raise ValueError("Distance positions must be between 0 and 1")
        if self.kind != "distance" and self.positions is not None:
            raise ValueError("Only a distance constraint accepts positions")
        if self.kind in ("angle", "orientation", "arc_angle") and self.value is not None and abs(self.value) > 360:
            raise ValueError("Sketch angles must be within ±360 degrees")
        return self


class Sketch(StrictModel):
    sketch_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    plane: Literal["XY", "XZ", "YZ"] = "XY"
    origin: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    entities: list[SketchEntity] = Field(min_length=1, max_length=64)
    constraints: list[SketchConstraint] = Field(default_factory=list, max_length=128)
    created_at: str = Field(default_factory=now)
    modified_at: str = Field(default_factory=now)

    @model_validator(mode="after")
    def references(self):
        if any(abs(value) > 10000 for value in self.origin):
            raise ValueError("Sketch datum origin must be within ±10000 mm")
        ids = [entity.entity_id for entity in self.entities]
        if len(ids) != len(set(ids)):
            raise ValueError("Sketch entity IDs must be unique")
        constraint_ids = [item.constraint_id for item in self.constraints]
        if len(constraint_ids) != len(set(constraint_ids)):
            raise ValueError("Sketch constraint IDs must be unique")
        kinds = {entity.entity_id: entity.type for entity in self.entities}
        for constraint in self.constraints:
            if any(entity_id not in kinds for entity_id in constraint.entity_ids):
                raise ValueError("Sketch constraint references a missing entity")
            types = [kinds[item] for item in constraint.entity_ids]
            if constraint.kind == "orientation" and types != ["line"]:
                raise ValueError("Orientation applies only to a line")
            if constraint.kind == "arc_angle" and types != ["arc"]:
                raise ValueError("Arc angle applies only to an arc")
            if constraint.kind == "radius" and any(item not in ("arc", "circle") for item in types):
                raise ValueError("Radius applies only to an arc or circle")
            if constraint.kind == "angle" and any(item == "circle" for item in types):
                raise ValueError("Angle applies only to lines and arcs")
            if constraint.kind in ("fixed_point", "coincident", "distance") and any(item == "circle" for item in types):
                # shortcut: full circles lack point anchors; add explicit datum points before supporting point constraints.
                raise ValueError("Point constraints on a full circle are not supported")
        return self


def _arc_dimension_profile(sketch, constraint):
    if sketch.plane != "XY" or constraint.kind not in ("radius", "arc_angle"):
        return False
    profile = [item for item in sketch.entities if not item.construction]
    arc = next((item for item in profile
                if item.entity_id == constraint.entity_ids[0] and item.type == "arc"), None)
    if arc is None:
        return False
    chords = [item for item in profile if item.type == "line" and (
        math.dist(arc.start, item.start) <= 1e-7 and math.dist(arc.end, item.end) <= 1e-7
        or math.dist(arc.start, item.end) <= 1e-7 and math.dist(arc.end, item.start) <= 1e-7)]
    if len(chords) != 1:
        return False
    chord = chords[0]
    related = [item for item in sketch.constraints
               if arc.entity_id in item.entity_ids or chord.entity_id in item.entity_ids]
    dimensions = [item for item in related if item.kind in ("radius", "arc_angle")]
    joins = [item for item in related if item.kind == "coincident"]
    if (not 1 <= len(dimensions) <= 2
            or len({item.kind for item in dimensions}) != len(dimensions)
            or constraint.constraint_id not in {item.constraint_id for item in dimensions}
            or len(joins) != 2 or len(related) != 2 + len(dimensions)
            or any(set(item.entity_ids) != {arc.entity_id, chord.entity_id} for item in joins)
            or any(item.entity_ids != [arc.entity_id] or item.value is None for item in dimensions)):
        return False
    return True


def _rectangle_orientation_matches(sketch, constraint):
    if constraint.kind != "orientation":
        return False
    lines = [item for item in sketch.entities if not item.construction and item.type == "line"]
    line = next((item for item in lines if item.entity_id == constraint.entity_ids[0]), None)
    if (len(lines) != 4 or line is None or constraint.value is None
            or abs(constraint.value) >= 360 - 1e-8):
        return False
    degrees = math.degrees(math.atan2(line.end[1] - line.start[1], line.end[0] - line.start[0]))
    return abs(math.remainder(degrees - constraint.value, 360)) <= 1e-5


class Feature(StrictModel):
    feature_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    type: str
    parameters: dict[str, Any]
    depends_on: list[str] = Field(default_factory=list)
    target_definition_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    status: Literal["dirty", "valid", "failed"] = "dirty"
    diagnostics: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=now)
    modified_at: str = Field(default_factory=now)

    @model_validator(mode="after")
    def validate_parameters(self):
        if self.type not in PARAMETERS:
            raise ValueError(f"unsupported_feature: {self.type}")
        self.parameters = PARAMETERS[self.type].model_validate(self.parameters).model_dump()
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError("Duplicate feature dependency")
        return self


class DrawingAnnotation(StrictModel):
    annotation_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100,
                               pattern=r"^[a-zA-Z0-9_-]+$")
    feature_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    parameter: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_]+$")
    sketch_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    constraint_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    brep_part_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    brep_reference_id: str | None = Field(default=None, min_length=69, max_length=69, pattern=r"^brep_[a-f0-9]{64}$")
    brep_design_version: int | None = Field(default=None, ge=1)
    kind: Literal["linear", "angular", "geometric"]
    value: float = Field(gt=0, le=1000)
    symbol: Literal["flatness", "parallelism", "perpendicularity", "position"] | None = None
    datum_ids: list[str] = Field(default_factory=list, max_length=3)
    source_kind: Literal["user_instruction", "standard", "document"]
    source_reference: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def explicit_reference(self):
        self.source_reference = self.source_reference.strip()
        feature_target = self.feature_id is not None and self.parameter is not None
        sketch_target = self.sketch_id is not None and self.constraint_id is not None
        brep_target = (self.brep_part_id is not None and self.brep_reference_id is not None
                       and self.brep_design_version is not None)
        if (sum((feature_target, sketch_target, brep_target)) != 1
                or (self.feature_id is None) != (self.parameter is None)
                or (self.sketch_id is None) != (self.constraint_id is None)
                or (self.brep_part_id is None) != (self.brep_reference_id is None)
                or (self.brep_part_id is None) != (self.brep_design_version is None)):
            raise ValueError("A drawing annotation requires one feature parameter, sketch constraint or B-rep target")
        if (not self.source_reference or any(ord(char) < 32 or ord(char) == 127 for char in self.source_reference)
                or len(set(self.datum_ids)) != len(self.datum_ids)):
            raise ValueError("Drawing annotations require a source and unique datum references")
        if (self.kind == "geometric") != (self.symbol is not None):
            raise ValueError("Only geometric annotations have a geometric symbol")
        if self.kind != "geometric" and self.datum_ids:
            raise ValueError("Only geometric annotations can reference datums")
        if self.symbol == "flatness" and self.datum_ids:
            raise ValueError("Flatness does not reference a datum")
        if self.symbol in ("parallelism", "perpendicularity", "position") and not self.datum_ids:
            raise ValueError("This geometric annotation requires an explicit datum")
        return self


def dependency_order(features: list[Feature]) -> list[str]:
    by_id = {f.feature_id: f for f in features}
    if len(by_id) != len(features):
        raise ValueError("Duplicate feature_id")
    visiting, visited, ordered = set(), set(), []

    def visit(feature_id):
        if feature_id in visiting:
            raise ValueError("cycle_dependency: feature graph must be acyclic")
        if feature_id not in by_id:
            raise ValueError(f"missing_dependency: {feature_id}")
        if feature_id in visited:
            return
        visiting.add(feature_id)
        for parent in by_id[feature_id].depends_on:
            visit(parent)
        visiting.remove(feature_id)
        visited.add(feature_id)
        ordered.append(feature_id)

    for feature_id in by_id:
        visit(feature_id)
    return ordered


def invalidated_features(features: list[Feature], changed: set[str]) -> list[str]:
    dirty = set(changed)
    for feature_id in dependency_order(features):
        feature = next(f for f in features if f.feature_id == feature_id)
        if any(parent in dirty for parent in feature.depends_on):
            dirty.add(feature_id)
    return [feature_id for feature_id in dependency_order(features) if feature_id in dirty]


class Project(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str = Field(default="工业控制器外壳", min_length=1, max_length=100)
    template_id: Literal["blank", "enclosure", "step_import"] = "enclosure"
    design_brief: DesignBrief | None = None
    units: Literal["mm"] = "mm"
    created_at: str = Field(default_factory=now)
    current_version: int = Field(default=1, ge=1)
    status: Literal["needs_review"] = "needs_review"
    spec: Specification = Field(default_factory=Specification)
    rule_set: ManufacturingRuleSet = Field(default_factory=ManufacturingRuleSet)
    features: list[Feature] = Field(default_factory=list, max_length=100)
    sketches: list[Sketch] = Field(default_factory=list, max_length=100)
    part_definitions: list[PartDefinition] = Field(default_factory=list, max_length=1000)
    instances: list[PartInstance] = Field(default_factory=list, max_length=128)
    joints: list[Joint] = Field(default_factory=list, max_length=1000)
    step_imports: list[StepImport] = Field(default_factory=list, max_length=8)
    drawing_annotations: list[DrawingAnnotation] = Field(default_factory=list, max_length=500)
    assembly: list[dict[str, Any]] = Field(default_factory=list)
    geometry: dict[str, Any] | None = None
    checks: list[dict[str, Any]] = Field(default_factory=list)
    history: list[dict[str, Any]] = Field(default_factory=list)
    locked_parameters: list[str] = Field(default_factory=list)
    ai_paused: bool = False

    @model_validator(mode="after")
    def graph(self):
        dependency_order(self.features)
        if len({sketch.sketch_id for sketch in self.sketches}) != len(self.sketches):
            raise ValueError("Sketch IDs must be unique within the project")
        sketch_ids = {sketch.sketch_id for sketch in self.sketches}
        if any(feature.type in ("extrude", "cut") and feature.parameters["sketch_id"] not in sketch_ids for feature in self.features):
            raise ValueError("Sketch feature references a missing sketch")
        feature_ids = {feature.feature_id for feature in self.features}
        if any(feature.type in ("fillet", "chamfer", "hollow", "pattern", "mirror") and feature.parameters["target_feature_id"] not in feature_ids for feature in self.features):
            raise ValueError("Geometric feature references a missing target feature")
        if any(feature.type in ("hollow", "pattern", "mirror") and feature.parameters["target_feature_id"] not in feature.depends_on for feature in self.features):
            raise ValueError("Hollow, pattern and mirror features must depend on their source feature")
        sketch_references = []
        for feature in self.features:
            if feature.type in ("extrude", "cut", "hole", "revolve"):
                sketch_references.append(feature.parameters["sketch_id"])
            elif feature.type == "sweep":
                sketch_references.extend((feature.parameters["profile_sketch_id"], feature.parameters["path_sketch_id"]))
            elif feature.type == "loft":
                sketch_references.extend(feature.parameters["section_sketch_ids"])
        if any(sketch_id not in sketch_ids for sketch_id in sketch_references):
            raise ValueError("Solid feature references a missing sketch")
        definitions = {part.definition_id: part for part in self.part_definitions}
        generated_kinds = {
            feature.feature_id: "reference" if feature.type == "component" else "manufactured"
            for feature in self.features
            if feature.type in ("shell", "lid", "component", "stock")
            or feature.type == "sheet_blank" and feature.target_definition_id is None
        }
        if any(part.source_part_id in generated_kinds
               and part.kind != generated_kinds[part.source_part_id]
               for part in self.part_definitions):
            raise ValueError("Generated part kind must match its source feature")
        if len({item.annotation_id for item in self.drawing_annotations}) != len(self.drawing_annotations):
            raise ValueError("Drawing annotation IDs must be unique")
        annotation_targets = [(("feature", item.feature_id, item.parameter)
                               if item.feature_id is not None else
                               ("sketch", item.sketch_id, item.constraint_id)
                               if item.sketch_id is not None else
                               ("brep", item.brep_part_id, item.brep_reference_id),
                               item.kind, item.symbol, tuple(item.datum_ids))
                              for item in self.drawing_annotations]
        if len(set(annotation_targets)) != len(annotation_targets):
            raise ValueError("A drawing target cannot have duplicate tolerance annotations")
        for annotation in self.drawing_annotations:
            if annotation.brep_reference_id is not None:
                if annotation.brep_design_version > self.current_version:
                    raise ValueError("B-rep annotation cannot target a future design revision")
                if annotation.brep_design_version == self.current_version and self.geometry is not None:
                    part = next((item for item in (self.geometry or {}).get("parts", [])
                                 if item.get("part_id") == annotation.brep_part_id), None)
                    reference = next((item for item in part.get("topology_refs", [])
                                      if item.get("reference_id") == annotation.brep_reference_id), None) if part else None
                    if (self.geometry is None or self.geometry.get("design_version") != self.current_version
                            or reference is None or reference.get("design_version") != self.current_version
                            or not reference.get("selectable")):
                        raise ValueError("B-rep drawing annotation requires a unique selectable current-revision reference")
                is_angle = annotation.kind == "angular"
            elif annotation.feature_id is not None:
                feature = next((item for item in self.features if item.feature_id == annotation.feature_id), None)
                target = feature.parameters.get(annotation.parameter) if feature else None
                if feature is None or type(target) is not float:
                    raise ValueError("Drawing annotation must reference a current numeric feature parameter")
                is_angle = annotation.parameter in {"draft_angle", "angle_degrees"}
            else:
                sketch = next((item for item in self.sketches if item.sketch_id == annotation.sketch_id), None)
                constraint = next((item for item in sketch.constraints
                                   if item.constraint_id == annotation.constraint_id), None) if sketch else None
                entity = next((item for item in sketch.entities
                               if constraint is not None and item.entity_id == constraint.entity_ids[0]), None) if sketch else None
                consumers = ([item for item in self.features if item.type in ("cut", "hole")
                              and item.parameters.get("sketch_id") == sketch.sketch_id]
                             if sketch else [])
                consumer_definition = (definitions.get(consumers[0].target_definition_id)
                                       if len(consumers) == 1 and consumers[0].target_definition_id else None)
                profile = ([item for item in sketch.entities if not item.construction] if sketch else [])
                line_ids = {item.entity_id for item in profile if item.type == "line"}
                dimension_constraints = (bool(sketch and sketch.constraints)
                                         and all(item.kind in ("length", "distance", "angle", "orientation") and item.value is not None
                                              for item in sketch.constraints))
                single_cut = len(consumers) == 1 and consumers[0].type == "cut"
                line_target = (constraint is not None and constraint.kind == "length" and entity is not None
                               and entity.type == "line" and single_cut
                               and dimension_constraints)
                polygon_line_target = (constraint is not None and constraint.kind == "length"
                                       and entity is not None and entity.type == "line"
                                       and entity.entity_id in line_ids
                                       and single_cut)
                line_target = line_target or polygon_line_target
                distance_target = (constraint is not None and constraint.kind == "distance"
                                   and len(profile) == 4 and len(line_ids) == 4
                                   and set(constraint.entity_ids) <= line_ids and single_cut
                                   and dimension_constraints)
                polygon_distance_target = (constraint is not None and constraint.kind == "distance"
                                          and len(line_ids) >= 2
                                          and set(constraint.entity_ids) <= line_ids
                                          and single_cut)
                distance_target = distance_target or polygon_distance_target
                angle_target = (constraint is not None and constraint.kind == "angle"
                                and len(profile) == 4 and len(line_ids) == 4
                                and set(constraint.entity_ids) <= line_ids and single_cut
                                and dimension_constraints)
                polygon_angle_target = (constraint is not None and constraint.kind == "angle"
                                        and len(line_ids) >= 2
                                        and set(constraint.entity_ids) <= line_ids
                                        and single_cut)
                angle_target = angle_target or polygon_angle_target
                orientation_target = (constraint is not None and constraint.kind == "orientation"
                                      and entity is not None and entity.type == "line"
                                      and len(profile) == 4 and len(line_ids) == 4 and single_cut
                                      and dimension_constraints
                                      and _rectangle_orientation_matches(sketch, constraint))
                polygon_orientation_target = (constraint is not None and constraint.kind == "orientation"
                                              and entity is not None and entity.type == "line"
                                              and entity.entity_id in line_ids and single_cut)
                orientation_target = orientation_target or polygon_orientation_target
                circle_target = (constraint is not None and constraint.kind == "radius" and entity is not None
                                 and entity.type == "circle" and len(profile) == 1 and profile[0] == entity
                                 and all(item.kind == "radius" and item.entity_ids == [entity.entity_id]
                                         and item.value is not None
                                         and math.isclose(item.value, constraint.value or 0,
                                                          rel_tol=1e-7, abs_tol=1e-4)
                                         for item in sketch.constraints))
                multiwire_circle_target = (constraint is not None and constraint.kind == "radius"
                                           and entity is not None and entity.type == "circle"
                                           and len(profile) > 1 and single_cut
                                           and all(item.kind == "radius" and item.entity_ids == [entity.entity_id]
                                                   and item.value is not None
                                                   and math.isclose(item.value, constraint.value or 0,
                                                                    rel_tol=1e-7, abs_tol=1e-4)
                                                   for item in sketch.constraints
                                                   if entity.entity_id in item.entity_ids)
                                           and any(item.kind == "radius" and item.entity_ids == [entity.entity_id]
                                                   for item in sketch.constraints))
                arc_target = (constraint is not None and entity is not None and entity.type == "arc"
                              and len(consumers) == 1 and consumers[0].type == "cut"
                              and constraint.kind == "radius" and _arc_dimension_profile(sketch, constraint))
                arc_angle_target = (constraint is not None and entity is not None and entity.type == "arc"
                                    and len(consumers) == 1 and consumers[0].type == "cut"
                                    and constraint.kind == "arc_angle"
                                    and _arc_dimension_profile(sketch, constraint))
                non_xy_arc_target = (sketch is not None and sketch.plane != "XY"
                                     and constraint is not None and entity is not None and entity.type == "arc"
                                     and len(consumers) == 1 and consumers[0].type == "cut"
                                     and constraint.kind in ("radius", "arc_angle"))
                if (consumer_definition is None or consumer_definition.manufacturing is None
                        or consumer_definition.manufacturing.process != "cnc"
                        or not sketch.constraints or not (line_target or distance_target or angle_target
                                                          or circle_target or multiwire_circle_target
                                                          or arc_target or arc_angle_target or non_xy_arc_target
                                                          or orientation_target)):
                    raise ValueError("Sketch annotations require a supported CNC profile dimension or circle/arc target")
                is_angle = constraint.kind in ("angle", "arc_angle", "orientation")
                if annotation.kind != ("angular" if is_angle else "linear") or annotation.symbol is not None or annotation.datum_ids:
                    raise ValueError("Sketch annotations support linear lengths, distances/radii or angular constraints")
            if (annotation.kind == "angular") != is_angle:
                raise ValueError("Drawing annotation units must match the referenced target")
            if annotation.kind == "geometric" and annotation.feature_id is not None:
                definition = definitions.get(feature.target_definition_id)
                if feature.target_definition_id is None:
                    owners = [item for item in self.part_definitions
                              if feature.feature_id in item.source_feature_ids]
                    definition = owners[0] if len(owners) == 1 else None
                valid_datums = {datum.datum_id for datum in definition.datums if datum.status == "valid"} if definition else set()
                if not set(annotation.datum_ids) <= valid_datums:
                    raise ValueError("Geometric annotation must reference valid datums on its target definition")
            if (annotation.kind == "geometric" and annotation.brep_reference_id is not None
                    and annotation.datum_ids and annotation.brep_design_version == self.current_version):
                instance = next((item for item in self.instances if item.instance_id == annotation.brep_part_id), None)
                definition = definitions.get(instance.definition_id) if instance else next(
                    (item for item in self.part_definitions if item.source_part_id == annotation.brep_part_id), None)
                valid_datums = {datum.datum_id for datum in definition.datums if datum.status == "valid"} if definition else set()
                if not set(annotation.datum_ids) <= valid_datums:
                    raise ValueError("Geometric annotation must reference valid datums on its target part")
        stocks = [feature for feature in self.features if feature.type == "stock"]
        if len(definitions) != len(self.part_definitions):
            raise ValueError("Part definition IDs must be unique")
        imports = {item.import_id: item for item in self.step_imports}
        if len(imports) != len(self.step_imports) or any(item.source_version > self.current_version for item in self.step_imports):
            raise ValueError("Imported STEP IDs must be unique and belong to an existing design version")
        if sum(item.size for item in self.step_imports) > 100 * 1024 * 1024:
            raise ValueError("Imported STEP sources exceed the project storage limit")
        source_ids = [part.source_part_id for part in self.part_definitions if part.source_part_id]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("CAD source part IDs must be unique")
        imported_sources = [(part.import_id, part.source_node_id) for part in self.part_definitions if part.import_id]
        if len(imported_sources) != len(set(imported_sources)):
            raise ValueError("Imported STEP nodes must map to one part definition each")
        if any(part.import_id not in imports for part in self.part_definitions if part.import_id):
            raise ValueError("Part definition references a missing STEP file")
        if len({instance.instance_id for instance in self.instances}) != len(self.instances):
            raise ValueError("Part instance IDs must be unique")
        if any(instance.definition_id not in definitions for instance in self.instances):
            raise ValueError("Part instance references a missing definition")
        instances = {instance.instance_id: instance for instance in self.instances}
        if len({joint.joint_id for joint in self.joints}) != len(self.joints):
            raise ValueError("Joint IDs must be unique within a project")
        for joint in self.joints:
            if joint.status == "invalid":
                continue
            parent = instances.get(joint.parent_instance_id)
            child = instances.get(joint.child_instance_id)
            if parent is None or child is None or parent.instance_id == child.instance_id:
                raise ValueError("Valid joints must connect two different current instances")
            parent_definition = definitions[parent.definition_id]
            child_definition = definitions[child.definition_id]
            if parent_definition.kind == "reference" or child_definition.kind == "reference":
                raise ValueError("Joints must connect physical parts")
            parent_datum = next((datum for datum in parent_definition.datums if datum.datum_id == joint.parent_datum_id), None)
            child_datum = next((datum for datum in child_definition.datums if datum.datum_id == joint.child_datum_id), None)
            if parent_datum is None or child_datum is None or parent_datum.status != "valid" or child_datum.status != "valid":
                raise ValueError("Valid joints must reference current valid datums on both parts")
            allowed_datums = {"frame"} if joint.kind == "fixed" else {"axis", "frame"}
            if parent_datum.kind not in allowed_datums or child_datum.kind not in allowed_datums:
                raise ValueError("Joint datum kinds do not match the joint type")
        for instance in self.instances:
            if instance.parent_instance_id is not None:
                parent = instances.get(instance.parent_instance_id)
                definition = definitions[instance.definition_id]
                parent_definition = definitions[parent.definition_id] if parent else None
                if parent is None or not definition.import_id or parent_definition is None or parent_definition.import_id != definition.import_id:
                    raise ValueError("STEP instance hierarchy must reference a node in the same imported file")
            seen, parent_id = {instance.instance_id}, instance.parent_instance_id
            while parent_id is not None:
                if parent_id in seen:
                    raise ValueError("Part instance hierarchy cannot contain cycles")
                seen.add(parent_id)
                parent_id = instances[parent_id].parent_instance_id
        # shortcut: cap solver work at 512 entities per project; raise after representative sketch benchmarks.
        if sum(len(sketch.entities) for sketch in self.sketches) > 512 or sum(len(sketch.constraints) for sketch in self.sketches) > 1024:
            raise ValueError("Project exceeds the current sketch solver budget")
        available_parameters = {f"{feature.feature_id}.{name}" for feature in self.features for name in feature.parameters}
        if len(set(self.locked_parameters)) != len(self.locked_parameters) or not set(self.locked_parameters) <= available_parameters:
            raise ValueError("Locked parameters must uniquely reference current feature parameters")
        if self.geometry and self.geometry.get("design_version") != self.current_version:
            raise ValueError("Geometry belongs to another design version")
        if self.geometry and any(
                reference.get("design_version") != self.current_version
                or reference.get("reference_id") != brep_reference_id(
                    reference.get("design_version"), part.get("part_id"), reference.get("kind"),
                    reference.get("fingerprint"))
                for part in self.geometry.get("parts", [])
                for reference in part.get("topology_refs", [])):
            raise ValueError("B-rep references belong to another design version or part")
        if self.geometry and any(
                isinstance(self.geometry.get(key), dict)
                and self.geometry[key].get("design_version") != self.current_version
                for key in ("flat_pattern", "fdm_print")):
            raise ValueError("Manufacturing output belongs to another design version")
        if self.geometry:
            exports = [PartFdmExportResult.model_validate(item) for item in self.geometry.get("part_fdm_exports", [])]
            if len({item.instance_id for item in exports}) != len(exports):
                raise ValueError("FDM part exports must have unique instance IDs")
            cnc_exports = [PartCncExportResult.model_validate(item) for item in self.geometry.get("part_cnc_exports", [])]
            if len({item.instance_id for item in cnc_exports}) != len(cnc_exports):
                raise ValueError("CNC part exports must have unique instance IDs")
            instances_by_id = {item.instance_id: item for item in self.instances}
            for item in exports:
                instance = instances_by_id.get(item.instance_id)
                definition = definitions.get(item.definition_id)
                if (item.design_version != self.current_version or instance is None
                        or instance.definition_id != item.definition_id or definition is None
                        or definition.kind != "manufactured" or definition.manufacturing is None
                        or definition.manufacturing.process != "fdm"):
                    raise ValueError("FDM part export must match a current manufactured FDM instance")
            for item in cnc_exports:
                instance = instances_by_id.get(item.instance_id)
                definition = definitions.get(item.definition_id)
                if (item.design_version != self.current_version or instance is None
                        or instance.definition_id != item.definition_id or definition is None
                        or definition.kind != "manufactured" or definition.manufacturing is None
                        or definition.manufacturing.process != "cnc"):
                    raise ValueError("CNC part export must match a current manufactured CNC instance")
            sheet_exports = [PartSheetMetalExportResult.model_validate(item)
                             for item in self.geometry.get("part_sheet_exports", [])]
            if len({item.instance_id for item in sheet_exports}) != len(sheet_exports):
                raise ValueError("Sheet metal part exports must have unique instance IDs")
            for item in sheet_exports:
                instance = instances_by_id.get(item.instance_id)
                definition = definitions.get(item.definition_id)
                if (item.design_version != self.current_version or instance is None
                        or instance.definition_id != item.definition_id or definition is None
                        or definition.kind != "manufactured" or definition.manufacturing is None
                        or definition.manufacturing.process != "sheet_metal"):
                    raise ValueError("Sheet metal export must match a current manufactured instance")
        if self.geometry and self.part_definitions:
            expected_instances = {instance.instance_id for instance in self.instances
                                  if definitions[instance.definition_id].source_part_id is not None
                                  or definitions[instance.definition_id].source_has_geometry}
            part_ids = [part.get("part_id") for part in self.geometry.get("parts", [])]
            if len(part_ids) != len(set(part_ids)) or set(part_ids) != expected_instances:
                raise ValueError("CAD geometry parts must match the current generated and imported part instances")
            physical_solids = sum(part.solid_count for part in (
                GeometryPart.model_validate(item) for item in self.geometry.get("parts", [])
            ) if part.kind != "envelope")
            if physical_solids != self.geometry.get("exact", {}).get("solid_count"):
                raise ValueError("CAD exact solid count must match the physical geometry parts")
        if any(check.get("design_version") != self.current_version for check in self.checks):
            raise ValueError("Rule report belongs to another design version")
        for feature in self.features:
            if feature.target_definition_id is not None:
                target_definition = definitions.get(feature.target_definition_id)
                if target_definition is None or not target_definition.source_has_geometry:
                    raise ValueError("Feature target must reference a physical imported part definition")
                cnc_target = (target_definition.manufacturing is not None
                              and target_definition.manufacturing.process == "cnc")
                sheet_target = (target_definition.manufacturing is not None
                                and target_definition.manufacturing.process == "sheet_metal")
                if feature.type not in ("extrude", "cut", "hole") and not (
                        (cnc_target and feature.type in ("pocket", "counterbore"))
                        or (sheet_target and feature.type in ("sheet_blank", "flange", "sheet_cutout"))):
                    raise ValueError("Imported parts accept sketch features, assigned CNC cuts, or assigned sheet features")
                if sheet_target:
                    target_blank = next((item for item in self.features if item.target_definition_id == feature.target_definition_id
                                         and item.type == "sheet_blank"), None)
                    if feature.type == "sheet_blank":
                        if feature.depends_on or sum(item.type == "sheet_blank" and item.target_definition_id == feature.target_definition_id
                                                     for item in self.features) != 1:
                            raise ValueError("An imported sheet part requires one independent sheet blank feature")
                    elif target_blank is None or target_blank.feature_id not in feature.depends_on:
                        raise ValueError("Imported flange and cutout features must depend on their target sheet blank")
                    if feature.type not in ("sheet_blank", "flange", "sheet_cutout"):
                        raise ValueError("A parameterized sheet part can contain only sheet metal features")
            elif feature.type in ("pocket", "counterbore") and (self.step_imports or not stocks):
                raise ValueError("CNC cuts on imported models must target an assigned CNC part")
        shells = [f for f in self.features if f.type == "shell"]
        stocks = [f for f in self.features if f.type == "stock"]
        sheet_blanks = [f for f in self.features if f.type == "sheet_blank" and f.target_definition_id is None]
        if self.spec.process == "cnc" and not stocks and (shells or self.step_imports or self.features):
            raise ValueError("CNC currently requires a stock-based machining model")
        if self.spec.process == "sheet_metal" and not sheet_blanks and (shells or stocks or self.step_imports or self.features):
            raise ValueError("Sheet metal currently requires a sheet blank base feature")
        if sheet_blanks:
            if (len(sheet_blanks) != 1 or shells or stocks or self.step_imports or self.spec.process != "sheet_metal"
                    or sheet_blanks[0].depends_on):
                raise ValueError("Sheet metal requires one independent blank feature in a sheet_metal project")
            for feature in self.features:
                if feature is sheet_blanks[0]:
                    continue
                if feature.type not in ("flange", "sheet_cutout") or sheet_blanks[0].feature_id not in feature.depends_on:
                    raise ValueError("Sheet metal blanks currently accept dependent flange and cutout features only")
            return self
        if stocks:
            if (len(stocks) != 1 or shells or self.step_imports or self.spec.process != "cnc"
                    or stocks[0].depends_on):
                raise ValueError("CNC stock requires one independent stock feature in a CNC project")
            for feature in self.features:
                if feature is stocks[0]:
                    continue
                if feature.type not in ("pocket", "counterbore") or stocks[0].feature_id not in feature.depends_on:
                    raise ValueError("CNC stock currently accepts only dependent pocket and counterbore features")
            return self
        if self.spec.process == "cnc" and shells:
            raise ValueError("CNC machining features require a stock-based CNC project")
        if not shells and not self.step_imports and not self.features:
            if self.sketches or self.part_definitions or self.instances or self.geometry is not None or self.checks:
                raise ValueError("A blank project cannot contain CAD geometry or manufacturing checks")
            return self
        if len(shells) > 1 or (not shells and not self.step_imports):
            raise ValueError("A project requires one parametric shell or an imported STEP assembly")
        if not shells:
            if any(feature.target_definition_id is None for feature in self.features):
                raise ValueError("Features in a STEP-only project must target an imported part")
            return self
        shell = shells[0]
        if shell.depends_on:
            raise ValueError("Shell must be a root feature")
        if sum(f.type == "lid" for f in self.features) > 1:
            raise ValueError("Only one lid is supported")
        lids = [f for f in self.features if f.type == "lid"]
        locators = [f for f in self.features if f.type == "locator"]
        lid_features = [*locators, *(f for f in self.features if f.type == "snap_fit")]
        if lid_features and (not lids or any(not {shell.feature_id, lids[0].feature_id} <= set(f.depends_on) for f in lid_features)):
            raise ValueError("Lid locating and snap features require dependencies on both the shell and lid")
        for f in self.features:
            if f is not shell and f.target_definition_id is None and shell.feature_id not in f.depends_on:
                raise ValueError(f"{f.feature_id} must depend on shell {shell.feature_id}")
        return self


def default_project(name: str = "工业控制器外壳") -> Project:
    features = [
        Feature(feature_id="shell", name="下壳", type="shell", parameters={"length": 150, "width": 100, "height": 40, "draft_angle": 1}),
        Feature(feature_id="lid", name="独立盖板", type="lid", parameters={}, depends_on=["shell"]),
        Feature(feature_id="pcb", name="PCB 包络", type="component", parameters={"x": 18, "y": 18, "z": 7, "length": 82, "width": 50, "height": 10}, depends_on=["shell"]),
        Feature(feature_id="battery", name="电池包络", type="component", parameters={"x": 105, "y": 24, "z": 7, "length": 27, "width": 48, "height": 20}, depends_on=["shell"]),
    ]
    for index, (x, y) in enumerate([(10, 10), (140, 10), (10, 90), (140, 90)], 1):
        features.append(Feature(feature_id=f"boss-{index}", name=f"螺丝柱 {index}", type="boss", parameters={"x": x, "y": y, "height": 9, "outer_diameter": 7, "hole_diameter": 3, "screw_shank_diameter": 2.5, "screw_head_diameter": 5, "screw_length": 10, "min_engagement_length": 6}, depends_on=["shell"]))
    features.extend([
        Feature(feature_id="locator-front", name="前定位销", type="locator", parameters={"side": "front", "position": 50, "pin_diameter": 1, "pin_length": 3.5, "clearance": 0.2}, depends_on=["shell", "lid"]),
        Feature(feature_id="locator-back", name="后定位销", type="locator", parameters={"side": "back", "position": 100, "pin_diameter": 1, "pin_length": 3.5, "clearance": 0.2}, depends_on=["shell", "lid"]),
    ])
    return Project(name=name, features=features)


def joint_topology(instances: list[PartInstance], joints: list[Joint]) -> dict:
    adjacency: dict[str, list[tuple[str, str]]] = {}
    active = [joint for joint in joints if joint.status == "valid"]
    for joint in active:
        adjacency.setdefault(joint.parent_instance_id, []).append((joint.child_instance_id, joint.joint_id))
        adjacency.setdefault(joint.child_instance_id, []).append((joint.parent_instance_id, joint.joint_id))
    remaining = set(adjacency)
    components = []
    while remaining:
        root = min(remaining)
        stack, nodes, edges = [root], set(), set()
        while stack:
            current = stack.pop()
            if current in nodes:
                continue
            nodes.add(current)
            remaining.discard(current)
            for neighbor, joint_id in adjacency[current]:
                edges.add(joint_id)
                if neighbor not in nodes:
                    stack.append(neighbor)
        components.append({
            "instance_ids": sorted(nodes), "joint_ids": sorted(edges),
            "topology": "closed" if len(edges) >= len(nodes) else "open",
        })
    return {
        "components": components,
        "unconnected_instance_ids": sorted({item.instance_id for item in instances} - set(adjacency)),
        "invalid_joint_ids": sorted(joint.joint_id for joint in joints if joint.status == "invalid"),
    }

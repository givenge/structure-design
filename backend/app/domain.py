from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from typing import Annotated, Any, Literal, Union
from uuid import uuid4

from pydantic import Field, model_serializer, model_validator

from .base import StrictModel
from .expressions import NamedParameter, Quantity, UNITS, expression_references, resolve_parameter_expressions
from .arc_geometry import validate_arc_support
from .materials import ManufacturingSettings, SheetMetalBendData

MAX_STEP_IMPORT_BYTES = 50 * 1024 * 1024
TopologySourceKey = Annotated[str, Field(pattern=r"^topo_[a-f0-9]{64}$")]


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


class DerivedEdgePoint(StrictModel):
    point_role: Literal["endpoint", "center"]
    point_mm: list[float] = Field(min_length=3, max_length=3)
    endpoint_source_key: TopologySourceKey | None = None
    source_status: Literal["unique", "ambiguous", "untracked"]

    @model_validator(mode="after")
    def point_identity(self):
        if (self.point_role == "center" and self.endpoint_source_key is not None
                or self.point_role == "endpoint" and self.source_status == "unique" and self.endpoint_source_key is None):
            raise ValueError("A derived endpoint requires its vertex identity; a circle center has no endpoint identity")
        return self


def derived_edge_point(reference, point_role, endpoint_source_key=None):
    if (reference.get("kind") != "edge" or not reference.get("selectable")
            or reference.get("source_status") != "unique" or len(reference.get("source_keys", [])) != 1
            or point_role not in ("endpoint", "center")
            or (point_role == "center" and (reference.get("geometry_type") != "CIRCLE" or endpoint_source_key is not None))
            or (point_role == "endpoint" and endpoint_source_key is None)):
        return None
    matches = [point for point in reference.get("derived_points", [])
               if point.get("point_role") == point_role and point.get("endpoint_source_key") == endpoint_source_key
               and point.get("source_status") == "unique"]
    return matches[0] if len(matches) == 1 else None


class BrepReference(StrictModel):
    reference_id: str = Field(min_length=69, max_length=69, pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")
    design_version: int = Field(ge=1)
    kind: Literal["face", "edge", "vertex"]
    geometry_type: str = Field(min_length=1, max_length=32)
    point_mm: list[float] = Field(min_length=3, max_length=3)
    normal: list[float] | None = Field(default=None, min_length=3, max_length=3)
    area_mm2: float | None = Field(default=None, ge=0)
    length_mm: float | None = Field(default=None, ge=0)
    selectable: bool
    source_keys: list[TopologySourceKey] = Field(default_factory=list, max_length=1024)
    source_status: Literal["unique", "ambiguous", "untracked"] = "untracked"
    derived_points: list[DerivedEdgePoint] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def source_identity(self):
        if self.derived_points and self.kind != "edge":
            raise ValueError("Only an edge can contain derived endpoints or a circle center")
        if sum(point.point_role == "endpoint" for point in self.derived_points) > 2:
            raise ValueError("An edge has at most two derived endpoints")
        identities = [(point.point_role, point.endpoint_source_key) for point in self.derived_points
                      if point.source_status == "unique" or point.point_role == "center"]
        if len(set(identities)) != len(identities):
            raise ValueError("Derived edge point identities must not repeat")
        if any(point.point_role == "center" and self.geometry_type != "CIRCLE" for point in self.derived_points):
            raise ValueError("Only a CIRCLE edge has a derived circle center")
        if any(point.source_status == "unique" for point in self.derived_points) and (
                not self.selectable or self.source_status != "unique"):
            raise ValueError("A unique derived point requires a unique selectable parent edge")
        if self.kind == "vertex" and (self.geometry_type != "VERTEX" or self.normal is not None
                                     or self.area_mm2 is not None or self.length_mm is not None):
            raise ValueError("B-rep vertex references contain a point without face or edge measurements")
        if len(set(self.source_keys)) != len(self.source_keys):
            raise ValueError("Topology source keys must not repeat")
        if ((self.source_status == "untracked") != (not self.source_keys)
                or self.source_status == "unique" and len(self.source_keys) != 1):
            raise ValueError("Topology source status must match its proven source keys")
        return self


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
        source_counts = {}
        for item in references:
            for key in item.source_keys:
                source_counts[(item.kind, key)] = source_counts.get((item.kind, key), 0) + 1
        if any(item.source_status == "unique" and source_counts[(item.kind, item.source_keys[0])] != 1
               for item in references):
            raise ValueError("A split topology source cannot be marked unique")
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


class FeatureBounds(StrictModel):
    feature_id: str
    part_id: str
    bbox: BoundingBox


class ChannelPortMeasurement(StrictModel):
    port_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_index: str = Field(min_length=1, max_length=220)
    center_mm: list[float] | None = Field(default=None, min_length=3, max_length=3)
    outward_normal: list[float] | None = Field(default=None, min_length=3, max_length=3)
    opening_diameter_mm: float | None = Field(default=None, gt=0, le=10000)
    bore_diameter_mm: float | None = Field(default=None, gt=0, le=10000)
    seat_diameter_mm: float | None = Field(default=None, gt=0, le=10000)
    seat_length_mm: float | None = Field(default=None, gt=0, le=10000)
    target_bore_diameter_mm: float | None = Field(default=None, gt=0, le=10000)
    target_seat_diameter_mm: float | None = Field(default=None, gt=0, le=10000)
    target_seat_length_mm: float | None = Field(default=None, gt=0, le=10000)
    status: Literal["pass", "fail", "not_checked"]

    @model_validator(mode="after")
    def target_matches_measurement(self):
        values = ((self.target_bore_diameter_mm, self.bore_diameter_mm),
                  (self.target_seat_diameter_mm, self.seat_diameter_mm),
                  (self.target_seat_length_mm, self.seat_length_mm))
        mismatches = [target for target, measured in values if target is not None and measured is not None
                      and abs(target - measured) > max(1e-4, target * 1e-7)]
        missing = any(target is not None and measured is None for target, measured in values)
        if ((self.status == "pass" and (missing or mismatches or self.center_mm is None or self.outward_normal is None))
                or (self.status == "fail" and not mismatches)
                or (self.status == "not_checked" and mismatches)):
            raise ValueError("Channel port status must match its measured target dimensions")
        return self


class ChannelConnectivityCheck(StrictModel):
    channel_group_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    feature_ids: list[str] = Field(min_length=1, max_length=100)
    connected_component_count: int | None = Field(default=None, ge=0, le=100)
    status: Literal["connected", "disconnected", "not_checked"]
    external_port_count: int | None = Field(default=None, ge=0, le=100)
    expected_port_count: int | None = Field(default=None, ge=1, le=100)
    port_measurements: list[ChannelPortMeasurement] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def status_matches_components(self):
        if (self.status == "connected" and self.connected_component_count != 1
                or self.status == "disconnected" and (self.connected_component_count is None or self.connected_component_count < 2)
                or self.status == "not_checked" and self.connected_component_count is not None):
            raise ValueError("Channel connectivity status must match its measured component count")
        if len({item.port_id for item in self.port_measurements}) != len(self.port_measurements):
            raise ValueError("Channel port IDs must be unique within a geometry report")
        if (self.external_port_count is None
                and any(item.status != "not_checked" for item in self.port_measurements)):
            raise ValueError("Unmeasured external port geometry cannot pass or fail a port target")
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


class SketchPlaneFrame(StrictModel):
    origin_mm: list[float] = Field(min_length=3, max_length=3)
    x_dir: list[float] = Field(min_length=3, max_length=3)
    normal: list[float] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def orthonormal(self):
        x_length, n_length = math.hypot(*self.x_dir), math.hypot(*self.normal)
        dot = sum(left * right for left, right in zip(self.x_dir, self.normal))
        if not math.isclose(x_length, 1, rel_tol=0, abs_tol=1e-8) or not math.isclose(n_length, 1, rel_tol=0, abs_tol=1e-8) or abs(dot) > 1e-8:
            raise ValueError("Sketch plane axes must be orthonormal")
        return self


class SketchReferenceDimension(StrictModel):
    constraint_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: Literal["length", "radius", "diameter", "distance", "horizontal_distance", "vertical_distance",
                  "angle", "orientation", "arc_angle"]
    value: float


class SketchSolveReport(StrictModel):
    sketch_id: str
    plane: Literal["XY", "XZ", "YZ"]
    origin: list[float] = Field(min_length=3, max_length=3)
    plane_frame: SketchPlaneFrame | None = None
    datum_definition_id: str | None = None
    datum_id: str | None = None
    status: Literal["fully_constrained", "underconstrained", "overconstrained", "contradictory", "invalid_geometry"]
    degrees_of_freedom: int = Field(ge=0)
    redundant_constraints: int = Field(default=0, ge=0)
    entity_count: int = Field(ge=0)
    constraint_count: int = Field(ge=0)
    wire_count: int = Field(ge=0)
    closed_wire_count: int = Field(ge=0)
    diagnostics: list[str] = Field(default_factory=list)
    reference_dimensions: list[SketchReferenceDimension] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def valid_reference_dimensions(self):
        ids = [item.constraint_id for item in self.reference_dimensions]
        if len(ids) != len(set(ids)):
            raise ValueError("Reference dimension IDs must be unique")
        if self.status in ("contradictory", "invalid_geometry") and ids:
            raise ValueError("Failed sketch reports cannot contain reference measurements")
        return self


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


class DatumSourcePlane(StrictModel):
    normal: list[float] = Field(min_length=3, max_length=3)
    offset_mm: float

    @model_validator(mode="after")
    def unit_normal(self):
        if not math.isclose(math.hypot(*self.normal), 1.0, rel_tol=0, abs_tol=1e-8):
            raise ValueError("Datum source plane normal must be unit length")
        return self


class DatumRecovery(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_key: TopologySourceKey | None = None
    status: Literal["unique", "ambiguous", "missing", "untracked"]
    reason: str | None = Field(default=None, max_length=1000)
    pose: "Pose | None" = None
    source_plane: DatumSourcePlane | None = None
    source_point_mm: list[float] | None = Field(default=None, min_length=3, max_length=3)
    fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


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
    feature_bounds: list[FeatureBounds] = Field(default_factory=list, max_length=12_800)
    channel_checks: list[ChannelConnectivityCheck] = Field(default_factory=list, max_length=100)
    datum_recoveries: list[DatumRecovery] = Field(default_factory=list, max_length=128_000)
    projection_sketches: list["Sketch"] = Field(default_factory=list, max_length=100)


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


class BrepDatumSource(StrictModel):
    part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    reference_id: str = Field(min_length=69, max_length=69, pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")
    design_version: int = Field(ge=1)
    topology_origin: TopologyOrigin | None = None
    kind: Literal["face", "vertex", "edge"] = "face"
    source_key: TopologySourceKey | None = None
    source_plane: DatumSourcePlane | None = None
    source_point_mm: list[float] | None = Field(default=None, min_length=3, max_length=3)
    point_role: Literal["endpoint", "center"] | None = None
    endpoint_source_key: TopologySourceKey | None = None

    @model_validator(mode="after")
    def attachment_kind(self):
        if self.topology_origin is not None and self.topology_origin.design_version != self.design_version:
            raise ValueError("Datum source origin must identify its saved source revision")
        if (self.kind == "face" and self.source_point_mm is not None
                or self.kind != "face" and self.source_plane is not None):
            raise ValueError("A datum attachment contains only the geometry of its source kind")
        if (self.kind == "edge" and (self.point_role is None
                                     or (self.point_role == "endpoint") != (self.endpoint_source_key is not None))
                or self.kind != "edge" and (self.point_role is not None or self.endpoint_source_key is not None)):
            raise ValueError("An edge point source requires an explicit circle center or named endpoint")
        return self


class Datum(StrictModel):
    datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["point", "axis", "plane", "frame"]
    pose: Pose = Field(default_factory=Pose)
    topology_source: BrepDatumSource | None = None
    status: Literal["valid", "invalid"] = "valid"
    invalid_reason: str | None = Field(default=None, min_length=1, max_length=1000)

    @model_validator(mode="after")
    def status_reason(self):
        if (self.status == "invalid") != bool(self.invalid_reason and self.invalid_reason.strip()):
            raise ValueError("Datum validity must match its invalid_reason")
        if self.topology_source is not None and self.kind != (
                "plane" if self.topology_source.kind == "face" else "point"):
            raise ValueError("B-rep datum sources bind faces to planes and vertices or derived edge points to points")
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


class AssemblyMate(StrictModel):
    mate_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["coincident", "coaxial", "distance", "angle"]
    parent_instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    child_instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    parent_datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    child_datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    value: float | None = Field(default=None, ge=0, le=1_000_000)
    status: Literal["valid", "invalid"] = "valid"
    invalid_reason: str | None = Field(default=None, min_length=1, max_length=1000)

    @model_validator(mode="after")
    def kind_and_value(self):
        if (self.status == "invalid") != bool(self.invalid_reason and self.invalid_reason.strip()):
            raise ValueError("Mate validity must match its invalid_reason")
        if (self.kind in ("distance", "angle")) != (self.value is not None):
            raise ValueError("Distance and angle mates require a value; other mates do not")
        if self.kind == "angle" and self.value is not None and self.value > 180:
            raise ValueError("Mate angle must be between 0 and 180 degrees")
        return self


class MateResidual(StrictModel):
    mate_id: str
    position_error_mm: float | None = Field(default=None, ge=0)
    angle_error_degrees: float | None = Field(default=None, ge=0, le=180)


class MateSolveReport(StrictModel):
    status: Literal["solved", "underconstrained", "overconstrained", "conflict", "no_mates", "invalid"]
    source_version: int = Field(ge=1)
    design_version: int = Field(ge=1)
    locked_instance_ids: list[str] = Field(default_factory=list, max_length=128)
    degrees_of_freedom: int = Field(ge=0, le=768)
    maximum_position_error_mm: float = Field(ge=0)
    maximum_angle_error_degrees: float = Field(ge=0, le=180)
    residuals: list[MateResidual] = Field(default_factory=list, max_length=2000)
    diagnostics: list[str] = Field(default_factory=list, max_length=20)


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


class ChannelParameters(StrictModel):
    channel_group_id: str = Field(default="", max_length=100, pattern=r"^(?:|[A-Za-z0-9_-]+)$")
    channel_port_id: str = Field(default="", max_length=100, pattern=r"^(?:|[A-Za-z0-9_-]+)$")
    channel_expected_port_count: int | None = Field(default=None, ge=1, le=100)
    channel_bore_diameter_target_mm: float | None = Field(default=None, gt=0, le=10000)
    channel_seat_diameter_target_mm: float | None = Field(default=None, gt=0, le=10000)
    channel_seat_length_target_mm: float | None = Field(default=None, gt=0, le=10000)

    @model_validator(mode="after")
    def channel_targets(self):
        port_dimensions = (self.channel_bore_diameter_target_mm, self.channel_seat_diameter_target_mm,
                           self.channel_seat_length_target_mm)
        has_dimensions = any(value is not None for value in port_dimensions)
        if not self.channel_group_id and (self.channel_port_id or self.channel_expected_port_count or has_dimensions):
            raise ValueError("Channel port targets require a channel group")
        if bool(self.channel_port_id) != has_dimensions:
            raise ValueError("A channel port ID and at least one target dimension must be set together")
        if ((self.channel_seat_diameter_target_mm is None) != (self.channel_seat_length_target_mm is None)
                or self.channel_bore_diameter_target_mm is not None
                and self.channel_seat_diameter_target_mm is not None
                and self.channel_seat_diameter_target_mm <= self.channel_bore_diameter_target_mm):
            raise ValueError("A channel seat requires diameter and length, and must exceed the bore diameter")
        return self


class SketchFeatureParameters(ChannelParameters):
    sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    length: float = Field(gt=0, le=10000)
    reverse: bool = False


class RevolveParameters(ChannelParameters):
    sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    angle_degrees: float = Field(gt=0, le=360)
    axis: Literal["x", "y"] = "y"
    axis_position: float = Field(ge=-10000, le=10000, default=0)
    operation: Literal["add", "cut"] = "add"
    target_feature_id: str = Field(default="", max_length=100, pattern=r"^(?:|[a-zA-Z0-9_-]+)$")

    @model_validator(mode="after")
    def cut_target(self):
        if self.operation == "cut" and not self.target_feature_id:
            raise ValueError("A subtractive revolve requires a target feature")
        if self.operation == "add" and self.target_feature_id:
            raise ValueError("An additive revolve cannot declare a cut target")
        return self


class EdgeTreatmentParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    size: float = Field(gt=0, le=1000)
    edge_set: Literal["all", "selected", "face"] = "all"
    edge_reference_id: str = Field(default="", pattern=r"^(?:|brep_[a-f0-9]{64})$")
    edge_fingerprint: str = Field(default="", pattern=r"^(?:|[a-f0-9]{64})$")
    edge_part_id: str = Field(default="", max_length=100, pattern=r"^(?:|[A-Za-z0-9_-]+)$")
    topology_design_version: int = Field(default=0, ge=0)
    edge_source_key: str = Field(default="", pattern=r"^(?:|topo_[a-f0-9]{64})$")
    face_reference_id: str = Field(default="", pattern=r"^(?:|brep_[a-f0-9]{64})$")
    face_fingerprint: str = Field(default="", pattern=r"^(?:|[a-f0-9]{64})$")
    face_part_id: str = Field(default="", max_length=100, pattern=r"^(?:|[A-Za-z0-9_-]+)$")
    face_topology_design_version: int = Field(default=0, ge=0)
    face_source_key: str = Field(default="", pattern=r"^(?:|topo_[a-f0-9]{64})$")

    @model_validator(mode="after")
    def selected_topology(self):
        edge_values = (self.edge_reference_id, self.edge_fingerprint, self.edge_part_id)
        face_values = (self.face_reference_id, self.face_fingerprint, self.face_part_id)
        if self.edge_set == "selected":
            if (not all(edge_values) or self.topology_design_version < 1 or any(face_values)
                    or self.face_topology_design_version or self.face_source_key):
                raise ValueError("A selected edge requires a version-bound B-rep reference")
            if self.edge_reference_id != brep_reference_id(self.topology_design_version, self.edge_part_id,
                                                            "edge", self.edge_fingerprint):
                raise ValueError("Selected edge ID must match its part, version and fingerprint")
        elif self.edge_set == "face":
            if (not all(face_values) or self.face_topology_design_version < 1 or any(edge_values)
                    or self.topology_design_version or self.edge_source_key):
                raise ValueError("A selected face requires a version-bound B-rep reference")
            if self.face_reference_id != brep_reference_id(self.face_topology_design_version, self.face_part_id,
                                                            "face", self.face_fingerprint):
                raise ValueError("Selected face ID must match its part, version and fingerprint")
        elif (any(edge_values) or self.topology_design_version or any(face_values) or self.face_topology_design_version
              or self.edge_source_key or self.face_source_key):
            raise ValueError("All-edge treatment cannot also specify a selected B-rep target")
        return self


class HollowParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    thickness: float = Field(gt=0, le=1000)
    direction: Literal["inward", "outward"] = "inward"
    face_reference_id: str = Field(default="", pattern=r"^(?:|brep_[a-f0-9]{64})$")
    face_fingerprint: str = Field(default="", pattern=r"^(?:|[a-f0-9]{64})$")
    face_part_id: str = Field(default="", max_length=100, pattern=r"^(?:|[A-Za-z0-9_-]+)$")
    face_topology_design_version: int = Field(default=0, ge=0)
    face_source_key: str = Field(default="", pattern=r"^(?:|topo_[a-f0-9]{64})$")

    @model_validator(mode="after")
    def selected_opening_face(self):
        values = (self.face_reference_id, self.face_fingerprint, self.face_part_id)
        if any(values) or self.face_topology_design_version or self.face_source_key:
            if not all(values) or self.face_topology_design_version < 1:
                raise ValueError("A selected opening face requires a version-bound B-rep reference")
            if self.face_reference_id != brep_reference_id(self.face_topology_design_version, self.face_part_id,
                                                            "face", self.face_fingerprint):
                raise ValueError("Selected opening face ID must match its part, version and fingerprint")
        return self


class DraftParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    angle_degrees: float = Field(gt=-10, lt=10)
    face_reference_id: str = Field(min_length=69, max_length=69, pattern=r"^brep_[a-f0-9]{64}$")
    face_fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")
    face_part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    face_topology_design_version: int = Field(ge=1)
    face_source_key: str = Field(default="", pattern=r"^(?:|topo_[a-f0-9]{64})$")
    axis_datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    neutral_plane_datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def selected_face_matches(self):
        if self.angle_degrees == 0:
            raise ValueError("Draft angle must be nonzero")
        if self.face_reference_id != brep_reference_id(self.face_topology_design_version, self.face_part_id,
                                                        "face", self.face_fingerprint):
            raise ValueError("Selected draft face ID must match its part, version and fingerprint")
        return self


class PatternParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    count: int = Field(ge=2, le=100)
    spacing: float = Field(gt=0, le=10000)
    axis: Literal["x", "y", "z"] = "x"
    mode: Literal["linear", "rectangular", "circular"] = "linear"
    row_count: int = Field(default=1, ge=1, le=100)
    row_spacing: float = Field(default=10, gt=0, le=10000)
    datum_id: str = Field(default="", max_length=100, pattern=r"^(?:|[A-Za-z0-9_-]+)$")
    angle_degrees: float = Field(default=360, gt=0, le=360)

    @model_validator(mode="after")
    def pattern_datum(self):
        if self.mode == "linear" and self.datum_id:
            raise ValueError("Linear patterns do not use a datum")
        if self.mode == "rectangular" and (not self.datum_id or self.row_count < 2):
            raise ValueError("A rectangular pattern requires a plane datum and at least two rows")
        if self.mode == "rectangular" and self.count * self.row_count > 100:
            raise ValueError("A rectangular pattern is limited to 100 total instances")
        if self.mode == "circular" and not self.datum_id:
            raise ValueError("A circular pattern requires an axis datum")
        return self


class MirrorParameters(StrictModel):
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    plane: Literal["XY", "XZ", "YZ"]
    offset: float = Field(ge=-10000, le=10000, default=0)


class BooleanParameters(StrictModel):
    operation: Literal["fuse", "common", "cut", "split"]
    target_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    tool_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")

    @model_validator(mode="after")
    def distinct_bodies(self):
        if self.target_feature_id == self.tool_feature_id:
            raise ValueError("Boolean target and tool must be different bodies")
        return self


class SweepParameters(ChannelParameters):
    profile_sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    path_sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    operation: Literal["add", "cut"] = "add"
    target_feature_id: str = Field(default="", max_length=100, pattern=r"^(?:|[a-zA-Z0-9_-]+)$")

    @model_validator(mode="after")
    def cut_target(self):
        if self.operation == "cut" and not self.target_feature_id:
            raise ValueError("A subtractive sweep requires a target feature")
        if self.operation == "add" and self.target_feature_id:
            raise ValueError("An additive sweep cannot declare a cut target")
        return self


class LoftParameters(ChannelParameters):
    section_sketch_ids: list[str] = Field(min_length=2, max_length=8)
    ruled: bool = False
    operation: Literal["add", "cut"] = "add"
    target_feature_id: str = Field(default="", max_length=100, pattern=r"^(?:|[a-zA-Z0-9_-]+)$")

    @model_validator(mode="after")
    def unique_sections(self):
        if len(self.section_sketch_ids) != len(set(self.section_sketch_ids)):
            raise ValueError("Loft section sketch IDs must be unique")
        if self.operation == "cut" and not self.target_feature_id:
            raise ValueError("A subtractive loft requires a target feature")
        if self.operation == "add" and self.target_feature_id:
            raise ValueError("An additive loft cannot declare a cut target")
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
    "hollow": HollowParameters, "draft": DraftParameters,
    "pattern": PatternParameters, "mirror": MirrorParameters,
    "boolean": BooleanParameters,
    "sweep": SweepParameters, "loft": LoftParameters,
}

FEATURE_PARAMETER_UNITS = {
    kind: {name: ("deg" if name in ("draft_angle", "angle_degrees") else
                  "scalar" if name in ("count", "row_count", "channel_expected_port_count") else "mm")
           for name, schema in model.model_json_schema()["properties"].items()
           if name not in ("topology_design_version", "face_topology_design_version")
           and any(option.get("type") in ("number", "integer")
                   for option in schema.get("anyOf", [schema]))}
    for kind, model in PARAMETERS.items()
}
SKETCH_CONSTRAINT_UNITS = {
    **dict.fromkeys(("length", "distance", "horizontal_distance", "vertical_distance", "radius", "diameter", "offset"), "mm"),
    **dict.fromkeys(("angle", "orientation", "arc_angle"), "deg"), "fixed_point": "scalar",
}


class ParameterBinding(StrictModel):
    target: Literal["feature", "sketch_constraint"]
    target_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    field: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    expression: str = Field(min_length=1, max_length=512)

SOLID_ROOT_TYPES = frozenset(("extrude", "revolve", "sweep", "loft"))


SketchPoint2 = Annotated[list[float], Field(min_length=2, max_length=2)]


class SketchPoint(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["point"]
    position: SketchPoint2
    construction: Literal[True] = True

    @model_validator(mode="after")
    def valid_position(self):
        if any(abs(v) > 10000 for v in self.position):
            raise ValueError("Sketch reference point must be within ±10000 mm")
        return self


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


class SketchCircleSupport(StrictModel):
    center_mm: SketchPoint2
    radius_mm: float = Field(gt=0)


class SketchArc(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["arc"]
    start: SketchPoint2
    through: SketchPoint2
    end: SketchPoint2
    support_circle: SketchCircleSupport
    construction: bool = False

    @model_validator(mode="after")
    def valid_arc(self):
        if not validate_arc_support(self.start, self.through, self.end, self.support_circle.model_dump()):
            raise ValueError("Sketch arc requires distinct non-collinear points within ±10000 mm and actual support agreement within 1e-9 mm")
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


class SketchEllipse(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["ellipse"]
    center: SketchPoint2
    major_radius: float = Field(gt=0, le=10000)
    minor_radius: float = Field(gt=0, le=10000)
    rotation_degrees: float = Field(ge=-360, le=360)
    construction: bool = False

    @model_validator(mode="after")
    def valid_ellipse(self):
        if any(abs(v) > 10000 for v in self.center) or self.major_radius <= self.minor_radius + 1e-9:
            raise ValueError("Sketch ellipse requires a distinct major axis and center within ±10000 mm")
        return self


class SketchSpline(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["spline"]
    control_points: list[SketchPoint2] = Field(min_length=4, max_length=32)
    construction: bool = False

    @model_validator(mode="after")
    def valid_spline(self):
        points = [tuple(point) for point in self.control_points]
        if len(points) != len(set(points)) or any(not math.isfinite(value) or abs(value) > 10000
                                                   for point in self.control_points for value in point):
            raise ValueError("A periodic sketch spline needs four or more distinct control points within ±10000 mm")
        return self


SketchEntity = Annotated[Union[SketchPoint, SketchLine, SketchArc, SketchCircle, SketchEllipse, SketchSpline], Field(discriminator="type")]


class SketchLinearPattern(StrictModel):
    source_count: int = Field(ge=1, le=32)
    step_mm: SketchPoint2

    @model_validator(mode="after")
    def valid_step(self):
        if any(abs(value) > 10000 for value in self.step_mm) or math.hypot(*self.step_mm) <= 1e-9:
            raise ValueError("Linear pattern step must be nonzero and within ±10000 mm")
        return self


class SketchCircularPattern(StrictModel):
    source_count: int = Field(ge=1, le=32)
    center_mm: SketchPoint2
    step_degrees: float

    @model_validator(mode="after")
    def valid_step(self):
        if any(abs(value) > 10000 for value in self.center_mm) or not 0 < abs(self.step_degrees) < 360:
            raise ValueError("Circular pattern center must be within ±10000 mm and angular step between -360 and 360 degrees, excluding zero")
        return self


class SketchRectangularPattern(StrictModel):
    source_count: int = Field(ge=1, le=32)
    column_count: int = Field(ge=1, le=64)
    step_mm: SketchPoint2

    @model_validator(mode="after")
    def valid_step(self):
        if any(abs(value) > 10000 for value in self.step_mm):
            raise ValueError("Rectangular pattern steps must be within ±10000 mm")
        return self


class SketchProjectionSource(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_created_at: str = Field(min_length=1, max_length=100)
    source_key: TopologySourceKey
    endpoint_source_keys: list[TopologySourceKey] = Field(max_length=2)
    reference_id: str = Field(pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    design_version: int = Field(ge=1, strict=True)
    topology_origin: "TopologyOrigin | None" = None

    @model_validator(mode="after")
    def source_identity(self):
        if len(self.endpoint_source_keys) not in (0, 2) or len(set(self.endpoint_source_keys)) != len(self.endpoint_source_keys):
            raise ValueError("Projection requires no endpoints for a circle or two distinct Vertex identities")
        if self.reference_id != brep_reference_id(self.design_version, self.part_id, "edge", self.fingerprint):
            raise ValueError("Projection selection must match its version-bound edge fingerprint")
        return self


class SketchSectionSource(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_created_at: str = Field(min_length=1, max_length=100)
    source_face_key: TopologySourceKey
    component_source_key: TopologySourceKey
    endpoint_source_keys: list[TopologySourceKey] = Field(max_length=0)
    reference_id: str = Field(pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    design_version: int = Field(ge=1, strict=True)
    topology_origin: "TopologyOrigin | None" = None

    @model_validator(mode="after")
    def source_identity(self):
        if self.source_face_key == self.component_source_key:
            raise ValueError("Section requires a new component identity distinct from its parent Face")
        if self.reference_id != brep_reference_id(self.design_version, self.part_id, "face", self.fingerprint):
            raise ValueError("Section selection must match its version-bound Face fingerprint")
        return self


class SketchEllipseSectionSource(SketchSectionSource):
    curve_type: Literal["ellipse"] = "ellipse"


class SketchSectionLoopComponent(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_face_key: TopologySourceKey
    component_source_key: TopologySourceKey
    endpoint_source_keys: list[TopologySourceKey] = Field(min_length=2, max_length=2)
    reference_id: str = Field(pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def distinct_roles(self):
        if len(set(self.endpoint_source_keys)) != 2 or self.source_face_key == self.component_source_key:
            raise ValueError("Section loop component requires a new Edge and two distinct shared Vertex roles")
        if self.endpoint_source_keys != sorted(self.endpoint_source_keys):
            raise ValueError("Section loop endpoints must use canonical source-key order")
        return self


class SketchSectionLoopEndpoint(StrictModel):
    endpoint_source_key: TopologySourceKey
    source_axial_edge_key: TopologySourceKey


class SketchSectionLoopSource(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_created_at: str = Field(min_length=1, max_length=100)
    design_version: int = Field(ge=1, strict=True)
    topology_origin: "TopologyOrigin | None" = None
    components: list[SketchSectionLoopComponent] = Field(min_length=4, max_length=4)
    endpoints: list[SketchSectionLoopEndpoint] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def source_identity(self):
        faces = [item.source_face_key for item in self.components]
        component_keys = [item.component_source_key for item in self.components]
        endpoint_keys = [item.endpoint_source_key for item in self.endpoints]
        axial_keys = [item.source_axial_edge_key for item in self.endpoints]
        for values in (faces, component_keys, endpoint_keys, axial_keys,
                       [item.entity_id for item in self.components], [item.reference_id for item in self.components]):
            if len(set(values)) != 4:
                raise ValueError("Section loop requires four distinct entities, references and parent/member identities")
        if faces != sorted(faces) or endpoint_keys != sorted(endpoint_keys):
            raise ValueError("Section loop components and endpoints must use canonical source-key order")
        if (set(component_keys + endpoint_keys).intersection(faces + axial_keys) or set(component_keys).intersection(endpoint_keys)
                or set(faces).intersection(axial_keys)):
            raise ValueError("Section loop new member identities must be distinct from all native parent roles")
        if any(item.reference_id != brep_reference_id(self.design_version, self.part_id, "face", item.fingerprint)
               for item in self.components):
            raise ValueError("Section loop selections must match their version-bound Face fingerprints")
        graph = {key: set() for key in endpoint_keys}
        incidence = {key: 0 for key in endpoint_keys}
        for item in self.components:
            a, b = item.endpoint_source_keys
            if a not in graph or b not in graph:
                raise ValueError("Section loop component references a missing shared endpoint")
            graph[a].add(b)
            graph[b].add(a)
            incidence[a] += 1
            incidence[b] += 1
        pending, seen = [endpoint_keys[0]], set()
        while pending:
            key = pending.pop()
            if key not in seen:
                seen.add(key)
                pending.extend(graph[key] - seen)
        if len(seen) != 4 or any(incidence[key] != 2 or len(graph[key]) != 2 for key in graph):
            raise ValueError("Section loop requires one connected closed cycle with each endpoint shared by two components")
        return self


class SketchConstraint(StrictModel):
    constraint_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: Literal["fixed", "fixed_point", "coincident", "angle", "length", "distance", "radius", "orientation", "arc_angle",
                  "horizontal", "vertical", "parallel", "perpendicular", "equal", "tangent", "midpoint", "point_on_line", "concentric", "diameter",
                  "horizontal_distance", "vertical_distance", "symmetry", "offset", "linear_pattern", "circular_pattern", "rectangular_pattern", "model_projection", "model_section"]
    entity_ids: list[str] = Field(min_length=1, max_length=64)
    value: float | None = None
    positions: SketchPoint2 | None = None
    driving: bool = True
    pattern: Union[SketchLinearPattern, SketchCircularPattern, SketchRectangularPattern] | None = None
    projection_source: SketchProjectionSource | None = None
    section_source: SketchSectionSource | SketchEllipseSectionSource | SketchSectionLoopSource | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        result = handler(self)
        if self.pattern is None and self.kind not in ("model_projection", "model_section"):
            result.pop("pattern", None)
        if self.projection_source is None:
            result.pop("projection_source", None)
        if self.section_source is None:
            result.pop("section_source", None)
        return result

    @model_validator(mode="after")
    def valid_arguments(self):
        if (self.kind == "model_projection") != (self.projection_source is not None):
            raise ValueError("Only model_projection requires a projection source")
        if (self.kind == "model_section") != (self.section_source is not None):
            raise ValueError("Only model_section requires a section source")
        two_entities = self.kind in ("coincident", "angle", "distance", "parallel", "perpendicular", "equal", "tangent", "midpoint", "point_on_line", "concentric",
                                     "horizontal_distance", "vertical_distance", "offset")
        if self.kind in ("linear_pattern", "circular_pattern", "rectangular_pattern"):
            pattern_type = {"linear_pattern": SketchLinearPattern, "circular_pattern": SketchCircularPattern,
                            "rectangular_pattern": SketchRectangularPattern}[self.kind]
            if not isinstance(self.pattern, pattern_type) or len(self.entity_ids) % self.pattern.source_count or len(self.entity_ids) < 2 * self.pattern.source_count:
                raise ValueError(f"{self.kind.replace('_', ' ').capitalize()} requires matching parameters and complete source and copy groups")
            if self.kind == "circular_pattern" and any(abs(math.remainder(group * self.pattern.step_degrees, 360)) <= 1e-9
                                                       for group in range(1, len(self.entity_ids) // self.pattern.source_count)):
                raise ValueError("Circular pattern groups must have distinct rotation angles")
            if self.kind == "rectangular_pattern":
                groups = len(self.entity_ids) // self.pattern.source_count
                columns = self.pattern.column_count
                if groups % columns:
                    raise ValueError("Rectangular pattern requires complete rows of source and copy groups")
                if (columns > 1 and abs(self.pattern.step_mm[0]) <= 1e-9 or
                        groups // columns > 1 and abs(self.pattern.step_mm[1]) <= 1e-9):
                    raise ValueError("Rectangular pattern active axis steps must be greater than 1e-9 mm")
        elif self.pattern is not None:
            raise ValueError("Only a linear pattern, circular pattern or rectangular pattern constraint accepts pattern parameters")
        elif len(self.entity_ids) != (4 if isinstance(self.section_source, SketchSectionLoopSource)
                                     else 3 if self.kind == "symmetry" else 2 if two_entities else 1):
            raise ValueError("Sketch constraint has the wrong number of entity references")
        if isinstance(self.section_source, SketchSectionLoopSource) and self.entity_ids != [item.entity_id for item in self.section_source.components]:
            raise ValueError("Section loop relation membership must match its canonical component entity sequence")
        if self.kind == "symmetry":
            if self.entity_ids[2] in self.entity_ids[:2]:
                raise ValueError("Symmetry requires a distinct center or axis reference")
        elif len(set(self.entity_ids)) != len(self.entity_ids):
            raise ValueError("Sketch constraint has the wrong number of entity references")
        needs_value = self.kind in ("fixed_point", "angle", "length", "distance", "radius", "diameter", "orientation", "arc_angle",
                                   "horizontal_distance", "vertical_distance", "offset")
        if not self.driving:
            if not needs_value or self.kind in ("fixed_point", "offset") or self.value is not None:
                raise ValueError("Reference dimensions require a dimensional kind and a null value")
            needs_value = False
        if needs_value != (self.value is not None):
            raise ValueError("Sketch constraint requires a value only for dimensional constraints")
        if self.kind in ("length", "distance", "radius", "diameter") and self.value is not None and self.value <= 0:
            raise ValueError("Sketch length, distance, radius and diameter must be positive")
        if self.kind == "offset" and (self.value == 0 or abs(self.value) > 10000):
            raise ValueError("Sketch offset must be nonzero and within ±10000 mm")
        if self.kind == "fixed_point" and self.value is not None and not 0 <= self.value <= 1:
            raise ValueError("Fixed point position must be between 0 and 1")
        if self.kind in ("distance", "horizontal_distance", "vertical_distance", "symmetry") and self.positions is not None and any(not 0 <= p <= 1 for p in self.positions):
            raise ValueError("Distance positions must be between 0 and 1")
        if self.kind not in ("distance", "horizontal_distance", "vertical_distance", "symmetry") and self.positions is not None:
            raise ValueError("Only a distance or symmetry constraint accepts positions")
        if self.kind in ("angle", "orientation", "arc_angle") and self.value is not None and abs(self.value) > 360:
            raise ValueError("Sketch angles must be within ±360 degrees")
        return self


class Sketch(StrictModel):
    sketch_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    plane: Literal["XY", "XZ", "YZ"] = "XY"
    origin: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    datum_definition_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    datum_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    entities: list[SketchEntity] = Field(min_length=1, max_length=64)
    constraints: list[SketchConstraint] = Field(default_factory=list, max_length=128)
    created_at: str = Field(default_factory=now)
    modified_at: str = Field(default_factory=now)

    @model_validator(mode="after")
    def references(self):
        if (self.datum_definition_id is None) != (self.datum_id is None):
            raise ValueError("Sketch plane datum must reference both a definition and a datum")
        if any(abs(value) > 10000 for value in self.origin):
            raise ValueError("Sketch datum origin must be within ±10000 mm")
        ids = [entity.entity_id for entity in self.entities]
        if len(ids) != len(set(ids)):
            raise ValueError("Sketch entity IDs must be unique")
        constraint_ids = [item.constraint_id for item in self.constraints]
        if len(constraint_ids) != len(set(constraint_ids)):
            raise ValueError("Sketch constraint IDs must be unique")
        kinds = {entity.entity_id: entity.type for entity in self.entities}
        projections = [item for item in self.constraints if item.kind in ("model_projection", "model_section")]
        projected_ids = {entity_id for item in projections for entity_id in item.entity_ids}
        projection_keys = set()
        for item in projections:
            source = item.projection_source or item.section_source
            keys = ([source.source_key] if item.projection_source else [component.source_face_key for component in source.components]
                    if isinstance(source, SketchSectionLoopSource) else [source.source_face_key])
            projection_keys.update((item.kind, source.source_feature_id, key) for key in keys)
        expected_derived_count = sum(len(item.entity_ids) for item in projections)
        if len(projected_ids) != expected_derived_count or len(projection_keys) != expected_derived_count:
            raise ValueError("A sketch cannot duplicate a projected entity or source edge")
        if projections and (self.datum_id is None or any(
                (item.projection_source or item.section_source).definition_id != self.datum_definition_id for item in projections)):
            raise ValueError("Model projection requires a plane datum in its source definition")
        for constraint in self.constraints:
            if any(entity_id not in kinds for entity_id in constraint.entity_ids):
                raise ValueError("Sketch constraint references a missing entity")
            types = [kinds[item] for item in constraint.entity_ids]
            if constraint.kind == "model_projection" and (types[0] not in ("line", "circle", "arc")
                    or len(constraint.projection_source.endpoint_source_keys) != (0 if types[0] == "circle" else 2)):
                raise ValueError("Model projection binds one circle without endpoints or one finite line/arc with two endpoints")
            section_kind = ("line" if isinstance(constraint.section_source, SketchSectionLoopSource)
                            else "ellipse" if isinstance(constraint.section_source, SketchEllipseSectionSource) else "circle")
            if constraint.kind == "model_section" and types != (["line"] * 4 if section_kind == "line" else [section_kind]):
                raise ValueError("Model section binds one complete Circle, one complete Ellipse or one four-LINE closed loop")
            if isinstance(constraint.section_source, SketchSectionLoopSource):
                coordinates = {}
                for component in constraint.section_source.components:
                    entity = next(item for item in self.entities if item.entity_id == component.entity_id)
                    for key, point in zip(component.endpoint_source_keys, (entity.start, entity.end)):
                        if key in coordinates and coordinates[key] != point:
                            raise ValueError("Section loop incident entities must share the same canonical endpoint coordinates")
                        coordinates[key] = point
            if constraint.kind in ("offset", "linear_pattern", "circular_pattern", "rectangular_pattern") and projected_ids.intersection(constraint.entity_ids):
                raise ValueError("Projected geometry cannot be offset or copied by a pattern")
            if constraint.kind in ("linear_pattern", "circular_pattern", "rectangular_pattern"):
                source_count = constraint.pattern.source_count
                if any(kind not in ("line", "arc", "circle") or kind != types[index % source_count]
                       for index, kind in enumerate(types)):
                    raise ValueError(f"{constraint.kind.replace('_', ' ').capitalize()} columns require matching line, arc or circle types")
                sources = set(constraint.entity_ids[:source_count])
                if any(entity.type == "line" and math.dist(entity.start, entity.end) <= 1e-9
                       for entity in self.entities if entity.entity_id in sources):
                    raise ValueError(f"{constraint.kind.replace('_', ' ').capitalize()} source line cannot be degenerate")
            if any(item in types for item in ("ellipse", "spline")) and constraint.kind != "fixed" and not (
                    constraint.kind == "model_section" and section_kind == "ellipse"):
                raise ValueError("Ellipses and periodic splines currently support only fixed constraints")
            if "point" in types and constraint.kind not in ("fixed", "coincident", "distance", "horizontal_distance", "vertical_distance", "midpoint", "point_on_line", "symmetry"):
                raise ValueError("A reference point supports only fixed, coincident, distance, horizontal_distance, vertical_distance, midpoint, point_on_line and symmetry constraints")
            if constraint.kind == "offset":
                if types[0] not in ("line", "arc", "circle") or types[0] != types[1]:
                    raise ValueError("Offset requires two entities of the same line, arc or circle type")
                source = next(entity for entity in self.entities if entity.entity_id == constraint.entity_ids[0])
                if source.type == "line" and math.dist(source.start, source.end) <= 1e-9:
                    raise ValueError("Offset source line cannot be degenerate")
            if constraint.kind == "symmetry":
                if types[2] not in ("point", "line"):
                    raise ValueError("Symmetry requires a reference point center or an infinite line axis")
                if constraint.entity_ids[0] == constraint.entity_ids[1] and (
                    types[0] not in ("line", "arc") or len(set(constraint.positions or (1.0, 0.0))) != 2
                ):
                    raise ValueError("Same-curve symmetry requires two distinct line or arc parameters")
                if types[2] == "line":
                    axis = next(entity for entity in self.entities if entity.entity_id == constraint.entity_ids[2])
                    if math.dist(axis.start, axis.end) <= 1e-9:
                        raise ValueError("Symmetry line axis cannot be degenerate")
            if constraint.kind in ("midpoint", "point_on_line"):
                curves = ("line", "arc") if constraint.kind == "midpoint" else ("line",)
                if types.count("point") != 1 or any(item != "point" and item not in curves for item in types):
                    raise ValueError("Point relation requires one reference point and a supported curve")
            if constraint.kind == "tangent":
                if "circle" in types:
                    if any(item not in ("arc", "circle") for item in types):
                        raise ValueError("Full-circle tangent requires two circular entities")
                elif "arc" not in types or any(item not in ("line", "arc") for item in types):
                    raise ValueError("Endpoint tangent requires two lines/arcs with at least one arc")
            if constraint.kind in ("orientation", "horizontal", "vertical", "parallel", "perpendicular") and any(item != "line" for item in types):
                raise ValueError("Orientation and direction constraints apply only to lines")
            if constraint.kind == "equal" and ("line" in types and types != ["line", "line"]):
                raise ValueError("Equal requires two lines or two circular entities")
            if constraint.kind == "arc_angle" and types != ["arc"]:
                raise ValueError("Arc angle applies only to an arc")
            if constraint.kind in ("radius", "diameter", "concentric") and any(item not in ("arc", "circle") for item in types):
                raise ValueError(f"{constraint.kind.title()} applies only to an arc or circle")
            if constraint.kind == "angle" and any(item == "circle" for item in types):
                raise ValueError("Angle applies only to lines and arcs")
            if constraint.kind in ("fixed_point", "coincident", "distance", "horizontal_distance", "vertical_distance") and any(item == "circle" for item in types):
                # shortcut: full circles lack point anchors; add explicit datum points before supporting point constraints.
                raise ValueError("Point constraints on a full circle are not supported")
        return self


def _arc_dimension_profile(sketch, constraint):
    if sketch.plane != "XY" or constraint.kind not in ("radius", "diameter", "arc_angle"):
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
               if item.driving and (arc.entity_id in item.entity_ids or chord.entity_id in item.entity_ids)]
    dimensions = [item for item in related if item.kind in ("radius", "diameter", "arc_angle")]
    joins = [item for item in related if item.kind == "coincident"]
    if (not 1 <= len(dimensions) <= 2
            or len({"radius" if item.kind == "diameter" else item.kind for item in dimensions}) != len(dimensions)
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


class TopologyOrigin(StrictModel):
    project_id: str = Field(min_length=1, max_length=100)
    design_version: int = Field(ge=1)


class Feature(StrictModel):
    feature_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    type: str
    parameters: dict[str, Any]
    depends_on: list[str] = Field(default_factory=list)
    target_definition_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    topology_origin: TopologyOrigin | None = None
    suppressed: bool = False
    status: Literal["dirty", "valid", "failed", "suppressed"] = "dirty"
    diagnostics: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=now)
    modified_at: str = Field(default_factory=now)

    @model_validator(mode="after")
    def validate_parameters(self):
        if self.suppressed != (self.status == "suppressed"):
            raise ValueError("Feature suppression must match its status")
        if self.type not in PARAMETERS:
            raise ValueError(f"unsupported_feature: {self.type}")
        validated_parameters = PARAMETERS[self.type].model_validate(self.parameters)
        self.parameters = validated_parameters.model_dump(exclude_none=isinstance(validated_parameters, ChannelParameters))
        channel_group_id = self.parameters.get("channel_group_id", "")
        if channel_group_id and not (
            self.type in ("cut", "hole")
            or self.type in ("revolve", "sweep", "loft") and self.parameters.get("operation") == "cut"
        ):
            raise ValueError("A channel group can only label a subtractive feature")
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
    brep_source_key: TopologySourceKey | None = None
    brep_point_role: Literal["endpoint", "center"] | None = None
    brep_endpoint_source_key: TopologySourceKey | None = None
    topology_origin: TopologyOrigin | None = None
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
        if self.brep_source_key is not None and not brep_target:
            raise ValueError("Topology source keys require a B-rep annotation target")
        if self.topology_origin is not None and not brep_target:
            raise ValueError("Topology origin requires a B-rep annotation target")
        if (self.brep_point_role is not None and (not brep_target or self.kind != "linear"
                or (self.brep_point_role == "endpoint") != (self.brep_endpoint_source_key is not None))
                or self.brep_point_role is None and self.brep_endpoint_source_key is not None):
            raise ValueError("Derived edge point annotations require a linear B-rep target and explicit point identity")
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
    rollback_before_feature_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    sketches: list[Sketch] = Field(default_factory=list, max_length=100)
    named_parameters: list[NamedParameter] = Field(default_factory=list, max_length=100)
    parameter_bindings: list[ParameterBinding] = Field(default_factory=list, max_length=200)
    part_definitions: list[PartDefinition] = Field(default_factory=list, max_length=1000)
    instances: list[PartInstance] = Field(default_factory=list, max_length=128)
    joints: list[Joint] = Field(default_factory=list, max_length=1000)
    mates: list[AssemblyMate] = Field(default_factory=list, max_length=2000)
    mate_solution: MateSolveReport | None = None
    step_imports: list[StepImport] = Field(default_factory=list, max_length=8)
    drawing_annotations: list[DrawingAnnotation] = Field(default_factory=list, max_length=500)
    assembly: list[dict[str, Any]] = Field(default_factory=list)
    geometry: dict[str, Any] | None = None
    checks: list[dict[str, Any]] = Field(default_factory=list)
    history: list[dict[str, Any]] = Field(default_factory=list)
    locked_parameters: list[str] = Field(default_factory=list)
    ai_paused: bool = False

    @property
    def history_features(self):
        if self.rollback_before_feature_id is None:
            return self.features
        position = next((index for index, item in enumerate(self.features)
                         if item.feature_id == self.rollback_before_feature_id), None)
        if position is None:
            raise ValueError("invalid_rollback_position: 回滚位置的特征不存在")
        return self.features[:position]

    @property
    def active_features(self):
        return [item for item in self.history_features if not item.suppressed]

    @property
    def evaluation_sketch_ids(self):
        if self.rollback_before_feature_id is None:
            return {item.sketch_id for item in self.sketches}
        referenced = {feature.parameters.get(key) for feature in self.active_features
                      for key in ("sketch_id", "profile_sketch_id", "path_sketch_id")}
        referenced.update(value for feature in self.active_features for value in feature.parameters.get("section_sketch_ids", []))
        return {item.sketch_id for item in self.sketches if item.sketch_id in referenced or (
            item.datum_id is None and not any(constraint.projection_source or constraint.section_source
                                             for constraint in item.constraints))}

    @property
    def evaluation_datum_ids(self):
        keys = {(item.datum_definition_id, item.datum_id) for item in self.sketches
                if item.sketch_id in self.evaluation_sketch_ids and item.datum_id is not None}
        for feature in self.active_features:
            for definition in self.part_definitions:
                if definition.definition_id == feature.target_definition_id or definition.source_part_id in feature.depends_on:
                    keys.update((definition.definition_id, feature.parameters[key])
                                for key in ("datum_id", "axis_datum_id", "neutral_plane_datum_id")
                                if feature.parameters.get(key))
        return keys

    @property
    def suppressed_definition_ids(self):
        by_id = {item.feature_id: item for item in self.features}
        return {item.definition_id for item in self.part_definitions if (
            item.source_part_id in by_id and by_id[item.source_part_id].suppressed
            or item.source_part_id not in by_id and any(
                source in by_id and by_id[source].suppressed and by_id[source].type == "boolean"
                and by_id[source].parameters["operation"] == "split" for source in item.source_feature_ids))}

    @property
    def inactive_definition_ids(self):
        by_id = {item.feature_id: item for item in self.features}
        rolled_back = set(by_id) - {item.feature_id for item in self.history_features}
        dormant = {item.definition_id for item in self.part_definitions if item.source_part_id in rolled_back or (
            item.source_part_id not in by_id and any(source in rolled_back and by_id[source].type == "boolean"
                and by_id[source].parameters["operation"] == "split" for source in item.source_feature_ids))}
        consumed = {item.parameters["tool_feature_id"] for item in self.active_features if item.type == "boolean"}
        consumed.update(item.parameters["target_feature_id"] for item in self.active_features
                        if item.type == "boolean" and item.parameters["operation"] == "split")
        return self.suppressed_definition_ids | dormant | {item.definition_id for item in self.part_definitions
                                                if item.source_part_id in consumed}

    def validate_rollback(self):
        if self.rollback_before_feature_id is None:
            return
        dormant = {item.feature_id for item in self.features} - {item.feature_id for item in self.history_features}
        for feature in self.active_features:
            missing = dormant.intersection([*feature.depends_on,
                feature.parameters.get("target_feature_id"), feature.parameters.get("tool_feature_id")])
            if missing:
                raise ValueError(f"rollback_dependency: {feature.feature_id} -> {', '.join(sorted(missing))}")
        for sketch in self.sketches:
            if sketch.sketch_id not in self.evaluation_sketch_ids:
                continue
            for constraint in sketch.constraints:
                source = constraint.projection_source or constraint.section_source
                if source and source.source_feature_id in dormant:
                    raise ValueError(f"rollback_dependency: sketch:{sketch.sketch_id} -> {source.source_feature_id}")

    def validate_suppression(self):
        suppressed = {item.feature_id for item in self.features if item.suppressed}
        if not suppressed:
            return
        for feature in self.active_features:
            missing = suppressed.intersection([*feature.depends_on,
                feature.parameters.get("target_feature_id"), feature.parameters.get("tool_feature_id")])
            if missing:
                raise ValueError(f"suppressed_dependency: {feature.feature_id} -> {', '.join(sorted(missing))}")
        for item in [*self.named_parameters, *self.parameter_bindings]:
            for ref in expression_references(item.expression):
                if ref.startswith("feature:") and ref.split(":", 1)[1].split(".", 1)[0] in suppressed:
                    raise ValueError(f"suppressed_parameter_source: {ref}")
        for sketch in self.sketches:
            if sketch.sketch_id not in self.evaluation_sketch_ids:
                continue
            for constraint in sketch.constraints:
                source = constraint.projection_source or constraint.section_source
                if source and source.source_feature_id in suppressed:
                    raise ValueError(f"suppressed_dependency: sketch:{sketch.sketch_id} -> {source.source_feature_id}")
        inactive = self.suppressed_definition_ids
        instances = {item.instance_id: item for item in self.instances}
        for definition in self.part_definitions:
            for datum in definition.datums:
                instance = instances.get(datum.topology_source.part_id) if datum.topology_source else None
                if (definition.definition_id, datum.datum_id) not in self.evaluation_datum_ids and self.rollback_before_feature_id is not None:
                    continue
                if datum.status == "valid" and datum.topology_source and (
                    definition.definition_id in inactive or instance and instance.definition_id in inactive):
                    raise ValueError(f"suppressed_dependency: datum:{datum.datum_id}")
        for item in [*self.joints, *self.mates]:
            if item.status == "valid" and any(instances.get(key) and instances[key].definition_id in inactive
                for key in (item.parent_instance_id, item.child_instance_id)):
                raise ValueError("suppressed_dependency: 有效配合或关节仍使用被抑制零件")
        for annotation in self.drawing_annotations:
            instance = instances.get(annotation.brep_part_id)
            if annotation.feature_id in suppressed or instance and instance.definition_id in inactive:
                raise ValueError(f"suppressed_dependency: annotation:{annotation.annotation_id}")

    def resolve_parameters(self, *, apply=False):
        definitions = {item.name: (item.expression, item.unit) for item in self.named_parameters}
        if len(definitions) != len(self.named_parameters):
            raise ValueError("duplicate_parameter: 命名参数名称须唯一")
        targets = set()
        features = {item.feature_id: item for item in self.features}
        dimensions = {}
        for feature in self.features:
            for field, unit in FEATURE_PARAMETER_UNITS.get(feature.type, {}).items():
                value = feature.parameters.get(field)
                if type(value) in (int, float):
                    dimensions[f"feature:{feature.feature_id}.{field}"] = (value, unit)
        for sketch in self.sketches:
            for constraint in sketch.constraints:
                unit = SKETCH_CONSTRAINT_UNITS.get(constraint.kind) if constraint.driving else None
                if unit and constraint.value is not None:
                    dimensions[f"sketch:{sketch.sketch_id}.{constraint.constraint_id}"] = (constraint.value, unit)
        feature_updates, sketch_updates = {}, {}
        for binding in self.parameter_bindings:
            key = (binding.target, binding.target_id, binding.field)
            context = f"{binding.target}:{binding.target_id}.{binding.field}"
            if key in targets:
                raise ValueError(f"duplicate_parameter_binding: {context}")
            targets.add(key)
            reference = f"{'feature' if binding.target == 'feature' else 'sketch'}:{binding.target_id}.{binding.field}"
            if binding.target == "feature":
                feature = features.get(binding.target_id)
                unit = FEATURE_PARAMETER_UNITS.get(feature.type, {}).get(binding.field) if feature else None
                if unit:
                    dimensions.setdefault(reference, (feature.parameters.get(binding.field), unit))
            if reference not in dimensions:
                raise ValueError(f"invalid_parameter_target: {context}，请选择现有特征数值或驱动草图尺寸")
            definitions[reference] = (binding.expression, dimensions[reference][1])
        values = resolve_parameter_expressions(definitions, {
            name: Quantity(value, UNITS[unit].dimension) for name, (value, unit) in dimensions.items()
            if type(value) in (int, float)})
        for binding in self.parameter_bindings:
            reference = f"{'feature' if binding.target == 'feature' else 'sketch'}:{binding.target_id}.{binding.field}"
            previous, _ = dimensions[reference]
            value = values[reference].value
            if not apply and previous != value:
                raise ValueError(f"stale_parameter_value: {reference} 的尺寸与表达式不一致")
            if binding.target == "feature":
                feature_updates.setdefault(binding.target_id, {}).update({binding.field: value})
            else:
                sketch_updates.setdefault(binding.target_id, {}).update({binding.field: value})
        for item in self.named_parameters:
            item.value = values[item.name].value / UNITS[item.unit].value
        if apply:
            self.features = [Feature.model_validate({**item.model_dump(), "parameters": {
                **item.parameters, **feature_updates[item.feature_id]}}) if item.feature_id in feature_updates else item
                for item in self.features]
            self.sketches = [Sketch.model_validate({**item.model_dump(), "constraints": [
                {**constraint.model_dump(), "value": sketch_updates[item.sketch_id].get(constraint.constraint_id, constraint.value)}
                for constraint in item.constraints]}) if item.sketch_id in sketch_updates else item for item in self.sketches]

    @model_validator(mode="after")
    def graph(self):
        self.validate_rollback()
        self.validate_suppression()
        self.resolve_parameters()
        dependency_order(self.features)
        if len({sketch.sketch_id for sketch in self.sketches}) != len(self.sketches):
            raise ValueError("Sketch IDs must be unique within the project")
        sketch_ids = {sketch.sketch_id for sketch in self.sketches}
        if any(feature.type in ("extrude", "cut") and feature.parameters["sketch_id"] not in sketch_ids for feature in self.features):
            raise ValueError("Sketch feature references a missing sketch")
        feature_ids = {feature.feature_id for feature in self.features}
        channel_targets = {}
        by_feature = {feature.feature_id: feature for feature in self.features}
        for feature in self.features:
            parameters = feature.parameters
            group_id = parameters.get("channel_group_id", "")
            if not group_id:
                continue
            pending, visited, roots = list(feature.depends_on), set(), set()
            while pending:
                dependency_id = pending.pop()
                if dependency_id in visited:
                    continue
                visited.add(dependency_id)
                dependency = by_feature.get(dependency_id)
                if dependency is None:
                    continue
                if dependency.type in ("shell", "stock", "sheet_blank", *SOLID_ROOT_TYPES):
                    roots.add(dependency_id)
                else:
                    pending.extend(dependency.depends_on)
            if len(roots) != 1 or feature.target_definition_id is not None:
                raise ValueError("Channel features must belong to one native part")
            key = (group_id, next(iter(roots)))
            target = channel_targets.setdefault(key, {"ports": set(), "count_declared": False})
            port_id = parameters.get("channel_port_id", "")
            if port_id:
                if port_id in target["ports"]:
                    raise ValueError("Channel port IDs must be unique within a group")
                target["ports"].add(port_id)
            expected_count = parameters.get("channel_expected_port_count")
            if expected_count is not None:
                if target["count_declared"]:
                    raise ValueError("A channel group can declare only one expected port count")
                target["count_declared"] = True
        if any(feature.type in ("fillet", "chamfer", "hollow", "draft", "pattern", "mirror")
               and feature.parameters["target_feature_id"] not in feature_ids for feature in self.features):
            raise ValueError("Geometric feature references a missing target feature")
        if any(feature.type in ("hollow", "draft", "pattern", "mirror")
               and feature.parameters["target_feature_id"] not in feature.depends_on for feature in self.features):
            raise ValueError("Hollow, pattern and mirror features must depend on their source feature")
        if any(feature.type in ("revolve", "sweep", "loft")
               and feature.parameters["operation"] == "cut"
               and feature.parameters["target_feature_id"] not in feature.depends_on for feature in self.features):
            raise ValueError("Subtractive revolve, sweep and loft features must depend on their target body")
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
        instance_definitions = {instance.instance_id: instance.definition_id for instance in self.instances}
        sketches_by_id = {sketch.sketch_id: sketch for sketch in self.sketches}
        for sketch in self.sketches:
            for constraint in sketch.constraints:
                if constraint.kind not in ("model_projection", "model_section"):
                    continue
                source = constraint.projection_source or constraint.section_source
                producer = by_feature.get(source.source_feature_id)
                definition = definitions.get(source.definition_id)
                profile = sketches_by_id.get(producer.parameters.get("sketch_id")) if producer else None
                datum = next((item for item in definition.datums if item.datum_id == sketch.datum_id), None) if definition else None
                entity = next(item for item in sketch.entities if item.entity_id == constraint.entity_ids[0])
                profile_types = sorted(item.type for item in profile.entities) if profile else []
                expected_profile = {"line": ["line"] * 4, "circle": ["circle"], "ellipse": ["circle"], "arc": ["arc", "line"]}[entity.type]
                if (producer is None or producer.type != "extrude" or producer.depends_on
                        or producer.created_at != source.source_feature_created_at
                        or definition is None or definition.import_id is not None
                        or definition.source_part_id != producer.feature_id
                        or instance_definitions.get(source.part_id) != definition.definition_id
                        or profile is None or profile.sketch_id == sketch.sketch_id
                        or profile_types != expected_profile or any(item.construction for item in profile.entities)
                        or any(item.kind in ("model_projection", "model_section") for item in profile.constraints)
                        or datum is None or datum.kind != "plane" or datum.status != "valid"):
                    raise ValueError("Projection requires an upstream native four-line, circle or arc-and-chord extrusion and valid plane datum")
                if constraint.kind == "model_section":
                    from .sketch_section import _line_loop_key, section_component_key
                    raw_sketch, raw_source = sketch.model_dump(), source.model_dump()
                    identities_match = (all(item.component_source_key == _line_loop_key(raw_sketch, raw_source, constraint.constraint_id, "edge", item.source_face_key)
                                            for item in source.components) and all(
                                        item.endpoint_source_key == _line_loop_key(raw_sketch, raw_source, constraint.constraint_id, "vertex", item.source_axial_edge_key)
                                        for item in source.endpoints)) if isinstance(source, SketchSectionLoopSource) else (
                                            source.component_source_key == section_component_key(raw_sketch, raw_source, constraint.constraint_id,
                                                                                             curve_type=source.curve_type if isinstance(source, SketchEllipseSectionSource) else "circle"))
                    if (definition.kind != "manufactured" or producer.target_definition_id is not None
                            or datum.topology_source is not None or not identities_match):
                        raise ValueError("Section requires its new component identity and an independent native plane context")
                source_version = source.topology_origin.design_version if source.topology_origin else self.current_version
                if source.design_version > source_version or source.topology_origin and source.topology_origin.project_id == self.id:
                    raise ValueError("Projection source version must match its original selection context")
                for feature in self.features:
                    parameters = feature.parameters
                    references = [parameters.get(name) for name in ("sketch_id", "profile_sketch_id", "path_sketch_id")]
                    references.extend(parameters.get("section_sketch_ids", []))
                    if sketch.sketch_id in references and (producer.feature_id not in feature.depends_on
                            or feature.target_definition_id not in (None, definition.definition_id)):
                        raise ValueError("A projected-sketch consumer must depend on its upstream source body")
        for feature in self.features:
            parameters = feature.parameters
            binding = None
            if feature.type in ("fillet", "chamfer") and parameters["edge_set"] == "selected":
                binding = ("edge", parameters["edge_reference_id"], parameters["edge_fingerprint"],
                           parameters["edge_part_id"], parameters["topology_design_version"])
            elif ((feature.type in ("fillet", "chamfer") and parameters["edge_set"] == "face")
                  or feature.type == "draft"
                  or feature.type == "hollow" and parameters["face_reference_id"]):
                binding = ("face", parameters["face_reference_id"], parameters["face_fingerprint"],
                           parameters["face_part_id"], parameters["face_topology_design_version"])
            if binding is None:
                if feature.topology_origin is not None:
                    raise ValueError("Topology origin requires a selected edge or face")
                continue
            kind, reference_id, fingerprint, part_id, version = binding
            definition = definitions.get(instance_definitions.get(part_id))
            origin = feature.topology_origin
            source_version = origin.design_version if origin else self.current_version
            if (version > source_version or origin is not None and origin.project_id == self.id
                    or definition is None
                    or definition.source_part_id != parameters["target_feature_id"]
                    or parameters["target_feature_id"] not in feature.depends_on):
                raise ValueError(f"Selected {kind} must belong to the feature's target part and a prior design version")
            if origin is None and version == self.current_version:
                part = next((item for item in (self.geometry or {}).get("parts", [])
                             if item.get("part_id") == part_id), None)
                reference = next((item for item in (part or {}).get("topology_refs", [])
                                  if item.get("reference_id") == reference_id), None)
                if (self.geometry is None or self.geometry.get("design_version") != self.current_version
                        or reference is None or reference.get("kind") != kind or not reference.get("selectable")
                        or reference.get("fingerprint") != fingerprint):
                    raise ValueError(f"Selected {kind} must match a unique B-rep target in the current geometry")
                source_key = parameters.get(f"{kind}_source_key")
                if source_key and (reference.get("source_status") != "unique"
                                   or reference.get("source_keys") != [source_key]):
                    raise ValueError("Selected topology source must match the proven current reference")
        for feature in self.features:
            parameters = feature.parameters
            if feature.type == "pattern" and parameters["mode"] in ("rectangular", "circular"):
                expected_kind = "plane" if parameters["mode"] == "rectangular" else "axis"
                datum_ids = [(parameters["datum_id"], expected_kind)]
            elif feature.type == "draft":
                datum_ids = [(parameters["axis_datum_id"], "axis"),
                             (parameters["neutral_plane_datum_id"], "plane")]
            else:
                continue
            owner_definitions = [part for part in self.part_definitions if part.source_part_id in feature.depends_on]
            if len(owner_definitions) != 1:
                raise ValueError("Datum-driven feature must depend on exactly one native body")
            for datum_id, expected_kind in datum_ids:
                datum = next((item for item in owner_definitions[0].datums if item.datum_id == datum_id), None)
                if datum is None or datum.kind != expected_kind or datum.status != "valid":
                    raise ValueError(f"Feature requires a valid {expected_kind} datum on its target body")
                if (feature in self.active_features and self.geometry is not None and datum.topology_source is not None
                        and datum.topology_source.design_version != self.current_version):
                    raise ValueError("Datum-driven feature cannot use a stale topology datum")
        for definition in self.part_definitions:
            for datum in definition.datums:
                source = datum.topology_source
                if source is None or datum.status != "valid" or self.geometry is None:
                    continue
                if (self.rollback_before_feature_id is not None
                        and (source.design_version != self.current_version or source.topology_origin is not None)
                        and (definition.definition_id, datum.datum_id) not in self.evaluation_datum_ids):
                    continue
                part = next((item for item in self.geometry.get("parts", []) if item.get("part_id") == source.part_id), None)
                reference = next((item for item in (part or {}).get("topology_refs", [])
                                  if item.get("reference_id") == source.reference_id), None)
                if (instance_definitions.get(source.part_id) != definition.definition_id
                        or source.design_version != self.current_version
                        or self.geometry.get("design_version") != self.current_version
                        or reference is None or reference.get("kind") != source.kind
                        or reference.get("fingerprint") != source.fingerprint
                        or reference.get("design_version") != self.current_version
                        or not reference.get("selectable")):
                    raise ValueError("Valid datum must reference a unique selectable current-revision B-rep source on its own part")
                if source.kind == "edge":
                    if derived_edge_point(reference, source.point_role, source.endpoint_source_key) is None:
                        raise ValueError("Datum must reference a unique derived point on its current parent edge")
                elif reference.get("geometry_type") != ("PLANE" if source.kind == "face" else "VERTEX"):
                    raise ValueError("Datum source geometry must match its plane or point kind")
                if source.source_key and (reference.get("source_status") != "unique"
                                          or reference.get("source_keys") != [source.source_key]):
                    raise ValueError("Datum source key must match its proven current topology")
        for sketch in self.sketches:
            if sketch.datum_id is None:
                continue
            definition = definitions.get(sketch.datum_definition_id)
            datum = next((item for item in definition.datums if item.datum_id == sketch.datum_id), None) if definition else None
            if definition is None or definition.kind == "reference" or (datum is not None and datum.kind != "plane"):
                raise ValueError("Sketch plane must reference a plane datum on a physical part definition")
            if datum is None or datum.status != "valid":
                continue
            for feature in self.features:
                parameter_sketch_ids = {feature.parameters.get(key)
                                        for key in ("sketch_id", "profile_sketch_id", "path_sketch_id")
                                        if isinstance(feature.parameters.get(key), str)}
                parameter_sketch_ids.update(value for value in feature.parameters.get("section_sketch_ids", [])
                                             if isinstance(value, str))
                if sketch.sketch_id in parameter_sketch_ids:
                    owner_definition_id = feature.target_definition_id
                    if owner_definition_id is None:
                        owners = [part.definition_id for part in self.part_definitions
                                  if part.source_part_id in feature.depends_on]
                        owner_definition_id = owners[0] if len(owners) == 1 else None
                    if owner_definition_id != sketch.datum_definition_id:
                        raise ValueError("Sketch feature target must match its local datum definition")
        generated_kinds = {
            feature.feature_id: "reference" if feature.type == "component" else "manufactured"
            for feature in self.features
            if feature.type in ("shell", "lid", "component", "stock")
            or feature.type == "sheet_blank" and feature.target_definition_id is None
            or feature.type in SOLID_ROOT_TYPES and feature.parameters.get("operation", "add") == "add"
            and feature.target_definition_id is None and not feature.depends_on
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
                               ("brep", item.brep_part_id, item.brep_reference_id,
                                item.brep_point_role, item.brep_endpoint_source_key),
                               item.kind, item.symbol, tuple(item.datum_ids))
                              for item in self.drawing_annotations]
        if len(set(annotation_targets)) != len(annotation_targets):
            raise ValueError("A drawing target cannot have duplicate tolerance annotations")
        for annotation in self.drawing_annotations:
            if annotation.brep_reference_id is not None:
                origin = annotation.topology_origin
                source_version = origin.design_version if origin else self.current_version
                if (annotation.brep_design_version > source_version
                        or origin is not None and origin.project_id == self.id):
                    raise ValueError("B-rep annotation cannot target a future design revision")
                if origin is None and annotation.brep_design_version == self.current_version and self.geometry is not None:
                    part = next((item for item in (self.geometry or {}).get("parts", [])
                                 if item.get("part_id") == annotation.brep_part_id), None)
                    reference = next((item for item in part.get("topology_refs", [])
                                      if item.get("reference_id") == annotation.brep_reference_id), None) if part else None
                    if (self.geometry is None or self.geometry.get("design_version") != self.current_version
                            or reference is None or reference.get("design_version") != self.current_version
                            or not reference.get("selectable")):
                        raise ValueError("B-rep drawing annotation requires a unique selectable current-revision reference")
                    if annotation.brep_source_key and (reference.get("source_status") != "unique"
                            or reference.get("source_keys") != [annotation.brep_source_key]):
                        raise ValueError("Drawing source key must match its proven current reference")
                    if reference.get("kind") == "vertex" and annotation.kind != "linear":
                        raise ValueError("Vertex drawing annotations support only linear position tolerances")
                    if annotation.brep_point_role is not None and derived_edge_point(
                            reference, annotation.brep_point_role, annotation.brep_endpoint_source_key) is None:
                        raise ValueError("Drawing annotation must reference a unique derived point on its current parent edge")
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
                if constraint is not None and not constraint.driving:
                    raise ValueError("Reference dimensions cannot be manufacturing annotation targets")
                driving_constraints = [item for item in sketch.constraints if item.driving] if sketch else []
                entity = next((item for item in sketch.entities
                               if constraint is not None and item.entity_id == constraint.entity_ids[0]), None) if sketch else None
                consumers = ([item for item in self.features if item.type in ("cut", "hole")
                              and item.parameters.get("sketch_id") == sketch.sketch_id]
                             if sketch else [])
                consumer_definition = (definitions.get(consumers[0].target_definition_id)
                                       if len(consumers) == 1 and consumers[0].target_definition_id else None)
                profile = ([item for item in sketch.entities if not item.construction] if sketch else [])
                line_ids = {item.entity_id for item in profile if item.type == "line"}
                dimension_constraints = (bool(driving_constraints)
                                         and all(item.kind in ("length", "distance", "angle", "orientation") and item.value is not None
                                              for item in driving_constraints))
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
                axis_distance_target = (constraint is not None
                                        and constraint.kind in ("horizontal_distance", "vertical_distance")
                                        and sketch.plane == "XY" and len(profile) == len(line_ids) >= 3
                                        and set(constraint.entity_ids) <= line_ids and single_cut)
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
                circle_target = (constraint is not None
                                 and (constraint.kind == "radius" or constraint.kind == "diameter" and sketch.plane == "XY")
                                 and entity is not None
                                 and entity.type == "circle" and len(profile) == 1 and profile[0] == entity
                                 and all((item.kind == "radius" or item.kind == "diameter" and sketch.plane == "XY")
                                         and item.entity_ids == [entity.entity_id]
                                         and item.value is not None
                                         and math.isclose(item.value / (2 if item.kind == "diameter" else 1),
                                                          (constraint.value or 0) / (2 if constraint.kind == "diameter" else 1),
                                                          rel_tol=1e-7, abs_tol=1e-4)
                                         for item in driving_constraints))
                multiwire_circle_target = (constraint is not None and constraint.kind == "radius"
                                           and entity is not None and entity.type == "circle"
                                           and len(profile) > 1 and single_cut
                                           and all(item.kind == "radius" and item.entity_ids == [entity.entity_id]
                                                   and item.value is not None
                                                   and math.isclose(item.value, constraint.value or 0,
                                                                    rel_tol=1e-7, abs_tol=1e-4)
                                                   for item in driving_constraints
                                                   if entity.entity_id in item.entity_ids)
                                           and any(item.kind == "radius" and item.entity_ids == [entity.entity_id]
                                                   for item in driving_constraints))
                arc_target = (constraint is not None and entity is not None and entity.type == "arc"
                              and len(consumers) == 1 and consumers[0].type == "cut"
                              and constraint.kind in ("radius", "diameter") and _arc_dimension_profile(sketch, constraint))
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
                        or not driving_constraints or not (line_target or distance_target or axis_distance_target or angle_target
                                                          or circle_target or multiwire_circle_target
                                                          or arc_target or arc_angle_target or non_xy_arc_target
                                                          or orientation_target)):
                    raise ValueError("Sketch annotations require a supported CNC profile dimension or circle/arc target")
                is_angle = constraint.kind in ("angle", "arc_angle", "orientation")
                if annotation.kind != ("angular" if is_angle else "linear") or annotation.symbol is not None or annotation.datum_ids:
                    raise ValueError("Sketch annotations support linear lengths, distances/radii/diameters or angular constraints")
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
        if len({mate.mate_id for mate in self.mates}) != len(self.mates):
            raise ValueError("Mate IDs must be unique within a project")
        for mate in self.mates:
            if mate.status == "invalid":
                continue
            parent = instances.get(mate.parent_instance_id)
            child = instances.get(mate.child_instance_id)
            if parent is None or child is None or parent.instance_id == child.instance_id:
                raise ValueError("Valid mates must connect two different current instances")
            parent_definition, child_definition = definitions[parent.definition_id], definitions[child.definition_id]
            if parent_definition.kind == "reference" or child_definition.kind == "reference":
                raise ValueError("Mates must connect physical parts")
            parent_datum = next((datum for datum in parent_definition.datums if datum.datum_id == mate.parent_datum_id), None)
            child_datum = next((datum for datum in child_definition.datums if datum.datum_id == mate.child_datum_id), None)
            if (parent_datum is None or child_datum is None
                    or parent_datum.status != "valid" or child_datum.status != "valid"):
                raise ValueError("Valid mates must reference current valid datums on both parts")
            if mate.kind == "coincident":
                allowed = ({"plane", "point"} if "plane" in (parent_datum.kind, child_datum.kind)
                           else {"point", "frame"})
            elif mate.kind in ("coaxial", "angle"):
                allowed = {"axis", "plane", "frame"} if mate.kind == "angle" else {"axis", "frame"}
            else:
                allowed = {"point", "frame"}
            if parent_datum.kind not in allowed or child_datum.kind not in allowed:
                raise ValueError("Mate datum kinds do not match the mate type")
        if self.mate_solution is not None and self.mate_solution.design_version != self.current_version:
            raise ValueError("Mate solve report must belong to the current design version")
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
                                  if instance.definition_id not in self.inactive_definition_ids and (
                                      definitions[instance.definition_id].source_part_id is not None
                                      or definitions[instance.definition_id].source_has_geometry)}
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
        solid_roots = [f for f in self.features if f.type in SOLID_ROOT_TYPES
                       and f.parameters.get("operation", "add") == "add"
                       and f.target_definition_id is None and not f.depends_on]
        if solid_roots and (stocks or sheet_blanks):
            raise ValueError("Freeform roots cannot be mixed with CNC stock or sheet metal blanks")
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
        if solid_roots:
            if len(shells) > 1:
                raise ValueError("Only one shell base is supported")
            shell = shells[0] if shells else None
            roots = {root.feature_id for root in solid_roots}
            body_operations = SOLID_ROOT_TYPES | {"cut", "hole", "fillet", "chamfer", "hollow", "draft", "pattern", "mirror", "boolean"}
            body_owners = {root_id: root_id for root_id in roots}
            if shell:
                if shell.depends_on:
                    raise ValueError("Shell must be a root feature")
                body_owners[shell.feature_id] = shell.feature_id
            feature_by_id = {feature.feature_id: feature for feature in self.features}
            ordered_ids = dependency_order(self.features)
            positions = {feature_id: index for index, feature_id in enumerate(ordered_ids)}
            consumed_tools = {}
            consumed_roots = set()
            # shortcut: Boolean operands are native freeform roots and tools have no modifiers; add body snapshots to extend this.
            for feature in self.features:
                if feature.type != "boolean" or feature.suppressed:
                    continue
                target_id = feature.parameters["target_feature_id"]
                tool_id = feature.parameters["tool_feature_id"]
                if (target_id not in roots or tool_id not in roots
                        or target_id == tool_id or not {target_id, tool_id} <= set(feature.depends_on)
                        or roots.intersection(feature.depends_on) != {target_id, tool_id}):
                    raise ValueError(f"{feature.feature_id} must combine two independent native solid roots")
                if (target_id in consumed_roots or tool_id in consumed_roots
                        or target_id in consumed_tools or tool_id in consumed_tools):
                    raise ValueError("A boolean operand body cannot be consumed by more than one operation")
                consumed_tools[tool_id] = feature.feature_id
                if feature.parameters["operation"] == "split":
                    consumed_roots.add(target_id)
                for other in self.active_features:
                    if other is not feature and tool_id in other.depends_on:
                        raise ValueError("A boolean tool body must not have dependent features")
                    if (feature.parameters["operation"] == "split" and other is not feature
                            and other.feature_id != target_id and target_id in other.depends_on
                            and positions[other.feature_id] > positions[feature.feature_id]):
                        raise ValueError("A split must be the last operation on its target body")
            consumed_roots.update(consumed_tools)
            consumed_definitions = {item.definition_id for item in self.part_definitions
                                    if item.source_part_id in consumed_roots}
            if (any(item.datums for item in self.part_definitions if item.definition_id in consumed_definitions)
                    or any(item.datum_definition_id in consumed_definitions for item in self.sketches)):
                raise ValueError("Boolean-consumed parts cannot own local datums or datum-bound sketches")
            instances_by_id = {item.instance_id: item for item in self.instances}
            if any(joint.status == "valid" and any(
                    instances_by_id.get(instance_id)
                    and instances_by_id[instance_id].definition_id in consumed_definitions
                    for instance_id in (joint.parent_instance_id, joint.child_instance_id))
                   for joint in self.joints):
                raise ValueError("Boolean-consumed parts cannot be connected by a valid assembly joint")
            for root_id in consumed_roots:
                definition = next((item for item in self.part_definitions if item.source_part_id == root_id), None)
                if definition is None:
                    continue
                placements = [item for item in self.instances if item.definition_id == definition.definition_id]
                if (len(placements) != 1 or placements[0].parent_instance_id is not None
                        or placements[0].pose.model_dump() != Pose().model_dump()):
                    raise ValueError("Boolean operands must each have one unplaced native part instance")
            for feature_id in ordered_ids:
                feature = feature_by_id[feature_id]
                if feature.feature_id in roots or feature is shell:
                    continue
                if feature.type == "boolean":
                    target_owner = body_owners.get(feature.parameters["target_feature_id"])
                    tool_owner = body_owners.get(feature.parameters["tool_feature_id"])
                    if (target_owner not in roots or tool_owner not in roots or target_owner == tool_owner
                            or {body_owners[item] for item in feature.depends_on if item in body_owners}
                            != {target_owner, tool_owner}
                            or not {feature.parameters["target_feature_id"], feature.parameters["tool_feature_id"]}
                            <= set(feature.depends_on)):
                        raise ValueError(f"{feature.feature_id} has invalid native Boolean body dependencies")
                    body_owners[feature.feature_id] = target_owner
                    continue
                dependency_owners = {body_owners[item] for item in feature.depends_on if item in body_owners}
                if len(dependency_owners) > 1:
                    raise ValueError(f"{feature.feature_id} cannot depend on features from different part bodies")
                if feature.target_definition_id is not None:
                    if dependency_owners:
                        raise ValueError(f"{feature.feature_id} cannot target an imported part and a native body")
                    continue
                if feature.type in ("component", "lid", "locator", "snap_fit"):
                    if dependency_owners.intersection(roots):
                        raise ValueError(f"{feature.feature_id} cannot depend on a freeform body as a separate part")
                    if feature.type != "component" or shell:
                        if shell is None or shell.feature_id not in feature.depends_on:
                            raise ValueError(f"{feature.feature_id} must depend on shell {shell.feature_id if shell else ''}")
                    continue
                if dependency_owners & roots:
                    owner = next(iter(dependency_owners))
                    if (feature.type not in body_operations or owner not in feature.depends_on
                            or shell and shell.feature_id in feature.depends_on):
                        raise ValueError(f"{feature.feature_id} must depend on exactly one freeform root body")
                    target = feature.parameters.get("target_feature_id")
                    if target and body_owners.get(target) != owner:
                        raise ValueError(f"{feature.feature_id} cannot target a feature from another part body")
                    body_owners[feature.feature_id] = owner
                elif shell and shell.feature_id in feature.depends_on:
                    body_owners[feature.feature_id] = shell.feature_id
                elif shell is None:
                    raise ValueError(f"{feature.feature_id} must depend on a supported freeform root body")
                else:
                    raise ValueError(f"{feature.feature_id} must depend on shell {shell.feature_id}")
            if shell:
                if sum(item.type == "lid" for item in self.features) > 1:
                    raise ValueError("Only one lid is supported")
                lids = [item for item in self.features if item.type == "lid"]
                lid_features = [item for item in self.features if item.type in ("locator", "snap_fit")]
                if lid_features and (not lids or any(
                        not {shell.feature_id, lids[0].feature_id} <= set(item.depends_on)
                        for item in lid_features)):
                    raise ValueError("Lid locating and snap features require dependencies on both the shell and lid")
            return self
        if self.spec.process == "cnc" and shells:
            raise ValueError("CNC machining features require a stock-based CNC project")
        if not shells and not self.step_imports and not self.features:
            if self.part_definitions or self.instances or self.geometry is not None or self.checks:
                raise ValueError("A blank project without solid features cannot contain parts, geometry or manufacturing checks")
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

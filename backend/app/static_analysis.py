from __future__ import annotations

import math
import hashlib
import json
import asyncio
import os
import platform
import signal
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Literal
from pathlib import Path

from pydantic import Field, model_validator

from .domain import GeometryPart, Project, StrictModel
from .materials import MaterialSource
from .artifact_files import file_record


Vector3 = list[float]


class StaticLoadRegion(StrictModel):
    region_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    origin_mm: Vector3 = Field(min_length=3, max_length=3)
    normal: Vector3 = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def finite_unit_plane(self):
        if any(not math.isfinite(value) or abs(value) > 1_000_000 for value in self.origin_mm):
            raise ValueError("Static load region origin must be within ±1,000,000 mm")
        if any(not math.isfinite(value) for value in self.normal):
            raise ValueError("Static load region plane must be finite")
        if not math.isclose(math.hypot(*self.normal), 1, rel_tol=0, abs_tol=1e-8):
            raise ValueError("Static load region normal must be a unit vector")
        return self


class StaticBoundary(StrictModel):
    boundary_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    region_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    kind: Literal["fixed", "displacement", "pressure", "force", "moment", "dynamic_wrench"]
    displacement_mm: list[float | None] | None = Field(default=None, min_length=3, max_length=3)
    pressure_pa: float | None = Field(default=None, ge=-1e12, le=1e12)
    force_n: Vector3 | None = Field(default=None, min_length=3, max_length=3)
    moment_nm: Vector3 | None = Field(default=None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def one_complete_value(self):
        provided = {
            "displacement": self.displacement_mm is not None,
            "pressure": self.pressure_pa is not None,
            "force": self.force_n is not None,
            "moment": self.moment_nm is not None,
        }
        expected = self.kind if self.kind in provided else None
        if sum(provided.values()) != (0 if expected is None else 1) or (expected and not provided[expected]):
            raise ValueError("Static boundary must contain exactly the value required by its kind")
        vectors = [value for value in (self.displacement_mm, self.force_n, self.moment_nm) if value is not None]
        if any(not math.isfinite(value) for vector in vectors for value in vector if value is not None):
            raise ValueError("Static boundary vectors must be finite")
        if self.pressure_pa is not None and not math.isfinite(self.pressure_pa):
            raise ValueError("Static pressure must be finite")
        if self.displacement_mm is not None and all(value is None for value in self.displacement_mm):
            raise ValueError("A prescribed displacement must constrain at least one component")
        if self.force_n is not None and not any(self.force_n):
            raise ValueError("Applied force must be nonzero")
        if self.moment_nm is not None and not any(self.moment_nm):
            raise ValueError("Applied moment must be nonzero")
        if self.pressure_pa == 0:
            raise ValueError("Applied pressure must be nonzero")
        return self


class StaticDynamicBinding(StrictModel):
    source_type: Literal["joint_reaction", "joint_actuator", "spring"]
    source_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    region_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class StaticDynamicsSnapshot(StrictModel):
    run_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    sample_time_s: float = Field(gt=0)
    bindings: list[StaticDynamicBinding] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def unique_sources(self):
        sources = [(item.source_type, item.source_id) for item in self.bindings]
        if len(sources) != len(set(sources)):
            raise ValueError("Dynamic load sources must have exactly one region binding")
        return self


class StaticAnalysisRequest(StrictModel):
    expected_version: int = Field(ge=1)
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    regions: list[StaticLoadRegion] = Field(min_length=1, max_length=32)
    boundaries: list[StaticBoundary] = Field(min_length=1, max_length=64)
    target_element_size_mm: float = Field(gt=0, le=1000)
    minimum_thickness_mm: float | None = Field(default=None, gt=0, le=1000)
    thickness_axis: Vector3 | None = Field(default=None, min_length=3, max_length=3)
    elements_through_thickness: int = Field(default=3, ge=2, le=10)
    isotropic_assumption_confirmed: bool = False
    dynamics_snapshot: StaticDynamicsSnapshot | None = None

    @model_validator(mode="after")
    def complete_boundary_and_mesh(self):
        region_ids = [region.region_id for region in self.regions]
        boundary_ids = [boundary.boundary_id for boundary in self.boundaries]
        if len(region_ids) != len(set(region_ids)) or len(boundary_ids) != len(set(boundary_ids)):
            raise ValueError("Static region and boundary IDs must be unique")
        boundary_regions = [boundary.region_id for boundary in self.boundaries]
        if len(boundary_regions) != len(set(boundary_regions)):
            raise ValueError("Each named static region must have exactly one boundary condition")
        if any(boundary.region_id not in region_ids for boundary in self.boundaries):
            raise ValueError("Every static boundary must reference a named load region")
        if {boundary.region_id for boundary in self.boundaries} != set(region_ids):
            raise ValueError("Every named load region must be used by a boundary")
        support_regions = {boundary.region_id for boundary in self.boundaries if boundary.kind in ("fixed", "displacement")}
        load_regions = {boundary.region_id for boundary in self.boundaries
                        if boundary.kind in ("pressure", "force", "moment", "dynamic_wrench")}
        if not support_regions or (not load_regions and self.dynamics_snapshot is None):
            raise ValueError("Static analysis requires a support and an applied or dynamic load")
        if support_regions & load_regions:
            raise ValueError("A named load region cannot be both a support and an applied load")
        if self.dynamics_snapshot is None and any(boundary.kind == "dynamic_wrench" for boundary in self.boundaries):
            raise ValueError("A dynamic wrench boundary requires a dynamics snapshot")
        if self.dynamics_snapshot is not None:
            binding_regions = {binding.region_id for binding in self.dynamics_snapshot.bindings}
            if any(region_id not in region_ids for region_id in binding_regions):
                raise ValueError("Dynamic bindings must reference named static load regions")
            dynamic_regions = {boundary.region_id for boundary in self.boundaries if boundary.kind == "dynamic_wrench"}
            if dynamic_regions - binding_regions:
                raise ValueError("Every dynamic wrench region must have a source binding")
        if self.minimum_thickness_mm is None and self.elements_through_thickness != 3:
            raise ValueError("Thickness layer count requires an explicit minimum thickness")
        if (self.minimum_thickness_mm is None) != (self.thickness_axis is None):
            raise ValueError("Thickness refinement requires both a minimum thickness and its axis")
        if self.thickness_axis is not None and (
                any(not math.isfinite(value) for value in self.thickness_axis)
                or not math.isclose(math.hypot(*self.thickness_axis), 1, rel_tol=0, abs_tol=1e-8)):
            raise ValueError("Thickness refinement axis must be a finite unit vector")
        return self


class StaticMeshSource(StrictModel):
    design_version: int = Field(ge=1)
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    file_name: Literal["static-part.step"]
    size: int = Field(gt=0, le=100 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class StaticMeshResult(StrictModel):
    gmsh_version: Literal["4.15.2"]
    element_type: Literal["C3D10"]
    node_count: int = Field(ge=4, le=1_000_000)
    element_count: int = Field(ge=1, le=500_000)
    estimated_element_count: int = Field(ge=1, le=500_000)
    minimum_scaled_jacobian: float = Field(gt=0, le=1)
    target_element_size_m: float = Field(gt=0)
    elements_through_thickness: int = Field(ge=2, le=10)
    thickness_projection_span_m: float | None = Field(default=None, ge=0)
    maximum_element_projection_m: float | None = Field(default=None, ge=0)
    regions: dict[str, dict[str, float | int]]


class StaticReaction(StrictModel):
    region_id: str
    force_n: Vector3
    moment_nm: Vector3


class StaticDynamicsConnection(StrictModel):
    source_type: Literal["joint_reaction", "joint_actuator", "spring"]
    source_id: str
    region_id: str
    force_n: Vector3
    moment_nm: Vector3
    point_m: Vector3


class StaticDynamicsSnapshotResult(StrictModel):
    run_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    design_version: int = Field(ge=1)
    sample_time_s: float = Field(gt=0)
    target_instance_id: str
    dynamics_input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    center_of_mass_m: Vector3
    body_force_n: Vector3
    body_moment_about_com_nm: Vector3
    connections: list[StaticDynamicsConnection] = Field(max_length=256)
    omitted_support_joint_ids: list[str] = Field(max_length=128)


class StaticFieldFile(StrictModel):
    file_name: Literal["field.bin"]
    size: int = Field(gt=16, le=50 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    vertex_count: int = Field(ge=4, le=1_000_000)
    triangle_count: int = Field(ge=1, le=2_000_000)
    minimum_von_mises_pa: float = Field(ge=0)
    maximum_von_mises_pa: float = Field(ge=0)
    maximum_displacement_m: float = Field(ge=0)


class StaticAnalysisResult(StrictModel):
    protocol_version: Literal["1"]
    solver: Literal["CalculiX 2.23"]
    design_version: int = Field(ge=1)
    instance_id: str
    material_id: str
    material_revision: str
    material_source: MaterialSource
    data_scope: Literal["bulk", "printed", "unspecified"]
    test_conditions: str
    mesh: StaticMeshResult
    converged: Literal[True]
    increments: int = Field(ge=1)
    maximum_displacement_m: float = Field(ge=0)
    maximum_von_mises_pa: float = Field(ge=0)
    allowable_stress_pa: float | None = Field(default=None, gt=0)
    allowable_source: MaterialSource | None = None
    safety_factor: float | None = Field(default=None, ge=0)
    reactions: list[StaticReaction] = Field(min_length=1, max_length=64)
    force_balance_relative_error: float = Field(ge=0)
    moment_balance_relative_error: float = Field(ge=0)
    dynamics_snapshot: StaticDynamicsSnapshotResult | None = None
    field_file: StaticFieldFile
    diagnostics: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def result_matches_mesh(self):
        if (self.allowable_stress_pa is None) != (self.allowable_source is None):
            raise ValueError("Static allowable stress must include its material source")
        if self.field_file.maximum_displacement_m > self.maximum_displacement_m * (1 + 1e-6) + 1e-12:
            raise ValueError("Static surface displacement cannot exceed the result's global maximum")
        if self.field_file.maximum_von_mises_pa > self.maximum_von_mises_pa * (1 + 1e-6) + 1e-9:
            raise ValueError("Nodal field stress cannot exceed the integration-point maximum")
        if (self.allowable_stress_pa is None or self.maximum_von_mises_pa == 0) != (self.safety_factor is None):
            raise ValueError("Static safety factor requires a sourced design allowable")
        if self.allowable_stress_pa is not None and self.maximum_von_mises_pa > 0:
            expected = self.allowable_stress_pa / self.maximum_von_mises_pa
            if not math.isclose(self.safety_factor, expected, rel_tol=1e-8, abs_tol=1e-12):
                raise ValueError("Static safety factor must match its sourced allowable and stress")
        return self


class StaticAnalysisRun(StrictModel):
    analysis_type: Literal["static"] = "static"
    run_id: str
    project_id: str
    user_id: str
    design_version: int = Field(ge=1)
    status: Literal["running", "completed", "failed", "timed_out", "cancelled"]
    request: StaticAnalysisRequest
    input_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    material_revisions: dict[str, str] = Field(default_factory=dict)
    result: StaticAnalysisResult | None = None
    error: dict[str, str] | None = None
    stale: bool = False
    created_at: str
    updated_at: str

    @model_validator(mode="after")
    def status_matches_result(self):
        if self.request.expected_version != self.design_version:
            raise ValueError("Static analysis request must match its source design version")
        if (self.status == "completed") != (self.result is not None):
            raise ValueError("A completed static analysis must include its result")
        if (self.status == "completed") != (self.input_sha256 is not None):
            raise ValueError("A completed static analysis must include its frozen input hash")
        if self.result is not None and self.result.design_version != self.design_version:
            raise ValueError("Static result must match its source design version")
        if self.result is not None:
            snapshot = self.result.dynamics_snapshot
            if (snapshot is None) != (self.request.dynamics_snapshot is None):
                raise ValueError("Static result must retain its dynamics snapshot source")
            if snapshot is not None and (
                    snapshot.run_id != self.request.dynamics_snapshot.run_id
                    or snapshot.sample_time_s != self.request.dynamics_snapshot.sample_time_s
                    or snapshot.design_version != self.design_version
                    or snapshot.target_instance_id != self.request.instance_id):
                raise ValueError("Static dynamics snapshot must match its request and source version")
        if (self.status in ("failed", "timed_out", "cancelled")) != (self.error is not None):
            raise ValueError("A terminal static failure must include a diagnostic")
        return self


@dataclass(frozen=True)
class PreparedStaticAnalysis:
    payload: dict
    input_sha256: str
    material_revisions: dict[str, str]


def validate_static_request(project: Project, request: StaticAnalysisRequest):
    if request.expected_version != project.current_version:
        raise ValueError("Static analysis must use the current requested design version")
    geometry = project.geometry or {}
    if (geometry.get("design_version") != request.expected_version or geometry.get("status") != "success"
            or not geometry.get("exact", {}).get("valid")):
        raise ValueError("Static analysis requires valid exact CAD from the requested version")
    instance = next((item for item in project.instances if item.instance_id == request.instance_id), None)
    definition = next((item for item in project.part_definitions
                       if instance and item.definition_id == instance.definition_id), None)
    part = next((GeometryPart.model_validate(item) for item in geometry.get("parts", [])
                 if item.get("part_id") == request.instance_id), None)
    if (instance is None or definition is None or definition.kind != "manufactured"
            or instance.definition_id in project.inactive_definition_ids
            or definition.manufacturing is None or part is None or part.kind != "manufactured"):
        raise ValueError("Static analysis requires one current manufactured part with a material snapshot")
    material = definition.manufacturing.material
    if material.young_modulus_mpa is None or material.poisson_ratio is None:
        raise ValueError("Static analysis requires sourced Young's modulus and Poisson ratio")
    if material.data_scope != "bulk" and not request.isotropic_assumption_confirmed:
        raise ValueError("Non-bulk material properties require an explicit isotropic assumption")
    return instance, material


def prepare_static_input(project: Project, request: StaticAnalysisRequest, mesh_source: dict,
                         dynamic_snapshot: dict | None = None) -> dict:
    instance, material = validate_static_request(project, request)
    geometry = project.geometry
    source = StaticMeshSource.model_validate(mesh_source)
    if source.design_version != request.expected_version or source.instance_id != request.instance_id:
        raise ValueError("Static mesh source must match the selected instance and design version")

    actual_size_mm = request.target_element_size_mm
    if request.minimum_thickness_mm is not None:
        actual_size_mm = min(actual_size_mm, request.minimum_thickness_mm / (2 * request.elements_through_thickness))
    regions = [{**region.model_dump(), "origin_m": [value / 1000 for value in region.origin_mm]}
               for region in request.regions]
    boundaries = []
    for boundary in request.boundaries:
        value = boundary.model_dump(exclude={"boundary_id", "region_id", "kind"}, exclude_none=True)
        if boundary.displacement_mm is not None:
            value["displacement_m"] = [None if component is None else component / 1000
                                       for component in boundary.displacement_mm]
            value.pop("displacement_mm")
        boundaries.append({"boundary_id": boundary.boundary_id, "region_id": boundary.region_id,
                           "kind": boundary.kind, **value})
    payload = {
        "protocol_version": "1", "design_version": project.current_version,
        "instance_id": instance.instance_id, "geometry_version": geometry["design_version"],
        "mesh_source": source.model_dump(),
        "material": {"material_id": material.material_id, "revision": material.revision,
                     "young_modulus_pa": material.young_modulus_mpa * 1e6,
                     "poisson_ratio": material.poisson_ratio,
                     "allowable_stress_pa": None if material.allowable_stress_mpa is None
                     else material.allowable_stress_mpa * 1e6,
                     "allowable_source": None if material.allowable_source is None
                     else material.allowable_source.model_dump(),
                     "data_scope": material.data_scope,
                     "source": material.source.model_dump(),
                     "test_conditions": material.test_conditions,
                     "isotropic_assumption_confirmed": request.isotropic_assumption_confirmed},
        "regions": [{"region_id": region["region_id"], "name": region["name"],
                     "origin_m": region["origin_m"], "normal": region["normal"]}
                    for region in regions],
        "boundaries": boundaries,
        "mesh": {"element_type": "C3D10", "target_element_size_m": actual_size_mm / 1000,
                 "minimum_thickness_m": None if request.minimum_thickness_mm is None
                 else request.minimum_thickness_mm / 1000,
                 "thickness_axis": request.thickness_axis,
                 "elements_through_thickness": request.elements_through_thickness},
    }
    if dynamic_snapshot is not None:
        payload["dynamic_snapshot"] = dynamic_snapshot
    return payload


def prepare_static_analysis(project: Project, request: StaticAnalysisRequest,
                            mesh_source: dict, dynamic_snapshot: dict | None = None) -> PreparedStaticAnalysis:
    payload = prepare_static_input(project, request, mesh_source, dynamic_snapshot)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > 8 * 1024 * 1024:
        raise ValueError("Static analysis input exceeds the 8 MB limit")
    return PreparedStaticAnalysis(payload, hashlib.sha256(encoded).hexdigest(),
                                  {request.instance_id: payload["material"]["revision"]})


STATIC_WORKER_TIMEOUT_S = 155


async def _terminate(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=5)
    except asyncio.TimeoutError:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()


async def run_static(workdir: Path, payload: dict) -> StaticAnalysisResult:
    output = workdir / "output"
    output.mkdir(mode=0o700, exist_ok=False)
    input_path = workdir / "input.json"
    input_path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    worker = Path(__file__).resolve().parents[2] / "scripts" / "solvers" / "static_analysis_worker.py"
    if platform.system() == "Darwin":
        runner = worker.with_name("run_static_container.py")
        command = [sys.executable, str(runner), "--workdir", str(workdir)]
    else:
        python = os.environ.get("STRUCTURE_STATIC_PYTHON")
        ccx = os.environ.get("STRUCTURE_CALCULIX_CCX")
        if not python or not ccx:
            raise RuntimeError("Static runtime is not configured; set STRUCTURE_STATIC_PYTHON and STRUCTURE_CALCULIX_CCX")
        command = [python, str(worker), "--input", str(input_path), "--output", str(output), "--ccx", ccx]
    process = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=STATIC_WORKER_TIMEOUT_S)
    except asyncio.TimeoutError:
        await _terminate(process)
        raise TimeoutError("Static worker exceeded the 155 second limit") from None
    except asyncio.CancelledError:
        await _terminate(process)
        raise
    if process.returncode == 124:
        raise TimeoutError("Static worker exceeded the 120 second container limit")
    if process.returncode != 0:
        diagnostic = stderr.decode("utf-8", errors="replace")[-1_000:].strip()
        raise RuntimeError(diagnostic or f"Static worker exited with status {process.returncode}")
    result_path, field_path = output / "result.json", output / "field.bin"
    if (not result_path.is_file() or result_path.is_symlink() or result_path.stat().st_size > 1024 * 1024
            or not field_path.is_file() or field_path.is_symlink()
            or not 16 < field_path.stat().st_size <= 50 * 1024 * 1024):
        raise RuntimeError("Static worker did not produce bounded result and field files")
    result = StaticAnalysisResult.model_validate_json(result_path.read_text(encoding="utf-8"))
    if file_record(field_path) != {"size": result.field_file.size, "sha256": result.field_file.sha256}:
        raise RuntimeError("Static field file does not match its result manifest")
    if (result.design_version != payload["design_version"] or result.instance_id != payload["instance_id"]
            or result.mesh.gmsh_version != "4.15.2"
            or result.material_id != payload["material"]["material_id"]
            or result.material_revision != payload["material"]["revision"]
            or result.material_source.model_dump() != payload["material"]["source"]
            or result.allowable_stress_pa != payload["material"]["allowable_stress_pa"]
            or (result.allowable_source.model_dump() if result.allowable_source else None)
            != payload["material"]["allowable_source"]
            or set(result.mesh.regions) != {region["region_id"] for region in payload["regions"]}
            or result.force_balance_relative_error > 0.01 or result.moment_balance_relative_error > 0.01):
        raise RuntimeError("Static result does not match its frozen input")
    return result

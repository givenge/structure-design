from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import signal
import sys
from typing import Annotated, Literal, Union
from uuid import uuid4

from pydantic import Field, model_validator

from .domain import GeometryPart, Project, StrictModel
from .materials import MaterialSnapshot


class LinearSpringDamper(StrictModel):
    spring_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    kind: Literal["linear"]
    parent_instance_id: str = Field(min_length=1, max_length=100)
    child_instance_id: str = Field(min_length=1, max_length=100)
    parent_datum_id: str = Field(min_length=1, max_length=100)
    child_datum_id: str = Field(min_length=1, max_length=100)
    stiffness_n_m: float = Field(ge=0, le=1e12)
    damping_n_s_m: float = Field(ge=0, le=1e12)
    rest_length_m: float = Field(ge=0, le=1e6)

    @model_validator(mode="after")
    def has_response(self):
        if self.stiffness_n_m == 0 and self.damping_n_s_m == 0:
            raise ValueError("A spring-damper must have stiffness or damping")
        if self.parent_instance_id == self.child_instance_id:
            raise ValueError("A spring-damper must connect two different instances")
        return self


class RotationalSpringDamper(StrictModel):
    spring_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    kind: Literal["rotational"]
    parent_instance_id: str = Field(min_length=1, max_length=100)
    child_instance_id: str = Field(min_length=1, max_length=100)
    parent_datum_id: str = Field(min_length=1, max_length=100)
    child_datum_id: str = Field(min_length=1, max_length=100)
    stiffness_n_m_rad: float = Field(ge=0, le=1e12)
    damping_n_m_s_rad: float = Field(ge=0, le=1e12)
    rest_angle_rad: float = Field(ge=-1e6, le=1e6)

    @model_validator(mode="after")
    def has_response(self):
        if self.stiffness_n_m_rad == 0 and self.damping_n_m_s_rad == 0:
            raise ValueError("A spring-damper must have stiffness or damping")
        if self.parent_instance_id == self.child_instance_id:
            raise ValueError("A spring-damper must connect two different instances")
        return self


SpringDamperInput = Annotated[Union[LinearSpringDamper, RotationalSpringDamper], Field(discriminator="kind")]


class DynamicsRequest(StrictModel):
    expected_version: int = Field(ge=1)
    duration_s: float = Field(gt=0, le=20)
    time_step_s: float = Field(gt=0, le=0.02)
    gravity_m_s2: list[float] = Field(default_factory=lambda: [0.0, 0.0, -9.80665], min_length=3, max_length=3)
    ground_instance_ids: list[str] = Field(default_factory=list, max_length=128)
    springs: list[SpringDamperInput] = Field(default_factory=list, max_length=64)
    clearance_threshold_mm: float = Field(default=1.0, ge=0, le=50)
    max_surface_motion_mm: float = Field(default=1.0, gt=0, le=50)

    @model_validator(mode="after")
    def bounded_analysis(self):
        if any(not math.isfinite(value) or abs(value) > 1_000 for value in self.gravity_m_s2):
            raise ValueError("Gravity must be finite and bounded in m/s²")
        if not math.isfinite(self.clearance_threshold_mm) or not math.isfinite(self.max_surface_motion_mm):
            raise ValueError("Trajectory sampling thresholds must be finite")
        if math.ceil(self.duration_s / self.time_step_s) > 2_000:
            raise ValueError("Dynamics analysis is limited to 2,000 time steps")
        if len(set(self.ground_instance_ids)) != len(self.ground_instance_ids):
            raise ValueError("Ground instance IDs must be unique")
        if len({spring.spring_id for spring in self.springs}) != len(self.springs):
            raise ValueError("Spring IDs must be unique within an analysis")
        return self


Vector3 = Annotated[list[float], Field(min_length=3, max_length=3)]


class BodyState(StrictModel):
    instance_id: str
    position_m: Vector3
    velocity_m_s: Vector3
    acceleration_m_s2: Vector3
    rotation_xyzw: list[float] = Field(min_length=4, max_length=4)
    angular_velocity_rad_s: Vector3
    angular_acceleration_rad_s2: Vector3

    @model_validator(mode="after")
    def finite_state(self):
        values = (self.position_m + self.velocity_m_s + self.acceleration_m_s2
                  + self.rotation_xyzw + self.angular_velocity_rad_s + self.angular_acceleration_rad_s2)
        if any(not math.isfinite(value) for value in values) or not math.isclose(
                math.hypot(*self.rotation_xyzw), 1, rel_tol=0, abs_tol=1e-6):
            raise ValueError("Dynamics body state must be finite with a unit quaternion")
        return self


class JointReaction(StrictModel):
    joint_id: str
    frame: Literal["joint_frame_on_child"] = "joint_frame_on_child"
    force_n: Vector3 | None
    torque_nm: Vector3 | None
    actuator_force_n: float | None = None
    actuator_torque_nm: float | None = None

    @model_validator(mode="after")
    def finite_reaction(self):
        values = ((self.force_n or []) + (self.torque_nm or [])
                  + [value for value in (self.actuator_force_n, self.actuator_torque_nm) if value is not None])
        if any(not math.isfinite(value) for value in values):
            raise ValueError("Dynamics reactions must be finite")
        return self


class SpringReaction(StrictModel):
    spring_id: str
    force_n: float | None = None
    torque_nm: float | None = None

    @model_validator(mode="after")
    def finite_reaction(self):
        if any(value is not None and not math.isfinite(value) for value in (self.force_n, self.torque_nm)):
            raise ValueError("Spring reactions must be finite")
        return self


class DynamicsSample(StrictModel):
    time_s: float = Field(ge=0)
    bodies: list[BodyState] = Field(max_length=128)
    joint_reactions: list[JointReaction] = Field(max_length=1000)
    spring_reactions: list[SpringReaction] = Field(max_length=64)


class TrajectoryPairResult(StrictModel):
    part_ids: list[str] = Field(min_length=2, max_length=2)
    first_sampled_collision_time_s: float | None = Field(default=None, ge=0)
    initial_interference_volume_mm3: float = Field(default=0, ge=0)
    maximum_interference_volume_mm3: float = Field(default=0, ge=0)
    minimum_distance_mm: float | None = Field(default=None, ge=0)
    closest_time_s: float | None = Field(default=None, ge=0)


class TrajectoryCheck(StrictModel):
    status: Literal["clear", "collision", "near", "inconclusive", "failed"]
    design_version: int = Field(ge=1)
    initial_time_s: float = Field(ge=0)
    final_time_s: float = Field(ge=0)
    last_checked_time_s: float = Field(ge=0)
    solver_sample_count: int = Field(ge=2, le=2001)
    checked_sample_count: int = Field(ge=0, le=20000)
    interpolated_sample_count: int = Field(ge=0, le=20000)
    pair_count: int = Field(ge=0, le=8128)
    pair_check_count: int = Field(ge=0, le=1_000_000)
    clearance_threshold_mm: float = Field(ge=0, le=50)
    requested_surface_motion_mm: float = Field(gt=0, le=50)
    maximum_surface_motion_mm: float = Field(ge=0)
    coverage_complete: bool
    initial_penetrations: list[TrajectoryPairResult] = Field(max_length=8128)
    collisions: list[TrajectoryPairResult] = Field(max_length=8128)
    near_pairs: list[TrajectoryPairResult] = Field(max_length=8128)
    diagnostics: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def consistent_status(self):
        if self.final_time_s < self.initial_time_s or not self.initial_time_s <= self.last_checked_time_s <= self.final_time_s:
            raise ValueError("Trajectory time interval is reversed")
        if self.status == "clear" and (self.collisions or not self.coverage_complete):
            raise ValueError("A clear trajectory must have complete coverage and no collisions")
        if self.status == "collision" and not self.collisions:
            raise ValueError("A collision result must include a colliding pair")
        if self.status == "near" and (self.collisions or not self.near_pairs or not self.coverage_complete):
            raise ValueError("A near result must include a near pair and complete coverage")
        if self.status == "inconclusive" and self.coverage_complete:
            raise ValueError("An inconclusive trajectory must identify incomplete coverage")
        if self.status == "failed" and not self.diagnostics:
            raise ValueError("A failed trajectory check must include a diagnostic")
        return self


class DynamicsWorkerResult(StrictModel):
    protocol_version: Literal["1"]
    solver: Literal["PyChrono 10.0.0"]
    design_version: int = Field(ge=1)
    samples: list[DynamicsSample] = Field(min_length=2, max_length=2001)
    trajectory: TrajectoryCheck | None = None

    @model_validator(mode="after")
    def increasing_times(self):
        times = [sample.time_s for sample in self.samples]
        if any(not math.isfinite(value) for value in times) or any(left >= right for left, right in zip(times, times[1:])):
            raise ValueError("Chrono sample times must be strictly increasing")
        if self.trajectory and self.trajectory.design_version != self.design_version:
            raise ValueError("Trajectory report must match the source design version")
        return self


class AnalysisRun(StrictModel):
    run_id: str
    project_id: str
    user_id: str
    design_version: int = Field(ge=1)
    status: Literal["running", "completed", "failed", "timed_out", "cancelled"]
    request: DynamicsRequest
    input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    material_revisions: dict[str, str] = Field(default_factory=dict)
    result: DynamicsWorkerResult | None = None
    error: dict[str, str] | None = None
    stale: bool = False
    created_at: str
    updated_at: str

    @model_validator(mode="after")
    def status_matches_result(self):
        if self.request.expected_version != self.design_version:
            raise ValueError("Analysis request must match its source design version")
        if (self.status == "completed") != (self.result is not None):
            raise ValueError("A completed analysis must include its Chrono result")
        if self.status == "completed" and self.result and self.result.trajectory is None:
            raise ValueError("A completed analysis must include its B-rep trajectory check")
        if (self.status in ("failed", "timed_out", "cancelled")) != (self.error is not None):
            raise ValueError("A failed analysis must include a diagnostic")
        return self


def body_in_si(part: GeometryPart, material: MaterialSnapshot) -> dict:
    if part.kind == "envelope" or part.volume_mm3 <= 0:
        raise ValueError("Dynamics requires a physical part with positive volume")
    if material.density_g_cm3 is None:
        raise ValueError("Dynamics requires a material density")
    if part.mass_properties is None:
        raise ValueError("Dynamics requires current CAD mass properties")

    density = material.density_g_cm3
    return {
        "part_id": part.part_id,
        "material_id": material.material_id,
        "material_revision": material.revision,
        "mass_kg": part.volume_mm3 * density / 1_000_000,
        "center_of_mass_m": [value / 1_000 for value in part.mass_properties.center_of_mass_mm],
        "inertia_tensor_kg_m2": [
            [value * density / 1_000_000_000_000 for value in row]
            for row in part.mass_properties.inertia_tensor_mm5
        ],
    }


def _rotate(quaternion: list[float], vector: list[float]) -> list[float]:
    x, y, z, w = quaternion
    qv = [x, y, z]
    uv = [qv[1] * vector[2] - qv[2] * vector[1],
          qv[2] * vector[0] - qv[0] * vector[2],
          qv[0] * vector[1] - qv[1] * vector[0]]
    uuv = [qv[1] * uv[2] - qv[2] * uv[1],
           qv[2] * uv[0] - qv[0] * uv[2],
           qv[0] * uv[1] - qv[1] * uv[0]]
    return [vector[i] + 2 * (w * uv[i] + uuv[i]) for i in range(3)]


def _multiply_quaternions(left: list[float], right: list[float]) -> list[float]:
    x1, y1, z1, w1 = left
    x2, y2, z2, w2 = right
    return [w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2]


def _world_datum_frame(instance, datum, instances, pivot) -> dict:
    point_mm = list(datum.pose.translation_mm)
    rotation = list(datum.pose.rotation_xyzw)
    if pivot is not None:
        point_mm = [point_mm[i] - pivot[i] for i in range(3)]
    seen = set()
    while instance is not None:
        if instance.instance_id in seen:
            raise ValueError("Dynamics instance hierarchy is cyclic")
        seen.add(instance.instance_id)
        rotated_mm = _rotate(instance.pose.rotation_xyzw, point_mm)
        point_mm = [instance.pose.translation_mm[i] + rotated_mm[i] for i in range(3)]
        rotation = _multiply_quaternions(instance.pose.rotation_xyzw, rotation)
        if pivot is not None or instance.parent_instance_id is None:
            break
        instance = instances.get(instance.parent_instance_id)
        if instance is None:
            raise ValueError("Dynamics instance hierarchy is missing a parent")
    if pivot is not None:
        point_mm = [point_mm[i] + pivot[i] for i in range(3)]
    return {
        "position_m": [value / 1_000 for value in point_mm],
        "rotation_xyzw": rotation,
    }


def build_worker_input(project: Project, request: DynamicsRequest, run_id: str) -> tuple[dict, dict[str, str]]:
    if request.expected_version != project.current_version:
        raise ValueError("Dynamics must use the current requested design version")
    geometry = project.geometry
    if (geometry is None or geometry.get("status") not in ("success", "rule_failure")
            or geometry.get("design_version") != project.current_version
            or not geometry.get("exact", {}).get("valid")):
        raise ValueError("Dynamics requires valid CAD geometry from the requested design version")
    definitions = {part.definition_id: part for part in project.part_definitions}
    instances = {part.instance_id: part for part in project.instances}
    parts = {part.part_id: part for part in (GeometryPart.model_validate(item) for item in geometry.get("parts", []))}
    bodies, material_revisions = [], {}
    for instance in project.instances:
        definition = definitions[instance.definition_id]
        if instance.definition_id in project.inactive_definition_ids:
            continue
        part = parts.get(instance.instance_id)
        if definition.kind == "reference":
            continue
        if part is None:
            raise ValueError(f"Physical instance {instance.instance_id} has no current CAD geometry")
        if definition.kind != "manufactured" or part.kind != "manufactured":
            raise ValueError(f"Physical instance {instance.instance_id} must be a manufactured part with a material snapshot")
        if definition.manufacturing is None:
            raise ValueError(f"Instance {instance.instance_id} has no material snapshot")
        body = body_in_si(part, definition.manufacturing.material)
        body.update({"instance_id": instance.instance_id,
                     "grounded": instance.instance_id in request.ground_instance_ids})
        bodies.append(body)
        material_revisions[instance.instance_id] = definition.manufacturing.material.revision
    if not bodies:
        raise ValueError("Dynamics requires at least one manufactured part with CAD geometry")
    if len(bodies) > 128:
        raise ValueError("Dynamics supports at most 128 physical instances per analysis")
    body_ids = {body["instance_id"] for body in bodies}
    if not set(request.ground_instance_ids) <= body_ids:
        raise ValueError("Ground instances must be manufactured parts with current CAD geometry")

    def datum_frame(instance_id: str, datum_id: str, allowed: set[str]) -> dict:
        instance = instances.get(instance_id)
        definition = definitions.get(instance.definition_id) if instance else None
        datum = next((item for item in definition.datums if item.datum_id == datum_id), None) if definition else None
        if (instance is None or instance_id not in body_ids or datum is None or datum.status != "valid"
                or datum.kind not in allowed):
            raise ValueError("Dynamics datum must reference a valid named frame on a physical instance")
        if datum.topology_source is not None and (datum.topology_source.topology_origin is not None
                or datum.topology_source.design_version != project.current_version):
            raise ValueError("Dynamics datum requires a current CAD topology source")
        pivot = None
        if datum.topology_source is not None and definition.source_part_id is not None:
            part = parts[instance_id]
            if part.local_bbox is None:
                raise ValueError("Linked native dynamics datum requires the part's local bounding box")
            # Associated native datums use authored coordinates around the CAD placement pivot.
            pivot = part.local_bbox.min
        return _world_datum_frame(instance, datum, instances, pivot)

    joints = []
    for joint in project.joints:
        if joint.status != "valid":
            raise ValueError(f"Joint {joint.joint_id} is invalid and must be rebound before dynamics")
        parent_kinds = child_kinds = {"frame"} if joint.kind == "fixed" else {"axis", "frame"}
        joints.append({"joint_id": joint.joint_id, "kind": joint.kind,
                       "parent_instance_id": joint.parent_instance_id,
                       "child_instance_id": joint.child_instance_id,
                       "parent_frame": datum_frame(joint.parent_instance_id, joint.parent_datum_id, parent_kinds),
                       "child_frame": datum_frame(joint.child_instance_id, joint.child_datum_id, child_kinds),
                       "limits": joint.limits.model_dump() if joint.limits else None,
                       "drive": joint.drive.model_dump() if joint.drive else None})
    if len(joints) > 128:
        raise ValueError("Dynamics supports at most 128 joints per analysis")

    springs = []
    for spring in request.springs:
        allowed = {"point", "frame"} if spring.kind == "linear" else {"axis", "frame"}
        parent_frame = datum_frame(spring.parent_instance_id, spring.parent_datum_id, allowed)
        child_frame = datum_frame(spring.child_instance_id, spring.child_datum_id, allowed)
        if spring.kind == "linear" and math.dist(parent_frame["position_m"], child_frame["position_m"]) <= 1e-6:
            raise ValueError(f"Linear spring {spring.spring_id} anchors must not coincide in the initial assembly")
        springs.append({**spring.model_dump(), "parent_frame": parent_frame, "child_frame": child_frame})
    estimated_result_size = (math.ceil(request.duration_s / request.time_step_s) + 1) * (
        len(bodies) * 750 + len(joints) * 400 + len(springs) * 150 + 100
    )
    if estimated_result_size > 45 * 1024 * 1024:
        raise ValueError("Dynamics output exceeds the 45 MB analysis limit; reduce the step count or assembly size")
    return ({"protocol_version": "1", "run_id": run_id, "design_version": project.current_version,
             "duration_s": request.duration_s, "time_step_s": request.time_step_s,
             "gravity_m_s2": request.gravity_m_s2, "bodies": bodies, "joints": joints, "springs": springs},
            material_revisions)


CHRONO_WORKER_TIMEOUT_S = 155


async def _terminate(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(process.wait(), timeout=10)
    except asyncio.TimeoutError:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()


async def run_chrono(directory: Path, payload: dict) -> DynamicsWorkerResult:
    run_id = payload["run_id"]
    workdir = directory / f"dynamics-{run_id}"
    workdir.mkdir(mode=0o700)
    input_path, output_path = workdir / "input.json", workdir / "output.json"
    try:
        input_path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        worker = Path(__file__).resolve().parents[2] / "scripts" / "solvers" / "chrono_worker.py"
        python = os.environ.get("STRUCTURE_CHRONO_PYTHON")
        if python:
            command = [python, str(worker), "--input", str(input_path), "--output", str(output_path)]
        elif platform.system() == "Darwin":
            runner = worker.with_name("run_chrono_container.py")
            command = [sys.executable, str(runner), "--workdir", str(workdir)]
        else:
            raise RuntimeError("Chrono runtime is not configured; set STRUCTURE_CHRONO_PYTHON to the locked Python 3.12 environment")
        process = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE,
                                                       stderr=asyncio.subprocess.PIPE, start_new_session=True)
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=CHRONO_WORKER_TIMEOUT_S)
        except asyncio.TimeoutError:
            await _terminate(process)
            raise TimeoutError("Chrono worker exceeded the 155 second limit") from None
        except asyncio.CancelledError:
            await _terminate(process)
            raise
        if process.returncode == 124:
            raise TimeoutError("Chrono worker exceeded the 120 second container limit")
        if process.returncode != 0:
            diagnostic = stderr.decode("utf-8", errors="replace")[-1000:].strip()
            raise RuntimeError(diagnostic or f"Chrono worker exited with status {process.returncode}")
        if not output_path.is_file() or output_path.stat().st_size > 50 * 1024 * 1024:
            raise RuntimeError("Chrono worker did not produce a bounded result file")
        result = DynamicsWorkerResult.model_validate_json(output_path.read_text(encoding="utf-8"))
        if result.design_version != payload["design_version"]:
            raise RuntimeError("Chrono result version does not match its frozen input")
        if not math.isclose(result.samples[-1].time_s, payload["duration_s"], rel_tol=0, abs_tol=1e-9):
            raise RuntimeError("Chrono result did not reach the requested final time")
        body_ids = {body["instance_id"] for body in payload["bodies"]}
        joint_ids = {joint["joint_id"] for joint in payload["joints"]}
        spring_ids = {spring["spring_id"] for spring in payload["springs"]}
        for sample in result.samples:
            if (len(sample.bodies) != len(body_ids) or {body.instance_id for body in sample.bodies} != body_ids
                    or len(sample.joint_reactions) != len(joint_ids) or {item.joint_id for item in sample.joint_reactions} != joint_ids
                    or len(sample.spring_reactions) != len(spring_ids) or {item.spring_id for item in sample.spring_reactions} != spring_ids):
                raise RuntimeError("Chrono result omitted a body, joint, or spring from its frozen input")
        return result
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@dataclass(frozen=True)
class PreparedDynamics:
    payload: dict
    input_sha256: str
    material_revisions: dict[str, str]
    trajectory_options: dict[str, float]


def prepare_dynamics(project: Project, request: DynamicsRequest, run_id: str) -> PreparedDynamics:
    payload, revisions = build_worker_input(project, request, run_id)
    trajectory_options = {"clearance_threshold_mm": request.clearance_threshold_mm,
                          "max_surface_motion_mm": request.max_surface_motion_mm}
    encoded = json.dumps({"solver": payload, "trajectory": trajectory_options}, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > 8 * 1024 * 1024:
        raise ValueError("Dynamics input exceeds the 8 MB limit")
    return PreparedDynamics(payload, hashlib.sha256(encoded).hexdigest(), revisions, trajectory_options)

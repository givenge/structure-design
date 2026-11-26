from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import math
import multiprocessing
import os
import re
import random
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field, ValidationError, model_validator

from .artifact_files import file_record
from .domain import derived_edge_point
from .domain import FEATURE_PARAMETER_UNITS, SKETCH_CONSTRAINT_UNITS, ParameterBinding
from .expressions import NamedParameter, expression_references
from .domain import SketchEntity, SketchEllipseSectionSource, SketchProjectionSource, SketchSectionSource, SketchSectionLoopSource
from .dynamics import AnalysisRun, DynamicsRequest, TrajectoryCheck, _rotate, prepare_dynamics, run_chrono
from .domain import MAX_STEP_IMPORT_BYTES, PARAMETERS, SOLID_ROOT_TYPES, AssemblyMate, Datum, DatumRecovery, DatumSourcePlane, DesignBrief, DrawingAnnotation, ExtractedRequirement, Feature, GeometryResult, Joint, MateSolveReport, ManufacturingRuleSet, ManufacturingSettings, Material, PartDefinition, PartInstance, Pose, Project, SheetMetalBendData, Sketch, SketchSolveReport, Specification, StepImport, StrictModel, TopologyOrigin, analyze_design_brief, brep_reference_id, default_project, invalidated_features, joint_topology, now
from .materials import material_catalog
from .project_document import MAX_PROJECT_DOCUMENT_BYTES, ProjectDocument
from .rules import hard_failures, run_checks
from .static_analysis import (StaticAnalysisRequest, StaticAnalysisRun, prepare_static_analysis,
                              run_static as run_calculix, validate_static_request)
from .static_loads import prepare_dynamic_static_loads
from .store import DesignError, Store


SKETCH_PREVIEW_TIMEOUT_SECONDS = 20


def _json_sha256(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class EmptyArguments(StrictModel):
    pass


class UpdateSpecArguments(StrictModel):
    patch: dict[str, Any]


class UpdateDesignBriefArguments(StrictModel):
    request_text: str | None = Field(default=None, max_length=12000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    confirmed_assumptions: list[str] | None = Field(default=None, max_length=20)


class FeatureInput(StrictModel):
    feature_id: str | None = None
    name: str
    type: str
    parameters: dict[str, Any]
    depends_on: list[str]
    target_definition_id: str | None = None


class CreateFeatureArguments(StrictModel):
    feature: FeatureInput
    before_feature_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class SetFeatureOrderArguments(StrictModel):
    feature_ids: list[str] = Field(max_length=100)


class SetRollbackPositionArguments(StrictModel):
    before_feature_id: str | None = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class UpdateFeatureArguments(StrictModel):
    feature_id: str
    parameters: dict[str, Any]


class SetNamedParametersArguments(StrictModel):
    parameters: list[NamedParameter] = Field(max_length=100)
    bindings: list[ParameterBinding] = Field(max_length=200)


class SetFeatureSuppressionArguments(StrictModel):
    feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    suppressed: bool


class DeleteFeatureArguments(StrictModel):
    feature_id: str
    confirm: Literal[True]


class CandidateArguments(StrictModel):
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    count: int = Field(default=6, ge=2, le=12)
    dynamics_run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    static_run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    static_max_von_mises_mpa: float | None = Field(default=None, gt=0, le=1e12)

    @model_validator(mode="after")
    def bounded_solver_constraints(self):
        if (self.static_run_id is None) != (self.static_max_von_mises_mpa is None):
            raise ValueError("A static run and maximum von Mises limit must be selected together")
        if (self.dynamics_run_id or self.static_run_id) and self.count > 2:
            raise ValueError("Solver-constrained candidate search is limited to two candidates")
        return self


class CompareArguments(StrictModel):
    run_id: str


class ApplyCandidateArguments(StrictModel):
    run_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    candidate_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class ExportArguments(StrictModel):
    format: Literal["step", "stl", "json", "bom", "dxf", "pdf"]


class AnalysisResultArguments(StrictModel):
    analysis_type: Literal["dynamics", "static"]
    run_id: str = Field(pattern=r"^[0-9a-f-]{36}$")


class DesignChange(StrictModel):
    tool: Literal["update_design_spec", "update_design_brief", "create_sketch", "update_sketch", "delete_sketch", "create_feature", "update_feature_parameters", "delete_feature", "recompute_model",
                  "create_part_instance", "update_part_instance_pose", "delete_part_instance",
                  "update_part_manufacturing", "set_parameter_locks", "set_named_parameters", "set_feature_suppression", "set_feature_order", "set_rollback_position",
                  "create_datum", "update_datum", "delete_datum", "create_joint", "update_joint", "delete_joint",
                  "create_mate", "update_mate", "delete_mate",
                  "add_drawing_annotation", "delete_drawing_annotation"]
    arguments: dict


class ApplyDesignChangesArguments(StrictModel):
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    changes: list[DesignChange] = Field(min_length=1, max_length=50)


class SetParameterLocksArguments(StrictModel):
    feature_id: str
    parameters: list[str] = Field(min_length=1, max_length=32)
    locked: bool


class CreateSketchArguments(StrictModel):
    sketch: Sketch


class UpdateSketchArguments(StrictModel):
    sketch: Sketch


class SketchProjectionDraft(Sketch):
    entities: list[SketchEntity] = Field(default_factory=list, max_length=64)


class SketchProjectionRequest(StrictModel):
    source_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    reference_id: str = Field(pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    design_version: int = Field(ge=1, strict=True)
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    constraint_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class SketchSectionRequest(SketchProjectionRequest):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class SketchEllipseSectionRequest(SketchSectionRequest):
    curve_type: Literal["ellipse"] = "ellipse"


class SketchSectionFaceRequest(StrictModel):
    entity_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    reference_id: str = Field(pattern=r"^brep_[a-f0-9]{64}$")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class SketchSectionLoopRequest(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source_feature_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    part_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    design_version: int = Field(ge=1, strict=True)
    constraint_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    face_references: list[SketchSectionFaceRequest] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def unique_faces(self):
        if (len({item.entity_id for item in self.face_references}) != 4
                or len({item.reference_id for item in self.face_references}) != 4
                or any(item.reference_id != brep_reference_id(self.design_version, self.part_id, "face", item.fingerprint)
                       for item in self.face_references)):
            raise ValueError("Section loop requires four distinct entity IDs and version-bound Face selections")
        return self


class PreviewSketchArguments(StrictModel):
    sketch: Sketch | SketchProjectionDraft
    projection: SketchProjectionRequest | None = None
    section: SketchSectionRequest | SketchEllipseSectionRequest | SketchSectionLoopRequest | None = None

    @model_validator(mode="after")
    def projection_draft(self):
        if self.projection is not None and self.section is not None:
            raise ValueError("Projection and Section requests are mutually exclusive")
        if not self.sketch.entities and self.projection is None and self.section is None:
            raise ValueError("An empty preview draft requires a model-derived request")
        return self


class DeleteSketchArguments(StrictModel):
    sketch_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class CreatePartInstanceArguments(StrictModel):
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    pose: Pose | None = None
    parent_instance_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class UpdatePartInstancePoseArguments(StrictModel):
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    pose: Pose


class UpdatePartManufacturingArguments(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    material_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    sheet_metal_bend_data: SheetMetalBendData | None = None


class AddDrawingAnnotationArguments(StrictModel):
    annotation: DrawingAnnotation


class DeleteDrawingAnnotationArguments(StrictModel):
    annotation_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class DeletePartInstanceArguments(StrictModel):
    instance_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    confirm: Literal[True]


class DatumArguments(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    datum: Datum


class DeleteDatumArguments(StrictModel):
    definition_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    datum_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: Literal[True]


class JointArguments(StrictModel):
    joint: Joint


class DeleteJointArguments(StrictModel):
    joint_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: Literal[True]


class MateArguments(StrictModel):
    mate: AssemblyMate


class DeleteMateArguments(StrictModel):
    mate_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    confirm: Literal[True]


class SolveAssemblyMatesArguments(StrictModel):
    locked_instance_ids: list[str] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def unique_locked_instances(self):
        if len(self.locked_instance_ids) != len(set(self.locked_instance_ids)):
            raise ValueError("Locked instance IDs must be unique")
        return self


MECHANISM_WRITES = {"create_datum", "update_datum", "delete_datum", "create_joint", "update_joint", "delete_joint",
                    "create_mate", "update_mate", "delete_mate"}
NO_RECOMPUTE_WRITES = MECHANISM_WRITES | {"set_parameter_locks", "update_design_brief",
                                         "add_drawing_annotation", "delete_drawing_annotation"}


TOOL_ARGUMENTS = {
    "get_capabilities": EmptyArguments, "get_design_spec": EmptyArguments, "get_design_brief": EmptyArguments, "list_features": EmptyArguments,
    "inspect_geometry": EmptyArguments, "run_manufacturing_checks": EmptyArguments,
    "run_dynamics": DynamicsRequest, "run_static_analysis": StaticAnalysisRequest,
    "get_analysis_result": AnalysisResultArguments,
    "update_design_spec": UpdateSpecArguments, "update_design_brief": UpdateDesignBriefArguments,
    "create_feature": CreateFeatureArguments,
    "update_feature_parameters": UpdateFeatureArguments, "delete_feature": DeleteFeatureArguments,
    "recompute_model": EmptyArguments, "apply_design_changes": ApplyDesignChangesArguments,
    "set_parameter_locks": SetParameterLocksArguments,
    "set_named_parameters": SetNamedParametersArguments,
    "set_feature_suppression": SetFeatureSuppressionArguments,
    "set_feature_order": SetFeatureOrderArguments,
    "set_rollback_position": SetRollbackPositionArguments,
    "list_sketches": EmptyArguments, "create_sketch": CreateSketchArguments,
    "update_sketch": UpdateSketchArguments, "preview_sketch": PreviewSketchArguments, "delete_sketch": DeleteSketchArguments,
    "list_assembly": EmptyArguments, "create_part_instance": CreatePartInstanceArguments,
    "update_part_instance_pose": UpdatePartInstancePoseArguments,
    "update_part_manufacturing": UpdatePartManufacturingArguments,
    "delete_part_instance": DeletePartInstanceArguments,
    "create_datum": DatumArguments, "update_datum": DatumArguments, "delete_datum": DeleteDatumArguments,
    "create_joint": JointArguments, "update_joint": JointArguments, "delete_joint": DeleteJointArguments,
    "create_mate": MateArguments, "update_mate": MateArguments, "delete_mate": DeleteMateArguments,
    "solve_assembly_mates": SolveAssemblyMatesArguments,
    "add_drawing_annotation": AddDrawingAnnotationArguments,
    "delete_drawing_annotation": DeleteDrawingAnnotationArguments,
    "generate_candidate": CandidateArguments,
    "compare_candidates": CompareArguments, "apply_candidate": ApplyCandidateArguments,
    "export_model": ExportArguments,
}


def merge_patch(original: dict, patch: dict) -> dict:
    result = copy.deepcopy(original)
    for key, value in patch.items():
        result[key] = merge_patch(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else value
    return result


def cad_task(project: dict, directory: str, motion_samples: list[dict] | None = None,
             clearance_threshold_mm: float = 1.0, max_surface_motion_mm: float = 1.0,
             mesh_instance_id: str | None = None) -> dict:
    from .cad import build_geometry
    return build_geometry(project, directory, motion_samples=motion_samples,
                          clearance_threshold_mm=clearance_threshold_mm,
                          max_surface_motion_mm=max_surface_motion_mm,
                          mesh_instance_id=mesh_instance_id)


def failed_trajectory(design_version: int, samples, options: dict[str, float], diagnostic: str) -> TrajectoryCheck:
    initial_time, final_time = samples[0].time_s, samples[-1].time_s
    return TrajectoryCheck(
        status="failed", design_version=design_version, initial_time_s=initial_time,
        final_time_s=final_time, last_checked_time_s=initial_time, solver_sample_count=len(samples),
        checked_sample_count=0, interpolated_sample_count=0, pair_count=0, pair_check_count=0,
        clearance_threshold_mm=options["clearance_threshold_mm"],
        requested_surface_motion_mm=options["max_surface_motion_mm"], maximum_surface_motion_mm=0,
        coverage_complete=False, initial_penetrations=[], collisions=[], near_pairs=[],
        diagnostics=[diagnostic[:1000] or "B-rep 轨迹检查失败"],
    )


async def _write_step_upload(source_name: str, chunks, directory: Path) -> tuple[Path, int, str]:
    if (not source_name or len(source_name) > 128 or source_name != Path(source_name).name
            or "/" in source_name or "\\" in source_name or Path(source_name).suffix.lower() not in (".step", ".stp")
            or any(ord(char) < 32 or ord(char) == 127 for char in source_name)):
        raise DesignError("invalid_step_filename", "文件名必须是安全的 .step 或 .stp 文件名", 422)
    destination = directory / "upload.step"
    digest, size = hashlib.sha256(), 0
    with destination.open("xb") as stream:
        async for chunk in chunks:
            size += len(chunk)
            if size > MAX_STEP_IMPORT_BYTES:
                raise DesignError("step_size_limit", "单个 STEP 文件最多 50 MB", 413)
            digest.update(chunk)
            stream.write(chunk)
    if not size:
        raise DesignError("empty_step_file", "STEP 文件不能为空", 422)
    return destination, size, digest.hexdigest()


class DesignService:
    def __init__(self, store: Store, build=None):
        self.store = store
        self.build = build
        self.executor = None if build else ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn"))
        self.worker_id = str(uuid4())
        self.worker_task = None
        self.work_available = asyncio.Event()
        self.analysis_tasks: dict[str, asyncio.Task] = {}
        self.analysis_slot = asyncio.Semaphore(2)
        self.sketch_preview_slot = asyncio.Semaphore(2)

    async def close(self):
        runs = list(self.analysis_tasks.items())
        for _, task in runs:
            task.cancel()
        if runs:
            await asyncio.gather(*(task for _, task in runs), return_exceptions=True)
            for run_id, _ in runs:
                self._cancel_unstarted_analysis(run_id)
        if self.worker_task:
            self.worker_task.cancel()
            try:
                await self.worker_task
            except asyncio.CancelledError:
                pass
            self.store.release_worker_tasks(self.worker_id)
        if self.executor:
            self.executor.shutdown(wait=True, cancel_futures=True)

    async def start(self):
        self.store.recover_interrupted_analysis_runs()
        if self.worker_task is None:
            self.worker_task = asyncio.create_task(self._work_tasks())

    async def run_dynamics(self, project_id: str, request: DynamicsRequest, actor_user_id: str, task_context=None):
        project = self.store.assert_version(project_id, request.expected_version)
        run_id = str(uuid4())
        timestamp = now()
        try:
            prepared = prepare_dynamics(project, request, run_id)
        except (ValueError, ValidationError) as exc:
            raise DesignError("invalid_dynamics_input", str(exc), 422) from None
        run = AnalysisRun(run_id=run_id, project_id=project_id, user_id=actor_user_id,
                          design_version=project.current_version, status="running", request=request,
                          input_sha256=prepared.input_sha256, material_revisions=prepared.material_revisions,
                          created_at=timestamp, updated_at=timestamp)
        saved = self.store.create_analysis_run(run.model_dump(mode="json"), actor_user_id, task_context)
        if saved["run_id"] != run_id:
            return AnalysisRun.model_validate(saved)
        self.analysis_tasks[run_id] = asyncio.create_task(self._execute_dynamics(project_id, project.current_version,
                                                                                  run_id, prepared))
        return run

    def _cancel_unstarted_analysis(self, run_id: str):
        run = self.store.get_analysis_run_for_id(run_id)
        if run and run["status"] == "running":
            self.store.update_analysis_run(run["project_id"], run_id,
                                           {"status": "cancelled", "input_sha256": run["input_sha256"],
                                            "material_revisions": run["material_revisions"], "result": None,
                                            "analysis_type": run.get("analysis_type", "dynamics"),
                                            "stale": self.store.load(run["project_id"]).current_version != run["design_version"],
                                            "error": {"code": "cancelled", "message": "分析已取消"}, "updated_at": now()})

    async def run_static_analysis(self, project_id: str, request: StaticAnalysisRequest, actor_user_id: str, task_context=None):
        project = self.store.assert_version(project_id, request.expected_version)
        dynamic_snapshot = None
        try:
            instance, material = validate_static_request(project, request)
            if request.dynamics_snapshot is not None:
                source_data = self.store.get_analysis_run(project_id, request.dynamics_snapshot.run_id)
                source_run = AnalysisRun.model_validate(source_data)
                source_project = self.store.load(project_id, version=request.expected_version)
                source_prepared = prepare_dynamics(source_project, source_run.request, source_run.run_id)
                dynamic_snapshot = prepare_dynamic_static_loads(project, request, source_run, source_prepared)
        except DesignError as exc:
            raise DesignError("invalid_static_input", exc.message, 422) from None
        except (ValueError, ValidationError) as exc:
            raise DesignError("invalid_static_input", str(exc), 422) from None
        run_id, timestamp = str(uuid4()), now()
        run = StaticAnalysisRun(
            run_id=run_id, project_id=project_id, user_id=actor_user_id,
            design_version=project.current_version, status="running", request=request,
            input_sha256=None, material_revisions={instance.instance_id: material.revision},
            created_at=timestamp, updated_at=timestamp,
        )
        initial = run.model_dump(mode="json")
        initial["analysis_type"] = "static"
        saved = self.store.create_analysis_run(initial, actor_user_id, task_context)
        if saved["run_id"] != run_id:
            return StaticAnalysisRun.model_validate(saved)
        self.analysis_tasks[run_id] = asyncio.create_task(
            self._execute_static_analysis(project, request, run_id, initial["material_revisions"], dynamic_snapshot))
        return run

    def get_analysis_result(self, project_id: str, run_id: str, analysis_type: str, actor_user_id: str):
        user = self.store.user_by_id(actor_user_id) if actor_user_id else None
        if not user or not (user["is_admin"] or self.store.project_role(project_id, actor_user_id)):
            raise DesignError("permission_revoked", "项目读取权限已撤销", 403)
        run = self.store.get_analysis_run(project_id, run_id, analysis_type)
        schema = AnalysisRun if analysis_type == "dynamics" else StaticAnalysisRun
        analysis = schema.model_validate(run).model_dump(mode="json", exclude={"user_id"})
        analysis["analysis_type"] = analysis_type
        analysis["stale"] = run["stale"] or run["design_version"] != self.store.load(project_id).current_version
        result = analysis["result"]
        if result is not None:
            if (result["design_version"] != analysis["design_version"]
                    or analysis_type == "static" and result["instance_id"] != analysis["request"]["instance_id"]):
                raise DesignError("invalid_analysis_result", "分析结果与冻结来源版本或目标零件不一致", 500)
            if analysis_type == "dynamics":
                samples = result.pop("samples")
                result["sample_count"] = len(samples)
                result["time_range_s"] = [samples[0]["time_s"], samples[-1]["time_s"]]
                trajectory = result["trajectory"]
                for key in ("initial_penetrations", "collisions", "near_pairs"):
                    pairs = trajectory[key]
                    trajectory[key + "_count"] = len(pairs)
                    trajectory[key] = pairs[:20]
            else:
                snapshot = result.get("dynamics_snapshot")
                if snapshot:
                    snapshot["connection_count"] = len(snapshot["connections"])
                    snapshot["connections"] = snapshot["connections"][:20]
            result["diagnostics"] = [str(item)[:1000] for item in result.get("diagnostics", [])[:20]]
        response = {"analysis": analysis}
        if len(json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 64 * 1024:
            raise DesignError("analysis_summary_too_large", "分析摘要超过64KiB；请使用工程分析面板读取完整结果", 422)
        return response

    async def _execute_static_analysis(self, project: Project, request: StaticAnalysisRequest,
                                       run_id: str, material_revisions: dict[str, str], dynamic_snapshot: dict | None):
        workdir = Path(tempfile.mkdtemp(prefix=f"static-{run_id}-", dir=self.store.artifacts))
        prepared = None
        try:
            async with self.analysis_slot:
                for imported_file in project.step_imports:
                    source = self.store.artifact_dir(project.id, imported_file.source_version) / imported_file.file_name
                    if file_record(source) != {"size": imported_file.size, "sha256": imported_file.sha256}:
                        raise RuntimeError("Imported STEP source does not match the current design revision")
                    destination = workdir / imported_file.file_name
                    try:
                        os.link(source, destination)
                    except OSError:
                        shutil.copyfile(source, destination)
                if self.build:
                    geometry = self.build(project.model_dump(), str(workdir), mesh_instance_id=request.instance_id)
                else:
                    future = asyncio.get_running_loop().run_in_executor(
                        self.executor, cad_task, project.model_dump(), str(workdir), None, 1.0, 1.0,
                        request.instance_id)
                    geometry = await asyncio.shield(future)
                if (geometry.get("status") != "success" or geometry.get("design_version") != request.expected_version
                        or not geometry.get("mesh_source")):
                    raise RuntimeError("同版精确 CAD 无法导出静力零件来源：" +
                                       "; ".join(geometry.get("diagnostics", []))[:800])
                prepared = prepare_static_analysis(project, request, geometry["mesh_source"], dynamic_snapshot)
                result = await run_calculix(workdir, prepared.payload)
                if result.design_version != request.expected_version or result.instance_id != request.instance_id:
                    raise RuntimeError("CalculiX result does not match the requested design version and instance")
                artifact_dir = self.store.analysis_artifact_dir(run_id)
                artifact_dir.mkdir(mode=0o700, exist_ok=False)
                os.replace(workdir / "output" / "field.bin", artifact_dir / "field.bin")
                completed = self.store.update_analysis_run(project.id, run_id, {
                    "status": "completed", "analysis_type": "static", "input_sha256": prepared.input_sha256,
                    "material_revisions": prepared.material_revisions, "result": result.model_dump(mode="json"),
                    "error": None, "stale": self.store.load(project.id).current_version != request.expected_version,
                    "updated_at": now(),
                })
                StaticAnalysisRun.model_validate(completed)
        except TimeoutError as exc:
            self._finish_static_failure(project.id, request.expected_version, run_id, "timed_out", "timed_out", str(exc),
                                        prepared, material_revisions)
        except asyncio.CancelledError:
            self._finish_static_failure(project.id, request.expected_version, run_id, "cancelled", "cancelled", "静力分析已取消",
                                        prepared, material_revisions)
            raise
        except Exception as exc:
            self._finish_static_failure(project.id, request.expected_version, run_id, "failed", "calculix_failed",
                                        str(exc)[:1000] or "CalculiX analysis failed", prepared, material_revisions)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            self.analysis_tasks.pop(run_id, None)

    def _finish_static_failure(self, project_id: str, design_version: int, run_id: str,
                               status: str, code: str, message: str, prepared, material_revisions):
        run = self.store.get_analysis_run_for_id(run_id)
        if not run or run["status"] != "running":
            return
        artifact_dir = self.store.analysis_artifact_dir(run_id)
        shutil.rmtree(artifact_dir, ignore_errors=True)
        self.store.update_analysis_run(project_id, run_id, {
            "status": status, "analysis_type": "static",
            "input_sha256": prepared.input_sha256 if prepared else None,
            "material_revisions": prepared.material_revisions if prepared else material_revisions,
            "result": None, "error": {"code": code, "message": message},
            "stale": self.store.load(project_id).current_version != design_version, "updated_at": now(),
        })

    async def cancel_static_analysis(self, project_id: str, run_id: str):
        self.store.get_static_analysis_run(project_id, run_id)
        task = self.analysis_tasks.get(run_id)
        if task is None:
            raise DesignError("analysis_not_running", "静力分析当前不在运行", 409)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self._cancel_unstarted_analysis(run_id)

    async def _check_dynamics_trajectory(self, project: Project, design_version: int, run_id: str,
                                         samples, options: dict[str, float]) -> TrajectoryCheck:
        directory = Path(tempfile.mkdtemp(prefix=f"trajectory-{run_id}-", dir=self.store.artifacts))
        try:
            for imported_file in project.step_imports:
                source = self.store.artifact_dir(project.id, imported_file.source_version) / imported_file.file_name
                if file_record(source) != {"size": imported_file.size, "sha256": imported_file.sha256}:
                    raise RuntimeError("导入 STEP 文件与轨迹检查的来源修订不一致")
                destination = directory / imported_file.file_name
                try:
                    os.link(source, destination)
                except OSError:
                    shutil.copyfile(source, destination)
            future = asyncio.get_running_loop().run_in_executor(
                self.executor, cad_task, project.model_dump(), str(directory),
                [sample.model_dump(mode="json") for sample in samples],
                options["clearance_threshold_mm"], options["max_surface_motion_mm"],
            )
            try:
                geometry = await asyncio.shield(future)
            except asyncio.CancelledError:
                try:
                    await future
                except Exception:
                    pass
                raise
            if geometry.get("status") != "success" or geometry.get("design_version") != design_version:
                raise RuntimeError("; ".join(geometry.get("diagnostics", [])) or "同版 B-rep 轨迹重建失败")
            if not geometry.get("trajectory"):
                raise RuntimeError("CAD worker 未返回轨迹检查结果")
            return TrajectoryCheck.model_validate(geometry["trajectory"])
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    async def _execute_dynamics(self, project_id: str, design_version: int, run_id: str, prepared):
        try:
            async with self.analysis_slot:
                result = await run_chrono(self.store.artifacts, prepared.payload)
                try:
                    project = self.store.load(project_id, design_version)
                    trajectory = await self._check_dynamics_trajectory(
                        project, design_version, run_id, result.samples, prepared.trajectory_options)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    trajectory = failed_trajectory(design_version, result.samples, prepared.trajectory_options, str(exc))
                result = result.model_copy(update={"trajectory": trajectory})
            stale = self.store.load(project_id).current_version != design_version
            self.store.update_analysis_run(
                project_id, run_id, {"status": "completed", "input_sha256": prepared.input_sha256,
                                     "material_revisions": prepared.material_revisions,
                                     "result": result.model_dump(mode="json"), "error": None,
                                     "stale": stale, "updated_at": now()})
        except TimeoutError as exc:
            error = {"code": "timed_out", "message": str(exc)}
            self.store.update_analysis_run(project_id, run_id, {"status": "timed_out", "input_sha256": prepared.input_sha256,
                                                               "material_revisions": prepared.material_revisions,
                                                               "result": None, "error": error,
                                                               "stale": self.store.load(project_id).current_version != design_version,
                                                               "updated_at": now()})
        except asyncio.CancelledError:
            self.store.update_analysis_run(project_id, run_id, {"status": "cancelled", "input_sha256": prepared.input_sha256,
                                                                "material_revisions": prepared.material_revisions,
                                                                "result": None,
                                                                "stale": self.store.load(project_id).current_version != design_version,
                                                                "error": {"code": "cancelled", "message": "分析已取消"},
                                                                "updated_at": now()})
            raise
        except Exception as exc:
            error = {"code": "chrono_failed",
                     "message": str(exc)[:1_000] or "Chrono 分析失败；原设计保持不变"}
            self.store.update_analysis_run(project_id, run_id, {"status": "failed", "input_sha256": prepared.input_sha256,
                                                               "material_revisions": prepared.material_revisions,
                                                               "result": None, "error": error,
                                                               "stale": self.store.load(project_id).current_version != design_version,
                                                               "updated_at": now()})
        finally:
            self.analysis_tasks.pop(run_id, None)

    async def cancel_dynamics(self, project_id: str, run_id: str):
        self.store.get_analysis_run(project_id, run_id)
        task = self.analysis_tasks.get(run_id)
        if task is None:
            raise DesignError("analysis_not_running", "该动力学分析当前不在运行", 409)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self._cancel_unstarted_analysis(run_id)
        return self.store.get_analysis_run(project_id, run_id)

    def notify_work(self):
        self.work_available.set()

    async def _work_tasks(self):
        while True:
            worker_id = f"{self.worker_id}:{uuid4()}"
            task = self.store.claim_task(worker_id)
            if task is None:
                self.work_available.clear()
                try:
                    await asyncio.wait_for(self.work_available.wait(), timeout=1)
                except asyncio.TimeoutError:
                    pass
                continue
            heartbeat = asyncio.create_task(self._renew_lease(task["id"], worker_id))
            try:
                from .agent import TaskInterrupted, run_agent
                project = self.store.load(task["project_id"])
                if project.ai_paused:
                    raise DesignError("ai_paused", "人工接管已暂停 AI；请先恢复项目再继续任务", 409)
                result = await run_agent(self, task["project_id"], project.current_version,
                                         task["payload"]["message"], user_id=task["user_id"],
                                         task_id=task["id"], worker_id=worker_id,
                                         conversation_state=task["conversation"],
                                         attempt=task["payload"].get("attempt", 0),
                                         attachment_bundle_id=task["payload"].get("attachment_bundle_id"))
                self.store.finish_task(task["id"], worker_id, "completed", result=result)
            except TaskInterrupted:
                pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error = {"code": exc.code, "message": exc.message} if isinstance(exc, DesignError) else {"code": "internal_error", "message": "任务执行失败；当前有效设计版本已保留"}
                self.store.finish_task(task["id"], worker_id, "failed", error=error)
            finally:
                heartbeat.cancel()
                try:
                    await heartbeat
                except asyncio.CancelledError:
                    pass
                self.store.release_worker_tasks(worker_id)
                if task["payload"].get("attachment_bundle_id"):
                    try:
                        if self.store.get_task(task["project_id"], task["id"])["status"] in ("completed", "failed", "cancelled"):
                            from .attachments import remove_attachment_bundle
                            remove_attachment_bundle(self.store.directory, task["payload"]["attachment_bundle_id"])
                    except DesignError:
                        pass

    async def _renew_lease(self, task_id, worker_id):
        while True:
            await asyncio.sleep(5)
            if not self.store.renew_task_lease(task_id, worker_id):
                return

    async def compute(self, project: Project, dirty: list[str], input_files: dict[str, Path] | None = None,
                      *, initialize_datum_sources: bool = False) -> tuple[Project, Path]:
        directory = self.store.artifacts / str(uuid4())
        directory.mkdir()
        try:
            if not project.active_features and not project.step_imports:
                for sketch in project.sketches:
                    if sketch.sketch_id not in project.evaluation_sketch_ids:
                        continue
                    preview = await self._solve_sketch_preview(project, sketch)
                    if preview["report"]["status"] in ("contradictory", "invalid_geometry"):
                        raise DesignError("geometry_failure", "草图求解失败；已保留最近有效版本",
                                          diagnostics=preview["report"]["diagnostics"])
                project.geometry, project.checks, project.assembly = None, [], []
                for feature in project.features:
                    feature.status, feature.diagnostics = "suppressed" if feature.suppressed else "dirty", []
                return Project.model_validate(project.model_dump()), directory
            # CAD needs new native roots' material snapshots; existing generated parts survive until post-CAD sync.
            self._sync_part_instances(project, {}, prune=False)
            payload = project.model_dump()
            payload["invalidated_feature_ids"] = dirty
            if initialize_datum_sources:
                payload["_initialize_datum_sources"] = True
            for imported_file in project.step_imports:
                destination = directory / imported_file.file_name
                source = (input_files or {}).get(imported_file.file_name)
                if source is None:
                    source = self.store.artifact_dir(project.id, imported_file.source_version) / imported_file.file_name
                if file_record(source) != {"size": imported_file.size, "sha256": imported_file.sha256}:
                    raise DesignError("invalid_step_source", "导入 STEP 文件与项目记录的摘要不符", 409)
                try:
                    os.link(source, destination)
                except OSError:
                    shutil.copyfile(source, destination)
            if self.build:
                geometry = self.build(payload, str(directory))
            else:
                # shortcut: cancellation waits for CAD output then rejects commit; add worker termination with P8 timeout supervision.
                future = asyncio.get_running_loop().run_in_executor(self.executor, cad_task, payload, str(directory))
                try:
                    geometry = await asyncio.shield(future)
                except asyncio.CancelledError:
                    try:
                        await future
                    except Exception:
                        pass
                    shutil.rmtree(directory, ignore_errors=True)
                    raise
            if geometry.get("status") not in ("success", "rule_failure"):
                raise DesignError(geometry.get("status", "internal_error"), "CAD 计算失败；已保留最近有效版本", diagnostics=geometry.get("diagnostics", []))
            if geometry.get("protocol_version") != "1" or geometry.get("design_version") != project.current_version:
                raise DesignError("stale_geometry", "CAD 协议或设计版本不一致", 500)
            try:
                for report in geometry.get("sketch_reports", []):
                    if any(type(report.get(key)) is not int for key in
                           ("entity_count", "constraint_count", "degrees_of_freedom", "wire_count", "closed_wire_count")):
                        raise ValueError("CAD sketch report counts must be integers")
                geometry = GeometryResult.model_validate(geometry).model_dump(exclude_none=True)
                self._refresh_projection_sketches(project, geometry.pop("projection_sketches"))
                reports = geometry["sketch_reports"]
                if (len(reports) != len(project.evaluation_sketch_ids)
                        or {report["sketch_id"] for report in reports} != project.evaluation_sketch_ids):
                    raise ValueError("CAD must report exactly every evaluated sketch once")
                for sketch in project.sketches:
                    if sketch.sketch_id not in project.evaluation_sketch_ids:
                        continue
                    matching = [report for report in reports if report["sketch_id"] == sketch.sketch_id]
                    if any(not item.driving for item in sketch.constraints) and len(matching) != 1:
                        raise ValueError("Reference dimensions require exactly one current sketch report")
                    for report in matching:
                        self._validate_reference_dimensions(sketch, report)
                if any(report["reference_dimensions"] and report["sketch_id"] not in {
                        sketch.sketch_id for sketch in project.sketches} for report in reports):
                    raise ValueError("Reference dimensions must belong to a current sketch")
            except (ValidationError, ValueError) as exc:
                raise DesignError("invalid_geometry_protocol", "CAD 结果未通过协议校验；已拒绝保存", 500) from exc
            if not geometry["exact"]["valid"] or geometry["exact"]["solid_count"] < 1:
                raise DesignError("geometry_failure", "CAD 未产生合法精确实体")
            imported_nodes = geometry.pop("imported_nodes", [])
            imported_files = geometry.pop("imported_files", [])
            datum_recoveries = geometry.pop("datum_recoveries", [])
            project.geometry = geometry
            self._sync_part_instances(project, geometry, imported_nodes)
            self._rebind_topology_datums(project, datum_recoveries)
            try:
                self._validate_projection_reports(project, geometry["sketch_reports"])
            except ValueError as exc:
                raise DesignError("invalid_geometry_protocol", "CAD 投影报告未绑定当前草图和平面；已拒绝保存", 500) from exc
            self._rebind_topology_annotations(project)
            for record in imported_files:
                imported = next((item for item in project.step_imports if item.import_id == record["import_id"]), None)
                if imported is None:
                    raise DesignError("invalid_geometry_protocol", "CAD 结果引用了未知 STEP 导入记录", 500)
                imported.source_units = record["source_units"]
                imported.unit_assumed = record["unit_assumed"]
            for feature in project.features:
                feature.status, feature.diagnostics = ("suppressed" if feature.suppressed else
                    "valid" if feature in project.active_features else "dirty"), []
            project.rule_set.wall_range = project.spec.wall_range.model_copy(deep=True)
            project.rule_set.material = project.spec.material.name
            project.assembly = [{"part_id": p["part_id"], "feature_ids": p["feature_ids"], "kind": p["kind"],
                                 "transform": self._pose_matrix(next((item.pose for item in project.instances if item.instance_id == p["part_id"]), Pose()))}
                                for p in geometry.get("parts", [])]
            project.checks = run_checks(project)
            return Project.model_validate(project.model_dump()), directory
        except Exception as exc:
            shutil.rmtree(directory, ignore_errors=True)
            if isinstance(exc, (DesignError, ValidationError)):
                raise
            raise DesignError("internal_error", "CAD 任务内部异常；未覆盖当前有效版本", 500) from exc

    @staticmethod
    def _pose_matrix(pose: Pose):
        x, y, z, w = pose.rotation_xyzw
        tx, ty, tz = pose.translation_mm
        return [
            1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0,
            2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0,
            2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0,
            tx, ty, tz, 1,
        ]

    @staticmethod
    def _part_material_default(project: Project):
        process = project.spec.process
        if process == "unspecified":
            return None
        grade = project.spec.material.name.strip().casefold()
        material = next((item for item in material_catalog()
                         if item.process == process and grade in (item.grade.casefold(), item.family.casefold())), None)
        return ManufacturingSettings(process=process, material=material) if material is not None else None

    @staticmethod
    def _sync_part_instances(project: Project, geometry: dict, imported_nodes: list[dict] | None = None,
                             *, prune: bool = True):
        root_features = [feature for feature in project.features if (
            feature.type in ("shell", "lid", "component", "stock")
            or feature.type == "sheet_blank" and feature.target_definition_id is None
            or feature.type in SOLID_ROOT_TYPES and feature.parameters.get("operation", "add") == "add"
            and feature.target_definition_id is None and not feature.depends_on)]
        definitions = {item.definition_id: item for item in project.part_definitions}
        source_by_instance = {item.instance_id: definitions[item.definition_id].source_part_id
                              for item in project.instances if item.definition_id in definitions
                              and definitions[item.definition_id].source_part_id is not None}
        generated = {source_by_instance.get(part["part_id"], part["part_id"]): part
                     for part in geometry.get("parts", [])}
        source_names = {feature.feature_id: feature.name for feature in root_features}
        source_kinds = {feature.feature_id: ("reference" if feature.type == "component" else "manufactured")
                        for feature in root_features}
        split_features = {feature.feature_id: feature for feature in project.active_features
                          if feature.type == "boolean" and feature.parameters["operation"] == "split"}
        if not prune:
            represented_roots = {split.parameters[key] for definition in project.part_definitions
                                 for source_id in definition.source_feature_ids
                                 if (split := split_features.get(source_id)) is not None
                                 for key in ("target_feature_id", "tool_feature_id")}
            for source_id in represented_roots:
                source_names.pop(source_id, None)
                source_kinds.pop(source_id, None)
        split_sources = {}
        for part in geometry.get("parts", []):
            split_id = next((feature_id for feature_id in part.get("feature_ids", [])
                             if feature_id in split_features), None)
            if split_id is None:
                continue
            source_id = source_by_instance.get(part["part_id"], part["part_id"])
            sources = split_sources.setdefault(split_id, [])
            if source_id not in sources:
                sources.append(source_id)
        for split_id, source_ids in split_sources.items():
            for index, source_id in enumerate(source_ids, start=1):
                source_names[source_id] = f"{split_features[split_id].name} · {index}"
                source_kinds[source_id] = "manufactured"
        for definition in project.part_definitions:
            if definition.definition_id in project.inactive_definition_ids:
                source_names.setdefault(definition.source_part_id, definition.name)
                source_kinds[definition.source_part_id] = definition.kind
            if (definition.source_part_id and any(item in split_features for item in definition.source_feature_ids)
                    and not any(instance.definition_id == definition.definition_id for instance in project.instances)):
                source_names.setdefault(definition.source_part_id, definition.name)
                source_kinds[definition.source_part_id] = "manufactured"
        if prune:
            project.part_definitions = [item for item in project.part_definitions
                                        if item.source_part_id is None or item.source_part_id in source_names]
            surviving = {item.definition_id for item in project.part_definitions}
            project.instances = [item for item in project.instances if item.definition_id in surviving]
        definitions = {item.definition_id: item for item in project.part_definitions}
        for source_id, name in source_names.items():
            definition = next((item for item in project.part_definitions if item.source_part_id == source_id), None)
            if definition is None:
                record = generated.get(source_id)
                feature_ids = record["feature_ids"] if record else [source_id]
                definition = PartDefinition(definition_id=source_id, name=name, kind=source_kinds[source_id],
                                            source_part_id=source_id, source_feature_ids=feature_ids,
                                            manufacturing=DesignService._part_material_default(project)
                                            if source_kinds[source_id] == "manufactured" else None)
                project.part_definitions.append(definition)
                project.instances.append(PartInstance(instance_id=source_id, definition_id=source_id, name=name))
            elif source_id in generated:
                definition.name = name
                definition.source_feature_ids = generated[source_id]["feature_ids"]
        existing_imports = {(item.import_id, item.source_node_id) for item in project.part_definitions if item.import_id}
        for node in imported_nodes or []:
            key = (node["import_id"], node["source_node_id"])
            if key in existing_imports:
                continue
            project.part_definitions.append(PartDefinition(
                definition_id=node["definition_id"], name=node["name"], kind=node["kind"],
                import_id=node["import_id"], source_node_id=node["source_node_id"],
                source_has_geometry=node["source_has_geometry"],
            ))
            project.instances.append(PartInstance(
                instance_id=node["instance_id"], definition_id=node["definition_id"], name=node["name"],
                pose=Pose.model_validate(node["pose"]), parent_instance_id=node.get("parent_instance_id"),
            ))
            existing_imports.add(key)

    async def create(self, name="工业控制器外壳", owner_id=None, template_id="enclosure", request_text=""):
        if template_id == "enclosure":
            project = default_project(name)
        elif template_id == "blank":
            brief = analyze_design_brief(request_text, template_id)
            project = Project(name=name, template_id=template_id, design_brief=brief,
                              spec=Specification(product_category="mechanical_assembly", process="unspecified",
                                                 material=Material(name="待确认", density_g_cm3=None, price_per_kg=None),
                                                 unknowns=brief.clarification_questions),
                              rule_set=ManufacturingRuleSet(process="unspecified", material="待确认",
                                                            source="空白项目；材料与工艺待需求澄清"))
        else:
            raise DesignError("invalid_project_template", "项目模板必须是 blank 或 enclosure", 422)
        project.template_id = template_id
        project.design_brief = analyze_design_brief(request_text, template_id)
        project.spec.unknowns = list(dict.fromkeys(project.spec.unknowns + project.design_brief.clarification_questions))
        message = "创建空白项目并记录需求" if template_id == "blank" else "创建初始参数化外壳并记录需求"
        project.history.append({"version": 1, "at": now(), "actor": "user", "tool": "create_project", "message": message})
        project, directory = await self.compute(project, [f.feature_id for f in project.features])
        try:
            self.store.save(project, 0, directory, "创建项目", owner_id=owner_id)
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        self.store.log(project.id, "user", "create_project", 1, "success", message)
        return project

    async def create_from_json(self, chunks, owner_id):
        contents = bytearray()
        async for chunk in chunks:
            contents.extend(chunk)
            if len(contents) > MAX_PROJECT_DOCUMENT_BYTES:
                raise DesignError("project_document_size_limit", "项目 JSON 最多 150 MiB", 413)
        try:
            document = ProjectDocument.model_validate_json(contents)
        except ValueError:
            raise DesignError("invalid_project_document", "JSON 不符合当前项目结构，或包含禁止的字段/来源记录", 422) from None
        project = document.project.model_copy(deep=True)
        definition_ids = {item.definition_id for item in project.part_definitions}
        instance_ids = {item.instance_id for item in project.instances}
        for feature in project.features:
            if (feature.topology_origin is None and (feature.parameters.get("edge_reference_id")
                                                     or feature.parameters.get("face_reference_id"))):
                # A selected edge can be consumed before the exported final B-rep exists.
                feature.topology_origin = TopologyOrigin(project_id=project.id, design_version=project.current_version)
        for annotation in project.drawing_annotations:
            if annotation.brep_reference_id is not None and annotation.topology_origin is None:
                annotation.topology_origin = TopologyOrigin(project_id=project.id, design_version=project.current_version)
        for definition in project.part_definitions:
            for datum in definition.datums:
                source = datum.topology_source
                if source is not None and source.topology_origin is None:
                    source.topology_origin = TopologyOrigin(project_id=project.id, design_version=source.design_version)
        for sketch in project.sketches:
            for constraint in sketch.constraints:
                source = constraint.projection_source or constraint.section_source
                if source is not None and source.topology_origin is None:
                    source.topology_origin = TopologyOrigin(project_id=project.id, design_version=project.current_version)
        project.id, project.current_version, project.created_at = str(uuid4()), 1, now()
        project.ai_paused = True
        for record in project.step_imports:
            record.source_version = 1
        message = "从当前 JSON 导入设计并重建 CAD"
        project.history = [{"version": 1, "at": project.created_at, "actor": "user", "tool": "import_json",
                            "message": message, "source_project_id": document.project.id,
                            "source_design_version": document.project.current_version,
                            "source_document_sha256": hashlib.sha256(contents).hexdigest()}]
        with tempfile.TemporaryDirectory(prefix="json-upload-", dir=self.store.artifacts) as staging:
            input_files = {}
            for record, source in document.decoded_sources():
                path = Path(staging) / record.file_name
                path.write_bytes(source)
                input_files[record.file_name] = path
            project, directory = await self.compute(project, [feature.feature_id for feature in project.features],
                                                    input_files=input_files, initialize_datum_sources=True)
            try:
                if (definition_ids != {item.definition_id for item in project.part_definitions}
                        or instance_ids != {item.instance_id for item in project.instances}):
                    raise DesignError("invalid_project_document", "JSON 的零件定义或实例数量与真实 CAD 来源不一致", 422)
                self.store.save(project, 0, directory, message, owner_id=owner_id,
                                audit=("user", "import_json", "success", message))
            except Exception:
                shutil.rmtree(directory, ignore_errors=True)
                raise
        return project

    async def import_step(self, project_id, expected_version, original_name, chunks, assumed_unit="MM", actor_user_id=None):
        if actor_user_id and not self.store.can_write_project(project_id, actor_user_id):
            raise DesignError("permission_revoked", "项目写入权限已撤销", 403)
        project = self.store.assert_version(project_id, expected_version)
        if len(project.step_imports) >= 8:
            raise DesignError("step_import_limit", "单个项目最多保留 8 个 STEP 源文件", 422)
        with tempfile.TemporaryDirectory(prefix="step-upload-", dir=self.store.artifacts) as staging:
            source, size, digest = await _write_step_upload(original_name, chunks, Path(staging))
            if sum(item.size for item in project.step_imports) + size > 100 * 1024 * 1024:
                raise DesignError("step_storage_limit", "单个项目的 STEP 源文件总计不能超过 100 MB", 413)
            import_id = uuid4().hex
            file_name = f"step-{import_id}.step"
            project.step_imports.append(StepImport(
                import_id=import_id, original_name=original_name, file_name=file_name,
                source_version=expected_version + 1, size=size, sha256=digest,
                assumed_unit=assumed_unit,
            ))
            project.ai_paused = True
            project = await self.commit(
                project, expected_version, set(), "import_step", "user",
                f"导入 STEP：{original_name}", actor_user_id=actor_user_id,
                input_files={file_name: source},
            )
            return project, {"import_id": import_id, "version": project.current_version}

    async def create_from_step(self, name, original_name, chunks, assumed_unit="MM", owner_id=None):
        with tempfile.TemporaryDirectory(prefix="step-upload-", dir=self.store.artifacts) as staging:
            source, size, digest = await _write_step_upload(original_name, chunks, Path(staging))
            import_id = uuid4().hex
            file_name = f"step-{import_id}.step"
            project = Project(
                name=name or Path(original_name).stem[:100] or "STEP 导入项目", template_id="step_import",
                design_brief=analyze_design_brief(f"从 STEP 文件 {original_name} 导入装配。", "step_import"), features=[],
                spec=Specification(product_category="mechanical_assembly", process="unspecified",
                                   unknowns=["导入 STEP 的材料、制造工艺和参数化历史未验证"]),
                rule_set=ManufacturingRuleSet(process="unspecified", material="未指定",
                                              source="导入的 STEP 装配；制造工艺和材料属性未知"),
                step_imports=[StepImport(
                    import_id=import_id, original_name=original_name, file_name=file_name,
                    source_version=1, size=size, sha256=digest, assumed_unit=assumed_unit,
                )],
                history=[{"version": 1, "at": now(), "actor": "user", "tool": "import_step",
                          "message": f"从 STEP 创建项目：{original_name}"}],
            )
            project.spec.unknowns = list(dict.fromkeys(project.spec.unknowns + project.design_brief.clarification_questions))
            project, directory = await self.compute(project, [], input_files={file_name: source})
            try:
                message = f"从 STEP 创建项目：{original_name}"
                self.store.save(project, 0, directory, message, owner_id=owner_id,
                                audit=("user", "import_step", "success", message))
            except Exception:
                shutil.rmtree(directory, ignore_errors=True)
                raise
            return project

    async def commit(self, project, expected_version, changed, tool, actor, message, history_extra=None,
                     recompute=True, actor_user_id=None, task_context=None, input_files=None):
        if actor_user_id and not self.store.can_write_project(project.id, actor_user_id):
            raise DesignError("permission_revoked", "项目写入权限已撤销", 403)
        project.current_version = expected_version + 1
        if tool != "solve_assembly_mates":
            project.mate_solution = None
        dirty = invalidated_features(project.features, set(changed))
        for f in project.features:
            if f.feature_id in dirty:
                f.status = "suppressed" if f.suppressed else "dirty"
        event = {"version": project.current_version, "at": now(), "actor": actor, "tool": tool, "message": message, "invalidated_feature_ids": dirty}
        if history_extra:
            event.update(history_extra)
        project.history.append(event)
        owns_directory = recompute or project.geometry is None
        if recompute:
            project, directory = await self.compute(project, dirty, input_files=input_files)
        else:
            if project.geometry is None and (project.active_features or project.step_imports):
                raise DesignError("geometry_missing", "当前项目没有可绑定到新版本的有效 CAD 几何", 409)
            if project.geometry is None:
                directory = self.store.artifacts / str(uuid4())
                directory.mkdir()
            else:
                project.geometry["design_version"] = project.current_version
                references = {}
                for part in project.geometry.get("parts", []):
                    for reference in part.get("topology_refs", []):
                        old_reference_id = reference["reference_id"]
                        reference["design_version"] = project.current_version
                        reference["reference_id"] = brep_reference_id(
                            project.current_version, part["part_id"], reference["kind"], reference["fingerprint"])
                        references[(part["part_id"], old_reference_id)] = reference["reference_id"]
                for annotation in project.drawing_annotations:
                    key = (annotation.brep_part_id, annotation.brep_reference_id)
                    if (annotation.topology_origin is None
                            and annotation.brep_design_version == expected_version and key in references):
                        annotation.brep_design_version = project.current_version
                        annotation.brep_reference_id = references[key]
                for definition in project.part_definitions:
                    for datum in definition.datums:
                        source = datum.topology_source
                        if source is None or datum.status != "valid":
                            continue
                        if (project.rollback_before_feature_id is not None
                                and (definition.definition_id, datum.datum_id) not in project.evaluation_datum_ids):
                            continue
                        rebound = references.get((source.part_id, source.reference_id))
                        if source.design_version == expected_version and rebound:
                            source.design_version = project.current_version
                            source.reference_id = rebound
                        else:
                            reason = "来源 B-rep 在新修订中无法唯一恢复，请重新选择基准来源"
                            datum.status, datum.invalid_reason = "invalid", reason
                            self._invalidate_datum_joints(project, definition.definition_id, datum.datum_id, reason)
                if isinstance(project.geometry.get("flat_pattern"), dict):
                    project.geometry["flat_pattern"]["design_version"] = project.current_version
                if isinstance(project.geometry.get("fdm_print"), dict):
                    project.geometry["fdm_print"]["design_version"] = project.current_version
                for exported in project.geometry.get("part_fdm_exports", []):
                    exported["design_version"] = project.current_version
                for exported in project.geometry.get("part_cnc_exports", []):
                    exported["design_version"] = project.current_version
                for exported in project.geometry.get("part_sheet_exports", []):
                    exported["design_version"] = project.current_version
                    exported["flat_pattern"]["design_version"] = project.current_version
                for check in project.checks:
                    check["design_version"] = project.current_version
                directory = self.store.artifact_dir(project.id, expected_version)
        if actor_user_id and not self.store.can_write_project(project.id, actor_user_id):
            if owns_directory:
                shutil.rmtree(directory, ignore_errors=True)
            raise DesignError("permission_revoked", "项目写入权限已撤销；本次结果未提交", 403)
        try:
            audit = (actor, tool, "success", message)
            store_task_context = None if task_context is None else (
                task_context["task_id"], task_context["worker_id"], task_context["step_key"], task_context["result"])
            self.store.save(project, expected_version, directory, message, audit=audit, task_context=store_task_context)
        except Exception:
            if owns_directory:
                shutil.rmtree(directory, ignore_errors=True)
            raise
        return project

    @staticmethod
    def _datum_affects_geometry(project, tool, args):
        if tool not in ("create_datum", "update_datum", "delete_datum"):
            return False
        datum_id = args.datum_id if tool == "delete_datum" else args.datum.datum_id
        definition = next((item for item in project.part_definitions if item.definition_id == args.definition_id), None)
        sketches = any(sketch.datum_definition_id == args.definition_id and sketch.datum_id == datum_id
                       for sketch in project.sketches)
        features = definition is not None and any(
            definition.source_part_id in feature.depends_on and (
                feature.type == "pattern" and feature.parameters.get("datum_id") == datum_id
                or feature.type == "draft" and datum_id in (
                    feature.parameters.get("axis_datum_id"), feature.parameters.get("neutral_plane_datum_id")))
            for feature in project.features)
        if not sketches and not features:
            return False
        if tool != "update_datum":
            return True
        existing = next((item for item in definition.datums if item.datum_id == datum_id), None) if definition else None
        return existing is None or existing.model_dump(exclude={"name"}) != args.datum.model_dump(exclude={"name"})

    def _apply_change(self, project, tool, args, actor, ai_authorized_component_deletions=None,
                      reference_instances=None):
        changed = set()
        if tool == "update_design_spec":
            project.spec = Specification.model_validate(merge_patch(project.spec.model_dump(), args.patch))
            project.rule_set.process = project.spec.process
        elif tool == "update_design_brief":
            current_brief = project.design_brief or analyze_design_brief("", "step_import" if project.step_imports else project.template_id)
            previous_questions = set(current_brief.clarification_questions)
            request_text = args.request_text if args.request_text is not None else current_brief.request_text
            template_id = "step_import" if project.step_imports else project.template_id
            brief = analyze_design_brief(request_text, template_id)
            if request_text == current_brief.request_text:
                answered = [item for item in current_brief.extracted_requirements
                            if item.category == "clarification" and " 答复：" in item.value]
                answered_questions = {item.value.split(" 答复：", 1)[0] for item in answered}
                brief.extracted_requirements.extend(answered)
                brief.clarification_questions = [question for question in brief.clarification_questions
                                                 if question not in answered_questions]
            if set(args.answers) - set(brief.clarification_questions):
                raise DesignError("unknown_clarification", "回答必须对应当前未解决的问题", 422)
            for question, answer in args.answers.items():
                if not answer.strip() or len(answer) > 1000:
                    raise DesignError("invalid_clarification", "澄清回答不能为空且最多 1000 字", 422)
                brief.extracted_requirements.append(ExtractedRequirement(
                    category="clarification", value=f"{question} 答复：{answer.strip()}"))
                brief.clarification_questions.remove(question)
            if actor != "user" and args.confirmed_assumptions:
                raise DesignError("confirmation_required", "模板假设只能由用户明确确认", 403)
            if args.confirmed_assumptions is not None and set(args.confirmed_assumptions) - set(brief.assumptions):
                raise DesignError("unknown_assumption", "只能确认当前需求记录中的模板假设", 422)
            project.design_brief = brief
            retained = [item for item in project.spec.unknowns if item not in previous_questions]
            project.spec.unknowns = retained + brief.clarification_questions
            if args.confirmed_assumptions is not None:
                managed_assumptions = set(brief.assumptions)
                unrelated = [item for item in project.spec.confirmed_assumptions if item not in managed_assumptions]
                project.spec.confirmed_assumptions = list(dict.fromkeys(unrelated + args.confirmed_assumptions))
        elif tool == "create_sketch":
            if any(sketch.sketch_id == args.sketch.sketch_id for sketch in project.sketches):
                raise DesignError("sketch_exists", "草图标识已存在", 409)
            self._validate_sketch_datum(project, args.sketch)
            self._validate_sketch_projections(project, args.sketch)
            project.sketches.append(args.sketch)
        elif tool == "update_sketch":
            index = next((i for i, sketch in enumerate(project.sketches)
                          if sketch.sketch_id == args.sketch.sketch_id), None)
            if index is None:
                raise DesignError("sketch_not_found", "指定草图不存在", 404)
            bound_ids = {item.field for item in project.parameter_bindings
                         if item.target == "sketch_constraint" and item.target_id == args.sketch.sketch_id}
            incoming = {item.constraint_id: item for item in args.sketch.constraints}
            if any(item.constraint_id in bound_ids and (item.constraint_id not in incoming
                   or item.model_dump() != incoming[item.constraint_id].model_dump())
                   for item in project.sketches[index].constraints):
                raise DesignError("parameter_bound", "该草图尺寸由表达式驱动，请先修改或移除命名参数绑定", 409)
            self._validate_sketch_datum(project, args.sketch)
            self._validate_sketch_projections(project, args.sketch, project.sketches[index])
            project.sketches[index] = args.sketch.model_copy(update={
                "created_at": project.sketches[index].created_at, "modified_at": now()})
        elif tool == "delete_sketch":
            if not any(sketch.sketch_id == args.sketch_id for sketch in project.sketches):
                raise DesignError("sketch_not_found", "指定草图不存在", 404)
            for feature in project.features:
                parameters = feature.parameters
                references = [parameters.get(name) for name in ("sketch_id", "profile_sketch_id", "path_sketch_id")]
                references.extend(parameters.get("section_sketch_ids", []))
                if args.sketch_id in references:
                    raise DesignError("sketch_in_use", "草图仍被特征引用，请先删除引用特征", 409)
            if any(item.sketch_id == args.sketch_id for item in project.drawing_annotations):
                raise DesignError("sketch_in_use", "草图仍被图纸标注引用，请先删除引用标注", 409)
            project.sketches = [sketch for sketch in project.sketches if sketch.sketch_id != args.sketch_id]
        elif tool == "set_named_parameters":
            project.named_parameters = [item.model_copy(deep=True) for item in args.parameters]
            project.parameter_bindings = [item.model_copy(deep=True) for item in args.bindings]
        elif tool == "set_feature_suppression":
            feature = next((item for item in project.features if item.feature_id == args.feature_id), None)
            if feature is None:
                raise DesignError("feature_not_found", "指定特征不存在", 404)
            if feature.suppressed != args.suppressed:
                affected = set(invalidated_features(project.features, {feature.feature_id})) | set(feature.depends_on)
                if actor == "ai" and any(path.split(".", 1)[0] in affected for path in project.locked_parameters):
                    raise DesignError("parameter_locked", "抑制状态影响已锁定特征", 409)
                feature.suppressed = args.suppressed
                feature.status = "suppressed" if args.suppressed else "dirty"
                feature.modified_at = now()
                changed.update(affected)
        elif tool == "set_parameter_locks":
            if actor != "user":
                raise DesignError("confirmation_required", "只有用户可以锁定或解锁参数", 403)
            feature = next((item for item in project.features if item.feature_id == args.feature_id), None)
            if feature is None:
                raise DesignError("feature_not_found", "指定特征不存在", 404)
            if len(set(args.parameters)) != len(args.parameters) or any(name not in feature.parameters for name in args.parameters):
                raise DesignError("invalid_parameter_path", "锁定项必须是该特征当前存在的参数", 422)
            paths = {f"{feature.feature_id}.{name}" for name in args.parameters}
            current = set(project.locked_parameters)
            project.locked_parameters = sorted(current | paths if args.locked else current - paths)
        elif tool == "update_part_manufacturing":
            if actor != "user":
                raise DesignError("confirmation_required", "零件工艺和材料由用户在目录中选择", 403)
            self._apply_part_manufacturing(project, args)
        elif tool == "add_drawing_annotation":
            if actor != "user":
                raise DesignError("confirmation_required", "图纸标注只能由用户明确提供", 403)
            if args.annotation.topology_origin is not None:
                raise DesignError("invalid_brep_reference", "新标注必须选择当前项目来源，不能声明外部项目上下文", 422)
            if (args.annotation.brep_reference_id is not None
                    and args.annotation.brep_design_version != project.current_version):
                raise DesignError("stale_brep_reference", "添加图纸定位标注必须使用当前设计修订中的 B-rep 引用", 409)
            if args.annotation.brep_reference_id is not None:
                part = next((item for item in (project.geometry or {}).get("parts", [])
                             if item.get("part_id") == args.annotation.brep_part_id), None)
                reference = next((item for item in part.get("topology_refs", [])
                                  if item.get("reference_id") == args.annotation.brep_reference_id), None) if part else None
                if (reference is None or reference.get("design_version") != project.current_version
                        or not reference.get("selectable")):
                    raise DesignError("invalid_brep_reference", "图纸位置标注必须引用唯一可选的当前 B-rep 面/边/顶点", 422)
                if reference.get("kind") == "vertex" and args.annotation.kind != "linear":
                    raise DesignError("invalid_brep_reference", "顶点仅支持线性位置公差标注", 422)
                if args.annotation.brep_point_role is not None and derived_edge_point(
                        reference, args.annotation.brep_point_role, args.annotation.brep_endpoint_source_key) is None:
                    raise DesignError("invalid_brep_reference", "派生点必须引用唯一父边及明确的端点或圆心身份", 422)
                if reference.get("source_status") == "ambiguous":
                    raise DesignError("ambiguous_brep_source", "该拓扑的生成来源已分裂或合并，不能建立新的关联标注", 422)
                key = self._proven_source_key(reference)
                if args.annotation.brep_source_key and args.annotation.brep_source_key != key:
                    raise DesignError("invalid_brep_reference", "图纸来源身份与选定拓扑不一致", 422)
                args.annotation.brep_source_key = key
            if args.annotation.datum_ids:
                definitions = {item.definition_id: item for item in project.part_definitions}
                if args.annotation.feature_id is not None:
                    target = next((item for item in project.features if item.feature_id == args.annotation.feature_id), None)
                    owners = [item for item in project.part_definitions
                              if target and target.feature_id in item.source_feature_ids]
                    definition = definitions.get(target.target_definition_id) if target and target.target_definition_id else (
                        owners[0] if len(owners) == 1 else None)
                else:
                    instance = next((item for item in project.instances if item.instance_id == args.annotation.brep_part_id), None)
                    definition = definitions.get(instance.definition_id) if instance else next(
                        (item for item in project.part_definitions if item.source_part_id == args.annotation.brep_part_id), None)
                datums = {item.datum_id: item for item in definition.datums} if definition else {}
                if definition is None:
                    raise DesignError("invalid_annotation_datum", "图纸基准必须属于目标零件", 422)
                if definition.definition_id in project.inactive_definition_ids:
                    raise DesignError("inactive_annotation_datum", "当前历史中未生成图纸基准所属零件", 409)
                for datum_id in args.annotation.datum_ids:
                    datum = datums.get(datum_id)
                    if datum is None or datum.status != "valid":
                        raise DesignError("invalid_annotation_datum", "图纸基准不存在或已失效", 422)
                    if datum.topology_source and (datum.topology_source.topology_origin is not None
                            or datum.topology_source.design_version != project.current_version):
                        raise DesignError("stale_annotation_datum", "图纸基准来源属于旧修订，请重新选择", 409)
            if any(item.annotation_id == args.annotation.annotation_id for item in project.drawing_annotations):
                raise DesignError("annotation_exists", "该图纸标注 ID 已存在", 409)
            project.drawing_annotations.append(args.annotation)
        elif tool == "delete_drawing_annotation":
            if actor != "user":
                raise DesignError("confirmation_required", "图纸标注只能由用户明确移除", 403)
            original = len(project.drawing_annotations)
            project.drawing_annotations = [item for item in project.drawing_annotations
                                           if item.annotation_id != args.annotation_id]
            if len(project.drawing_annotations) == original:
                raise DesignError("annotation_not_found", "图纸标注不存在", 404)
        elif tool == "create_feature":
            feature = Feature.model_validate(args.feature.model_dump(exclude_none=True))
            self._validate_feature_sketch_datums(project, feature)
            self._validate_feature_topology(project, feature)
            index = len(project.features)
            before_feature_id = args.before_feature_id or project.rollback_before_feature_id
            if before_feature_id is not None:
                index = next((i for i, item in enumerate(project.features)
                              if item.feature_id == before_feature_id), None)
                if index is None:
                    raise DesignError("feature_not_found", "插入位置的特征不存在", 404)
            if project.rollback_before_feature_id is not None and index > len(project.history_features):
                raise DesignError("invalid_rollback_position", "只能在当前有效历史或回滚位置之前插入特征", 422)
            project.features.insert(index, feature)
            if before_feature_id is not None:
                self._validate_feature_order(project)
                self._validate_history_locks(project, project.features[index:], actor)
            changed.update(item.feature_id for item in project.features[index:])
        elif tool == "set_rollback_position":
            if args.before_feature_id is not None and not any(
                    item.feature_id == args.before_feature_id for item in project.features):
                raise DesignError("feature_not_found", "回滚位置的特征不存在", 404)
            previous = {item.feature_id for item in project.history_features}
            project.rollback_before_feature_id = args.before_feature_id
            affected = previous.symmetric_difference(item.feature_id for item in project.history_features)
            affected.update(item for feature in project.features if feature.feature_id in affected
                            for item in feature.depends_on)
            self._validate_history_locks(project, [item for item in project.features if item.feature_id in affected], actor)
            changed.update(affected)
        elif tool == "set_feature_order":
            by_id = {item.feature_id: item for item in project.features}
            if len(args.feature_ids) != len(by_id) or set(args.feature_ids) != set(by_id):
                raise DesignError("invalid_feature_order", "特征顺序必须包含全部特征，且每个标识只出现一次", 422)
            previous = [item.feature_id for item in project.features]
            project.features = [by_id[feature_id] for feature_id in args.feature_ids]
            self._validate_feature_order(project)
            first = next((index for index, (before, after) in enumerate(zip(previous, args.feature_ids))
                          if before != after), len(previous))
            self._validate_history_locks(project, project.features[first:], actor)
            changed.update(item.feature_id for item in project.features[first:])
        elif tool in ("update_feature_parameters", "delete_feature"):
            feature = next((f for f in project.features if f.feature_id == args.feature_id), None)
            if not feature:
                raise DesignError("feature_not_found", "指定特征不存在", 404)
            if tool == "delete_feature":
                if actor != "user" and (actor != "ai" or feature.type != "component"
                                         or feature.feature_id not in (ai_authorized_component_deletions or set())):
                    raise DesignError("confirmation_required", "AI 不可自行确认删除，请由用户在编辑器中确认", 403)
                if any(feature.feature_id in f.depends_on for f in project.features):
                    raise DesignError("has_dependents", "该特征被其他特征依赖；不能删除")
                if project.rollback_before_feature_id == feature.feature_id:
                    index = project.features.index(feature)
                    project.rollback_before_feature_id = (project.features[index + 1].feature_id
                        if index + 1 < len(project.features) else None)
                project.features.remove(feature)
                project.locked_parameters = [path for path in project.locked_parameters if not path.startswith(f"{feature.feature_id}.")]
            else:
                bound = {item.field for item in project.parameter_bindings
                         if item.target == "feature" and item.target_id == feature.feature_id}
                if any(name in bound and feature.parameters.get(name) != value for name, value in args.parameters.items()):
                    raise DesignError("parameter_bound", "该特征尺寸由表达式驱动，请先修改或移除命名参数绑定", 409)
                locked = [name for name, value in args.parameters.items()
                          if name in feature.parameters and f"{feature.feature_id}.{name}" in project.locked_parameters
                          and feature.parameters[name] != value]
                if actor == "ai" and locked:
                    raise DesignError("parameter_locked", f"这些参数已由用户锁定：{', '.join(locked)}", 409)
                data = feature.model_dump()
                data.update(parameters=merge_patch(feature.parameters, args.parameters), modified_at=now())
                updated = Feature.model_validate(data)
                self._validate_feature_sketch_datums(project, updated)
                self._validate_feature_topology(project, updated, existing=feature)
                project.features[project.features.index(feature)] = updated
            changed.add(feature.feature_id)
        elif tool == "recompute_model":
            changed = {feature.feature_id for feature in project.features}
        elif tool in ("create_part_instance", "update_part_instance_pose", "delete_part_instance"):
            self._apply_part_instance_change(project, tool, args, actor)
        elif tool in MECHANISM_WRITES:
            self._apply_mechanism_change(project, tool, args, actor, reference_instances=reference_instances)
        return changed

    @staticmethod
    def _validate_history_locks(project, affected, actor):
        if actor == "ai":
            ids = {item.feature_id for item in affected} | {parent for item in affected for parent in item.depends_on}
            if any(path.split(".", 1)[0] in ids for path in project.locked_parameters):
                raise DesignError("parameter_locked", "历史顺序影响已锁定特征", 409)

    @staticmethod
    def _validate_feature_order(project):
        positions = {item.feature_id: index for index, item in enumerate(project.features)}
        sketches = {item.sketch_id: item for item in project.sketches}
        definitions = {item.definition_id: item for item in project.part_definitions}
        instances = {item.instance_id: item for item in project.instances}
        for feature in project.features:
            parameters = feature.parameters
            sources = set(feature.depends_on)
            sources.update(parameters.get(key) for key in ("target_feature_id", "tool_feature_id")
                           if parameters.get(key) in positions)
            sketch_ids = [parameters.get(key) for key in ("sketch_id", "profile_sketch_id", "path_sketch_id")]
            sketch_ids.extend(parameters.get("section_sketch_ids", []))
            datums = []
            for sketch_id in sketch_ids:
                sketch = sketches.get(sketch_id)
                if sketch is None:
                    continue
                sources.update((item.projection_source or item.section_source).source_feature_id
                               for item in sketch.constraints if item.projection_source or item.section_source)
                definition = definitions.get(sketch.datum_definition_id)
                if definition:
                    datums.extend(item for item in definition.datums if item.datum_id == sketch.datum_id)
            for definition in project.part_definitions:
                if definition.definition_id == feature.target_definition_id or definition.source_part_id in feature.depends_on:
                    datums.extend(item for item in definition.datums if item.datum_id in
                                  [parameters.get(key) for key in ("datum_id", "axis_datum_id", "neutral_plane_datum_id")])
            for datum in datums:
                instance = instances.get(datum.topology_source.part_id) if datum.topology_source else None
                definition = definitions.get(instance.definition_id) if instance else None
                if definition and definition.source_part_id in positions:
                    sources.add(definition.source_part_id)
            for source in sources:
                if source in positions and positions[source] >= positions[feature.feature_id]:
                    raise DesignError("invalid_feature_order", "几何来源必须位于消费特征之前", 422,
                                      diagnostics=[f"feature:{feature.feature_id} -> feature:{source}"])

    @staticmethod
    def _validate_suppression(project):
        try:
            project.validate_suppression()
        except ValueError as exc:
            raise DesignError("suppressed_dependency", "被抑制的来源仍被引用，请先处理依赖",
                              422, diagnostics=[str(exc)]) from None

    @staticmethod
    def _resolve_parameter_changes(project, source, actor):
        if source is None:
            return set()
        try:
            project.resolve_parameters(apply=True)
        except ValueError as exc:
            raise DesignError("invalid_named_parameters", str(exc), 422) from None
        previous_features = {item.feature_id: item for item in source.features}
        previous_sketches = {item.sketch_id: item for item in source.sketches}
        changed_sketches = {item.sketch_id for item in project.sketches
                            if item.sketch_id not in previous_sketches
                            or item.model_dump() != previous_sketches[item.sketch_id].model_dump()}
        changed = set()
        for feature in project.features:
            previous = previous_features.get(feature.feature_id)
            altered = [name for name, value in feature.parameters.items()
                       if previous is None or previous.parameters.get(name) != value]
            consumed = {feature.parameters.get(name) for name in ("sketch_id", "profile_sketch_id", "path_sketch_id")}
            consumed.update(feature.parameters.get("section_sketch_ids", []))
            sketch_changed = bool(consumed & changed_sketches)
            if actor == "ai" and any(f"{feature.feature_id}.{name}" in source.locked_parameters
                                     for name in (feature.parameters if sketch_changed else altered)):
                raise DesignError("parameter_locked", f"表达式修改影响已锁定特征：{feature.name}", 409)
            if altered or sketch_changed:
                feature.modified_at = now()
                changed.add(feature.feature_id)
        for sketch in project.sketches:
            if sketch.sketch_id in changed_sketches:
                sketch.modified_at = now()
        return changed

    @staticmethod
    def _validate_sketch_datum(project, sketch):
        if sketch.datum_id is None:
            return
        definition = next((item for item in project.part_definitions
                           if item.definition_id == sketch.datum_definition_id), None)
        datum = next((item for item in definition.datums if item.datum_id == sketch.datum_id), None) if definition else None
        if definition is None or definition.kind == "reference" or datum is None or datum.kind != "plane" or datum.status != "valid":
            raise DesignError("invalid_sketch_datum", "局部草图平面不存在或已失效，请重新选择基准面", 409)
        if definition.definition_id in project.inactive_definition_ids:
            raise DesignError("inactive_sketch_datum", "局部草图平面属于当前历史中未生成的零件", 409)
        if datum.topology_source is not None and (datum.topology_source.topology_origin is not None
                or datum.topology_source.design_version != project.current_version):
            raise DesignError("stale_sketch_datum", "局部草图平面的 B-rep 来源属于旧修订，请重新选择基准面", 409)

    @staticmethod
    def _validate_reference_dimensions(sketch, report, additional_constraints=0):
        expected = {item.constraint_id: item.kind for item in sketch.constraints if not item.driving}
        if expected and report["constraint_count"] != len(sketch.constraints) + additional_constraints:
            raise ValueError("Reference dimension report count must match the current sketch")
        if report["status"] in ("contradictory", "invalid_geometry"):
            expected = {}
        measured = report["reference_dimensions"]
        actual = {item["constraint_id"]: item["kind"] for item in measured}
        if len(actual) != len(measured) or actual != expected:
            raise ValueError("Reference dimension results must match the current source IDs and kinds")

    @staticmethod
    def _validate_projection_report(project, sketch, report):
        derived_ids = {entity_id for item in sketch.constraints if item.kind in ("model_projection", "model_section") for entity_id in item.entity_ids}
        if (any(type(report.get(key)) is not int for key in ("entity_count", "constraint_count", "degrees_of_freedom"))
                or any(report.get(key) != getattr(sketch, key) for key in
                ("sketch_id", "plane", "origin", "datum_definition_id", "datum_id"))
                or report["entity_count"] != len(sketch.entities)
                or report["constraint_count"] != len(sketch.constraints)
                or report["status"] in ("contradictory", "invalid_geometry")
                or (report["status"] == "fully_constrained" or derived_ids == {item.entity_id for item in sketch.entities})
                and report["degrees_of_freedom"] != 0):
            raise ValueError("Projection report does not match its resolved sketch")
        datum = next((datum for definition in project.part_definitions
                      if definition.definition_id == sketch.datum_definition_id
                      for datum in definition.datums if datum.datum_id == sketch.datum_id), None)
        frame = report.get("plane_frame")
        if datum is None or datum.kind != "plane" or datum.status != "valid" or frame is None:
            raise ValueError("Projection report requires its valid target plane frame")
        rotation = [value / math.hypot(*datum.pose.rotation_xyzw) for value in datum.pose.rotation_xyzw]
        x_dir, normal = {"XY": ([1, 0, 0], [0, 0, 1]), "XZ": ([1, 0, 0], [0, -1, 0]),
                         "YZ": ([0, 1, 0], [1, 0, 0])}[sketch.plane]
        offset = _rotate(rotation, sketch.origin)
        expected = {"origin_mm": [datum.pose.translation_mm[i] + offset[i] for i in range(3)],
                    "x_dir": _rotate(rotation, x_dir), "normal": _rotate(rotation, normal)}
        if any(not math.isfinite(error := math.dist(frame[key], expected[key])) or error > 1e-9 for key in expected):
            raise ValueError("Projection report frame differs from the current target datum")

    @classmethod
    def _validate_projection_reports(cls, project, reports):
        evaluation_ids = getattr(project, "evaluation_sketch_ids", None)
        if evaluation_ids is None:
            evaluation_ids = {item.sketch_id for item in project.sketches}
        for sketch in project.sketches:
            if sketch.sketch_id not in evaluation_ids:
                continue
            if not any(item.kind in ("model_projection", "model_section") for item in sketch.constraints):
                continue
            matching = [item for item in reports if item["sketch_id"] == sketch.sketch_id]
            if len(matching) != 1:
                raise ValueError("CAD must report exactly every linked sketch once")
            cls._validate_projection_report(project, sketch, matching[0])

    @classmethod
    def _validate_projection_selection(cls, project, selection):
        loop = isinstance(selection, (SketchSectionLoopRequest, SketchSectionLoopSource))
        section = loop or isinstance(selection, (SketchSectionRequest, SketchSectionSource))
        error = "invalid_section_source" if section else "invalid_projection_source"
        if selection.design_version != project.current_version:
            raise DesignError("stale_brep_reference", "投影来源属于旧修订，请重新选择", 409)
        part = next((item for item in (project.geometry or {}).get("parts", [])
                     if item.get("part_id") == selection.part_id), None)
        instance = next((item for item in project.instances if item.instance_id == selection.part_id), None)
        definition = next((item for item in project.part_definitions
                           if instance and item.definition_id == instance.definition_id), None)
        producer = next((item for item in project.features if item.feature_id == selection.source_feature_id), None)
        if (project.geometry is None or project.geometry.get("design_version") != project.current_version
                or definition is None or definition.import_id is not None
                or producer is None or producer.type != "extrude" or producer.depends_on
                or definition.source_part_id != producer.feature_id
                or section and (selection.definition_id != definition.definition_id or instance.parent_instance_id is not None)):
            raise DesignError(error, "交线须选择同版原生拉伸根体的唯一侧面" if section else
                              "投影须选择同版原生拉伸根体的唯一直线、圆或圆弧", 422)
        if isinstance(selection, (SketchProjectionSource, SketchSectionSource, SketchSectionLoopSource)) and (
                selection.definition_id != definition.definition_id
                or producer.created_at != selection.source_feature_created_at):
            raise DesignError(error, "来源身份与当前选择不一致", 422)
        members = (selection.components if isinstance(selection, SketchSectionLoopSource) else selection.face_references) if loop else [selection]
        references, endpoint_sets = [], []
        for member in members:
            reference = next((item for item in (part or {}).get("topology_refs", [])
                              if item.get("reference_id") == member.reference_id), None)
            endpoints = [item.get("endpoint_source_key") for item in (reference or {}).get("derived_points", [])
                         if item.get("point_role") == "endpoint" and item.get("source_status") == "unique"]
            if (reference is None or reference.get("kind") != ("face" if section else "edge")
                    or reference.get("geometry_type") not in (("PLANE",) if loop else ("CYLINDER",) if section else ("LINE", "CIRCLE"))
                    or reference.get("design_version") != project.current_version or not reference.get("selectable")
                    or reference.get("fingerprint") != member.fingerprint or cls._proven_source_key(reference) is None
                    or member.reference_id != brep_reference_id(selection.design_version, selection.part_id, "face" if section else "edge", member.fingerprint)
                    or len(endpoints) not in ((0,) if section else (2,) if reference.get("geometry_type") == "LINE" else (0, 2))
                    or None in endpoints or len(set(endpoints)) != len(endpoints)):
                raise DesignError(error, "交线须选择同版原生拉伸根体的唯一侧面" if section else
                                  "投影须选择同版原生拉伸根体的唯一直线、圆或圆弧", 422)
            if isinstance(selection, SketchSectionLoopSource):
                if member.source_face_key != cls._proven_source_key(reference):
                    raise DesignError(error, "来源身份与当前选择不一致", 422)
            elif isinstance(selection, (SketchProjectionSource, SketchSectionSource)) and (
                    (selection.source_face_key if section else selection.source_key) != cls._proven_source_key(reference)
                    or set(selection.endpoint_source_keys) != set(endpoints)):
                raise DesignError(error, "来源身份与当前选择不一致", 422)
            references.append(reference)
            endpoint_sets.append(endpoints)
        if loop and len({cls._proven_source_key(item) for item in references}) != 4:
            raise DesignError(error, "交线须选择四个不同的原生侧面", 422)
        return definition, producer, references if loop else references[0], [] if loop else endpoint_sets[0]

    @classmethod
    def _validate_sketch_projections(cls, project, sketch, existing=None):
        previous = {entity_id: item for item in (existing.constraints if existing else [])
                    if item.kind in ("model_projection", "model_section") for entity_id in item.entity_ids}
        incoming = {entity_id: item for item in sketch.constraints if item.kind in ("model_projection", "model_section") for entity_id in item.entity_ids}
        prior_relations = {item.constraint_id: item for item in previous.values()}
        for constraint in sketch.constraints:
            if constraint.constraint_id in prior_relations and constraint != prior_relations[constraint.constraint_id]:
                raise DesignError("projection_locked", "模型关联不能单独解除或换源，请删除完整实体后重新创建", 422)
        entities = {item.entity_id: item for item in sketch.entities}
        frame_changed = existing is not None and any(getattr(existing, key) != getattr(sketch, key)
            for key in ("plane", "origin", "datum_definition_id", "datum_id"))
        for entity_id, original in previous.items():
            if entity_id not in entities:
                continue
            if entity_id not in incoming or incoming[entity_id] != original:
                raise DesignError("projection_locked", "模型关联不能单独解除或换源，请删除完整实体后重新创建", 422)
            old = next(item for item in existing.entities if item.entity_id == entity_id)
            current = entities[entity_id]
            if not frame_changed and old.model_dump(exclude={"construction"}) != current.model_dump(exclude={"construction"}):
                raise DesignError("projection_locked", "关联坐标由模型驱动，不能直接编辑", 422)
        for constraint in sketch.constraints:
            if constraint.kind not in ("model_projection", "model_section") or set(constraint.entity_ids) <= previous.keys():
                continue
            source = constraint.projection_source or constraint.section_source
            if source.topology_origin is not None:
                raise DesignError("invalid_section_source" if constraint.kind == "model_section" else "invalid_projection_source",
                                  "新增关联必须选择当前项目来源", 422)
            definition, _, _, _ = cls._validate_projection_selection(project, source)
            if definition.definition_id != sketch.datum_definition_id:
                raise DesignError("invalid_section_source" if constraint.kind == "model_section" else "invalid_projection_source",
                                  "来源身份或目标基准与当前选择不一致", 422)

    async def _validate_new_projection_bindings(self, project, sketch):
        from .sketch_projection import _projection_geometry_matches

        existing = next((item for item in project.sketches if item.sketch_id == sketch.sketch_id), None)
        self._validate_sketch_projections(project, sketch, existing)
        previous = {entity_id for item in (existing.constraints if existing else []) if item.kind in ("model_projection", "model_section") for entity_id in item.entity_ids}
        added = {entity_id for item in sketch.constraints if item.kind in ("model_projection", "model_section") for entity_id in item.entity_ids} - previous
        if not added:
            return
        resolved = await self._solve_sketch_preview(project, sketch)
        if resolved["report"]["status"] in ("contradictory", "invalid_geometry"):
            raise DesignError("geometry_failure", "投影草图求解失败；项目未修改", diagnostics=resolved["report"]["diagnostics"])
        actual = {item["entity_id"]: item for item in resolved["entities"]}
        for entity in sketch.entities:
            if entity.entity_id in added and (entity.entity_id not in actual or not
                    _projection_geometry_matches(entity.model_dump(), actual[entity.entity_id])):
                raise DesignError("projection_locked", "关联坐标必须来自真实上游模型，请重新预览", 422)

    @classmethod
    def _validate_projection_preview(cls, project, requested, resolved, entities, projection, section=None):
        proposal = section or projection
        loop = isinstance(section, SketchSectionLoopRequest)
        added_ids, added_type = [], None
        excluded = {"entities", "constraints"}
        if (section and not any(item.sketch_id == requested.sketch_id for item in project.sketches)
                and not any(item.kind == "model_section" for item in requested.constraints)):
            excluded.update(("created_at", "modified_at"))
        if requested.model_dump(exclude=excluded) != resolved.model_dump(exclude=excluded):
            raise ValueError("Projection preview changed its target sketch metadata")
        expected = requested.constraints
        if proposal:
            if len(resolved.constraints) != len(expected) + 1 or resolved.constraints[:-1] != expected:
                raise ValueError("Projection proposal changed existing constraints")
            added = resolved.constraints[-1]
            if (added.kind != ("model_section" if section else "model_projection") or added.constraint_id != proposal.constraint_id
                    or set(added.entity_ids) != ({item.entity_id for item in section.face_references} if loop else {proposal.entity_id})):
                raise ValueError("Projection proposal changed the requested IDs")
            source = added.projection_source or added.section_source
            if loop:
                if not isinstance(source, SketchSectionLoopSource) or {
                        (item.entity_id, item.reference_id, item.fingerprint) for item in source.components} != {
                        (item.entity_id, item.reference_id, item.fingerprint) for item in section.face_references}:
                    raise ValueError("Section proposal changed its entity/Face selection pairs")
            elif isinstance(source, SketchSectionLoopSource):
                raise ValueError("Section proposal changed its source type")
            elif isinstance(source, SketchEllipseSectionSource) != isinstance(proposal, SketchEllipseSectionRequest):
                raise ValueError("Section proposal changed its curve type")
            keys = ("source_feature_id", "part_id", "design_version") + (() if loop else ("reference_id", "fingerprint")) + (("definition_id",) if section else ())
            if any(getattr(source, key) != getattr(proposal, key) for key in keys):
                raise ValueError("Projection proposal changed the selected source")
            definition, _, reference, endpoints = cls._validate_projection_selection(project, source)
            if source.topology_origin is not None or definition.definition_id != resolved.datum_definition_id:
                raise ValueError("Projection proposal changed its source context or target definition")
            added_ids = added.entity_ids
            added_type = ("line" if loop else "ellipse" if isinstance(source, SketchEllipseSectionSource) else "circle"
                          if section else "line" if reference["geometry_type"] == "LINE" else "arc" if endpoints else "circle")
        elif resolved.constraints != expected:
            raise ValueError("Projection preview changed its immutable source relationships")
        for constraint in resolved.constraints:
            if constraint.kind == "model_section":
                from .sketch_section import _line_loop_key, section_component_key
                source = constraint.section_source
                sketch_value, source_value = resolved.model_dump(), source.model_dump()
                if isinstance(source, SketchSectionLoopSource):
                    if (any(item.component_source_key != _line_loop_key(sketch_value, source_value, constraint.constraint_id, "edge", item.source_face_key)
                            for item in source.components)
                            or any(item.endpoint_source_key != _line_loop_key(sketch_value, source_value, constraint.constraint_id, "vertex", item.source_axial_edge_key)
                                   for item in source.endpoints)):
                        raise ValueError("Section preview changed its shared operation or parent/target creation identities")
                elif source.component_source_key != section_component_key(sketch_value, source_value, constraint.constraint_id,
                                                                        curve_type="ellipse" if isinstance(source, SketchEllipseSectionSource) else "circle"):
                    raise ValueError("Section preview changed its operation or target creation identity")
        if entities != [item.model_dump() for item in resolved.entities]:
            raise ValueError("Projection preview entities differ from its resolved sketch")
        previous = {item.entity_id: item for item in requested.entities}
        expected_ids = list(previous) + added_ids
        if [item.entity_id for item in resolved.entities] != expected_ids:
            raise ValueError("Projection preview changed its entity identities")
        for entity in resolved.entities:
            old = previous.get(entity.entity_id)
            if old is not None and (entity.type != old.type or entity.construction != old.construction):
                raise ValueError("Projection preview changed entity type or construction")
            if old is None:
                if entity.type != added_type or not entity.construction:
                    raise ValueError("A projection proposal must add construction entities matching its source curves")

    @staticmethod
    def _refresh_projection_sketches(project, recoveries):
        evaluation_ids = getattr(project, "evaluation_sketch_ids", None)
        if evaluation_ids is None:
            evaluation_ids = {item.sketch_id for item in project.sketches}
        expected = {item.sketch_id: item for item in project.sketches
                    if item.sketch_id in evaluation_ids
                    and any(constraint.kind in ("model_projection", "model_section") for constraint in item.constraints)}
        resolved = {item["sketch_id"]: Sketch.model_validate(item) for item in recoveries}
        if len(resolved) != len(recoveries) or set(resolved) != set(expected):
            raise ValueError("CAD must resolve exactly every linked sketch once")
        for sketch_id, original in expected.items():
            updated = resolved[sketch_id]
            if original.model_dump(exclude={"entities"}) != updated.model_dump(exclude={"entities"}):
                raise ValueError("CAD changed projection identity or authored sketch metadata")
            projected = {entity_id for item in original.constraints if item.kind in ("model_projection", "model_section") for entity_id in item.entity_ids}
            if len(original.entities) != len(updated.entities):
                raise ValueError("CAD changed projection sketch entities")
            for old, current in zip(original.entities, updated.entities):
                excluded = {"line": {"start", "end"}, "circle": {"center", "radius"},
                            "ellipse": {"center", "major_radius", "minor_radius", "rotation_degrees"},
                            "arc": {"start", "through", "end", "support_circle"}}.get(old.type, set()) if old.entity_id in projected else set()
                if old.model_dump(exclude=excluded) != current.model_dump(exclude=excluded):
                    raise ValueError("CAD changed ordinary authored geometry or projected entity identity")
            project.sketches[project.sketches.index(original)] = updated

    async def _solve_sketch_preview(self, project, sketch, projection=None, section=None):
        if self.sketch_preview_slot.locked():
            raise DesignError("sketch_preview_busy", "草图求解正在运行，请稍后重试", 429)
        datum = next((datum for definition in project.part_definitions
                      if definition.definition_id == sketch.datum_definition_id
                      for datum in definition.datums if datum.datum_id == sketch.datum_id), None)
        payload = {"sketch": sketch.model_dump(), "source_version": project.current_version,
                   "datum": datum.model_dump() if datum else None}
        proposal = section or projection
        added_entity_count = len(section.face_references) if isinstance(section, SketchSectionLoopRequest) else int(proposal is not None)
        linked = proposal is not None or any(item.kind in ("model_projection", "model_section") for item in sketch.constraints)
        if linked:
            payload.update(project=project.model_dump(), projection_request=projection.model_dump() if projection else None)
            if section:
                payload["section_request"] = section.model_dump()
            response_key = os.urandom(32)
            payload["_response_key"] = response_key.hex()
        async with self.sketch_preview_slot:
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "app.sketch_solver", cwd=Path(__file__).resolve().parents[1],
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                output, _ = await asyncio.wait_for(process.communicate(json.dumps(payload, allow_nan=False).encode()),
                                                    timeout=SKETCH_PREVIEW_TIMEOUT_SECONDS)
                if process.returncode:
                    raise DesignError("sketch_preview_failed", "草图预览进程失败；项目未修改", 422)
                result = json.loads(output)
                if not isinstance(result, dict):
                    raise ValueError("Sketch preview response must be an object")
                if linked:
                    signature = result.pop("_response_mac", None)
                    signed = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
                    if not isinstance(signature, str) or not hmac.compare_digest(signature, hmac.digest(response_key, signed, "sha256").hex()):
                        raise ValueError("Native sketch preview response integrity check failed")
                if result.get("error"):
                    raise DesignError("invalid_section_source" if section or any(item.kind == "model_section" for item in sketch.constraints)
                                      else "invalid_projection_source", str(result["error"]), 422)
                if any(type(result["report"].get(key)) is not int for key in
                       ("entity_count", "constraint_count", "degrees_of_freedom", "wire_count", "closed_wire_count")):
                    raise ValueError("Sketch preview report counts must be integers")
                report = SketchSolveReport.model_validate(result["report"]).model_dump()
                if (type(result.get("source_version")) is not int or result["source_version"] != project.current_version
                        or report["sketch_id"] != sketch.sketch_id or report["entity_count"] != len(sketch.entities) + added_entity_count
                        or report["constraint_count"] != len(sketch.constraints) + (proposal is not None)):
                    raise ValueError("Sketch preview does not match its current source")
                successful = report["status"] not in ("contradictory", "invalid_geometry")
                if linked and successful:
                    resolved = Sketch.model_validate(result["sketch"])
                    self._validate_projection_preview(project, sketch, resolved, result["entities"], projection, section)
                    self._validate_projection_report(project, resolved, report)
                elif linked and (result.get("sketch") is not None or result["entities"]):
                    raise ValueError("A failed projection preview cannot expose adoptable geometry")
                self._validate_reference_dimensions(sketch, report, additional_constraints=proposal is not None)
                result["report"] = report
                return result
            except asyncio.TimeoutError:
                raise DesignError("sketch_preview_timeout", "草图预览超时；项目未修改", 422) from None
            except (ValueError, TypeError, KeyError, UnicodeDecodeError):
                raise DesignError("sketch_preview_failed", "草图预览进程输出无效；项目未修改", 422) from None
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()

    @classmethod
    def _validate_feature_sketch_datums(cls, project, feature):
        parameters = feature.parameters
        sketch_ids = [parameters[name] for name in ("sketch_id", "profile_sketch_id", "path_sketch_id")
                      if isinstance(parameters.get(name), str)]
        sketch_ids.extend(value for value in parameters.get("section_sketch_ids", []) if isinstance(value, str))
        for sketch_id in sketch_ids:
            sketch = next((item for item in project.sketches if item.sketch_id == sketch_id), None)
            if sketch is None or sketch.datum_id is None:
                continue
            cls._validate_sketch_datum(project, sketch)
            owner_definition_id = feature.target_definition_id
            if owner_definition_id is None:
                owners = [part.definition_id for part in project.part_definitions
                          if part.source_part_id in feature.depends_on]
                owner_definition_id = owners[0] if len(owners) == 1 else None
            if owner_definition_id != sketch.datum_definition_id:
                raise DesignError("sketch_datum_target_mismatch", "使用局部基准面的特征必须归属同一零件定义", 422)

    @staticmethod
    def _proven_source_key(reference):
        keys = reference.get("source_keys", [])
        return keys[0] if reference.get("source_status") == "unique" and len(keys) == 1 else None

    @staticmethod
    def _datum_source_frame(project, definition, part, reference, reference_instances=None):
        instances = {item.instance_id: item for item in (
            project.instances if reference_instances is None else reference_instances)}
        instance = instances.get(part["part_id"])
        normal = reference.get("normal")
        if (instance is None or instance.definition_id != definition.definition_id
                or reference.get("kind") not in ("vertex", "edge") and not normal):
            raise DesignError("invalid_datum_reference", "基准来源的零件局部坐标无法确定", 422)
        chain, seen = [], set()
        current = instance
        while current is not None:
            if current.instance_id in seen:
                raise DesignError("invalid_datum_reference", "基准来源实例层级存在循环", 422)
            seen.add(current.instance_id)
            chain.append(current)
            if definition.source_part_id is not None or current.parent_instance_id is None:
                break
            current = instances.get(current.parent_instance_id)
            if current is None:
                raise DesignError("invalid_datum_reference", "基准来源实例缺少父级", 422)
        point, normal = list(reference["point_mm"]), list(normal) if normal else None
        pivot = [0, 0, 0]
        if definition.source_part_id is not None:
            if part.get("local_bbox") is None:
                raise DesignError("invalid_datum_reference", "基准来源零件缺少局部包围盒", 422)
            pivot = part["local_bbox"]["min"]
            point = [value - pivot[axis] for axis, value in enumerate(point)]
        for item in reversed(chain):
            x, y, z, w = item.pose.rotation_xyzw
            inverse = [-x, -y, -z, w]
            point = _rotate(inverse, [value - item.pose.translation_mm[axis] for axis, value in enumerate(point)])
            if normal is not None:
                normal = _rotate(inverse, normal)
        point = [value + pivot[axis] for axis, value in enumerate(point)]
        return point, normal

    @classmethod
    def _datum_source_plane(cls, project, definition, part, reference, reference_instances=None):
        point, normal = cls._datum_source_frame(project, definition, part, reference, reference_instances)
        length = math.hypot(*normal)
        if length <= 1e-12:
            raise DesignError("invalid_datum_reference", "基准来源平面法向无效", 422)
        normal = [value / length for value in normal]
        return DatumSourcePlane(normal=normal, offset_mm=sum(a * b for a, b in zip(normal, point)))

    @staticmethod
    def _validate_feature_topology(project, feature, existing=None):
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
            feature.topology_origin = None
            return
        kind, reference_id, fingerprint, part_id, version = binding
        fields = ("edge_reference_id", "edge_fingerprint", "edge_part_id", "topology_design_version") if kind == "edge" else (
            "face_reference_id", "face_fingerprint", "face_part_id", "face_topology_design_version")
        fields += (f"{kind}_source_key",)
        if (existing is not None and existing.type == feature.type and all(
                existing.parameters.get(key) == parameters.get(key) for key in fields)):
            return
        geometry = project.geometry or {}
        stale_code, invalid_code = f"stale_{kind}_reference", f"invalid_{kind}_reference"
        if geometry.get("design_version") != project.current_version or version != project.current_version:
            raise DesignError(stale_code, f"选定{kind}属于旧修订，请在当前版本重新选择", 409)
        part = next((item for item in geometry.get("parts", []) if item.get("part_id") == part_id), None)
        reference = next((item for item in (part or {}).get("topology_refs", [])
                          if item.get("reference_id") == reference_id), None)
        instance = next((item for item in project.instances if item.instance_id == part_id), None)
        definition = next((item for item in project.part_definitions
                           if instance and item.definition_id == instance.definition_id), None)
        if (reference is None or reference.get("kind") != kind or not reference.get("selectable")
                or reference.get("fingerprint") != fingerprint
                or reference.get("design_version") != project.current_version
                or definition is None or definition.source_part_id != parameters["target_feature_id"]
                or parameters["target_feature_id"] not in feature.depends_on):
            raise DesignError(invalid_code, f"选定{kind}必须是目标零件当前版本中唯一可选的 B-rep 拓扑", 422)
        if reference.get("source_status") == "ambiguous":
            raise DesignError("ambiguous_brep_source", "该面/边的生成来源已分裂或合并，不能建立新的关联特征", 422)
        key = DesignService._proven_source_key(reference) or ""
        if parameters.get(f"{kind}_source_key") and parameters[f"{kind}_source_key"] != key:
            raise DesignError(invalid_code, "来源身份与选定拓扑不一致", 422)
        parameters[f"{kind}_source_key"] = key
        feature.topology_origin = None

    @staticmethod
    def _invalidate_datum_joints(project, definition_id, datum_id, reason):
        instances = {item.instance_id: item for item in project.instances}
        for joint in project.joints:
            if joint.status != "valid":
                continue
            parent = instances.get(joint.parent_instance_id)
            child = instances.get(joint.child_instance_id)
            if ((parent and parent.definition_id == definition_id and joint.parent_datum_id == datum_id)
                    or (child and child.definition_id == definition_id and joint.child_datum_id == datum_id)):
                joint.status, joint.invalid_reason = "invalid", reason
        for mate in project.mates:
            if mate.status != "valid":
                continue
            parent, child = instances.get(mate.parent_instance_id), instances.get(mate.child_instance_id)
            if ((parent and parent.definition_id == definition_id and mate.parent_datum_id == datum_id)
                    or (child and child.definition_id == definition_id and mate.child_datum_id == datum_id)):
                mate.status, mate.invalid_reason = "invalid", reason

    @classmethod
    def _rebind_topology_datums(cls, project, recoveries):
        parts = {item.get("part_id"): item for item in (project.geometry or {}).get("parts", [])}
        instances = {item.instance_id: item for item in project.instances}
        recovered = {(item["definition_id"], item["datum_id"]): item for item in recoveries}
        if len(recovered) != len(recoveries):
            raise DesignError("invalid_geometry_protocol", "CAD 返回了重复的基准恢复结果", 500)
        for definition in project.part_definitions:
            for datum in definition.datums:
                source = datum.topology_source
                if source is None or datum.status != "valid":
                    continue
                if (project.rollback_before_feature_id is not None
                        and (definition.definition_id, datum.datum_id) not in project.evaluation_datum_ids):
                    continue
                part = parts.get(source.part_id)
                instance = instances.get(source.part_id)
                references = [item for item in (part or {}).get("topology_refs", []) if item.get("kind") == source.kind]
                recovery = recovered.get((definition.definition_id, datum.datum_id))
                recovery_reason = ""
                if source.source_key:
                    matches = [item for item in references if source.source_key in item.get("source_keys", [])]
                    status = "missing" if not matches else "ambiguous"
                    valid = (len(matches) == 1 and cls._proven_source_key(matches[0]) == source.source_key
                             and recovery is not None and recovery.get("source_key") == source.source_key
                             and recovery.get("status") == "unique" and recovery.get("pose") is not None
                             and recovery.get("source_plane" if source.kind == "face" else "source_point_mm") is not None)
                    if matches and not recovery:
                        status = "untracked"
                    elif (len(matches) == 1 and cls._proven_source_key(matches[0]) == source.source_key
                          and recovery is not None and recovery.get("source_key") == source.source_key
                          and recovery.get("status") in ("missing", "ambiguous")):
                        status = recovery["status"]
                        if recovery.get("reason"):
                            recovery_reason = f"（{recovery['reason']}）"
                elif source.kind == "face":
                    matches = [item for item in references if item.get("fingerprint") == source.fingerprint]
                    status = "missing" if not matches else "ambiguous"
                    valid = len(matches) == 1
                else:
                    matches, status, valid = [], "untracked", False
                edge_point = (derived_edge_point(matches[0], source.point_role, source.endpoint_source_key)
                              if valid and source.kind == "edge" else None)
                valid = (valid and matches[0].get("selectable")
                         and (edge_point is not None if source.kind == "edge" else
                              matches[0].get("geometry_type") == ("PLANE" if source.kind == "face" else "VERTEX"))
                         and instance is not None and instance.definition_id == definition.definition_id
                         and project.geometry.get("design_version") == project.current_version)
                if not valid:
                    sketches = [item.sketch_id for item in project.sketches
                                if item.sketch_id in project.evaluation_sketch_ids
                                and item.datum_definition_id == definition.definition_id and item.datum_id == datum.datum_id]
                    features = [item.feature_id for item in project.active_features if any(
                        item.parameters.get(key) in sketches for key in ("sketch_id", "profile_sketch_id", "path_sketch_id"))
                        or any(key in sketches for key in item.parameters.get("section_sketch_ids", []))
                        or (definition.source_part_id in item.depends_on and any(
                            item.parameters.get(key) == datum.datum_id
                            for key in ("datum_id", "axis_datum_id", "neutral_plane_datum_id")))]
                    instance_ids = {item.instance_id for item in project.instances if item.definition_id == definition.definition_id}
                    affected = [f"sketch:{key}" for key in sketches] + [f"feature:{key}" for key in features]
                    for kind, items, id_field in (("joint", project.joints, "joint_id"), ("mate", project.mates, "mate_id")):
                        affected.extend(f"{kind}:{getattr(item, id_field)}" for item in items if
                            (item.parent_instance_id in instance_ids and item.parent_datum_id == datum.datum_id)
                            or (item.child_instance_id in instance_ids and item.child_datum_id == datum.datum_id))
                    label = "面" if source.kind == "face" else "顶点" if source.kind == "vertex" else "边派生点"
                    reason = f"datum:{datum.datum_id} {status}：来源{label}无法唯一恢复{recovery_reason}，请重新选择；影响：{', '.join(affected) or '无几何消费者'}"
                    # shortcut: untracked roots retain frozen-pose geometry with an invalid datum until provenance is available.
                    if features and source.source_key:
                        raise DesignError("geometry_failure", "基准来源失效，已保留上一有效版本", diagnostics=[reason])
                    datum.status, datum.invalid_reason = "invalid", reason[:1000]
                    cls._invalidate_datum_joints(project, definition.definition_id, datum.datum_id, datum.invalid_reason)
                    project.geometry["diagnostics"].append(reason)
                    for report in project.geometry.get("sketch_reports", []):
                        if report.get("sketch_id") in sketches:
                            report["diagnostics"].append(reason)
                    continue
                source.reference_id = matches[0]["reference_id"]
                source.fingerprint = matches[0]["fingerprint"]
                source.design_version = project.current_version
                source.topology_origin = None
                if source.source_key:
                    if source.kind == "face":
                        plane = DatumSourcePlane.model_validate(recovery["source_plane"])
                        actual = cls._datum_source_plane(project, definition, part, matches[0])
                        # Preview coordinates have six decimals; their plane error grows with distance from the origin.
                        extent = max(math.hypot(*corner) for corner in (part.get("local_bbox") or part["bbox"]).values())
                        tolerance = 1e-5 + 2e-6 * (math.hypot(*matches[0]["point_mm"]) + extent)
                        if (math.dist(plane.normal, actual.normal) > 2e-6
                                or abs(plane.offset_mm - actual.offset_mm) > tolerance):
                            raise DesignError("invalid_geometry_protocol", "CAD 基准恢复平面与最终来源面不一致", 500)
                        source.source_plane = plane
                    else:
                        point = DatumRecovery.model_validate(recovery).source_point_mm
                        point_reference = ({**matches[0], "point_mm": edge_point["point_mm"], "normal": None}
                                           if edge_point is not None else matches[0])
                        actual, _ = cls._datum_source_frame(project, definition, part, point_reference)
                        if math.dist(point, actual) > 1e-5:
                            raise DesignError("invalid_geometry_protocol", "CAD 基准恢复点与最终来源点不一致", 500)
                        source.source_point_mm = point
                    datum.pose = Pose.model_validate(recovery["pose"])
                    if recovery.get("reason"):
                        project.geometry["diagnostics"].append(f"datum:{datum.datum_id}：{recovery['reason']}")
                else:
                    if source.kind == "face":
                        source.source_plane = cls._datum_source_plane(project, definition, part, matches[0])
                    else:
                        source.source_point_mm = cls._datum_source_frame(project, definition, part, matches[0])[0]

    @classmethod
    def _rebind_topology_annotations(cls, project):
        parts = {item["part_id"]: item for item in project.geometry.get("parts", [])}
        for annotation in project.drawing_annotations:
            if not annotation.brep_source_key:
                continue
            matches = [item for item in parts.get(annotation.brep_part_id, {}).get("topology_refs", [])
                       if annotation.brep_source_key in item.get("source_keys", [])]
            point_valid = (annotation.brep_point_role is None or len(matches) == 1 and derived_edge_point(
                matches[0], annotation.brep_point_role, annotation.brep_endpoint_source_key) is not None)
            if (len(matches) == 1 and matches[0].get("selectable") and point_valid
                    and cls._proven_source_key(matches[0]) == annotation.brep_source_key):
                annotation.brep_reference_id = matches[0]["reference_id"]
                annotation.brep_design_version = project.current_version
                annotation.topology_origin = None
            else:
                status = "ambiguous" if matches else "missing"
                origin = annotation.topology_origin
                source = f"；来源项目 {origin.project_id} v{annotation.brep_design_version}" if origin else ""
                project.geometry["diagnostics"].append(
                    f"annotation:{annotation.annotation_id} {status}：图纸来源无法唯一恢复，保留旧修订索引，请重新选择{source}")

    @classmethod
    def _apply_mechanism_change(cls, project, tool, args, actor, reference_instances=None):
        if tool in ("create_datum", "update_datum", "delete_datum"):
            definition = next((item for item in project.part_definitions if item.definition_id == args.definition_id), None)
            if definition is None:
                raise DesignError("part_definition_not_found", "指定零件定义不存在", 404)
            if definition.kind == "reference":
                raise DesignError("part_geometry_missing", "基准只能属于有实体的零件", 409)
            if tool in ("create_datum", "update_datum") and definition.definition_id in project.inactive_definition_ids:
                raise DesignError("part_geometry_missing", "当前历史中未生成该零件，不能建立新基准", 409)
            datum_id = args.datum.datum_id if hasattr(args, "datum") else args.datum_id
            existing = next((item for item in definition.datums if item.datum_id == datum_id), None)
            if tool in ("create_datum", "update_datum") and args.datum.topology_source is not None:
                source = args.datum.topology_source
                if source.topology_origin is not None:
                    raise DesignError("invalid_datum_reference", "新基准必须选择当前项目来源，不能声明外部项目上下文", 422)
                part = next((item for item in (project.geometry or {}).get("parts", [])
                             if item.get("part_id") == source.part_id), None)
                reference = next((item for item in (part or {}).get("topology_refs", [])
                                  if item.get("reference_id") == source.reference_id), None)
                if (source.design_version != project.current_version or reference is None
                        or (project.geometry or {}).get("design_version") != project.current_version
                        or reference.get("design_version") != project.current_version
                        or reference.get("fingerprint") != source.fingerprint or not reference.get("selectable")
                        or reference.get("kind") != source.kind
                        or source.kind != "edge" and reference.get("geometry_type") != (
                            "PLANE" if source.kind == "face" else "VERTEX")):
                    raise DesignError("invalid_datum_reference", "基准必须引用当前版本唯一可选的对应平面或顶点", 422)
                if reference.get("source_status") == "ambiguous":
                    raise DesignError("ambiguous_brep_source", "选定拓扑已有分裂或合并的歧义来源，请重新选择", 422)
                key = cls._proven_source_key(reference)
                if source.kind in ("vertex", "edge") and key is None:
                    previous = existing.topology_source if existing is not None else None
                    same_binding = (source.kind == "vertex" and tool == "update_datum"
                                    and previous is not None and existing.status == "valid"
                                    and previous.kind == source.kind and previous.part_id == source.part_id
                                    and previous.reference_id == source.reference_id
                                    and previous.fingerprint == source.fingerprint
                                    and previous.design_version == source.design_version
                                    and previous.source_key == source.source_key)
                    if not same_binding:
                        raise DesignError("untracked_brep_source", "关联点基准必须引用有唯一来源身份的真实顶点", 422)
                if source.source_key and source.source_key != key:
                    raise DesignError("invalid_datum_reference", "基准来源身份与选定拓扑不一致", 422)
                if source.kind == "edge" and existing is not None and existing.status != "valid" and not source.source_key:
                    raise DesignError("invalid_datum_reference", "恢复失效派生点必须明确重选当前来源身份", 422)
                source.source_key = key
                if source.kind == "edge":
                    point = derived_edge_point(reference, source.point_role, source.endpoint_source_key)
                    if point is None:
                        raise DesignError("invalid_datum_reference", "派生点必须有唯一父边及明确的端点或圆心身份", 422)
                    reference = {**reference, "point_mm": point["point_mm"], "normal": None}
                if source.kind == "face":
                    source.source_plane = cls._datum_source_plane(
                        project, definition, part, reference, reference_instances=reference_instances)
                else:
                    source.source_point_mm = cls._datum_source_frame(
                        project, definition, part, reference, reference_instances=reference_instances)[0]
            if tool == "create_datum":
                if args.datum.status != "valid":
                    raise DesignError("invalid_datum", "新建基准必须有效", 422)
                if existing is not None:
                    raise DesignError("datum_exists", "基准标识已存在", 409)
                definition.datums.append(args.datum)
            elif existing is None:
                raise DesignError("datum_not_found", "指定零件基准不存在", 404)
            elif tool == "update_datum":
                if args.datum.status != "valid":
                    raise DesignError("invalid_datum", "用户编辑不能手动伪造失效基准", 422)
                if args.datum.kind != existing.kind:
                    cls._invalidate_datum_joints(project, definition.definition_id, datum_id,
                                                 "基准类型已改变，请为关节重新指定基准")
                definition.datums[definition.datums.index(existing)] = args.datum
            else:
                if actor != "user":
                    raise DesignError("confirmation_required", "AI 不可自行确认删除基准", 403)
                cls._invalidate_datum_joints(project, definition.definition_id, datum_id,
                                             "关节所引用的基准已删除，请重新指定")
                definition.datums.remove(existing)
            project.mate_solution = None
            return

        if tool in ("create_joint", "update_joint"):
            joint = args.joint
            if joint.status != "valid":
                raise DesignError("invalid_joint", "用户创建或编辑的关节必须有效", 422)
            cls._validate_mechanism_sources(project, joint)
            existing = next((item for item in project.joints if item.joint_id == joint.joint_id), None)
            if tool == "create_joint":
                if existing is not None:
                    raise DesignError("joint_exists", "关节标识已存在", 409)
                project.joints.append(joint)
            elif existing is None:
                raise DesignError("joint_not_found", "指定关节不存在", 404)
            else:
                project.joints[project.joints.index(existing)] = joint
            return

        if tool in ("create_mate", "update_mate"):
            mate = args.mate
            if mate.status != "valid":
                raise DesignError("invalid_mate", "用户创建或编辑的配合必须有效", 422)
            cls._validate_mechanism_sources(project, mate)
            existing = next((item for item in project.mates if item.mate_id == mate.mate_id), None)
            if tool == "create_mate":
                if existing is not None:
                    raise DesignError("mate_exists", "配合标识已存在", 409)
                project.mates.append(mate)
            elif existing is None:
                raise DesignError("mate_not_found", "指定配合不存在", 404)
            else:
                project.mates[project.mates.index(existing)] = mate
            project.mate_solution = None
            return

        if actor != "user":
            raise DesignError("confirmation_required", "AI 不可自行确认删除关节", 403)
        if tool == "delete_mate":
            existing = next((item for item in project.mates if item.mate_id == args.mate_id), None)
            if existing is None:
                raise DesignError("mate_not_found", "指定配合不存在", 404)
            project.mates.remove(existing)
            project.mate_solution = None
            return
        existing = next((item for item in project.joints if item.joint_id == args.joint_id), None)
        if existing is None:
            raise DesignError("joint_not_found", "指定关节不存在", 404)
        project.joints.remove(existing)

    @staticmethod
    def _validate_mechanism_sources(project, item):
        instances = {instance.instance_id: instance for instance in project.instances}
        definitions = {definition.definition_id: definition for definition in project.part_definitions}
        for side in ("parent", "child"):
            instance = instances.get(getattr(item, f"{side}_instance_id"))
            definition = definitions.get(instance.definition_id) if instance else None
            if definition is not None and definition.definition_id in project.inactive_definition_ids:
                raise DesignError("inactive_mechanism_source", "配合或关节不能使用当前历史中未生成的零件", 409)
            datum = next((datum for datum in definition.datums
                          if datum.datum_id == getattr(item, f"{side}_datum_id")), None) if definition else None
            if datum and datum.topology_source and (datum.topology_source.topology_origin is not None
                    or datum.topology_source.design_version != project.current_version):
                raise DesignError("stale_mechanism_source", "配合或关节基准来源属于旧修订，请重新选择", 409)

    @staticmethod
    def _apply_part_instance_change(project, tool, args, actor):
        if tool == "create_part_instance":
            if len(project.instances) >= 128:
                raise DesignError("assembly_limit", "单个装配最多支持 128 个零件实例", 422)
            definition = next((item for item in project.part_definitions if item.definition_id == args.definition_id), None)
            if definition is None:
                raise DesignError("part_definition_not_found", "指定零件定义不存在", 404)
            if definition.source_part_id is None and not definition.source_has_geometry:
                raise DesignError("part_geometry_missing", "该零件定义没有可重建的 CAD 几何", 409)
            if any(item.instance_id == args.instance_id for item in project.instances):
                raise DesignError("part_instance_exists", "实例标识已存在", 409)
            source = next((item for item in project.instances if item.definition_id == definition.definition_id), None)
            parent_id = args.parent_instance_id if args.parent_instance_id is not None else (source.parent_instance_id if source and definition.import_id else None)
            if definition.import_id and parent_id is not None:
                parent = next((item for item in project.instances if item.instance_id == parent_id), None)
                parent_definition = next((item for item in project.part_definitions if parent and item.definition_id == parent.definition_id), None)
                if parent_definition is None or parent_definition.import_id != definition.import_id:
                    raise DesignError("invalid_instance_parent", "导入零件必须放在同一 STEP 文件的装配节点下", 422)
            if not definition.import_id and parent_id is not None:
                raise DesignError("invalid_instance_parent", "参数化项目零件不能嵌入 STEP 装配节点", 422)
            pose = args.pose or (source.pose.model_copy(deep=True) if source and definition.import_id else Pose())
            project.instances.append(PartInstance(instance_id=args.instance_id, definition_id=definition.definition_id,
                                                  name=args.name, pose=pose, parent_instance_id=parent_id))
            project.mate_solution = None
            return
        instance = next((item for item in project.instances if item.instance_id == args.instance_id), None)
        if instance is None:
            raise DesignError("part_instance_not_found", "指定零件实例不存在", 404)
        if tool == "update_part_instance_pose":
            instance.pose = args.pose
            project.mate_solution = None
            return
        if actor != "user":
            raise DesignError("confirmation_required", "AI 不可自行确认删除零件实例", 403)
        descendants = {instance.instance_id}
        while True:
            children = {item.instance_id for item in project.instances
                        if item.parent_instance_id in descendants and item.instance_id not in descendants}
            if not children:
                break
            descendants.update(children)
        definitions = {item.definition_id: item for item in project.part_definitions}
        if any(feature.target_definition_id in {project_instance.definition_id for project_instance in project.instances
                                                if project_instance.instance_id in descendants}
               for feature in project.features):
            raise DesignError("part_in_use", "该实例或其子件已有附加特征，不能删除", 409)
        definition = definitions[instance.definition_id]
        source = next((item for item in project.features if item.feature_id == definition.source_part_id), None)
        if source and source.type == "shell" and sum(item.definition_id == definition.definition_id for item in project.instances) == 1:
            raise DesignError("required_shell_instance", "不能删除项目唯一的壳体实例", 409)
        for joint in project.joints:
            if joint.status == "valid" and (joint.parent_instance_id in descendants or joint.child_instance_id in descendants):
                joint.status, joint.invalid_reason = "invalid", "关节连接的零件实例已删除，请重新指定连接对象"
        for mate in project.mates:
            if mate.status == "valid" and (mate.parent_instance_id in descendants or mate.child_instance_id in descendants):
                mate.status, mate.invalid_reason = "invalid", "配合连接的零件实例已删除，请重新指定连接对象"
        project.instances = [item for item in project.instances if item.instance_id not in descendants]
        project.mate_solution = None

    @staticmethod
    def _apply_part_manufacturing(project, args):
        definition = next((item for item in project.part_definitions if item.definition_id == args.definition_id), None)
        if definition is None:
            raise DesignError("part_definition_not_found", "指定零件定义不存在", 404)
        if definition.kind == "reference" or (definition.source_part_id is None and not definition.source_has_geometry):
            raise DesignError("part_geometry_missing", "制造工艺只能绑定有几何的实体零件", 409)
        if args.material_id is None:
            if args.sheet_metal_bend_data is not None:
                raise DesignError("invalid_manufacturing_settings", "清除材料时不能附带钣金折弯资料", 422)
            definition.manufacturing = None
            if definition.import_id is not None:
                definition.kind = "purchased"
        else:
            material = next((item for item in material_catalog() if item.material_id == args.material_id), None)
            if material is None:
                raise DesignError("material_not_found", "材料目录中不存在该材料", 404)
            definition.kind = "manufactured"
            definition.manufacturing = ManufacturingSettings(
                process=material.process, material=material.model_copy(deep=True),
                sheet_metal_bend_data=args.sheet_metal_bend_data,
            )
        return definition

    @staticmethod
    def _batch_replay(project, expected_version, key_hash, request_hash):
        events = [event for event in project.history if event.get("idempotency_key_sha256") == key_hash]
        if not events:
            return None
        event = events[-1]
        if event.get("source_version") != expected_version or event.get("request_sha256") != request_hash:
            raise DesignError("idempotency_conflict", "该幂等键已用于另一项设计变更", 409)
        version, changed = event.get("version"), event.get("changed_feature_ids")
        if type(version) is not int or version != expected_version + 1 or not isinstance(changed, list) or not all(isinstance(item, str) for item in changed):
            raise DesignError("invalid_snapshot", "批量变更的幂等记录无效", 500)
        return {"changed_feature_ids": changed, "version": version, "replayed": True}

    async def apply_design_changes(self, project_id, expected_version, args, actor="user", actor_user_id=None,
                                   task_context=None, history_extra=None, ai_authorized_component_deletions=None):
        key_hash = hashlib.sha256(args.idempotency_key.encode("utf-8")).hexdigest()
        parsed = [(change.tool, TOOL_ARGUMENTS[change.tool].model_validate(change.arguments)) for change in args.changes]
        request = {"source_version": expected_version, "actor": actor,
                   "changes": [change.model_dump(mode="json") for change in args.changes]}
        try:
            request_json = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError):
            raise DesignError("invalid_parameters", "批量变更参数必须是有限的 JSON 值", 422) from None
        request_hash = hashlib.sha256(request_json.encode("utf-8")).hexdigest()
        project = None
        try:
            project = self.store.load(project_id)
            if actor == "ai" and project.ai_paused:
                raise DesignError("ai_paused", "AI 已暂停，请从当前最新版本恢复后再执行", 409)
            replay = self._batch_replay(project, expected_version, key_hash, request_hash)
            if replay is not None:
                self.store.log(project_id, actor, "apply_design_changes", replay["version"], "success", "幂等重放，未重复修改")
                return project, replay
            if project.current_version != expected_version:
                raise DesignError("version_conflict", "设计已被其他操作修改，请加载最新版本", 409,
                                  current_version=project.current_version)
            parameter_source = project.model_copy(deep=True) if (project.named_parameters or project.parameter_bindings
                or any(tool == "set_named_parameters" for tool, _ in parsed)) else None
            for change_tool, change_args in parsed:
                if change_tool not in ("create_sketch", "update_sketch"):
                    continue
                incoming = change_args.sketch
                previous = next((item for item in project.sketches if item.sketch_id == incoming.sketch_id), None)
                prior_ids = {entity_id for item in (previous.constraints if previous else []) if item.kind in ("model_projection", "model_section") for entity_id in item.entity_ids}
                added = [item for item in incoming.constraints if item.kind in ("model_projection", "model_section") and not set(item.entity_ids) <= prior_ids]
                if added:
                    sources = {(item.projection_source or item.section_source).source_feature_id for item in added}
                    profiles = {item.parameters["sketch_id"] for item in project.features if item.feature_id in sources}
                    for other_tool, other_args in parsed:
                        if (other_tool in ("update_feature_parameters", "delete_feature") and other_args.feature_id in sources
                                or other_tool == "update_sketch" and other_args.sketch.sketch_id in profiles
                                or other_tool in ("create_datum", "update_datum")
                                and other_args.definition_id == incoming.datum_definition_id and other_args.datum.datum_id == incoming.datum_id):
                            raise DesignError("stale_projection_context", "请先保存上游模型或基准修改，再重新选择投影来源", 409)
                await self._validate_new_projection_bindings(project, incoming)
            changed = set()
            # Selections belong to the saved geometry, even if an earlier command moves its instance.
            reference_instances = [item.model_copy(deep=True) for item in project.instances]
            recompute = any(tool not in NO_RECOMPUTE_WRITES or self._datum_affects_geometry(project, tool, change_args)
                            for tool, change_args in parsed)
            for tool, change_args in parsed:
                changed.update(self._apply_change(project, tool, change_args, actor,
                                                  ai_authorized_component_deletions,
                                                  reference_instances=reference_instances))
            changed.update(self._resolve_parameter_changes(project, parameter_source, actor))
            self._validate_suppression(project)
            try:
                project.validate_rollback()
            except ValueError as exc:
                raise DesignError("rollback_dependency", "当前有效历史仍引用回滚位置之后的几何来源", 422,
                                  diagnostics=[str(exc)]) from None
            if any(tool == "set_feature_order" or tool == "create_feature" and change_args.before_feature_id is not None
                   for tool, change_args in parsed):
                self._validate_feature_order(project)
            if actor == "user":
                project.ai_paused = True
            if recompute:
                project.geometry = None
            project = Project.model_validate(project.model_dump())
            result_version = expected_version + 1
            event_metadata = {
                "source_version": expected_version,
                "idempotency_key_sha256": key_hash,
                "request_sha256": request_hash,
                "changed_feature_ids": sorted(changed),
            }
            if history_extra:
                event_metadata.update(history_extra)
            message = f"批量应用 {len(parsed)} 项设计变更"
            task_result = {"changed_feature_ids": sorted(changed), "version": result_version, "replayed": False}
            commit_context = None if task_context is None else {**task_context, "result": task_result}
            # shortcut: concurrent retries may both compute, but the version CAS allows only one commit; add a lease if duplicate compute becomes costly.
            try:
                project = await self.commit(project, expected_version, changed, "apply_design_changes", actor,
                                            message, event_metadata, recompute=recompute,
                                            actor_user_id=actor_user_id, task_context=commit_context)
            except DesignError as exc:
                if exc.code != "version_conflict":
                    raise
                latest = self.store.load(project_id)
                replay = self._batch_replay(latest, expected_version, key_hash, request_hash)
                if replay is None:
                    raise
                self.store.log(project_id, actor, "apply_design_changes", replay["version"], "success", "并发幂等重放，未重复修改")
                return latest, replay
            return project, task_result
        except Exception as exc:
            if project is not None:
                message = exc.message if isinstance(exc, DesignError) else "参数校验或内部计算失败，当前版本保持不变"
                self.store.log(project_id, actor, "apply_design_changes", expected_version, "failed", message)
            raise

    async def _set_parameter_locks(self, project_id, expected_version, args, actor, actor_user_id=None):
        if actor != "user":
            raise DesignError("confirmation_required", "只有用户可以锁定或解锁参数", 403)
        project = self.store.assert_version(project_id, expected_version)
        feature = next((item for item in project.features if item.feature_id == args.feature_id), None)
        if feature is None:
            raise DesignError("feature_not_found", "指定特征不存在", 404)
        if len(set(args.parameters)) != len(args.parameters) or any(name not in feature.parameters for name in args.parameters):
            raise DesignError("invalid_parameter_path", "锁定项必须是该特征当前存在的参数", 422)
        paths = {f"{feature.feature_id}.{name}" for name in args.parameters}
        current = set(project.locked_parameters)
        project.locked_parameters = sorted(current | paths if args.locked else current - paths)
        project.ai_paused = True
        project = await self.commit(project, expected_version, set(), "set_parameter_locks", actor,
                                    ("锁定" if args.locked else "解锁") + f" {feature.name} 参数",
                                    {"locked_parameters": project.locked_parameters, "ai_paused": True}, recompute=False,
                                    actor_user_id=actor_user_id)
        return project, {"locked_parameters": project.locked_parameters, "ai_paused": True}

    async def add_drawing_annotation(self, project_id, expected_version, annotation, actor_user_id=None):
        project = self.store.assert_version(project_id, expected_version)
        self._apply_change(project, "add_drawing_annotation", AddDrawingAnnotationArguments(annotation=annotation), "user")
        project.ai_paused = True
        try:
            project = Project.model_validate(project.model_dump())
        except ValidationError:
            raise DesignError("invalid_drawing_annotation", "目标参数/草图约束/基准无效，或该目标已有同类型标注", 422) from None
        return await self.commit(project, expected_version, set(), "add_drawing_annotation", "user",
                                 f"添加图纸标注 {annotation.annotation_id}",
                                 {"drawing_annotation_id": annotation.annotation_id}, recompute=False,
                                 actor_user_id=actor_user_id)

    async def delete_drawing_annotation(self, project_id, expected_version, annotation_id, actor_user_id=None):
        project = self.store.assert_version(project_id, expected_version)
        original = len(project.drawing_annotations)
        project.drawing_annotations = [item for item in project.drawing_annotations
                                       if item.annotation_id != annotation_id]
        if len(project.drawing_annotations) == original:
            raise DesignError("annotation_not_found", "图纸标注不存在", 404)
        project.ai_paused = True
        return await self.commit(project, expected_version, set(), "delete_drawing_annotation", "user",
                                 f"删除图纸标注 {annotation_id}",
                                 {"drawing_annotation_id": annotation_id}, recompute=False,
                                 actor_user_id=actor_user_id)

    async def apply_candidate(self, project_id, expected_version, args, actor="user", actor_user_id=None,
                              task_context=None):
        if actor != "user" and actor != "ai":
            raise DesignError("confirmation_required", "方案候选只能由用户明确应用", 403)
        if actor_user_id and not self.store.can_write_project(project_id, actor_user_id):
            raise DesignError("permission_revoked", "项目写入权限已撤销", 403)
        run = self.store.load_run(project_id, args.run_id)
        if run.get("project_id") != project_id or run.get("design_version") != expected_version:
            raise DesignError("stale_candidates", "候选方案属于旧版本，请重新生成", 409)
        input_fields = ("project_id", "design_version", "source_project_sha256", "seed", "count",
                        "algorithm", "variables", "constraints", "objective_definitions", "objective_weights",
                        "analysis_constraints")
        if (run.get("algorithm") != "random_sampling" or run.get("count") != len(run.get("candidates", []))
                or run.get("input_sha256") != _json_sha256({key: run.get(key) for key in input_fields})):
            raise DesignError("invalid_candidate", "候选搜索输入摘要无效", 409)
        candidate_run_sha = _json_sha256(run)
        latest = self.store.load(project_id)
        prior = next((event for event in reversed(latest.history)
                      if event.get("candidate_run_id") == args.run_id
                      and event.get("candidate_id") == args.candidate_id
                      and event.get("candidate_run_sha256") == candidate_run_sha
                      and event.get("source_version") == expected_version), None)
        if prior is not None:
            return latest, {"changed_feature_ids": prior.get("changed_feature_ids", []),
                            "version": prior["version"], "replayed": True,
                            "changed_joint_ids": prior.get("changed_joint_ids", []),
                            "candidate_run_id": args.run_id, "candidate_id": args.candidate_id}
        candidate = next((item for item in run.get("candidates", [])
                          if item.get("candidate_id") == args.candidate_id), None)
        if candidate is None:
            raise DesignError("candidate_not_found", "候选方案不存在", 404)
        snapshot = candidate.get("project")
        if not candidate.get("feasible") or not isinstance(snapshot, dict):
            raise DesignError("candidate_infeasible", "不可行候选不能应用", 409)
        project = self.store.assert_version(project_id, expected_version)
        source_project_sha = _json_sha256(project.model_dump(mode="json"))
        if (run.get("source_project_sha256") != source_project_sha
                or snapshot.get("id") != project.id or snapshot.get("current_version") != expected_version
                or snapshot.get("schema_version") != project.schema_version
                or candidate.get("candidate_sha256") != _json_sha256(snapshot)):
            raise DesignError("invalid_candidate", "候选完整设计快照与来源项目修订不匹配", 409)
        candidate_project = Project.model_validate(snapshot)
        candidate_features = {feature.feature_id: feature for feature in candidate_project.features}
        source_features = {feature.feature_id: feature for feature in project.features}
        candidate_joints = {joint.joint_id: joint for joint in candidate_project.joints}
        source_joints = {joint.joint_id: joint for joint in project.joints}
        shell = next((feature for feature in candidate_project.features if feature.type == "shell"), None)
        source_shell = next((feature for feature in project.features if feature.type == "shell"), None)
        if shell is None or source_shell is None or shell.feature_id != source_shell.feature_id:
            raise DesignError("invalid_candidate", "候选 shell 来源特征与当前项目不匹配", 409)
        preview = candidate.get("geometry")
        checks = candidate.get("checks", [])
        variables = run["variables"]
        analysis_constraints = run.get("analysis_constraints")
        analysis_results = candidate.get("analysis_results", {})
        if not isinstance(analysis_constraints, dict) or not isinstance(analysis_results, dict):
            raise DesignError("invalid_candidate", "候选分析约束摘要无效", 409)
        dynamics_constraint = analysis_constraints.get("dynamics_run_id")
        if dynamics_constraint:
            dynamics_result = analysis_results.get("dynamics", {})
            if (not isinstance(dynamics_result, dict)
                    or dynamics_result.get("source_run_id") != dynamics_constraint
                    or dynamics_result.get("status") != "clear"
                    or dynamics_result.get("coverage_complete") is not True
                    or not isinstance(dynamics_result.get("input_sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", dynamics_result.get("input_sha256", ""))):
                raise DesignError("invalid_candidate", "候选未通过同版 Chrono 硬约束", 409)
        static_constraint = analysis_constraints.get("static_run_id")
        if static_constraint:
            static_result = analysis_results.get("static", {})
            limit = analysis_constraints.get("static_max_von_mises_mpa")
            if (not isinstance(static_result, dict)
                    or not isinstance(limit, (int, float)) or isinstance(limit, bool)
                    or not math.isfinite(limit) or limit <= 0
                    or static_result.get("source_run_id") != static_constraint
                    or static_result.get("status") != "passed"
                    or static_result.get("limit_mpa") != limit
                    or not isinstance(static_result.get("maximum_von_mises_mpa"), (int, float))
                    or isinstance(static_result.get("maximum_von_mises_mpa"), bool)
                    or static_result["maximum_von_mises_mpa"] > limit
                    or not isinstance(static_result.get("input_sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", static_result.get("input_sha256", ""))):
                raise DesignError("invalid_candidate", "候选未通过同版 CalculiX 硬约束", 409)
        variable_values = candidate.get("variable_values")
        expected_values = {}
        for path in variables:
            parts = path.split(".")
            if len(parts) == 4 and parts[0] == "joint" and parts[2:] == ["drive", "value"]:
                joint = candidate_joints.get(parts[1])
                if joint is None or joint.drive is None:
                    raise DesignError("invalid_candidate", "候选变量没有对应的关节驱动", 409)
                expected_values[path] = joint.drive.value
            else:
                feature_id, parameter_name = path.rsplit(".", 1)
                feature = candidate_features.get(feature_id)
                if feature is None or parameter_name not in feature.parameters:
                    raise DesignError("invalid_candidate", "候选变量没有对应的设计参数", 409)
                expected_values[path] = feature.parameters[parameter_name]
        if (candidate.get("parameters") != shell.parameters or variable_values != expected_values
                or set(candidate_features) != set(source_features)
                or set(candidate_joints) != set(source_joints)
                or not isinstance(preview, dict) or preview.get("design_version") != expected_version
                or preview.get("exact", {}).get("valid") is not True
                or candidate.get("failures") or hard_failures(checks)
                or any(item.get("design_version") != expected_version for item in checks)):
            raise DesignError("invalid_candidate", "候选 CAD preview、参数和同版硬约束记录不一致", 409)
        changes = []
        changed_joint_ids = []
        for feature_id, source in source_features.items():
            target = candidate_features[feature_id]
            changed_parameters = {name: value for name, value in target.parameters.items()
                                  if source.parameters.get(name) != value}
            if not changed_parameters:
                continue
            if any(f"{feature_id}.{name}" not in variables for name in changed_parameters):
                raise DesignError("invalid_candidate", "候选修改了搜索范围之外的设计参数", 409)
            if actor == "ai":
                locked = [name for name in changed_parameters
                          if f"{feature_id}.{name}" in project.locked_parameters]
                if locked:
                    raise DesignError("parameter_locked", f"候选修改了锁定参数：{', '.join(locked)}", 409)
            changes.append(DesignChange(
                tool="update_feature_parameters",
                arguments={"feature_id": feature_id, "parameters": changed_parameters},
            ))
        for joint_id, source in source_joints.items():
            target = candidate_joints[joint_id]
            if target == source:
                continue
            path = f"joint.{joint_id}.drive.value"
            normalized_target = target.model_dump(mode="json")
            normalized_source = source.model_dump(mode="json")
            if source.drive is None or target.drive is None or path not in variables:
                raise DesignError("invalid_candidate", "候选修改了搜索范围之外的关节", 409)
            normalized_target["drive"]["value"] = normalized_source["drive"]["value"]
            if normalized_target != normalized_source:
                raise DesignError("invalid_candidate", "候选修改了关节驱动值以外的数据", 409)
            changes.append(DesignChange(tool="update_joint", arguments={"joint": target.model_dump(mode="json")}))
            changed_joint_ids.append(joint_id)
        if not changes:
            raise DesignError("candidate_unchanged", "候选方案没有可应用的参数变化", 409)
        result = await self.apply_design_changes(
            project_id, expected_version,
            ApplyDesignChangesArguments(idempotency_key=f"apply-candidate:{args.run_id}:{args.candidate_id}",
                                         changes=changes),
            actor, actor_user_id, task_context,
            {"candidate_run_id": args.run_id, "candidate_id": args.candidate_id,
             "candidate_run_sha256": candidate_run_sha, "changed_joint_ids": changed_joint_ids},
        )
        return result[0], {**result[1], "candidate_run_id": args.run_id,
                           "candidate_id": args.candidate_id, "changed_joint_ids": changed_joint_ids}

    async def resume_ai(self, project_id, expected_version, actor_user_id=None):
        project = self.store.assert_version(project_id, expected_version)
        if not project.ai_paused:
            raise DesignError("ai_not_paused", "AI 当前没有暂停", 409)
        project.ai_paused = False
        return await self.commit(project, expected_version, set(), "resume_agent", "user", "从当前最新版本恢复 AI",
                                 {"locked_parameters": project.locked_parameters, "ai_paused": False}, recompute=False,
                                 actor_user_id=actor_user_id)

    async def tool(self, project_id, tool, expected_version, arguments, actor="user", actor_user_id=None, task_context=None,
                   ai_authorized_component_deletions=None):
        if tool not in TOOL_ARGUMENTS:
            raise DesignError("unknown_tool", f"不支持工具 {tool}")
        args = TOOL_ARGUMENTS[tool].model_validate(arguments)
        if tool == "set_parameter_locks":
            return await self._set_parameter_locks(project_id, expected_version, args, actor, actor_user_id)
        if tool == "apply_design_changes":
            return await self.apply_design_changes(project_id, expected_version, args, actor, actor_user_id, task_context,
                                                   ai_authorized_component_deletions=ai_authorized_component_deletions)
        if tool == "apply_candidate":
            try:
                return await self.apply_candidate(project_id, expected_version, args, actor, actor_user_id, task_context)
            except Exception as exc:
                message = exc.message if isinstance(exc, DesignError) else "候选方案未提交，当前版本保持不变"
                self.store.log(project_id, actor, tool, expected_version, "failed", message)
                raise
        if tool == "get_analysis_result":
            project = self.store.assert_version(project_id, expected_version)
            if actor == "ai" and project.ai_paused:
                raise DesignError("ai_paused", "AI 已暂停，请从当前最新版本恢复后再执行", 409)
            result = self.get_analysis_result(project_id, args.run_id, args.analysis_type, actor_user_id)
            self.store.log(project_id, actor, tool, expected_version, "success", "读取版本关联分析摘要")
            return project, result
        if actor_user_id and not self.store.can_write_project(project_id, actor_user_id):
            raise DesignError("permission_revoked", "项目写入权限已撤销", 403)
        if actor == "ai":
            current = self.store.load(project_id)
            if current.ai_paused:
                raise DesignError("ai_paused", "AI 已暂停，请从当前最新版本恢复后再执行", 409)
        project = self.store.assert_version(project_id, expected_version)
        def read_result(result):
            self.store.log(project_id, actor, tool, expected_version, "success", "读取当前版本的设计数据或检查结果")
            return project, result
        try:
            if tool in ("run_dynamics", "run_static_analysis"):
                if args.expected_version != expected_version:
                    raise DesignError("version_conflict", "分析工况版本必须与工具来源版本相同", 409,
                                      current_version=project.current_version)
                submit = self.run_dynamics if tool == "run_dynamics" else self.run_static_analysis
                run = await submit(project_id, args, actor_user_id, task_context)
                result = {"run_id": run.run_id, "analysis_type": "dynamics" if tool == "run_dynamics" else "static",
                          "design_version": run.design_version, "status": "running"}
                return project, result
            if tool == "get_capabilities":
                hidden_tools = {"delete_part_instance", "delete_datum", "delete_joint", "delete_mate", "solve_assembly_mates",
                                "set_parameter_locks", "update_part_manufacturing",
                                "add_drawing_annotation", "delete_drawing_annotation"}
                return read_result({"features": {name: parameters.model_json_schema() for name, parameters in sorted(PARAMETERS.items())},
                                    "named_parameters": {"feature_units": FEATURE_PARAMETER_UNITS,
                                                         "sketch_constraint_units": SKETCH_CONSTRAINT_UNITS,
                                                         "dimension_reference_syntax": ["${feature:<feature_id>.<field>}", "${sketch:<sketch_id>.<constraint_id>}"],
                                                         "parameters": [item.model_dump() for item in project.named_parameters],
                                                         "bindings": [item.model_dump() for item in project.parameter_bindings]},
                                    "feature_history": {"insert_before": True, "reorder": True, "suppression": True,
                                                        "rollback_position": True},
                                    "tools": [name for name in TOOL_ARGUMENTS if name not in hidden_tools and
                                              (name != "delete_feature" or actor == "ai" and ai_authorized_component_deletions)]})
            if tool == "get_design_spec":
                return read_result(project.spec.model_dump())
            if tool == "get_design_brief":
                return read_result({"design_brief": project.design_brief.model_dump() if project.design_brief else None,
                                    "unknowns": project.spec.unknowns,
                                    "confirmed_assumptions": project.spec.confirmed_assumptions})
            if tool == "list_features":
                return read_result([f.model_dump() for f in project.features])
            if tool == "list_sketches":
                return read_result([sketch.model_dump() for sketch in project.sketches])
            if tool == "preview_sketch":
                self._validate_sketch_datum(project, args.sketch)
                existing = next((item for item in project.sketches if item.sketch_id == args.sketch.sketch_id), None)
                self._validate_sketch_projections(project, args.sketch, existing)
                proposal = args.section or args.projection
                proposal_ids = ([item.entity_id for item in args.section.face_references] if isinstance(args.section, SketchSectionLoopRequest)
                                else [proposal.entity_id] if proposal else [])
                if proposal:
                    definition, _, _, _ = self._validate_projection_selection(project, proposal)
                    if definition.definition_id != args.sketch.datum_definition_id:
                        raise DesignError("invalid_section_source" if args.section else "invalid_projection_source",
                                          "来源与目标草图须属于同一零件定义", 422)
                    if (set(proposal_ids).intersection(item.entity_id for item in args.sketch.entities)
                            or proposal.constraint_id in {item.constraint_id for item in args.sketch.constraints}):
                        raise DesignError("invalid_section_source" if args.section else "invalid_projection_source",
                                          "关联实体和关系标识必须为新标识", 422)
                sketches = [item for item in project.sketches if item.sketch_id != args.sketch.sketch_id] + [args.sketch]
                if (len(sketches) > 100 or sum(len(item.entities) for item in sketches) + len(proposal_ids) > 512
                        or sum(len(item.constraints) for item in sketches) + (proposal is not None) > 1024
                        or len(args.sketch.entities) + len(proposal_ids) > 64
                        or len(args.sketch.constraints) + (proposal is not None) > 128):
                    raise DesignError("sketch_budget", "草图超出项目求解预算", 422)
                result = await self._solve_sketch_preview(project, args.sketch, args.projection, args.section)
                project = self.store.assert_version(project_id, expected_version)
                if actor_user_id and not self.store.can_write_project(project_id, actor_user_id):
                    raise DesignError("permission_revoked", "项目写入权限已撤销", 403)
                return project, result
            if tool == "list_assembly":
                return read_result({"part_definitions": [part.model_dump() for part in project.part_definitions],
                                    "instances": [instance.model_dump() for instance in project.instances],
                                    "joints": [joint.model_dump() for joint in project.joints],
                                    "mates": [mate.model_dump() for mate in project.mates],
                                    "mate_solution": project.mate_solution.model_dump() if project.mate_solution else None,
                                    "joint_topology": joint_topology(project.instances, project.joints)})
            if tool == "inspect_geometry":
                return read_result(project.geometry)
            if tool == "run_manufacturing_checks":
                return read_result(run_checks(project))
            if tool == "generate_candidate":
                if actor != "user" and (args.dynamics_run_id or args.static_run_id):
                    raise DesignError("confirmation_required", "只有用户可以选择分析作为候选硬约束", 403)
                return project, await self.optimize(project, args.seed, args.count, actor, args)
            if tool == "compare_candidates":
                run = self.store.load_run(project_id, args.run_id)
                if run["design_version"] != expected_version:
                    raise DesignError("stale_candidates", "候选方案属于旧版本，请重新生成", 409)
                return read_result(run)
            if tool == "solve_assembly_mates":
                if actor != "user":
                    raise DesignError("confirmation_required", "配合求解会改变零件位姿，只能由用户显式启动", 403)
                if not project.mates:
                    return read_result({"status": "no_mates", "source_version": expected_version,
                                        "design_version": expected_version, "locked_instance_ids": args.locked_instance_ids,
                                        "degrees_of_freedom": 0, "maximum_position_error_mm": 0,
                                        "maximum_angle_error_degrees": 0, "residuals": [], "diagnostics": ["项目尚未定义装配配合"]})
                from .assembly_mates import solve_assembly_mates

                for mate in project.mates:
                    if mate.status == "valid":
                        self._validate_mechanism_sources(project, mate)
                try:
                    solution = solve_assembly_mates(project, args.locked_instance_ids)
                except ValueError as exc:
                    raise DesignError("invalid_mate_solver_input", str(exc), 422) from None
                report = MateSolveReport.model_validate({**solution["report"],
                    "source_version": expected_version, "design_version": expected_version + 1})
                project.mate_solution = report
                solved = report.status == "solved"
                if solved:
                    for instance in project.instances:
                        if instance.instance_id in solution["poses"]:
                            instance.pose = Pose.model_validate(solution["poses"][instance.instance_id])
                    project.geometry = None
                project.ai_paused = True
                commit_context = None if task_context is None else {**task_context, "result": report.model_dump(mode="json")}
                project = await self.commit(project, expected_version, set(), "solve_assembly_mates", actor,
                    "求解装配配合" if solved else f"记录配合求解状态：{report.status}",
                    recompute=solved, actor_user_id=actor_user_id, task_context=commit_context)
                return project, report.model_dump(mode="json")
            if tool in ("create_sketch", "update_sketch"):
                await self._validate_new_projection_bindings(project, args.sketch)
                parameter_source = project.model_copy(deep=True) if (project.named_parameters or project.parameter_bindings) else None
                changed = self._apply_change(project, tool, args, actor)
                changed.update(self._resolve_parameter_changes(project, parameter_source, actor))
                project.geometry = None
                project = Project.model_validate(project.model_dump())
                if actor == "user":
                    project.ai_paused = True
                result = {"sketch_id": args.sketch.sketch_id, "version": expected_version + 1}
                commit_context = None if task_context is None else {**task_context, "result": result}
                project = await self.commit(project, expected_version, changed, tool, actor, args.sketch.name,
                                            actor_user_id=actor_user_id, task_context=commit_context)
                return project, result
            if tool in MECHANISM_WRITES:
                recompute = self._datum_affects_geometry(project, tool, args)
                self._apply_mechanism_change(project, tool, args, actor)
                project = Project.model_validate(project.model_dump())
                if actor == "user":
                    project.ai_paused = True
                entity_id = (args.datum.datum_id if hasattr(args, "datum") else
                             args.joint.joint_id if hasattr(args, "joint") else
                             args.mate.mate_id if hasattr(args, "mate") else
                             args.datum_id if hasattr(args, "datum_id") else
                             args.mate_id if hasattr(args, "mate_id") else args.joint_id)
                result = {"id": entity_id, "version": expected_version + 1}
                commit_context = None if task_context is None else {**task_context, "result": result}
                project = await self.commit(project, expected_version, set(), tool, actor, tool.replace("_", " "),
                                            recompute=recompute, actor_user_id=actor_user_id,
                                            task_context=commit_context)
                return project, result
            if tool in ("create_part_instance", "update_part_instance_pose", "delete_part_instance"):
                self._apply_part_instance_change(project, tool, args, actor)
                if actor == "user":
                    project.ai_paused = True
                instance_id = args.instance_id
                result = {"instance_id": instance_id, "version": expected_version + 1}
                commit_context = None if task_context is None else {**task_context, "result": result}
                project = await self.commit(project, expected_version, set(), tool, actor, tool,
                                            actor_user_id=actor_user_id, task_context=commit_context)
                return project, result
            if tool == "update_part_manufacturing":
                if actor != "user":
                    raise DesignError("confirmation_required", "零件工艺和材料由用户在目录中选择", 403)
                definition = self._apply_part_manufacturing(project, args)
                project.ai_paused = True
                result = {"definition_id": definition.definition_id,
                          "process": definition.manufacturing.process if definition.manufacturing else None,
                          "material_id": definition.manufacturing.material.material_id if definition.manufacturing else None,
                          "version": expected_version + 1}
                commit_context = None if task_context is None else {**task_context, "result": result}
                project = await self.commit(project, expected_version, set(), tool, actor,
                                            f"更新 {definition.name} 的制造工艺和材料",
                                            actor_user_id=actor_user_id, task_context=commit_context)
                return project, result
            if tool == "export_model":
                return read_result({"url": f"/api/v1/projects/{project_id}/export/{args.format}?version={expected_version}", "version": expected_version})
            parameter_source = project.model_copy(deep=True) if (project.named_parameters or project.parameter_bindings
                or tool == "set_named_parameters") else None
            changes_boolean = (tool == "create_feature" and args.feature.type == "boolean"
                or tool in ("update_feature_parameters", "delete_feature") and any(
                    item.feature_id == args.feature_id and item.type == "boolean" for item in project.features))
            changed = self._apply_change(project, tool, args, actor, ai_authorized_component_deletions)
            changed.update(self._resolve_parameter_changes(project, parameter_source, actor))
            if tool in ("set_feature_suppression", "set_rollback_position") or changes_boolean:
                project.geometry = None
            self._validate_suppression(project)
            try:
                project.validate_rollback()
            except ValueError as exc:
                raise DesignError("rollback_dependency", "当前有效历史仍引用回滚位置之后的几何来源", 422,
                                  diagnostics=[str(exc)]) from None
            if actor == "user":
                project.ai_paused = True
            project = Project.model_validate(project.model_dump())
            result = {"changed_feature_ids": sorted(changed), "version": expected_version + 1}
            commit_context = None if task_context is None else {**task_context, "result": result}
            project = await self.commit(project, expected_version, changed, tool, actor, tool,
                                        recompute=tool not in NO_RECOMPUTE_WRITES,
                                        actor_user_id=actor_user_id, task_context=commit_context)
            return project, result
        except Exception as exc:
            message = exc.message if isinstance(exc, DesignError) else "参数校验或内部计算失败，当前版本保持不变"
            if tool != "preview_sketch":
                self.store.log(project_id, actor, tool, expected_version, "failed", message)
            raise

    async def restore(self, project_id, expected_version, version, actor_user_id=None):
        current = self.store.assert_version(project_id, expected_version)
        restored = self.store.load(project_id, version)
        restored.history = current.history
        restored.ai_paused = True
        return await self.commit(restored, expected_version, [f.feature_id for f in restored.features], "restore_version", "user", f"从 v{version} 恢复为新版本", actor_user_id=actor_user_id)

    def _candidate_analysis_sources(self, project: Project, arguments: CandidateArguments):
        dynamics_source = dynamics_prepared = static_source = None
        if arguments.dynamics_run_id:
            try:
                dynamics_source = AnalysisRun.model_validate(
                    self.store.get_analysis_run(project.id, arguments.dynamics_run_id))
                if (dynamics_source.status != "completed" or dynamics_source.stale
                        or dynamics_source.design_version != project.current_version):
                    raise ValueError("所选动力学分析必须已完成且属于当前设计修订")
                dynamics_prepared = prepare_dynamics(project, dynamics_source.request, dynamics_source.run_id)
                if (dynamics_source.input_sha256 != dynamics_prepared.input_sha256
                        or dynamics_source.material_revisions != dynamics_prepared.material_revisions):
                    raise ValueError("所选动力学分析输入或材料版本已变化")
            except (DesignError, ValueError, ValidationError) as exc:
                message = exc.message if isinstance(exc, DesignError) else str(exc)
                raise DesignError("invalid_analysis_constraint", f"动力学硬约束来源无效：{message}", 409) from None
        if arguments.static_run_id:
            try:
                static_source = StaticAnalysisRun.model_validate(
                    self.store.get_static_analysis_run(project.id, arguments.static_run_id))
                if (static_source.status != "completed" or static_source.stale
                        or static_source.design_version != project.current_version
                        or static_source.result is None or static_source.input_sha256 is None):
                    raise ValueError("所选静力分析必须已完成且属于当前设计修订")
                validate_static_request(project, static_source.request)
                snapshot = static_source.request.dynamics_snapshot
                if snapshot is not None and (
                        dynamics_source is None or snapshot.run_id != dynamics_source.run_id):
                    raise ValueError("此静力模板引用的动力学分析也必须作为候选硬约束选择")
                if static_source.result.material_revision != static_source.material_revisions.get(
                        static_source.request.instance_id):
                    raise ValueError("所选静力分析的材料版本摘要不匹配")
            except (DesignError, ValueError, ValidationError) as exc:
                message = exc.message if isinstance(exc, DesignError) else str(exc)
                raise DesignError("invalid_analysis_constraint", f"静力硬约束来源无效：{message}", 409) from None
        return dynamics_source, dynamics_prepared, static_source

    async def _run_candidate_dynamics(self, project: Project, source: AnalysisRun, deadline: float):
        run_id = str(uuid4())
        prepared = prepare_dynamics(project, source.request, run_id)

        async def execute():
            async with self.analysis_slot:
                result = await run_chrono(self.store.artifacts, prepared.payload)
                trajectory = await self._check_dynamics_trajectory(
                    project, project.current_version, run_id, result.samples, prepared.trajectory_options)
            result = result.model_copy(update={"trajectory": trajectory})
            run = AnalysisRun(
                run_id=run_id, project_id=project.id, user_id=source.user_id,
                design_version=project.current_version, status="completed", request=source.request,
                input_sha256=prepared.input_sha256, material_revisions=prepared.material_revisions,
                result=result, created_at=now(), updated_at=now(),
            )
            summary = {"source_run_id": source.run_id, "input_sha256": prepared.input_sha256,
                       "trajectory_status": trajectory.status, "coverage_complete": trajectory.coverage_complete,
                       "checked_sample_count": trajectory.checked_sample_count,
                       "final_time_s": trajectory.final_time_s}
            return run, prepared, summary

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("候选分析超过 300 秒总预算")
        return await asyncio.wait_for(execute(), timeout=remaining)

    async def _run_candidate_static(self, project: Project, source: StaticAnalysisRun,
                                    dynamics_run: AnalysisRun | None, dynamics_prepared,
                                    deadline: float):
        request = source.request
        dynamic_snapshot = None
        if request.dynamics_snapshot is not None:
            if dynamics_run is None or dynamics_prepared is None:
                raise ValueError("静力候选缺少同版动力学快照")
            snapshot = request.dynamics_snapshot.model_copy(update={"run_id": dynamics_run.run_id})
            request = request.model_copy(update={"dynamics_snapshot": snapshot})
            dynamic_snapshot = prepare_dynamic_static_loads(project, request, dynamics_run, dynamics_prepared)
        workdir = Path(tempfile.mkdtemp(prefix=f"candidate-static-{uuid4()}-", dir=self.store.artifacts))

        async def execute():
            async with self.analysis_slot:
                future = asyncio.get_running_loop().run_in_executor(
                    self.executor, cad_task, project.model_dump(mode="json"), str(workdir), None, 1.0, 1.0,
                    request.instance_id)
                try:
                    geometry = await asyncio.shield(future)
                except asyncio.CancelledError:
                    try:
                        await future
                    except Exception:
                        pass
                    raise
                if (geometry.get("status") != "success"
                        or geometry.get("design_version") != project.current_version
                        or not geometry.get("mesh_source")):
                    raise RuntimeError("候选同版 CAD 未生成静力网格来源")
                prepared = prepare_static_analysis(project, request, geometry["mesh_source"], dynamic_snapshot)
                result = await run_calculix(workdir, prepared.payload)
                if (result.design_version != project.current_version
                        or result.instance_id != request.instance_id):
                    raise RuntimeError("CalculiX 结果与候选设计修订或零件不匹配")
                summary = {"source_run_id": source.run_id, "input_sha256": prepared.input_sha256,
                           "maximum_von_mises_mpa": result.maximum_von_mises_pa / 1e6,
                           "limit_mpa": None, "force_balance_relative_error": result.force_balance_relative_error,
                           "moment_balance_relative_error": result.moment_balance_relative_error}
                return result, summary

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            shutil.rmtree(workdir, ignore_errors=True)
            raise TimeoutError("候选分析超过 300 秒总预算")
        try:
            return await asyncio.wait_for(execute(), timeout=remaining)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def optimize(self, project: Project, seed: int, count: int, actor="user",
                       arguments: CandidateArguments | None = None):
        arguments = arguments or CandidateArguments(seed=seed, count=count)
        if not any(feature.type == "shell" for feature in project.features):
            raise DesignError("optimization_unsupported", "当前参数优化器只适用于参数化外壳；请先建立壳体实体", 409)
        if project.step_imports:
            raise DesignError("optimization_unsupported", "当前参数优化器只适用于规则化参数外壳；导入装配不能套用外壳变量", 409)
        if project.spec.material.density_g_cm3 is None or project.spec.material.price_per_kg is None:
            raise DesignError("optimization_unsupported", "优化质量和成本前必须补充材料密度与单价", 409)
        if (arguments.dynamics_run_id or arguments.static_run_id) and actor != "user":
            raise DesignError("confirmation_required", "只有用户可以选择分析作为候选硬约束", 403)
        dynamics_source, dynamics_prepared, static_source = self._candidate_analysis_sources(project, arguments)
        rng = random.Random(seed)
        shell = next(f for f in project.features if f.type == "shell")
        s = shell.parameters
        variables = {}
        bound_parameters = {(item.target_id, item.field) for item in project.parameter_bindings if item.target == "feature"}
        # Search only independent dimensions until candidates support expression-driven variable ranges.
        for item in [*project.named_parameters, *project.parameter_bindings]:
            bound_parameters.update(tuple(ref.removeprefix("feature:").split("."))
                                    for ref in expression_references(item.expression) if ref.startswith("feature:"))
        components = [feature.parameters for feature in project.features if feature.type == "component"]
        clearance = project.spec.min_clearance + 1
        minimum_length = max(s["length"] * .95,
                             max((p["x"] + p["length"] for p in components), default=0)
                             + s["wall_thickness"] + clearance)
        minimum_width = max(s["width"] * .95,
                            max((p["y"] + p["width"] for p in components), default=0)
                            + s["wall_thickness"] + clearance)
        minimum_height = max(s["height"] * .85,
                             max((p["z"] + p["height"] for p in components), default=0) + clearance,
                             s["floor_thickness"] + 1)

        def add_variable(feature, name, lower, upper):
            if (feature.feature_id, name) in bound_parameters:
                return
            value = feature.parameters[name]
            bounds = [round(lower, 3), round(upper, 3)]
            if (math.isfinite(lower) and math.isfinite(upper) and math.isfinite(value)
                    and lower <= value <= upper and bounds[1] > bounds[0]):
                variables[f"{feature.feature_id}.{name}"] = bounds

        add_variable(shell, "length", max(minimum_length, 10), project.spec.max_dimensions.length)
        add_variable(shell, "width", max(minimum_width, 10), project.spec.max_dimensions.width)
        add_variable(shell, "height", max(minimum_height, 5),
                     min(s["height"] * 1.08, project.spec.max_dimensions.height))
        add_variable(shell, "wall_thickness", project.spec.wall_range.min, project.spec.wall_range.max)
        add_variable(shell, "floor_thickness", max(project.spec.wall_range.min, s["floor_thickness"] * .75),
                     min(project.spec.wall_range.max, s["floor_thickness"] * 1.25, s["height"] - 1))
        add_variable(shell, "corner_radius", max(0, s["corner_radius"] * .75),
                     min(s["corner_radius"] * 1.25, min(s["length"], s["width"]) / 2 - .1))
        for feature in project.features:
            parameters = feature.parameters
            if feature.type == "component":
                for axis, shell_size, component_size in (("x", s["length"], parameters["length"]),
                                                         ("y", s["width"], parameters["width"])):
                    maximum = shell_size - s["wall_thickness"] - component_size - clearance
                    add_variable(feature, axis, max(s["wall_thickness"] + clearance, parameters[axis] - 5),
                                 min(maximum, parameters[axis] + 5))
            elif feature.type == "boss":
                for axis, shell_size in (("x", s["length"]), ("y", s["width"])):
                    edge = s["wall_thickness"] + parameters["outer_diameter"] / 2
                    maximum = shell_size - edge
                    add_variable(feature, axis, max(edge, parameters[axis] - 5),
                                 min(maximum, parameters[axis] + 5))
                add_variable(feature, "height", max(2, parameters["height"] * .85),
                             min(parameters["height"] * 1.15, s["height"] - s["floor_thickness"] - 1))
                add_variable(feature, "outer_diameter", max(parameters["hole_diameter"] + .5,
                                                               parameters["outer_diameter"] * .85),
                             min(20, parameters["outer_diameter"] * 1.15))
                add_variable(feature, "hole_diameter", max(.5, parameters["hole_diameter"] * .85),
                             min(parameters["outer_diameter"] - .5, parameters["hole_diameter"] * 1.15))
            elif feature.type == "rib":
                for name, shell_size in (("x", s["length"]), ("y", s["width"])):
                    add_variable(feature, name, max(s["wall_thickness"], parameters[name] - 5),
                                 min(shell_size - s["wall_thickness"], parameters[name] + 5))
                for name, maximum in (("length", s["length"]), ("height", s["height"]), ("thickness", s["wall_thickness"] * 2)):
                    add_variable(feature, name, parameters[name] * .85, min(maximum, parameters[name] * 1.15))
            elif feature.type == "opening":
                add_variable(feature, "x", max(s["wall_thickness"], parameters["x"] - 5),
                             min(s["length"] - parameters["width"] - s["wall_thickness"], parameters["x"] + 5))
                add_variable(feature, "z", max(s["floor_thickness"], parameters["z"] - 5),
                             min(s["height"] - parameters["height"], parameters["z"] + 5))
                add_variable(feature, "width", parameters["width"] * .85, min(s["length"] * .25, parameters["width"] * 1.15))
                add_variable(feature, "height", parameters["height"] * .85, min(s["height"] * .5, parameters["height"] * 1.15))
        if dynamics_source:
            for joint in project.joints:
                if joint.drive is None:
                    continue
                fallback_span = (0.01 if joint.drive.mode == "torque" else
                                 1.0 if joint.drive.mode == "force" else
                                 5.0 if joint.kind == "revolute" else 1.0)
                span = max(abs(joint.drive.value) * 0.1, fallback_span)
                lower, upper = joint.drive.value - span, joint.drive.value + span
                if joint.drive.mode == "position" and joint.limits:
                    if joint.limits.lower is not None:
                        lower = max(lower, joint.limits.lower)
                    if joint.limits.upper is not None:
                        upper = min(upper, joint.limits.upper)
                bounds = [round(lower, 3), round(upper, 3)]
                if bounds[1] > bounds[0]:
                    variables[f"joint.{joint.joint_id}.drive.value"] = bounds
        if not variables:
            raise DesignError("optimization_unsupported", "当前设计没有可搜索的有效数值参数", 409)
        constraints = ["所有 error 级确定性规则必须通过", "最大装配外尺寸（含盖）",
                       "OCCT 必须生成有效实体", "同版零件间隙与干涉规则必须通过",
                       "用户配置壁厚及底板厚度范围", "当前候选不把未运行的动力/静力分析当作通过"]
        analysis_constraints = {}
        if dynamics_source:
            analysis_constraints["dynamics_run_id"] = dynamics_source.run_id
            constraints.append(f"候选 Chrono 轨迹基于同版分析 {dynamics_source.run_id} 重跑，必须完整采样且无碰撞/近距")
        if static_source:
            analysis_constraints.update(static_run_id=static_source.run_id,
                                        static_max_von_mises_mpa=arguments.static_max_von_mises_mpa)
            constraints.append(f"候选 CalculiX 最大 von Mises 不得超过 {arguments.static_max_von_mises_mpa:g} MPa")
        analysis_constraints["budget_s"] = 300 if analysis_constraints else None
        objective_definitions = {
            "mass_g": "OCCT 制造零件体积 × 密度 / 1000",
            "cost": "估计材料质量 kg × 材料单价，不含模具与制造",
            "space_utilization": "器件包络总体积 / 矩形内腔体积",
            "complexity": "非 component 参数化特征数量；本轮不搜索特征增删，候选间此项相同，不代表制造难度或关节复杂度",
            "score": "加权归一化损失（质量/成本/空置空间/特征数量）；越低越好",
        }
        source_project = project.model_dump(mode="json")
        run = {"run_id": str(uuid4()), "project_id": project.id,
               "design_version": project.current_version,
               "source_project_sha256": _json_sha256(source_project),
               "seed": seed, "count": count, "algorithm": "random_sampling", "variables": variables,
               "constraints": constraints, "objective_definitions": objective_definitions,
               "objective_weights": project.spec.objectives.model_dump(),
               "analysis_constraints": analysis_constraints, "candidates": [], "created_at": now()}
        run["input_sha256"] = _json_sha256({key: run[key] for key in (
            "project_id", "design_version", "source_project_sha256", "seed", "count", "algorithm",
            "variables", "constraints", "objective_definitions", "objective_weights", "analysis_constraints")})
        baseline_volume = project.geometry["exact"]["volume_mm3"]
        baseline_mass = baseline_volume * project.spec.material.density_g_cm3 / 1000
        baseline_cost = baseline_mass / 1000 * project.spec.material.price_per_kg
        analysis_deadline = (time.monotonic() + analysis_constraints["budget_s"]
                             if analysis_constraints["budget_s"] is not None else None)
        for index in range(count):
            candidate = project.model_copy(deep=True)
            feature = next(f for f in candidate.features if f.type == "shell")
            variable_values = {}
            if index:
                for path, bounds in variables.items():
                    value = round(rng.uniform(bounds[0], bounds[1]), 3)
                    parts = path.split(".")
                    if len(parts) == 4 and parts[0] == "joint" and parts[2:] == ["drive", "value"]:
                        target = next(item for item in candidate.joints if item.joint_id == parts[1])
                        target.drive.value = value
                    else:
                        feature_id, name = path.rsplit(".", 1)
                        target = next(item for item in candidate.features if item.feature_id == feature_id)
                        target.parameters[name] = value
                    variable_values[path] = value
            else:
                for path in variables:
                    parts = path.split(".")
                    if len(parts) == 4 and parts[0] == "joint" and parts[2:] == ["drive", "value"]:
                        joint = next(item for item in candidate.joints if item.joint_id == parts[1])
                        variable_values[path] = joint.drive.value
                    else:
                        feature_id, name = path.rsplit(".", 1)
                        target = next(item for item in candidate.features if item.feature_id == feature_id)
                        variable_values[path] = target.parameters[name]
            parameters = dict(feature.parameters)
            record = {"candidate_id": f"candidate-{index + 1}", "parameters": parameters,
                      "variable_values": variable_values, "feasible": False, "failures": [],
                      "objectives": {}, "score": None, "checks": [], "geometry": None,
                      "analysis_results": {}}
            directory = None
            try:
                candidate = Project.model_validate(candidate.model_dump())
                candidate, directory = await self.compute(candidate, [f.feature_id for f in candidate.features])
                record["geometry"] = {**candidate.geometry, "candidate_id": record["candidate_id"]}
                record["checks"] = candidate.checks
                record["failures"] = hard_failures(candidate.checks)
                record["feasible"] = not record["failures"]
                if record["feasible"]:
                    candidate_dynamics = candidate_dynamics_prepared = None
                    if dynamics_source:
                        try:
                            candidate_dynamics, candidate_dynamics_prepared, summary = await self._run_candidate_dynamics(
                                candidate, dynamics_source, analysis_deadline)
                            summary["status"] = summary["trajectory_status"]
                            record["analysis_results"]["dynamics"] = summary
                            if summary["status"] != "clear" or not summary["coverage_complete"]:
                                record["failures"].append("Chrono 轨迹碰撞、近距或采样覆盖不完整")
                                record["feasible"] = False
                        except asyncio.CancelledError:
                            raise
                        except TimeoutError as exc:
                            record["analysis_results"]["dynamics"] = {
                                "source_run_id": dynamics_source.run_id, "status": "timed_out",
                                "error": str(exc)[:300],
                            }
                            record["failures"].append("Chrono 候选分析超时或超过总预算")
                            record["feasible"] = False
                        except Exception as exc:
                            record["analysis_results"]["dynamics"] = {
                                "source_run_id": dynamics_source.run_id, "status": "failed",
                                "error": str(exc)[:300] or "Chrono 候选分析失败",
                            }
                            record["failures"].append("Chrono 候选分析失败")
                            record["feasible"] = False
                    if record["feasible"] and static_source:
                        try:
                            result, summary = await self._run_candidate_static(
                                candidate, static_source, candidate_dynamics, candidate_dynamics_prepared,
                                analysis_deadline)
                            limit = arguments.static_max_von_mises_mpa
                            summary.update(status="passed" if summary["maximum_von_mises_mpa"] <= limit else "over_limit",
                                           limit_mpa=limit)
                            record["analysis_results"]["static"] = summary
                            if summary["status"] != "passed":
                                record["failures"].append(f"CalculiX von Mises 超过 {limit:g} MPa 限值")
                                record["feasible"] = False
                        except asyncio.CancelledError:
                            raise
                        except TimeoutError as exc:
                            record["analysis_results"]["static"] = {
                                "source_run_id": static_source.run_id, "status": "timed_out",
                                "limit_mpa": arguments.static_max_von_mises_mpa, "error": str(exc)[:300],
                            }
                            record["failures"].append("CalculiX 候选分析超时或超过总预算")
                            record["feasible"] = False
                        except Exception as exc:
                            record["analysis_results"]["static"] = {
                                "source_run_id": static_source.run_id, "status": "failed",
                                "limit_mpa": arguments.static_max_von_mises_mpa,
                                "error": str(exc)[:300] or "CalculiX 候选分析失败",
                            }
                            record["failures"].append("CalculiX 候选分析失败")
                            record["feasible"] = False
                if record["feasible"]:
                    volume = candidate.geometry["exact"]["volume_mm3"]
                    mass = volume * candidate.spec.material.density_g_cm3 / 1000
                    cost = mass / 1000 * candidate.spec.material.price_per_kg
                    occupied = sum(f.parameters["length"] * f.parameters["width"] * f.parameters["height"] for f in candidate.features if f.type == "component")
                    interior = (parameters["length"] - 2 * parameters["wall_thickness"]) * (parameters["width"] - 2 * parameters["wall_thickness"]) * (parameters["height"] - parameters["floor_thickness"])
                    complexity = sum(f.type != "component" for f in candidate.features)
                    record["objectives"] = {"mass_g": mass, "cost": cost, "space_utilization": occupied / interior, "complexity": complexity}
                    weights = candidate.spec.objectives
                    record["score"] = (weights.mass * mass / max(baseline_mass, 1e-6) + weights.cost * cost / max(baseline_cost, 1e-6) + weights.space * (1 - occupied / interior) + weights.complexity * complexity / max(complexity, 1)) / sum(weights.model_dump().values())
            except (DesignError, ValidationError) as exc:
                record["failures"] = [str(exc)]
            finally:
                if directory:
                    shutil.rmtree(directory, ignore_errors=True)
            # Full design inputs make a candidate reproducible without retaining its temporary export files.
            snapshot = candidate.model_dump(mode="json")
            snapshot["geometry"] = None
            record["candidate_sha256"] = _json_sha256(snapshot)
            record["project"] = snapshot
            run["candidates"].append(record)
        self.store.assert_version(project.id, project.current_version)
        self.store.save_run(project.id, run)
        self.store.log(project.id, actor, "generate_candidate", project.current_version, "success", f"随机种子 {seed}；生成 {count} 个候选")
        return run

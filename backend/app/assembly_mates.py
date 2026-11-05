"""Solve versioned rigid-body assembly mates against named local datums."""

from __future__ import annotations

import math

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


def _unit(values):
    vector = np.asarray(values, dtype=float)
    length = float(np.linalg.norm(vector))
    if not math.isfinite(length) or length <= 1e-12:
        raise ValueError("Assembly mate contains a zero-length datum direction")
    return vector / length


def _tangents(axis):
    seed = np.eye(3)[int(np.argmin(np.abs(axis)))]
    first = _unit(np.cross(axis, seed))
    return first, np.cross(axis, first)


def solve_assembly_mates(project, locked_instance_ids: list[str]) -> dict:
    instances = {item.instance_id: item for item in project.instances}
    definitions = {item.definition_id: item for item in project.part_definitions}
    physical_ids = {item.instance_id for item in project.instances
                    if definitions[item.definition_id].kind != "reference"}
    if set(locked_instance_ids) - physical_ids:
        raise ValueError("Locked instances must be current physical parts")
    invalid = [mate.mate_id for mate in project.mates if mate.status != "valid"]
    if invalid:
        return {"poses": {}, "report": _report(project, locked_instance_ids, "invalid", 0, [],
            [f"先修复失效配合：{', '.join(invalid[:10])}"])}
    mates = project.mates
    if not mates:
        return {"poses": {}, "report": _report(project, locked_instance_ids, "no_mates", 0, [],
            ["项目尚未定义装配配合"])}
    free_ids = sorted(physical_ids - set(locked_instance_ids))
    if len(free_ids) > 16 or len(mates) > 256:
        raise ValueError("Mate solver is limited to 16 moving instances and 256 mates per solve")
    geometry = project.geometry or {}
    parts = {part["part_id"]: part for part in geometry.get("parts", [])}

    initial = {}
    for instance_id, instance in instances.items():
        pose = instance.pose
        initial[instance_id] = (
            np.asarray(pose.translation_mm, dtype=float),
            Rotation.from_quat(pose.rotation_xyzw),
        )
    offsets = {instance_id: index * 6 for index, instance_id in enumerate(free_ids)}
    x0 = np.zeros(len(free_ids) * 6, dtype=float)
    for instance_id, start in offsets.items():
        translation, rotation = initial[instance_id]
        x0[start:start + 3] = translation / 1000.0
        x0[start + 3:start + 6] = rotation.as_rotvec()

    def local_poses(values):
        poses = dict(initial)
        for instance_id, start in offsets.items():
            poses[instance_id] = (values[start:start + 3] * 1000.0,
                                  Rotation.from_rotvec(values[start + 3:start + 6]))
        return poses

    def world_poses(values):
        local = local_poses(values)
        resolved, pending = {}, set(instances)
        while pending:
            progressed = False
            for instance_id in tuple(pending):
                instance = instances[instance_id]
                parent_id = instance.parent_instance_id
                if parent_id is not None and parent_id not in resolved:
                    continue
                translation, rotation = local[instance_id]
                if parent_id is not None:
                    parent_translation, parent_rotation = resolved[parent_id]
                    translation = parent_translation + parent_rotation.apply(translation)
                    rotation = parent_rotation * rotation
                resolved[instance_id] = (translation, rotation)
                pending.remove(instance_id)
                progressed = True
            if not progressed:
                raise ValueError("Assembly instance hierarchy is cyclic or incomplete")
        return resolved

    def datum_frame(instance_id, datum_id, poses):
        instance = instances[instance_id]
        definition = definitions[instance.definition_id]
        datum = next((item for item in definition.datums if item.datum_id == datum_id), None)
        if datum is None or datum.status != "valid":
            raise ValueError(f"Mate references a missing or invalid datum: {datum_id}")
        translation, rotation = poses[instance_id]
        local_rotation = Rotation.from_quat(datum.pose.rotation_xyzw)
        frame_rotation = rotation * local_rotation
        local_point = np.asarray(datum.pose.translation_mm, dtype=float)
        if datum.topology_source is not None and definition.source_part_id is not None:
            if (geometry.get("design_version") != project.current_version
                    or geometry.get("status") not in ("success", "rule_failure")
                    or not geometry.get("exact", {}).get("valid")):
                raise ValueError("Linked native mate datum requires current CAD geometry")
            part = parts.get(instance_id)
            if part is None or part.get("local_bbox") is None:
                raise ValueError("Linked native mate datum requires the part's local bounding box")
            # Associated native datums use authored coordinates around the CAD placement pivot.
            pivot = np.asarray(part["local_bbox"]["min"], dtype=float)
            point = pivot + translation + rotation.apply(local_point - pivot)
        else:
            point = translation + rotation.apply(local_point)
        z_axis = frame_rotation.apply([0.0, 0.0, 1.0])
        return point, frame_rotation, _unit(z_axis)

    def mate_frames(mate, poses):
        return (datum_frame(mate.parent_instance_id, mate.parent_datum_id, poses),
                datum_frame(mate.child_instance_id, mate.child_datum_id, poses))

    def residual_for(mate, poses):
        parent, child = mate_frames(mate, poses)
        point_a, rotation_a, axis_a = parent
        point_b, rotation_b, axis_b = child
        delta = point_b - point_a
        if mate.kind == "coincident":
            parent_def = definitions[instances[mate.parent_instance_id].definition_id]
            child_def = definitions[instances[mate.child_instance_id].definition_id]
            datum_a = next(item for item in parent_def.datums if item.datum_id == mate.parent_datum_id)
            datum_b = next(item for item in child_def.datums if item.datum_id == mate.child_datum_id)
            if datum_a.kind == datum_b.kind == "plane":
                tangent_a, tangent_b = _tangents(axis_a)
                return np.asarray([np.dot(delta, axis_a) / 1000.0,
                                   np.dot(axis_b, tangent_a), np.dot(axis_b, tangent_b)])
            if "plane" in (datum_a.kind, datum_b.kind):
                return np.asarray([np.dot(delta, axis_a if datum_a.kind == "plane" else axis_b) / 1000.0])
            position = delta / 1000.0
            if datum_a.kind == datum_b.kind == "frame":
                return np.concatenate((position, (rotation_a.inv() * rotation_b).as_rotvec()))
            return position
        if mate.kind == "coaxial":
            tangent_a, tangent_b = _tangents(axis_a)
            return np.asarray([np.dot(axis_b, tangent_a), np.dot(axis_b, tangent_b),
                               np.dot(delta, tangent_a) / 1000.0, np.dot(delta, tangent_b) / 1000.0])
        if mate.kind == "distance":
            return np.asarray([(np.linalg.norm(delta) - mate.value) / 1000.0])
        angle = math.atan2(float(np.linalg.norm(np.cross(axis_a, axis_b))),
                           float(np.clip(np.dot(axis_a, axis_b), -1.0, 1.0)))
        return np.asarray([angle - math.radians(mate.value)])

    def residual_vector(values):
        poses = world_poses(values)
        return np.concatenate([residual_for(mate, poses) for mate in mates])

    if free_ids:
        result = least_squares(residual_vector, x0, method="trf", x_scale="jac", max_nfev=300,
                               ftol=1e-12, xtol=1e-12, gtol=1e-12)
        solved_values = result.x
        singular_values = np.linalg.svd(result.jac, compute_uv=False)
        rank = int(np.linalg.matrix_rank(result.jac, tol=(singular_values[0] * 1e-7 if len(singular_values) else 1e-9)))
        optimizer_ok = bool(result.success)
    else:
        solved_values, rank, optimizer_ok = x0, 0, True

    pose_map = world_poses(solved_values)
    residuals, max_position, max_angle = [], 0.0, 0.0
    for mate in mates:
        parent, child = mate_frames(mate, pose_map)
        point_a, rotation_a, axis_a = parent
        point_b, rotation_b, axis_b = child
        delta = point_b - point_a
        position_error = angle_error = None
        if mate.kind == "coincident":
            parent_def = definitions[instances[mate.parent_instance_id].definition_id]
            child_def = definitions[instances[mate.child_instance_id].definition_id]
            datum_a = next(item for item in parent_def.datums if item.datum_id == mate.parent_datum_id)
            datum_b = next(item for item in child_def.datums if item.datum_id == mate.child_datum_id)
            if datum_a.kind == datum_b.kind == "plane":
                position_error = abs(float(np.dot(delta, axis_a)))
                angle_error = math.degrees(math.acos(float(np.clip(abs(np.dot(axis_a, axis_b)), -1.0, 1.0))))
            elif "plane" in (datum_a.kind, datum_b.kind):
                plane_axis = axis_a if datum_a.kind == "plane" else axis_b
                position_error = abs(float(np.dot(delta, plane_axis)))
            else:
                position_error = float(np.linalg.norm(delta))
                if datum_a.kind == datum_b.kind == "frame":
                    angle_error = math.degrees(float((rotation_a.inv() * rotation_b).magnitude()))
        elif mate.kind == "coaxial":
            position_error = float(np.linalg.norm(delta - axis_a * np.dot(delta, axis_a)))
            angle_error = math.degrees(math.acos(float(np.clip(abs(np.dot(axis_a, axis_b)), -1.0, 1.0))))
        elif mate.kind == "distance":
            position_error = abs(float(np.linalg.norm(delta)) - mate.value)
        else:
            actual = math.degrees(math.acos(float(np.clip(np.dot(axis_a, axis_b), -1.0, 1.0))))
            angle_error = abs(actual - mate.value)
        max_position = max(max_position, position_error or 0.0)
        max_angle = max(max_angle, angle_error or 0.0)
        residuals.append({"mate_id": mate.mate_id, "position_error_mm": position_error,
                          "angle_error_degrees": angle_error})

    degrees = max(0, len(x0) - rank)
    residual_bad = max_position > 1e-4 or max_angle > 1e-4
    row_count = len(residual_vector(solved_values))
    redundant = row_count > rank
    if residual_bad or not optimizer_ok:
        status = "conflict"
        diagnostics = ["配合残差未达到精度要求；未更改任何零件位姿"]
    elif redundant:
        status = "overconstrained"
        diagnostics = ["配合方程含冗余约束；未更改任何零件位姿"]
    elif degrees:
        status = "underconstrained"
        diagnostics = [f"仍有 {degrees} 个自由度；未更改任何零件位姿"]
    else:
        status = "solved"
        diagnostics = ["配合残差与局部自由度检查通过，写回非锁定实例位姿"]
    report = {
        "status": status, "source_version": project.current_version,
        "design_version": project.current_version, "locked_instance_ids": sorted(locked_instance_ids),
        "degrees_of_freedom": degrees, "maximum_position_error_mm": max_position,
        "maximum_angle_error_degrees": max_angle, "residuals": residuals, "diagnostics": diagnostics,
    }
    poses = {}
    if status == "solved":
        poses = {instance_id: {"translation_mm": translation.tolist(),
                              "rotation_xyzw": rotation.as_quat().tolist()}
                 for instance_id, (translation, rotation) in local_poses(solved_values).items()
                 if instance_id in free_ids}
    return {"poses": poses, "report": report}


def _report(project, locked_instance_ids, status, degrees, residuals, diagnostics):
    return {"status": status, "source_version": project.current_version,
            "design_version": project.current_version, "locked_instance_ids": sorted(locked_instance_ids),
            "degrees_of_freedom": degrees, "maximum_position_error_mm": 0,
            "maximum_angle_error_degrees": 0, "residuals": residuals, "diagnostics": diagnostics}

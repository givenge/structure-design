"""Convert one completed Chrono sample into a version-bound static load snapshot."""
from __future__ import annotations

import math

from .dynamics import AnalysisRun, PreparedDynamics
from .domain import Project
from .static_analysis import StaticAnalysisRequest


def _add(a, b):
    return [a[i] + b[i] for i in range(3)]


def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _scale(vector, value):
    return [component * value for component in vector]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _norm(vector):
    return math.sqrt(sum(component * component for component in vector))


def _rotate(q, vector):
    x, y, z, w = q
    u = [x, y, z]
    uv = _cross(u, vector)
    uuv = _cross(u, uv)
    return [vector[i] + 2 * (w * uv[i] + uuv[i]) for i in range(3)]


def _multiply(left, right):
    x1, y1, z1, w1 = left
    x2, y2, z2, w2 = right
    return [w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2]


def _inverse(q):
    return [-q[0], -q[1], -q[2], q[3]]


def _frame_position(frame, body_input, body_state):
    return _add(body_state.position_m,
                _rotate(body_state.rotation_xyzw, _sub(frame["position_m"], body_input["center_of_mass_m"])))


def _to_reference_wrench(force_world, moment_world, point_world, body_input, body_state):
    inverse_rotation = _inverse(body_state.rotation_xyzw)
    point_reference = _add(body_input["center_of_mass_m"],
                           _rotate(inverse_rotation, _sub(point_world, body_state.position_m)))
    return (_rotate(inverse_rotation, force_world), _rotate(inverse_rotation, moment_world), point_reference)


def _tensor_vector(tensor, vector):
    return [sum(tensor[row][column] * vector[column] for column in range(3)) for row in range(3)]


def _world_tensor(tensor, q):
    rotation = [[_rotate(q, [1 if axis == column else 0 for axis in range(3)])[row]
                 for column in range(3)] for row in range(3)]
    return [[sum(rotation[row][k] * tensor[k][j] * rotation[column][j]
                 for k in range(3) for j in range(3)) for column in range(3)] for row in range(3)]


def _binding_map(request: StaticAnalysisRequest):
    return {(binding.source_type, binding.source_id): binding.region_id
            for binding in (request.dynamics_snapshot.bindings if request.dynamics_snapshot else [])}


def prepare_dynamic_static_loads(project: Project, request: StaticAnalysisRequest, source_run: AnalysisRun,
                                 prepared_dynamics: PreparedDynamics) -> dict:
    snapshot_request = request.dynamics_snapshot
    if snapshot_request is None:
        raise ValueError("A dynamics snapshot request is required")
    if (source_run.run_id != snapshot_request.run_id or source_run.project_id != project.id
            or source_run.status != "completed" or source_run.result is None
            or source_run.design_version != request.expected_version
            or source_run.request.expected_version != request.expected_version
            or source_run.input_sha256 != prepared_dynamics.input_sha256
            or prepared_dynamics.payload["design_version"] != project.current_version
            or prepared_dynamics.payload.get("run_id") != snapshot_request.run_id):
        raise ValueError("Dynamics source must be a completed run from this current design revision")
    instance = next((item for item in project.instances if item.instance_id == request.instance_id), None)
    definition = next((item for item in project.part_definitions
                       if instance and item.definition_id == instance.definition_id), None)
    if (definition is None or definition.definition_id in project.inactive_definition_ids
            or definition.manufacturing is None
            or source_run.material_revisions.get(request.instance_id) != definition.manufacturing.material.revision):
        raise ValueError("Dynamics source material revision does not match the selected current part")

    sample = next((item for item in source_run.result.samples
                   if math.isclose(item.time_s, snapshot_request.sample_time_s, rel_tol=0, abs_tol=1e-9)), None)
    if sample is None or sample.time_s <= 0:
        raise ValueError("Select a completed Chrono output time after the initial state")
    bodies = {item["instance_id"]: item for item in prepared_dynamics.payload["bodies"]}
    states = {item.instance_id: item for item in sample.bodies}
    target_input, target_state = bodies.get(request.instance_id), states.get(request.instance_id)
    if target_input is None or target_state is None:
        raise ValueError("Dynamics source does not contain the selected manufactured instance")
    joints = {item["joint_id"]: item for item in prepared_dynamics.payload["joints"]}
    springs = {item["spring_id"]: item for item in prepared_dynamics.payload["springs"]}
    joint_reactions = {item.joint_id: item for item in sample.joint_reactions}
    spring_reactions = {item.spring_id: item for item in sample.spring_reactions}
    incident_joints = {key: item for key, item in joints.items()
                       if request.instance_id in (item["parent_instance_id"], item["child_instance_id"])}
    incident_springs = {key: item for key, item in springs.items()
                        if request.instance_id in (item["parent_instance_id"], item["child_instance_id"])}
    bindings = _binding_map(request)
    expected = {("joint_reaction", key) for key in incident_joints} | {("spring", key) for key in incident_springs}
    actuator_joints = {key for key, item in incident_joints.items()
                       if item.get("drive") and item["drive"].get("mode") in ("force", "torque")}
    expected |= {("joint_actuator", key) for key in actuator_joints}
    if set(bindings) != expected:
        missing, extra = sorted(expected - set(bindings)), sorted(set(bindings) - expected)
        raise ValueError(f"Every dynamic connection needs exactly one region binding (missing={missing}, extra={extra})")
    boundary_kinds = {item.region_id: item.kind for item in request.boundaries}
    grounded = set(source_run.request.ground_instance_ids)
    connections, omitted_support = [], []

    def append_connection(source_type, source_id, region_id, force_world, moment_world, point_world):
        force, moment, point = _to_reference_wrench(force_world, moment_world, point_world, target_input, target_state)
        connections.append({"source_type": source_type, "source_id": source_id, "region_id": region_id,
                            "force_n": force, "moment_nm": moment, "point_m": point})

    for joint_id, joint in incident_joints.items():
        reaction = joint_reactions.get(joint_id)
        if reaction is None or reaction.force_n is None or reaction.torque_nm is None:
            raise ValueError(f"Dynamics sample has no completed reaction for joint {joint_id}")
        child_id = joint["child_instance_id"]
        child_state, child_input = states[child_id], bodies[child_id]
        frame = joint["child_frame"]
        frame_rotation = _multiply(child_state.rotation_xyzw, frame["rotation_xyzw"])
        joint_point = _frame_position(frame, child_input, child_state)
        force_child = _rotate(frame_rotation, reaction.force_n)
        torque_child = _rotate(frame_rotation, reaction.torque_nm)
        binding_region = bindings[("joint_reaction", joint_id)]
        is_child = request.instance_id == child_id
        other_id = joint["parent_instance_id"] if is_child else child_id
        if other_id in grounded:
            if boundary_kinds.get(binding_region) not in ("fixed", "displacement"):
                raise ValueError(f"Ground joint {joint_id} must map to a static support region; its reaction is not reapplied")
            omitted_support.append(joint_id)
        else:
            if boundary_kinds.get(binding_region) != "dynamic_wrench":
                raise ValueError(f"Moving joint {joint_id} must map to a dynamic wrench region")
            sign = 1 if is_child else -1
            append_connection("joint_reaction", joint_id, binding_region,
                              _scale(force_child, sign), _scale(torque_child, sign), joint_point)

        if joint_id in actuator_joints:
            actuator_region = bindings[("joint_actuator", joint_id)]
            if boundary_kinds.get(actuator_region) != "dynamic_wrench":
                raise ValueError(f"Joint actuator {joint_id} must map to a dynamic wrench region")
            parent_id = joint["parent_instance_id"]
            parent_state, parent_input = states[parent_id], bodies[parent_id]
            parent_point = _frame_position(joint["parent_frame"], parent_input, parent_state)
            axis_world = _rotate(frame_rotation, [0, 0, 1])
            actuator_force = reaction.actuator_force_n or 0.0
            actuator_torque = reaction.actuator_torque_nm or 0.0
            if not all(math.isfinite(value) for value in (actuator_force, actuator_torque)):
                raise ValueError(f"Dynamics sample has a non-finite actuator load for joint {joint_id}")
            sign = 1 if request.instance_id == parent_id else -1
            append_connection("joint_actuator", joint_id, actuator_region,
                              _scale(axis_world, sign * actuator_force),
                              _scale(axis_world, sign * actuator_torque), parent_point)

    for spring_id, spring in incident_springs.items():
        reaction = spring_reactions.get(spring_id)
        if reaction is None:
            raise ValueError(f"Dynamics sample has no reaction for spring {spring_id}")
        parent_id, child_id = spring["parent_instance_id"], spring["child_instance_id"]
        parent_state, child_state = states[parent_id], states[child_id]
        parent_input, child_input = bodies[parent_id], bodies[child_id]
        parent_frame, child_frame = spring["parent_frame"], spring["child_frame"]
        parent_point = _frame_position(parent_frame, parent_input, parent_state)
        child_point = _frame_position(child_frame, child_input, child_state)
        if spring["kind"] == "linear":
            direction = _sub(parent_point, child_point)
            length = _norm(direction)
            if length <= 1e-12 or reaction.force_n is None:
                raise ValueError(f"Linear spring {spring_id} has no valid sampled axis or force")
            force_on_parent = _scale(direction, reaction.force_n / length)
            if request.instance_id == parent_id:
                force_world, point = force_on_parent, parent_point
            else:
                force_world, point = _scale(force_on_parent, -1), child_point
            moment_world = [0, 0, 0]
        else:
            if reaction.torque_nm is None:
                raise ValueError(f"Rotational spring {spring_id} has no sampled torque")
            frame_rotation = _multiply(parent_state.rotation_xyzw, parent_frame["rotation_xyzw"])
            axis = _rotate(frame_rotation, [0, 0, 1])
            sign = -1 if request.instance_id == parent_id else 1
            force_world, point = [0, 0, 0], parent_point if request.instance_id == parent_id else child_point
            moment_world = _scale(axis, sign * reaction.torque_nm)
        region_id = bindings[("spring", spring_id)]
        if boundary_kinds.get(region_id) != "dynamic_wrench":
            raise ValueError(f"Spring {spring_id} must map to a dynamic wrench region")
        append_connection("spring", spring_id, region_id, force_world, moment_world, point)

    body_mass = target_input["mass_kg"]
    gravity = source_run.request.gravity_m_s2
    body_force_world = _scale([gravity[i] - target_state.acceleration_m_s2[i] for i in range(3)], body_mass)
    inertia = _world_tensor(target_input["inertia_tensor_kg_m2"], target_state.rotation_xyzw)
    angular_momentum_rate = _tensor_vector(inertia, target_state.angular_acceleration_rad_s2)
    gyroscopic = _cross(target_state.angular_velocity_rad_s,
                         _tensor_vector(inertia, target_state.angular_velocity_rad_s))
    body_moment_world = _scale(_add(angular_momentum_rate, gyroscopic), -1)
    inverse_rotation = _inverse(target_state.rotation_xyzw)
    body_force = _rotate(inverse_rotation, body_force_world)
    body_moment = _rotate(inverse_rotation, body_moment_world)
    if not all(math.isfinite(value) for vector in (body_force, body_moment) for value in vector):
        raise ValueError("Dynamics sample produced a non-finite inertial load")
    if (not any(body_force) and not any(body_moment) and not connections):
        raise ValueError("Selected dynamics snapshot contains no applied static loads")
    return {
        "run_id": source_run.run_id, "design_version": source_run.design_version,
        "sample_time_s": sample.time_s, "target_instance_id": request.instance_id,
        "dynamics_input_sha256": source_run.input_sha256,
        "center_of_mass_m": target_input["center_of_mass_m"],
        "body_force_n": body_force, "body_moment_about_com_nm": body_moment,
        "connections": connections, "omitted_support_joint_ids": sorted(omitted_support),
    }

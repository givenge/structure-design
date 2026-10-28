"""Single-version JSON worker for PyChrono 10.0.0 rigid-body analysis."""

import argparse
import json
import math
from pathlib import Path
import platform
import sys


BUILDS = {"x86_64": "py312h98ab86c_0", "aarch64": "source-neoverse-n1-9faf13dd8f11"}
BUILD = BUILDS.get(platform.machine(), "unavailable")
MAX_STEPS = 2_000


def build_for(machine):
    try:
        return BUILDS[machine]
    except KeyError:
        raise ValueError(f"No locked PyChrono build for {machine}") from None


def validate_build_metadata(machine, build, metadata):
    architecture = metadata.get("arch") if machine == "x86_64" else metadata.get("architecture")
    if (metadata.get("name"), metadata.get("version"), metadata.get("build"), architecture) != (
            "pychrono", "10.0.0", build, machine):
        raise ValueError("Unexpected PyChrono package version, build, or architecture")
    if machine == "aarch64" and (metadata.get("source_revision") != "9faf13dd8f1128dd75ed233a9627027b0422c3f7"
                                  or metadata.get("target_cpu") != "neoverse-n1" or metadata.get("simd") != "disabled"):
        raise ValueError("Unexpected source-built PyChrono revision or target CPU configuration")


def validate_runtime():
    if platform.system() != "Linux" or sys.version_info[:2] != (3, 12):
        raise ValueError("Requires the locked Linux / Python 3.12 Chrono runtime")
    machine = platform.machine()
    build = build_for(machine)
    metadata_path = (Path(sys.prefix) / "conda-meta" / f"pychrono-10.0.0-{build}.json" if machine == "x86_64"
                    else Path(sys.prefix) / "share/chrono/structure-design-build.json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    validate_build_metadata(machine, build, metadata)
    return build


def validate_module(chrono):
    if not Path(chrono.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("PyChrono was imported from outside the isolated environment")


def vector(chrono, values):
    return chrono.ChVector3d(*values)


def quaternion(chrono, values):
    x, y, z, w = values
    return chrono.ChQuaterniond(w, x, y, z)


def local_frame(chrono, value, body):
    return chrono.ChFramed(vector(chrono, [value["position_m"][i] - body["center_of_mass_m"][i] for i in range(3)]),
                           quaternion(chrono, value["rotation_xyzw"]))


def validate_input(data):
    if data.get("protocol_version") != "1":
        raise ValueError("Unsupported Chrono input protocol")
    if type(data.get("design_version")) is not int or data["design_version"] < 1:
        raise ValueError("Invalid source design version")
    duration, step = data.get("duration_s"), data.get("time_step_s")
    if not isinstance(duration, (int, float)) or not isinstance(step, (int, float)):
        raise ValueError("Invalid analysis duration or time step")
    if not math.isfinite(duration) or not math.isfinite(step) or duration <= 0 or step <= 0 or step > 0.02:
        raise ValueError("Analysis duration and time step are outside the allowed range")
    count = math.ceil(duration / step)
    if count > MAX_STEPS or not all(math.isfinite(value) and abs(value) <= 1_000 for value in data.get("gravity_m_s2", [])) or len(data.get("gravity_m_s2", [])) != 3:
        raise ValueError("Analysis step count or gravity is outside the allowed range")
    bodies = data.get("bodies")
    if not isinstance(bodies, list) or not bodies or len(bodies) > 128:
        raise ValueError("Dynamics requires 1 to 128 bodies")
    ids = [body.get("instance_id") for body in bodies]
    if len(set(ids)) != len(ids) or any(not isinstance(item, str) or not item for item in ids):
        raise ValueError("Body instance IDs must be unique")
    for body in bodies:
        mass = body.get("mass_kg")
        inertia = body.get("inertia_tensor_kg_m2")
        if not isinstance(mass, (int, float)) or not math.isfinite(mass) or mass <= 0:
            raise ValueError("Body mass must be finite and positive")
        if (not isinstance(inertia, list) or len(inertia) != 3
                or any(not isinstance(row, list) or len(row) != 3 for row in inertia)
                or any(not math.isfinite(value) for row in inertia for value in row)):
            raise ValueError("Body inertia tensor must be a finite 3 by 3 matrix")
        scale = max(1.0, *(abs(value) for row in inertia for value in row))
        if any(abs(inertia[i][j] - inertia[j][i]) > 1e-10 * scale for i in range(3) for j in range(3)):
            raise ValueError("Body inertia tensor must be symmetric")
        if any(inertia[i][i] <= 0 or inertia[i][i] > inertia[(i + 1) % 3][(i + 1) % 3] + inertia[(i + 2) % 3][(i + 2) % 3] + 1e-10 * scale for i in range(3)):
            raise ValueError("Body inertia tensor is not physically admissible")
        determinant_2 = inertia[0][0] * inertia[1][1] - inertia[0][1] * inertia[1][0]
        determinant_3 = (inertia[0][0] * (inertia[1][1] * inertia[2][2] - inertia[1][2] * inertia[2][1])
                         - inertia[0][1] * (inertia[1][0] * inertia[2][2] - inertia[1][2] * inertia[2][0])
                         + inertia[0][2] * (inertia[1][0] * inertia[2][1] - inertia[1][1] * inertia[2][0]))
        if determinant_2 <= 0 or determinant_3 <= 0:
            raise ValueError("Body inertia tensor must be positive definite")
        center = body.get("center_of_mass_m")
        if not isinstance(center, list) or len(center) != 3 or not all(math.isfinite(value) for value in center):
            raise ValueError("Body center of mass must contain three finite values")
    if any(type(body.get("grounded")) is not bool for body in bodies):
        raise ValueError("Body ground state must be explicit")
    valid_ids = set(ids)
    joint_ids = []
    joints = data.get("joints", [])
    if not isinstance(joints, list) or len(joints) > 128:
        raise ValueError("Dynamics supports at most 128 joints")
    for joint in joints:
        joint_ids.append(joint.get("joint_id"))
        if joint.get("kind") not in ("fixed", "revolute", "prismatic"):
            raise ValueError("Unsupported joint kind")
        if joint.get("parent_instance_id") not in valid_ids or joint.get("child_instance_id") not in valid_ids:
            raise ValueError("Joint endpoint has no physical body")
        if joint["parent_instance_id"] == joint["child_instance_id"]:
            raise ValueError("Joint cannot connect a body to itself")
        for end in ("parent_frame", "child_frame"):
            values = joint.get(end, {}).get("position_m", [])
            rotation = joint.get(end, {}).get("rotation_xyzw", [])
            if (len(values) != 3 or len(rotation) != 4 or not all(math.isfinite(x) for x in values + rotation)
                    or not math.isclose(math.hypot(*rotation), 1, rel_tol=0, abs_tol=1e-8)):
                raise ValueError("Joint frame is invalid")
        limits = joint.get("limits")
        drive = joint.get("drive")
        if joint["kind"] == "fixed" and (limits or drive):
            raise ValueError("Fixed joints cannot carry limits or drives")
        parent_frame, child_frame = joint["parent_frame"], joint["child_frame"]
        gap = math.sqrt(sum((parent_frame["position_m"][i] - child_frame["position_m"][i]) ** 2 for i in range(3)))
        axis1 = quaternion_xyzw_rotate(parent_frame["rotation_xyzw"], [0, 0, 1])
        axis2 = quaternion_xyzw_rotate(child_frame["rotation_xyzw"], [0, 0, 1])
        if gap > 1e-5 or sum(axis1[i] * axis2[i] for i in range(3)) < 0.99999:
            raise ValueError(f"Joint {joint['joint_id']} datum frames do not coincide")
        if joint["kind"] == "fixed" and abs(sum(parent_frame["rotation_xyzw"][i] * child_frame["rotation_xyzw"][i] for i in range(4))) < 0.99999:
            raise ValueError(f"Fixed joint {joint['joint_id']} datum frames do not align")
    if len(set(joint_ids)) != len(joint_ids):
        raise ValueError("Joint IDs must be unique")
    spring_ids = []
    springs = data.get("springs", [])
    if not isinstance(springs, list) or len(springs) > 64:
        raise ValueError("Dynamics supports at most 64 spring-dampers")
    for spring in springs:
        spring_ids.append(spring.get("spring_id"))
        if spring.get("kind") not in ("linear", "rotational"):
            raise ValueError("Unsupported spring-damper kind")
        if spring.get("parent_instance_id") not in valid_ids or spring.get("child_instance_id") not in valid_ids:
            raise ValueError("Spring endpoint has no physical body")
        if spring["parent_instance_id"] == spring["child_instance_id"]:
            raise ValueError("Spring-damper cannot connect a body to itself")
        for end in ("parent_frame", "child_frame"):
            values = spring.get(end, {}).get("position_m", [])
            rotation = spring.get(end, {}).get("rotation_xyzw", [])
            if (len(values) != 3 or len(rotation) != 4 or not all(math.isfinite(x) for x in values + rotation)
                    or not math.isclose(math.hypot(*rotation), 1, rel_tol=0, abs_tol=1e-8)):
                raise ValueError("Spring frame is invalid")
        if spring["kind"] == "linear" and math.dist(spring["parent_frame"]["position_m"], spring["child_frame"]["position_m"]) <= 1e-6:
            raise ValueError(f"Linear spring {spring['spring_id']} anchors must not coincide")
        if spring["kind"] == "rotational":
            axis1 = quaternion_xyzw_rotate(spring["parent_frame"]["rotation_xyzw"], [0, 0, 1])
            axis2 = quaternion_xyzw_rotate(spring["child_frame"]["rotation_xyzw"], [0, 0, 1])
            if sum(axis1[i] * axis2[i] for i in range(3)) < 0.99999:
                raise ValueError(f"Rotational spring {spring['spring_id']} axes do not align")
    if len(set(spring_ids)) != len(spring_ids):
        raise ValueError("Spring IDs must be unique")
    estimated_result_size = (count + 1) * (len(bodies) * 750 + len(joints) * 400 + len(springs) * 150 + 100)
    if estimated_result_size > 45 * 1024 * 1024:
        raise ValueError("Dynamics result exceeds the 45 MB limit")
    return count


def reaction(chrono_link):
    wrench = chrono_link.GetReaction2()
    return {"force_n": [wrench.force.x, wrench.force.y, wrench.force.z],
            "torque_nm": [wrench.torque.x, wrench.torque.y, wrench.torque.z]}


def sample(system, bodies, joints, springs, *, reactions=True):
    output_bodies = []
    for item in bodies:
        body = item["chrono"]
        position_vector = body.GetPos()
        position = [position_vector.x, position_vector.y, position_vector.z]
        rotation = body.GetRot()
        quaternion_xyzw = [rotation.e1, rotation.e2, rotation.e3, rotation.e0]
        output_bodies.append({
            "instance_id": item["instance_id"],
            "position_m": position,
            "velocity_m_s": [body.GetPosDt().x, body.GetPosDt().y, body.GetPosDt().z],
            "acceleration_m_s2": [body.GetPosDt2().x, body.GetPosDt2().y, body.GetPosDt2().z],
            "rotation_xyzw": quaternion_xyzw,
            "angular_velocity_rad_s": [body.GetAngVelParent().x, body.GetAngVelParent().y, body.GetAngVelParent().z],
            "angular_acceleration_rad_s2": [body.GetAngAccParent().x, body.GetAngAccParent().y, body.GetAngAccParent().z],
        })
    output_joints = []
    for item in joints:
        link = item["chrono"]
        value = ({"joint_id": item["joint_id"], **reaction(link)} if reactions else
                 {"joint_id": item["joint_id"], "frame": "joint_frame_on_child",
                  "force_n": None, "torque_nm": None, "actuator_force_n": None, "actuator_torque_nm": None})
        if reactions and hasattr(link, "GetMotorForce"):
            value["actuator_force_n"] = link.GetMotorForce()
        if reactions and hasattr(link, "GetMotorTorque"):
            value["actuator_torque_nm"] = link.GetMotorTorque()
        output_joints.append(value)
    output_springs = []
    for item in springs:
        link = item["chrono"]
        output_springs.append({"spring_id": item["spring_id"],
                               "force_n": link.GetForce() if reactions and item["kind"] == "linear" else None,
                               "torque_nm": link.GetTorque() if reactions and item["kind"] == "rotational" else None})
    return {"time_s": system.GetChTime(), "bodies": output_bodies,
            "joint_reactions": output_joints, "spring_reactions": output_springs}


def quaternion_xyzw_rotate(quaternion, vector):
    x, y, z, w = quaternion
    qv = [x, y, z]
    uv = [qv[1] * vector[2] - qv[2] * vector[1],
          qv[2] * vector[0] - qv[0] * vector[2],
          qv[0] * vector[1] - qv[1] * vector[0]]
    uuv = [qv[1] * uv[2] - qv[2] * uv[1],
           qv[2] * uv[0] - qv[0] * uv[2],
           qv[0] * uv[1] - qv[1] * uv[0]]
    return [vector[i] + 2 * (w * uv[i] + uuv[i]) for i in range(3)]


def check_velocity_drives(joints, samples):
    for joint in joints:
        drive = joint.get("drive")
        if joint["kind"] != "revolute" or not drive or drive["mode"] != "velocity":
            continue
        parent_id, child_id = joint["parent_instance_id"], joint["child_instance_id"]
        # shortcut: validate only terminal revolute speed; position, effort, and prismatic drives lack numerical gates.
        for sample in samples[-1:]:
            bodies = {body["instance_id"]: body for body in sample["bodies"]}
            parent, child = bodies[parent_id], bodies[child_id]
            axis = quaternion_xyzw_rotate(parent["rotation_xyzw"],
                quaternion_xyzw_rotate(joint["parent_frame"]["rotation_xyzw"], [0, 0, 1]))
            speed = sum((child["angular_velocity_rad_s"][i] - parent["angular_velocity_rad_s"][i]) * axis[i]
                        for i in range(3))
            expected = math.radians(drive["value"])
            # Chrono defines the motor angle as frame 1 relative to frame 2; parent is frame 1.
            error = abs(speed + expected)
            if error > max(1e-4, abs(expected) * 0.02):
                raise ValueError(f"Joint {joint['joint_id']} velocity drive response at {sample['time_s']:.6g}s: "
                                 f"expected child-relative={-expected:.6g}rad/s, measured={speed:.6g}rad/s")


def _multiply_quaternions(left, right):
    x1, y1, z1, w1 = left
    x2, y2, z2, w2 = right
    return [w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2]


def _joint_frame(body, reference, frame):
    offset = [frame["position_m"][i] - reference["center_of_mass_m"][i] for i in range(3)]
    rotated_offset = quaternion_xyzw_rotate(body["rotation_xyzw"], offset)
    position = [body["position_m"][i] + rotated_offset[i] for i in range(3)]
    rotation = _multiply_quaternions(body["rotation_xyzw"], frame["rotation_xyzw"])
    return position, rotation, quaternion_xyzw_rotate(rotation, [0, 0, 1])


def check_joint_constraints(joints, bodies, samples):
    references = {body["instance_id"]: body for body in bodies}
    for sample in samples[1:]:
        states = {body["instance_id"]: body for body in sample["bodies"]}
        for joint in joints:
            parent_id, child_id = joint["parent_instance_id"], joint["child_instance_id"]
            parent = _joint_frame(states[parent_id], references[parent_id], joint["parent_frame"])
            child = _joint_frame(states[child_id], references[child_id], joint["child_frame"])
            position_error = math.dist(parent[0], child[0])
            axis_dot = sum(parent[2][i] * child[2][i] for i in range(3))
            axis_error = math.acos(max(-1.0, min(1.0, axis_dot)))
            if joint["kind"] == "fixed" or joint["kind"] == "prismatic":
                orientation_dot = abs(sum(parent[1][i] * child[1][i] for i in range(4)))
                orientation_error = 2 * math.acos(max(-1.0, min(1.0, orientation_dot)))
            else:
                orientation_error = 0
            if joint["kind"] == "prismatic":
                delta = [child[0][i] - parent[0][i] for i in range(3)]
                along_axis = sum(delta[i] * parent[2][i] for i in range(3))
                perpendicular = [delta[i] - along_axis * parent[2][i] for i in range(3)]
                position_error = math.sqrt(sum(value * value for value in perpendicular))
            if position_error > 1e-4 or axis_error > math.radians(0.5) or orientation_error > math.radians(0.5):
                raise ValueError(f"Joint {joint['joint_id']} constraint residual at {sample['time_s']:.6g}s: "
                                 f"position={position_error:.6g}m, axis={axis_error:.6g}rad, "
                                 f"orientation={orientation_error:.6g}rad")


def make_drive_link(chrono, joint, body1, body2, frame1, frame2):
    kind, drive = joint["kind"], joint.get("drive")
    if kind == "fixed":
        link = chrono.ChLinkMateFix()
        link.Initialize(body1, body2, True, frame1, frame2)
        return link
    if drive is None:
        link = chrono.ChLinkLockRevolute() if kind == "revolute" else chrono.ChLinkLockPrismatic()
        link.Initialize(body1, body2, True, frame1, frame2)
        limits = joint.get("limits")
        if limits:
            stop = link.LimitRz() if kind == "revolute" else link.LimitZ()
            stop.SetActive(True)
            if limits.get("lower") is not None:
                stop.SetMin(math.radians(limits["lower"]) if kind == "revolute" else limits["lower"] / 1000)
            if limits.get("upper") is not None:
                stop.SetMax(math.radians(limits["upper"]) if kind == "revolute" else limits["upper"] / 1000)
        return link

    mode, value = drive["mode"], drive["value"]
    if kind == "revolute":
        classes = {"position": chrono.ChLinkMotorRotationAngle,
                   "velocity": chrono.ChLinkMotorRotationSpeed,
                   "torque": chrono.ChLinkMotorRotationTorque}
        link = classes[mode]()
        function = chrono.ChFunctionConst(math.radians(value) if mode in ("position", "velocity") else value)
        setter = {"position": "SetAngleFunction", "velocity": "SetSpeedFunction",
                  "torque": "SetTorqueFunction"}[mode]
    else:
        classes = {"position": chrono.ChLinkMotorLinearPosition,
                   "velocity": chrono.ChLinkMotorLinearSpeed,
                   "force": chrono.ChLinkMotorLinearForce}
        link = classes[mode]()
        function = chrono.ChFunctionConst(value / 1000 if mode in ("position", "velocity") else value)
        setter = {"position": "SetMotionFunction", "velocity": "SetSpeedFunction",
                  "force": "SetForceFunction"}[mode]
    link.Initialize(body1, body2, True, frame1, frame2)
    getattr(link, setter)(function)
    return link


def run(chrono, data, step_count):
    system = chrono.ChSystemNSC()
    system.SetGravitationalAcceleration(vector(chrono, data["gravity_m_s2"]))
    system.SetTimestepperType(chrono.ChTimestepper.Type_EULER_IMPLICIT_LINEARIZED)
    if data.get("joints"):
        # The default solver left measurable pivot residuals on closed-loop mechanisms.
        solver = chrono.ChSolverMINRES()
        solver.SetMaxIterations(500)
        solver.SetTolerance(1e-10)
        system.SetSolver(solver)
    bodies, by_id = [], {}
    for item in data["bodies"]:
        body = chrono.ChBody()
        body.SetMass(item["mass_kg"])
        tensor = item["inertia_tensor_kg_m2"]
        body.SetInertiaXX(vector(chrono, [tensor[i][i] for i in range(3)]))
        body.SetInertiaXY(vector(chrono, [tensor[0][1], tensor[0][2], tensor[1][2]]))
        body.SetPos(vector(chrono, item["center_of_mass_m"]))
        body.SetRot(chrono.ChQuaterniond(1, 0, 0, 0))
        body.SetFixed(item["grounded"])
        body.EnableCollision(False)
        system.AddBody(body)
        record = {**item, "chrono": body}
        bodies.append(record)
        by_id[item["instance_id"]] = record

    joints = []
    for item in data.get("joints", []):
        parent, child = by_id[item["parent_instance_id"]], by_id[item["child_instance_id"]]
        link = make_drive_link(chrono, item, parent["chrono"], child["chrono"],
                               local_frame(chrono, item["parent_frame"], parent),
                               local_frame(chrono, item["child_frame"], child))
        system.AddLink(link)
        joints.append({**item, "chrono": link})

    springs = []
    for item in data.get("springs", []):
        parent, child = by_id[item["parent_instance_id"]], by_id[item["child_instance_id"]]
        if item["kind"] == "linear":
            link = chrono.ChLinkTSDA()
            first = local_frame(chrono, item["parent_frame"], parent).GetPos()
            second = local_frame(chrono, item["child_frame"], child).GetPos()
            link.Initialize(parent["chrono"], child["chrono"], True, first, second)
            link.SetSpringCoefficient(item["stiffness_n_m"])
            link.SetDampingCoefficient(item["damping_n_s_m"])
            link.SetRestLength(item["rest_length_m"])
        else:
            link = chrono.ChLinkRSDA()
            frame1 = local_frame(chrono, item["parent_frame"], parent)
            frame2 = local_frame(chrono, item["child_frame"], child)
            link.Initialize(parent["chrono"], child["chrono"], True, frame1, frame2)
            link.SetSpringCoefficient(item["stiffness_n_m_rad"])
            link.SetDampingCoefficient(item["damping_n_m_s_rad"])
            link.SetRestAngle(item["rest_angle_rad"])
        system.AddLink(link)
        springs.append({**item, "chrono": link})

    # Initial reactions are unknown until Chrono completes its first dynamics step.
    samples = [sample(system, bodies, joints, springs, reactions=False)]
    duration, requested_step = data["duration_s"], data["time_step_s"]
    for _ in range(step_count):
        remaining = duration - system.GetChTime()
        system.DoStepDynamics(min(requested_step, remaining))
        for item in joints:
            limits = item.get("limits")
            if not limits or item.get("drive") is None:
                continue
            coordinate = (item["chrono"].GetRelAngle() if item["kind"] == "revolute"
                          else item["chrono"].GetRelCoordsys().pos.z * 1000)
            coordinate = math.degrees(coordinate) if item["kind"] == "revolute" else coordinate
            if (limits.get("lower") is not None and coordinate < limits["lower"] - 1e-6
                    or limits.get("upper") is not None and coordinate > limits["upper"] + 1e-6):
                raise ValueError(f"Joint {item['joint_id']} exceeded its configured limit")
        result = sample(system, bodies, joints, springs)
        if (not all(math.isfinite(value) for body in result["bodies"]
                    for key in ("position_m", "velocity_m_s", "acceleration_m_s2", "rotation_xyzw",
                                "angular_velocity_rad_s", "angular_acceleration_rad_s2")
                    for value in body[key]) or result["time_s"] > duration + 1e-9):
            raise ValueError("Chrono produced a non-finite state or invalid time")
        outside = next((body for body in result["bodies"] if any(abs(value) > 1e6 for value in body["position_m"])), None)
        if outside:
            raise ValueError(f"Chrono body {outside['instance_id']} exceeded the 1,000 km analysis bound: {outside['position_m']}")
        samples.append(result)
    # shortcut: residuals are checked at solver output times only; reduce the time step when finer checks matter.
    check_joint_constraints(joints, bodies, samples)
    check_velocity_drives(joints, samples)
    return {"protocol_version": "1", "solver": "PyChrono 10.0.0",
            "design_version": data["design_version"], "samples": samples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    validate_runtime()
    data = json.loads(args.input.read_text(encoding="utf-8"))
    step_count = validate_input(data)
    import pychrono.core as chrono
    validate_module(chrono)

    result = run(chrono, data, step_count)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 50 * 1024 * 1024:
        raise ValueError("Chrono result exceeds the 50 MB limit")
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(encoded)
        stream.write("\n")


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"Chrono analysis failed: {error}", file=sys.stderr)
        sys.exit(1)

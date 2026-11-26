"""Check the frozen P8.5 physical pendulum using retained production-worker output."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import chrono_worker


LENGTH_M = 0.5
RADIUS_M = 0.005
DENSITY_KG_M3 = 7800.0
GRAVITY = 9.80665
INITIAL_ANGLE = math.radians(3)
DURATION_S = 1.0
MASS_KG = DENSITY_KG_M3 * math.pi * RADIUS_M**2 * LENGTH_M
TRANSVERSE_INERTIA = MASS_KG * (LENGTH_M**2 / 12 + RADIUS_M**2 / 4)
AXIAL_INERTIA = MASS_KG * RADIUS_M**2 / 2
OMEGA = math.sqrt(MASS_KG * GRAVITY * LENGTH_M / 2
                  / (TRANSVERSE_INERTIA + MASS_KG * (LENGTH_M / 2)**2))
PERIOD_S = 2 * math.pi / OMEGA
INITIAL_CENTER = [LENGTH_M / 2 * math.sin(INITIAL_ANGLE),
                  -LENGTH_M / 2 * math.cos(INITIAL_ANGLE), 0.0]
STATE_VECTORS = ("position_m", "velocity_m_s", "acceleration_m_s2",
                 "angular_velocity_rad_s", "angular_acceleration_rad_s2")


def _vector(value, count, name):
    if (not isinstance(value, list) or len(value) != count
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in value)):
        raise ValueError(f"{name} must contain {count} finite numbers")
    return value


def _close(value, expected, name, *, rel=1e-8, absolute=1e-12):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or not math.isclose(value, expected, rel_tol=rel, abs_tol=absolute)):
        raise ValueError(f"Frozen {name} differs: {value!r}, expected {expected!r}")


def check_run(data, result):
    if not isinstance(data, dict) or not isinstance(result, dict):
        raise ValueError("Frozen input and worker output must be JSON objects")
    count = chrono_worker.validate_input(data)
    if data["duration_s"] != DURATION_S or data["time_step_s"] not in (0.001, 0.0005):
        raise ValueError("The frozen duration and two time steps must be retained")
    for value, expected in zip(data["gravity_m_s2"], [0, -GRAVITY, 0]):
        _close(value, expected, "gravity")
    bodies = data["bodies"]
    grounds = [x for x in bodies if x["grounded"]]
    moving = [x for x in bodies if not x["grounded"]]
    if len(bodies) != 2 or len(grounds) != 1 or len(moving) != 1:
        raise ValueError("The specimen requires one physical ground and one moving rod")
    ground, rod = grounds[0], moving[0]
    _close(rod["mass_kg"], MASS_KG, "rod mass")
    for value, expected in zip(rod["center_of_mass_m"], INITIAL_CENTER):
        _close(value, expected, "initial center", rel=0, absolute=1e-9)
    axis = [math.sin(INITIAL_ANGLE), -math.cos(INITIAL_ANGLE), 0]
    for i in range(3):
        for j in range(3):
            expected = ((TRANSVERSE_INERTIA if i == j else 0)
                        + (AXIAL_INERTIA - TRANSVERSE_INERTIA) * axis[i] * axis[j])
            _close(rod["inertia_tensor_kg_m2"][i][j], expected, "rod world inertia")
    joints = data.get("joints", [])
    if (len(joints) != 1 or joints[0]["kind"] != "revolute" or data.get("springs") != []
            or joints[0]["parent_instance_id"] != ground["instance_id"]
            or joints[0]["child_instance_id"] != rod["instance_id"]
            or joints[0].get("drive") is not None or joints[0].get("limits") is not None):
        raise ValueError("The specimen requires one undriven, unlimited revolute joint")
    for name in ("parent_frame", "child_frame"):
        frame = joints[0][name]
        if math.hypot(*frame["position_m"]) > 1e-9:
            raise ValueError("The frozen pivot must remain at the world origin")
        normal = chrono_worker.quaternion_xyzw_rotate(frame["rotation_xyzw"], [0, 0, 1])
        if math.dist(normal, [0, 0, 1]) > 1e-9:
            raise ValueError("The frozen revolute axis must remain world +Z")

    if (result.get("protocol_version") != "1" or result.get("solver") != "PyChrono 10.0.0"
            or type(result.get("design_version")) is not int
            or result["design_version"] != data["design_version"]):
        raise ValueError("Worker protocol, solver, or design version differs from the frozen input")
    samples = result.get("samples")
    if not isinstance(samples, list) or len(samples) != count + 1:
        raise ValueError("The complete solver sampling grid is required")
    ids = {x["instance_id"] for x in bodies}
    angles, speeds = [], []
    max_angle_error = max_speed_error = 0.0
    for index, sample in enumerate(samples):
        time = sample.get("time_s")
        _close(time, min(index * data["time_step_s"], DURATION_S),
               "sampling time", rel=0, absolute=1e-9)
        states = sample.get("bodies", [])
        if len(states) != 2 or {x.get("instance_id") for x in states} != ids:
            raise ValueError("Every sample must contain the exact frozen body roster")
        for state in states:
            for name in STATE_VECTORS:
                _vector(state.get(name), 3, name)
            q = _vector(state.get("rotation_xyzw"), 4, "rotation_xyzw")
            if not math.isclose(math.hypot(*q), 1, rel_tol=0, abs_tol=1e-6):
                raise ValueError("Worker orientation must be a unit quaternion")
        state_by_id = {x["instance_id"]: x for x in states}
        fixed = state_by_id[ground["instance_id"]]
        if (math.dist(fixed["position_m"], ground["center_of_mass_m"]) > 1e-10
                or math.hypot(*fixed["rotation_xyzw"][:3]) > 1e-8
                or any(math.hypot(*fixed[name]) > 1e-10 for name in STATE_VECTORS[1:])):
            raise ValueError("The physical ground must remain fixed")
        state = state_by_id[rod["instance_id"]]
        if index == 0 and (math.dist(state["position_m"], INITIAL_CENTER) > 1e-9
                           or math.hypot(*state["rotation_xyzw"][:3]) > 1e-8
                           or math.hypot(*state["velocity_m_s"]) > 1e-10
                           or math.hypot(*state["angular_velocity_rad_s"]) > 1e-10):
            raise ValueError("The rod must start at the frozen pose with zero velocity")
        rotated_center = chrono_worker.quaternion_xyzw_rotate(state["rotation_xyzw"], INITIAL_CENTER)
        if math.dist(rotated_center, state["position_m"]) > 1e-4:
            raise ValueError("Incremental quaternion and observed center do not describe the same pivot")
        reactions = sample.get("joint_reactions", [])
        if (len(reactions) != 1 or reactions[0].get("joint_id") != joints[0]["joint_id"]
                or sample.get("spring_reactions") != []):
            raise ValueError("Every sample must contain the exact joint/spring roster")
        reaction = reactions[0]
        if reaction.get("frame", "joint_frame_on_child") != "joint_frame_on_child":
            raise ValueError("The joint reaction frame differs from the production protocol")
        for name in ("force_n", "torque_nm"):
            if index or reaction.get(name) is not None:
                _vector(reaction.get(name), 3, name)
        for name in ("actuator_force_n", "actuator_torque_nm"):
            if reaction.get(name) is not None:
                raise ValueError("An undriven joint cannot report an actuator load")
        angle = math.atan2(state["position_m"][0], -state["position_m"][1])
        speed = state["angular_velocity_rad_s"][2]
        max_angle_error = max(max_angle_error,
                              abs(angle - INITIAL_ANGLE * math.cos(OMEGA * time)) / INITIAL_ANGLE)
        max_speed_error = max(max_speed_error,
                              abs(speed + INITIAL_ANGLE * OMEGA * math.sin(OMEGA * time))
                              / (INITIAL_ANGLE * OMEGA))
        if PERIOD_S / 4 <= time <= 3 * PERIOD_S / 4:
            angles.append((-angle, time))
        speeds.append((abs(speed), time))
    chrono_worker.check_joint_constraints(joints, bodies, samples)
    if max_angle_error > 0.02 or max_speed_error > 0.02:
        raise ValueError(f"Small-angle error exceeds 2%: angle={max_angle_error}, speed={max_speed_error}")
    angle_peak, speed_peak = max(angles), max(speeds)
    if angle_peak[0] <= 0 or speed_peak[0] <= 0:
        raise ValueError("The retained time window must contain positive response peaks")
    physics = {key: value for key, value in data.items() if key not in ("run_id", "time_step_s")}
    return {"design_version": data["design_version"], "step_s": data["time_step_s"],
            "sample_count": len(samples), "physics_sha256": hashlib.sha256(
                json.dumps(physics, sort_keys=True, allow_nan=False).encode()).hexdigest(),
            "max_angle_error": max_angle_error, "max_speed_error": max_speed_error,
            "peaks": {"angle_rad": {"value": angle_peak[0], "time_s": angle_peak[1]},
                      "angular_speed_rad_s": {"value": speed_peak[0], "time_s": speed_peak[1]}}}


def check_convergence(coarse, fine):
    if (coarse["step_s"] != 0.001 or fine["step_s"] != 0.0005
            or coarse["design_version"] != fine["design_version"]
            or coarse["physics_sha256"] != fine["physics_sha256"]):
        raise ValueError("Step halving must preserve the same frozen design and physics")
    changes = {}
    for name in ("angle_rad", "angular_speed_rad_s"):
        a, b = coarse["peaks"][name], fine["peaks"][name]
        for peak in (a, b):
            if (not math.isfinite(peak["value"]) or peak["value"] <= 0
                    or not math.isfinite(peak["time_s"]) or not 0 <= peak["time_s"] <= DURATION_S
                    or name == "angle_rad" and not PERIOD_S / 4 <= peak["time_s"] <= 3 * PERIOD_S / 4):
                raise ValueError("Response peaks must be finite, positive, and inside the frozen window")
        change = abs(a["value"] - b["value"]) / b["value"]
        if change > 0.02:
            raise ValueError(f"{name} peak changes by more than 2% under step halving: {change}")
        changes[name] = change
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coarse", type=Path, required=True)
    parser.add_argument("--fine", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = {"passed": False, "solver": "PyChrono 10.0.0", "file_sha256": {}}
    status = 0
    try:
        for name, directory in (("coarse", args.coarse), ("fine", args.fine)):
            values = []
            for filename in ("input.json", "output.json"):
                path = directory / filename
                content = path.read_bytes()
                report["file_sha256"][str(path)] = hashlib.sha256(content).hexdigest()
                values.append(json.loads(content))
            report[name] = check_run(*values)
        report["step_halving_relative_changes"] = check_convergence(report["coarse"], report["fine"])
        report["passed"] = True
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        report["error"] = str(error)
        print(f"Pendulum acceptance failed: {error}", file=sys.stderr)
        status = 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    if status == 0:
        print(json.dumps(report, indent=2, allow_nan=False))
    return status


if __name__ == "__main__":
    sys.exit(main())

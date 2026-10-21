"""Real PyChrono mechanism, constraint, singularity, and step-size acceptance."""

import argparse
import json
import math
from pathlib import Path
import platform
import sys

import chrono_baseline
import chrono_worker


BUILD = chrono_baseline.BUILD
DURATION = 0.1
SPEED_DEG_S = 30.0
IDENTITY = [0, 0, 0, 1]


def body(instance_id, center, grounded=False):
    return {"instance_id": instance_id, "mass_kg": 1.0, "center_of_mass_m": list(center),
            "inertia_tensor_kg_m2": [[0.2, 0, 0], [0, 0.2, 0], [0, 0, 0.2]],
            "grounded": grounded}


def frame(point, rotation=IDENTITY):
    return {"position_m": list(point), "rotation_xyzw": list(rotation)}


def joint(joint_id, kind, parent, child, point, *, rotation=IDENTITY, drive=None):
    return {"joint_id": joint_id, "kind": kind, "parent_instance_id": parent,
            "child_instance_id": child, "parent_frame": frame(point, rotation),
            "child_frame": frame(point, rotation), "limits": None, "drive": drive}


def circle_intersection(a, c, radius_a, radius_c, upper=True):
    dx, dy = c[0] - a[0], c[1] - a[1]
    distance = math.hypot(dx, dy)
    along = (radius_a**2 - radius_c**2 + distance**2) / (2 * distance)
    height_squared = radius_a**2 - along**2
    if height_squared < -1e-10:
        raise ValueError("Mechanism link lengths have no closed configuration")
    height = math.sqrt(max(0, height_squared))
    middle = (a[0] + along * dx / distance, a[1] + along * dy / distance)
    side = 1 if upper else -1
    return (middle[0] - side * dy * height / distance,
            middle[1] + side * dx * height / distance)


def fourbar_positions(theta, *, singular=False):
    crank, coupler, rocker, ground = 1.0, 2.0, 2.0, (5.0 if singular else 3.0)
    origin, fixed_pivot = (0.0, 0.0), (ground, 0.0)
    crank_pin = (crank * math.cos(theta), crank * math.sin(theta))
    coupler_pin = circle_intersection(crank_pin, fixed_pivot, coupler, rocker)
    centers = {
        "ground": (0.0, 0.0, 0.0),
        "crank": ((origin[0] + crank_pin[0]) / 2, (origin[1] + crank_pin[1]) / 2, 0.0),
        "coupler": ((crank_pin[0] + coupler_pin[0]) / 2, (crank_pin[1] + coupler_pin[1]) / 2, 0.0),
        "rocker": ((coupler_pin[0] + fixed_pivot[0]) / 2, (coupler_pin[1] + fixed_pivot[1]) / 2, 0.0),
    }
    return centers, {"origin": (*origin, 0.0), "crank_pin": (*crank_pin, 0.0),
                     "coupler_pin": (*coupler_pin, 0.0), "fixed_pivot": (*fixed_pivot, 0.0)}


def fourbar_case(step, *, singular=False):
    theta = 0.0 if singular else math.radians(60)
    centers, pins = fourbar_positions(theta, singular=singular)
    drive = {"mode": "velocity", "value": SPEED_DEG_S}
    joints = [joint("input", "revolute", "ground", "crank", pins["origin"], drive=drive),
              joint("crank-coupler", "revolute", "crank", "coupler", pins["crank_pin"]),
              joint("coupler-rocker", "revolute", "coupler", "rocker", pins["coupler_pin"]),
              joint("rocker-ground", "revolute", "rocker", "ground", pins["fixed_pivot"])]
    data = {"protocol_version": "1", "run_id": f"p54-fourbar-{step}-{singular}", "design_version": 1,
            "duration_s": DURATION, "time_step_s": step, "gravity_m_s2": [0, 0, 0],
            "bodies": [body(name, position, name == "ground") for name, position in centers.items()],
            "joints": joints, "springs": []}
    return data, centers


def slider_crank_positions(theta):
    crank, rod = 0.5, 1.5
    origin = (0.0, 0.0, 0.0)
    crank_pin = (crank * math.cos(theta), crank * math.sin(theta), 0.0)
    slider_x = crank_pin[0] + math.sqrt(rod**2 - crank_pin[1]**2)
    slider_pin = (slider_x, 0.0, 0.0)
    return {"ground": origin, "crank": tuple((origin[i] + crank_pin[i]) / 2 for i in range(3)),
            "rod": tuple((crank_pin[i] + slider_pin[i]) / 2 for i in range(3)),
            "slider": slider_pin}, {"origin": origin, "crank_pin": crank_pin, "slider_pin": slider_pin}


def slider_crank_case(step):
    theta = math.radians(60)
    centers, pins = slider_crank_positions(theta)
    axis_x = [0, math.sqrt(0.5), 0, math.sqrt(0.5)]
    joints = [joint("input", "revolute", "ground", "crank", pins["origin"],
                    drive={"mode": "velocity", "value": SPEED_DEG_S}),
              joint("crank-rod", "revolute", "crank", "rod", pins["crank_pin"]),
              joint("rod-slider", "revolute", "rod", "slider", pins["slider_pin"]),
              joint("guide", "prismatic", "ground", "slider", pins["slider_pin"], rotation=axis_x)]
    data = {"protocol_version": "1", "run_id": f"p54-slider-{step}", "design_version": 1,
            "duration_s": DURATION, "time_step_s": step, "gravity_m_s2": [0, 0, 0],
            "bodies": [body(name, position, name == "ground") for name, position in centers.items()],
            "joints": joints, "springs": []}
    return data, centers


def overconstrained_case():
    data, _ = fourbar_case(0.001)
    data["run_id"] = "p54-overconstrained"
    data["bodies"] = [body("ground", [0, 0, 0], True), body("rotor", [0.5, 0, 0])]
    pivot = (0.0, 0.0, 0.0)
    data["joints"] = [joint("input", "revolute", "ground", "rotor", pivot,
                             drive={"mode": "velocity", "value": SPEED_DEG_S}),
                      joint("conflicting-fixed", "fixed", "ground", "rotor", pivot)]
    return data


def run_case(chrono, data):
    return chrono_worker.run(chrono, data, chrono_worker.validate_input(data))


def final_positions(result):
    return {body["instance_id"]: body["position_m"] for body in result["samples"][-1]["bodies"]}


def validate_convergence(coarse, fine, initial, expected, name):
    a, b = final_positions(coarse), final_positions(fine)
    moving = [part for part in expected if part != "ground"]
    change = max(math.dist(a[part], b[part]) for part in moving)
    motion = max(math.dist(initial[part], expected[part]) for part in moving)
    relative = change / max(motion, 1e-9)
    if not math.isfinite(relative) or relative > 0.02:
        raise ValueError(f"{name} step-halving position change exceeds 2%: {relative}")
    return relative


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (platform.system(), platform.machine(), sys.version_info[:2]) != ("Linux", "x86_64", (3, 12)):
        raise ValueError("Requires the locked Linux x86_64 / Python 3.12 Chrono runtime")
    metadata = json.loads((Path(sys.prefix) / "conda-meta" / f"pychrono-10.0.0-{BUILD}.json").read_text())
    if (metadata.get("name"), metadata.get("version"), metadata.get("build")) != ("pychrono", "10.0.0", BUILD):
        raise ValueError("Unexpected PyChrono package version or build")
    import pychrono.core as chrono

    if not Path(chrono.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("PyChrono was imported from outside the isolated environment")
    force_coarse, force_fine = [chrono_baseline.simulate(chrono, dt) for dt in (0.001, 0.0005)]
    force_changes = {key: abs(force_coarse[key] / force_fine[key] - 1) for key in force_coarse["expected"]}
    if not all(math.isfinite(value) and value <= 0.02 for value in force_changes.values()):
        raise ValueError(f"Force/torque step-halving error exceeds 2%: {force_changes}")

    fourbar_data, fourbar_initial = fourbar_case(0.002)
    fourbar_fine_data, _ = fourbar_case(0.001)
    fourbar_coarse = run_case(chrono, fourbar_data)
    fourbar_fine = run_case(chrono, fourbar_fine_data)
    theta_end = math.radians(60) - math.radians(SPEED_DEG_S) * DURATION
    fourbar_expected, _ = fourbar_positions(theta_end)
    fourbar_error = max(math.dist(final_positions(fourbar_fine)[name], fourbar_expected[name])
                        for name in fourbar_expected if name != "ground")
    if fourbar_error > 5e-4:
        raise ValueError(f"Four-bar kinematic position error exceeds 0.5 mm: {fourbar_error}")
    fourbar_change = validate_convergence(fourbar_coarse, fourbar_fine, fourbar_initial,
                                          fourbar_expected, "Four-bar")

    slider_data, slider_initial = slider_crank_case(0.002)
    slider_fine_data, _ = slider_crank_case(0.001)
    slider_coarse = run_case(chrono, slider_data)
    slider_fine = run_case(chrono, slider_fine_data)
    slider_expected, _ = slider_crank_positions(theta_end)
    slider_error = max(math.dist(final_positions(slider_fine)[name], slider_expected[name])
                       for name in slider_expected if name != "ground")
    if slider_error > 5e-4:
        raise ValueError(f"Crank-slider kinematic position error exceeds 0.5 mm: {slider_error}")
    slider_change = validate_convergence(slider_coarse, slider_fine, slider_initial,
                                         slider_expected, "Crank-slider")

    overconstraint_error = None
    try:
        run_case(chrono, overconstrained_case())
    except ValueError as error:
        if not any(reason in str(error) for reason in ("velocity drive response", "constraint residual")):
            raise
        overconstraint_error = str(error)
    if overconstraint_error is None:
        raise ValueError("Conflicting fixed/motor constraints were accepted as a valid motion")

    singular_error = None
    try:
        run_case(chrono, fourbar_case(0.001, singular=True)[0])
    except ValueError as error:
        singular_error = str(error)
    if singular_error is None:
        raise ValueError("A driven four-bar crossed its singular extended toggle without a diagnostic")

    report = {"solver": "PyChrono 10.0.0", "build": BUILD, "platform": platform.platform(),
              "python": platform.python_version(), "dynamics_baselines_passed": True,
              "underconstrained_free_body": {"body_count": 1, "joint_count": 0,
                                              "force_torque": {"coarse": force_coarse, "fine": force_fine},
                                              "step_halving_relative_changes": force_changes},
              "fourbar": {"coarse_step_s": 0.002, "fine_step_s": 0.001, "max_position_error_m": fourbar_error,
                          "step_halving_relative_change": fourbar_change},
              "crank_slider": {"coarse_step_s": 0.002, "fine_step_s": 0.001,
                               "max_position_error_m": slider_error,
                               "step_halving_relative_change": slider_change},
              "overconstraint_rejected": overconstraint_error, "singular_toggle_rejected": singular_error}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"Mechanism acceptance failed: {error}", file=sys.stderr)
        sys.exit(1)

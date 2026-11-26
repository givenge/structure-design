"""Independent physical-pendulum acceptance checks; no Chrono solve runs here."""
import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chrono_pendulum_baseline as pendulum
import chrono_worker as worker


LENGTH = .5
RADIUS = .005
DENSITY = 7800
GRAVITY = 9.80665
ANGLE = math.radians(3)
MASS = DENSITY * math.pi * RADIUS ** 2 * LENGTH
DISTANCE = LENGTH / 2
TRANSVERSE_INERTIA = MASS * (LENGTH ** 2 / 12 + RADIUS ** 2 / 4)
LONGITUDINAL_INERTIA = MASS * RADIUS ** 2 / 2
PIVOT_INERTIA = TRANSVERSE_INERTIA + MASS * DISTANCE ** 2
FREQUENCY = math.sqrt(MASS * GRAVITY * DISTANCE / PIVOT_INERTIA)
PERIOD = 2 * math.pi / FREQUENCY
SPEED = ANGLE * FREQUENCY


def analytic_run(step=.001):
    axis = [math.sin(ANGLE), -math.cos(ANGLE), 0]
    tensor = [[(TRANSVERSE_INERTIA if row == column else 0)
               + (LONGITUDINAL_INERTIA - TRANSVERSE_INERTIA) * axis[row] * axis[column]
               for column in range(3)] for row in range(3)]
    ground_mass = DENSITY * .01 ** 3
    ground_inertia = ground_mass * .01 ** 2 / 6
    data = {"protocol_version": "1", "run_id": "pendulum-self-check", "design_version": 7,
            "duration_s": 1.0, "time_step_s": step, "gravity_m_s2": [0, -GRAVITY, 0],
            "bodies": [
                {"instance_id": "fixed-support", "grounded": True, "mass_kg": ground_mass,
                 "center_of_mass_m": [0, 0, .02],
                 "inertia_tensor_kg_m2": [[ground_inertia if row == column else 0 for column in range(3)]
                                         for row in range(3)]},
                {"instance_id": "cylinder", "grounded": False, "mass_kg": MASS,
                 "center_of_mass_m": [DISTANCE * value for value in axis], "inertia_tensor_kg_m2": tensor}],
            "joints": [{"joint_id": "pivot", "kind": "revolute",
                        "parent_instance_id": "fixed-support", "child_instance_id": "cylinder",
                        "parent_frame": {"position_m": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
                        "child_frame": {"position_m": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
                        "limits": None, "drive": None}], "springs": []}
    samples = []
    for index in range(round(1 / step) + 1):
        time = index * step
        angle = ANGLE * math.cos(FREQUENCY * time)
        speed = -SPEED * math.sin(FREQUENCY * time)
        acceleration = -ANGLE * FREQUENCY ** 2 * math.cos(FREQUENCY * time)
        fixed = {"instance_id": "fixed-support", "position_m": [0, 0, .02],
                 "velocity_m_s": [0, 0, 0], "acceleration_m_s2": [0, 0, 0],
                 "rotation_xyzw": [0, 0, 0, 1], "angular_velocity_rad_s": [0, 0, 0],
                 "angular_acceleration_rad_s2": [0, 0, 0]}
        moving = {"instance_id": "cylinder", "position_m": [0, 0, 0], "velocity_m_s": [0, 0, 0],
                  "rotation_xyzw": [0, 0, 0, 1], "angular_velocity_rad_s": [0, 0, speed],
                  "angular_acceleration_rad_s2": [0, 0, acceleration],
                  "acceleration_m_s2": [DISTANCE * (math.cos(angle) * acceleration - math.sin(angle) * speed ** 2),
                                        DISTANCE * (math.sin(angle) * acceleration + math.cos(angle) * speed ** 2), 0]}
        set_angle(moving, angle)
        if not index:
            moving["acceleration_m_s2"] = [0, 0, 0]
            moving["angular_acceleration_rad_s2"] = [0, 0, 0]
        samples.append({"time_s": time, "bodies": [fixed, moving], "spring_reactions": [],
                        "joint_reactions": [{"joint_id": "pivot", "frame": "joint_frame_on_child",
                                             "force_n": [0, 0, 0] if index else None,
                                             "torque_nm": [0, 0, 0] if index else None,
                                             "actuator_force_n": None, "actuator_torque_nm": None}]})
    return data, {"protocol_version": "1", "solver": "PyChrono 10.0.0", "design_version": 7, "samples": samples}


def set_angle(body, angle):
    body["position_m"] = [DISTANCE * math.sin(angle), -DISTANCE * math.cos(angle), 0]
    delta = angle - ANGLE
    body["rotation_xyzw"] = [0, 0, math.sin(delta / 2), math.cos(delta / 2)]
    set_speed(body, body["angular_velocity_rad_s"][2])


def set_speed(body, speed):
    angle = math.atan2(body["position_m"][0], -body["position_m"][1])
    body["angular_velocity_rad_s"] = [0, 0, speed]
    body["velocity_m_s"] = [DISTANCE * math.cos(angle) * speed, DISTANCE * math.sin(angle) * speed, 0]


class PendulumChecks(unittest.TestCase):
    def test_complete_analytic_grids_and_signed_incremental_quaternions(self):
        for step in (.001, .0005):
            with self.subTest(step=step):
                data, result = analytic_run(step)
                self.assertEqual(worker.validate_input(data), round(1 / step))
                worker.check_joint_constraints(data["joints"], data["bodies"], result["samples"])
                metrics = pendulum.check_run(data, result)
                self.assertEqual(metrics["sample_count"], round(1 / step) + 1)
                self.assertEqual(metrics["step_s"], step)
                self.assertLess(metrics["max_angle_error"], 1e-13)
                self.assertLess(metrics["max_speed_error"], 1e-13)
                for sample in result["samples"]:
                    for body in sample["bodies"]:
                        body["rotation_xyzw"] = [-value for value in body["rotation_xyzw"]]
                signed = pendulum.check_run(data, result)
                self.assertEqual(signed["peaks"], metrics["peaks"])

    def test_fixed_amplitudes_allow_small_errors_near_zero_crossings(self):
        data, result = analytic_run()
        angle_zero = round(PERIOD / 4 / data["time_step_s"])
        body = result["samples"][angle_zero]["bodies"][1]
        set_angle(body, math.atan2(body["position_m"][0], -body["position_m"][1]) + .01 * ANGLE)
        speed_zero = round(PERIOD / 2 / data["time_step_s"])
        body = result["samples"][speed_zero]["bodies"][1]
        set_speed(body, body["angular_velocity_rad_s"][2] + .01 * SPEED)
        metrics = pendulum.check_run(data, result)
        self.assertAlmostEqual(metrics["max_angle_error"], .01, places=12)
        self.assertAlmostEqual(metrics["max_speed_error"], .01, places=12)

    def test_one_middle_sample_cannot_hide_behind_correct_endpoints(self):
        for field in ("angle", "speed"):
            with self.subTest(field=field):
                data, result = analytic_run()
                body = result["samples"][400]["bodies"][1]
                if field == "angle":
                    angle = math.atan2(body["position_m"][0], -body["position_m"][1])
                    set_angle(body, angle + .0201 * ANGLE)
                else:
                    set_speed(body, body["angular_velocity_rad_s"][2] + .0201 * SPEED)
                worker.check_joint_constraints(data["joints"], data["bodies"], result["samples"])
                with self.assertRaises(ValueError):
                    pendulum.check_run(data, result)

    def test_peak_angle_uses_reverse_window_and_speed_uses_all_times(self):
        data, result = analytic_run()
        for sample in result["samples"]:
            body = sample["bodies"][1]
            angle = math.atan2(body["position_m"][0], -body["position_m"][1])
            if angle < 0:
                set_angle(body, .985 * angle)
        second_speed_peak = round(3 * PERIOD / 4 / data["time_step_s"])
        body = result["samples"][second_speed_peak]["bodies"][1]
        set_speed(body, 1.01 * body["angular_velocity_rad_s"][2])
        metrics = pendulum.check_run(data, result)
        expected_angle, angle_time = max((-math.atan2(s["bodies"][1]["position_m"][0],
                                                     -s["bodies"][1]["position_m"][1]), s["time_s"])
                                        for s in result["samples"] if PERIOD / 4 <= s["time_s"] <= 3 * PERIOD / 4)
        expected_speed, speed_time = max((abs(s["bodies"][1]["angular_velocity_rad_s"][2]), s["time_s"])
                                        for s in result["samples"])
        self.assertAlmostEqual(metrics["peaks"]["angle_rad"]["value"], expected_angle, places=14)
        self.assertEqual(metrics["peaks"]["angle_rad"]["time_s"], angle_time)
        self.assertLess(expected_angle, .99 * ANGLE)
        self.assertAlmostEqual(metrics["peaks"]["angular_speed_rad_s"]["value"], expected_speed, places=14)
        self.assertEqual(metrics["peaks"]["angular_speed_rad_s"]["time_s"], speed_time)
        self.assertGreater(speed_time, 3 * PERIOD / 4)

    def test_convergence_uses_fine_peak_denominator_and_requires_both_peaks(self):
        coarse = pendulum.check_run(*analytic_run(.001))
        fine = pendulum.check_run(*analytic_run(.0005))
        for name in fine["peaks"]:
            coarse["peaks"][name]["value"] = .9801 * fine["peaks"][name]["value"]
        changes = pendulum.check_convergence(coarse, fine)
        for name in fine["peaks"]:
            self.assertAlmostEqual(changes[name], .0199, places=12)
            for invalid in (1.0201 * fine["peaks"][name]["value"], 0, math.nan):
                bad = copy.deepcopy(coarse)
                bad["peaks"][name]["value"] = invalid
                with self.subTest(peak=name, invalid=invalid), self.assertRaises(ValueError):
                    pendulum.check_convergence(bad, fine)
            bad = copy.deepcopy(fine)
            bad["peaks"][name]["value"] = 0
            with self.subTest(fine_zero=name), self.assertRaises(ValueError):
                pendulum.check_convergence(coarse, bad)
        for field, invalid in (("step_s", .001), ("design_version", 8), ("physics_sha256", "0" * 64)):
            bad = copy.deepcopy(fine)
            bad[field] = invalid
            with self.subTest(field=field), self.assertRaises(ValueError):
                pendulum.check_convergence(coarse, bad)

    def test_output_protocol_grid_body_roster_and_all_vectors_are_checked(self):
        data, baseline = analytic_run()
        cases = []
        for field, value in (("protocol_version", "2"), ("solver", "fabricated"), ("design_version", 8)):
            bad = copy.deepcopy(baseline)
            bad[field] = value
            cases.append((field, bad))
        for name in ("missing_time", "duplicate_time", "off_grid", "missing_body", "extra_body"):
            bad = copy.deepcopy(baseline)
            if name == "missing_time":
                bad["samples"].pop(400)
            elif name == "duplicate_time":
                bad["samples"][400]["time_s"] = bad["samples"][399]["time_s"]
            elif name == "off_grid":
                bad["samples"][400]["time_s"] += .00001
            elif name == "missing_body":
                bad["samples"][400]["bodies"].pop()
            else:
                bad["samples"][400]["bodies"].append(copy.deepcopy(bad["samples"][400]["bodies"][0]))
            cases.append((name, bad))
        for field in ("position_m", "velocity_m_s", "acceleration_m_s2", "rotation_xyzw",
                      "angular_velocity_rad_s", "angular_acceleration_rad_s2"):
            bad = copy.deepcopy(baseline)
            bad["samples"][400]["bodies"][1][field][0] = math.nan
            cases.append((field + "_nan", bad))
        for name, bad in cases:
            with self.subTest(case=name), self.assertRaises(ValueError):
                pendulum.check_run(data, bad)

    def test_pseudo_quaternions_initial_motion_and_moving_ground_reject(self):
        data, baseline = analytic_run()
        for quaternion in ([0, 0, 0, 0], [0, 0, 0, 2], [0, 0, 0, 1], [0, math.sin(.1), 0, math.cos(.1)]):
            bad = copy.deepcopy(baseline)
            bad["samples"][400]["bodies"][1]["rotation_xyzw"] = quaternion
            with self.subTest(quaternion=quaternion), self.assertRaises(ValueError):
                pendulum.check_run(data, bad)
        for body_index, sample_index, field, value in (
                (1, 0, "angular_velocity_rad_s", [0, 0, .001]),
                (1, 0, "velocity_m_s", [.001, 0, 0]),
                (0, 400, "rotation_xyzw", [0, 0, math.sin(.0005), math.cos(.0005)]),
                (0, 400, "velocity_m_s", [.001, 0, 0])):
            bad = copy.deepcopy(baseline)
            bad["samples"][sample_index]["bodies"][body_index][field] = value
            with self.subTest(body=body_index, field=field), self.assertRaises(ValueError):
                pendulum.check_run(data, bad)

    def test_frozen_physics_and_production_input_validation_cannot_be_bypassed(self):
        data, result = analytic_run()
        changes = [
            ("gravity", lambda d: d.update(gravity_m_s2=[0, GRAVITY, 0])),
            ("duration", lambda d: d.update(duration_s=1.1)),
            ("step", lambda d: d.update(time_step_s=.002)),
            ("rod_mass", lambda d: d["bodies"][1].update(mass_kg=MASS * 1.01)),
            ("unrotated_inertia", lambda d: d["bodies"][1].update(inertia_tensor_kg_m2=[
                [TRANSVERSE_INERTIA, 0, 0], [0, LONGITUDINAL_INERTIA, 0], [0, 0, TRANSVERSE_INERTIA]])),
            ("initial_center", lambda d: d["bodies"][1]["center_of_mass_m"].__setitem__(0, -d["bodies"][1]["center_of_mass_m"][0])),
            ("ground_mass", lambda d: d["bodies"][0].update(mass_kg=0)),
            ("invalid_inertia", lambda d: d["bodies"][0].update(inertia_tensor_kg_m2=[[1, 2, 0], [2, 1, 0], [0, 0, 1]])),
            ("wrong_axis", lambda d: d["joints"][0]["child_frame"].update(rotation_xyzw=[0, math.sin(.1), 0, math.cos(.1)])),
            ("pivot_gap", lambda d: d["joints"][0]["child_frame"].update(position_m=[.001, 0, 0])),
            ("drive", lambda d: d["joints"][0].update(drive={"mode": "velocity", "value": 1})),
            ("limit", lambda d: d["joints"][0].update(limits={"lower": -1, "upper": 1})),
        ]
        for name, mutate in changes:
            bad = copy.deepcopy(data)
            mutate(bad)
            with self.subTest(case=name), self.assertRaises(ValueError):
                pendulum.check_run(bad, result)
        other = copy.deepcopy(data)
        other["time_step_s"] = .0005
        other["run_id"] = "another-run"
        fine_result = analytic_run(.0005)[1]
        coarse_metrics, fine_metrics = pendulum.check_run(data, result), pendulum.check_run(other, fine_result)
        self.assertEqual(coarse_metrics["physics_sha256"], fine_metrics["physics_sha256"])
        other["bodies"][0]["mass_kg"] *= 1.1
        other_metrics = pendulum.check_run(other, fine_result)
        with self.assertRaises(ValueError):
            pendulum.check_convergence(coarse_metrics, other_metrics)

    def test_cli_retains_failure_receipts_for_malformed_output_shapes(self):
        data, baseline = analytic_run()
        fine_data, fine_result = analytic_run(.0005)
        null_sample = copy.deepcopy(baseline)
        null_sample["samples"][400] = None
        for name, output in (("null_output", None), ("list_output", []), ("null_sample", null_sample)):
            with self.subTest(case=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                coarse, fine = root / "coarse", root / "fine"
                retained = {}
                for folder, source, result in ((coarse, data, output), (fine, fine_data, fine_result)):
                    folder.mkdir()
                    for filename, value in (("input.json", source), ("output.json", result)):
                        path = folder / filename
                        retained[path] = (json.dumps(value, allow_nan=False) + "\n").encode()
                        path.write_bytes(retained[path])
                report_path = root / "failure.json"
                run = subprocess.run([sys.executable, str(Path(pendulum.__file__).resolve()),
                                      "--coarse", str(coarse), "--fine", str(fine),
                                      "--output", str(report_path)], capture_output=True, text=True,
                                     check=False, timeout=10)
                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertTrue(report_path.is_file(), run.stderr)
                report = json.loads(report_path.read_bytes())
                self.assertIs(report["passed"], False)
                self.assertIsInstance(report["error"], str)
                self.assertTrue(report["error"])
                for filename in ("input.json", "output.json"):
                    path = coarse / filename
                    self.assertEqual(report["file_sha256"][str(path)],
                                     hashlib.sha256(retained[path]).hexdigest())
                for path, content in retained.items():
                    self.assertEqual(path.read_bytes(), content)


if __name__ == "__main__":
    unittest.main()

"""Parser and acceptance checks only; these tests never stand in for solver runs."""

import copy
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chrono_baseline as chrono
import chrono_mechanism_baseline as mechanisms
import chrono_worker as dynamics
import gmsh_calculix_baseline as static
import static_analysis_worker
import static_mesh_worker


class BaselineChecks(unittest.TestCase):
    def test_chrono_runtime_builds_are_locked_by_architecture(self):
        self.assertEqual(dynamics.build_for("x86_64"), "py312h98ab86c_0")
        self.assertEqual(dynamics.build_for("aarch64"), "source-neoverse-n1-9faf13dd8f11")
        with self.assertRaisesRegex(ValueError, "No locked PyChrono build"):
            dynamics.build_for("arm64")
        dynamics.validate_build_metadata("x86_64", "py312h98ab86c_0", {
            "name": "pychrono", "version": "10.0.0", "build": "py312h98ab86c_0", "arch": "x86_64",
        })
        dynamics.validate_build_metadata("aarch64", "source-neoverse-n1-9faf13dd8f11", {
            "name": "pychrono", "version": "10.0.0", "build": "source-neoverse-n1-9faf13dd8f11",
            "architecture": "aarch64", "source_revision": "9faf13dd8f1128dd75ed233a9627027b0422c3f7",
            "target_cpu": "neoverse-n1", "simd": "disabled",
        })
        with self.assertRaisesRegex(ValueError, "source-built PyChrono"):
            dynamics.validate_build_metadata("aarch64", "source-neoverse-n1-9faf13dd8f11", {
                "name": "pychrono", "version": "10.0.0", "build": "source-neoverse-n1-9faf13dd8f11",
                "architecture": "aarch64", "source_revision": "wrong", "target_cpu": "neoverse-n1",
                "simd": "disabled",
            })

    def setUp(self):
        self.results = {"displacements": [[1, static.TRACTION * static.LENGTH / static.YOUNG, 0, 0]],
                        "forces": [[2, -static.TRACTION * static.WIDTH * static.HEIGHT, 0, 0]],
                        "stresses": [[3, point, static.TRACTION, 0, 0, 0, 0, 0] for point in range(1, 5)]}

    def test_c3d10_deck_and_wrong_type(self):
        self.assertEqual(static.read_elements("*ELEMENT,TYPE=C3D10\n7,1,2,3,4,5,6,7,8,9,10\n*ELSET"),
                         {7: list(range(1, 11))})
        with self.assertRaises(ValueError):
            static.read_elements("*ELEMENT,TYPE=C3D4\n7,1,2,3,4")

    def test_dat_parser_and_nonfinite_or_missing_output(self):
        text = "\n displacements (vx,vy,vz) for set RIGHT\n\n1 1D-6 0 0\nforces (fx,fy,fz) for set LEFT\n2 -100 0 0\nstresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz)\n3 1 1E6 0 0 0 0 0\n"
        self.assertEqual(static.read_results(text)["displacements"], [[1, 1e-6, 0, 0]])
        for invalid in (text.replace("1D-6", "nan"), "", text.split("forces (")[0]):
            with self.assertRaises(ValueError):
                static.read_results(invalid)

    def test_static_acceptance_and_wrong_or_incomplete_results(self):
        self.assertEqual(static.check_results(self.results, [1], [2], [3])["force_balance_relative_error"], 0)
        for key, column in (("displacements", 1), ("forces", 1), ("stresses", 2)):
            bad = copy.deepcopy(self.results)
            bad[key][0][column] *= 1.1
            with self.assertRaises(ValueError):
                static.check_results(bad, [1], [2], [3])
        with self.assertRaises(ValueError):
            static.check_results(self.results, [1, 9], [2], [3])
        for key, column in (("forces", 2), ("stresses", 3)):
            bad = copy.deepcopy(self.results)
            bad[key][0][column] = 1e6
            with self.assertRaises(ValueError):
                static.check_results(bad, [1], [2], [3])

    def test_dynamics_acceptance_rejects_wrong_sign_and_nan(self):
        sample = {"x_m": 1.5, "vx_m_s": 3, "ax_m_s2": 3, "omega_z_rad_s": 2, "alpha_z_rad_s2": 2}
        self.assertTrue(all(error == 0 for error in chrono.check_sample(sample)["relative_errors"].values()))
        for invalid in (-3, math.nan):
            with self.assertRaises(ValueError):
                chrono.check_sample({**sample, "ax_m_s2": invalid})

    def test_chrono_worker_bounds_steps_bodies_and_inertia(self):
        payload = {"protocol_version": "1", "design_version": 1, "duration_s": 1,
                   "time_step_s": 0.01, "gravity_m_s2": [0, 0, -9.80665],
                   "bodies": [{"instance_id": "body", "grounded": False, "mass_kg": 1,
                               "center_of_mass_m": [0, 0, 0],
                               "inertia_tensor_kg_m2": [[2, 0, 0], [0, 2, 0], [0, 0, 2]]}],
                   "joints": [], "springs": []}
        self.assertEqual(dynamics.validate_input(payload), 100)
        with self.assertRaises(ValueError):
            dynamics.validate_input({**payload, "time_step_s": 0.0001})
        invalid = copy.deepcopy(payload)
        invalid["bodies"][0]["inertia_tensor_kg_m2"] = [[1, 2, 0], [2, 1, 0], [0, 0, 1]]
        with self.assertRaises(ValueError):
            dynamics.validate_input(invalid)

    def test_chrono_worker_rejects_unaligned_joint_and_spring_frames(self):
        frame = {"position_m": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}
        payload = {"protocol_version": "1", "design_version": 1, "duration_s": 0.1,
                   "time_step_s": 0.01, "gravity_m_s2": [0, 0, 0],
                   "bodies": [{"instance_id": name, "grounded": name == "a", "mass_kg": 1,
                               "center_of_mass_m": [0, 0, 0],
                               "inertia_tensor_kg_m2": [[2, 0, 0], [0, 2, 0], [0, 0, 2]]}
                              for name in ("a", "b")], "springs": []}
        payload["joints"] = [{"joint_id": "joint", "kind": "revolute",
                              "parent_instance_id": "a", "child_instance_id": "b",
                              "parent_frame": frame,
                              "child_frame": {**frame, "position_m": [0, 0.01, 0]},
                              "limits": None, "drive": None}]
        with self.assertRaisesRegex(ValueError, "frames do not coincide"):
            dynamics.validate_input(payload)
        payload["joints"] = []
        payload["springs"] = [{"spring_id": "spring", "kind": "rotational",
                               "parent_instance_id": "a", "child_instance_id": "b",
                               "parent_frame": frame,
                               "child_frame": {**frame, "rotation_xyzw": [0, 1, 0, 0]}}]
        with self.assertRaisesRegex(ValueError, "axes do not align"):
            dynamics.validate_input(payload)
        payload["springs"] = [{"spring_id": "linear", "kind": "linear",
                               "parent_instance_id": "a", "child_instance_id": "b",
                               "parent_frame": frame, "child_frame": frame,
                               "stiffness_n_m": 1, "damping_n_s_m": 0, "rest_length_m": 0}]
        with self.assertRaisesRegex(ValueError, "anchors must not coincide"):
            dynamics.validate_input(payload)

    def test_mechanism_cases_validate_and_toggle_geometry_is_singular(self):
        for payload, step_count in (
                (mechanisms.fourbar_case(0.001)[0], 100),
                (mechanisms.slider_crank_case(0.001)[0], 100),
                (mechanisms.overconstrained_case(), 100)):
            self.assertEqual(dynamics.validate_input(payload), step_count)
        singular, _ = mechanisms.fourbar_case(0.001, singular=True)
        self.assertEqual(dynamics.validate_input(singular), 100)
        centers, pins = mechanisms.fourbar_positions(0, singular=True)
        self.assertEqual(centers["coupler"], (2.0, 0.0, 0.0))
        self.assertEqual(pins["coupler_pin"], (3.0, 0.0, 0.0))

    def test_chrono_worker_rejects_a_velocity_motor_that_did_not_move(self):
        joint = {"joint_id": "motor", "kind": "revolute", "parent_instance_id": "ground",
                 "child_instance_id": "rotor", "parent_frame": {"rotation_xyzw": [0, 0, 0, 1]},
                 "drive": {"mode": "velocity", "value": 30}}
        def sample(speed, time_s):
            return {"time_s": time_s, "bodies": [
                {"instance_id": "ground", "rotation_xyzw": [0, 0, 0, 1], "angular_velocity_rad_s": [0, 0, 0]},
                {"instance_id": "rotor", "rotation_xyzw": [0, 0, 0, 1], "angular_velocity_rad_s": [0, 0, speed]},
            ]}
        dynamics.check_velocity_drives([joint], [sample(0, 0), sample(-math.radians(30), 0.1)])
        with self.assertRaisesRegex(ValueError, "velocity drive response"):
            dynamics.check_velocity_drives([joint], [sample(0, 0), sample(0, 0.1)])
        with self.assertRaisesRegex(ValueError, "velocity drive response"):
            dynamics.check_velocity_drives([joint], [sample(0, 0), sample(math.radians(30), 0.1)])

    def test_chrono_worker_checks_runtime_joint_residuals(self):
        frame = {"position_m": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}
        joint = {"joint_id": "pin", "kind": "revolute", "parent_instance_id": "a",
                 "child_instance_id": "b", "parent_frame": frame, "child_frame": frame}
        references = [{"instance_id": name, "center_of_mass_m": [0, 0, 0]} for name in ("a", "b")]
        def sample(y, time_s):
            return {"time_s": time_s, "bodies": [{"instance_id": "a", "position_m": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
                               {"instance_id": "b", "position_m": [0, y, 0], "rotation_xyzw": [0, 0, 0, 1]}]}
        dynamics.check_joint_constraints([joint], references, [sample(0, 0), sample(0, 0.1)])
        with self.assertRaisesRegex(ValueError, "constraint residual"):
            dynamics.check_joint_constraints([joint], references, [sample(0, 0), sample(0.001, 0.1)])

    def test_static_acceptance_rejects_duplicate_and_missing_integration_points(self):
        for key in self.results:
            bad = copy.deepcopy(self.results)
            bad[key].append(bad[key][0])
            with self.assertRaises(ValueError):
                static.check_results(bad, [1], [2], [3])
        for point in (1, 1.5, 5):
            bad = copy.deepcopy(self.results)
            bad["stresses"][-1][1] = point
            with self.assertRaises(ValueError):
                static.check_results(bad, [1], [2], [3])
        bad = copy.deepcopy(self.results)
        bad["stresses"].pop()
        with self.assertRaises(ValueError):
            static.check_results(bad, [1], [2], [3])

    def test_static_distributed_moment_preserves_resultant(self):
        nodes = {1: (0.1, 0.0, 0.0), 2: (0.1, 0.01, 0.0),
                 3: (0.1, 0.0, 0.01), 4: (0.1, 0.01, 0.01)}
        nodal = static_analysis_worker.distribute_moment(nodes, nodes, [2.0, -3.0, 4.0])
        force = [sum(value[axis] for value in nodal.values()) for axis in range(3)]
        moment = [sum(static_analysis_worker._cross(nodes[node], value)[axis]
                      for node, value in nodal.items()) for axis in range(3)]
        self.assertLess(static_analysis_worker._norm(force), 1e-8)
        for actual, expected in zip(moment, [2.0, -3.0, 4.0]):
            self.assertAlmostEqual(actual, expected, places=8)

    def test_static_dynamic_snapshot_rejects_invalid_run_id_and_duplicate_support_omissions(self):
        mesh_worker = static_mesh_worker
        base = {"protocol_version": "1", "design_version": 1, "geometry_version": 1,
                "instance_id": "part", "mesh_source": {"design_version": 1, "instance_id": "part",
                "file_name": "static-part.step", "size": 1, "sha256": "a" * 64},
                "material": {"material_id": "m", "revision": "r", "young_modulus_pa": 1,
                "poisson_ratio": 0.3, "source": {"kind": "k", "title": "t", "publisher": "p",
                "revision": "r"}, "data_scope": "bulk"},
                "mesh": {"element_type": "C3D10", "target_element_size_m": 0.1,
                "minimum_thickness_m": None, "elements_through_thickness": 3, "thickness_axis": None},
                "regions": [{"region_id": "support", "name": "s", "origin_m": [0, 0, 0],
                "normal": [1, 0, 0]}],
                "boundaries": [{"boundary_id": "fixed", "region_id": "support", "kind": "fixed"}],
                "dynamic_snapshot": {"run_id": "00000000-0000-0000-0000-000000000001",
                "design_version": 1, "sample_time_s": 0.1, "target_instance_id": "part",
                "dynamics_input_sha256": "b" * 64, "center_of_mass_m": [0, 0, 0],
                "body_force_n": [0, 0, -1], "body_moment_about_com_nm": [0, 0, 0],
                "connections": [], "omitted_support_joint_ids": ["joint"]}}
        mesh_worker.validate_input(base)
        bad_run_id = copy.deepcopy(base)
        bad_run_id["dynamic_snapshot"]["run_id"] = "short"
        with self.assertRaisesRegex(ValueError, "metadata is invalid"):
            mesh_worker.validate_input(bad_run_id)
        duplicate_omission = copy.deepcopy(base)
        duplicate_omission["dynamic_snapshot"]["omitted_support_joint_ids"] = ["joint", "joint"]
        with self.assertRaisesRegex(ValueError, "Omitted support joint IDs"):
            mesh_worker.validate_input(duplicate_omission)

    def test_static_moment_rejects_collinear_support_nodes(self):
        nodes = {1: (0.0, 0.0, 0.0), 2: (1.0, 0.0, 0.0), 3: (2.0, 0.0, 0.0)}
        with self.assertRaisesRegex(ValueError, "cannot carry all three"):
            static_analysis_worker.distribute_moment(nodes, nodes, [1, 0, 0])

    def test_static_result_parser_and_von_mises_reject_nonfinite_values(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "results.dat"
            path.write_text("""displacements (vx,vy,vz) for set ALLNODES and time 1
1 1e-6 0 0

forces (fx,fy,fz) for set ALLNODES and time 1
1 -100 0 0

stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set SOLID and time 1
1 1 1e6 0 0 0 0 0
""")
            result = static_analysis_worker.read_solver_results(path)
            self.assertEqual(result["displacements"][1], [1e-6, 0, 0])
            self.assertEqual(result["forces"][1], [-100, 0, 0])
            self.assertAlmostEqual(static_analysis_worker.von_mises(result["stresses"][1, 1]), 1e6)
            path.write_text("displacements (vx,vy,vz) for set ALLNODES and time 1\n1 nan 0 0\n")
            with self.assertRaisesRegex(ValueError, "malformed displacements"):
                static_analysis_worker.read_solver_results(path)

    def test_static_pressure_force_and_moment_are_distributed_over_c3d10_face_nodes(self):
        nodes = {1: (0.0, 0.0, 0.0), 2: (0.0, 1.0, 0.0), 3: (0.0, 0.0, 1.0),
                 4: (0.0, 0.5, 0.0), 5: (0.0, 0.5, 0.5), 6: (0.0, 0.0, 0.5)}
        region = {"area_m2": 0.5, "centroid_m": [0, 1 / 3, 1 / 3],
                  "nodes": set(nodes), "triangles": [[1, 2, 3, 4, 5, 6]]}
        for kind, value, expected in (("force", {"force_n": [60, 0, 0]}, [60, 0, 0]),
                                      ("pressure", {"pressure_pa": -100}, [50, 0, 0])):
            data = {"regions": [{"region_id": "load", "normal": [1, 0, 0]}],
                    "boundaries": [{"boundary_id": "b", "region_id": "load", "kind": kind, **value}]}
            nodal, totals = static_analysis_worker.prepare_loads(data, {"load": region}, nodes, {})
            resultant = [sum(vector[axis] for vector in nodal.values()) for axis in range(3)]
            for actual, wanted in zip(resultant, expected):
                self.assertAlmostEqual(actual, wanted, places=8)
            self.assertEqual(totals["b"]["force_n"], expected)
        data = {"regions": [{"region_id": "load", "normal": [1, 0, 0]}],
                "boundaries": [{"boundary_id": "m", "region_id": "load", "kind": "moment", "moment_nm": [1, 2, 3]}]}
        nodal, totals = static_analysis_worker.prepare_loads(data, {"load": region}, nodes, {})
        force = [sum(vector[axis] for vector in nodal.values()) for axis in range(3)]
        moment = [sum(static_analysis_worker._cross(nodes[node], vector)[axis]
                      for node, vector in nodal.items()) for axis in range(3)]
        for actual, wanted in zip(force, [0, 0, 0]): self.assertAlmostEqual(actual, wanted, places=8)
        for actual, wanted in zip(moment, [1, 2, 3]): self.assertAlmostEqual(actual, wanted, places=8)
        self.assertEqual(totals["m"]["moment_nm"], [1, 2, 3])

    def test_dynamic_wrench_and_inertia_distribution_preserve_global_resultants(self):
        nodes = {1: (0, 0, 0), 2: (1, 0, 0), 3: (0, 1, 0), 4: (0, 0, 1),
                 5: (0.5, 0, 0), 6: (0.5, 0.5, 0), 7: (0, 0.5, 0),
                 8: (0, 0, 0.5), 9: (0.5, 0, 0.5), 10: (0, 0.5, 0.5)}
        elements = {1: list(nodes)}
        body_data = {"regions": [], "boundaries": [{"region_id": "support", "kind": "fixed"}],
                     "dynamic_snapshot": {"center_of_mass_m": [0.25, 0.25, 0.25],
                                          "body_force_n": [10, 0, 0],
                                          "body_moment_about_com_nm": [0, 0, 2], "connections": []}}
        body_loads, body_totals = static_analysis_worker.prepare_loads(
            body_data, {"support": {"nodes": set(nodes)}}, nodes, elements)
        force = [sum(value[axis] for value in body_loads.values()) for axis in range(3)]
        moment = [sum(static_analysis_worker._cross(
            [nodes[node][axis] - 0.25 for axis in range(3)], value)[axis]
                      for node, value in body_loads.items()) for axis in range(3)]
        for actual, expected in zip(force, [10, 0, 0]): self.assertAlmostEqual(actual, expected, places=8)
        for actual, expected in zip(moment, [0, 0, 2]): self.assertAlmostEqual(actual, expected, places=8)
        self.assertEqual(body_totals["dynamic-body-inertia"]["moment_nm"], [0, 2.5, -0.5])

        face_nodes = {1: nodes[1], 3: nodes[3], 4: nodes[4], 7: nodes[7], 8: nodes[8], 10: nodes[10]}
        face = {"area_m2": 0.5, "centroid_m": [0, 1 / 3, 1 / 3], "nodes": set(face_nodes),
                "triangles": [[1, 3, 4, 7, 10, 8]]}
        wrench_data = {"boundaries": [{"boundary_id": "joint", "region_id": "joint-face",
                                      "kind": "dynamic_wrench"}],
                       "dynamic_snapshot": {"center_of_mass_m": [0.25, 0.25, 0.25],
                                            "body_force_n": [0, 0, 0],
                                            "body_moment_about_com_nm": [0, 0, 0],
                                            "connections": [{"source_type": "joint_reaction", "source_id": "j",
                                                             "region_id": "joint-face", "point_m": [0.2, 0.4, 0.1],
                                                             "force_n": [2, 0, 0], "moment_nm": [0, 0, 3]}]}}
        surface_loads, totals = static_analysis_worker.prepare_loads(
            wrench_data, {"joint-face": face}, face_nodes, elements)
        resultant_force = [sum(value[axis] for value in surface_loads.values()) for axis in range(3)]
        resultant_moment = [sum(static_analysis_worker._cross(nodes[node], value)[axis]
                                for node, value in surface_loads.items()) for axis in range(3)]
        for actual, expected in zip(resultant_force, [2, 0, 0]): self.assertAlmostEqual(actual, expected, places=8)
        for actual, expected in zip(resultant_moment, [0, 0.2, 2.2]): self.assertAlmostEqual(actual, expected, places=8)
        self.assertEqual(totals["joint"]["moment_nm"], [0, 0.2, 2.2])

    def test_static_deck_writes_component_displacements_and_versioned_material(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "case.inp"
            data = {"regions": [{"region_id": "support"}], "boundaries": [
                {"region_id": "support", "kind": "displacement", "displacement_m": [0.001, None, -0.002]}],
                "material": {"young_modulus_pa": 200e9, "poisson_ratio": 0.3}}
            nodes = {1: (0, 0, 0), 2: (1, 0, 0), 3: (0, 1, 0), 4: (0, 0, 1)}
            elements = {1: [1, 2, 3, 4, 1, 2, 3, 4, 1, 2]}
            region = {"nodes": {1, 2, 3, 4}}
            static_analysis_worker.write_solver_deck(path, data, nodes, elements, {"support": region}, {})
            text = path.read_text()
        self.assertIn("R001,1,1,0.001", text)
        self.assertIn("R001,3,3,-0.002", text)
        self.assertIn("200000000000,0.3", text)

    def test_missing_calculix_fails_without_creating_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "case"
            result = subprocess.run([sys.executable, str(Path(static.__file__)), "--ccx",
                                     str(Path(temporary) / "missing-ccx"), "--output", str(output)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("CalculiX not found", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()

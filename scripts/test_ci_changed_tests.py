import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.ci_changed_tests import (
    APP_TESTS, ROOT, changed_paths_from_environment, local_changed_paths, main, run_selected, select,
)


class ChangedTestSelection(unittest.TestCase):
    def test_documentation_change_skips_code_jobs(self):
        selected = select(["docs/validation.md", "skills/mechanical-product-design/SOURCES.md"])
        self.assertFalse(any(selected[key] for key in ("backend", "solver", "frontend", "browser")))

    def test_runtime_skill_change_runs_agent_regression(self):
        for name in ("mechanical-product-design", "mechanical-dfm-review", "mechanical-engineering-review"):
            with self.subTest(skill=name):
                selected = select([f"skills/{name}/SKILL.md"])
                self.assertTrue(selected["backend"])
                self.assertTrue(selected["backend_pdf"])
                self.assertEqual(selected["backend_tests"], {
                    "backend/tests/test_api.py", "backend/tests/test_attachments.py",
                    "backend/tests/test_tasks.py", "backend/tests/test_requirements.py",
                    "backend/tests/test_named_parameters_api.py",
                    "backend/tests/test_feature_suppression_api.py", "backend/tests/test_feature_suppression_boundaries.py",
                    "backend/tests/test_feature_history_order.py", "backend/tests/test_feature_history_order_api.py",
                    "backend/tests/test_feature_rollback_contract.py", "backend/tests/test_feature_rollback_api.py",
                    "backend/tests/test_feature_rollback_cad.py",
                    "backend/tests/test_agent_analysis.py",
                })
                self.assertFalse(any(selected[key] for key in ("full", "backend_full", "solver", "frontend", "browser")))

    def test_frontend_source_runs_frontend_and_browser_only(self):
        selected = select(["frontend/src/App.tsx"])
        self.assertTrue(selected["frontend"])
        self.assertTrue(selected["browser"])
        self.assertFalse(selected["backend"])
        self.assertFalse(selected["solver"])

    def test_leaf_backend_change_selects_its_regression_modules(self):
        selected = select(["backend/app/materials.py"])
        self.assertTrue(selected["backend"])
        self.assertFalse(selected["backend_full"])
        self.assertEqual(selected["backend_tests"], {
            "backend/tests/test_materials.py", "backend/tests/test_requirements.py",
        })

    def test_backend_test_change_runs_that_test_module(self):
        selected = select(["backend/tests/test_materials.py"])
        self.assertEqual(selected["backend_tests"], {"backend/tests/test_materials.py"})
        self.assertFalse(selected["backend_full"])

    def test_unknown_helper_requires_mapping_and_deleted_test_does_not_run_full(self):
        with self.assertRaisesRegex(ValueError, "conftest.py"):
            select(["backend/tests/conftest.py"])
        selected = select(["backend/tests/test_deleted_module.py"])
        self.assertFalse(selected["backend"])
        self.assertFalse(selected["backend_full"])

    def test_shared_contract_change_runs_boundary_regression(self):
        selected = select(["backend/app/domain.py"])
        self.assertFalse(selected["backend_full"])
        self.assertIn("backend/tests/test_domain_service.py", selected["backend_tests"])
        self.assertNotIn("backend/tests/test_static_analysis.py", selected["backend_tests"])

    def test_named_parameter_changes_select_expression_and_public_consumers(self):
        selected = select(["backend/app/expressions.py"])
        self.assertEqual(selected["backend_tests"], {
            "backend/tests/test_expressions.py", "backend/tests/test_named_parameters_api.py",
        })
        self.assertEqual(selected["browser_tests"], {"e2e/named-parameters.pw.ts"})
        self.assertFalse(any(selected[key] for key in ("full", "backend_full", "solver", "frontend", "browser_full")))
        for module in ("domain.py", "service.py", "agent.py"):
            with self.subTest(module=module):
                selected = select(["backend/app/" + module])
                self.assertIn("backend/tests/test_named_parameters_api.py", selected["backend_tests"])
                self.assertIn("e2e/named-parameters.pw.ts", selected["browser_tests"])
                self.assertFalse(selected["backend_full"])

    def test_backend_route_change_also_runs_browser_regression(self):
        selected = select(["backend/app/main.py"])
        self.assertTrue(selected["backend"])
        self.assertTrue(selected["browser"])
        self.assertFalse(selected["frontend"])

    def test_model_analysis_tools_keep_explicit_backend_boundaries(self):
        for module in ("agent.py", "service.py", "store.py"):
            with self.subTest(module=module):
                selected = select(["backend/app/" + module])
                self.assertIn("backend/tests/test_agent_analysis.py", selected["backend_tests"])
                if module == "store.py":
                    self.assertIn("backend/tests/test_analysis_task_receipts.py", selected["backend_tests"])
                self.assertFalse(any(selected[key] for key in ("full", "backend_full", "solver", "frontend", "browser_full")))
        selected = select(["backend/tests/test_agent_analysis.py", "backend/tests/test_analysis_task_receipts.py"])
        self.assertEqual(selected["backend_tests"], {
            "backend/tests/test_agent_analysis.py", "backend/tests/test_analysis_task_receipts.py",
        })
        self.assertFalse(any(selected[key] for key in ("full", "solver", "frontend", "browser")))

    def test_shell_pull_correction_selects_exact_step_and_template_consumers(self):
        selected = select(["backend/app/cad.py"])
        self.assertTrue({"backend/tests/test_shell_pull_direction.py", "backend/tests/test_template_topology.py",
                         "backend/tests/test_template_references.py", "backend/tests/test_lid_topology.py",
                         "backend/tests/test_opening_topology.py", "backend/tests/test_opening_references.py",
                         "backend/tests/test_locator_topology.py", "backend/tests/test_locator_references.py"}
                        <= selected["backend_tests"])
        self.assertFalse(any(selected[key] for key in ("full", "backend_full", "solver", "frontend", "browser_full")))
        selected = select(["backend/tests/test_shell_pull_direction.py"])
        self.assertEqual(selected["backend_tests"], {"backend/tests/test_shell_pull_direction.py"})
        self.assertFalse(any(selected[key] for key in ("full", "solver", "frontend", "browser")))

    def test_suppression_selects_real_geometry_and_public_boundaries(self):
        for module in ("domain.py", "service.py", "agent.py", "cad.py", "store.py", "rules.py", "bom.py", "dynamics.py"):
            with self.subTest(module=module):
                selected = select(["backend/app/" + module])
                self.assertTrue({"backend/tests/test_feature_suppression_api.py",
                                 "backend/tests/test_feature_suppression_boundaries.py"} <= selected["backend_tests"])
                self.assertIn("e2e/feature-suppression.pw.ts", selected["browser_tests"])
                self.assertFalse(any(selected[key] for key in ("full", "backend_full", "solver", "browser_full")))

    def test_solver_only_change_skips_application_tests(self):
        selected = select(["scripts/solvers/chrono_worker.py"])
        self.assertTrue(selected["solver"])
        self.assertEqual(selected["solver_tests"], {"test_baselines.py", "test_pendulum_baseline.py"})
        self.assertFalse(selected["backend"])
        self.assertFalse(selected["frontend"])

    def test_pendulum_changes_select_only_the_new_solver_tests(self):
        for path in ("scripts/solvers/chrono_pendulum_baseline.py", "scripts/solvers/test_pendulum_baseline.py"):
            with self.subTest(path=path):
                selected = select([path])
                self.assertEqual(selected["solver_tests"], {"test_pendulum_baseline.py"})
                self.assertTrue(selected["solver"])
                self.assertFalse(any(selected[key] for key in ("full", "backend", "frontend", "browser")))

    def test_existing_solver_boundaries_stay_targeted_and_unknown_helpers_fail(self):
        for path in ("scripts/solvers/static_analysis_worker.py", "scripts/solvers/chrono-linux-64.lock"):
            with self.subTest(path=path):
                selected = select([path])
                self.assertEqual(selected["solver_tests"], {"test_baselines.py"})
                self.assertFalse(selected["full"])
        with self.assertRaisesRegex(ValueError, "SOLVER_TESTS"):
            select(["scripts/solvers/new_helper.py"])
        self.assertFalse(select(["scripts/solvers/test_deleted_baseline.py"])["solver"])

    def test_pendulum_cad_and_solver_changes_select_each_subsystem_target(self):
        selected = select(["scripts/solvers/chrono_pendulum_baseline.py", "scripts/solvers/test_pendulum_baseline.py",
                           "backend/tests/test_p85_pendulum_cad.py"])
        self.assertEqual(selected["solver_tests"], {"test_pendulum_baseline.py"})
        self.assertEqual(selected["backend_tests"], {"backend/tests/test_p85_pendulum_cad.py"})
        self.assertFalse(any(selected[key] for key in ("full", "backend_full", "frontend", "browser")))

    def test_solver_targets_are_serialized_to_github_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with patch("sys.argv", ["ci_changed_tests.py", "--files", "scripts/solvers/chrono_worker.py",
                                    "--github-output", str(output)]):
                main()
            values = dict(line.split("=", 1) for line in output.read_text().splitlines())
            self.assertEqual(values["solver_tests"], "test_baselines.py,test_pendulum_baseline.py")
            self.assertEqual(values["solver"], "true")
            self.assertEqual(values["full"], "false")

    def test_suppression_drawing_boundary_uses_pdf_runtime(self):
        for path in ("backend/app/drawing.py", "backend/tests/test_feature_suppression_boundaries.py"):
            with self.subTest(path=path):
                selected = select([path])
                self.assertIn("backend/tests/test_feature_suppression_boundaries.py", selected["backend_tests"])
                self.assertTrue(selected["backend_pdf"])
                self.assertFalse(selected["backend_full"])

    def test_feature_history_selects_order_material_and_public_regressions(self):
        for module in ("cad.py", "domain.py", "service.py", "agent.py"):
            with self.subTest(module=module):
                selected = select(["backend/app/" + module])
                self.assertTrue({"backend/tests/test_feature_history_order.py",
                                 "backend/tests/test_feature_history_order_api.py"} <= selected["backend_tests"])
                self.assertIn("e2e/feature-history-order.pw.ts", selected["browser_tests"])
                self.assertFalse(any(selected[key] for key in ("full", "backend_full", "solver", "browser_full")))

    def test_rollback_selects_cursor_geometry_and_delivery_boundaries(self):
        for module in ("cad.py", "domain.py", "service.py", "agent.py", "store.py"):
            with self.subTest(module=module):
                selected = select(["backend/app/" + module])
                self.assertTrue({"backend/tests/test_feature_rollback_contract.py",
                                 "backend/tests/test_feature_rollback_api.py",
                                 "backend/tests/test_feature_rollback_cad.py"} <= selected["backend_tests"])
                self.assertIn("e2e/feature-rollback.pw.ts", selected["browser_tests"])
                self.assertFalse(any(selected[key] for key in ("full", "backend_full", "solver", "browser_full")))
        for module in ("drawing.py", "sketch_projection.py", "rules.py", "bom.py", "dynamics.py",
                       "static_analysis.py", "static_loads.py"):
            with self.subTest(module=module):
                selected = select(["backend/app/" + module])
                self.assertIn("backend/tests/test_feature_rollback_boundaries.py", selected["backend_tests"])
                self.assertTrue(selected["backend_pdf"])
                self.assertIn("e2e/feature-rollback.pw.ts", selected["browser_tests"])
                self.assertFalse(selected["backend_full"])

    def test_ci_and_local_runner_changes_only_run_infrastructure_checks(self):
        selected = select([".github/workflows/ci.yml", "Makefile", "scripts/ci_changed_tests.py",
                           "scripts/test_ci_changed_tests.py"])
        self.assertTrue(selected["checks"])
        self.assertFalse(any(selected[key] for key in ("full", "backend", "solver", "frontend", "browser")))

    def test_unknown_source_requires_mapping_instead_of_full_or_silent_skip(self):
        for path in ("deploy_app.py", "scripts/new_script.py", "backend/app/new_module.py"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, path):
                select([path])

    def test_native_history_build_selects_its_boundary_without_other_subsystems(self):
        selected = select(["backend/native/generated.cxx", "backend/native/module.cxx", "backend/native/step_entities.cxx",
                           "scripts/build-native-topology-history.py", ".gitignore"])
        self.assertEqual(selected["backend_tests"], {
            "backend/tests/test_native_history_build.py", "backend/tests/test_vertex_split_topology.py",
            "backend/tests/test_hollow_topology.py", "backend/tests/test_step_writer_history.py",
        })
        self.assertFalse(any(selected[key] for key in ("full", "backend_full", "frontend", "browser", "solver")))
        self.assertTrue(selected["checks"])

    def test_push_diff_uses_before_and_head(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_BEFORE": "before",
                                    "GITHUB_SHA": "head"}, clear=True), \
                patch("scripts.ci_changed_tests.subprocess.run",
                      return_value=SimpleNamespace(stdout="frontend/src/App.tsx\0")) as run:
            paths, force_full = changed_paths_from_environment()
        self.assertEqual(paths, ["frontend/src/App.tsx"])
        self.assertFalse(force_full)
        self.assertEqual(run.call_args.args[0], ["git", "diff", "--name-only", "--no-renames", "-z", "before", "head", "--"])

    def test_pull_request_diff_uses_base_and_head_merge_base(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_PR_BASE_SHA": "base",
                                    "GITHUB_PR_HEAD_SHA": "head"}, clear=True), \
                patch("scripts.ci_changed_tests.subprocess.run",
                      return_value=SimpleNamespace(stdout="docs/validation.md\0")) as run:
            paths, force_full = changed_paths_from_environment()
        self.assertEqual(paths, ["docs/validation.md"])
        self.assertFalse(force_full)
        self.assertEqual(run.call_args.args[0], ["git", "diff", "--name-only", "--no-renames", "-z", "base...head", "--"])

    def test_manual_run_defaults_to_changed_checks(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_dispatch"}, clear=True), \
                patch("scripts.ci_changed_tests.git_paths", return_value=["docs/validation.md"]) as diff:
            paths, force_full = changed_paths_from_environment()
        self.assertEqual(paths, ["docs/validation.md"])
        self.assertFalse(force_full)
        self.assertIn("HEAD^...HEAD", diff.call_args.args)

    def test_explicit_full_input_runs_all_suites(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_FULL_VALIDATION": "true"}, clear=True):
            paths, force_full = changed_paths_from_environment()
        self.assertEqual(paths, [])
        self.assertTrue(force_full)
        selected = select(paths, force_full)
        self.assertTrue(all(selected[key] for key in ("full", "backend_full", "frontend_full", "browser_full", "solver")))
        self.assertEqual(selected["solver_tests"], {path.name for path in (ROOT / "scripts/solvers").glob("test_*.py")})
        self.assertIn("test_pendulum_baseline.py", selected["solver_tests"])

    def test_missing_ci_base_fails_instead_of_expanding_to_full(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_BEFORE": "0" * 40,
                                    "GITHUB_SHA": "head"}, clear=True), self.assertRaisesRegex(ValueError, "base"):
            changed_paths_from_environment()

    def test_all_current_backend_modules_have_existing_boundary_tests(self):
        for path in (ROOT / "backend/app").glob("*.py"):
            with self.subTest(path=path):
                self.assertIn(path.name, APP_TESTS)
        for names in APP_TESTS.values():
            for name in names:
                self.assertTrue((ROOT / "backend/tests" / name).is_file(), name)

    def test_shared_geometry_has_specific_regressions_and_browser_specs(self):
        selected = select(["backend/app/topology.py"])
        self.assertFalse(selected["backend_full"])
        self.assertIn("backend/tests/test_native_property_binding_failures.py", selected["backend_tests"])
        self.assertNotIn("backend/tests/test_user_management.py", selected["backend_tests"])
        self.assertIn("e2e/solver-weld-loft.pw.ts", selected["browser_tests"])
        self.assertFalse(selected["browser_full"])

    def test_source_history_changes_include_new_loft_and_curved_consumers(self):
        expected = {"backend/tests/test_p93_sweep_loft_sources.py", "backend/tests/test_p93_multi_loft_references.py",
                    "backend/tests/test_p93_curved_source_consumers.py", "backend/tests/test_solver_weld_loft_guards.py",
                    "backend/tests/test_circle_weld_sweep_sources.py"}
        for module in ("cad.py", "topology.py"):
            with self.subTest(module=module):
                selected = select([f"backend/app/{module}"])
                self.assertTrue(expected <= selected["backend_tests"])
                self.assertFalse(selected["backend_full"])
                self.assertFalse(selected["frontend"])
                self.assertIn("e2e/solver-weld-loft.pw.ts", selected["browser_tests"])
                self.assertIn("e2e/circle-weld-sweep.pw.ts", selected["browser_tests"])
        self.assertIn("backend/tests/test_vertex_split_topology.py", select(["backend/app/topology.py"])["backend_tests"])
        self.assertIn("backend/tests/test_topology_signature_rounding.py", select(["backend/app/cad.py"])["backend_tests"])

    def test_section_change_includes_its_public_consumers(self):
        selected = select(["backend/app/sketch_section.py"])
        self.assertIn("backend/tests/test_sketch_line_section_agent.py", selected["backend_tests"])
        self.assertIn("backend/tests/test_sketch_model_section_references.py", selected["backend_tests"])
        self.assertFalse(selected["backend_full"])

    def test_multi_loft_browser_has_explicit_geometry_and_drawing_consumers(self):
        target = "e2e/multi-weld-loft.pw.ts"
        selected = select(["frontend/" + target])
        self.assertEqual(selected["browser_tests"], {target})
        self.assertFalse(any(selected[key] for key in ("backend", "frontend", "solver", "browser_full")))
        for module in ("cad.py", "topology.py", "step_export.py", "step_chart.py", "drawing.py"):
            with self.subTest(module=module):
                self.assertIn(target, select(["backend/app/" + module])["browser_tests"])

    def test_smooth_chart_changes_run_writer_and_public_consumers_only(self):
        selected = select(["backend/app/step_chart.py"])
        self.assertEqual(selected["backend_tests"], {
            "backend/tests/test_step_chart.py", "backend/tests/test_step_chart_export.py",
            "backend/tests/test_step_export.py", "backend/tests/test_p93_multi_loft_references.py",
        })
        self.assertTrue(selected["backend"])
        self.assertTrue(selected["backend_pdf"])
        self.assertEqual(selected["browser_tests"], {"e2e/multi-weld-loft.pw.ts"})
        self.assertFalse(any(selected[key] for key in (
            "full", "backend_full", "frontend", "frontend_full", "browser_full", "solver", "checks",
        )))
        for module in ("cad.py", "topology.py", "step_export.py"):
            with self.subTest(module=module):
                self.assertIn("backend/tests/test_step_chart_export.py", select(["backend/app/" + module])["backend_tests"])
        selected = select(["backend/tests/test_step_chart_export.py"])
        self.assertEqual(selected["backend_tests"], {"backend/tests/test_step_chart_export.py"})
        self.assertFalse(any(selected[key] for key in ("backend_full", "frontend", "browser", "solver")))

    def test_backend_environment_only_expands_backend(self):
        selected = select(["backend/requirements.lock"])
        self.assertTrue(selected["backend_full"])
        self.assertFalse(any(selected[key] for key in ("full", "solver", "frontend", "browser")))

    def test_backup_script_only_selects_backup_test(self):
        selected = select(["scripts/project_backup.py"])
        self.assertEqual(selected["backend_tests"], {"backend/tests/test_backup.py"})
        self.assertFalse(selected["browser"])

    def test_frontend_test_does_not_start_browser(self):
        selected = select(["frontend/src/materials.test.ts"])
        self.assertEqual(selected["frontend_files"], {"src/materials.test.ts"})
        self.assertFalse(selected["frontend_full"])
        self.assertFalse(selected["browser"])

    def test_frontend_feature_source_selects_specific_browser_flow(self):
        selected = select(["frontend/src/sketchEllipse.ts"])
        self.assertEqual(selected["browser_tests"], {"e2e/sketch-ellipse.pw.ts"})

    def test_frontend_entry_html_does_not_run_all_unit_tests(self):
        selected = select(["frontend/index.html"])
        self.assertEqual(selected["frontend_files"], {"./index.html"})
        self.assertFalse(selected["frontend_full"])
        self.assertEqual(selected["browser_tests"], {"e2e/critical-flow.pw.ts"})

    def test_unsupported_paths_cannot_inject_github_output(self):
        for path in ("frontend/src/x\nfull=true", "frontend/a,b.ts", "../other.py", "/tmp/test.py"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                select([path])

    def test_changed_browser_spec_and_shared_helper_are_targeted(self):
        self.assertEqual(select(["frontend/e2e/sketch-ellipse.pw.ts"])["browser_tests"], {"e2e/sketch-ellipse.pw.ts"})
        selected = select(["frontend/e2e/p9-draft-flow.ts"])
        self.assertEqual(selected["browser_tests"], {"e2e/critical-flow.pw.ts"})
        self.assertFalse(selected["frontend"])

    def test_shared_cross_language_fixture_selects_both_consumers(self):
        selected = select(["fixtures/arc-support-creation.json"])
        self.assertEqual(selected["backend_tests"], {"backend/tests/test_arc_support.py"})
        self.assertEqual(selected["frontend_files"], {"../fixtures/arc-support-creation.json"})
        self.assertFalse(selected["browser"])

    def test_multisegment_fixture_and_geometry_select_the_source_regression(self):
        names = {"backend/tests/test_multisegment_profile_topology.py", "backend/tests/test_multisegment_profile_references.py"}
        self.assertEqual(select(["fixtures/multisegment-shared-arc-notch.json"])["backend_tests"], names)
        for module in ("cad.py", "topology.py"):
            self.assertTrue(names <= select([f"backend/app/{module}"])["backend_tests"])

    def test_changed_and_deleted_test_helpers_include_transitive_consumers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tests = root / "backend/tests"
            tests.mkdir(parents=True)
            (tests / "test_first.py").write_text("from auth_helpers import login\n")
            (tests / "test_second.py").write_text("from test_first import fixture\n")
            (tests / "test_unrelated.py").write_text("pass\n")
            with patch("scripts.ci_changed_tests.ROOT", root):
                selected = select(["backend/tests/auth_helpers.py"])
                self.assertEqual(selected["backend_tests"], {"backend/tests/test_first.py", "backend/tests/test_second.py"})
                (tests / "test_first.py").unlink()
                selected = select(["backend/tests/test_first.py"])
                self.assertEqual(selected["backend_tests"], {"backend/tests/test_second.py"})
                self.assertFalse(selected["backend_full"])

    def test_local_diff_includes_staged_unstaged_untracked_and_both_rename_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
            git("init", "-q")
            for name in ("staged.py", "unstaged.py", "old name.py"):
                (root / name).write_text("before\n")
            git("add", ".")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "baseline")
            (root / "staged.py").write_text("after\n")
            git("add", "staged.py")
            (root / "unstaged.py").write_text("after\n")
            git("mv", "old name.py", "new name.py")
            (root / "untracked.py").write_text("new\n")
            with patch("scripts.ci_changed_tests.ROOT", root):
                self.assertEqual(local_changed_paths(), ["new name.py", "old name.py", "staged.py", "unstaged.py", "untracked.py"])

    def test_runner_uses_isolated_backend_and_explicit_frontend_browser_targets(self):
        selected = select(["backend/app/materials.py", "frontend/src/sketchEllipse.ts"])
        with patch("scripts.ci_changed_tests.subprocess.run") as run:
            run_selected(selected)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[0][:2], ["sh", "scripts/test-backend.sh"])
        self.assertIn("backend/tests/test_materials.py", commands[0])
        self.assertEqual(commands[1], ["npx", "vitest", "related", "--run", "--passWithNoTests", "src/sketchEllipse.ts"])
        self.assertEqual(commands[-1], ["npm", "run", "test:e2e", "--", "e2e/sketch-ellipse.pw.ts"])

    def test_solver_runner_executes_only_selected_patterns(self):
        for path, targets in (("scripts/solvers/chrono_pendulum_baseline.py", ["test_pendulum_baseline.py"]),
                              ("scripts/solvers/chrono_worker.py", ["test_baselines.py", "test_pendulum_baseline.py"])):
            with self.subTest(path=path), patch("scripts.ci_changed_tests.subprocess.run") as run:
                run_selected(select([path]))
                self.assertEqual([call.args[0] for call in run.call_args_list], [
                    [str(ROOT / ".venv/bin/python"), "-m", "unittest", "discover", "-s", "scripts/solvers", "-p", target]
                    for target in targets])
                self.assertTrue(all(call.kwargs == {"cwd": ROOT, "check": True} for call in run.call_args_list))

    def test_runner_never_treats_empty_selection_as_full(self):
        with patch("scripts.ci_changed_tests.subprocess.run") as run:
            run_selected(select([]))
            run.assert_not_called()
            for job in ("backend", "solver", "frontend", "browser"):
                selected = select([])
                selected[job] = True
                with self.subTest(job=job), self.assertRaisesRegex(ValueError, "no .*targets|no related files"):
                    run_selected(selected)

    def test_failed_check_stops_remaining_commands(self):
        selected = select(["backend/app/materials.py", "frontend/src/materials.test.ts"])
        with patch("scripts.ci_changed_tests.subprocess.run", side_effect=subprocess.CalledProcessError(1, "test")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                run_selected(selected)
        self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()

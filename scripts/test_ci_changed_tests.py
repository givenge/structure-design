import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.ci_changed_tests import changed_paths_from_environment, select


class ChangedTestSelection(unittest.TestCase):
    def test_documentation_change_skips_code_jobs(self):
        selected = select(["docs/validation.md", "skills/mechanical-product-design/SKILL.md"])
        self.assertFalse(any(selected[key] for key in ("backend", "solver", "frontend", "browser")))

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

    def test_shared_or_deleted_backend_test_file_runs_full_backend(self):
        for path in ("backend/tests/conftest.py", "backend/tests/test_deleted_module.py"):
            with self.subTest(path=path):
                selected = select([path])
                self.assertTrue(selected["backend_full"])

    def test_shared_contract_change_runs_full_backend_regression(self):
        selected = select(["backend/app/domain.py"])
        self.assertTrue(selected["backend_full"])
        self.assertTrue(selected["backend_pdf"])

    def test_backend_route_change_also_runs_browser_regression(self):
        selected = select(["backend/app/main.py"])
        self.assertTrue(selected["backend"])
        self.assertTrue(selected["browser"])
        self.assertFalse(selected["frontend"])

    def test_solver_only_change_skips_application_tests(self):
        selected = select(["scripts/solvers/chrono_worker.py"])
        self.assertTrue(selected["solver"])
        self.assertFalse(selected["backend"])
        self.assertFalse(selected["frontend"])

    def test_ci_workflow_change_runs_full_validation(self):
        selected = select([".github/workflows/ci.yml"])
        self.assertTrue(all(selected[key] for key in ("full", "backend", "solver", "frontend", "browser")))

    def test_unmapped_root_change_falls_back_to_full_validation(self):
        selected = select(["deploy_app.py"])
        self.assertTrue(all(selected[key] for key in ("full", "backend", "solver", "frontend", "browser")))

    def test_push_diff_uses_before_and_head(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_BEFORE": "before",
                                    "GITHUB_SHA": "head"}, clear=True), \
                patch("scripts.ci_changed_tests.subprocess.run",
                      return_value=SimpleNamespace(stdout="frontend/src/App.tsx\n")) as run:
            paths, force_full = changed_paths_from_environment()
        self.assertEqual(paths, ["frontend/src/App.tsx"])
        self.assertFalse(force_full)
        self.assertEqual(run.call_args.args[0], ["git", "diff", "--name-only", "before", "head"])

    def test_pull_request_diff_uses_base_and_head_merge_base(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_PR_BASE_SHA": "base",
                                    "GITHUB_PR_HEAD_SHA": "head"}, clear=True), \
                patch("scripts.ci_changed_tests.subprocess.run",
                      return_value=SimpleNamespace(stdout="docs/validation.md\n")) as run:
            paths, force_full = changed_paths_from_environment()
        self.assertEqual(paths, ["docs/validation.md"])
        self.assertFalse(force_full)
        self.assertEqual(run.call_args.args[0], ["git", "diff", "--name-only", "base...head"])

    def test_manual_run_forces_full_validation(self):
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_dispatch"}, clear=True):
            paths, force_full = changed_paths_from_environment()
        self.assertEqual(paths, [])
        self.assertTrue(force_full)
        self.assertTrue(select(paths, force_full)["full"])


if __name__ == "__main__":
    unittest.main()

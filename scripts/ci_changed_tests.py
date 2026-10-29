#!/usr/bin/env python3
"""Select conservative CI suites from changed repository paths."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path, PurePosixPath


FULL_PIPELINE_PATHS = {
    "Makefile", "scripts/test-backend.sh", "backend/requirements.txt", "backend/requirements.lock",
    "scripts/ci_changed_tests.py", "scripts/test_ci_changed_tests.py",
}
FULL_BACKEND_PATHS = {
    "backend/app/domain.py", "backend/app/service.py", "backend/app/base.py",
    "backend/app/database.py", "backend/tests/test_domain_service.py",
    "backend/tests/auth_helpers.py",
}
PDF_TESTS = {
    "test_api.py", "test_drawing.py", "test_drawing_gdt.py", "test_drawing_integrity.py",
    "test_drawing_sources.py",
}
APP_TESTS = {
    "agent.py": {"test_api.py", "test_attachments.py", "test_tasks.py", "test_requirements.py"},
    "artifact_files.py": {"test_api.py", "test_attachments.py", "test_backup.py", "test_drawing_integrity.py"},
    "assembly_mates.py": {"test_assembly.py"},
    "attachments.py": {"test_attachments.py", "test_api.py", "test_tasks.py"},
    "auth.py": {"test_auth.py", "test_user_management.py"},
    "bom.py": {"test_api.py", "test_requirements.py"},
    "cad.py": {"test_cad.py", "test_sketch.py", "test_sketch_features.py", "test_requirements.py",
               "test_assembly.py", "test_step_import.py"},
    "drawing.py": {"test_drawing.py", "test_drawing_gdt.py", "test_drawing_integrity.py",
                   "test_drawing_sources.py", "test_sketch_features.py", "test_step_import.py"},
    "dynamics.py": {"test_dynamics.py", "test_static_analysis.py", "test_drawing_integrity.py"},
    "main.py": {"test_api.py", "test_auth.py", "test_attachments.py", "test_dynamics.py", "test_static_analysis.py",
                "test_step_import.py", "test_tasks.py", "test_project_management.py", "test_user_management.py"},
    "materials.py": {"test_materials.py", "test_requirements.py"},
    "material_catalog.json": {"test_materials.py", "test_requirements.py"},
    "project_document.py": {"test_project_document.py", "test_requirements.py", "test_backup.py", "test_step_import.py"},
    "rules.py": {"test_cad.py", "test_domain_service.py", "test_requirements.py", "test_materials.py"},
    "sketch_solver.py": {"test_sketch.py", "test_sketch_features.py", "test_drawing.py", "test_step_import.py"},
    "static_analysis.py": {"test_static_analysis.py"},
    "static_loads.py": {"test_static_analysis.py"},
    "store.py": {"test_api.py", "test_domain_service.py", "test_tasks.py", "test_store_migrations.py",
                 "test_backup.py", "test_project_management.py", "test_user_management.py", "test_attachments.py",
                 "test_dynamics.py", "test_static_analysis.py"},
}
DOC_PATHS = ("docs/", "skills/")


def select(paths: list[str], force_full: bool = False) -> dict[str, object]:
    result = {
        "full": False, "backend": False, "backend_full": False, "backend_tests": set(),
        "backend_pdf": False, "solver": False, "frontend": False, "browser": False,
    }
    if force_full or any(path.startswith(".github/workflows/") or path in FULL_PIPELINE_PATHS for path in paths):
        result.update(full=True, backend=True, backend_full=True, backend_pdf=True,
                      solver=True, frontend=True, browser=True)
        return result

    for path in paths:
        if path.startswith(DOC_PATHS) or path.endswith((".md", ".rst")):
            continue
        if path.startswith("backend/tests/"):
            if (path in FULL_BACKEND_PATHS or path.startswith("backend/tests/fixtures/")
                    or not PurePosixPath(path).name.startswith("test_") or not Path(path).is_file()):
                result.update(backend=True, backend_full=True, backend_pdf=True)
                continue
            if path.endswith(".py"):
                result["backend"] = True
                result["backend_tests"].add(path)  # type: ignore[union-attr]
                result["backend_pdf"] |= PurePosixPath(path).name in PDF_TESTS  # type: ignore[operator]
                continue
            result.update(backend=True, backend_full=True, backend_pdf=True)
            continue
        if path.startswith("backend/app/"):
            name = PurePosixPath(path).name
            result["backend"] = True
            if name not in APP_TESTS:
                result.update(backend_full=True, backend_pdf=True)
            else:
                result["backend_tests"].update(  # type: ignore[union-attr]
                    f"backend/tests/{test_name}" for test_name in APP_TESTS[name])
                result["backend_pdf"] |= bool(APP_TESTS[name] & PDF_TESTS)  # type: ignore[operator]
            result["browser"] = True
            continue
        if path.startswith("backend/"):
            result.update(backend=True, backend_full=True, backend_pdf=True)
            continue
        if path.startswith("scripts/solvers/"):
            result["solver"] = True
            continue
        if path.startswith("scripts/"):
            result.update(full=True, backend=True, backend_full=True, backend_pdf=True,
                          solver=True, frontend=True, browser=True)
            return result
        if path.startswith("frontend/src/"):
            result.update(frontend=True, browser=True)
            continue
        if path.startswith("frontend/e2e/") or path == "frontend/playwright.config.ts":
            result["browser"] = True
            continue
        if path.startswith("frontend/"):
            result.update(frontend=True, browser=True)
            continue
        # Unknown root-level changes can affect packaging or runtime; run the full safety net.
        result.update(full=True, backend=True, backend_full=True, backend_pdf=True,
                      solver=True, frontend=True, browser=True)
        return result

    return result


def changed_paths_from_environment() -> tuple[list[str], bool]:
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    if event == "workflow_dispatch":
        return [], True
    if event == "pull_request":
        base, head = os.environ.get("GITHUB_PR_BASE_SHA", ""), os.environ.get("GITHUB_PR_HEAD_SHA", "")
        three_dot = True
    elif event == "push":
        base, head = os.environ.get("GITHUB_EVENT_BEFORE", ""), os.environ.get("GITHUB_SHA", "")
        three_dot = False
    else:
        return [], True
    if not base or not head or set(base) == {"0"}:
        return [], True
    revision = f"{base}...{head}" if three_dot else f"{base} {head}"
    changed = subprocess.run(["git", "diff", "--name-only", *revision.split()],
                             check=True, capture_output=True, text=True)
    return [line for line in changed.stdout.splitlines() if line], False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--files", nargs="*", help="Select suites for explicit paths (local use)")
    parser.add_argument("--github-output", help="Append GitHub Actions outputs to this file")
    args = parser.parse_args()
    paths, force_full = (args.files, False) if args.files is not None else changed_paths_from_environment()
    selection = select(paths, force_full)
    selection["backend_tests"] = ",".join(sorted(selection["backend_tests"]))  # type: ignore[arg-type]
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as output:
            for key, value in selection.items():
                if isinstance(value, bool):
                    output.write(f"{key}={'true' if value else 'false'}\n")
                else:
                    output.write(f"{key}={value}\n")
    else:
        print(json.dumps(selection, sort_keys=True))


if __name__ == "__main__":
    main()

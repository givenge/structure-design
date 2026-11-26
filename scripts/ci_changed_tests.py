#!/usr/bin/env python3
"""Select affected checks for local development and CI; full runs are explicit."""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
CHECK_PATHS = {"Makefile", "scripts/ci_changed_tests.py", "scripts/test_ci_changed_tests.py"}
SOLVER_TESTS = {name: {"test_baselines.py"} for name in (
    "chrono_baseline.py", "chrono_mechanism_baseline.py", "run_chrono_container.py",
    "static_mesh_worker.py", "static_analysis_worker.py", "gmsh_calculix_baseline.py",
    "run_static_container.py", "chrono-linux-64.lock", "chrono-linux-aarch64.lock",
    "calculix-linux-64.lock", "calculix-osx-arm64.lock", "gmsh-native-linux-64.lock",
    "gmsh-requirements.txt",
)}
SOLVER_TESTS.update({
    "chrono_worker.py": {"test_baselines.py", "test_pendulum_baseline.py"},
    "chrono_pendulum_baseline.py": {"test_pendulum_baseline.py"},
})
PDF_TESTS = {
    "test_api.py", "test_drawing.py", "test_drawing_gdt.py", "test_drawing_integrity.py",
    "test_drawing_sources.py", "test_p93_multi_loft_references.py",
}
APP_TESTS = {
    "agent.py": {"test_api.py", "test_attachments.py", "test_tasks.py", "test_requirements.py"},
    "artifact_files.py": {"test_api.py", "test_attachments.py", "test_backup.py", "test_drawing_integrity.py"},
    "assembly_mates.py": {"test_assembly.py"},
    "attachments.py": {"test_attachments.py", "test_api.py", "test_tasks.py"},
    "auth.py": {"test_auth.py", "test_user_management.py"},
    "bom.py": {"test_api.py", "test_requirements.py"},
    "cad.py": {"test_cad.py", "test_sketch.py", "test_sketch_features.py", "test_requirements.py",
               "test_assembly.py", "test_step_import.py", "test_step_export.py"},
    "drawing.py": {"test_drawing.py", "test_drawing_gdt.py", "test_drawing_integrity.py",
                   "test_drawing_sources.py", "test_sketch_features.py", "test_step_import.py"},
    "dynamics.py": {"test_dynamics.py", "test_static_analysis.py", "test_drawing_integrity.py"},
    "expressions.py": {"test_expressions.py", "test_named_parameters_api.py"},
    "main.py": {"test_api.py", "test_auth.py", "test_attachments.py", "test_dynamics.py", "test_static_analysis.py",
                "test_step_import.py", "test_tasks.py", "test_project_management.py", "test_user_management.py"},
    "materials.py": {"test_materials.py", "test_requirements.py"},
    "material_catalog.json": {"test_materials.py", "test_requirements.py"},
    "project_document.py": {"test_project_document.py", "test_requirements.py", "test_backup.py", "test_step_import.py"},
    "rules.py": {"test_cad.py", "test_domain_service.py", "test_requirements.py", "test_materials.py"},
    "sketch_solver.py": {"test_sketch.py", "test_sketch_features.py", "test_drawing.py", "test_step_import.py"},
    "static_analysis.py": {"test_static_analysis.py"},
    "static_loads.py": {"test_static_analysis.py"},
    "step_chart.py": {"test_step_chart.py", "test_step_chart_export.py", "test_step_export.py",
                      "test_p93_multi_loft_references.py"},
    "step_export.py": {"test_step_export.py", "test_step_chart_export.py", "test_p93_multi_loft_references.py"},
    "store.py": {"test_api.py", "test_domain_service.py", "test_tasks.py", "test_store_migrations.py",
                 "test_backup.py", "test_project_management.py", "test_user_management.py", "test_attachments.py",
                 "test_dynamics.py", "test_static_analysis.py"},
}
DOC_PATHS = ("docs/", "skills/", ".codegraph/")

SECTION_TESTS = {path.name for path in (ROOT / "backend/tests").glob("test_sketch*section*.py")}
CONTRACT_TESTS = {
    "test_domain_service.py", "test_topology_contract.py", "test_project_document.py",
    "test_sketch_projection_contract.py", "test_sketch_curve_projection_contract.py",
    "test_sketch_section_protocol.py", "test_sketch_line_section_protocol.py",
}
# shortcut: shared modules use boundary suites, add feature regressions when their behavior changes.
APP_TESTS.update({
    "__init__.py": CONTRACT_TESTS,
    "base.py": CONTRACT_TESTS,
    "domain.py": CONTRACT_TESTS,
    "service.py": CONTRACT_TESTS | {"test_api.py", "test_tasks.py", "test_requirements.py", "test_topology_references.py"},
    "database.py": {"test_store_migrations.py", "test_backup.py", "test_auth.py", "test_tasks.py"},
    "topology.py": {
        "test_topology_history.py", "test_topology_iteration.py", "test_topology_contract.py",
        "test_topology_references.py", "test_native_property_binding_failures.py", "test_native_scalar_volume.py",
        "test_exact_cad_properties.py", "test_exact_ellipse_loft.py", "test_loft_topology.py",
        "test_sweep_topology.py", "test_vertex_topology.py",
    },
    "arc_geometry.py": {"test_arc_support.py", "test_sketch_arc_boundaries.py", "test_sketch_circular_review.py",
                        "test_sketch_features.py", "test_sweep_topology.py", "test_coincident_sketch_topology.py",
                        "test_sketch_circular_projection_runtime.py"},
    "sketch_section.py": SECTION_TESTS,
    "sketch_projection.py": SECTION_TESTS | {
        "test_sketch_circular_model_projection_references.py", "test_sketch_circular_projection_runtime.py",
        "test_sketch_circular_projection_sources.py", "test_sketch_curve_projection_contract.py",
        "test_sketch_model_projection_references.py", "test_sketch_projection_contract.py", "test_sketch_projection_runtime.py",
    },
})
for module in ("cad.py", "topology.py"):
    APP_TESTS[module].update({
        "test_p93_sweep_loft_sources.py", "test_p93_multi_loft_references.py", "test_p93_curved_source_consumers.py",
        "test_solver_weld_loft_topology.py", "test_solver_weld_loft_guards.py", "test_step_chart_export.py",
    })
APP_TESTS["topology.py"].add("test_vertex_split_topology.py")
APP_TESTS["topology.py"].add("test_multisegment_profile_topology.py")
APP_TESTS["cad.py"].add("test_multisegment_profile_topology.py")
for _module in ("cad.py", "topology.py"):
    APP_TESTS[_module].add("test_multisegment_profile_references.py")
APP_TESTS["cad.py"].add("test_solver_weld_sweep_guards.py")
APP_TESTS["cad.py"].add("test_topology_signature_rounding.py")
APP_TESTS["drawing.py"].update({"test_step_line_drawing.py", "test_step_bezier_drawing.py"})
APP_TESTS["drawing.py"].add("test_feature_suppression_boundaries.py")
PDF_TESTS.add("test_feature_suppression_boundaries.py")
for _module in ("domain.py", "service.py", "agent.py"):
    APP_TESTS[_module].add("test_named_parameters_api.py")
for _module in ("domain.py", "service.py", "agent.py", "cad.py", "store.py", "rules.py", "bom.py", "dynamics.py"):
    APP_TESTS[_module].update({"test_feature_suppression_api.py", "test_feature_suppression_boundaries.py"})
for _module in ("cad.py", "topology.py"):
    APP_TESTS[_module].update({"test_circle_weld_sweep_sources.py", "test_precise_planar_ellipse.py",
                              "test_precise_planar_ellipse_guards.py"})
for _module in ("cad.py", "domain.py", "service.py", "agent.py"):
    APP_TESTS[_module].update({"test_feature_history_order.py", "test_feature_history_order_api.py"})
for _module in ("cad.py", "domain.py", "service.py", "agent.py", "store.py"):
    APP_TESTS[_module].update({"test_feature_rollback_contract.py", "test_feature_rollback_api.py",
                              "test_feature_rollback_cad.py"})
for _module in ("cad.py", "domain.py", "service.py", "store.py", "drawing.py", "sketch_projection.py",
                "rules.py", "bom.py", "dynamics.py", "static_analysis.py", "static_loads.py"):
    APP_TESTS[_module].add("test_feature_rollback_boundaries.py")
PDF_TESTS.add("test_feature_rollback_boundaries.py")
for _module in ("agent.py", "service.py", "store.py"):
    APP_TESTS[_module].add("test_agent_analysis.py")
APP_TESTS["store.py"].add("test_analysis_task_receipts.py")
APP_TESTS["cad.py"].update({"test_shell_pull_direction.py", "test_template_topology.py", "test_template_references.py",
                          "test_lid_topology.py", "test_opening_topology.py", "test_opening_references.py",
                          "test_locator_topology.py", "test_locator_references.py"})
ENCLOSURE_TESTS = {"test_boss_topology.py", "test_cad.py", "test_cnc_topology.py", "test_drawing.py",
                   "test_flange_topology.py", "test_lid_topology.py", "test_opening_topology.py", "test_rib_topology.py"}
BROWSER_APP_TESTS = {
    "main.py": {"critical-flow"}, "auth.py": {"critical-flow"}, "service.py": {"critical-flow"},
    "domain.py": {"critical-flow"}, "base.py": {"critical-flow"}, "store.py": {"critical-flow"},
    "cad.py": {"critical-flow", "solver-weld-loft"}, "drawing.py": {"critical-flow"},
    "topology.py": {"derived-points", "solver-weld", "solver-weld-loft", "solver-weld-sweep"},
    "arc_geometry.py": {"sketch-arc-curve-boundaries"},
    "sketch_solver.py": {"critical-flow"},
    "sketch_projection.py": {"sketch-model-projection", "sketch-curve-model-projection", "sketch-model-section"},
    "sketch_section.py": {"sketch-model-section", "sketch-line-section", "sketch-oblique-line-section", "sketch-ellipse-section"},
    "expressions.py": {"named-parameters"},
}
for _module in ("domain.py", "service.py", "agent.py"):
    BROWSER_APP_TESTS.setdefault(_module, set()).add("named-parameters")
for _module in ("domain.py", "service.py", "agent.py", "cad.py", "store.py", "rules.py", "bom.py", "dynamics.py"):
    BROWSER_APP_TESTS.setdefault(_module, set()).add("feature-suppression")
BROWSER_APP_TESTS["cad.py"].add("circle-weld-sweep")
BROWSER_APP_TESTS["topology.py"].add("circle-weld-sweep")
for _module in ("cad.py", "domain.py", "service.py", "agent.py", "store.py", "drawing.py", "sketch_projection.py",
                "rules.py", "bom.py", "dynamics.py", "static_analysis.py", "static_loads.py"):
    BROWSER_APP_TESTS.setdefault(_module, set()).add("feature-rollback")
for _module in ("cad.py", "topology.py", "step_export.py", "step_chart.py", "drawing.py"):
    BROWSER_APP_TESTS.setdefault(_module, set()).add("multi-weld-loft")
for _module in ("cad.py", "domain.py", "service.py", "agent.py"):
    BROWSER_APP_TESTS.setdefault(_module, set()).add("feature-history-order")


def backend_test_consumers(names: set[str]) -> set[str]:
    """Include tests that import changed test helpers or shared test fixtures."""
    sources = list((ROOT / "backend/tests").glob("*.py"))
    modules = {PurePosixPath(name).stem for name in names}
    imports = {}
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imports[path.stem] = {
            node.module.rsplit(".", 1)[-1] for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        } | {alias.name.rsplit(".", 1)[-1] for node in ast.walk(tree)
             if isinstance(node, ast.Import) for alias in node.names}
    while True:
        consumers = {name for name, dependencies in imports.items() if dependencies & modules}
        if consumers <= modules:
            break
        modules |= consumers
    return {f"backend/tests/{path.name}" for path in sources
            if path.stem in modules and path.name.startswith("test_")}


def browser_test_consumers(path: str) -> set[str]:
    modules = {PurePosixPath(path).stem}
    sources = list((ROOT / "frontend/e2e").glob("*.ts"))
    while True:
        consumers = {source.stem for source in sources if any(
            PurePosixPath(value).stem in modules
            for value in re.findall(r'from\s+[\"\']\./([^\"\']+)[\"\']', source.read_text(encoding="utf-8")))}
        if consumers <= modules:
            break
        modules |= consumers
    return {f"e2e/{source.name}" for source in sources if source.stem in modules and source.name.endswith(".pw.ts")}


def select(paths: list[str], force_full: bool = False) -> dict[str, object]:
    result = {
        "full": False, "backend": False, "backend_full": False, "backend_tests": set(),
        "backend_pdf": False, "solver": False, "solver_tests": set(), "frontend": False, "browser": False,
        "checks": False, "frontend_full": False, "frontend_files": set(),
        "browser_full": False, "browser_tests": set(),
    }
    if force_full:
        result.update(full=True, backend=True, backend_full=True, backend_pdf=True,
                      solver=True, frontend=True, browser=True, checks=True, frontend_full=True, browser_full=True)
        result["solver_tests"] = {path.name for path in (ROOT / "scripts/solvers").glob("test_*.py")}
        return result

    tests = set()
    changed_tests = set()
    for path in paths:
        path = PurePosixPath(path).as_posix()
        if PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts or any(char in path for char in "\r\n,"):
            raise ValueError(f"Unsupported repository path: {path!r}")
        if path.startswith(".github/workflows/") or path in CHECK_PATHS:
            result["checks"] = True
            continue
        if path.startswith("skills/") and PurePosixPath(path).name == "SKILL.md":
            tests.update(APP_TESTS["agent.py"])
            continue
        if path.startswith(DOC_PATHS) or path.endswith((".md", ".rst")):
            continue
        if path.startswith("backend/native/") or path in {"scripts/build-native-topology-history.py", ".gitignore"}:
            tests.update({"test_native_history_build.py", "test_vertex_split_topology.py", "test_hollow_topology.py",
                          "test_step_writer_history.py"})
            result["checks"] |= path == ".gitignore"
            continue
        if path.startswith("backend/tests/"):
            if path == "backend/tests/fixtures/enclosure.json":
                changed_tests.update(ENCLOSURE_TESTS)
            elif PurePosixPath(path).name.startswith("test_") and path.endswith(".py"):
                changed_tests.add(PurePosixPath(path).name)
            elif path in {"backend/tests/auth_helpers.py", "backend/tests/sketch_fixtures.py"}:
                changed_tests.add(PurePosixPath(path).name)
            else:
                raise ValueError(f"No affected-test mapping for {path}; add its consumers to scripts/ci_changed_tests.py")
            continue
        if path.startswith("backend/app/"):
            name = path.removeprefix("backend/app/")
            if name not in APP_TESTS:
                raise ValueError(f"No affected-test mapping for {path}; add its consumers to APP_TESTS")
            tests.update(APP_TESTS[name])
            result["browser_tests"].update(f"e2e/{name}.pw.ts" for name in BROWSER_APP_TESTS.get(name, set()))
            continue
        if path in {"backend/requirements.txt", "backend/requirements.lock", "pytest.ini", "scripts/test-backend.sh"}:
            # Environment changes affect this entire subsystem, not frontend/browser/solver jobs.
            result.update(backend=True, backend_full=True, backend_pdf=True)
            continue
        if path == "scripts/project_backup.py":
            tests.add("test_backup.py")
            continue
        if path.startswith("scripts/solvers/"):
            name = path.removeprefix("scripts/solvers/")
            if name.startswith("test_") and name.endswith(".py"):
                if (ROOT / path).is_file():
                    result["solver_tests"].add(name)
            elif name in SOLVER_TESTS:
                result["solver_tests"].update(SOLVER_TESTS[name])
            else:
                raise ValueError(f"No affected-test mapping for {path}; add its consumers to SOLVER_TESTS")
            continue
        if path in {"scripts/dev.sh", ".gitignore"}:
            result["checks"] = True
            continue
        if path == "fixtures/arc-support-creation.json":
            tests.add("test_arc_support.py")
            result["frontend_files"].add("../fixtures/arc-support-creation.json")
            continue
        if path == "fixtures/multisegment-shared-arc-notch.json":
            tests.update({"test_multisegment_profile_topology.py", "test_multisegment_profile_references.py"})
            continue
        if path.startswith("frontend/src/"):
            result["frontend_files"].add(path.removeprefix("frontend/"))
            if not path.endswith((".test.ts", ".test.tsx", ".fixture.ts")):
                stem = PurePosixPath(path).stem
                feature = re.sub(r"(?<!^)(?=[A-Z])", "-", stem).lower()
                spec = f"e2e/{feature}.pw.ts"
                # shortcut: shared UI gets a smoke flow; include feature specs in behavior-changing edits.
                result["browser_tests"].add(spec if (ROOT / "frontend" / spec).is_file() else "e2e/critical-flow.pw.ts")
            continue
        if path.startswith("frontend/e2e/"):
            consumers = browser_test_consumers(path)
            if not consumers and (ROOT / path).is_file():
                raise ValueError(f"No browser consumers for {path}; register its specs")
            result["browser_tests"].update(consumers)
            continue
        if path == "frontend/playwright.config.ts":
            result["browser_full"] = True
            continue
        if path.startswith("frontend/"):
            result["frontend"] = True
            if path in {"frontend/package.json", "frontend/package-lock.json", "frontend/vite.config.ts", "frontend/tsconfig.json"}:
                result["frontend_full"] = True
            else:
                result["frontend_files"].add("./" + path.removeprefix("frontend/"))
            if path in {"frontend/package.json", "frontend/package-lock.json"}:
                result["browser_full"] = True
            else:
                result["browser_tests"].add("e2e/critical-flow.pw.ts")
            continue
        raise ValueError(f"No affected-test mapping for {path}; register its checks before running validation")

    missing = [name for name in tests if not (ROOT / "backend/tests" / name).is_file()]
    if missing:
        raise ValueError(f"Mapped tests no longer exist; update APP_TESTS: {', '.join(sorted(missing))}")
    missing_solver = [name for name in result["solver_tests"] if not (ROOT / "scripts/solvers" / name).is_file()]
    if missing_solver:
        raise ValueError(f"Mapped solver tests no longer exist; update SOLVER_TESTS: {', '.join(sorted(missing_solver))}")
    result["solver"] = bool(result["solver_tests"])
    result["backend_tests"] = {f"backend/tests/{name}" for name in tests}
    if changed_tests:
        result["backend_tests"].update(backend_test_consumers(changed_tests))
    if result["backend_tests"]:
        result["backend"] |= bool(result["backend_tests"])
        result["backend_pdf"] |= any(PurePosixPath(path).name in PDF_TESTS for path in result["backend_tests"])
    result["frontend"] |= bool(result["frontend_files"])
    result["browser"] = result["browser_full"] or bool(result["browser_tests"])
    return result


def git_paths(*args: str) -> list[str]:
    changed = subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True)
    return [path for path in changed.stdout.split("\0") if path]


def local_changed_paths(base: str = "HEAD") -> list[str]:
    # --no-renames keeps both paths so removal and addition each retain their consumers.
    return sorted(set(git_paths("diff", "--name-only", "--no-renames", "-z", base, "--")
                      + git_paths("ls-files", "--others", "--exclude-standard", "-z")))


def changed_paths_from_environment() -> tuple[list[str], bool]:
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    if os.environ.get("GITHUB_FULL_VALIDATION") == "true":
        return [], True
    if event == "pull_request":
        base, head = os.environ.get("GITHUB_PR_BASE_SHA", ""), os.environ.get("GITHUB_PR_HEAD_SHA", "")
        revisions = [f"{base}...{head}"]
    elif event == "push":
        base, head = os.environ.get("GITHUB_EVENT_BEFORE", ""), os.environ.get("GITHUB_SHA", "")
        revisions = [base, head]
    elif event == "workflow_dispatch":
        base, head = os.environ.get("GITHUB_DIFF_BASE") or "HEAD^", os.environ.get("GITHUB_SHA") or "HEAD"
        revisions = [f"{base}...{head}"]
    elif not event:
        return local_changed_paths(), False
    else:
        raise ValueError(f"Unsupported GitHub event: {event}")
    if not base or not head or set(base) == {"0"}:
        raise ValueError("Missing comparison base; supply a base or explicitly request --full")
    return git_paths("diff", "--name-only", "--no-renames", "-z", *revisions, "--"), False


def run_selected(selection: dict[str, object]) -> None:
    commands = []
    if selection["checks"]:
        commands.extend([
            ([sys.executable, "-m", "unittest", "scripts.test_ci_changed_tests", "-q"], ROOT),
            (["sh", "-n", "scripts/test-backend.sh"], ROOT),
            (["sh", "-n", "scripts/dev.sh"], ROOT),
        ])
    if selection["backend"]:
        targets = ["backend/tests"] if selection["backend_full"] else sorted(selection["backend_tests"])
        if not targets:
            raise ValueError("Selected backend validation has no test targets")
        commands.append((["sh", "scripts/test-backend.sh", *targets, "-q", "--tb=short"], ROOT))
    if selection["solver"]:
        targets = sorted(selection["solver_tests"])
        if not targets:
            raise ValueError("Selected solver validation has no test targets")
        for target in targets:
            commands.append(([str(ROOT / ".venv/bin/python"), "-m", "unittest", "discover", "-s", "scripts/solvers", "-p", target], ROOT))
    if selection["frontend"]:
        targets = sorted(selection["frontend_files"])
        if not selection["frontend_full"] and not targets:
            raise ValueError("Selected frontend validation has no related files")
        command = ["npm", "test"] if selection["frontend_full"] else ["npx", "vitest", "related", "--run", "--passWithNoTests", *targets]
        commands.extend([(command, ROOT / "frontend"), (["npm", "run", "build"], ROOT / "frontend")])
    if selection["browser"]:
        targets = sorted(selection["browser_tests"])
        if not selection["browser_full"] and not targets:
            raise ValueError("Selected browser validation has no test targets")
        commands.append((["npm", "run", "test:e2e", "--", *([] if selection["browser_full"] else targets)], ROOT / "frontend"))
    for command, cwd in commands:
        print(f"[{cwd.relative_to(ROOT)}] {shlex.join(command)}", flush=True)
        subprocess.run(command, cwd=cwd, check=True)
    if not commands:
        print("No affected checks selected.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--files", nargs="*", help="Select checks for explicit repository paths")
    parser.add_argument("--base", help="Compare local staged, unstaged and untracked changes against this ref")
    parser.add_argument("--full", action="store_true", help="Explicitly run all validation")
    parser.add_argument("--run", action="store_true", help="Run selected checks (otherwise only print the plan)")
    parser.add_argument("--github-output", help="Append GitHub Actions outputs to this file")
    args = parser.parse_args()
    try:
        if args.full:
            paths, force_full = [], True
        elif args.files is not None:
            paths, force_full = args.files, False
        elif args.base:
            paths, force_full = local_changed_paths(args.base), False
        else:
            paths, force_full = changed_paths_from_environment()
        selection = select(paths, force_full)
        output_values = {key: ",".join(sorted(value)) if isinstance(value, set) else value
                         for key, value in selection.items()}
        if args.github_output:
            with open(args.github_output, "a", encoding="utf-8") as output:
                for key, value in output_values.items():
                    output.write(f"{key}={str(value).lower() if isinstance(value, bool) else value}\n")
        else:
            print(json.dumps(output_values, sort_keys=True), flush=True)
        if args.run:
            run_selected(selection)
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Validation selection failed: {error}\n")


if __name__ == "__main__":
    main()

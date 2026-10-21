"""Real Gmsh C3D10 mesh and CalculiX tensile-bar check, in SI units."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


LENGTH, WIDTH, HEIGHT = 0.1, 0.01, 0.01
YOUNG, POISSON, TRACTION = 210e9, 0.3, 1e6


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_elements(deck):
    elements = {}
    active = False
    for line in deck.splitlines():
        if line.startswith("*"):
            active = line.upper().startswith("*ELEMENT")
            if active:
                require("TYPE=C3D10" in line.upper(), "Expected only C3D10 elements")
        elif active and line.strip():
            values = [int(value) for value in line.split(",")]
            require(len(values) == 11, "Invalid C3D10 connectivity")
            elements[values[0]] = values[1:]
    require(bool(elements), "Mesh contains no C3D10 elements")
    return elements


def read_results(text):
    results = {"displacements": [], "forces": [], "stresses": []}
    active = None
    for line in text.splitlines():
        stripped = line.strip().lower()
        if not stripped:
            continue
        if stripped[0].isalpha():
            active = next((key for key in results if stripped.startswith(key + " (")), None)
        elif active:
            values = [float(value.replace("D", "E")) for value in line.split()]
            require(all(math.isfinite(value) for value in values), "Non-finite solver result")
            require(len(values) == (8 if active == "stresses" else 4), "Malformed solver result")
            results[active].append(values)
    require(all(results.values()), "Solver result is missing displacement, force or stress rows")
    return results


def check_results(results, right_nodes, left_nodes, element_ids):
    displacement = results["displacements"]
    forces = results["forces"]
    stress = results["stresses"]
    require(len(displacement) == len(right_nodes) and {row[0] for row in displacement} == set(right_nodes),
            "Incomplete or duplicate loaded-face displacement")
    require(len(forces) == len(left_nodes) and {row[0] for row in forces} == set(left_nodes),
            "Incomplete or duplicate support reaction")
    expected_points = {(tag, point) for tag in element_ids for point in range(1, 5)}
    require(len(stress) == len(expected_points) and {(row[0], row[1]) for row in stress} == expected_points,
            "Incomplete or duplicate C3D10 integration-point stress")
    expected_extension = TRACTION * LENGTH / YOUNG
    expected_force = TRACTION * WIDTH * HEIGHT
    extension_error = max(abs(row[1] / expected_extension - 1) for row in displacement)
    stress_error = max(max(abs(row[2] / TRACTION - 1), *(abs(value) / TRACTION for value in row[3:]))
                       for row in stress)
    reaction = [sum(row[i] for row in forces) for i in (1, 2, 3)]
    balance_error = math.hypot(reaction[0] + expected_force, reaction[1], reaction[2]) / expected_force
    errors = {"extension_relative_error": extension_error, "stress_relative_error": stress_error,
              "force_balance_relative_error": balance_error}
    require(all(value <= 0.01 for value in errors.values()), f"Tensile baseline exceeds 1%: {errors}")
    return {"expected_extension_m": expected_extension, "expected_stress_pa": TRACTION,
            "expected_force_n": expected_force,
            "mean_extension_m": sum(row[1] for row in displacement) / len(displacement),
            "mean_axial_stress_pa": sum(row[2] for row in stress) / len(stress),
            "support_reaction_n": reaction, **errors}


def create_mesh(output):
    import gmsh

    require(gmsh.__version__ == "4.15.2", f"Expected Gmsh 4.15.2, got {gmsh.__version__}")
    gmsh.initialize(["gmsh", "-nopopup"])
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.option.setNumber("Mesh.MeshSizeMin", 0.005)
        gmsh.option.setNumber("Mesh.MeshSizeMax", 0.005)
        gmsh.model.add("tensile_bar")
        volume = gmsh.model.occ.addBox(0, 0, 0, LENGTH, WIDTH, HEIGHT)
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(3, [volume], name="SOLID")
        gmsh.model.mesh.generate(3)
        gmsh.model.mesh.setOrder(2)
        require(list(gmsh.model.mesh.getElementTypes(3)) == [11], "Expected second-order tetrahedra")
        tags, coordinates, _ = gmsh.model.mesh.getNodes()
        nodes = {int(tag): tuple(coordinates[3*i:3*i+3]) for i, tag in enumerate(tags)}
        element_tags, _ = gmsh.model.mesh.getElementsByType(11)
        quality = list(gmsh.model.mesh.getElementQualities(element_tags, "minSJ"))
        require(bool(quality) and min(quality) > 0, "Inverted or degenerate tetrahedron")
        gmsh.write(str(output / "bar.msh"))
        # Gmsh's Abaqus writer applies the C3D10 edge-node ordering conversion.
        gmsh.write(str(output / "bar.inp"))
        return nodes, {"gmsh_version": gmsh.__version__, "node_count": len(nodes),
                       "element_count": len(element_tags), "minimum_scaled_jacobian": min(quality)}
    finally:
        gmsh.finalize()


def prepare_deck(output, nodes):
    path = output / "bar.inp"
    deck = path.read_text()
    elements = read_elements(deck)
    near = lambda a, b: abs(a - b) < 1e-10
    sets = {
        "LEFT": [tag for tag, xyz in nodes.items() if near(xyz[0], 0)],
        "RIGHT": [tag for tag, xyz in nodes.items() if near(xyz[0], LENGTH)],
        "Y0": [tag for tag, xyz in nodes.items() if near(xyz[1], 0)],
        "Z0": [tag for tag, xyz in nodes.items() if near(xyz[2], 0)],
    }
    require(all(sets.values()), "Missing boundary nodes")
    loads = []
    # CalculiX C3D10 faces use these corner nodes; negative pressure pulls outward.
    for tag, node_ids in elements.items():
        for face, corners in enumerate(((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)), 1):
            if all(near(nodes[node_ids[index]][0], LENGTH) for index in corners):
                loads.append(f"{tag},P{face},{-TRACTION}")
    require(bool(loads), "No loaded element faces")
    for name, tags in sets.items():
        deck += f"\n*NSET,NSET={name}\n" + "\n".join(str(tag) for tag in tags) + "\n"
    deck += f"""*MATERIAL,NAME=ELASTIC
*ELASTIC
{YOUNG},{POISSON}
*SOLID SECTION,ELSET=SOLID,MATERIAL=ELASTIC
*BOUNDARY
LEFT,1,1
Y0,2,2
Z0,3,3
*STEP
*STATIC
*DLOAD
""" + "\n".join(loads) + """
*NODE PRINT,NSET=RIGHT
U
*NODE PRINT,NSET=LEFT
RF
*EL PRINT,ELSET=SOLID
S
*NODE FILE
U
*EL FILE
S
*END STEP
"""
    path.write_text(deck)
    return elements, sets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory; existing directories are rejected")
    parser.add_argument("--ccx", default="ccx", help="CalculiX 2.23 executable")
    parser.add_argument("--mesh-only", action="store_true", help="Verify Gmsh only; does not pass the static baseline")
    args = parser.parse_args()
    executable = shutil.which(args.ccx)
    if not args.mesh_only:
        require(executable is not None, f"CalculiX not found: {args.ccx}")
        executable = str(Path(executable).resolve())
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    nodes, mesh = create_mesh(output)
    elements, sets = prepare_deck(output, nodes)
    report = {"case": "SI uniaxial tension, symmetry planes y=0 and z=0", **mesh,
              "static_solver": "not_run", "static_baseline_passed": False}
    if not args.mesh_only:
        env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
        env.pop("DISPLAY", None)
        completed = subprocess.run([executable, "bar"], cwd=output, env=env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        (output / "ccx.log").write_text(completed.stdout)
        require(completed.returncode == 0, f"CalculiX exit {completed.returncode}; see {output / 'ccx.log'}")
        require(re.search(r"Version\s+2\.23\b", completed.stdout) is not None, "Expected CalculiX 2.23 banner")
        require("Job finished" in completed.stdout and "*ERROR" not in completed.stdout.upper(),
                "CalculiX reported failure or did not finish")
        results = read_results((output / "bar.dat").read_text())
        report.update(check_results(results, sets["RIGHT"], sets["LEFT"], elements))
        report.update(static_solver="CalculiX 2.23", static_baseline_passed=True)
    (output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"Baseline failed: {error}", file=sys.stderr)
        sys.exit(1)

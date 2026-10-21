"""Mesh, solve and report one version-bound linear static CalculiX analysis."""

from array import array
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

from static_mesh_worker import run_for_analysis, validate_input


CCX_VERSION = "2.23"
MAX_RESULT_BYTES = 50 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_mesh_deck(path):
    nodes, elements = {}, {}
    section = None
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text:
            continue
        if text.startswith("*"):
            upper = text.upper()
            section = "nodes" if upper == "*NODE" else (
                "elements" if upper.startswith("*ELEMENT") and "TYPE=C3D10" in upper else None)
            continue
        if section is None:
            continue
        values = [item.strip() for item in text.split(",")]
        if section == "nodes":
            require(len(values) == 4, "Gmsh mesh contains a malformed node row")
            tag = int(values[0])
            require(tag not in nodes, "Gmsh mesh contains a duplicate node")
            nodes[tag] = tuple(float(value) for value in values[1:])
        else:
            require(len(values) == 11, "Gmsh mesh contains a malformed C3D10 element")
            tag, connectivity = int(values[0]), [int(value) for value in values[1:]]
            require(tag not in elements and all(node in nodes for node in connectivity),
                    "Gmsh mesh contains a duplicate or invalid C3D10 element")
            elements[tag] = connectivity
    require(bool(nodes) and bool(elements), "Gmsh mesh has no nodes or C3D10 elements")
    return nodes, elements


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _norm(value):
    return math.sqrt(sum(component * component for component in value))


def _tetra_volume(connectivity, nodes):
    a, b, c, d = [nodes[int(node)] for node in connectivity[:4]]
    ab, ac, ad = [_sub(point, a) for point in (b, c, d)]
    return abs(sum(_cross(ab, ac)[axis] * ad[axis] for axis in range(3))) / 6


def _add(target, node, value):
    accumulated = target.setdefault(node, [0.0, 0.0, 0.0])
    for axis in range(3):
        accumulated[axis] += value[axis]


def solve_6(matrix, rhs):
    augmented = [list(matrix[row]) + [rhs[row]] for row in range(6)]
    scale = max(abs(value) for row in matrix for value in row)
    require(scale > 0, "A distributed moment region has no geometric spread")
    for column in range(6):
        pivot = max(range(column, 6), key=lambda row: abs(augmented[row][column]))
        require(abs(augmented[pivot][column]) > scale * 1e-12,
                "A distributed moment region cannot carry all three moment components")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(6):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [augmented[row][index] - factor * augmented[column][index]
                              for index in range(7)]
    return [augmented[row][6] for row in range(6)]


def distribute_moment(node_ids, nodes, moment_nm):
    points = [nodes[node] for node in sorted(set(node_ids))]
    require(len(points) >= 3, "A distributed moment region needs at least three nodes")
    center = [sum(point[axis] for point in points) / len(points) for axis in range(3)]
    length = max(_norm([point[axis] - center[axis] for axis in range(3)]) for point in points)
    require(length > 1e-12, "A distributed moment region has no geometric spread")
    matrix = [[0.0] * 6 for _ in range(6)]
    columns = {}
    for node in sorted(set(node_ids)):
        x, y, z = [(nodes[node][axis] - center[axis]) / length for axis in range(3)]
        node_columns = ([1, 0, 0, 0, z, -y], [0, 1, 0, -z, 0, x], [0, 0, 1, y, -x, 0])
        columns[node] = node_columns
        for vector in node_columns:
            for row in range(6):
                for column in range(6):
                    matrix[row][column] += vector[row] * vector[column]
    scaled_moment = [value / length for value in moment_nm]
    coefficients = solve_6(matrix, [0, 0, 0, *scaled_moment])
    result = {}
    for node, node_columns in columns.items():
        result[node] = [sum(vector[index] * coefficients[index] for index in range(6))
                        for vector in node_columns]
    resultant_force = [sum(value[axis] for value in result.values()) for axis in range(3)]
    resultant_moment = [sum(_cross([nodes[node][axis] - center[axis] for axis in range(3)], value)[axis]
                            for node, value in result.items()) for axis in range(3)]
    force_error = _norm(resultant_force) / max(1.0, _norm(moment_nm) / length)
    moment_error = _norm([resultant_moment[axis] - moment_nm[axis] for axis in range(3)]) / max(1.0, _norm(moment_nm))
    require(force_error <= 1e-8 and moment_error <= 1e-8,
            "Distributed moment forces do not preserve the requested resultant")
    return result


def surface_regions(data, context, nodes, mesh_report):
    triangles_by_surface = {}
    for surface_tag, _, connectivity in context["surface_elements"]:
        if len(connectivity) % 6:
            raise ValueError("Gmsh surface mesh contains a non-quadratic triangle")
        triangles_by_surface.setdefault(surface_tag, []).extend(
            connectivity[offset:offset + 6] for offset in range(0, len(connectivity), 6))
    regions = {}
    for region in data["regions"]:
        triangles = [triangle for tag in context["region_surface_tags"][region["region_id"]]
                     for triangle in triangles_by_surface.get(tag, [])]
        require(bool(triangles), f"Named region {region['region_id']} has no quadratic surface triangles")
        nodes_in_region = set()
        area, first_moment = 0.0, [0.0, 0.0, 0.0]
        for triangle in triangles:
            coordinates = [nodes[int(tag)] for tag in triangle[:3]]
            area_m2 = _norm(_cross([coordinates[1][axis] - coordinates[0][axis] for axis in range(3)],
                                   [coordinates[2][axis] - coordinates[0][axis] for axis in range(3)])) / 2
            centroid = [sum(point[axis] for point in coordinates) / 3 for axis in range(3)]
            area += area_m2
            for axis in range(3):
                first_moment[axis] += area_m2 * centroid[axis]
            nodes_in_region.update(int(node) for node in triangle)
        expected_area = mesh_report["regions"][region["region_id"]]["area_m2"]
        require(area > 0 and math.isclose(area, expected_area, rel_tol=1e-5, abs_tol=1e-12),
                f"Named region {region['region_id']} mesh area does not match its exact B-rep area")
        regions[region["region_id"]] = {
            "area_m2": area, "centroid_m": [value / area for value in first_moment],
            "nodes": nodes_in_region, "triangles": triangles,
        }
    return regions


def prepare_loads(data, regions, nodes, elements):
    loads, totals = {}, {}
    dynamic_connections = {}
    for connection in (data.get("dynamic_snapshot") or {}).get("connections", []):
        dynamic_connections.setdefault(connection["region_id"], []).append(connection)
    for boundary in data["boundaries"]:
        region = regions[boundary["region_id"]]
        kind = boundary["kind"]
        if kind in ("fixed", "displacement"):
            continue
        if kind == "force":
            resultant = boundary["force_n"]
        elif kind == "pressure":
            resultant = [-boundary["pressure_pa"] * component * region["area_m2"]
                         for component in next(item for item in data["regions"]
                                              if item["region_id"] == boundary["region_id"])["normal"]]
        elif kind == "moment":
            couple = distribute_moment(region["nodes"], nodes, boundary["moment_nm"])
            for node, value in couple.items():
                _add(loads, node, value)
            resultant = [0.0, 0.0, 0.0]
        else:
            connections = dynamic_connections.get(boundary["region_id"], [])
            require(bool(connections), f"Dynamic wrench region {boundary['region_id']} has no source connections")
            centroid = region["centroid_m"]
            resultant = [sum(connection["force_n"][axis] for connection in connections) for axis in range(3)]
            applied_moment = [sum(connection["moment_nm"][axis]
                                  + _cross(_sub(connection["point_m"], centroid), connection["force_n"])[axis]
                                  for connection in connections) for axis in range(3)]
        if kind in ("force", "pressure", "dynamic_wrench"):
            distribute_surface_force(region, nodes, resultant, loads)
        centroid = region["centroid_m"]
        if kind == "dynamic_wrench":
            couple = distribute_moment(region["nodes"], nodes, applied_moment)
            for node, value in couple.items():
                _add(loads, node, value)
            total_moment = [applied_moment[axis] + _cross(centroid, resultant)[axis] for axis in range(3)]
        else:
            total_moment = [boundary["moment_nm"][axis] if kind == "moment" else
                            _cross(centroid, resultant)[axis] for axis in range(3)]
        totals[boundary["boundary_id"]] = {"region_id": boundary["region_id"], "kind": kind,
                                           "force_n": list(resultant), "moment_nm": total_moment}
    body_load = (data.get("dynamic_snapshot") or {})
    if body_load and (any(body_load["body_force_n"]) or any(body_load["body_moment_about_com_nm"])):
        # shortcut: preserve the rigid-body inertia wrench with volume weights; use element integration before claiming local stress for high-speed rotation.
        total_volume_weights = {}
        for connectivity in elements.values():
            volume = _tetra_volume(connectivity, nodes)
            require(volume > 0 and math.isfinite(volume), "Dynamic inertia load encountered a degenerate C3D10")
            for node in connectivity:
                total_volume_weights[node] = total_volume_weights.get(node, 0.0) + volume / 10
        weight_sum = sum(total_volume_weights.values())
        require(weight_sum > 0, "Dynamic inertia load has no positive mesh volume")
        force = body_load["body_force_n"]
        center = body_load["center_of_mass_m"]
        body_forces = {}
        for node, weight in total_volume_weights.items():
            _add(body_forces, node, [value * weight / weight_sum for value in force])
        current_moment = [sum(_cross(_sub(nodes[node], center), value)[axis] for node, value in body_forces.items())
                          for axis in range(3)]
        correction = [body_load["body_moment_about_com_nm"][axis] - current_moment[axis] for axis in range(3)]
        couple = distribute_moment(nodes.keys(), nodes, correction)
        for node, value in couple.items():
            _add(body_forces, node, value)
        applied_force = [sum(value[axis] for value in body_forces.values()) for axis in range(3)]
        applied_com_moment = [sum(_cross(_sub(nodes[node], center), value)[axis]
                                  for node, value in body_forces.items())
                              for axis in range(3)]
        require(_norm(_sub(applied_force, force)) <= 1e-8 * max(1.0, _norm(force))
                and _norm(_sub(applied_com_moment, body_load["body_moment_about_com_nm"]))
                <= 1e-8 * max(1.0, _norm(body_load["body_moment_about_com_nm"])),
                "Distributed inertia loads do not preserve their resultant wrench")
        for node, value in body_forces.items():
            _add(loads, node, value)
        totals["dynamic-body-inertia"] = {
            "region_id": "dynamic-body", "kind": "dynamic_body",
            "force_n": list(force),
            "moment_nm": [body_load["body_moment_about_com_nm"][axis]
                          + _cross(center, force)[axis] for axis in range(3)],
        }
    require(bool(loads), "Static boundary conditions produced no nodal load")
    return loads, totals


def distribute_surface_force(region, nodes, resultant, loads):
    # C3D10's consistent uniform surface load is carried by the three midside nodes of each face.
    for triangle in region["triangles"]:
        nodes_per_mid = [int(node) for node in triangle[3:6]]
        area = _norm(_cross([nodes[int(triangle[1])][axis] - nodes[int(triangle[0])][axis]
                             for axis in range(3)],
                           [nodes[int(triangle[2])][axis] - nodes[int(triangle[0])][axis]
                            for axis in range(3)])) / 2
        for node in nodes_per_mid:
            _add(loads, node, [component * area / (3 * region["area_m2"]) for component in resultant])


def _write_set(stream, name, node_ids):
    ordered = sorted(set(node_ids))
    require(bool(ordered), f"Static node set {name} is empty")
    stream.write(f"*NSET,NSET={name}\n")
    for offset in range(0, len(ordered), 16):
        stream.write(",".join(str(node) for node in ordered[offset:offset + 16]) + "\n")


def write_solver_deck(path, data, nodes, elements, regions, loads):
    region_names = {region["region_id"]: f"R{index:03d}"
                    for index, region in enumerate(data["regions"], 1)}
    with path.open("x", encoding="ascii") as stream:
        stream.write("*HEADING\nVersion-bound linear static analysis\n*NODE\n")
        for tag, point in sorted(nodes.items()):
            stream.write(f"{tag},{point[0]:.12g},{point[1]:.12g},{point[2]:.12g}\n")
        stream.write("*ELEMENT,TYPE=C3D10,ELSET=SOLID\n")
        for tag, connectivity in sorted(elements.items()):
            stream.write(f"{tag}," + ",".join(map(str, connectivity)) + "\n")
        _write_set(stream, "ALLNODES", nodes)
        for region_id, region in regions.items():
            _write_set(stream, region_names[region_id], region["nodes"])
        material = data["material"]
        stream.write(f"*MATERIAL,NAME=MAT\n*ELASTIC\n{material['young_modulus_pa']:.12g},{material['poisson_ratio']:.12g}\n")
        stream.write("*SOLID SECTION,ELSET=SOLID,MATERIAL=MAT\n\n*STEP\n*STATIC\n*BOUNDARY\n")
        for boundary in data["boundaries"]:
            name = region_names[boundary["region_id"]]
            if boundary["kind"] == "fixed":
                stream.write(f"{name},1,3,0\n")
            elif boundary["kind"] == "displacement":
                for axis, value in enumerate(boundary["displacement_m"], 1):
                    if value is not None:
                        stream.write(f"{name},{axis},{axis},{value:.12g}\n")
        stream.write("*CLOAD\n")
        for node, vector in sorted(loads.items()):
            for axis, value in enumerate(vector, 1):
                if value:
                    stream.write(f"{node},{axis},{value:.12g}\n")
        stream.write("*NODE PRINT,NSET=ALLNODES\nU\nRF\n*EL PRINT,ELSET=SOLID\nS\n")
        stream.write("*NODE FILE\nU,RF\n*EL FILE\nS\n*END STEP\n")
    return region_names


def read_solver_results(path):
    results = {"displacements": {}, "forces": {}, "stresses": {}}
    active = None
    expected_lengths = {"displacements": 4, "forces": 4, "stresses": 8}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        lower = line.strip().casefold()
        if lower.startswith("displacements ("):
            active = "displacements"
        elif lower.startswith("forces ("):
            active = "forces"
        elif lower.startswith("stresses ("):
            active = "stresses"
        elif active and lower and lower[0].isdigit():
            values = [float(value.replace("D", "E")) for value in line.split()]
            require(len(values) == expected_lengths[active] and all(math.isfinite(value) for value in values),
                    f"CalculiX returned malformed {active}")
            if active == "stresses":
                key = (int(values[0]), int(values[1]))
                require(key not in results[active], "CalculiX returned a duplicate stress integration point")
                results[active][key] = values[2:]
            else:
                key = int(values[0])
                require(key not in results[active], f"CalculiX returned duplicate {active} for node {key}")
                results[active][key] = values[1:]
    require(all(results.values()), "CalculiX results are missing displacement, reaction or stress rows")
    return results


def von_mises(stress):
    sx, sy, sz, txy, txz, tyz = stress
    value = 0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * (txy ** 2 + txz ** 2 + tyz ** 2)
    return math.sqrt(max(0.0, value))


def _relative_error(value, reference):
    return _norm(value) / max(1.0, _norm(reference))


def write_field(path, nodes, surface_elements, displacements, nodal_stress):
    surface_node_ids = sorted({int(node) for _, _, connectivity in surface_elements for node in connectivity})
    require(4 <= len(surface_node_ids) <= 1_000_000, "Static result surface mesh has an invalid vertex count")
    indices = {tag: index for index, tag in enumerate(surface_node_ids)}
    triangles = []
    for _, _, connectivity in surface_elements:
        for offset in range(0, len(connectivity), 6):
            a, b, c, ab, bc, ca = [indices[int(connectivity[offset + corner])] for corner in range(6)]
            triangles.extend((a, ab, ca, ab, b, bc, ca, bc, c, ab, bc, ca))
    require(bool(triangles) and len(triangles) % 3 == 0, "Static result surface mesh has no triangles")
    require(12 + len(surface_node_ids) * 28 + len(triangles) * 4 <= MAX_RESULT_BYTES,
            "Static result field exceeds the 50 MiB limit")
    field_displacements = [displacements[tag] for tag in surface_node_ids]
    field_stresses = [nodal_stress[tag] for tag in surface_node_ids]
    maximum_displacement = max(_norm(value) for value in field_displacements)
    minimum_stress, maximum_stress = min(field_stresses), max(field_stresses)
    with path.open("xb") as stream:
        stream.write(struct.pack("<4sII", b"SDF1", len(surface_node_ids), len(triangles) // 3))
        positions = array("f", (coordinate for tag in surface_node_ids for coordinate in nodes[tag]))
        displacements_array = array("f", (component for value in field_displacements for component in value))
        stresses = array("f", field_stresses)
        triangle_array = array("I", triangles)
        for values in (positions, displacements_array, stresses, triangle_array):
            if sys.byteorder != "little":
                values.byteswap()
            values.tofile(stream)
    require(path.stat().st_size <= MAX_RESULT_BYTES, "Static result field exceeds the 50 MiB limit")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"file_name": path.name, "size": path.stat().st_size, "sha256": digest,
            "vertex_count": len(surface_node_ids), "triangle_count": len(triangles) // 3,
            "minimum_von_mises_pa": minimum_stress, "maximum_von_mises_pa": maximum_stress,
            "maximum_displacement_m": maximum_displacement}


def solve(data, output_dir, mesh_report, context, ccx):
    require(Path(ccx).is_file() and os.access(ccx, os.X_OK), f"CalculiX executable is unavailable: {ccx}")
    mesh_path = output_dir / mesh_report["mesh_input_file"]
    nodes, elements = read_mesh_deck(mesh_path)
    # Keep OCC in the STEP file's native mm units and convert mesh coordinates here for the SI solver deck.
    nodes = {tag: tuple(value / 1_000 for value in coordinates) for tag, coordinates in nodes.items()}
    regions = surface_regions(data, context, nodes, mesh_report)
    nodal_loads, applied = prepare_loads(data, regions, nodes, elements)
    region_names = write_solver_deck(output_dir / "static_analysis.inp", data, nodes, elements,
                                     regions, nodal_loads)
    environment = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    environment.pop("DISPLAY", None)
    try:
        completed = subprocess.run([ccx, "static_analysis"], cwd=output_dir, env=environment,
                                   text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   timeout=120, check=False)
    except subprocess.TimeoutExpired:
        raise TimeoutError("CalculiX worker exceeded the 120 second limit") from None
    log = completed.stdout or ""
    (output_dir / "calculix.log").write_text(log[-2_000_000:], encoding="utf-8")
    fatal = re.search(r"(?im)^\s*\*ERROR|zero pivot|singular matrix|negative eigenvalue", log)
    require(completed.returncode == 0 and "Job finished" in log and not fatal,
            f"CalculiX failed or reported a singular system: {fatal.group(0) if fatal else log[-1000:]}")
    require(re.search(rf"Version\s+{re.escape(CCX_VERSION)}\b", log) is not None,
            f"Expected CalculiX {CCX_VERSION}")
    dat = output_dir / "static_analysis.dat"
    require(dat.is_file(), "CalculiX did not produce text results")
    results = read_solver_results(dat)
    require(set(results["displacements"]) == set(nodes) and set(results["forces"]) == set(nodes),
            "CalculiX omitted a mesh node from displacement or reaction results")
    expected_stresses = {(element, point) for element in elements for point in range(1, 5)}
    require(set(results["stresses"]) == expected_stresses,
            "CalculiX omitted a C3D10 integration-point stress")

    point_stresses = {(element, point): von_mises(stress)
                      for (element, point), stress in results["stresses"].items()}
    peak_key = max(point_stresses, key=point_stresses.__getitem__)
    peak_element, peak_integration_point = peak_key
    element_stress = {element: sum(point_stresses[element, point] for point in range(1, 5)) / 4
                      for element in elements}
    nodal_stress_sum, nodal_stress_count = {}, {}
    for element, connectivity in elements.items():
        for node in connectivity:
            nodal_stress_sum[node] = nodal_stress_sum.get(node, 0.0) + element_stress[element]
            nodal_stress_count[node] = nodal_stress_count.get(node, 0) + 1
    nodal_stress = {node: nodal_stress_sum[node] / nodal_stress_count[node] for node in nodes}
    displacement = results["displacements"]
    maximum_displacement = max(_norm(value) for value in displacement.values())
    maximum_stress = max(point_stresses.values())
    minimum_stress = min(nodal_stress.values())
    maximum_nodal_stress = max(nodal_stress.values())

    support_boundaries = [item for item in data["boundaries"] if item["kind"] in ("fixed", "displacement")]
    support_nodes = {boundary["region_id"]: regions[boundary["region_id"]]["nodes"]
                     for boundary in support_boundaries}
    all_support_nodes = set().union(*support_nodes.values())
    support_owners = {}
    for region_id, node_ids in support_nodes.items():
        for node in node_ids:
            support_owners.setdefault(node, []).append(region_id)
    reactions = []
    total_reaction_force, total_reaction_moment = [0.0] * 3, [0.0] * 3
    for region_id, node_ids in support_nodes.items():
        force = [sum(results["forces"][node][axis] / len(support_owners[node]) for node in node_ids)
                 for axis in range(3)]
        moment = [sum(_cross(nodes[node], [value / len(support_owners[node])
                                           for value in results["forces"][node]])[axis] for node in node_ids)
                  for axis in range(3)]
        reactions.append({"region_id": region_id, "force_n": force, "moment_nm": moment})
    total_reaction_force = [sum(results["forces"][node][axis] for node in all_support_nodes) for axis in range(3)]
    total_reaction_moment = [sum(_cross(nodes[node], results["forces"][node])[axis]
                                 for node in all_support_nodes) for axis in range(3)]
    total_applied_force = [sum(item["force_n"][axis] for item in applied.values()) for axis in range(3)]
    total_applied_moment = [sum(item["moment_nm"][axis] for item in applied.values()) for axis in range(3)]
    force_balance = _relative_error([total_reaction_force[axis] + total_applied_force[axis] for axis in range(3)],
                                    total_applied_force)
    moment_balance = _relative_error([total_reaction_moment[axis] + total_applied_moment[axis] for axis in range(3)],
                                     total_applied_moment)
    require(force_balance <= 0.01 and moment_balance <= 0.01,
            f"CalculiX reaction balance exceeds 1%: force={force_balance:.6g}, moment={moment_balance:.6g}")
    sta = output_dir / "static_analysis.sta"
    increments = 0
    if sta.is_file():
        for line in sta.read_text(encoding="utf-8", errors="replace").splitlines():
            fields = line.split()
            if len(fields) >= 7 and fields[0].isdigit() and fields[1].isdigit():
                increments += 1
    require(increments >= 1, "CalculiX produced no converged static increments")
    field_metadata = write_field(output_dir / "field.bin", nodes, context["surface_elements"], displacement,
                                 nodal_stress)
    material = data["material"]
    allowable = material["allowable_stress_pa"]
    safety_factor = allowable / maximum_stress if allowable is not None and maximum_stress > 0 else None
    diagnostics = []
    shared_support_nodes = sum(len(owners) > 1 for owners in support_owners.values())
    if shared_support_nodes:
        diagnostics.append(f"{shared_support_nodes} 个支承节点被多个命名区域共享；节点反力按区域数均分，分区反力分配仅作记账")
    if allowable is None:
        diagnostics.append("材料快照没有来源明确的设计允许应力；未计算安全系数")
    dynamic_snapshot = data.get("dynamic_snapshot")
    if dynamic_snapshot:
        diagnostics.append("动力连接载荷按命名面的合力/力矩分布；旋转惯性按体积权重保合力矩，不是逐单元旋转体力场")
        if dynamic_snapshot["omitted_support_joint_ids"]:
            diagnostics.append("接地关节反力已省略，由静力支承重新求得："
                               + ", ".join(dynamic_snapshot["omitted_support_joint_ids"]))
    peak_center = [sum(nodes[node][axis] for node in elements[peak_element][:4]) / 4 for axis in range(3)]
    peak_region = None
    peak_distance = math.inf
    for region_id, region in regions.items():
        distance = min(_norm([peak_center[axis] - nodes[node][axis] for axis in range(3)])
                       for node in region["nodes"])
        if distance < peak_distance:
            peak_region, peak_distance = region_id, distance
    if peak_distance <= mesh_report["target_element_size_m"] * 1.5:
        diagnostics.append(
            f"峰值应力位于区域 {peak_region} 附近（C3D10 {peak_element} / 积分点 {peak_integration_point}；"
            f"约 {peak_distance * 1000:.3g} mm）；本次网格无法区分边缘应力集中与奇异峰值，需细化网格复核")
    mesh = {key: mesh_report[key] for key in (
        "gmsh_version", "element_type", "node_count", "element_count", "estimated_element_count",
        "minimum_scaled_jacobian", "target_element_size_m", "elements_through_thickness",
        "thickness_projection_span_m", "maximum_element_projection_m", "regions")}
    return {
        "protocol_version": "1", "solver": f"CalculiX {CCX_VERSION}",
        "design_version": data["design_version"], "instance_id": data["instance_id"],
        "material_id": material["material_id"], "material_revision": material["revision"],
        "material_source": material["source"], "data_scope": material["data_scope"],
        "test_conditions": material["test_conditions"], "mesh": mesh,
        "converged": True, "increments": increments, "maximum_displacement_m": maximum_displacement,
        "maximum_von_mises_pa": maximum_stress, "allowable_stress_pa": allowable,
        "allowable_source": material["allowable_source"], "safety_factor": safety_factor,
        "reactions": reactions, "force_balance_relative_error": force_balance,
        "moment_balance_relative_error": moment_balance, "dynamics_snapshot": dynamic_snapshot,
        "field_file": field_metadata,
        "diagnostics": diagnostics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ccx", required=True)
    args = parser.parse_args()
    if args.input.is_symlink() or not args.input.is_file() or args.input.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Static analysis input JSON is missing, unsafe, or too large")
    data = json.loads(args.input.read_text(encoding="utf-8"))
    validate_input(data)
    mesh_report, context = run_for_analysis(data, args.input.parent / data["mesh_source"]["file_name"], args.output)
    result = solve(data, args.output, mesh_report, context, args.ccx)
    with (args.output / "result.json").open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    print(json.dumps({"status": "completed", "solver": result["solver"],
                      "design_version": result["design_version"], "instance_id": result["instance_id"],
                      "maximum_von_mises_pa": result["maximum_von_mises_pa"],
                      "maximum_displacement_m": result["maximum_displacement_m"]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except TimeoutError as error:
        print(f"Static analysis timed out: {error}", file=sys.stderr)
        sys.exit(124)
    except (ImportError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"Static analysis failed: {error}", file=sys.stderr)
        sys.exit(1)

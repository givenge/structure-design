"""Generate a version-bound C3D10 mesh from one exact selected-part STEP B-rep."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys


BUILD = "4.15.2"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
MAX_ELEMENTS = 500_000
MAX_NODES = 1_000_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite_vector(value, length=3):
    return (isinstance(value, list) and len(value) == length
            and all(type(item) in (int, float) and math.isfinite(item) for item in value))


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def sourced(record):
    return (isinstance(record, dict)
            and all(isinstance(record.get(key), str) and record[key]
                    for key in ("kind", "title", "publisher", "revision")))


def estimate_bbox_elements(bounds, size):
    # shortcut: coarse bounding-box estimate may reject sparse solids; calibrate before relaxing the 500k cap.
    cells = math.prod(max(1, math.ceil((bounds[i + 3] - bounds[i]) / size)) for i in range(3))
    return 24 * cells


def validate_input(data):
    if not isinstance(data, dict):
        raise ValueError("Static mesh input must be a JSON object")
    if data.get("protocol_version") != "1" or type(data.get("design_version")) is not int or data["design_version"] < 1:
        raise ValueError("Static mesh input protocol or design version is invalid")
    version, instance_id = data["design_version"], data.get("instance_id")
    source = data.get("mesh_source")
    if (not isinstance(instance_id, str) or not _IDENTIFIER.fullmatch(instance_id)
            or type(data.get("geometry_version")) is not int or data["geometry_version"] != version
            or not isinstance(source, dict) or type(source.get("design_version")) is not int
            or source["design_version"] != version or source.get("instance_id") != instance_id):
        raise ValueError("Static mesh source must match the selected current design instance")
    if (source.get("file_name") != "static-part.step" or type(source.get("size")) is not int
            or not 0 < source["size"] <= 100 * 1024 * 1024
            or not isinstance(source.get("sha256"), str) or len(source["sha256"]) != 64
            or any(char not in "0123456789abcdef" for char in source["sha256"])):
        raise ValueError("Static mesh source metadata is invalid")
    material = data.get("material")
    if not isinstance(material, dict):
        raise ValueError("Static mesh requires finite sourced isotropic material properties")
    if (not isinstance(material.get("material_id"), str) or not material["material_id"]
            or not isinstance(material.get("revision"), str) or not material["revision"]
            or not finite_number(material.get("young_modulus_pa")) or material["young_modulus_pa"] <= 0
            or not finite_number(material.get("poisson_ratio")) or not -1 < material["poisson_ratio"] < 0.5
            or not sourced(material.get("source"))
            or material.get("data_scope") not in ("bulk", "printed", "unspecified")
            or (material["data_scope"] != "bulk" and material.get("isotropic_assumption_confirmed") is not True)):
        raise ValueError("Static mesh requires finite sourced isotropic material properties")
    allowable, allowable_source = material.get("allowable_stress_pa"), material.get("allowable_source")
    if ((allowable is None) != (allowable_source is None)
            or (allowable is not None and (not finite_number(allowable) or allowable <= 0
                                            or not sourced(allowable_source)))):
        raise ValueError("Static allowable stress must include its own source")
    mesh = data.get("mesh")
    if not isinstance(mesh, dict):
        raise ValueError("Static mesh settings must be an object")
    size, thickness, layers, axis = (mesh.get("target_element_size_m"), mesh.get("minimum_thickness_m"),
                                     mesh.get("elements_through_thickness"), mesh.get("thickness_axis"))
    if (mesh.get("element_type") != "C3D10" or not finite_number(size) or not 0 < size <= 1
            or type(layers) is not int or not 2 <= layers <= 10):
        raise ValueError("Static mesh size, element type, or thickness refinement is invalid")
    if thickness is None:
        if axis is not None or layers != 3:
            raise ValueError("Thickness axis or layer count requires a minimum thickness")
    elif (not finite_number(thickness) or not 0 < thickness <= 1
          or not finite_vector(axis) or not math.isclose(math.hypot(*axis), 1, rel_tol=0, abs_tol=1e-8)
          or size > thickness / layers * (1 + 1e-9)):
        raise ValueError("Static mesh does not satisfy its requested through-thickness refinement")
    regions, boundaries = data.get("regions"), data.get("boundaries")
    dynamic_snapshot = data.get("dynamic_snapshot")
    if dynamic_snapshot is not None and not isinstance(dynamic_snapshot, dict):
        raise ValueError("Static dynamics snapshot must be an object")
    minimum_regions = minimum_boundaries = 1 if isinstance(dynamic_snapshot, dict) else 2
    if (not isinstance(regions, list) or not minimum_regions <= len(regions) <= 32
            or not isinstance(boundaries, list) or not minimum_boundaries <= len(boundaries) <= 64):
        raise ValueError("Static mesh requires named load regions and boundary conditions")
    if any(not isinstance(item, dict) for item in regions + boundaries):
        raise ValueError("Static regions and boundaries must be objects")
    ids = [item.get("region_id") for item in regions]
    if (any(not isinstance(item, str) or not _IDENTIFIER.fullmatch(item) for item in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Static load region IDs must be unique")
    for region in regions:
        if (not isinstance(region.get("name"), str) or not region["name"]
                or not finite_vector(region.get("origin_m")) or not finite_vector(region.get("normal"))
                or not math.isclose(math.hypot(*region["normal"]), 1, rel_tol=0, abs_tol=1e-8)):
            raise ValueError("Static load region requires a finite origin and unit normal")
    boundary_ids = [item.get("boundary_id") for item in boundaries]
    boundary_regions = [item.get("region_id") for item in boundaries]
    if (any(not isinstance(item, str) or not _IDENTIFIER.fullmatch(item) for item in boundary_ids)
            or len(set(boundary_ids)) != len(boundary_ids)
            or len(set(boundary_regions)) != len(boundary_regions)
            or any(item.get("region_id") not in ids or item.get("kind") not in
                   ("fixed", "displacement", "pressure", "force", "moment", "dynamic_wrench")
                   for item in boundaries)):
        raise ValueError("Static boundaries must use unique IDs and current named regions")
    supports, loads, used = set(), set(), set()
    for boundary in boundaries:
        kind = boundary["kind"]
        fields = {"displacement": "displacement_m", "pressure": "pressure_pa",
                  "force": "force_n", "moment": "moment_nm"}
        provided = [key for key in fields.values() if key in boundary]
        expected = fields.get(kind)
        if provided != ([expected] if expected else []):
            raise ValueError("Static boundary must contain exactly the value required by its kind")
        if kind == "displacement":
            value = boundary[expected]
            if (not isinstance(value, list) or len(value) != 3
                    or any(component is not None and not finite_number(component) for component in value)
                    or all(component is None for component in value)):
                raise ValueError("Static displacement must constrain at least one finite component")
        elif kind == "pressure":
            if not finite_number(boundary[expected]) or boundary[expected] == 0:
                raise ValueError("Static pressure must be finite and nonzero")
        elif kind in ("force", "moment"):
            value = boundary[expected]
            if not finite_vector(value) or not any(value):
                raise ValueError("Static force or moment must be a nonzero finite vector")
        (supports if kind in ("fixed", "displacement") else loads).add(boundary["region_id"])
        used.add(boundary["region_id"])
    if not supports or (not loads and dynamic_snapshot is None) or supports & loads or used != set(ids):
        raise ValueError("Static analysis requires separate used support and load regions")
    if dynamic_snapshot is not None:
        if (not isinstance(dynamic_snapshot.get("run_id"), str)
                or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                                    dynamic_snapshot["run_id"])
                or type(dynamic_snapshot.get("design_version")) is not int
                or dynamic_snapshot["design_version"] != version
                or not finite_number(dynamic_snapshot.get("sample_time_s"))
                or dynamic_snapshot["sample_time_s"] <= 0
                or dynamic_snapshot.get("target_instance_id") != instance_id
                or not isinstance(dynamic_snapshot.get("dynamics_input_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", dynamic_snapshot["dynamics_input_sha256"])
                or not finite_vector(dynamic_snapshot.get("center_of_mass_m"))
                or not finite_vector(dynamic_snapshot.get("body_force_n"))
                or not finite_vector(dynamic_snapshot.get("body_moment_about_com_nm"))
                or not isinstance(dynamic_snapshot.get("connections"), list)
                or len(dynamic_snapshot["connections"]) > 256
                or not isinstance(dynamic_snapshot.get("omitted_support_joint_ids"), list)
                or len(dynamic_snapshot["omitted_support_joint_ids"]) > 128):
            raise ValueError("Static dynamics snapshot metadata is invalid")
        dynamic_regions = {item["region_id"] for item in boundaries if item["kind"] == "dynamic_wrench"}
        connection_regions = set()
        source_ids = set()
        for connection in dynamic_snapshot["connections"]:
            if not isinstance(connection, dict):
                raise ValueError("Static dynamics connections must be objects")
            key = (connection.get("source_type"), connection.get("source_id"))
            if (key[0] not in ("joint_reaction", "joint_actuator", "spring")
                    or not isinstance(key[1], str) or not _IDENTIFIER.fullmatch(key[1]) or key in source_ids
                    or connection.get("region_id") not in dynamic_regions
                    or not finite_vector(connection.get("force_n"))
                    or not finite_vector(connection.get("moment_nm"))
                    or not finite_vector(connection.get("point_m"))):
                raise ValueError("Static dynamics connection is invalid or lacks a dynamic wrench region")
            source_ids.add(key)
            connection_regions.add(connection["region_id"])
        if dynamic_regions != connection_regions:
            raise ValueError("Every dynamic wrench region must have at least one frozen source connection")
        omitted = dynamic_snapshot["omitted_support_joint_ids"]
        if (any(not isinstance(item, str) or not _IDENTIFIER.fullmatch(item) for item in omitted)
                or len(set(omitted)) != len(omitted)
                or any(("joint_reaction", joint_id) in source_ids for joint_id in omitted)):
            raise ValueError("Omitted support joint IDs are invalid")
    return mesh


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _plane_surfaces(gmsh, region, tolerance):
    matching = []
    origin, normal = region["origin_m"], region["normal"]
    for _, tag in gmsh.model.getEntities(2):
        center = gmsh.model.occ.getCenterOfMass(2, tag)
        uv = gmsh.model.getParametrization(2, tag, center)
        face_normal = gmsh.model.getNormal(tag, uv)
        if gmsh.model.getType(2, tag).casefold() != "plane":
            lower, upper = gmsh.model.getParametrizationBounds(2, tag)
            parameters = [lower[i] + (upper[i] - lower[i]) * fraction
                          for u in (0.1, 0.5, 0.9) for v in (0.1, 0.5, 0.9)
                          for i, fraction in enumerate((u, v))]
            curvatures = gmsh.model.getCurvature(2, tag, parameters)
            if any(not math.isfinite(value) or abs(value) > 1e-8 for value in curvatures):
                continue
        distance = abs(sum((center[i] - origin[i]) * normal[i] for i in range(3)))
        alignment = abs(sum(face_normal[i] * normal[i] for i in range(3)))
        if distance <= tolerance and alignment >= 1 - 1e-8:
            matching.append(tag)
    if not matching:
        raise ValueError(f"Named static region {region['region_id']} does not match a planar B-rep face")
    return matching


def _run(data, step_path: Path, output_dir: Path, include_context: bool):
    import gmsh

    require(gmsh.__version__ == BUILD, f"Expected Gmsh {BUILD}, got {gmsh.__version__}")
    require(not step_path.is_symlink() and step_path.is_file(), "Selected static STEP source is missing or unsafe")
    source = data["mesh_source"]
    require(step_path.stat().st_size == source["size"] and checksum(step_path) == source["sha256"],
            "Selected static STEP source hash does not match its design snapshot")
    require(not output_dir.is_symlink(), "Static mesh output directory cannot be a symlink")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("Static mesh output directory must be new or empty")
    output_dir.mkdir(parents=True, exist_ok=True)
    gmsh.initialize(["gmsh", "-nopopup"])
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 1)
        imported = gmsh.model.occ.importShapes(str(step_path), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        volumes = [tag for dim, tag in imported if dim == 3]
        if not volumes:
            volumes = [tag for dim, tag in gmsh.model.getEntities(3)]
        require(bool(volumes), "Selected STEP part has no closed volume")
        mesh = data["mesh"]
        size_m = mesh["target_element_size_m"]
        size_mm = size_m * 1_000
        volume_bounds = [(tag, gmsh.model.getBoundingBox(3, tag)) for tag in volumes]
        volume_estimates = [(tag, bounds, estimate_bbox_elements(bounds, size_mm))
                            for tag, bounds in volume_bounds]
        estimated_elements = sum(item[2] for item in volume_estimates)
        largest_volume = max(volume_estimates, key=lambda item: item[2])
        require(estimated_elements <= MAX_ELEMENTS,
                f"Estimated C3D10 mesh exceeds the {MAX_ELEMENTS} element budget ({estimated_elements} estimated; "
                f"largest volume bounds={largest_volume[1]})")
        gmsh.model.addPhysicalGroup(3, volumes, name="SOLID")

        gmsh.option.setNumber("Mesh.MeshSizeMin", size_mm * 0.25)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size_mm)
        matched_surfaces, boundary_regions, region_surfaces = {}, {}, {}
        tolerance = max(1e-4, size_mm * 1e-4)
        for region in data["regions"]:
            region_mm = {**region, "origin_m": [value * 1_000 for value in region["origin_m"]]}
            surfaces = _plane_surfaces(gmsh, region_mm, tolerance)
            for tag in surfaces:
                if tag in matched_surfaces:
                    raise ValueError(f"B-rep face is selected by multiple static regions: {matched_surfaces[tag]}, {region['region_id']}")
                matched_surfaces[tag] = region["region_id"]
            gmsh.model.addPhysicalGroup(2, surfaces, name=region["region_id"])
            region_surfaces[region["region_id"]] = surfaces
            boundary_regions[region["region_id"]] = {"surface_count": len(surfaces), "area_m2": sum(
                gmsh.model.occ.getMass(2, tag) for tag in surfaces) / 1_000_000}

        gmsh.model.mesh.generate(3)
        gmsh.model.mesh.setOrder(2)
        element_types = list(gmsh.model.mesh.getElementTypes(3))
        require(element_types == [11], f"Expected only second-order tetrahedra (C3D10), got {element_types}")
        element_tags, element_nodes = gmsh.model.mesh.getElementsByType(11)
        require(len(element_tags) <= MAX_ELEMENTS, "C3D10 mesh exceeds the element budget")
        qualities = [float(value) for value in gmsh.model.mesh.getElementQualities(element_tags, "minSJ")]
        require(bool(qualities) and all(math.isfinite(value) and value > 0 for value in qualities),
                "C3D10 mesh contains an inverted or degenerate element")
        node_tags_all, coordinates, _ = gmsh.model.mesh.getNodes()
        require(len(node_tags_all) <= MAX_NODES, "C3D10 mesh exceeds the node budget")
        coordinates_m = [value / 1_000 for value in coordinates]
        thickness_span_m = maximum_element_span_m = None
        if mesh["minimum_thickness_m"] is not None:
            axis = mesh["thickness_axis"]
            projections = sorted(sum(coordinates_m[3 * index + i] * axis[i] for i in range(3))
                                 for index in range(len(node_tags_all)))
            tolerance = max(1e-9, mesh["minimum_thickness_m"] * 1e-6)
            thickness_span_m = projections[-1] - projections[0]
            require(thickness_span_m + tolerance >= mesh["minimum_thickness_m"],
                    "Selected part is thinner than its specified thickness along the refinement axis")
            node_positions = {int(tag): tuple(coordinates_m[3 * index + i] for i in range(3))
                              for index, tag in enumerate(node_tags_all)}
            maximum_element_span_m = 0.0
            for offset in range(0, len(element_nodes), 10):
                corners = [node_positions[int(tag)] for tag in element_nodes[offset:offset + 4]]
                for first in range(4):
                    for second in range(first + 1, 4):
                        projected_edge = abs(sum((corners[first][i] - corners[second][i]) * axis[i]
                                                 for i in range(3)))
                        maximum_element_span_m = max(maximum_element_span_m, projected_edge)
            limit = mesh["minimum_thickness_m"] / mesh["elements_through_thickness"] * (1 + 1e-6)
            require(maximum_element_span_m <= limit,
                    f"C3D10 thickness projection {maximum_element_span_m:.6g} m exceeds {limit:.6g} m")

        context = None
        if include_context:
            surface_elements = []
            for _, tag in gmsh.model.getEntities(2):
                types, surface_element_tags, surface_node_tags = gmsh.model.mesh.getElements(2, tag)
                for element_type, tags, nodes in zip(types, surface_element_tags, surface_node_tags):
                    if element_type == 9:
                        surface_elements.append((tag, list(tags), list(nodes)))
            context = {"node_tags": list(node_tags_all), "coordinates": list(coordinates_m),
                       "element_tags": list(element_tags), "element_nodes": list(element_nodes),
                       "surface_elements": surface_elements,
                       "region_surface_tags": {region_id: list(tags)
                                               for region_id, tags in region_surfaces.items()}}
        mesh_path, input_path = output_dir / "static.msh", output_dir / "static_mesh.inp"
        gmsh.write(str(mesh_path))
        gmsh.write(str(input_path))
        report = {"design_version": data["design_version"], "instance_id": data["instance_id"],
                "mesh_source_sha256": source["sha256"], "gmsh_version": gmsh.__version__,
                "element_type": "C3D10", "node_count": len(node_tags_all), "element_count": len(element_tags),
                "estimated_element_count": estimated_elements,
                "minimum_scaled_jacobian": min(qualities), "target_element_size_m": size_m,
                "elements_through_thickness": mesh["elements_through_thickness"],
                "thickness_projection_span_m": thickness_span_m,
                "maximum_element_projection_m": maximum_element_span_m, "regions": boundary_regions,
                "mesh_file": mesh_path.name, "mesh_size": mesh_path.stat().st_size,
                "mesh_input_file": input_path.name, "mesh_input_size": input_path.stat().st_size,
                "static_solver": "not_run", "static_baseline_passed": False}
        return report, context
    finally:
        gmsh.finalize()


def run(data, step_path: Path, output_dir: Path):
    return _run(data, step_path, output_dir, False)[0]


def run_for_analysis(data, step_path: Path, output_dir: Path):
    return _run(data, step_path, output_dir, True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.input.is_symlink() or not args.input.is_file() or args.input.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Static mesh input JSON is missing, unsafe, or too large")
    data = json.loads(args.input.read_text(encoding="utf-8"))
    validate_input(data)
    report = run(data, args.input.parent / data["mesh_source"]["file_name"], args.output)
    report_path = args.output / "mesh-report.json"
    with report_path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"Static mesh failed: {error}", file=sys.stderr)
        sys.exit(1)

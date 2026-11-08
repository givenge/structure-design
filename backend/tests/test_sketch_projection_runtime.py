"""Real root-stage LINE projection, exact solver inputs, CAD/cache and STEP material."""

from copy import deepcopy
import json
import math
import os
from pathlib import Path

import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
import pytest

from app import topology
from app.cad import build_geometry
from app.domain import Datum, Feature, PartDefinition, PartInstance, Project, Sketch
from app.drawing import _drawing_schedules, create_drawing_pdf
from app.sketch_projection import ResolvedProjectionSketch, _line_endpoints, resolve_drawing_projections, resolve_projected_sketch
from app.sketch_solver import preview_sketch, solve_sketch


CREATED = "2026-11-07T08:00:00+00:00"


def root_project(directory, width=20, datum=None):
    points = [(0, 0), (width, 0), (width, 10), (0, 10)]
    profile = Sketch(sketch_id="root-profile", name="矩形", created_at=CREATED, modified_at=CREATED,
                     entities=[{"entity_id": f"side{i}", "type": "line", "start": list(points[i]), "end": list(points[(i + 1) % 4])}
                               for i in range(4)],
                     constraints=[{"constraint_id": f"fixed{i}", "kind": "fixed", "entity_ids": [f"side{i}"]} for i in range(4)])
    feature = Feature(feature_id="root", name="根拉伸", type="extrude", created_at=CREATED, modified_at=CREATED,
                      parameters={"sketch_id": profile.sketch_id, "length": 4, "reverse": False})
    plane = datum or Datum(datum_id="top", name="顶面", kind="plane", pose={"translation_mm": [0, 0, 4], "rotation_xyzw": [0, 0, 0, 1]})
    definition = PartDefinition(definition_id="native", name="原生零件", kind="manufactured", source_part_id="root",
                                source_feature_ids=["root"], datums=[plane])
    instance = PartInstance(instance_id="root", definition_id="native", name="原生零件")
    project = Project(name="投影运行验证", template_id="blank", sketches=[profile], features=[feature],
                      part_definitions=[definition], instances=[instance]).model_dump()
    geometry = build_geometry(project, directory)
    assert geometry["status"] == "success", geometry["diagnostics"]
    project["geometry"] = geometry
    return project


def top_edge(project):
    references = project["geometry"]["parts"][0]["topology_refs"]
    matches = [item for item in references if item["kind"] == "edge" and item["geometry_type"] == "LINE"
               and len(item["derived_points"]) == 2
               and all(point["point_mm"][1:] == [0, 4] for point in item["derived_points"])]
    assert len(matches) == 1
    return matches[0]


def proposal(project, sketch=None, reference=None):
    reference = reference or top_edge(project)
    target = sketch or {"sketch_id": "linked", "name": "关联轮廓", "plane": "XY", "origin": [0, 0, 0],
                        "datum_definition_id": "native", "datum_id": "top", "entities": [], "constraints": [],
                        "created_at": CREATED, "modified_at": CREATED}
    payload = {"project": project, "sketch": target, "source_version": project["current_version"],
               "projection_request": {"source_feature_id": "root", "part_id": "root", "reference_id": reference["reference_id"],
                                      "fingerprint": reference["fingerprint"], "design_version": project["current_version"],
                                      "entity_id": "projected", "constraint_id": "projection"}}
    result = preview_sketch(payload)
    assert "error" not in result, result
    return result


def cut_sketch(project):
    sketch = deepcopy(proposal(project)["sketch"])
    line = sketch["entities"][0]
    line["construction"] = False
    a, b = line["start"], line["end"]
    points = [b, [b[0], b[1] + 2], [a[0], a[1] + 2], a]
    sketch["entities"].extend({"entity_id": f"edge{i}", "type": "line", "start": points[i], "end": points[i + 1], "construction": False}
                              for i in range(3))
    ids = ["projected", "edge0", "edge1", "edge2"]
    sketch["constraints"].extend({"constraint_id": f"join{i}", "kind": "coincident", "entity_ids": [ids[i], ids[(i + 1) % 4]], "driving": True}
                                 for i in range(4))
    sketch["constraints"].extend([
        {"constraint_id": "v0", "kind": "vertical", "entity_ids": ["edge0"]},
        {"constraint_id": "h1", "kind": "horizontal", "entity_ids": ["edge1"]},
        {"constraint_id": "v2", "kind": "vertical", "entity_ids": ["edge2"]},
        {"constraint_id": "width", "kind": "length", "entity_ids": ["edge0"], "value": 2},
        {"constraint_id": "reference", "kind": "length", "entity_ids": ["projected"], "driving": False},
    ])
    return Sketch.model_validate(sketch).model_dump()


def add_cut(project, sketch):
    project["sketches"].append(sketch)
    project["features"].append(Feature(feature_id="cut", name="浅切", type="cut", depends_on=["root"],
                                       created_at=CREATED, modified_at=CREATED,
                                       parameters={"sketch_id": sketch["sketch_id"], "length": 1, "reverse": True}).model_dump())
    project["part_definitions"][0]["source_feature_ids"].append("cut")


def resized(project, width):
    points = [(0, 0), (width, 0), (width, 10), (0, 10)]
    for index, entity in enumerate(project["sketches"][0]["entities"]):
        entity.update(start=list(points[index]), end=list(points[(index + 1) % 4]))
    project["current_version"] += 1


def material(directory, width, height=4):
    shape = cq.importers.importStep(str(directory / "model.step")).val()
    reference = cq.Solid.makeBox(width, 10, height).cut(cq.Solid.makeBox(width, 2, 1, cq.Vector(0, 0, height - 1)))
    assert shape.isValid() and len(shape.Solids()) == 1
    assert BRepAlgoAPI_Check(shape.wrapped, False, True).IsValid()
    assert shape.Volume() == pytest.approx(width * (10 * height - 2), abs=1e-7)
    assert shape.cut(reference).Volume() <= 1e-8
    assert reference.cut(shape).Volume() <= 1e-8
    return shape


def record(name, value):
    if directory := os.environ.get("PROJECTION_RUNTIME_DIR"):
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        (path / f"{name}.json").write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def test_empty_first_proposal_is_actual_locked_construction_and_does_not_write(tmp_path):
    project = root_project(tmp_path / "root")
    baseline = deepcopy(project)
    before = (tmp_path / "root" / "model.step").read_bytes()
    result = proposal(project)
    assert result["report"]["status"] == "fully_constrained"
    assert result["report"]["degrees_of_freedom"] == 0 and result["report"]["wire_count"] == 0
    assert result["report"]["entity_count"] == result["report"]["constraint_count"] == 1
    assert result["entities"] == result["sketch"]["entities"]
    assert result["entities"][0]["construction"] is True
    assert sorted(result["entities"][0][key] for key in ("start", "end")) == [[0, 0], [20, 0]]
    source = result["sketch"]["constraints"][0]["projection_source"]
    assert source["source_key"] == top_edge(project)["source_keys"][0]
    assert len(set(source["endpoint_source_keys"])) == 2
    assert project == baseline and (tmp_path / "root" / "model.step").read_bytes() == before
    report, wires, edges = solve_sketch(result["sketch"], return_entity_edges=True)
    assert report["status"] == "invalid_geometry" and not wires and not edges
    assert report["entity_count"] == report["constraint_count"] == 1
    assert "实际上游" in report["diagnostics"][0]
    record("first-proposal", result)


def test_source_first_cut_follows_root_width_with_exact_inputs_cache_and_step(tmp_path):
    project = root_project(tmp_path / "root")
    sketch = cut_sketch(project)
    source = deepcopy(sketch["constraints"][0]["projection_source"])
    original_ordinary = deepcopy(sketch["entities"][1:])
    add_cut(project, sketch)
    results = []
    for width in (20, 24, 20):
        if width != 20 or results:
            resized(project, width)
        directory = tmp_path / f"v{project['current_version']}"
        result = build_geometry(project, directory)
        assert result["status"] == "success", result["diagnostics"]
        resolved = result["projection_sketches"][0]
        assert resolved["constraints"][0]["projection_source"] == source
        assert resolved["entities"][1:] == original_ordinary
        assert sorted(resolved["entities"][0][key] for key in ("start", "end")) == [[0, 0], [width, 0]]
        report = next(item for item in result["sketch_reports"] if item["sketch_id"] == "linked")
        assert report["degrees_of_freedom"] == 0 and report["closed_wire_count"] == 1
        assert report["reference_dimensions"] == [{"constraint_id": "reference", "kind": "length", "value": float(width)}]
        assert all(source["source_key"] not in item.get("source_keys", [])
                   for item in result["parts"][0]["topology_refs"] if item["kind"] == "edge")
        material(directory, width)
        project["sketches"][1], project["geometry"] = resolved, result
        if project["current_version"] > source["design_version"]:
            preview = preview_sketch({"project": project, "sketch": resolved, "source_version": project["current_version"]})
            assert "error" not in preview, preview
            assert preview["sketch"]["constraints"][0]["projection_source"] == source
        results.append({"version": project["current_version"], "width": width, "report": report, "resolved": resolved,
                        "volume": result["exact"]["volume_mm3"], "recomputed": result["recomputed_feature_ids"]})
    record("width-cut-material", results)


@pytest.mark.parametrize("plane,rotation,translation,expected", [
    ("XY", [0, 0, 0, 1], [3, -2, 7], [[-3, 2], [17, 2]]),
    ("XZ", [0, 0, 0, 1], [0, 0, 0], [[0, 4], [20, 4]]),
    ("YZ", [0, 0, math.sqrt(.5), math.sqrt(.5)], [0, 0, 0], [[0, 4], [-20, 4]]),
    ("XY", [1, 0, 0, 0], [0, 0, 4], [[0, 0], [20, 0]]),
    ("XY", [0, math.sin(math.pi / 8), 0, math.cos(math.pi / 8)], [0, 0, 0],
     [[-4 / math.sqrt(2), 0], [16 / math.sqrt(2), 0]]),
])
def test_actual_projection_uses_target_frame_including_reverse_and_oblique(tmp_path, plane, rotation, translation, expected):
    datum = Datum(datum_id="top", name="投影面", kind="plane", pose={"translation_mm": translation, "rotation_xyzw": rotation})
    project = root_project(tmp_path / "root", datum=datum)
    target = {"sketch_id": "linked", "name": "投影", "plane": plane, "origin": [0, 0, 0],
              "datum_definition_id": "native", "datum_id": "top", "entities": [], "constraints": [],
              "created_at": CREATED, "modified_at": CREATED}
    result = proposal(project, target)
    actual = [result["entities"][0][key] for key in ("start", "end")]
    assert min(max(math.dist(a, b) for a, b in zip(actual, order)) for order in (expected, list(reversed(expected)))) <= 1e-9
    assert result["report"]["degrees_of_freedom"] == 0


@pytest.mark.parametrize("scale", [1 + 2e-9, 1 - 2e-9, 1 + 9e-9])
def test_actual_near_unit_datum_quaternion_preserves_same_plane_source_edge(tmp_path, scale):
    from app.cad import _plane_for_sketch
    from app.sketch_projection import _live_context

    rotation = [0, 0, math.sqrt(0.5) * scale, math.sqrt(0.5) * scale]
    datum = Datum(datum_id="top", name="近单位投影面", kind="plane", pose={
        "translation_mm": [0, 0, 4], "rotation_xyzw": rotation})
    project = root_project(tmp_path / "root", datum=datum)
    target = {"sketch_id": "linked", "name": "投影", "plane": "XY", "origin": [3, 2, 0],
              "datum_definition_id": "native", "datum_id": "top", "entities": [], "constraints": [],
              "created_at": CREATED, "modified_at": CREATED}
    result = proposal(project, target)
    source = result["sketch"]["constraints"][0]["projection_source"]
    _, context = _live_context(project, "root")
    status, root_edge = topology.resolve(context["shapes"]["root"], "edge", source["source_key"])
    assert status == "unique"
    _, actual_vertices = _line_endpoints(context["shapes"]["root"], root_edge, source["endpoint_source_keys"])
    frame = result["report"]["plane_frame"]
    plane = _plane_for_sketch(result["report"], target["origin"])
    line = result["entities"][0]
    placed_edge = cq.Edge.makeLine(*(plane.toWorldCoords(tuple(line[key])) for key in ("start", "end")))
    placed_vertices = [point.toTuple() for point in (placed_edge.startPoint(), placed_edge.endPoint())]
    errors = [math.dist(actual, expected) for actual, expected in zip(placed_vertices, actual_vertices)]
    assert max(errors) <= 1e-9
    assert frame["origin_mm"] == pytest.approx([-2, 3, 4], abs=1e-12)
    assert math.hypot(*frame["x_dir"]) == pytest.approx(1, abs=1e-12)
    assert math.hypot(*frame["normal"]) == pytest.approx(1, abs=1e-12)
    assert project["part_definitions"][0]["datums"][0]["pose"]["rotation_xyzw"] == rotation
    assert result["report"]["degrees_of_freedom"] == 0
    record("near-unit-frame-" + str(scale), {"authored_rotation_xyzw": rotation, "frame": frame,
          "actual_root_vertices_mm": actual_vertices, "actual_placed_edge_vertices_mm": placed_vertices,
          "error_mm": errors})


@pytest.mark.parametrize("rotation", [[0, 0, 0, 0], [0, 0, 0, 1 + 2e-8]])
def test_invalid_datum_quaternion_norm_is_rejected_before_projection(rotation):
    from app.cad import _datum_sketch_plane_frame

    with pytest.raises(ValueError, match="unit quaternion"):
        Datum(datum_id="top", name="无效投影面", kind="plane", pose={"rotation_xyzw": rotation})
    with pytest.raises(ValueError, match="unit frame"):
        _datum_sketch_plane_frame({"sketch_id": "linked", "plane": "XY", "origin": [0, 0, 0]},
                                 {"kind": "plane", "pose": {"rotation_xyzw": rotation}}, 1)


def test_target_root_plane_follows_height_and_drawing_resolves_saved_snapshot(tmp_path):
    project = root_project(tmp_path / "root")
    face = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                if item["kind"] == "face" and item["normal"] == [0, 0, 1] and item["point_mm"][2] == 4)
    project["part_definitions"][0]["datums"][0]["topology_source"] = {
        "kind": "face", "part_id": "root", "reference_id": face["reference_id"], "fingerprint": face["fingerprint"],
        "design_version": project["current_version"], "source_key": face["source_keys"][0],
        "source_plane": {"normal": [0, 0, 1], "offset_mm": 4},
    }
    add_cut(project, cut_sketch(project))
    project["features"][0]["parameters"]["length"] = 6
    project["current_version"] = 2
    result = build_geometry(project, tmp_path / "height6")
    assert result["status"] == "success", result["diagnostics"]
    report = next(item for item in result["sketch_reports"] if item["sketch_id"] == "linked")
    assert report["plane_frame"]["origin_mm"] == [0, 0, 6]
    material(tmp_path / "height6", 20, 6)
    project["sketches"][1], project["geometry"] = result["projection_sketches"][0], result
    prepared = resolve_drawing_projections(project)
    assert isinstance(prepared["sketches"][1], ResolvedProjectionSketch)
    drawn, wires = solve_sketch(prepared["sketches"][1], return_wires=True)
    assert drawn["closed_wire_count"] == len(wires) == 1
    rows, _ = _drawing_schedules(prepared)
    assert any("关联模型投影" in row[3] and "root" in row[4] for row in rows)
    step = tmp_path / "height6" / "model.step"
    import hashlib
    pdf = create_drawing_pdf(project, step, hashlib.sha256(step.read_bytes()).hexdigest(), None, None, None)
    assert pdf.startswith(b"%PDF")
    stale = deepcopy(project)
    stale["sketches"][1]["entities"][0]["end"][0] += 1
    with pytest.raises(ValueError, match="stored linked coordinates"):
        resolve_drawing_projections(stale)


def test_exact_fixed_columns_cannot_move_projection_to_satisfy_a_conflict(tmp_path):
    project = root_project(tmp_path / "root")
    result = proposal(project)
    raw = result["sketch"]
    raw["constraints"].append({"constraint_id": "wrong-length", "kind": "length", "entity_ids": ["projected"], "value": 21})
    from app.sketch_projection import _live_context
    _, context = _live_context(project, "root")
    resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
    baseline = deepcopy(dict(resolved))
    report, wires, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] == "contradictory" and not wires and not edges
    assert dict(resolved) == baseline


@pytest.mark.parametrize("mutation,diagnostic", [
    ("source-author", "missing_projection_source"),
    ("source-feature", "creation identity"),
    ("source-endpoint", "missing_projection_endpoint"),
    ("foreign-endpoint", "no longer belongs"),
    ("dependency", "dependencies"),
    ("self", "independent four-LINE"),
])
def test_real_source_identity_endpoint_and_dependency_failures(tmp_path, mutation, diagnostic):
    project = root_project(tmp_path / "root")
    sketch = cut_sketch(project)
    add_cut(project, sketch)
    if mutation == "source-author":
        project["sketches"][0]["created_at"] = "2026-11-07T09:00:00+00:00"
    elif mutation == "source-feature":
        project["features"][0]["created_at"] = "2026-11-07T09:00:00+00:00"
    elif mutation == "source-endpoint":
        sketch["constraints"][0]["projection_source"]["endpoint_source_keys"][0] = "topo_" + "0" * 64
    elif mutation == "foreign-endpoint":
        old_keys = sketch["constraints"][0]["projection_source"]["endpoint_source_keys"]
        vertex = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                      if item["kind"] == "vertex" and item["source_status"] == "unique" and item["source_keys"][0] not in old_keys)
        old_keys[0] = vertex["source_keys"][0]
    elif mutation == "dependency":
        project["features"][1]["depends_on"] = []
    else:
        project["features"][0]["parameters"]["sketch_id"] = "linked"
    result = build_geometry(project, tmp_path / "rejected")
    assert result["status"] == "geometry_failure", result
    assert diagnostic in "; ".join(result["diagnostics"])
    assert not (tmp_path / "rejected" / "model.step").exists()


def test_degenerate_normal_projection_and_ambiguous_actual_vertex_reject(tmp_path):
    project = root_project(tmp_path / "root")
    raw = {"sketch_id": "linked", "name": "退化", "plane": "YZ", "origin": [0, 0, 0],
           "datum_definition_id": "native", "datum_id": "top", "entities": [], "constraints": [],
           "created_at": CREATED, "modified_at": CREATED}
    reference = top_edge(project)
    result = preview_sketch({"project": project, "sketch": raw, "source_version": project["current_version"],
                            "projection_request": {"source_feature_id": "root", "part_id": "root", "reference_id": reference["reference_id"],
                                                   "fingerprint": reference["fingerprint"], "design_version": 1,
                                                   "entity_id": "projected", "constraint_id": "projection"}})
    assert "degenerate" in result["error"] and "sketch" not in result
    from app.sketch_projection import _live_context
    _, context = _live_context(project, "root")
    shape = context["shapes"]["root"]
    _, edge = topology.resolve(shape, "edge", reference["source_keys"][0])
    vertex = edge.Vertices()[0]
    original = topology.entries(shape)[vertex]
    topology.entries(shape)[vertex] = (original[0], True)
    try:
        with pytest.raises(ValueError, match="unique author identities"):
            _line_endpoints(shape, edge)
    finally:
        topology.entries(shape)[vertex] = original


def test_new_proposal_with_modifiers_requires_the_live_complete_root_edge(tmp_path):
    project = root_project(tmp_path / "root")
    original_parent = top_edge(project)["source_keys"][0]
    points = [[15, -1], [21, -1], [21, 1], [15, 1]]
    cutter = Sketch(sketch_id="corner", name="局部切除", origin=[0, 0, -1], created_at=CREATED, modified_at=CREATED,
                    entities=[{"entity_id": f"c{i}", "type": "line", "start": points[i], "end": points[(i + 1) % 4]} for i in range(4)],
                    constraints=[{"constraint_id": f"cf{i}", "kind": "fixed", "entity_ids": [f"c{i}"]} for i in range(4)]).model_dump()
    project["sketches"].append(cutter)
    project["features"].append(Feature(feature_id="corner-cut", name="局部切除", type="cut", depends_on=["root"],
                                       created_at=CREATED, modified_at=CREATED,
                                       parameters={"sketch_id": "corner", "length": 6, "reverse": False}).model_dump())
    project["current_version"] = 2
    result = build_geometry(project, tmp_path / "modified")
    assert result["status"] == "success", result["diagnostics"]
    project["geometry"] = result
    local = next(item for item in result["parts"][0]["topology_refs"] if item["kind"] == "edge" and original_parent in item["source_keys"])
    assert local["length_mm"] == pytest.approx(15)
    assert local["source_status"] == "unique" and local["selectable"]
    target = {"sketch_id": "linked", "name": "新投影", "plane": "XY", "origin": [0, 0, 0],
              "datum_definition_id": "native", "datum_id": "top", "entities": [], "constraints": [],
              "created_at": CREATED, "modified_at": CREATED}
    request = {"source_feature_id": "root", "part_id": "root", "reference_id": local["reference_id"],
               "fingerprint": local["fingerprint"], "design_version": 2, "entity_id": "projected", "constraint_id": "projection"}
    rejected = preview_sketch({"project": project, "sketch": target, "source_version": 2, "projection_request": request})
    assert "projection_endpoint" in rejected["error"] or "modified after" in rejected["error"]
    assert "sketch" not in rejected and "entities" not in rejected
    untouched = next(item for item in result["parts"][0]["topology_refs"] if item["kind"] == "edge"
                     and len(item["derived_points"]) == 2
                     and all(point["point_mm"][1:] == [10, 4] for point in item["derived_points"]))
    accepted = proposal(project, target, untouched)
    assert accepted["report"]["degrees_of_freedom"] == 0
    assert sorted(accepted["entities"][0][key] for key in ("start", "end")) == [[0, 10], [20, 10]]
    forged = deepcopy(accepted["sketch"])
    source = forged["constraints"][0]["projection_source"]
    source.update(source_key=original_parent, reference_id=local["reference_id"], fingerprint=local["fingerprint"])
    original = proposal(root_project(tmp_path / "again-root"))["sketch"]["constraints"][0]["projection_source"]
    source["endpoint_source_keys"] = original["endpoint_source_keys"]
    manual = preview_sketch({"project": project, "sketch": forged, "source_version": 2})
    assert "projection_endpoint" in manual["error"] or "modified after" in manual["error"]
    swapped = deepcopy(accepted["sketch"])
    swapped["constraints"][0]["projection_source"]["endpoint_source_keys"].reverse()
    rejected_roles = preview_sketch({"project": project, "sketch": swapped, "source_version": 2})
    assert "endpoint roles" in rejected_roles["error"]


def test_native_bbox_pivot_and_instance_pose_do_not_enter_definition_projection(tmp_path):
    project = root_project(tmp_path / "root")
    key = top_edge(project)["source_keys"][0]
    project["sketches"][0]["origin"] = [4, -3, 7]
    project["part_definitions"][0]["datums"][0]["pose"]["translation_mm"] = [4, -3, 11]
    project["instances"][0]["pose"] = {"translation_mm": [80, -20, 11], "rotation_xyzw": [0, 0, math.sqrt(.5), math.sqrt(.5)]}
    project["current_version"] = 2
    result = build_geometry(project, tmp_path / "placed")
    assert result["status"] == "success", result["diagnostics"]
    project["geometry"] = result
    reference = next(item for item in result["parts"][0]["topology_refs"] if item["kind"] == "edge" and key in item["source_keys"])
    assert all(point["point_mm"][0] == 84 and point["point_mm"][2] == 22 for point in reference["derived_points"])
    first = proposal(project, reference=reference)
    assert sorted(first["entities"][0][field] for field in ("start", "end")) == [[0, 0], [20, 0]]
    project["sketches"].append(first["sketch"])
    project["instances"][0]["pose"] = {"translation_mm": [-13, 9, 2], "rotation_xyzw": [math.sqrt(.5), 0, 0, math.sqrt(.5)]}
    project["current_version"] = 3
    moved = build_geometry(project, tmp_path / "moved")
    assert moved["status"] == "success", moved["diagnostics"]
    assert moved["projection_sketches"][0]["entities"] == first["entities"]
    assert moved["projection_sketches"][0]["constraints"] == first["sketch"]["constraints"]
    report = next(item for item in moved["sketch_reports"] if item["sketch_id"] == "linked")
    assert report["plane_frame"]["origin_mm"] == [4, -3, 11]


def test_construction_projection_equal_drives_additive_consumer_material(tmp_path):
    project = root_project(tmp_path / "root")
    sketch = proposal(project)["sketch"]
    points = [[0, 0], [20, 0], [20, 5], [0, 5]]
    sketch["entities"].extend({"entity_id": f"r{i}", "type": "line", "start": points[i], "end": points[(i + 1) % 4], "construction": False}
                              for i in range(4))
    sketch["constraints"].extend({"constraint_id": f"rjoin{i}", "kind": "coincident", "entity_ids": [f"r{i}", f"r{(i + 1) % 4}"]} for i in range(4))
    sketch["constraints"].extend({"constraint_id": f"rdir{i}", "kind": "horizontal" if i % 2 == 0 else "vertical", "entity_ids": [f"r{i}"]} for i in range(4))
    sketch["constraints"].extend([
        {"constraint_id": "anchor", "kind": "fixed_point", "entity_ids": ["r0"], "value": 0},
        {"constraint_id": "follow", "kind": "equal", "entity_ids": ["projected", "r0"]},
        {"constraint_id": "side", "kind": "length", "entity_ids": ["r1"], "value": 5},
    ])
    project["sketches"].append(Sketch.model_validate(sketch).model_dump())
    project["features"].append(Feature(feature_id="add", name="关联加料", type="extrude", depends_on=["root"],
                                       created_at=CREATED, modified_at=CREATED,
                                       parameters={"sketch_id": "linked", "length": 2, "reverse": False}).model_dump())
    project["current_version"] = 2
    results = []
    for width in (20, 24):
        if width != 20:
            resized(project, width)
        directory = tmp_path / f"add{width}"
        result = build_geometry(project, directory)
        assert result["status"] == "success", result["diagnostics"]
        shape = cq.importers.importStep(str(directory / "model.step")).val()
        reference = cq.Solid.makeBox(width, 10, 4).fuse(cq.Solid.makeBox(width, 5, 2, cq.Vector(0, 0, 4)))
        assert shape.isValid() and len(shape.Solids()) == 1 and BRepAlgoAPI_Check(shape.wrapped, False, True).IsValid()
        assert shape.Volume() == pytest.approx(width * 50, abs=1e-7)
        assert shape.cut(reference).Volume() <= 1e-8 and reference.cut(shape).Volume() <= 1e-8
        report = next(item for item in result["sketch_reports"] if item["sketch_id"] == "linked")
        assert report["degrees_of_freedom"] == 0 and report["closed_wire_count"] == 1
        assert result["projection_sketches"][0]["entities"][0]["construction"] is True
        results.append({"width": width, "volume_mm3": shape.Volume(), "report": report})
    record("additive-material", results)

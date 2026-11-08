"""Public canonical shared UV and private solver authority on transverse planes."""
from copy import deepcopy
import math

import pytest

from app import cad
from app.domain import Project, Sketch
from app.sketch_projection import (_live_context, resolve_projected_sketch, section_loop_input)
from app.sketch_section import resolve_line_section_loop
from app.sketch_solver import solve_sketch
from test_sketch_line_section_runtime import proposal, request, write
from test_sketch_line_section_sources import native_case


OBLIQUE_PUBLIC_CASES = [
    ("XY-positive", {"target_rotation": [math.sin(.05), 0, 0, math.cos(.05)]}),
    ("XY-negative", {"target_rotation": [-math.sin(.05), 0, 0, math.cos(.05)]}),
    ("reverse", {"reverse": True, "target_rotation": [math.sin(.05), 0, 0, math.cos(.05)]}),
    ("XZ-origin", {"plane": "XZ", "root_origin": [3, -2, 7],
                   "target_origin": [.25, -.4, .2], "target_rotation": [math.sin(.05), 0, 0, math.cos(.05)]}),
    ("YZ", {"plane": "YZ", "target_rotation": [0, math.sin(.05), 0, math.cos(.05)]}),
    ("concave-dual-axis", {"points": [[0, 0], [20, 0], [5, 4], [0, 10]],
        "target_rotation": [math.sin(.05) * math.cos(.025), math.cos(.05) * math.sin(.025),
                            -math.sin(.05) * math.sin(.025), math.cos(.05) * math.cos(.025)]}),
]


@pytest.mark.parametrize("name,options", OBLIQUE_PUBLIC_CASES, ids=[item[0] for item in OBLIQUE_PUBLIC_CASES])
def test_transverse_public_loop_keeps_canonical_shared_uv_and_requires_all_private_ids(tmp_path, name, options):
    case = native_case(tmp_path / "native", **options)
    project = case["project"]
    project["geometry"] = cad.build_geometry(project, tmp_path / "catalog")
    assert project["geometry"]["status"] == "success"
    result = proposal(project, case["target"], request(project, (3, 1, 0, 2)))
    canonical = Sketch.model_validate(result["sketch"]).model_dump()
    assert len(canonical["entities"]) == 5 and len(canonical["constraints"]) == 2
    assert result["entities"] == canonical["entities"]
    assert result["report"]["entity_count"] == 5 and result["report"]["constraint_count"] == 2
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    relation = canonical["constraints"][-1]
    source = relation["section_source"]
    entities = {item["entity_id"]: item for item in canonical["entities"]}
    incident_uv = {}
    for component in source["components"]:
        entity = entities[component["entity_id"]]
        for endpoint, uv in zip(component["endpoint_source_keys"], (entity["start"], entity["end"])):
            incident_uv.setdefault(endpoint, []).append(uv)
    assert len(incident_uv) == 4 and all(len(pair) == 2 and pair[0] == pair[1] for pair in incident_uv.values())
    saved = deepcopy(project)
    saved["sketches"][-1] = canonical
    Project.model_validate(saved)
    _, context = _live_context(saved, "root")
    resolved = resolve_projected_sketch(saved, canonical, context["shapes"], context["datums"], context["step_sources"])
    assert resolved.projection_entity_ids == frozenset(relation["entity_ids"])
    assert solve_sketch(deepcopy(dict(resolved)))["status"] == "invalid_geometry"
    assert solve_sketch(deepcopy(dict(resolved)), resolved_projection_ids=set(relation["entity_ids"][:-1]))["status"] == "invalid_geometry"
    assert solve_sketch(resolved)["degrees_of_freedom"] == 0
    actual = resolve_line_section_loop(saved, canonical, section_loop_input(source), context["shapes"]["root"],
        context["datums"], context["step_sources"], operation_id=relation["constraint_id"])
    for component, member in zip(source["components"], actual["components"]):
        assert entities[component["entity_id"]]["start"] == member["geometry"]["start"]
        assert entities[component["entity_id"]]["end"] == member["geometry"]["end"]
    write(tmp_path, "transverse-public-preview.json", result)


@pytest.mark.parametrize("slot", range(4))
def test_each_oblique_component_remains_a_physical_fixed_lock(tmp_path, slot):
    case = native_case(tmp_path / "native", **OBLIQUE_PUBLIC_CASES[0][1])
    project = case["project"]
    project["geometry"] = cad.build_geometry(project, tmp_path / "catalog")
    result = proposal(project, case["target"], request(project))
    raw = deepcopy(result["sketch"])
    entity_id = raw["constraints"][-1]["entity_ids"][slot]
    entity = next(item for item in raw["entities"] if item["entity_id"] == entity_id)
    raw["constraints"].append({"constraint_id": "conflict", "kind": "length", "entity_ids": [entity_id],
                              "value": math.dist(entity["start"], entity["end"]) + 1})
    project["sketches"][-1] = raw
    _, context = _live_context(project, "root")
    resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
    report, wires, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] in ("contradictory", "invalid_geometry") and not wires and not edges

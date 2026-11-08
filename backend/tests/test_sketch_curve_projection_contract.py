"""Circle/arc projection identity and geometry fields at the service boundary."""

from copy import deepcopy
import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.domain import Datum, Feature, PartDefinition, PartInstance, Project, Sketch
from app.service import DesignService
from app.store import DesignError
from test_sketch_projection_contract import linked_sketch


def curve_sketch(kind):
    raw = linked_sketch().model_dump()
    geometry = {"center": [0, 0], "radius": 10} if kind == "circle" else {
        "start": [10, 0], "through": [0, 10], "end": [-10, 0],
        "support_circle": {"center_mm": [0, 0], "radius_mm": 10}}
    raw["entities"][0] = {"entity_id": "projected", "type": kind, "construction": True, **geometry}
    if kind == "circle":
        raw["constraints"][0]["projection_source"]["endpoint_source_keys"] = []
    return Sketch.model_validate(raw)


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_curve_recovery_updates_only_geometry_and_keeps_author_and_audit(kind):
    original = curve_sketch(kind)
    raw = original.model_dump()
    entity = raw["entities"][0]
    if kind == "circle":
        entity.update(center=[1, 2], radius=12)
    else:
        entity.update(start=[13, 2], through=[1, 14], end=[-11, 2],
                      support_circle={"center_mm": [1, 2], "radius_mm": 12})
    project = SimpleNamespace(sketches=[original])
    DesignService._refresh_projection_sketches(project, [raw])
    assert project.sketches[0].entities[0].model_dump() == Sketch.model_validate(raw).entities[0].model_dump()
    assert project.sketches[0].entities[1] == original.entities[1]
    assert project.sketches[0].constraints == original.constraints
    with pytest.raises(DesignError, match="不能直接编辑"):
        DesignService._validate_sketch_projections(project, Sketch.model_validate(raw), original)
    allowed = original.model_dump()
    allowed["entities"][0]["construction"] = False
    DesignService._validate_sketch_projections(project, Sketch.model_validate(allowed), original)
    with pytest.raises(ValueError, match="identity"):
        DesignService._refresh_projection_sketches(SimpleNamespace(sketches=[original]), [allowed])
    allowed["constraints"] = []
    with pytest.raises(DesignError, match="不能单独解除"):
        DesignService._validate_sketch_projections(project, Sketch.model_validate(allowed), original)
    allowed["entities"] = allowed["entities"][1:]
    DesignService._validate_sketch_projections(project, Sketch.model_validate(allowed), original)


@pytest.mark.parametrize("kind,count", [("circle", 1), ("circle", 2), ("arc", 0), ("arc", 1), ("arc", 3)])
def test_curve_endpoint_shape_cannot_swap_full_circle_and_finite_arc(kind, count):
    raw = curve_sketch(kind).model_dump()
    raw["constraints"][0]["projection_source"]["endpoint_source_keys"] = ["topo_" + char * 64 for char in "bcd"[:count]]
    with pytest.raises(ValidationError):
        Sketch.model_validate(raw)


@pytest.mark.parametrize("kind", ["circle", "arc"])
@pytest.mark.parametrize("change", ["ordinary", "source", "metadata", "order", "type"])
def test_curve_recovery_rejects_changes_outside_geometry(kind, change):
    original = curve_sketch(kind)
    raw = original.model_dump()
    if change == "ordinary":
        raw["entities"][1]["end"] = [20, 3]
    elif change == "source":
        raw["constraints"][0]["projection_source"]["source_key"] = "topo_" + "d" * 64
    elif change == "metadata":
        raw["origin"] = [1, 0, 0]
    elif change == "order":
        raw["entities"].reverse()
    else:
        raw["entities"][0] = {"entity_id": "projected", "type": "line", "construction": True,
                              "start": [0, 0], "end": [20, 0]}
        raw["constraints"][0]["projection_source"]["endpoint_source_keys"] = ["topo_" + "b" * 64, "topo_" + "c" * 64]
    with pytest.raises((ValueError, ValidationError)):
        DesignService._refresh_projection_sketches(SimpleNamespace(sketches=[original]), [raw])


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_project_graph_accepts_only_the_matching_independent_curve_profile(kind):
    linked = curve_sketch(kind)
    entity = linked.entities[0].model_dump()
    entity.update(entity_id="source", construction=False)
    profile_entities = [entity]
    if kind == "arc":
        profile_entities.append({"entity_id": "chord", "type": "line", "start": entity["end"], "end": entity["start"]})
    profile = Sketch(sketch_id="root-profile", name="来源", entities=profile_entities)
    root = Feature(feature_id="root", type="extrude", name="根体", created_at="2026-11-07",
                   parameters={"sketch_id": "root-profile", "length": 4, "reverse": False})
    definition = PartDefinition(definition_id="definition", name="零件", kind="manufactured", source_part_id="root",
                                source_feature_ids=["root"], datums=[Datum(datum_id="plane", name="平面", kind="plane")])
    project = Project(name="合同", current_version=3, template_id="blank", sketches=[profile, linked], features=[root],
                      part_definitions=[definition], instances=[PartInstance(instance_id="part", definition_id="definition", name="零件")])
    raw = project.model_dump()
    raw["sketches"][0]["entities"].append({"entity_id": "extra", "type": "line", "start": [0, 0], "end": [1, 0], "construction": True})
    with pytest.raises(ValidationError, match="native"):
        Project.model_validate(raw)
    missing = deepcopy(project.model_dump())
    missing["features"][0]["created_at"] = "2026-11-08"
    with pytest.raises(ValidationError, match="native"):
        Project.model_validate(missing)


@pytest.mark.parametrize("kind,field", [("circle", "center"), ("circle", "radius"), ("arc", "start"),
                                       ("arc", "through"), ("arc", "end"), ("arc", "support-center"), ("arc", "support-radius")])
def test_new_curve_binding_checks_every_actual_geometry_field(monkeypatch, kind, field):
    sketch = curve_sketch(kind)
    service = DesignService(SimpleNamespace(), build=lambda *_: None)
    monkeypatch.setattr(service, "_validate_sketch_projections", lambda *_: None)
    authority = {"report": {"status": "solved"}, "entities": [item.model_dump() for item in sketch.entities]}

    async def preview(*_):
        return authority

    monkeypatch.setattr(service, "_solve_sketch_preview", preview)
    project = SimpleNamespace(sketches=[])
    asyncio.run(service._validate_new_projection_bindings(project, sketch))
    entity = authority["entities"][0]
    if field == "support-center":
        entity["support_circle"]["center_mm"][0] += 1e-5
    elif field == "support-radius":
        entity["support_circle"]["radius_mm"] += 1e-5
    elif field == "radius":
        entity[field] += 1e-5
    else:
        entity[field][0] += 1e-5
    with pytest.raises(DesignError, match="真实上游"):
        asyncio.run(service._validate_new_projection_bindings(project, sketch))

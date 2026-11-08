import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BOPAlgo import BOPAlgo_SelfIntersect

from app import topology
from app.cad import GeometryFailure, _authored_edges, _make_feature, _plane_for_sketch, build_geometry
from app.main import create_app
from sketch_fixtures import authored_arc
from test_coincident_sketch_topology import SHELL, shared_arc_sketch, solved
from test_shared_loft_probe import restored_step
from test_sketch_chamfer import artifact_bytes, blank_project, login
from test_topology_references import change


def mixed_sections():
    data = []
    for index, radius in enumerate((5, 6, 7)):
        sketch = shared_arc_sketch(radius)
        sketch["sketch_id"] = f"section{index}"
        sketch["origin"] = [0, 0, 4 * index]
        if index == 1:
            inner = next(entity for entity in sketch["entities"] if entity["entity_id"] == "inner-b")
            inner.update(authored_arc({**inner, "through": [0, 3.25]}))
        data.append(solved(sketch, origin=sketch["origin"]))
    return data


def test_mixed_retained_discarded_loft_rejects_membrane_and_boolean_invalid_raw_fallback(tmp_path):
    data = mixed_sections()
    defaults = [_authored_edges(item) for item in data]
    assert defaults[0] is None and len(defaults[1]) == 6 and defaults[2] is None
    shared = [authors is None for authors in defaults]
    authors = [default if default is not None else _authored_edges(item, face_profile=True)
               for default, item in zip(defaults, data)]
    assert shared == [True, False, True]
    assert all(item is not None and len(item) == 6 for item in authors)
    faces = [topology._profile_face(item[4], cq.Location(), copy_inputs=True) for item in data]
    assert all(face.isValid() for face, _ in faces)
    assert [len(actual) for _, actual in faces] == [4, 6, 4]
    solver_wires = [item[1][0] for item in data]
    assert all(wire.isValid() and wire.IsClosed() and len(wire.Edges()) == 6 for wire in solver_wires)
    locations = [_plane_for_sketch(item[0], item[2]).location for item in data]
    ids = [item[3]["sketch_id"] for item in data]
    legacy = cq.Solid.makeLoft([wire.copy().moved(location) for wire, location in zip(solver_wires, locations)], False)
    assert legacy.isValid() and len(legacy.Solids()) == 1
    baseline = restored_step(legacy, tmp_path / "mixed-legacy.step")
    for shape in (legacy, baseline):
        check = BRepAlgoAPI_Check(shape.wrapped, False, True)
        assert not check.IsValid()
        assert any(problem.GetCheckStatus() == BOPAlgo_SelfIntersect for problem in check.Result())
    with pytest.raises(ValueError, match="both retained and discarded authors"):
        topology.loft(authors, locations, "mixed-loft", ids, False,
                      shared_profiles=shared, solver_wires=solver_wires)
    with pytest.raises(GeometryFailure, match="invalid_solid: shared loft fallback has self-intersections"):
        _make_feature({"type": "loft", "feature_id": "mixed-loft"},
                      {"section_sketch_ids": ids, "ruled": False}, SHELL,
                      dict(zip(ids, data)), [], [], [])
    assert not (tmp_path / "mixed-fallback.step").exists()


def test_boolean_invalid_shared_loft_failure_preserves_api_version_history_and_previous_step(tmp_path):
    sections = [item[3] for item in mixed_sections()]
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        source = {"sketch_id": "source", "name": "原轮廓", "entities": [
            {"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "source-solid", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": source}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "source-solid", "name": "原实体", "type": "extrude",
                "depends_on": [], "parameters": {"sketch_id": "source", "length": 4, "reverse": False}}}},
        ]})
        store = client.app.state.service.store
        def snapshot():
            versions = store.versions(project["id"])
            return {"current": store.load_raw(project["id"]), "versions": versions,
                    "history": {item["version"]: (store.load_raw(project["id"], item["version"]),
                        artifact_bytes(store, {"id": project["id"], "current_version": item["version"]}))
                        for item in versions}}
        before = snapshot()
        previous_path = tmp_path / "previous.step"
        previous_path.write_bytes(next(contents for path, contents in artifact_bytes(store, project).items() if path.endswith("model.step")))
        previous = cq.importers.importStep(str(previous_path)).val()
        independent = cq.Solid.makeCylinder(2, 4)
        assert previous.isValid() and BRepAlgoAPI_Check(previous.wrapped, False, True).IsValid()
        assert previous.cut(independent).Volume() < 1e-6 and independent.cut(previous).Volume() < 1e-6
        rejected = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"],
            "arguments": {"idempotency_key": "invalid-shared-loft", "changes": [
                *[{"tool": "create_sketch", "arguments": {"sketch": section}} for section in sections],
                {"tool": "create_feature", "arguments": {"feature": {"feature_id": "mixed-loft", "name": "混合放样", "type": "loft",
                    "depends_on": [], "parameters": {"section_sketch_ids": [section["sketch_id"] for section in sections], "ruled": False}}}},
            ]}})
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["detail"]["code"] == "geometry_failure"
        assert "shared loft fallback has self-intersections" in rejected.text
        assert snapshot() == before
        assert client.get(url).json()["current_version"] == project["current_version"]


@pytest.mark.parametrize("kind", ["rectangle", "circle"])
def test_legal_raw_loft_without_proven_authors_keeps_real_step_and_independent_material(kind, tmp_path):
    data = []
    for index in range(2):
        if kind == "circle":
            entities = [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3}]
        else:
            points = [[-2, -2], [2, -2], [2, 2], [-2, 2]]
            entities = [{"entity_id": f"line{slot}", "type": "line", "start": point, "end": points[(slot + 1) % 4]}
                        for slot, point in enumerate(points)]
        section = {"sketch_id": f"section{index}", "name": "普通轮廓", "entities": entities,
                   "constraints": [{"kind": "fixed", "entity_ids": [entity["entity_id"]]} for entity in entities]}
        # A caller without exact author history still uses the already solved wire.
        data.append(solved(section, origin=(0, 0, 8 * index))[:4])
    ids = [item[3]["sketch_id"] for item in data]
    assert all(_authored_edges(item) is None and _authored_edges(item, face_profile=True) is None for item in data)
    shape = _make_feature({"type": "loft", "feature_id": "raw-loft"}, {"section_sketch_ids": ids, "ruled": False},
                          SHELL, dict(zip(ids, data)), [], [], [])
    independent = cq.Solid.makeCylinder(3, 8) if kind == "circle" else cq.Solid.makeBox(4, 4, 8, cq.Vector(-2, -2, 0))
    assert not topology.entries(shape)
    restored = restored_step(shape, tmp_path / f"{kind}.step")
    for actual in (shape, restored):
        assert BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid()
        assert actual.cut(independent).Volume() < 1e-6
        assert independent.cut(actual).Volume() < 1e-6

"""The history cursor selects evaluated geometry without rewriting author inputs."""
import copy

import pytest

from app.domain import BrepDatumSource, Datum, Feature, NamedParameter, PartDefinition, PartInstance, Project, Sketch
from test_sketch_features import rectangle


def contract_project():
    sketches = [Sketch.model_validate(rectangle("base", "XY", [0, 0, 0], 20, 20)),
                Sketch(sketch_id="hole-profile", name="孔", plane="XY", origin=[0, 0, 0], entities=[
                    {"entity_id": "rim", "type": "circle", "center": [10, 10], "radius": 2}]),
                Sketch(sketch_id="independent", name="独立草图", plane="XY", origin=[0, 0, 0], entities=[
                    {"entity_id": "segment", "type": "line", "start": [0, 0], "end": [1, 0], "construction": True}])]
    return Project(template_id="blank", sketches=sketches, features=[
        Feature(feature_id="block", name="块", type="extrude", parameters={"sketch_id": "base", "length": 20}),
        Feature(feature_id="hole", name="孔", type="hole", parameters={"sketch_id": "hole-profile", "length": 20}, depends_on=["block"]),
        Feature(feature_id="finish", name="倒角", type="chamfer", parameters={"target_feature_id": "block", "size": .5}, depends_on=["block"]),
    ])


def test_history_prefix_keeps_author_features_suppression_and_full_input_dimensions():
    project = contract_project()
    project.features[1].suppressed, project.features[1].status = True, "suppressed"
    before = copy.deepcopy(project.model_dump())
    project.rollback_before_feature_id = "finish"
    assert [item.feature_id for item in project.history_features] == ["block", "hole"]
    assert [item.feature_id for item in project.active_features] == ["block"]
    assert project.model_dump()["features"] == before["features"]
    project.named_parameters = [NamedParameter(name="input", expression="${feature:finish.size}", unit="mm")]
    project.resolve_parameters()
    assert project.named_parameters[0].value == .5
    assert Project.model_validate(project.model_dump()).rollback_before_feature_id == "finish"


@pytest.mark.parametrize("anchor", ["unknown", "", "unsafe/id", True, 3])
def test_cursor_requires_a_saved_safe_feature_identity(anchor):
    raw = contract_project().model_dump()
    raw["rollback_before_feature_id"] = anchor
    with pytest.raises(ValueError):
        Project.model_validate(raw)


def test_sketch_report_roster_omits_dormant_local_frames_but_retains_independent_inputs():
    project = contract_project()
    project.part_definitions = [PartDefinition(definition_id="block", name="块", kind="manufactured",
        source_part_id="block", source_feature_ids=["block"], datums=[Datum(datum_id="plane", name="面", kind="plane")])]
    project.instances = [PartInstance(instance_id="block", definition_id="block", name="块")]
    project.sketches[1].datum_definition_id, project.sketches[1].datum_id = "block", "plane"
    project = Project.model_validate(project.model_dump())
    assert project.evaluation_sketch_ids == {"base", "hole-profile", "independent"}
    project.rollback_before_feature_id = "hole"
    assert project.evaluation_sketch_ids == {"base", "independent"}
    project.rollback_before_feature_id = "block"
    assert not project.active_features and project.evaluation_sketch_ids == {"base", "independent"}
    project.rollback_before_feature_id = None
    assert project.evaluation_sketch_ids == {"base", "hole-profile", "independent"}


def test_active_prefix_cannot_consume_a_later_geometric_dependency():
    project = contract_project()
    project.features[0].depends_on = ["hole"]
    project.features[1].depends_on = []
    project.rollback_before_feature_id = "hole"
    with pytest.raises(ValueError, match="rollback_dependency"):
        Project.model_validate(project.model_dump())


def test_dormant_root_configuration_is_inactive_without_becoming_suppressed():
    project = contract_project()
    project.features.append(Feature(feature_id="second", name="第二块", type="extrude",
        parameters={"sketch_id": "base", "length": 10}))
    project.part_definitions = [PartDefinition(definition_id="second", name="第二块", kind="manufactured",
        source_part_id="second", source_feature_ids=["second"])]
    project.instances = [PartInstance(instance_id="copy", definition_id="second", name="副本",
        pose={"translation_mm": [30, 0, 0]})]
    before = project.model_dump()
    project.rollback_before_feature_id = "second"
    assert project.inactive_definition_ids == {"second"}
    assert project.suppressed_definition_ids == set()
    assert project.model_dump()["part_definitions"] == before["part_definitions"]
    assert project.model_dump()["instances"] == before["instances"]


def test_rollback_validation_keeps_suppression_diagnostics_independent():
    project = contract_project()
    project.features[0].suppressed, project.features[0].status = True, "suppressed"
    project.validate_rollback()
    with pytest.raises(ValueError, match="suppressed_dependency"):
        Project.model_validate(project.model_dump())


@pytest.mark.parametrize("origin", [
    {"project_id": "foreign", "design_version": 2},
    {"project_id": "", "design_version": 3},
    {"project_id": "foreign", "design_version": True},
])
def test_datum_origin_preserves_exact_saved_revision_and_strict_context(origin):
    with pytest.raises(ValueError):
        BrepDatumSource(part_id="block", reference_id="brep_" + "a" * 64,
                        fingerprint="a" * 64, design_version=3, topology_origin=origin)

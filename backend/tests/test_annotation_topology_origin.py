"""Foreign annotation revisions remain explicit and never pass as a current target."""

import pytest
from pydantic import ValidationError

from app.domain import DrawingAnnotation, Project


def annotation(**changes):
    return {"annotation_id": "imported-position", "brep_part_id": "part",
            "brep_reference_id": "brep_" + "a" * 64, "brep_design_version": 3,
            "brep_source_key": "topo_" + "b" * 64, "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "Original position tolerance", **changes}


def test_foreign_annotation_keeps_original_revision_above_new_project_revision():
    raw = annotation(topology_origin={"project_id": "original-project", "design_version": 3})
    project = Project(id="new-project", name="Imported", current_version=1, drawing_annotations=[raw])
    assert project.drawing_annotations[0].brep_design_version == 3
    assert project.drawing_annotations[0].topology_origin.project_id == "original-project"
    assert project.drawing_annotations[0].brep_reference_id == raw["brep_reference_id"]


@pytest.mark.parametrize("origin", [None, {"project_id": "new-project", "design_version": 3},
                                    {"project_id": "original-project", "design_version": 2}])
def test_future_annotation_cannot_bypass_revision_validation(origin):
    with pytest.raises(ValidationError):
        Project(id="new-project", name="Imported", current_version=1,
                drawing_annotations=[annotation(topology_origin=origin)])


def test_annotation_origin_requires_a_brep_target():
    with pytest.raises(ValidationError):
        DrawingAnnotation(annotation_id="parameter", feature_id="part", parameter="length",
                          topology_origin={"project_id": "original-project", "design_version": 3},
                          kind="linear", value=0.1, source_kind="user_instruction", source_reference="Original tolerance")

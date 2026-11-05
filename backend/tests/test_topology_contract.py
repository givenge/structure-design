import pytest
from pydantic import ValidationError

from app.domain import BrepReference, GeometryPart, brep_reference_id


KEY = "topo_" + "a" * 64


def face(fingerprint="b" * 64, **values):
    return {"reference_id": brep_reference_id(1, "body", "face", fingerprint),
            "fingerprint": fingerprint, "design_version": 1, "kind": "face", "geometry_type": "PLANE",
            "point_mm": [0, 0, 10], "normal": [0, 0, 1], "area_mm2": 200, "selectable": True,
            "source_keys": [KEY], "source_status": "unique", **values}


@pytest.mark.parametrize("values", [
    {"source_keys": []}, {"source_keys": [KEY, KEY]}, {"source_keys": ["index:1"]},
    {"source_status": "untracked"}, {"source_keys": [KEY, "topo_" + "c" * 64]},
])
def test_worker_cannot_claim_unproven_unique_source(values):
    with pytest.raises(ValidationError):
        BrepReference.model_validate(face(**values))


def test_worker_must_report_split_sources_as_ambiguous():
    part = {"part_id": "body", "feature_ids": ["body"], "name": "body", "kind": "manufactured",
            "bbox": {"min": [0, 0, 0], "max": [10, 20, 10]}, "volume_mm3": 2000,
            "mesh": {"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "triangles": [0, 1, 2],
                     "triangle_reference_indices": [0]}, "topology_refs": [face(), face("c" * 64)]}
    with pytest.raises(ValidationError, match="split topology source"):
        GeometryPart.model_validate(part)
    for reference in part["topology_refs"]:
        reference["source_status"] = "ambiguous"
    assert len(GeometryPart.model_validate(part).topology_refs) == 2

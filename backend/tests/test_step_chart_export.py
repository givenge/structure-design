"""Dynamic smooth-loft qualification and standard STEP export obligations."""

import cadquery as cq
import pytest

from app import step_export
from app import cad, topology
from OCP.BRep import BRep_Tool
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from test_p93_sweep_loft_sources import multi_sections, primitive


@pytest.mark.parametrize("count", [3, 4])
def test_smooth_plan_uses_actual_native_chart_without_transfer(count, monkeypatch, tmp_path):
    shape = primitive(multi_sections(count), False)
    before, after = tmp_path / "before.brep", tmp_path / "after.brep"
    shape.exportBrep(str(before))
    monkeypatch.setattr(step_export, "STEPControl_Writer", lambda: pytest.fail("qualification must not transfer"))
    plan = step_export.native_plan(shape)
    assert len(plan["direct"]) == len(plan["charts"]) == 1
    assert len(plan["bare"]) == 2 and len(plan["members"]) == 26
    chart, opposite = next(iter(plan["charts"].values()))
    assert chart["surface_degrees"] == (1, 8 if count == 3 else 12)
    assert all(bound < 1e-9 for bound in chart["bounds"].values())
    assert opposite in shape.Edges()
    shape.exportBrep(str(after))
    assert before.read_bytes() == after.read_bytes()


def test_smooth_chart_rejects_unqualified_non_loft_without_transfer(monkeypatch):
    shape = cq.Solid.makeBox(2, 3, 4)
    monkeypatch.setattr(step_export, "STEPControl_Writer", lambda: pytest.fail("qualification must not transfer"))
    assert not step_export.native_plan(shape)["charts"]


@pytest.mark.parametrize("count", [3, 4])
def test_smooth_step_preserves_native_vertices_and_material(count, tmp_path):
    shape = primitive(multi_sections(count), False)
    before, after, path = [tmp_path / name for name in ("before.brep", "after.brep", "model.step")]
    shape.exportBrep(str(before))
    step_export.write_step(shape, path, required_parts=[shape])
    reader = STEPControl_Reader()
    assert reader.ReadFile(str(path)) == IFSelect_RetDone and reader.TransferRoots() == 1
    saved = cq.Shape.cast(reader.OneShape())
    assert saved.isValid() and len(saved.Solids()) == 1
    assert (len(saved.Vertices()), len(saved.Edges()), len(saved.Faces())) == (8, 12, 6)
    assert sorted(BRep_Tool.Pnt_s(v.wrapped).Coord() for v in saved.Vertices()) == sorted(
        BRep_Tool.Pnt_s(v.wrapped).Coord() for v in shape.Vertices())
    assert abs(topology.volume(saved) - topology.volume(shape)) <= 1e-8
    assert cad._same_loft_material(saved, shape)
    shape.exportBrep(str(after))
    assert before.read_bytes() == after.read_bytes()

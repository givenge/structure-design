"""Material provenance and the single current Project contract."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain import PartDefinition
from app.main import create_app
from app.materials import ManufacturingSettings, MaterialPrice, MaterialSnapshot, MaterialSource, SheetMetalBendData, material_catalog, process_catalog
from auth_helpers import login
from test_domain_service import fake_geometry


def user_material(process="cnc", density=2.7):
    return MaterialSnapshot(
        material_id="user-material", revision="1", family="测试材料", grade="用户指定", condition="仅用于计算测试",
        process=process, density_g_cm3=density,
        source=MaterialSource(kind="user", title="测试输入", publisher="测试用户", revision="1"),
    )


@pytest.mark.parametrize("patch", [
    {"density_g_cm3": 0}, {"density_g_cm3": -1}, {"density_g_cm3": True}, {"density_g_cm3": float("nan")},
    {"young_modulus_mpa": float("inf")}, {"poisson_ratio": 0.5}, {"poisson_ratio": -1},
    {"allowable_stress_mpa": 100}, {"data_scope": "printed"}, {"process": "casting"},
    {"material_id": "bad/id"}, {"unverified_strength": 200},
])
def test_material_rejects_invalid_or_unattributed_properties(patch):
    with pytest.raises(ValidationError):
        MaterialSnapshot.model_validate({**user_material().model_dump(), **patch})


@pytest.mark.parametrize("patch", [
    {"url": "file:///etc/passwd"}, {"url": "https://name:secret@example.com/data"},
    {"url": "https:example.com"}, {"url": "https://example.com:bad/data"},
    {"url": "https://example.com\\data"}, {"url": "https://example.com/\n"},
    {"url": "https://%"}, {"url": "https://127.0.0.999/data"}, {"url": "https://example.com/\x00"},
    {"retrieved_on": "2026-02-30"}, {"sha256": "x" * 64}, {"kind": "manufacturer"},
])
def test_material_source_boundary(patch):
    with pytest.raises(ValidationError):
        MaterialSource.model_validate({"kind": "user", "title": "测试", "publisher": "用户", "revision": "1", **patch})


def test_frozen_custom_material_price_and_process_are_explicit():
    material = user_material("fdm")
    material.family = "ABS"
    assert ManufacturingSettings(process="fdm", material=material).material.family == "ABS"
    with pytest.raises(ValidationError, match="not applicable"):
        ManufacturingSettings(process="injection_molding", material=material)
    source = material.source
    with pytest.raises(ValidationError):
        MaterialPrice(per_kg=10, currency="USD", source=source)
    with pytest.raises(ValidationError):
        MaterialPrice(per_kg=10, currency="USD", as_of="2026-02-30", source=source)
    with pytest.raises(ValidationError):
        MaterialPrice(per_kg=10, currency="usd", as_of="2026-10-19", source=source)
    material.price = MaterialPrice(per_kg=10, currency="USD", as_of="2026-10-19", source=source)
    assert MaterialSnapshot.model_validate_json(material.model_dump_json()) == material
    assert material.allowable_stress_mpa is None and material.young_modulus_mpa is None


def test_sheet_metal_bend_data_is_frozen_with_matching_part_material():
    material = next(item for item in material_catalog() if item.material_id == "sheet_metal-spcc")
    bend_data = SheetMetalBendData(
        material_grade=material.grade, thickness_mm=2, inside_radius_mm=2, k_factor=0.33,
        source_title="Test bend table", source_revision="R1", source_url="https://example.invalid/bends",
        retrieved_on="2026-10-20",
    )
    assert ManufacturingSettings(process="sheet_metal", material=material,
                                 sheet_metal_bend_data=bend_data).sheet_metal_bend_data == bend_data
    with pytest.raises(ValidationError, match="match the selected sheet metal material"):
        ManufacturingSettings(process="sheet_metal", material=material,
                              sheet_metal_bend_data=bend_data.model_copy(update={"material_grade": "304"}))
    with pytest.raises(ValidationError, match="only to sheet metal"):
        ManufacturingSettings(process="cnc", material=user_material("cnc"), sheet_metal_bend_data=bend_data)


def test_part_manufacturing_requires_physical_geometry_and_matching_material():
    settings = ManufacturingSettings(process="cnc", material=user_material("cnc"))
    generated = PartDefinition(definition_id="shell", name="壳体", kind="manufactured",
                               source_part_id="shell", source_feature_ids=["shell"], manufacturing=settings)
    assert generated.manufacturing.material.material_id == "user-material"
    imported = PartDefinition(definition_id="imported", name="导入件", kind="manufactured",
                             import_id="step", source_node_id="node", source_has_geometry=True,
                             manufacturing=settings)
    assert imported.source_has_geometry
    with pytest.raises(ValidationError):
        PartDefinition(definition_id="purchase", name="采购件", kind="purchased", manufacturing=settings)
    with pytest.raises(ValidationError):
        PartDefinition(definition_id="reference", name="包络", kind="reference", manufacturing=settings)


def test_catalog_process_scopes_match_current_cad_paths():
    materials = material_catalog()
    expected = {
        "injection_molding": {"ABS", "PC", "PC/ABS", "PP", "PA6", "POM"},
        "cnc": {"6061-T6", "7075-T6", "304", "45钢", "POM"},
        "sheet_metal": {"SPCC", "SGCC", "304", "5052-H32"},
        "fdm": {"PLA", "PETG", "ABS"},
    }
    assert {(material.process, material.family) for material in materials} == {
        (process, family) for process, families in expected.items() for family in families
    }
    assert len(materials) == 18
    assert all(material.source.url and material.source.sha256 and material.source.retrieved_on for material in materials)
    assert all(material.allowable_stress_mpa is None and material.price is None for material in materials)
    supports = {row["process"]: row["cad_support"] for row in process_catalog()}
    assert supports == {
        "injection_molding": "enclosure_template_only", "cnc": "cnc_3axis_milling_drilling",
        "sheet_metal": "sheet_metal_bend_dxf", "fdm": "fdm_print_checks",
    }


@pytest.mark.integration
def test_current_catalog_part_selection_and_bom_are_version_bound(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        login(client)
        materials = client.get("/api/v1/catalog/materials")
        processes = client.get("/api/v1/catalog/processes")
        assert materials.status_code == 200 and len(materials.json()) == 18
        assert processes.status_code == 200 and len(processes.json()) == 4
        assert client.get("/api/v2/health").status_code == 404

        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        definitions = [item for item in project["part_definitions"] if item["kind"] == "manufactured"]
        assert len(definitions) == 2
        assert {item["manufacturing"]["process"] for item in definitions} == {"injection_molding"}
        cnc = next(item for item in materials.json() if item["process"] == "cnc")
        target = definitions[-1]
        assigned = client.post(f"/api/v1/projects/{project['id']}/tools", json={
            "tool": "update_part_manufacturing", "expected_version": 1,
            "arguments": {"definition_id": target["definition_id"], "material_id": cnc["material_id"]},
        })
        assert assigned.status_code == 200, assigned.text
        current = assigned.json()["project"]
        assert current["current_version"] == 2
        updated = next(item for item in current["part_definitions"] if item["definition_id"] == target["definition_id"])
        assert updated["manufacturing"]["process"] == "cnc"
        assert updated["manufacturing"]["material"] == cnc
        check = next(item for item in current["checks"] if item["rule_id"] == "manufacturing.part_process_scope")
        assert check["status"] == "not_checked" and target["definition_id"] in check["feature_ids"]

        old_bom = client.get(f"/api/v1/projects/{project['id']}/bom?version=1").json()
        bom = client.get(f"/api/v1/projects/{project['id']}/bom?version=2").json()
        assert old_bom["schema_version"] == bom["schema_version"] == "1.0"
        assert {row["process"] for row in old_bom["rows"]} == {"injection_molding"}
        assert {row["process"] for row in bom["rows"]} == {"injection_molding", "cnc"}
        assert bom["mass_complete"] and bom["total_mass_g"] == pytest.approx(bom["known_mass_g"])

        csv_response = client.get(f"/api/v1/projects/{project['id']}/export/bom?version=2")
        assert csv_response.status_code == 200
        assert "cnc" in csv_response.content.decode("utf-8-sig")

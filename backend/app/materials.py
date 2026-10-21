"""Process-specific material snapshots; published properties are not design approval."""
from datetime import date
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, HttpUrl, TypeAdapter, model_validator

from .base import StrictModel


Process = Literal["injection_molding", "cnc", "sheet_metal", "fdm"]


class MaterialSource(StrictModel):
    kind: Literal["manufacturer", "reference", "user"]
    title: str = Field(min_length=1, max_length=300)
    publisher: str = Field(min_length=1, max_length=100)
    revision: str = Field(min_length=1, max_length=100)
    retrieved_on: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    url: str | None = Field(default=None, max_length=2000)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def provenance(self):
        if self.retrieved_on is not None:
            date.fromisoformat(self.retrieved_on)
        if self.url is not None:
            parsed = urlparse(self.url)
            parsed.port  # Reject malformed ports before exposing the URL to browser clients.
            if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password or "\\" in self.url or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in self.url):
                raise ValueError("Material source must be an HTTP(S) URL without credentials")
            TypeAdapter(HttpUrl).validate_python(self.url)
        if self.kind in ("manufacturer", "reference") and (self.url is None or self.sha256 is None or self.retrieved_on is None):
            raise ValueError("Published data requires a source URL, retrieval date and document digest")
        return self


class MaterialPrice(StrictModel):
    per_kg: float = Field(ge=0, le=1e9)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    as_of: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: MaterialSource

    @model_validator(mode="after")
    def price_date(self):
        date.fromisoformat(self.as_of)
        return self


class MaterialSnapshot(StrictModel):
    material_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    revision: str = Field(min_length=1, max_length=100)
    family: str = Field(min_length=1, max_length=100)
    grade: str = Field(min_length=1, max_length=100)
    condition: str = Field(min_length=1, max_length=300)
    process: Process
    data_scope: Literal["bulk", "printed", "unspecified"] = "unspecified"
    density_g_cm3: float | None = Field(default=None, gt=0, le=30)
    young_modulus_mpa: float | None = Field(default=None, gt=0, le=1e6)
    poisson_ratio: float | None = Field(default=None, gt=-1, lt=0.5)
    allowable_stress_mpa: float | None = Field(default=None, gt=0, le=1e6)
    allowable_source: MaterialSource | None = None
    source: MaterialSource
    test_conditions: str = Field(default="未提供", min_length=1, max_length=2000)
    notes: list[str] = Field(default_factory=list, max_length=30)
    price: MaterialPrice | None = None

    @model_validator(mode="after")
    def allowable_provenance(self):
        if (self.allowable_stress_mpa is None) != (self.allowable_source is None):
            raise ValueError("Design allowable stress requires its own source; typical tensile/yield values are not allowables")
        if self.data_scope == "printed" and self.process != "fdm":
            raise ValueError("Printed material data is specific to FDM")
        return self


class SheetMetalBendData(StrictModel):
    material_grade: str = Field(min_length=1, max_length=100)
    thickness_mm: float = Field(gt=0, le=100)
    inside_radius_mm: float = Field(gt=0, le=100)
    k_factor: float = Field(gt=0, lt=1)
    source_title: str = Field(min_length=1, max_length=300)
    source_revision: str = Field(min_length=1, max_length=100)
    source_url: str = Field(min_length=1, max_length=2000)
    retrieved_on: str = Field(min_length=10, max_length=10, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

    @model_validator(mode="after")
    def valid_source(self):
        parsed = urlparse(self.source_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password
                or "\\" in self.source_url or any(char.isspace() for char in self.source_url)):
            raise ValueError("Bend data source must be an HTTP(S) URL without credentials")
        try:
            date.fromisoformat(self.retrieved_on)
        except ValueError:
            raise ValueError("Bend data retrieval date must be a real ISO date") from None
        return self


class ManufacturingSettings(StrictModel):
    process: Process
    material: MaterialSnapshot
    sheet_metal_bend_data: SheetMetalBendData | None = None

    @model_validator(mode="after")
    def compatible(self):
        if self.material.process != self.process:
            raise ValueError("Material snapshot is not applicable to this manufacturing process")
        if self.process != "sheet_metal" and self.sheet_metal_bend_data is not None:
            raise ValueError("Bend data applies only to sheet metal")
        if self.sheet_metal_bend_data and self.sheet_metal_bend_data.material_grade.strip().casefold() != self.material.grade.strip().casefold():
            raise ValueError("Bend source material must match the selected sheet metal material")
        return self


def material_catalog() -> list[MaterialSnapshot]:
    data = json.loads(Path(__file__).with_name("material_catalog.json").read_text())
    materials = [MaterialSnapshot.model_validate(item) for item in data]
    if len({item.material_id for item in materials}) != len(materials):
        raise ValueError("Duplicate catalog material ID")
    return materials


def process_catalog():
    return [
        {"process": "injection_molding", "name": "注塑", "scope": "参数化外壳、盖板与基础 DFM 检查", "cad_support": "enclosure_template_only"},
        {"process": "cnc", "name": "CNC", "scope": "矩形毛坯、顶面腔槽/阶梯、钻孔/沉孔与基础可达性检查", "cad_support": "cnc_3axis_milling_drilling"},
        {"process": "sheet_metal", "name": "钣金", "scope": "恒厚平板、90°法兰、板面孔槽与带来源 K 因子 DXF；STEP零件需显式参数化平板", "cad_support": "sheet_metal_bend_dxf"},
        {"process": "fdm", "name": "FDM", "scope": "独立零件定向 STL、设备包络、参数化壁厚/细节与悬垂检查", "cad_support": "fdm_print_checks"},
    ]

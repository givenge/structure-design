"""Current portable design JSON with verified original STEP sources."""
import base64
import binascii
import hashlib
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from .domain import MAX_STEP_IMPORT_BYTES, Project, StrictModel
from .store import DesignError

MAX_PROJECT_DOCUMENT_BYTES = 150 * 1024 * 1024


class EmbeddedStep(StrictModel):
    import_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    content_base64: str = Field(min_length=1, max_length=4 * ((MAX_STEP_IMPORT_BYTES + 2) // 3))


class ProjectDocument(StrictModel):
    schema_version: Literal["1.0"]
    project: Project
    step_files: list[EmbeddedStep] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def design_sources(self):
        UUID(self.project.id)
        if (self.project.geometry is not None or self.project.assembly
                or self.project.checks or self.project.history):
            raise ValueError("Project documents contain design sources, not server results or audit records")
        ids = [item.import_id for item in self.step_files]
        if len(ids) != len(set(ids)) or set(ids) != {item.import_id for item in self.project.step_imports}:
            raise ValueError("Every STEP import requires exactly one embedded source")
        return self

    def decoded_sources(self):
        records = {item.import_id: item for item in self.project.step_imports}
        for item in self.step_files:
            record = records[item.import_id]
            try:
                contents = base64.b64decode(item.content_base64, validate=True)
            except (ValueError, binascii.Error):
                raise DesignError("invalid_project_source", "JSON 中的 STEP 来源不是有效的 base64", 422) from None
            if len(contents) != record.size or hashlib.sha256(contents).hexdigest() != record.sha256:
                raise DesignError("invalid_project_source", "JSON 中的 STEP 来源与文件大小或摘要不符", 422)
            yield record, contents


def export_project_document(project: Project, directory: Path) -> bytes:
    snapshot = project.model_dump(mode="json", exclude={"geometry", "assembly", "checks", "history"})
    sources = []
    for record in project.step_imports:
        path = directory / record.file_name
        if path.is_symlink() or not path.is_file():
            raise DesignError("export_integrity", "该修订的原始 STEP 来源不存在或路径无效", 409)
        contents = path.read_bytes()
        if len(contents) != record.size or hashlib.sha256(contents).hexdigest() != record.sha256:
            raise DesignError("export_integrity", "该修订的原始 STEP 来源与大小或摘要不符", 409)
        sources.append({"import_id": record.import_id,
                        "content_base64": base64.b64encode(contents).decode("ascii")})
    document = ProjectDocument.model_validate({"schema_version": "1.0", "project": snapshot,
                                               "step_files": sources}).model_dump_json(indent=2).encode("utf-8")
    if len(document) > MAX_PROJECT_DOCUMENT_BYTES:
        raise DesignError("project_document_size_limit", "项目 JSON 最多 150 MiB", 413)
    return document
